"""Asynchronous background worker polling IRCTC and sending instant Telegram alerts."""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from telegram import Bot

from app.config import Settings
from app.database import TrackerDatabase
from app.irctc_client import IRCTCChartClient
from app.keyboards import vacant_seat_redirect_keyboard
from app.models import ChartCheckResult, Tracker
from app.priority_queue import PriorityScheduler

logger = logging.getLogger(__name__)

NotifyCallback = Callable[[Tracker, ChartCheckResult], Awaitable[None]]


def is_tracker_expired(tracker: Tracker, now: datetime, tz_name: str) -> bool:
    """Return True once a tracker is well past its journey date and active for >= 36h."""
    if tracker.created_at is None:
        return False
    now_utc = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    created_utc = (
        tracker.created_at
        if tracker.created_at.tzinfo
        else tracker.created_at.replace(tzinfo=timezone.utc)
    )
    if (now_utc - created_utc) < timedelta(hours=36):
        return False
    try:
        journey_day = date.fromisoformat(tracker.journey_date)
    except ValueError:
        return False
    local_today = now_utc.astimezone(ZoneInfo(tz_name)).date()
    return local_today >= (journey_day + timedelta(days=2))


def format_chart_prepared_notification(
    tracker: Tracker, result: ChartCheckResult
) -> str:
    """Build HTML notification sent to Telegram when a tracked train's chart is ready."""
    train_title = html.escape(result.train_name or tracker.train_name)
    station_label = html.escape(f"{tracker.station_name} ({tracker.station_code})")
    lines = [
        "🚆 <b>Chart Prepared Alert!</b>",
        "",
        f"<b>Train:</b> <code>{html.escape(tracker.train_no)}</code> — {train_title}",
        f"<b>Journey Date:</b> <code>{html.escape(tracker.journey_date)}</code>",
        f"<b>Boarding Station:</b> {station_label}",
    ]
    if result.chart_one_date:
        lines.append(f"<b>Chart Prepared At:</b> {html.escape(result.chart_one_date)}")
    if result.total_coaches:
        lines.append(
            f"<b>Coaches Loaded:</b> {result.total_coaches} | "
            f"<b>Vacant Berths:</b> {result.total_vacant_berths}"
        )
    lines.extend(
        [
            "",
            "Choose <b>Vacant Seat</b> or <b>GapSeat</b> below to inspect available seats.",
        ]
    )
    return "\n".join(lines)


class ChartPollingWorker:
    """Background asyncio worker executing smart priority polling on active trackers."""

    def __init__(
        self,
        *,
        settings: Settings,
        db: TrackerDatabase,
        irctc_client: IRCTCChartClient,
        bot: Bot | None = None,
        notify_callback: NotifyCallback | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.irctc_client = irctc_client
        self.bot = bot
        self.notify_callback = notify_callback
        self.scheduler = PriorityScheduler(
            priority_ratio=settings.priority_allocation_ratio
        )
        self._stop_event = asyncio.Event()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def wake(self) -> None:
        """Wake the polling loop immediately when a tracker is added or resumed."""
        self._wake_event.set()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._wake_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="irctc-chart-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _send_alert(self, tracker: Tracker, result: ChartCheckResult) -> None:
        if self.notify_callback is not None:
            await self.notify_callback(tracker, result)
            return
        if self.bot is None:
            logger.warning("No Telegram bot instance configured; skipping notification.")
            return
        text = format_chart_prepared_notification(tracker, result)
        await self.bot.send_message(
            chat_id=tracker.chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=vacant_seat_redirect_keyboard(),
        )

    async def run_once(self, now: datetime | None = None) -> bool:
        """Execute a single priority-scheduled poll cycle, yielding whenever UI is active."""
        if getattr(self.irctc_client, "is_ui_priority_active", False):
            logger.debug("Yielding background poll cycle to interactive UI request.")
            return False

        if now is None:
            now = datetime.now(timezone.utc)

        active = await asyncio.to_thread(self.db.list_active_trackers)
        pick = self.scheduler.select_next(active, now=now)
        if pick is None:
            return False

        tracker = pick.tracker
        if is_tracker_expired(tracker, now, self.settings.app_timezone):
            await asyncio.to_thread(
                self.db.mark_completed,
                tracker.id,
                message="Expired: journey date has passed",
            )
            if self.bot is not None:
                try:
                    await self.bot.send_message(
                        chat_id=tracker.chat_id,
                        text=(
                            "⏹ <b>Tracker Expired</b>\n\n"
                            f"<b>Train:</b> <code>{html.escape(tracker.train_no)}</code> — "
                            f"{html.escape(tracker.train_name)}\n"
                            f"<b>Journey Date:</b> <code>{html.escape(tracker.journey_date)}</code>\n"
                            f"<b>Station:</b> {html.escape(tracker.station_name)} "
                            f"(<code>{html.escape(tracker.station_code)}</code>)\n\n"
                            "Monitoring stopped automatically because the journey date has passed."
                        ),
                        parse_mode="HTML",
                    )
                except Exception as exc:
                    logger.debug("Failed to send expiry notice for tracker #%d: %s", tracker.id, exc)
            logger.info("Tracker #%d auto-expired after journey date %s.", tracker.id, tracker.journey_date)
            return True

        logger.info(
            "Polling [%s] tracker #%d (%s %s @ %s)",
            pick.slot_type,
            tracker.id,
            tracker.train_no,
            tracker.journey_date,
            tracker.station_code,
        )

        result = await self.irctc_client.check_chart_status(
            train_no=tracker.train_no,
            journey_date=tracker.journey_date,
            station_code=tracker.station_code,
        )

        if result.is_prepared:
            try:
                await self._send_alert(tracker, result)
            except Exception as exc:
                logger.exception(
                    "Failed to send Telegram alert for tracker #%d: %s", tracker.id, exc
                )
                retry_at = now + timedelta(seconds=self.settings.backoff_base_seconds)
                await asyncio.to_thread(
                    self.db.record_poll_outcome,
                    tracker.id,
                    checked_at=now,
                    status_message=f"Alert delivery failed: {exc}",
                    is_error=True,
                    next_retry_after=retry_at,
                )
                return True

            await asyncio.to_thread(
                self.db.mark_completed,
                tracker.id,
                message=f"Chart prepared ({result.chart_one_date or 'confirmed'})",
            )
            logger.info("Tracker #%d marked completed after chart alert.", tracker.id)
            return True

        if result.status_code == "ERROR":
            exponent = min(tracker.consecutive_errors, 5)
            delay = min(
                self.settings.backoff_max_seconds,
                self.settings.backoff_base_seconds * (2**exponent),
            )
            await asyncio.to_thread(
                self.db.record_poll_outcome,
                tracker.id,
                checked_at=now,
                status_message=result.message,
                is_error=True,
                next_retry_after=now + timedelta(seconds=delay),
            )
            return True

        await asyncio.to_thread(
            self.db.record_poll_outcome,
            tracker.id,
            checked_at=now,
            status_message=result.message,
            is_error=False,
        )
        return True

    async def _sleep_until_next_cycle(self, delay: float) -> None:
        """Wait for `delay` seconds unless stopped or woken early by a new tracker."""
        stop_waiter = asyncio.create_task(self._stop_event.wait())
        wake_waiter = asyncio.create_task(self._wake_event.wait())
        try:
            done, pending = await asyncio.wait(
                {stop_waiter, wake_waiter},
                timeout=delay,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if wake_waiter in done:
                self._wake_event.clear()
        except asyncio.CancelledError:
            stop_waiter.cancel()
            wake_waiter.cancel()
            raise

    async def _run_loop(self) -> None:
        logger.info(
            "IRCTC polling worker started (interval=%.1fs, priority_ratio=%.2f)",
            self.settings.poll_interval_seconds,
            self.settings.priority_allocation_ratio,
        )
        while not self._stop_event.is_set():
            did_poll = False
            try:
                did_poll = await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Unexpected error in polling worker loop: %s", exc)

            if did_poll:
                sleep_for = self.settings.poll_interval_seconds
            elif getattr(self.irctc_client, "is_ui_priority_active", False):
                sleep_for = 2.0
            else:
                # Idle power-saving sleep when zero active trackers are queued
                sleep_for = max(60.0, self.settings.poll_interval_seconds)

            await self._sleep_until_next_cycle(sleep_for)
        logger.info("IRCTC polling worker stopped.")

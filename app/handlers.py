"""Telegram bot command, message, and inline callback handlers."""

from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.config import Settings
from app.database import TrackerDatabase
from app.irctc_client import IRCTCChartClient
from app.keyboards import (
    MAIN_MENU_LABELS,
    MENU_ALERTS,
    MENU_CHART_TIME_STATION,
    MENU_TRACKING_MANAGEMENT,
    MENU_TRAIN_DETAILS,
    MENU_VACANT_SEAT,
    add_to_alert_entry_keyboard,
    add_to_alert_options_keyboard,
    chart_date_selection_keyboard,
    chart_time_platforms_keyboard,
    date_selection_keyboard,
    main_reply_keyboard,
    station_selection_keyboard,
    time_picker_keyboard,
    tracking_management_keyboard,
    train_details_redirect_keyboard,
    vacant_seat_redirect_keyboard,
)
from app.models import ChartCheckResult, StationStop, Tracker, TrackerStatus
from app.route_service import RouteLookupService

logger = logging.getLogger(__name__)


@dataclass
class BotDependencies:
    """Shared application services injected via bot_data."""

    settings: Settings
    db: TrackerDatabase
    route_service: RouteLookupService
    irctc_client: IRCTCChartClient


def _deps(context: ContextTypes.DEFAULT_TYPE) -> BotDependencies:
    return context.application.bot_data["deps"]


def _signal_ui_priority(deps: BotDependencies, cooldown: float = 2.5) -> None:
    marker = getattr(deps.irctc_client, "mark_ui_activity", None)
    if callable(marker):
        marker(cooldown)


def _wake_worker(context: ContextTypes.DEFAULT_TYPE) -> None:
    worker = context.application.bot_data.get("worker")
    if worker is not None and hasattr(worker, "wake"):
        worker.wake()


async def _safe_edit(target: Any, text: str, **kwargs: Any) -> None:
    """Edit message safely, ignoring Telegram 'Message is not modified' errors."""
    try:
        if hasattr(target, "edit_message_text"):
            await target.edit_message_text(text=text, **kwargs)
        else:
            await target.edit_text(text, **kwargs)
    except BadRequest as exc:
        if "not modified" in str(exc).lower():
            return
        raise


def _serialize_stations(stations: list[StationStop]) -> list[dict[str, Any]]:
    return [
        {
            "sequence": s.sequence,
            "code": s.code,
            "name": s.name,
            "arrival": s.arrival,
            "departure": s.departure,
            "day": s.day,
            "halt_minutes": s.halt_minutes,
        }
        for s in stations
    ]


def _deserialize_stations(raw: list[dict[str, Any]]) -> list[StationStop]:
    return [StationStop(**item) for item in raw]


def _format_tracker_summary(trackers: list[Tracker], tz_name: str) -> str:
    tz = ZoneInfo(tz_name)
    refreshed_str = datetime.now(tz).strftime("%H:%M:%S IST")
    if not trackers:
        return (
            "📋 <b>Tracking Management</b>\n\n"
            "You have no active or paused train trackers.\n"
            "Tap <b>Alerts</b> to check a train and start tracking.\n"
            f"<i>Updated: {refreshed_str}</i>"
        )

    lines = ["📋 <b>Tracking Management</b>", ""]
    for idx, trk in enumerate(trackers, start=1):
        badge = "🟢 ACTIVE" if trk.status == TrackerStatus.ACTIVE else "⏸ PAUSED"
        if trk.target_chart_at is not None:
            local_target = trk.target_chart_at.astimezone(tz)
            schedule_str = f"Priority ({local_target.strftime('%d %b %H:%M IST')})"
        else:
            schedule_str = "Background (unscheduled)"

        lines.append(
            f"<b>{idx}. {html.escape(trk.train_no)} — {html.escape(trk.train_name)}</b>\n"
            f"   Status: {badge}\n"
            f"   Journey: <code>{html.escape(trk.journey_date)}</code> | "
            f"Station: <code>{html.escape(trk.station_code)}</code> ({html.escape(trk.station_name)})\n"
            f"   Queue: {html.escape(schedule_str)}"
        )
        if trk.last_status_message:
            lines.append(
                f"   Last check: {html.escape(trk.last_status_message[:80])}"
            )
        lines.append("")
    lines.append(f"<i>Updated: {refreshed_str}</i>")
    return "\n".join(lines).strip()


def _format_chart_check_message(
    *,
    train_no: str,
    train_name: str,
    journey_date: str,
    station_code: str,
    station_name: str,
    result: ChartCheckResult,
) -> str:
    header = (
        f"🚆 <b>{html.escape(train_no)} — {html.escape(train_name)}</b>\n"
        f"📅 <b>Journey Date:</b> <code>{html.escape(journey_date)}</code>\n"
        f"📍 <b>Boarding Station:</b> {html.escape(station_name)} (<code>{html.escape(station_code)}</code>)\n\n"
    )
    if result.is_prepared:
        details = ["✅ <b>Chart IS Prepared!</b>"]
        if result.chart_one_date:
            details.append(f"🕒 <b>Prepared At:</b> {html.escape(result.chart_one_date)}")
        if result.total_coaches:
            details.append(
                f"💺 <b>Coaches:</b> {result.total_coaches} | "
                f"<b>Vacant Berths:</b> {result.total_vacant_berths}"
            )
        details.append("\nChoose <b>Vacant Seat</b> or <b>GapSeat</b> below to view vacant berths.")
        return header + "\n".join(details)

    if result.status_code == "ERROR":
        return (
            header
            + f"⚠️ <b>IRCTC Check Note:</b> {html.escape(result.message)}\n\n"
            + "You can still tap <b>Add to Alert</b> so the background worker keeps checking automatically, or tap <b>Check Again</b>."
        )

    return (
        header
        + f"⏳ <b>Chart Status:</b> {html.escape(result.message)}\n\n"
        + "Tap <b>Add to Alert</b> to get an instant notification as soon as the chart is prepared."
    )


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start and /menu commands."""
    if not update.effective_message:
        return
    context.user_data.pop("awaiting_train_no", None)
    welcome = (
        "🚆 <b>IRCTC Chart Alert Bot</b>\n\n"
        "Use the menu buttons below:\n"
        "• <b>Alerts</b> — Check chart status or schedule an automated chart alert\n"
        "• <b>Tracking Management</b> — Pause, resume, or delete active trackers\n"
        "• <b>Vacant Seat</b> — Open the vacant seat finder\n"
        "• <b>Chart Time &amp; Station</b> — Check charting schedules on LastBerth or TravelAdda\n"
        "• <b>Train Details</b> — Look up live train status and route on RailRadar"
    )
    await update.effective_message.reply_text(
        welcome, parse_mode="HTML", reply_markup=main_reply_keyboard()
    )


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cancel any active input flow."""
    context.user_data.pop("awaiting_train_no", None)
    context.user_data.pop("draft", None)
    if update.effective_message:
        await update.effective_message.reply_text(
            "Flow cancelled. Choose any option from the menu.",
            reply_markup=main_reply_keyboard(),
        )


async def _begin_alerts_flow(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    context.user_data["awaiting_train_no"] = True
    context.user_data.pop("draft", None)
    msg = (
        "🔔 <b>New Chart Alert</b>\n\n"
        "Please enter the <b>5-digit train number</b> (for example: <code>12951</code>)."
    )
    cb_query = getattr(update, "callback_query", None)
    if cb_query and cb_query.message:
        await cb_query.message.reply_text(
            msg, parse_mode="HTML", reply_markup=main_reply_keyboard()
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            msg, parse_mode="HTML", reply_markup=main_reply_keyboard()
        )


async def _show_tracking_management(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, edit_message: bool = False
) -> None:
    deps = _deps(context)
    chat = update.effective_chat
    if chat is None:
        return
    _signal_ui_priority(deps, 2.0)
    context.user_data.pop("awaiting_train_no", None)
    trackers = await asyncio.to_thread(
        deps.db.list_user_trackers, chat.id, False
    )
    text = _format_tracker_summary(trackers, deps.settings.app_timezone)
    markup = tracking_management_keyboard(trackers)

    cb_query = getattr(update, "callback_query", None)
    if edit_message and cb_query:
        await _safe_edit(cb_query, text, parse_mode="HTML", reply_markup=markup)
    elif cb_query and cb_query.message:
        await cb_query.message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )


async def _show_vacant_seat(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, edit_message: bool = False
) -> None:
    context.user_data.pop("awaiting_train_no", None)
    text = (
        "💺 <b>Vacant Seat</b>\n\n"
        "Choose a platform below to check vacant seats:"
    )
    markup = vacant_seat_redirect_keyboard()
    cb_query = getattr(update, "callback_query", None)
    if edit_message and cb_query:
        await _safe_edit(cb_query, text, parse_mode="HTML", reply_markup=markup)
    elif cb_query and cb_query.message:
        await cb_query.message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )


async def _show_chart_time_station(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, edit_message: bool = False
) -> None:
    context.user_data.pop("awaiting_train_no", None)
    text = (
        "🕒 <b>Chart Time &amp; Station</b>\n\n"
        "Choose a platform below to check train chart preparation times and stations:"
    )
    markup = chart_time_platforms_keyboard(include_alert_actions=False)
    cb_query = getattr(update, "callback_query", None)
    if edit_message and cb_query:
        await _safe_edit(cb_query, text=text, parse_mode="HTML", reply_markup=markup)
    elif cb_query and cb_query.message:
        await cb_query.message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text=text, parse_mode="HTML", reply_markup=markup
        )


async def _show_train_details(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    context.user_data.pop("awaiting_train_no", None)
    if update.effective_message:
        await update.effective_message.reply_text(
            "🔎 <b>Train Details</b>\n\nTap the button below to view train details and live status on RailRadar:",
            parse_mode="HTML",
            reply_markup=train_details_redirect_keyboard(),
        )


async def handle_text_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Route the 5 main menu buttons and handle 5-digit train number input."""
    msg = update.effective_message
    if not msg or not msg.text:
        return

    text = msg.text.strip()

    # Handle exact 5 main menu buttons regardless of prior state
    if text == MENU_ALERTS:
        await _begin_alerts_flow(update, context)
        return
    if text == MENU_TRACKING_MANAGEMENT:
        await _show_tracking_management(update, context)
        return
    if text == MENU_VACANT_SEAT:
        await _show_vacant_seat(update, context)
        return
    if text == MENU_CHART_TIME_STATION:
        await _show_chart_time_station(update, context)
        return
    if text == MENU_TRAIN_DETAILS:
        await _show_train_details(update, context)
        return

    awaiting = bool(context.user_data.get("awaiting_train_no"))
    # Also accept a bare 5-digit train number gracefully if user types one directly
    if not awaiting and not re.fullmatch(r"\d{5}", text):
        await msg.reply_text(
            "Please select one of the 5 menu options below.",
            reply_markup=main_reply_keyboard(),
        )
        return

    if not re.fullmatch(r"\d{5}", text):
        await msg.reply_text(
            "❌ Invalid train number. Please enter a <b>5-digit</b> train number (e.g. <code>12951</code>).",
            parse_mode="HTML",
        )
        return

    deps = _deps(context)
    _signal_ui_priority(deps, 3.0)
    status_msg = await msg.reply_text(
        f"🔍 Fetching route &amp; stations for train <code>{text}</code>...",
        parse_mode="HTML",
    )

    route = await deps.route_service.get_train_route(text)
    if route is None or not route.stations:
        await status_msg.edit_text(
            f"❌ Could not find route details for train <code>{text}</code>.\n"
            "Please check the 5-digit train number and enter it again.",
            parse_mode="HTML",
        )
        context.user_data["awaiting_train_no"] = True
        return

    context.user_data["awaiting_train_no"] = False
    context.user_data["draft"] = {
        "train_no": route.train_no,
        "train_name": route.train_name,
        "source_code": route.source_code,
        "destination_code": route.destination_code,
        "stations": _serialize_stations(route.stations),
        "journey_date": None,
        "station_code": None,
        "station_name": None,
    }

    await status_msg.edit_text(
        f"🚆 <b>{html.escape(route.train_no)} — {html.escape(route.train_name)}</b>\n"
        f"Route: <code>{html.escape(route.source_code)}</code> → "
        f"<code>{html.escape(route.destination_code)}</code> "
        f"({len(route.stations)} stops)\n\n"
        "📅 Select your <b>Journey Date</b>:",
        parse_mode="HTML",
        reply_markup=date_selection_keyboard(deps.settings.app_timezone),
    )


async def _run_immediate_chart_check(
    query_message: Any,
    deps: BotDependencies,
    draft: dict[str, Any],
) -> None:
    train_no = draft["train_no"]
    train_name = draft["train_name"]
    journey_date = draft["journey_date"]
    station_code = draft["station_code"]
    station_name = draft["station_name"]

    _signal_ui_priority(deps, 5.0)
    await _safe_edit(
        query_message,
        f"🔄 Checking official IRCTC chart status...\n\n"
        f"🚆 <b>{html.escape(train_no)} — {html.escape(train_name)}</b>\n"
        f"📅 <b>Date:</b> <code>{html.escape(journey_date)}</code>\n"
        f"📍 <b>Boarding:</b> {html.escape(station_name)} (<code>{html.escape(station_code)}</code>)",
        parse_mode="HTML",
    )

    try:
        result = await deps.irctc_client.check_chart_status(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            interactive=True,
        )
    except TypeError:
        result = await deps.irctc_client.check_chart_status(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
        )

    body = _format_chart_check_message(
        train_no=train_no,
        train_name=train_name,
        journey_date=journey_date,
        station_code=station_code,
        station_name=station_name,
        result=result,
    )

    if result.is_prepared:
        await _safe_edit(
            query_message,
            body,
            parse_mode="HTML",
            reply_markup=vacant_seat_redirect_keyboard(),
        )
    else:
        await _safe_edit(
            query_message,
            body,
            parse_mode="HTML",
            reply_markup=add_to_alert_entry_keyboard(),
        )


async def handle_callback_query(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle all inline keyboard callbacks across all menus and workflows."""
    query = update.callback_query
    if query is None:
        return
    try:
        await query.answer()
    except BadRequest:
        pass

    data = query.data or ""
    deps = _deps(context)
    chat = update.effective_chat
    user = update.effective_user
    if chat is None or user is None:
        return

    if data == "noop":
        return

    # --- Menu navigation callbacks ---
    if data == "menu:alerts":
        await _begin_alerts_flow(update, context)
        return
    if data == "menu:tracking":
        await _show_tracking_management(update, context, edit_message=True)
        return
    if data == "menu:vacant_seat":
        await _show_vacant_seat(update, context, edit_message=True)
        return
    if data == "menu:chart_time":
        await _show_chart_time_station(update, context, edit_message=True)
        return

    if data == "flow:cancel":
        context.user_data.pop("awaiting_train_no", None)
        context.user_data.pop("draft", None)
        _wake_worker(context)
        await _safe_edit(query, "Cancelled. Use the menu buttons below anytime.")
        return

    # --- Tracking Management actions (Pause / Resume / Delete) ---
    if data.startswith("trk:"):
        parts = data.split(":")
        if len(parts) != 3 or not parts[2].isdigit():
            return
        _signal_ui_priority(deps, 2.5)
        action, tracker_id = parts[1], int(parts[2])
        if action == "pause":
            await asyncio.to_thread(
                deps.db.set_tracker_status, tracker_id, chat.id, TrackerStatus.PAUSED
            )
        elif action == "resume":
            await asyncio.to_thread(
                deps.db.set_tracker_status, tracker_id, chat.id, TrackerStatus.ACTIVE
            )
            _wake_worker(context)
        elif action == "delete":
            await asyncio.to_thread(deps.db.delete_tracker, tracker_id, chat.id)
        await _show_tracking_management(update, context, edit_message=True)
        return

    # --- Alerts Draft Flow ---
    draft: dict[str, Any] | None = context.user_data.get("draft")
    if not draft:
        await _safe_edit(
            query,
            "Session expired. Tap <b>Alerts</b> from the menu to start a new check.",
            parse_mode="HTML",
        )
        return

    stations = _deserialize_stations(draft.get("stations", []))

    if data == "flow:back_date":
        await _safe_edit(
            query,
            f"🚆 <b>{html.escape(draft['train_no'])} — {html.escape(draft['train_name'])}</b>\n\n"
            "📅 Select your <b>Journey Date</b>:",
            parse_mode="HTML",
            reply_markup=date_selection_keyboard(deps.settings.app_timezone),
        )
        return

    if data.startswith("date:"):
        journey_date = data.split(":", 1)[1]
        draft["journey_date"] = journey_date
        await _safe_edit(
            query,
            f"🚆 <b>{html.escape(draft['train_no'])} — {html.escape(draft['train_name'])}</b>\n"
            f"📅 <b>Journey Date:</b> <code>{html.escape(journey_date)}</code>\n\n"
            "📍 Select your <b>Boarding Station</b>:",
            parse_mode="HTML",
            reply_markup=station_selection_keyboard(stations, page=0),
        )
        return

    if data.startswith("stnp:"):
        page = int(data.split(":", 1)[1])
        await _safe_edit(
            query,
            f"🚆 <b>{html.escape(draft['train_no'])} — {html.escape(draft['train_name'])}</b>\n"
            f"📅 <b>Journey Date:</b> <code>{html.escape(draft['journey_date'] or '')}</code>\n\n"
            "📍 Select your <b>Boarding Station</b>:",
            parse_mode="HTML",
            reply_markup=station_selection_keyboard(stations, page=page),
        )
        return

    if data.startswith("stn:"):
        station_code = data.split(":", 1)[1].upper()
        matched = next((s for s in stations if s.code == station_code), None)
        draft["station_code"] = station_code
        draft["station_name"] = matched.name if matched else station_code
        await _run_immediate_chart_check(query.message, deps, draft)
        return

    if data == "alert:recheck":
        if not draft.get("journey_date") or not draft.get("station_code"):
            return
        await _run_immediate_chart_check(query.message, deps, draft)
        return

    if data == "alert:open":
        await _safe_edit(
            query,
            f"🔔 <b>Add to Alert</b>\n\n"
            f"🚆 <b>{html.escape(draft['train_no'])} — {html.escape(draft['train_name'])}</b>\n"
            f"📅 <b>Date:</b> <code>{html.escape(draft['journey_date'])}</code>\n"
            f"📍 <b>Station:</b> {html.escape(draft['station_name'])} "
            f"(<code>{html.escape(draft['station_code'])}</code>)\n\n"
            "Choose how you want to schedule this alert:",
            parse_mode="HTML",
            reply_markup=add_to_alert_options_keyboard(),
        )
        return

    if data == "alert:pick_time":
        journey_date = draft.get("journey_date")
        if not journey_date:
            return
        await _safe_edit(
            query,
            f"📅 <b>Select Chart Preparation Date</b>\n\n"
            f"🚆 <b>{html.escape(draft['train_no'])}</b> | "
            f"📍 <code>{html.escape(draft['station_code'])}</code>\n"
            f"🗓 <b>Boarding Date:</b> <code>{html.escape(journey_date)}</code>\n\n"
            "Chart preparation can be on a different date from boarding "
            "(for example, the evening before an early-morning train). "
            "Tap your expected <b>Chart Preparation Date</b>:",
            parse_mode="HTML",
            reply_markup=chart_date_selection_keyboard(
                journey_date, deps.settings.app_timezone
            ),
        )
        return

    if data.startswith("cdate:"):
        chart_date = data.split(":", 1)[1]
        draft["chart_date"] = chart_date
        await _safe_edit(
            query,
            f"⏰ <b>Select Expected Charting Time</b>\n\n"
            f"🚆 <b>{html.escape(draft['train_no'])}</b> | "
            f"📍 <code>{html.escape(draft['station_code'])}</code>\n"
            f"🗓 <b>Boarding Date:</b> <code>{html.escape(draft['journey_date'])}</code>\n"
            f"📅 <b>Chart Date:</b> <code>{html.escape(chart_date)}</code>\n\n"
            "Tap a time slot below (30-minute intervals, IST):",
            parse_mode="HTML",
            reply_markup=time_picker_keyboard(),
        )
        return

    if data == "alert:find_chart_time":
        await _safe_edit(
            query,
            f"🕒 <b>Find Chart Time &amp; Station</b>\n\n"
            f"🚆 <b>{html.escape(draft['train_no'])} — {html.escape(draft['train_name'])}</b>\n"
            f"📍 <b>Station:</b> {html.escape(draft['station_name'])} "
            f"(<code>{html.escape(draft['station_code'])}</code>)\n\n"
            "Check charting schedules on either platform below, then tap "
            "<b>Input Charting Time</b> or <b>Continue Without Time</b>:",
            parse_mode="HTML",
            reply_markup=chart_time_platforms_keyboard(include_alert_actions=True),
        )
        return

    if data.startswith("ctime:"):
        hhmm = data.split(":", 1)[1]
        journey_date = draft.get("journey_date")
        chart_date = draft.get("chart_date") or journey_date
        station_code = draft.get("station_code")
        if not journey_date or not chart_date or not station_code:
            return
        tz = ZoneInfo(deps.settings.app_timezone)
        target_local = datetime.strptime(
            f"{chart_date} {hhmm}", "%Y-%m-%d %H:%M"
        ).replace(tzinfo=tz)

        tracker = await asyncio.to_thread(
            deps.db.upsert_tracker,
            chat_id=chat.id,
            user_id=user.id,
            train_no=draft["train_no"],
            train_name=draft["train_name"],
            journey_date=journey_date,
            station_code=station_code,
            station_name=draft["station_name"] or station_code,
            target_chart_at=target_local,
            chart_time_label=f"{chart_date} {hhmm}",
        )
        context.user_data.pop("draft", None)
        _wake_worker(context)
        await _safe_edit(
            query,
            f"✅ <b>Priority Alert Saved!</b>\n\n"
            f"🚆 <b>Train:</b> <code>{html.escape(tracker.train_no)}</code> — {html.escape(tracker.train_name)}\n"
            f"🗓 <b>Boarding Date:</b> <code>{html.escape(tracker.journey_date)}</code>\n"
            f"📍 <b>Station:</b> {html.escape(tracker.station_name)} (<code>{html.escape(tracker.station_code)}</code>)\n"
            f"⏰ <b>Target Chart Prep:</b> <code>{html.escape(chart_date)} {html.escape(hhmm)} IST</code>\n\n"
            "You will receive an instant notification as soon as the chart is prepared.",
            parse_mode="HTML",
        )
        return

    if data == "alert:no_time":
        journey_date = draft.get("journey_date")
        station_code = draft.get("station_code")
        if not journey_date or not station_code:
            return
        tracker = await asyncio.to_thread(
            deps.db.upsert_tracker,
            chat_id=chat.id,
            user_id=user.id,
            train_no=draft["train_no"],
            train_name=draft["train_name"],
            journey_date=journey_date,
            station_code=station_code,
            station_name=draft["station_name"] or station_code,
            target_chart_at=None,
            chart_time_label=None,
        )
        context.user_data.pop("draft", None)
        _wake_worker(context)
        await _safe_edit(
            query,
            f"✅ <b>Alert Saved!</b>\n\n"
            f"🚆 <b>Train:</b> <code>{html.escape(tracker.train_no)}</code> — {html.escape(tracker.train_name)}\n"
            f"📅 <b>Date:</b> <code>{html.escape(tracker.journey_date)}</code>\n"
            f"📍 <b>Station:</b> {html.escape(tracker.station_name)} (<code>{html.escape(tracker.station_code)}</code>)\n"
            "📡 <b>Schedule:</b> Background monitoring active\n\n"
            "You will receive an instant notification as soon as the chart is prepared.",
            parse_mode="HTML",
        )


def register_handlers(application: Application, deps: BotDependencies) -> None:
    """Attach all handlers and shared dependencies to a python-telegram-bot Application."""
    application.bot_data["deps"] = deps

    application.add_handler(CommandHandler(["start", "menu", "help"], start_command))
    application.add_handler(CommandHandler("cancel", cancel_command))
    application.add_handler(CommandHandler("alerts", _begin_alerts_flow))
    application.add_handler(
        CommandHandler("tracking", lambda u, c: _show_tracking_management(u, c))
    )

    menu_pattern = "^(" + "|".join(re.escape(label) for label in MAIN_MENU_LABELS) + ")$"
    application.add_handler(
        MessageHandler(filters.Regex(menu_pattern), handle_text_message)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message)
    )
    application.add_handler(CallbackQueryHandler(handle_callback_query))

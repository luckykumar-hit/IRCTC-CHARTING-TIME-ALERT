"""Smart priority queue allocating ~90% of polling slots to trains closest to charting time."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.models import Tracker


@dataclass(frozen=True)
class ScheduledPick:
    """Result of selecting the next tracker to poll."""

    tracker: Tracker
    slot_type: str  # "priority" | "background"
    distance_seconds: float | None = None


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def tracker_distance_seconds(tracker: Tracker, now: datetime) -> float:
    """Return absolute seconds between `now` and the tracker's target charting timestamp."""
    if tracker.target_chart_at is None:
        return float("inf")
    now_utc = _ensure_utc(now)
    target_utc = _ensure_utc(tracker.target_chart_at)
    return abs((target_utc - now_utc).total_seconds())


class PriorityScheduler:
    """Allocates ~90% of polling cycles to scheduled trains closest to charting time."""

    def __init__(self, priority_ratio: float = 0.90) -> None:
        self.priority_ratio = min(0.99, max(0.50, priority_ratio))
        self._background_credit = 0.0

    @staticmethod
    def is_eligible(tracker: Tracker, now: datetime) -> bool:
        if tracker.next_retry_after is None:
            return True
        return _ensure_utc(tracker.next_retry_after) <= _ensure_utc(now)

    @staticmethod
    def _oldest_checked_key(tracker: Tracker) -> tuple[float, int]:
        if tracker.last_checked_at is None:
            return (0.0, tracker.id)
        return (_ensure_utc(tracker.last_checked_at).timestamp(), tracker.id)

    def select_next(
        self, trackers: list[Tracker], now: datetime | None = None
    ) -> ScheduledPick | None:
        """Select the next eligible tracker according to the ~90% priority allocation rule."""
        if now is None:
            now = datetime.now(timezone.utc)

        eligible = [t for t in trackers if self.is_eligible(t, now)]
        if not eligible:
            return None

        scheduled = [t for t in eligible if t.target_chart_at is not None]
        unscheduled = [t for t in eligible if t.target_chart_at is None]

        # Order scheduled trackers by closeness to target charting time, then oldest checked
        scheduled.sort(
            key=lambda t: (
                tracker_distance_seconds(t, now),
                self._oldest_checked_key(t),
            )
        )
        unscheduled.sort(key=self._oldest_checked_key)

        # If only unscheduled trackers exist, round-robin among them
        if not scheduled:
            chosen = unscheduled[0]
            return ScheduledPick(tracker=chosen, slot_type="background", distance_seconds=None)

        # If only one scheduled tracker exists and no unscheduled trackers, always poll it
        if len(scheduled) == 1 and not unscheduled:
            chosen = scheduled[0]
            return ScheduledPick(
                tracker=chosen,
                slot_type="priority",
                distance_seconds=tracker_distance_seconds(chosen, now),
            )

        # Fractional accumulator guarantees exact priority_ratio (default 90%) vs 10% background
        self._background_credit += 1.0 - self.priority_ratio
        use_background = self._background_credit >= 1.0 - 1e-9

        if use_background:
            self._background_credit -= 1.0
            if unscheduled:
                chosen = unscheduled[0]
                return ScheduledPick(
                    tracker=chosen, slot_type="background", distance_seconds=None
                )
            # No unscheduled trackers, so give the 10% background slot to distant scheduled trackers
            distant = sorted(scheduled[1:], key=self._oldest_checked_key)
            chosen = distant[0] if distant else scheduled[0]
            return ScheduledPick(
                tracker=chosen,
                slot_type="background",
                distance_seconds=tracker_distance_seconds(chosen, now),
            )

        # Priority slot (90%): pick from top-priority scheduled tier.
        # If multiple trains share the closest ~5-minute window, rotate by oldest check.
        closest_dist = tracker_distance_seconds(scheduled[0], now)
        near_tier = [
            t
            for t in scheduled
            if abs(tracker_distance_seconds(t, now) - closest_dist) <= 300.0
        ]
        near_tier.sort(key=self._oldest_checked_key)
        chosen = near_tier[0]
        return ScheduledPick(
            tracker=chosen,
            slot_type="priority",
            distance_seconds=tracker_distance_seconds(chosen, now),
        )

"""Smart priority queue with Smooth Weighted Round-Robin across multiple priority trackers."""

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


def priority_urgency_weight(tracker: Tracker, now: datetime) -> int:
    """Assign urgency weight based on closeness to the tracker's chart preparation timestamp."""
    dist = tracker_distance_seconds(tracker, now)
    if dist <= 1800.0:  # within ±30 minutes of expected chart time
        return 4
    if dist <= 7200.0:  # within ±2 hours
        return 2
    return 1


class PriorityScheduler:
    """Allocates priority_ratio (~75%) to scheduled trackers using Smooth Weighted Round-Robin."""

    def __init__(self, priority_ratio: float = 0.75) -> None:
        self.priority_ratio = min(0.99, max(0.50, priority_ratio))
        self._background_credit = 0.0
        self._swrr_credits: dict[int, int] = {}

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

    def _pick_smooth_weighted_priority(
        self, scheduled: list[Tracker], now: datetime
    ) -> Tracker:
        """Nginx-style Smooth Weighted Round-Robin across multiple priority trackers."""
        active_ids = {t.id for t in scheduled}
        # Prune completed/paused/deleted trackers from credit map
        for stale_id in [tid for tid in self._swrr_credits if tid not in active_ids]:
            del self._swrr_credits[stale_id]

        weights = {t.id: priority_urgency_weight(t, now) for t in scheduled}
        total_weight = sum(weights.values())

        for t in scheduled:
            self._swrr_credits[t.id] = self._swrr_credits.get(t.id, 0) + weights[t.id]

        # Break ties by closeness to charting time, then oldest checked
        chosen = max(
            scheduled,
            key=lambda t: (
                self._swrr_credits[t.id],
                -tracker_distance_seconds(t, now),
                -self._oldest_checked_key(t)[0],
                -t.id,
            ),
        )
        self._swrr_credits[chosen.id] -= total_weight
        return chosen

    def select_next(
        self, trackers: list[Tracker], now: datetime | None = None
    ) -> ScheduledPick | None:
        """Select the next eligible tracker balancing priority urgency and background polling."""
        if now is None:
            now = datetime.now(timezone.utc)

        eligible = [t for t in trackers if self.is_eligible(t, now)]
        if not eligible:
            return None

        scheduled = [t for t in eligible if t.target_chart_at is not None]
        unscheduled = [t for t in eligible if t.target_chart_at is None]
        unscheduled.sort(key=self._oldest_checked_key)

        if not scheduled:
            chosen = unscheduled[0]
            return ScheduledPick(
                tracker=chosen, slot_type="background", distance_seconds=None
            )

        if not unscheduled:
            chosen = self._pick_smooth_weighted_priority(scheduled, now)
            return ScheduledPick(
                tracker=chosen,
                slot_type="priority",
                distance_seconds=tracker_distance_seconds(chosen, now),
            )

        # Both scheduled priority trackers and unscheduled trackers exist:
        # allocate `priority_ratio` (default 75%) to Priority Pool and `1 - priority_ratio` (25%) to Background Pool.
        self._background_credit += 1.0 - self.priority_ratio
        if self._background_credit >= 1.0 - 1e-9:
            self._background_credit -= 1.0
            chosen = unscheduled[0]
            return ScheduledPick(
                tracker=chosen, slot_type="background", distance_seconds=None
            )

        chosen = self._pick_smooth_weighted_priority(scheduled, now)
        return ScheduledPick(
            tracker=chosen,
            slot_type="priority",
            distance_seconds=tracker_distance_seconds(chosen, now),
        )

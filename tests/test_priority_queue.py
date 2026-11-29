"""Tests for smart ~90% allocation priority queue."""

from datetime import datetime, timedelta, timezone

from app.models import Tracker, TrackerStatus
from app.priority_queue import PriorityScheduler


def _make_tracker(
    tid: int,
    *,
    target_chart_at: datetime | None = None,
    last_checked_at: datetime | None = None,
    next_retry_after: datetime | None = None,
) -> Tracker:
    return Tracker(
        id=tid,
        chat_id=100,
        user_id=100,
        train_no=f"1295{tid}",
        train_name=f"TRAIN {tid}",
        journey_date="2026-11-29",
        station_code="MMCT",
        station_name="Mumbai Central",
        status=TrackerStatus.ACTIVE,
        target_chart_at=target_chart_at,
        last_checked_at=last_checked_at,
        next_retry_after=next_retry_after,
    )


def test_priority_queue_ninety_percent_allocation():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    scheduler = PriorityScheduler(priority_ratio=0.90)

    t_close = _make_tracker(1, target_chart_at=now + timedelta(minutes=15))
    t_far = _make_tracker(2, target_chart_at=now + timedelta(hours=8))
    t_unsched_1 = _make_tracker(3, target_chart_at=None)
    t_unsched_2 = _make_tracker(4, target_chart_at=None)

    trackers = [t_close, t_far, t_unsched_1, t_unsched_2]
    counts = {1: 0, 2: 0, 3: 0, 4: 0}

    for step in range(100):
        tick_now = now + timedelta(seconds=step * 10)
        pick = scheduler.select_next(trackers, now=tick_now)
        assert pick is not None
        counts[pick.tracker.id] += 1
        pick.tracker.last_checked_at = tick_now

    # Exact 90/10 split: 90 cycles on closest scheduled train, 10 cycles on unscheduled trains
    assert counts[1] == 90
    assert counts[3] + counts[4] == 10
    assert counts[3] == 5
    assert counts[4] == 5


def test_priority_queue_skips_backoff_trackers():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    scheduler = PriorityScheduler(priority_ratio=0.90)

    blocked = _make_tracker(
        1,
        target_chart_at=now + timedelta(minutes=5),
        next_retry_after=now + timedelta(seconds=30),
    )
    healthy = _make_tracker(2, target_chart_at=now + timedelta(minutes=45))

    pick = scheduler.select_next([blocked, healthy], now=now)
    assert pick is not None
    assert pick.tracker.id == 2

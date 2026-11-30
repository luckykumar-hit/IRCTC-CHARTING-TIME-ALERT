"""Tests for 75% Smooth Weighted Round-Robin priority queue across multiple priority trackers."""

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


def test_priority_queue_75_percent_and_weighted_multi_priority():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    scheduler = PriorityScheduler(priority_ratio=0.75)

    t_imminent = _make_tracker(1, target_chart_at=now + timedelta(minutes=15))  # weight 4
    t_far = _make_tracker(2, target_chart_at=now + timedelta(hours=8))        # weight 1
    t_unsched_1 = _make_tracker(3, target_chart_at=None)
    t_unsched_2 = _make_tracker(4, target_chart_at=None)

    trackers = [t_imminent, t_far, t_unsched_1, t_unsched_2]
    counts = {1: 0, 2: 0, 3: 0, 4: 0}

    for step in range(100):
        tick_now = now + timedelta(seconds=step * 10)
        pick = scheduler.select_next(trackers, now=tick_now)
        assert pick is not None
        counts[pick.tracker.id] += 1
        pick.tracker.last_checked_at = tick_now

    # 75% priority pool vs 25% background pool
    assert counts[1] + counts[2] == 75
    assert counts[3] + counts[4] == 25
    # Inside priority pool: weight 4 vs weight 1 -> 80% imminent (60), 20% far (15)
    assert counts[1] == 60
    assert counts[2] == 15
    assert counts[3] in (12, 13)
    assert counts[4] in (12, 13)


def test_multiple_equal_urgency_priority_trackers_share_fairly():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    scheduler = PriorityScheduler(priority_ratio=0.75)

    p1 = _make_tracker(1, target_chart_at=now + timedelta(minutes=10))
    p2 = _make_tracker(2, target_chart_at=now + timedelta(minutes=12))
    bg = _make_tracker(3, target_chart_at=None)

    counts = {1: 0, 2: 0, 3: 0}
    for step in range(40):
        tick_now = now + timedelta(seconds=step * 10)
        pick = scheduler.select_next([p1, p2, bg], now=tick_now)
        assert pick is not None
        counts[pick.tracker.id] += 1
        pick.tracker.last_checked_at = tick_now

    assert counts[1] == 15
    assert counts[2] == 15
    assert counts[3] == 10


def test_priority_queue_skips_backoff_trackers():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    scheduler = PriorityScheduler(priority_ratio=0.75)

    blocked = _make_tracker(
        1,
        target_chart_at=now + timedelta(minutes=5),
        next_retry_after=now + timedelta(seconds=30),
    )
    healthy = _make_tracker(2, target_chart_at=now + timedelta(minutes=45))

    pick = scheduler.select_next([blocked, healthy], now=now)
    assert pick is not None
    assert pick.tracker.id == 2

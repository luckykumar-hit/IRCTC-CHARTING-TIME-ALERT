"""Tests for persistent SQLite storage."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.database import TrackerDatabase
from app.models import StationStop, TrackerStatus, TrainRoute


def test_tracker_persistence_and_lifecycle(tmp_path):
    db_file = tmp_path / "alerts.db"
    db = TrackerDatabase(db_file)

    ist = ZoneInfo("Asia/Kolkata")
    target = datetime(2026, 11, 29, 13, 0, tzinfo=ist)

    created = db.upsert_tracker(
        chat_id=111,
        user_id=222,
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        journey_date="2026-11-29",
        station_code="MMCT",
        station_name="Mumbai Central",
        target_chart_at=target,
        chart_time_label="13:00",
    )
    assert created.status == TrackerStatus.ACTIVE
    assert created.chart_time_label == "13:00"

    # Pause & reopen DB to confirm disk persistence
    db.set_tracker_status(created.id, 111, TrackerStatus.PAUSED)
    db.close()

    reopened = TrackerDatabase(db_file)
    active = reopened.list_active_trackers()
    assert active == []

    user_all = reopened.list_user_trackers(111)
    assert len(user_all) == 1
    assert user_all[0].status == TrackerStatus.PAUSED

    # Resume -> active
    resumed = reopened.set_tracker_status(created.id, 111, TrackerStatus.ACTIVE)
    assert resumed is not None
    assert resumed.status == TrackerStatus.ACTIVE
    assert len(reopened.list_active_trackers()) == 1

    # Complete -> removed from active & default user management view
    reopened.mark_completed(created.id, "Chart prepared")
    assert reopened.list_active_trackers() == []
    assert reopened.list_user_trackers(111, include_completed=False) == []
    assert len(reopened.list_user_trackers(111, include_completed=True)) == 1

    # Delete
    assert reopened.delete_tracker(created.id, 111) is True
    assert reopened.list_user_trackers(111, include_completed=True) == []
    reopened.close()


def test_route_cache_round_trip(tmp_path):
    db = TrackerDatabase(tmp_path / "cache.db")
    route = TrainRoute(
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        source_code="MMCT",
        source_name="Mumbai Central",
        destination_code="NDLS",
        destination_name="New Delhi",
        stations=[
            StationStop(sequence=1, code="MMCT", name="Mumbai Central", departure="17:00"),
            StationStop(sequence=2, code="NDLS", name="New Delhi", arrival="08:32"),
        ],
        provider="erail",
    )
    db.save_cached_route(route)
    loaded = db.get_cached_route("12951", max_age_hours=24)
    assert loaded is not None
    assert loaded.train_name == "NDLS TEJAS RAJ"
    assert [s.code for s in loaded.stations] == ["MMCT", "NDLS"]
    db.close()

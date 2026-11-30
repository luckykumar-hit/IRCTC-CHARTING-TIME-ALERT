"""Tests for exact menu labels, redirect URLs, date/station/time pickers."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import (
    GAPSEAT_VACANT_URL,
    LASTBERTH_URL,
    RAILRADAR_URL,
    TRAVELADDA_CHART_TIME_URL,
    VACANT_SEAT_URL,
)
from app.keyboards import (
    MAIN_MENU_LABELS,
    add_to_alert_entry_keyboard,
    add_to_alert_options_keyboard,
    chart_date_selection_keyboard,
    chart_time_platforms_keyboard,
    date_selection_keyboard,
    main_inline_keyboard,
    main_reply_keyboard,
    station_selection_keyboard,
    time_picker_keyboard,
    tracking_management_keyboard,
    train_details_redirect_keyboard,
    vacant_seat_redirect_keyboard,
)
from app.models import StationStop, Tracker, TrackerStatus


def _flatten_inline_buttons(markup):
    return [btn for row in markup.inline_keyboard for btn in row]


def test_five_main_menu_labels_exact_and_no_direct_word():
    expected = (
        "Alerts",
        "Tracking Management",
        "Vacant Seat",
        "Chart Time & Station",
        "Train Details",
    )
    assert MAIN_MENU_LABELS == expected

    reply_kb = main_reply_keyboard()
    reply_labels = [btn.text for row in reply_kb.keyboard for btn in row]
    assert tuple(reply_labels) == expected
    assert all("direct" not in lbl.lower() for lbl in reply_labels)

    inline_kb = main_inline_keyboard()
    inline_btns = _flatten_inline_buttons(inline_kb)
    assert tuple(btn.text for btn in inline_btns) == expected
    assert all("direct" not in btn.text.lower() for btn in inline_btns)


def test_exact_redirect_urls():
    vacant_btns = _flatten_inline_buttons(vacant_seat_redirect_keyboard())
    assert [(b.text, b.url) for b in vacant_btns] == [
        ("Vacant Seat", "https://www.trainticketdatecalculator.in/vacant-seat-finder"),
        ("GapSeat", "https://gapseat.in/"),
    ]
    assert vacant_btns[0].url == VACANT_SEAT_URL
    assert vacant_btns[1].url == GAPSEAT_VACANT_URL

    chart_btns = _flatten_inline_buttons(chart_time_platforms_keyboard())
    assert [(b.text, b.url) for b in chart_btns] == [
        ("LastBerth", "https://lastberth.com"),
        ("TravelAdda", "https://traveladda.in/rail/chart-time"),
    ]
    assert LASTBERTH_URL == "https://lastberth.com"
    assert TRAVELADDA_CHART_TIME_URL == "https://traveladda.in/rail/chart-time"

    train_btns = _flatten_inline_buttons(train_details_redirect_keyboard())
    assert len(train_btns) == 1
    assert train_btns[0].text == "Train Details"
    assert train_btns[0].url == "https://railradar.in/"
    assert train_btns[0].url == RAILRADAR_URL


def test_date_selection_keyboard_quick_dates():
    fixed_now = datetime(2026, 11, 28, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    kb = date_selection_keyboard("Asia/Kolkata", now=fixed_now)
    btns = _flatten_inline_buttons(kb)
    labels = [b.text for b in btns if b.callback_data and b.callback_data.startswith("date:")]
    callbacks = [b.callback_data for b in btns if b.callback_data and b.callback_data.startswith("date:")]

    assert labels[0].startswith("Yesterday")
    assert labels[1].startswith("Today")
    assert labels[2].startswith("Tomorrow")
    assert callbacks == [
        "date:2026-11-27",
        "date:2026-11-28",
        "date:2026-11-29",
        "date:2026-11-30",
        "date:2026-12-01",
        "date:2026-12-02",
    ]


def test_station_selection_pagination():
    stops = [
        StationStop(sequence=i, code=f"S{i:02d}", name=f"Station {i}", departure=f"{i:02d}:00")
        for i in range(1, 12)
    ]
    page0 = _flatten_inline_buttons(station_selection_keyboard(stops, page=0))
    page1 = _flatten_inline_buttons(station_selection_keyboard(stops, page=1))

    p0_stations = [b for b in page0 if b.callback_data.startswith("stn:")]
    p1_stations = [b for b in page1 if b.callback_data.startswith("stn:")]
    assert len(p0_stations) == 8
    assert len(p1_stations) == 3
    assert any(b.callback_data == "stnp:1" for b in page0)
    assert any(b.callback_data == "stnp:0" for b in page1)


def test_add_to_alert_and_30_min_time_picker():
    entry = _flatten_inline_buttons(add_to_alert_entry_keyboard())
    assert any(b.text == "Add to Alert" and b.callback_data == "alert:open" for b in entry)

    opts = _flatten_inline_buttons(add_to_alert_options_keyboard())
    assert [(b.text, b.callback_data) for b in opts] == [
        ("Input Charting Time", "alert:pick_time"),
        ("Find Chart Time & Station", "alert:find_chart_time"),
        ("Continue Without Time", "alert:no_time"),
    ]

    tp = _flatten_inline_buttons(time_picker_keyboard())
    time_btns = [b for b in tp if b.callback_data.startswith("ctime:")]
    assert len(time_btns) == 48
    assert time_btns[0].text == "00:00"
    assert time_btns[1].text == "00:30"
    assert time_btns[-1].text == "23:30"

    fixed_now = datetime(2026, 11, 29, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    cd = _flatten_inline_buttons(
        chart_date_selection_keyboard("2026-12-01", "Asia/Kolkata", now=fixed_now)
    )
    cdate_cbs = [b.callback_data for b in cd if b.callback_data.startswith("cdate:")]
    assert "cdate:2026-11-30" in cdate_cbs
    assert "cdate:2026-12-01" in cdate_cbs


def test_tracking_management_buttons():
    trackers = [
        Tracker(
            id=1,
            chat_id=100,
            user_id=100,
            train_no="12951",
            train_name="TEJAS RAJ",
            journey_date="2026-11-29",
            station_code="MMCT",
            station_name="Mumbai Central",
            status=TrackerStatus.ACTIVE,
        ),
        Tracker(
            id=2,
            chat_id=100,
            user_id=100,
            train_no="12301",
            train_name="HOWRAH RAJ",
            journey_date="2026-11-30",
            station_code="HWH",
            station_name="Howrah Jn",
            status=TrackerStatus.PAUSED,
        ),
    ]
    btns = _flatten_inline_buttons(tracking_management_keyboard(trackers))
    cbs = [b.callback_data for b in btns]
    assert "trk:pause:1" in cbs
    assert "trk:delete:1" in cbs
    assert "trk:resume:2" in cbs
    assert "trk:delete:2" in cbs

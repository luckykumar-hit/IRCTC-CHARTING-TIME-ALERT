"""Telegram Reply and Inline keyboards with exact menu labels and redirect URLs."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.config import (
    GAPSEAT_VACANT_URL,
    LASTBERTH_URL,
    RAILRADAR_URL,
    TRAVELADDA_CHART_TIME_URL,
    VACANT_SEAT_URL,
)
from app.models import StationStop, Tracker, TrackerStatus

# Exact 5 main menu button labels (without the word "Direct")
MENU_ALERTS = "Alerts"
MENU_TRACKING_MANAGEMENT = "Tracking Management"
MENU_VACANT_SEAT = "Vacant Seat"
MENU_CHART_TIME_STATION = "Chart Time & Station"
MENU_TRAIN_DETAILS = "Train Details"

MAIN_MENU_LABELS = (
    MENU_ALERTS,
    MENU_TRACKING_MANAGEMENT,
    MENU_VACANT_SEAT,
    MENU_CHART_TIME_STATION,
    MENU_TRAIN_DETAILS,
)

STATIONS_PER_PAGE = 8


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    """Persistent 5-button main menu keyboard."""
    keyboard = [
        [KeyboardButton(MENU_ALERTS), KeyboardButton(MENU_TRACKING_MANAGEMENT)],
        [KeyboardButton(MENU_VACANT_SEAT), KeyboardButton(MENU_CHART_TIME_STATION)],
        [KeyboardButton(MENU_TRAIN_DETAILS)],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, is_persistent=True)


def main_inline_keyboard() -> InlineKeyboardMarkup:
    """Inline 5-button main menu using the exact menu labels."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(MENU_ALERTS, callback_data="menu:alerts"),
                InlineKeyboardButton(
                    MENU_TRACKING_MANAGEMENT, callback_data="menu:tracking"
                ),
            ],
            [
                InlineKeyboardButton(MENU_VACANT_SEAT, callback_data="menu:vacant_seat"),
                InlineKeyboardButton(
                    MENU_CHART_TIME_STATION, callback_data="menu:chart_time"
                ),
            ],
            [
                InlineKeyboardButton(MENU_TRAIN_DETAILS, url=RAILRADAR_URL),
            ],
        ]
    )


def date_selection_keyboard(
    tz_name: str = "Asia/Kolkata", now: datetime | None = None
) -> InlineKeyboardMarkup:
    """Quick button-based date selection (Yesterday, Today, Tomorrow + upcoming dates)."""
    tz = ZoneInfo(tz_name)
    today = (now.astimezone(tz) if now else datetime.now(tz)).date()

    quick_offsets = [
        (-1, "Yesterday"),
        (0, "Today"),
        (1, "Tomorrow"),
    ]
    upcoming_offsets = [2, 3, 4]

    rows: list[list[InlineKeyboardButton]] = []
    top_row = []
    for offset, tag in quick_offsets:
        d = today + timedelta(days=offset)
        top_row.append(
            InlineKeyboardButton(
                f"{tag} ({d.strftime('%d %b')})",
                callback_data=f"date:{d.isoformat()}",
            )
        )
    rows.append(top_row)

    upcoming_row = []
    for offset in upcoming_offsets:
        d = today + timedelta(days=offset)
        upcoming_row.append(
            InlineKeyboardButton(
                d.strftime("%d %b (%a)"),
                callback_data=f"date:{d.isoformat()}",
            )
        )
    rows.append(upcoming_row)
    rows.append([InlineKeyboardButton("Cancel", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(rows)


def station_selection_keyboard(
    stations: list[StationStop], page: int = 0
) -> InlineKeyboardMarkup:
    """Paginated inline keyboard of boarding stations along the train route."""
    total = len(stations)
    total_pages = max(1, (total + STATIONS_PER_PAGE - 1) // STATIONS_PER_PAGE)
    safe_page = max(0, min(page, total_pages - 1))
    start = safe_page * STATIONS_PER_PAGE
    end = start + STATIONS_PER_PAGE
    chunk = stations[start:end]

    rows: list[list[InlineKeyboardButton]] = []
    for stn in chunk:
        time_hint = stn.departure if stn.departure != "--" else stn.arrival
        label = f"{stn.code} — {stn.name}"
        if time_hint and time_hint != "--":
            label = f"{label} ({time_hint})"
        rows.append(
            [InlineKeyboardButton(label[:60], callback_data=f"stn:{stn.code}")]
        )

    if total_pages > 1:
        nav_row: list[InlineKeyboardButton] = []
        if safe_page > 0:
            nav_row.append(
                InlineKeyboardButton("⬅️ Prev", callback_data=f"stnp:{safe_page - 1}")
            )
        nav_row.append(
            InlineKeyboardButton(
                f"Page {safe_page + 1}/{total_pages}", callback_data="noop"
            )
        )
        if safe_page < total_pages - 1:
            nav_row.append(
                InlineKeyboardButton("Next ➡️", callback_data=f"stnp:{safe_page + 1}")
            )
        rows.append(nav_row)

    rows.append(
        [
            InlineKeyboardButton("⬅️ Change Date", callback_data="flow:back_date"),
            InlineKeyboardButton("Cancel", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(rows)


def vacant_seat_redirect_keyboard() -> InlineKeyboardMarkup:
    """Menu 3 / Prepared Chart redirect buttons (Vacant Seat Finder & GapSeat)."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(MENU_VACANT_SEAT, url=VACANT_SEAT_URL),
                InlineKeyboardButton("GapSeat", url=GAPSEAT_VACANT_URL),
            ]
        ]
    )


def chart_time_platforms_keyboard(include_alert_actions: bool = False) -> InlineKeyboardMarkup:
    """Menu 4 / Find Chart Time & Station redirect buttons (LastBerth & TravelAdda)."""
    rows = [
        [
            InlineKeyboardButton("LastBerth", url=LASTBERTH_URL),
            InlineKeyboardButton("TravelAdda", url=TRAVELADDA_CHART_TIME_URL),
        ]
    ]
    if include_alert_actions:
        rows.append(
            [
                InlineKeyboardButton(
                    "Input Charting Time", callback_data="alert:pick_time"
                ),
                InlineKeyboardButton(
                    "Continue Without Time", callback_data="alert:no_time"
                ),
            ]
        )
        rows.append([InlineKeyboardButton("⬅️ Back", callback_data="alert:open")])
    return InlineKeyboardMarkup(rows)


def train_details_redirect_keyboard() -> InlineKeyboardMarkup:
    """Menu 5 redirect button."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(MENU_TRAIN_DETAILS, url=RAILRADAR_URL)]]
    )


def add_to_alert_entry_keyboard() -> InlineKeyboardMarkup:
    """Shown when IRCTC chart is not prepared yet."""
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Add to Alert", callback_data="alert:open")],
            [InlineKeyboardButton("Check Again", callback_data="alert:recheck")],
        ]
    )


def add_to_alert_options_keyboard() -> InlineKeyboardMarkup:
    """Three options revealed after tapping Add to Alert."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Input Charting Time", callback_data="alert:pick_time"
                )
            ],
            [
                InlineKeyboardButton(
                    "Find Chart Time & Station", callback_data="alert:find_chart_time"
                )
            ],
            [
                InlineKeyboardButton(
                    "Continue Without Time", callback_data="alert:no_time"
                )
            ],
        ]
    )


def chart_date_selection_keyboard(
    boarding_date: str,
    tz_name: str = "Asia/Kolkata",
    now: datetime | None = None,
) -> InlineKeyboardMarkup:
    """Quick button-based Chart Preparation Date picker (separate from boarding date)."""
    from datetime import date

    tz = ZoneInfo(tz_name)
    today = (now.astimezone(tz) if now else datetime.now(tz)).date()
    b_date = date.fromisoformat(boarding_date)
    day_before = b_date - timedelta(days=1)

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                f"Day Before Boarding ({day_before.strftime('%d %b')})",
                callback_data=f"cdate:{day_before.isoformat()}",
            ),
            InlineKeyboardButton(
                f"Boarding Day ({b_date.strftime('%d %b')})",
                callback_data=f"cdate:{b_date.isoformat()}",
            ),
        ]
    ]

    seen = {day_before, b_date}
    quick_row: list[InlineKeyboardButton] = []
    for offset, tag in ((-1, "Yesterday"), (0, "Today"), (1, "Tomorrow")):
        d = today + timedelta(days=offset)
        if d in seen:
            continue
        seen.add(d)
        quick_row.append(
            InlineKeyboardButton(
                f"{tag} ({d.strftime('%d %b')})",
                callback_data=f"cdate:{d.isoformat()}",
            )
        )
    if quick_row:
        rows.append(quick_row)

    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="alert:open")])
    return InlineKeyboardMarkup(rows)


def time_picker_keyboard() -> InlineKeyboardMarkup:
    """30-minute interval time-picker buttons (00:00 through 23:30, 48 slots in 4 columns)."""
    slots = [f"{hour:02d}:{minute:02d}" for hour in range(24) for minute in (0, 30)]
    rows: list[list[InlineKeyboardButton]] = []
    for idx in range(0, len(slots), 4):
        row = [
            InlineKeyboardButton(slot, callback_data=f"ctime:{slot}")
            for slot in slots[idx : idx + 4]
        ]
        rows.append(row)
    rows.append([InlineKeyboardButton("⬅️ Change Chart Date", callback_data="alert:pick_time")])
    return InlineKeyboardMarkup(rows)


def tracking_management_keyboard(trackers: list[Tracker]) -> InlineKeyboardMarkup:
    """Inline Pause / Resume / Delete controls for each saved tracker."""
    rows: list[list[InlineKeyboardButton]] = []
    for trk in trackers:
        tag = f"{trk.train_no} ({trk.station_code})"
        action_row: list[InlineKeyboardButton] = []
        if trk.status == TrackerStatus.ACTIVE:
            action_row.append(
                InlineKeyboardButton(
                    f"⏸ Pause {tag}", callback_data=f"trk:pause:{trk.id}"
                )
            )
        elif trk.status == TrackerStatus.PAUSED:
            action_row.append(
                InlineKeyboardButton(
                    f"▶️ Resume {tag}", callback_data=f"trk:resume:{trk.id}"
                )
            )
        action_row.append(
            InlineKeyboardButton(f"🗑 Delete", callback_data=f"trk:delete:{trk.id}")
        )
        rows.append(action_row)
    rows.append([InlineKeyboardButton("🔄 Refresh", callback_data="menu:tracking")])
    return InlineKeyboardMarkup(rows)

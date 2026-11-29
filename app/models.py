"""Domain models for trains, routes, IRCTC chart checks, and persistent trackers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class TrackerStatus(str, Enum):
    """Lifecycle states of a train chart alert tracker."""

    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


@dataclass(frozen=True)
class StationStop:
    """A single station stop on a train route."""

    sequence: int
    code: str
    name: str
    arrival: str = "--"
    departure: str = "--"
    day: int = 1
    halt_minutes: int = 0


@dataclass(frozen=True)
class TrainRoute:
    """Train metadata and ordered list of station stops."""

    train_no: str
    train_name: str
    source_code: str
    source_name: str
    destination_code: str
    destination_name: str
    stations: list[StationStop] = field(default_factory=list)
    provider: str = "erail"


@dataclass(frozen=True)
class ChartCheckResult:
    """Normalized response from IRCTC chart status check."""

    train_no: str
    journey_date: str
    station_code: str
    is_prepared: bool
    status_code: str  # "PREPARED" | "NOT_PREPARED" | "ERROR"
    message: str
    train_name: str | None = None
    chart_one_date: str | None = None
    chart_two_date: str | None = None
    total_coaches: int = 0
    total_vacant_berths: int = 0
    raw_error: str | None = None


@dataclass
class Tracker:
    """Persistent chart alert tracker stored in SQLite."""

    id: int
    chat_id: int
    user_id: int
    train_no: str
    train_name: str
    journey_date: str  # YYYY-MM-DD
    station_code: str
    station_name: str
    status: TrackerStatus
    target_chart_at: datetime | None = None  # timezone-aware IST datetime or None
    chart_time_label: str | None = None  # e.g. "13:00"
    last_checked_at: datetime | None = None
    last_status_message: str | None = None
    consecutive_errors: int = 0
    next_retry_after: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def has_scheduled_time(self) -> bool:
        return self.target_chart_at is not None

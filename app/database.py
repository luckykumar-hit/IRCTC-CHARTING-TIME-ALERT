"""Persistent SQLite storage supporting both local SQLite and Turso Cloud SQLite (/v2/pipeline)."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from app.models import StationStop, Tracker, TrackerStatus, TrainRoute

logger = logging.getLogger(__name__)

_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS trackers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        train_no TEXT NOT NULL,
        train_name TEXT NOT NULL,
        journey_date TEXT NOT NULL,
        station_code TEXT NOT NULL,
        station_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        target_chart_at TEXT,
        chart_time_label TEXT,
        last_checked_at TEXT,
        last_status_message TEXT,
        consecutive_errors INTEGER NOT NULL DEFAULT 0,
        next_retry_after TEXT,
        completed_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(chat_id, train_no, journey_date, station_code)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_trackers_status ON trackers(status)",
    "CREATE INDEX IF NOT EXISTS idx_trackers_chat_status ON trackers(chat_id, status)",
    """
    CREATE TABLE IF NOT EXISTS route_cache (
        train_no TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        fetched_at TEXT NOT NULL
    )
    """,
)


def _to_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat()


def _from_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    return datetime.fromisoformat(raw)


def normalize_turso_pipeline_url(database_url: str) -> str:
    """Convert libsql:// or https:// Turso URL into the /v2/pipeline HTTPS endpoint."""
    url = database_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://") :]
    if not url.endswith("/v2/pipeline"):
        url = f"{url}/v2/pipeline"
    return url


def _encode_turso_arg(value: Any) -> dict[str, Any]:
    if value is None:
        return {"type": "null", "value": None}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": str(value)}
    return {"type": "text", "value": str(value)}


def _decode_turso_cell(cell: dict[str, Any]) -> Any:
    ctype = cell.get("type")
    if ctype == "null":
        return None
    val = cell.get("value")
    if ctype == "integer" and val is not None:
        return int(val)
    if ctype == "float" and val is not None:
        return float(val)
    return val


class _LocalSqliteDriver:
    """Local file or :memory: SQLite driver."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            for stmt in _SCHEMA_STATEMENTS:
                self._conn.execute(stmt)
            self._conn.commit()

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def execute_write(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _TursoHttpDriver:
    """Zero-C-dependency Turso Cloud SQLite driver via Hrana /v2/pipeline HTTP API."""

    def __init__(
        self,
        database_url: str,
        auth_token: str,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.pipeline_url = normalize_turso_pipeline_url(database_url)
        self.auth_token = auth_token.strip()
        self._lock = threading.RLock()
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(timeout=httpx.Timeout(15.0))
        self._init_schema()

    def _run_pipeline(
        self, statements: list[tuple[str, tuple[Any, ...]]]
    ) -> list[dict[str, Any]]:
        requests_payload: list[dict[str, Any]] = [
            {
                "type": "execute",
                "stmt": {
                    "sql": sql,
                    "args": [_encode_turso_arg(v) for v in params],
                },
            }
            for sql, params in statements
        ]
        requests_payload.append({"type": "close"})

        with self._lock:
            resp = self._client.post(
                self.pipeline_url,
                json={"requests": requests_payload},
                headers={
                    "Authorization": f"Bearer {self.auth_token}",
                    "Content-Type": "application/json",
                },
            )
            resp.raise_for_status()
            payload = resp.json()

        results = payload.get("results") or []
        parsed: list[dict[str, Any]] = []
        for entry in results[: len(statements)]:
            if entry.get("type") != "ok":
                err = entry.get("error") or entry
                raise RuntimeError(f"Turso SQL error: {err}")
            parsed.append((entry.get("response") or {}).get("result") or {})
        return parsed

    def _init_schema(self) -> None:
        self._run_pipeline([(stmt, ()) for stmt in _SCHEMA_STATEMENTS])

    @staticmethod
    def _result_to_dicts(result: dict[str, Any]) -> list[dict[str, Any]]:
        cols = [col["name"] for col in (result.get("cols") or [])]
        rows = result.get("rows") or []
        return [
            {col: _decode_turso_cell(cell) for col, cell in zip(cols, row)}
            for row in rows
        ]

    def fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        results = self._run_pipeline([(sql, params)])
        return self._result_to_dicts(results[0])

    def fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.fetch_all(sql, params)
        return rows[0] if rows else None

    def execute_write(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        results = self._run_pipeline([(sql, params)])
        return int(results[0].get("affected_row_count") or 0)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


class TrackerDatabase:
    """Thread-safe repository using Turso Cloud SQLite when configured, else local SQLite."""

    def __init__(
        self,
        db_path: str | Path = "data/chart_alerts.db",
        *,
        turso_url: str = "",
        turso_auth_token: str = "",
        turso_http_client: httpx.Client | None = None,
    ) -> None:
        if turso_url and turso_auth_token:
            self.backend_name = "turso"
            self._driver: _LocalSqliteDriver | _TursoHttpDriver = _TursoHttpDriver(
                turso_url, turso_auth_token, http_client=turso_http_client
            )
            logger.info("Database backend initialized: Turso Cloud SQLite")
        else:
            self.backend_name = "sqlite"
            self._driver = _LocalSqliteDriver(db_path)
            logger.info("Database backend initialized: Local SQLite (%s)", db_path)

    def close(self) -> None:
        self._driver.close()

    @staticmethod
    def _row_to_tracker(row: dict[str, Any]) -> Tracker:
        return Tracker(
            id=int(row["id"]),
            chat_id=int(row["chat_id"]),
            user_id=int(row["user_id"]),
            train_no=str(row["train_no"]),
            train_name=str(row["train_name"]),
            journey_date=str(row["journey_date"]),
            station_code=str(row["station_code"]),
            station_name=str(row["station_name"]),
            status=TrackerStatus(row["status"]),
            target_chart_at=_from_iso(row["target_chart_at"]),
            chart_time_label=row["chart_time_label"],
            last_checked_at=_from_iso(row["last_checked_at"]),
            last_status_message=row["last_status_message"],
            consecutive_errors=int(row["consecutive_errors"] or 0),
            next_retry_after=_from_iso(row["next_retry_after"]),
            completed_at=_from_iso(row["completed_at"]),
            created_at=_from_iso(row["created_at"]),
            updated_at=_from_iso(row["updated_at"]),
        )

    def upsert_tracker(
        self,
        *,
        chat_id: int,
        user_id: int,
        train_no: str,
        train_name: str,
        journey_date: str,
        station_code: str,
        station_name: str,
        target_chart_at: datetime | None = None,
        chart_time_label: str | None = None,
    ) -> Tracker:
        """Create a new active tracker or reactivate/update an existing one for the same trip."""
        now_iso = _to_iso(datetime.now(timezone.utc))
        upper_code = station_code.upper()
        self._driver.execute_write(
            """
            INSERT INTO trackers (
                chat_id, user_id, train_no, train_name, journey_date,
                station_code, station_name, status, target_chart_at,
                chart_time_label, consecutive_errors, next_retry_after,
                completed_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, 0, NULL, NULL, ?, ?)
            ON CONFLICT(chat_id, train_no, journey_date, station_code) DO UPDATE SET
                user_id = excluded.user_id,
                train_name = excluded.train_name,
                station_name = excluded.station_name,
                status = 'active',
                target_chart_at = excluded.target_chart_at,
                chart_time_label = excluded.chart_time_label,
                consecutive_errors = 0,
                next_retry_after = NULL,
                completed_at = NULL,
                updated_at = excluded.updated_at
            """,
            (
                chat_id,
                user_id,
                train_no,
                train_name,
                journey_date,
                upper_code,
                station_name,
                _to_iso(target_chart_at),
                chart_time_label,
                now_iso,
                now_iso,
            ),
        )
        row = self._driver.fetch_one(
            """
            SELECT * FROM trackers
            WHERE chat_id = ? AND train_no = ? AND journey_date = ? AND station_code = ?
            """,
            (chat_id, train_no, journey_date, upper_code),
        )
        assert row is not None
        return self._row_to_tracker(row)

    def get_tracker(self, tracker_id: int, chat_id: int | None = None) -> Tracker | None:
        if chat_id is None:
            row = self._driver.fetch_one(
                "SELECT * FROM trackers WHERE id = ?", (tracker_id,)
            )
        else:
            row = self._driver.fetch_one(
                "SELECT * FROM trackers WHERE id = ? AND chat_id = ?",
                (tracker_id, chat_id),
            )
        return self._row_to_tracker(row) if row else None

    def list_user_trackers(
        self, chat_id: int, include_completed: bool = False
    ) -> list[Tracker]:
        """Return trackers for a Telegram chat ordered by status and creation time."""
        if include_completed:
            rows = self._driver.fetch_all(
                """
                SELECT * FROM trackers
                WHERE chat_id = ?
                ORDER BY
                    CASE status
                        WHEN 'active' THEN 0
                        WHEN 'paused' THEN 1
                        ELSE 2
                    END,
                    journey_date ASC,
                    id DESC
                """,
                (chat_id,),
            )
        else:
            rows = self._driver.fetch_all(
                """
                SELECT * FROM trackers
                WHERE chat_id = ? AND status IN ('active', 'paused')
                ORDER BY
                    CASE status WHEN 'active' THEN 0 ELSE 1 END,
                    journey_date ASC,
                    id DESC
                """,
                (chat_id,),
            )
        return [self._row_to_tracker(r) for r in rows]

    def list_active_trackers(self) -> list[Tracker]:
        """Return all active trackers across all users for background polling."""
        rows = self._driver.fetch_all(
            "SELECT * FROM trackers WHERE status = 'active' ORDER BY id ASC"
        )
        return [self._row_to_tracker(r) for r in rows]

    def set_tracker_status(
        self, tracker_id: int, chat_id: int, status: TrackerStatus
    ) -> Tracker | None:
        now_iso = _to_iso(datetime.now(timezone.utc))
        completed_iso = now_iso if status == TrackerStatus.COMPLETED else None
        changed = self._driver.execute_write(
            """
            UPDATE trackers
            SET status = ?,
                completed_at = COALESCE(?, completed_at),
                next_retry_after = CASE WHEN ? = 'active' THEN NULL ELSE next_retry_after END,
                consecutive_errors = CASE WHEN ? = 'active' THEN 0 ELSE consecutive_errors END,
                updated_at = ?
            WHERE id = ? AND chat_id = ?
            """,
            (
                status.value,
                completed_iso,
                status.value,
                status.value,
                now_iso,
                tracker_id,
                chat_id,
            ),
        )
        if changed == 0:
            return None
        return self.get_tracker(tracker_id, chat_id)

    def mark_completed(self, tracker_id: int, message: str) -> Tracker | None:
        now_iso = _to_iso(datetime.now(timezone.utc))
        self._driver.execute_write(
            """
            UPDATE trackers
            SET status = 'completed',
                last_checked_at = ?,
                last_status_message = ?,
                consecutive_errors = 0,
                next_retry_after = NULL,
                completed_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (now_iso, message, now_iso, now_iso, tracker_id),
        )
        return self.get_tracker(tracker_id)

    def record_poll_outcome(
        self,
        tracker_id: int,
        *,
        checked_at: datetime,
        status_message: str,
        is_error: bool,
        next_retry_after: datetime | None = None,
    ) -> None:
        now_iso = _to_iso(datetime.now(timezone.utc))
        if is_error:
            self._driver.execute_write(
                """
                UPDATE trackers
                SET last_checked_at = ?,
                    last_status_message = ?,
                    consecutive_errors = consecutive_errors + 1,
                    next_retry_after = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    _to_iso(checked_at),
                    status_message,
                    _to_iso(next_retry_after),
                    now_iso,
                    tracker_id,
                ),
            )
        else:
            self._driver.execute_write(
                """
                UPDATE trackers
                SET last_checked_at = ?,
                    last_status_message = ?,
                    consecutive_errors = 0,
                    next_retry_after = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (_to_iso(checked_at), status_message, now_iso, tracker_id),
            )

    def delete_tracker(self, tracker_id: int, chat_id: int) -> bool:
        changed = self._driver.execute_write(
            "DELETE FROM trackers WHERE id = ? AND chat_id = ?",
            (tracker_id, chat_id),
        )
        return changed > 0

    def get_cached_route(
        self, train_no: str, max_age_hours: int = 24
    ) -> TrainRoute | None:
        row = self._driver.fetch_one(
            "SELECT payload_json, fetched_at FROM route_cache WHERE train_no = ?",
            (train_no,),
        )
        if not row:
            return None
        fetched_at = _from_iso(row["fetched_at"])
        if fetched_at is None or datetime.now(timezone.utc) - fetched_at > timedelta(
            hours=max_age_hours
        ):
            return None
        data = json.loads(row["payload_json"])
        return TrainRoute(
            train_no=data["train_no"],
            train_name=data["train_name"],
            source_code=data["source_code"],
            source_name=data["source_name"],
            destination_code=data["destination_code"],
            destination_name=data["destination_name"],
            provider=data.get("provider", "cache"),
            stations=[StationStop(**s) for s in data["stations"]],
        )

    def save_cached_route(self, route: TrainRoute) -> None:
        payload = {
            "train_no": route.train_no,
            "train_name": route.train_name,
            "source_code": route.source_code,
            "source_name": route.source_name,
            "destination_code": route.destination_code,
            "destination_name": route.destination_name,
            "provider": route.provider,
            "stations": [
                {
                    "sequence": s.sequence,
                    "code": s.code,
                    "name": s.name,
                    "arrival": s.arrival,
                    "departure": s.departure,
                    "day": s.day,
                    "halt_minutes": s.halt_minutes,
                }
                for s in route.stations
            ],
        }
        now_iso = _to_iso(datetime.now(timezone.utc))
        self._driver.execute_write(
            """
            INSERT INTO route_cache (train_no, payload_json, fetched_at)
            VALUES (?, ?, ?)
            ON CONFLICT(train_no) DO UPDATE SET
                payload_json = excluded.payload_json,
                fetched_at = excluded.fetched_at
            """,
            (route.train_no, json.dumps(payload), now_iso),
        )

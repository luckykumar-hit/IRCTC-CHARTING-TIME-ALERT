"""Tests for Turso HTTP /v2/pipeline driver and TrackerDatabase integration."""

import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from app.database import TrackerDatabase, normalize_turso_pipeline_url
from app.models import TrackerStatus


def _sqlite_row_to_turso_cell(val):
    if val is None:
        return {"type": "null", "value": None}
    if isinstance(val, int):
        return {"type": "integer", "value": str(val)}
    if isinstance(val, float):
        return {"type": "float", "value": str(val)}
    return {"type": "text", "value": str(val)}


def _decode_turso_arg(arg):
    t = arg["type"]
    v = arg.get("value")
    if t == "null":
        return None
    if t == "integer":
        return int(v)
    if t == "float":
        return float(v)
    return v


def test_normalize_turso_pipeline_url():
    assert (
        normalize_turso_pipeline_url("libsql://chart-bot-user.turso.io")
        == "https://chart-bot-user.turso.io/v2/pipeline"
    )
    assert (
        normalize_turso_pipeline_url("https://chart-bot-user.turso.io/v2/pipeline")
        == "https://chart-bot-user.turso.io/v2/pipeline"
    )


def test_turso_http_driver_round_trip():
    backing = sqlite3.connect(":memory:")
    backing.row_factory = sqlite3.Row

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-turso-token"
        assert str(request.url) == "https://my-db-org.turso.io/v2/pipeline"
        body = json.loads(request.content)
        out_results = []
        for req in body["requests"]:
            if req["type"] == "close":
                out_results.append({"type": "ok", "response": {"type": "close"}})
                continue
            stmt = req["stmt"]
            args = tuple(_decode_turso_arg(a) for a in stmt.get("args", []))
            cur = backing.execute(stmt["sql"], args)
            if cur.description:
                cols = [{"name": d[0], "decltype": None} for d in cur.description]
                rows = [
                    [_sqlite_row_to_turso_cell(cell) for cell in row]
                    for row in cur.fetchall()
                ]
                affected = 0
            else:
                backing.commit()
                cols = []
                rows = []
                affected = cur.rowcount if cur.rowcount != -1 else 0
            out_results.append(
                {
                    "type": "ok",
                    "response": {
                        "type": "execute",
                        "result": {
                            "cols": cols,
                            "rows": rows,
                            "affected_row_count": affected,
                        },
                    },
                }
            )
        return httpx.Response(200, json={"results": out_results})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    db = TrackerDatabase(
        turso_url="libsql://my-db-org.turso.io",
        turso_auth_token="test-turso-token",
        turso_http_client=client,
    )
    assert db.backend_name == "turso"

    ist = ZoneInfo("Asia/Kolkata")
    trk = db.upsert_tracker(
        chat_id=101,
        user_id=202,
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        journey_date="2026-11-30",
        station_code="MMCT",
        station_name="Mumbai Central",
        target_chart_at=datetime(2026, 11, 30, 13, 0, tzinfo=ist),
        chart_time_label="13:00",
    )
    assert trk.status == TrackerStatus.ACTIVE
    assert trk.chart_time_label == "13:00"

    assert len(db.list_active_trackers()) == 1
    db.set_tracker_status(trk.id, 101, TrackerStatus.PAUSED)
    assert db.list_active_trackers() == []
    assert db.delete_tracker(trk.id, 101) is True
    db.close()
    client.close()
    backing.close()

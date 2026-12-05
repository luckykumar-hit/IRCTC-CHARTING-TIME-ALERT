"""End-to-end async workflow tests for all 5 menus, callbacks, and instant worker alerts."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import (
    GAPSEAT_VACANT_URL,
    LASTBERTH_URL,
    RAILRADAR_URL,
    TRAVELADDA_CHART_TIME_URL,
    VACANT_SEAT_URL,
    Settings,
)
from app.database import TrackerDatabase
from app.handlers import BotDependencies, handle_callback_query, handle_text_message
from app.models import ChartCheckResult, StationStop, TrackerStatus, TrainRoute
from app.worker import ChartPollingWorker


class FakeRouteService:
    def __init__(self, route: TrainRoute) -> None:
        self.route = route

    async def get_train_route(self, train_no: str) -> TrainRoute | None:
        if train_no == self.route.train_no:
            return self.route
        return None


class FakeIRCTCClient:
    def __init__(self, prepared: bool = False) -> None:
        self.prepared = prepared
        self.interactive_calls: list[bool] = []
        self.is_ui_priority_active = False

    def mark_ui_activity(self, cooldown_seconds: float = 2.0) -> None:
        pass

    async def check_chart_status(
        self,
        train_no: str,
        journey_date: str,
        station_code: str,
        *,
        interactive: bool = False,
    ) -> ChartCheckResult:
        self.interactive_calls.append(interactive)
        if self.prepared:
            return ChartCheckResult(
                train_no=train_no,
                journey_date=journey_date,
                station_code=station_code,
                is_prepared=True,
                status_code="PREPARED",
                message="Chart is prepared.",
                train_name="NDLS TEJAS RAJ",
                chart_one_date=f"{journey_date} 13:00:00",
                total_coaches=18,
                total_vacant_berths=4,
            )
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="NOT_PREPARED",
            message="Chart not prepared",
        )


class FakeMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies: list[dict] = []
        self.edits: list[dict] = []

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, **kwargs})
        child = FakeMessage(text)
        child.edits = self.edits
        return child

    async def edit_text(self, text: str, **kwargs):
        self.edits.append({"text": text, **kwargs})
        return self


class FakeCallbackQuery:
    def __init__(self, data: str, message: FakeMessage) -> None:
        self.data = data
        self.message = message
        self.answered = False

    async def answer(self):
        self.answered = True

    async def edit_message_text(self, text: str, **kwargs):
        await self.message.edit_text(text, **kwargs)


def _make_context(deps: BotDependencies, user_data: dict | None = None):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"deps": deps}),
        user_data=user_data if user_data is not None else {},
    )


def _sample_route() -> TrainRoute:
    return TrainRoute(
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        source_code="MMCT",
        source_name="Mumbai Central",
        destination_code="NDLS",
        destination_name="New Delhi",
        stations=[
            StationStop(sequence=1, code="MMCT", name="Mumbai Central", departure="17:00"),
            StationStop(sequence=2, code="ST", name="Surat", arrival="19:43", departure="19:48"),
            StationStop(sequence=3, code="NDLS", name="New Delhi", arrival="08:32"),
        ],
    )


@pytest.mark.asyncio
async def test_menus_3_4_5_redirects(tmp_path):
    db = TrackerDatabase(tmp_path / "bot.db")
    deps = BotDependencies(
        settings=Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "bot.db"),
        db=db,
        route_service=FakeRouteService(_sample_route()),
        irctc_client=FakeIRCTCClient(prepared=False),
    )
    ctx = _make_context(deps)
    chat = SimpleNamespace(id=555)
    user = SimpleNamespace(id=555)

    for menu_text, expected_urls in [
        ("Vacant Seat", [VACANT_SEAT_URL, GAPSEAT_VACANT_URL]),
        ("Chart Time & Station", [LASTBERTH_URL, TRAVELADDA_CHART_TIME_URL]),
        ("Train Details", [RAILRADAR_URL]),
    ]:
        msg = FakeMessage(menu_text)
        upd = SimpleNamespace(effective_message=msg, effective_chat=chat, effective_user=user)
        await handle_text_message(upd, ctx)
        assert len(msg.replies) == 1
        markup = msg.replies[0]["reply_markup"]
        urls = [btn.url for row in markup.inline_keyboard for btn in row if btn.url]
        assert urls == expected_urls
    db.close()


@pytest.mark.asyncio
async def test_alert_workflow_prepared_chart_shows_vacant_seat_button(tmp_path):
    db = TrackerDatabase(tmp_path / "bot.db")
    deps = BotDependencies(
        settings=Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "bot.db"),
        db=db,
        route_service=FakeRouteService(_sample_route()),
        irctc_client=FakeIRCTCClient(prepared=True),
    )
    ctx = _make_context(deps)
    chat = SimpleNamespace(id=555)
    user = SimpleNamespace(id=555)

    # 1. Tap Alerts
    m1 = FakeMessage("Alerts")
    await handle_text_message(
        SimpleNamespace(effective_message=m1, effective_chat=chat, effective_user=user),
        ctx,
    )
    assert ctx.user_data["awaiting_train_no"] is True

    # 2. Enter 5-digit train number
    m2 = FakeMessage("12951")
    await handle_text_message(
        SimpleNamespace(effective_message=m2, effective_chat=chat, effective_user=user),
        ctx,
    )
    assert "draft" in ctx.user_data
    date_markup = m2.edits[-1]["reply_markup"]
    date_cb = date_markup.inline_keyboard[0][1].callback_data  # Today
    assert date_cb.startswith("date:")

    # 3. Pick date -> shows station buttons
    q_date = FakeCallbackQuery(date_cb, m2)
    await handle_callback_query(
        SimpleNamespace(callback_query=q_date, effective_chat=chat, effective_user=user),
        ctx,
    )
    stn_markup = m2.edits[-1]["reply_markup"]
    assert stn_markup.inline_keyboard[0][0].callback_data == "stn:MMCT"

    # 4. Pick station -> immediate IRCTC check (prepared) -> Vacant Seat URL
    q_stn = FakeCallbackQuery("stn:MMCT", m2)
    await handle_callback_query(
        SimpleNamespace(callback_query=q_stn, effective_chat=chat, effective_user=user),
        ctx,
    )
    final_edit = m2.edits[-1]
    assert "Chart IS Prepared" in final_edit["text"]
    urls = [b.url for r in final_edit["reply_markup"].inline_keyboard for b in r]
    assert urls == [VACANT_SEAT_URL, GAPSEAT_VACANT_URL]
    db.close()


@pytest.mark.asyncio
async def test_alert_workflow_not_prepared_time_picker_and_worker_notification(tmp_path):
    db = TrackerDatabase(tmp_path / "bot.db")
    irctc = FakeIRCTCClient(prepared=False)
    settings = Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "bot.db")
    deps = BotDependencies(
        settings=settings,
        db=db,
        route_service=FakeRouteService(_sample_route()),
        irctc_client=irctc,
    )
    ctx = _make_context(deps)
    chat = SimpleNamespace(id=777)
    user = SimpleNamespace(id=777)

    # Start flow -> enter 12951 -> pick Tomorrow -> pick MMCT
    await handle_text_message(
        SimpleNamespace(effective_message=FakeMessage("Alerts"), effective_chat=chat, effective_user=user),
        ctx,
    )
    m = FakeMessage("12951")
    await handle_text_message(
        SimpleNamespace(effective_message=m, effective_chat=chat, effective_user=user),
        ctx,
    )
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("date:2026-11-29", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("stn:MMCT", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    assert m.edits[-1]["reply_markup"].inline_keyboard[0][0].callback_data == "alert:open"

    # Tap Add to Alert -> shows 3 options
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("alert:open", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    opts = [
        b.callback_data
        for r in m.edits[-1]["reply_markup"].inline_keyboard
        for b in r
    ]
    assert opts == ["alert:pick_time", "alert:find_chart_time", "alert:no_time"]

    # Check Find Chart Time & Station URLs
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("alert:find_chart_time", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    urls = [
        b.url for r in m.edits[-1]["reply_markup"].inline_keyboard for b in r if b.url
    ]
    assert urls == [LASTBERTH_URL, TRAVELADDA_CHART_TIME_URL]

    # Tap Input Charting Time -> asks for Chart Preparation Date separately from boarding date
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("alert:pick_time", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    cdate_cbs = [
        b.callback_data
        for r in m.edits[-1]["reply_markup"].inline_keyboard
        for b in r
        if b.callback_data.startswith("cdate:")
    ]
    assert "cdate:2026-11-28" in cdate_cbs
    assert "cdate:2026-11-29" in cdate_cbs

    # Choose Day Before Boarding (2026-11-28) as Chart Preparation Date -> shows 48 time slots
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("cdate:2026-11-28", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    time_cbs = [
        b.callback_data
        for r in m.edits[-1]["reply_markup"].inline_keyboard
        for b in r
        if b.callback_data.startswith("ctime:")
    ]
    assert len(time_cbs) == 48

    # Tap 20:00 -> saves tracker with boarding date 2026-11-29 AND chart prep date 2026-11-28 20:00 IST
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("ctime:20:00", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    active = db.list_active_trackers()
    assert len(active) == 1
    assert active[0].journey_date == "2026-11-29"
    assert active[0].chart_time_label == "2026-11-28 20:00"
    assert active[0].target_chart_at is not None
    assert active[0].target_chart_at.strftime("%Y-%m-%d %H:%M") == "2026-11-28 20:00"

    # Menu 2: Tracking Management -> Pause -> Resume
    trk_msg = FakeMessage("Tracking Management")
    await handle_text_message(
        SimpleNamespace(effective_message=trk_msg, effective_chat=chat, effective_user=user),
        ctx,
    )
    assert "ACTIVE" in trk_msg.replies[0]["text"]
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery(f"trk:pause:{active[0].id}", trk_msg),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    assert db.get_tracker(active[0].id).status == TrackerStatus.PAUSED
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery(f"trk:resume:{active[0].id}", trk_msg),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    assert db.get_tracker(active[0].id).status == TrackerStatus.ACTIVE

    # Worker polls while unprepared -> stays active; then chart prepares -> notifies + completes
    fake_bot = SimpleNamespace(send_message=AsyncMock())
    worker = ChartPollingWorker(
        settings=settings, db=db, irctc_client=irctc, bot=fake_bot
    )
    await worker.run_once()
    assert fake_bot.send_message.await_count == 0
    assert len(db.list_active_trackers()) == 1

    irctc.prepared = True
    await worker.run_once()
    assert fake_bot.send_message.await_count == 1
    call_kwargs = fake_bot.send_message.await_args.kwargs
    assert call_kwargs["chat_id"] == 777
    assert "Chart Prepared Alert" in call_kwargs["text"]
    btn_urls = [
        b.url
        for r in call_kwargs["reply_markup"].inline_keyboard
        for b in r
        if b.url
    ]
    assert btn_urls == [VACANT_SEAT_URL, GAPSEAT_VACANT_URL]
    assert db.list_active_trackers() == []
    assert db.get_tracker(active[0].id).status == TrackerStatus.COMPLETED
    db.close()


@pytest.mark.asyncio
async def test_continue_without_time_saves_unscheduled_tracker(tmp_path):
    db = TrackerDatabase(tmp_path / "bot.db")
    deps = BotDependencies(
        settings=Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "bot.db"),
        db=db,
        route_service=FakeRouteService(_sample_route()),
        irctc_client=FakeIRCTCClient(prepared=False),
    )
    ctx = _make_context(deps)
    chat = SimpleNamespace(id=888)
    user = SimpleNamespace(id=888)

    await handle_text_message(
        SimpleNamespace(effective_message=FakeMessage("Alerts"), effective_chat=chat, effective_user=user),
        ctx,
    )
    m = FakeMessage("12951")
    await handle_text_message(
        SimpleNamespace(effective_message=m, effective_chat=chat, effective_user=user),
        ctx,
    )
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("date:2026-11-30", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("stn:ST", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    await handle_callback_query(
        SimpleNamespace(
            callback_query=FakeCallbackQuery("alert:no_time", m),
            effective_chat=chat,
            effective_user=user,
        ),
        ctx,
    )
    active = db.list_active_trackers()
    assert len(active) == 1
    assert active[0].station_code == "ST"
    assert active[0].target_chart_at is None
    assert deps.irctc_client.interactive_calls == [True]
    db.close()


@pytest.mark.asyncio
async def test_background_worker_yields_to_interactive_ui(tmp_path):
    from app.irctc_client import IRCTCChartClient

    db = TrackerDatabase(tmp_path / "yield.db")
    settings = Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "yield.db")
    client = IRCTCChartClient(settings)
    db.upsert_tracker(
        chat_id=100,
        user_id=100,
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        journey_date="2026-11-30",
        station_code="MMCT",
        station_name="Mumbai Central",
    )
    worker = ChartPollingWorker(settings=settings, db=db, irctc_client=client)

    async with client.interactive_priority():
        assert client.is_ui_priority_active is True
        did_poll = await worker.run_once()
        assert did_poll is False

    await client.close()
    db.close()


@pytest.mark.asyncio
async def test_worker_auto_expires_stale_tracker(tmp_path):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    db = TrackerDatabase(tmp_path / "expire.db")
    settings = Settings(telegram_bot_token="x", sqlite_db_path=tmp_path / "expire.db")
    irctc = FakeIRCTCClient(prepared=False)
    fake_bot = SimpleNamespace(send_message=AsyncMock())

    trk = db.upsert_tracker(
        chat_id=999,
        user_id=999,
        train_no="12951",
        train_name="NDLS TEJAS RAJ",
        journey_date="2026-11-29",
        station_code="MMCT",
        station_name="Mumbai Central",
    )
    # Simulate a tracker created well before the journey date
    assert trk.created_at is not None
    future_now = datetime(2026, 12, 5, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    if (future_now - trk.created_at) < timedelta(hours=36):
        future_now = trk.created_at + timedelta(days=3)

    worker = ChartPollingWorker(settings=settings, db=db, irctc_client=irctc, bot=fake_bot)
    did_poll = await worker.run_once(now=future_now)
    assert did_poll is True
    assert irctc.interactive_calls == []  # did not waste an IRCTC request
    assert db.list_active_trackers() == []
    updated = db.get_tracker(trk.id)
    assert updated is not None
    assert updated.status == TrackerStatus.COMPLETED
    assert "Expired" in (updated.last_status_message or "")
    assert fake_bot.send_message.await_count == 1
    db.close()

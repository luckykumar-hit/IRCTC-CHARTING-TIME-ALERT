"""Unit tests for IRCTC payload parsing and eRail route parsing."""

from app.irctc_client import parse_irctc_composition_response, parse_irctc_dev_response
from app.route_service import (
    parse_erail_route_stations,
    parse_erail_train_summary,
    parse_railradar_route_html,
)


def test_parse_irctc_prepared_payload():
    payload = {
        "trainNo": "12951",
        "trainName": "NDLS TEJAS RAJ",
        "chartOneDate": "2026-11-28 13:00:00",
        "cdd": [
            {"coachName": "A1", "classCode": "2A", "vacantBerths": 2},
            {"coachName": "B1", "classCode": "3A", "vacantBerths": 5},
        ],
    }
    res = parse_irctc_composition_response("12951", "2026-11-28", "MMCT", payload)
    assert res.is_prepared is True
    assert res.status_code == "PREPARED"
    assert res.total_coaches == 2
    assert res.total_vacant_berths == 7
    assert res.chart_one_date == "2026-11-28 13:00:00"


def test_parse_irctc_not_prepared_payload():
    # Matches exact live IRCTC response shape
    payload = {
        "trainNo": None,
        "trainName": None,
        "chartOneDate": None,
        "error": "Chart not prepared",
        "chartStatusResponseDto": {
            "chartOneFlag": 0,
            "chartTwoFlag": 0,
            "remoteStationCode": "MMCT",
            "trainStartDate": "2026-11-29",
        },
    }
    res = parse_irctc_composition_response("12951", "2026-11-29", "MMCT", payload)
    assert res.is_prepared is False
    assert res.status_code == "NOT_PREPARED"
    assert "not prepared" in res.message.lower()


def test_parse_erail_summary_and_route():
    summary_raw = (
        "~~~~~~2026-11-25~~~^12951~NDLS TEJAS RAJ~Mumbai Central~MMCT~New Delhi~NDLS~"
        + "~".join(["x"] * 27)
        + "~2633~2~"
    )
    # Build exact field positions: 0=trainNo, 1=name, 2=srcName, 3=srcCode, 4=dstName, 5=dstCode, 33=train_id
    fields = [""] * 35
    fields[0] = "12951"
    fields[1] = "NDLS TEJAS RAJ"
    fields[2] = "Mumbai Central"
    fields[3] = "MMCT"
    fields[4] = "New Delhi"
    fields[5] = "NDLS"
    fields[33] = "2633"
    meta = parse_erail_train_summary("12951", "header^" + "~".join(fields))
    assert meta is not None
    assert meta["train_id"] == "2633"
    assert meta["source_code"] == "MMCT"

    route_raw = (
        "fares#^1~MMCT~Mumbai Central~First~17.00~0~0~1~3~~"
        "^2~ST~Surat~19.43~19.48~5~263~1~1~~"
        "^3~NDLS~New Delhi~08.32~Last~0~1384~2~1~~"
    )
    stops = parse_erail_route_stations(route_raw)
    assert len(stops) == 3
    assert stops[0].code == "MMCT"
    assert stops[0].departure == "17:00"
    assert stops[1].code == "ST"
    assert stops[1].arrival == "19:43"
    assert stops[2].code == "NDLS"
    assert stops[2].day == 2


def test_parse_irctc_dev_prepared_and_unprepared():
    prepared_payload = {
        "success": True,
        "trainNumber": "12557",
        "trainName": "SAPT KRANTI EXP",
        "chartStatus": {
            "isChartPrepared": True,
            "firstChartTime": "2026-10-24 08:40:47",
        },
        "totalVacantBerths": 14,
        "coaches": [{"coach": "A1", "class": "2A", "vacantBerths": 2}],
    }
    res = parse_irctc_dev_response("12557", "2026-10-24", "GKP", prepared_payload)
    assert res.is_prepared is True
    assert res.total_coaches == 1
    assert res.total_vacant_berths == 14
    assert res.chart_one_date == "2026-10-24 08:40:47"

    unprepared_payload = {
        "success": True,
        "chartStatus": {"isChartPrepared": False},
    }
    res2 = parse_irctc_dev_response("12557", "2026-10-25", "GKP", unprepared_payload)
    assert res2.is_prepared is False
    assert res2.status_code == "NOT_PREPARED"


def test_parse_railradar_rsc_html_filters_halts_and_parses_legacy():
    rsc_html = (
        '<script>self.__next_f.push([1,"data:{\\"trainName\\":\\"NDLS TEJAS RAJ\\",'
        '\\"route\\":[{\\"sequence\\":1,\\"station\\":{\\"code\\":\\"MMCT\\",\\"name\\":\\"Mumbai Central\\"},'
        '\\"isHalt\\":true,\\"departure\\":\\"17:00\\",\\"departureDay\\":1},'
        '{\\"sequence\\":2,\\"station\\":{\\"code\\":\\"MX\\",\\"name\\":\\"Mahalakshmi\\"},'
        '\\"isHalt\\":false},'
        '{\\"sequence\\":3,\\"station\\":{\\"code\\":\\"NDLS\\",\\"name\\":\\"New Delhi\\"},'
        '\\"isHalt\\":true,\\"arrival\\":\\"08:32\\",\\"arrivalDay\\":2,\\"haltMinutes\\":0}]}"]);</script>'
    )
    route = parse_railradar_route_html("12951", rsc_html)
    assert route is not None
    assert route.train_name == "NDLS TEJAS RAJ"
    assert [s.code for s in route.stations] == ["MMCT", "NDLS"]
    assert route.stations[0].departure == "17:00"
    assert route.stations[1].arrival == "08:32"
    assert route.stations[1].day == 2

    legacy_html = (
        '{"trainName":"TEST EXP","stops":['
        '{"stationCode":"HWH","stationName":"Howrah Jn"},'
        '{"stationCode":"NDLS","stationName":"New Delhi"}]}'
    )
    legacy_route = parse_railradar_route_html("12301", legacy_html)
    assert legacy_route is not None
    assert [s.code for s in legacy_route.stations] == ["HWH", "NDLS"]


async def test_irctc_client_retries_non_json_and_recovers(monkeypatch):
    from app.config import Settings
    from app.irctc_client import IRCTCChartClient

    class FakeResp:
        def __init__(self, status_code: int, json_data=None, json_exc: Exception | None = None):
            self.status_code = status_code
            self._json_data = json_data
            self._json_exc = json_exc

        def json(self):
            if self._json_exc is not None:
                raise self._json_exc
            return self._json_data

    call_count = 0

    class FakeAsyncSession:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def get(self, url, **kwargs):
            return FakeResp(200, {})

        async def post(self, url, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return FakeResp(200, json_exc=ValueError("<html>blocked</html>"))
            return FakeResp(
                200,
                json_data={
                    "trainNo": "12951",
                    "trainName": "NDLS TEJAS RAJ",
                    "chartOneDate": "2026-12-05 07:00:46",
                    "cdd": [{"coachName": "A1", "vacantBerths": 2}],
                },
            )

        async def close(self):
            pass

    monkeypatch.setattr("app.irctc_client.cffi_requests.AsyncSession", FakeAsyncSession)
    client = IRCTCChartClient(Settings(telegram_bot_token="x"))
    res = await client.check_chart_status("12951", "2026-12-05", "MMCT", interactive=True)
    assert res.is_prepared is True
    assert call_count == 2
    await client.close()

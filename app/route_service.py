"""Live Indian Railways train route lookup via public internet sources + cache."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx

from app.config import Settings
from app.database import TrackerDatabase
from app.models import StationStop, TrainRoute

logger = logging.getLogger(__name__)

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json,text/plain,*/*",
    "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
}


def _format_erail_time(raw: str) -> str:
    val = (raw or "").strip()
    if not val or val in {"First", "Last", "--", "0"}:
        return "--"
    return val.replace(".", ":")


def parse_erail_train_summary(train_no: str, raw_text: str) -> dict[str, str] | None:
    """Parse eRail getTrains.aspx response into train metadata + internal train_id."""
    if not raw_text or "^" not in raw_text:
        return None
    for record in raw_text.split("^")[1:]:
        fields = record.split("~")
        if len(fields) < 34:
            continue
        rec_train_no = fields[0].strip()
        if rec_train_no != train_no:
            continue
        train_id = fields[33].strip()
        if not train_id or not train_id.isdigit():
            continue
        return {
            "train_no": rec_train_no,
            "train_name": fields[1].strip() or f"Train {rec_train_no}",
            "source_name": fields[2].strip(),
            "source_code": fields[3].strip().upper(),
            "destination_name": fields[4].strip(),
            "destination_code": fields[5].strip().upper(),
            "train_id": train_id,
        }
    return None


def parse_erail_route_stations(raw_text: str) -> list[StationStop]:
    """Parse eRail TRAINROUTE response into ordered StationStop objects."""
    if not raw_text or "^" not in raw_text:
        return []
    stations: list[StationStop] = []
    for chunk in raw_text.split("^")[1:]:
        fields = chunk.split("~")
        if len(fields) < 8:
            continue
        seq_raw = fields[0].strip()
        code = fields[1].strip().upper()
        name = fields[2].strip()
        if not seq_raw.isdigit() or not code or not name:
            continue
        halt_raw = fields[5].strip()
        day_raw = fields[7].strip()
        stations.append(
            StationStop(
                sequence=int(seq_raw),
                code=code,
                name=name,
                arrival=_format_erail_time(fields[3]),
                departure=_format_erail_time(fields[4]),
                halt_minutes=int(halt_raw) if halt_raw.isdigit() else 0,
                day=int(day_raw) if day_raw.isdigit() else 1,
            )
        )
    return stations


class RouteLookupService:
    """Fetches train route & boarding stations from public internet sources with caching."""

    def __init__(self, settings: Settings, db: TrackerDatabase | None = None) -> None:
        self.settings = settings
        self.db = db

    async def get_train_route(self, train_no: str) -> TrainRoute | None:
        """Fetch train route from SQLite cache or live internet providers."""
        clean_no = train_no.strip()
        if not re.fullmatch(r"\d{5}", clean_no):
            return None

        if self.db is not None:
            cached = await asyncio.to_thread(
                self.db.get_cached_route, clean_no, 24
            )
            if cached and cached.stations:
                return cached

        route = await self._fetch_from_erail(clean_no)
        if route is None and self.settings.irctc_dev_api_key:
            route = await self._fetch_from_irctc_dev(clean_no)
        if route is None:
            route = await self._fetch_from_railradar_web(clean_no)

        if route is not None and route.stations and self.db is not None:
            await asyncio.to_thread(self.db.save_cached_route, route)
        return route

    async def _fetch_from_erail(self, train_no: str) -> TrainRoute | None:
        timeout = httpx.Timeout(self.settings.http_timeout_seconds)
        try:
            async with httpx.AsyncClient(
                timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True
            ) as client:
                summary_resp = await client.get(
                    "https://erail.in/rail/getTrains.aspx",
                    params={"TrainNo": train_no},
                )
                summary_resp.raise_for_status()
                meta = parse_erail_train_summary(train_no, summary_resp.text)
                if not meta:
                    return None

                route_resp = await client.get(
                    "https://erail.in/data.aspx",
                    params={
                        "Action": "TRAINROUTE",
                        "Data1": meta["train_id"],
                        "Data2": "0",
                        "Cache": "true",
                    },
                    headers={**_DEFAULT_HEADERS, "Referer": "https://erail.in/"},
                )
                route_resp.raise_for_status()
                stations = parse_erail_route_stations(route_resp.text)
                if not stations:
                    return None

                return TrainRoute(
                    train_no=meta["train_no"],
                    train_name=meta["train_name"],
                    source_code=meta["source_code"] or stations[0].code,
                    source_name=meta["source_name"] or stations[0].name,
                    destination_code=meta["destination_code"] or stations[-1].code,
                    destination_name=meta["destination_name"] or stations[-1].name,
                    stations=stations,
                    provider="erail",
                )
        except Exception as exc:
            logger.warning("eRail route lookup failed for %s: %s", train_no, exc)
            return None

    async def _fetch_from_irctc_dev(self, train_no: str) -> TrainRoute | None:
        if not self.settings.irctc_dev_api_key:
            return None
        timeout = httpx.Timeout(self.settings.http_timeout_seconds)
        try:
            async with httpx.AsyncClient(timeout=timeout, headers=_DEFAULT_HEADERS) as client:
                resp = await client.get(
                    f"https://api.irctc.dev/api/v1/trains/{train_no}",
                    headers={"x-api-key": self.settings.irctc_dev_api_key},
                )
                if resp.status_code != 200:
                    return None
                payload: dict[str, Any] = resp.json()
                data = payload.get("data") or payload
                raw_stops = data.get("route") or data.get("stations") or []
                stations: list[StationStop] = []
                for idx, item in enumerate(raw_stops, start=1):
                    code = str(
                        item.get("stationCode") or item.get("code") or ""
                    ).strip().upper()
                    name = str(
                        item.get("stationName") or item.get("name") or code
                    ).strip()
                    if not code:
                        continue
                    stations.append(
                        StationStop(
                            sequence=int(item.get("sequence") or idx),
                            code=code,
                            name=name,
                            arrival=str(item.get("arrivalTime") or item.get("arrival") or "--"),
                            departure=str(item.get("departureTime") or item.get("departure") or "--"),
                            day=int(item.get("day") or 1),
                        )
                    )
                if not stations:
                    return None
                return TrainRoute(
                    train_no=train_no,
                    train_name=str(data.get("trainName") or f"Train {train_no}"),
                    source_code=stations[0].code,
                    source_name=stations[0].name,
                    destination_code=stations[-1].code,
                    destination_name=stations[-1].name,
                    stations=stations,
                    provider="irctc.dev",
                )
        except Exception as exc:
            logger.warning("irctc.dev route lookup failed for %s: %s", train_no, exc)
            return None

    async def _fetch_from_railradar_web(self, train_no: str) -> TrainRoute | None:
        """Fallback parser inspecting RailRadar public JSON-LD / Next.js page payload."""
        timeout = httpx.Timeout(self.settings.http_timeout_seconds)
        try:
            async with httpx.AsyncClient(
                timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True
            ) as client:
                resp = await client.get(f"https://railradar.in/train-status/{train_no}")
                if resp.status_code != 200:
                    return None
                html = resp.text
                # Extract stationCode + stationName pairs embedded in Next.js RSC payload
                pattern = re.compile(
                    r'"stationCode":"([A-Z0-9]{1,6})","stationName":"([^"]+)"'
                )
                seen: set[str] = set()
                stations: list[StationStop] = []
                for idx, (code, name) in enumerate(pattern.findall(html), start=1):
                    if code in seen:
                        continue
                    seen.add(code)
                    stations.append(StationStop(sequence=idx, code=code, name=name))
                if not stations:
                    return None
                name_match = re.search(r'"trainName":"([^"]+)"', html)
                train_name = name_match.group(1) if name_match else f"Train {train_no}"
                return TrainRoute(
                    train_no=train_no,
                    train_name=train_name,
                    source_code=stations[0].code,
                    source_name=stations[0].name,
                    destination_code=stations[-1].code,
                    destination_name=stations[-1].name,
                    stations=stations,
                    provider="railradar",
                )
        except Exception as exc:
            logger.warning("RailRadar fallback lookup failed for %s: %s", train_no, exc)
            return None

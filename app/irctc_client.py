"""Asynchronous IRCTC Online Reservation Charts API client with anti-detect & proxy support."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any

import httpx
from curl_cffi import requests as cffi_requests

from app.config import Settings
from app.models import ChartCheckResult

logger = logging.getLogger(__name__)

_BROWSER_PROFILES = ("chrome", "chrome124", "chrome120", "safari17_0")

_USER_AGENTS = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
)


def parse_irctc_composition_response(
    train_no: str,
    journey_date: str,
    station_code: str,
    payload: dict[str, Any],
) -> ChartCheckResult:
    """Normalize raw JSON from IRCTC /online-charts/api/trainComposition."""
    if not isinstance(payload, dict):
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="ERROR",
            message="Unexpected non-JSON response from IRCTC.",
            raw_error="invalid_payload",
        )

    raw_error = str(payload.get("error") or "").strip()
    dto = payload.get("chartStatusResponseDto") or {}
    chart_one_flag = dto.get("chartOneFlag")
    chart_one_date = payload.get("chartOneDate")
    chart_two_date = payload.get("chartTwoDate")
    cdd = payload.get("cdd")

    if isinstance(cdd, list) and len(cdd) > 0:
        total_vacant = sum(int(c.get("vacantBerths") or 0) for c in cdd if isinstance(c, dict))
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=True,
            status_code="PREPARED",
            message="Chart is prepared.",
            train_name=payload.get("trainName"),
            chart_one_date=str(chart_one_date) if chart_one_date else None,
            chart_two_date=str(chart_two_date) if chart_two_date else None,
            total_coaches=len(cdd),
            total_vacant_berths=total_vacant,
        )

    if chart_one_flag == 1 or (chart_one_date and not raw_error):
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=True,
            status_code="PREPARED",
            message="Chart is prepared.",
            train_name=payload.get("trainName"),
            chart_one_date=str(chart_one_date) if chart_one_date else None,
            chart_two_date=str(chart_two_date) if chart_two_date else None,
        )

    err_lower = raw_error.lower()
    if "not prepared" in err_lower or chart_one_flag == 0:
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="NOT_PREPARED",
            message=raw_error or "Chart not prepared yet.",
            raw_error=raw_error or None,
        )

    if raw_error:
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="ERROR",
            message=raw_error,
            raw_error=raw_error,
        )

    return ChartCheckResult(
        train_no=train_no,
        journey_date=journey_date,
        station_code=station_code,
        is_prepared=False,
        status_code="NOT_PREPARED",
        message="Chart not prepared yet.",
    )


class IRCTCChartClient:
    """Resilient async IRCTC chart checker with browser TLS impersonation, cookies, backoff & proxy support."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._session: cffi_requests.AsyncSession | None = None
        self._session_lock = asyncio.Lock()
        self._warmed_at: float = 0.0
        self._profile_idx = 0
        self._proxy_idx = 0

    @property
    def _charts_home_url(self) -> str:
        return f"{self.settings.irctc_charts_base_url}/"

    @property
    def _composition_url(self) -> str:
        return f"{self.settings.irctc_charts_base_url}/api/trainComposition"

    def _next_proxy(self) -> str | None:
        if not self.settings.proxies:
            return None
        proxy = self.settings.proxies[self._proxy_idx % len(self.settings.proxies)]
        self._proxy_idx += 1
        return proxy

    def _current_profile(self) -> str:
        return _BROWSER_PROFILES[self._profile_idx % len(_BROWSER_PROFILES)]

    async def _reset_session(self) -> None:
        if self._session is not None:
            try:
                await self._session.close()
            except Exception:
                pass
            self._session = None
        self._warmed_at = 0.0
        self._profile_idx += 1

    async def _ensure_session(self, force_warmup: bool = False) -> cffi_requests.AsyncSession:
        async with self._session_lock:
            now = time.monotonic()
            if self._session is None:
                proxy = self._next_proxy()
                proxies = {"http": proxy, "https": proxy} if proxy else None
                self._session = cffi_requests.AsyncSession(
                    impersonate=self._current_profile(),
                    proxies=proxies,
                )
                self._warmed_at = 0.0

            stale = (now - self._warmed_at) > self.settings.session_warmup_ttl_seconds
            if force_warmup or self._warmed_at == 0.0 or stale:
                try:
                    await self._session.get(
                        self._charts_home_url,
                        headers={
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                            "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
                        },
                        timeout=self.settings.http_timeout_seconds,
                    )
                    self._warmed_at = time.monotonic()
                except Exception as exc:
                    logger.debug("IRCTC session warmup note: %s", exc)
            return self._session

    async def close(self) -> None:
        async with self._session_lock:
            await self._reset_session()

    async def check_chart_status(
        self, train_no: str, journey_date: str, station_code: str
    ) -> ChartCheckResult:
        """Query IRCTC trainComposition API with retries, cookie refresh, and jittered backoff."""
        payload = {
            "trainNo": train_no.strip(),
            "jDate": journey_date.strip(),
            "boardingStation": station_code.strip().upper(),
        }
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
            "Content-Type": "application/json",
            "Origin": "https://www.irctc.co.in",
            "Referer": self._charts_home_url,
        }

        last_err: str = "IRCTC request failed."
        attempts = self.settings.max_retries + 1

        for attempt in range(attempts):
            try:
                session = await self._ensure_session(force_warmup=(attempt > 0))
                resp = await session.post(
                    self._composition_url,
                    json=payload,
                    headers=headers,
                    timeout=self.settings.http_timeout_seconds,
                )

                if resp.status_code in (403, 429, 502, 503, 504):
                    last_err = f"IRCTC returned HTTP {resp.status_code}"
                    logger.warning(
                        "IRCTC %s for %s/%s/%s (attempt %d/%d)",
                        resp.status_code,
                        train_no,
                        journey_date,
                        station_code,
                        attempt + 1,
                        attempts,
                    )
                    await self._reset_session()
                elif resp.status_code != 200:
                    last_err = f"IRCTC returned HTTP {resp.status_code}"
                else:
                    data = resp.json()
                    return parse_irctc_composition_response(
                        train_no, journey_date, station_code.upper(), data
                    )
            except Exception as exc:
                last_err = f"IRCTC connection error: {exc}"
                logger.warning(
                    "IRCTC error for %s/%s/%s (attempt %d/%d): %s",
                    train_no,
                    journey_date,
                    station_code,
                    attempt + 1,
                    attempts,
                    exc,
                )
                await self._reset_session()

            if attempt + 1 < attempts:
                delay = min(
                    self.settings.backoff_max_seconds,
                    (1.5 * (2**attempt)) + random.uniform(0.3, 1.2),
                )
                await asyncio.sleep(delay)

        # Optional fallback via irctc.dev if user configured a key
        if self.settings.irctc_dev_api_key:
            dev_res = await self._check_via_irctc_dev(train_no, journey_date, station_code)
            if dev_res is not None:
                return dev_res

        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code.upper(),
            is_prepared=False,
            status_code="ERROR",
            message=last_err,
            raw_error=last_err,
        )

    async def _check_via_irctc_dev(
        self, train_no: str, journey_date: str, station_code: str
    ) -> ChartCheckResult | None:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.http_timeout_seconds),
                headers={"User-Agent": random.choice(_USER_AGENTS)},
            ) as client:
                resp = await client.post(
                    "https://api.irctc.dev/api/v1/chart-vacant",
                    json={
                        "trainNo": train_no,
                        "jDate": journey_date,
                        "boardingStation": station_code.upper(),
                    },
                    headers={"x-api-key": self.settings.irctc_dev_api_key},
                )
                if resp.status_code != 200:
                    return None
                raw = resp.json()
                data = raw.get("data") if isinstance(raw, dict) and "data" in raw else raw
                if isinstance(data, dict):
                    return parse_irctc_composition_response(
                        train_no, journey_date, station_code.upper(), data
                    )
        except Exception as exc:
            logger.debug("irctc.dev fallback failed: %s", exc)
        return None

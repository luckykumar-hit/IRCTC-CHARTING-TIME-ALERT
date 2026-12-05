"""Asynchronous IRCTC Online Reservation Charts API client with anti-detect & proxy support."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from curl_cffi import requests as cffi_requests

from app.config import Settings
from app.models import ChartCheckResult

logger = logging.getLogger(__name__)

_BROWSER_PROFILES = ("chrome124", "chrome120", "chrome", "safari17_0")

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


def parse_irctc_dev_response(
    train_no: str,
    journey_date: str,
    station_code: str,
    payload: dict[str, Any],
) -> ChartCheckResult:
    """Normalize JSON from GET https://api.irctc.dev/api/v1/trains/{trainNo}/chart-vacant."""
    if not isinstance(payload, dict):
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="ERROR",
            message="Invalid irctc.dev response.",
            raw_error="invalid_payload",
        )

    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if "cdd" in data or "chartStatusResponseDto" in data:
        return parse_irctc_composition_response(
            train_no, journey_date, station_code, data
        )

    chart_status = data.get("chartStatus") or {}
    is_prepared = bool(chart_status.get("isChartPrepared"))
    coaches = data.get("coaches") or []
    total_vacant = int(data.get("totalVacantBerths") or 0)
    first_chart_time = chart_status.get("firstChartTime")

    if is_prepared:
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=True,
            status_code="PREPARED",
            message="Chart is prepared.",
            train_name=data.get("trainName"),
            chart_one_date=str(first_chart_time) if first_chart_time else None,
            total_coaches=len(coaches) if isinstance(coaches, list) else 0,
            total_vacant_berths=total_vacant,
        )

    err_msg = str(data.get("error") or data.get("message") or "").strip()
    if data.get("success") is False and err_msg and "not prepared" not in err_msg.lower():
        return ChartCheckResult(
            train_no=train_no,
            journey_date=journey_date,
            station_code=station_code,
            is_prepared=False,
            status_code="ERROR",
            message=err_msg,
            raw_error=err_msg,
        )

    return ChartCheckResult(
        train_no=train_no,
        journey_date=journey_date,
        station_code=station_code,
        is_prepared=False,
        status_code="NOT_PREPARED",
        message=err_msg or "Chart not prepared yet.",
    )


class _SessionLane:
    """Isolated IRCTC session + lock so UI checks never queue behind background polling."""

    def __init__(self, settings: Settings, profile_offset: int = 0) -> None:
        self.settings = settings
        self.session: cffi_requests.AsyncSession | None = None
        self.lock = asyncio.Lock()
        self.warmed_at: float = 0.0
        self.profile_idx = profile_offset
        self.proxy_idx = 0

    def _next_proxy(self) -> str | None:
        if not self.settings.proxies:
            return None
        proxy = self.settings.proxies[self.proxy_idx % len(self.settings.proxies)]
        self.proxy_idx += 1
        return proxy

    def _current_profile(self) -> str:
        return _BROWSER_PROFILES[self.profile_idx % len(_BROWSER_PROFILES)]

    async def _reset_unlocked(self) -> None:
        if self.session is not None:
            try:
                await self.session.close()
            except Exception:
                pass
            self.session = None
        self.warmed_at = 0.0
        self.profile_idx += 1

    async def reset(self) -> None:
        async with self.lock:
            await self._reset_unlocked()

    async def _ensure_session_unlocked(
        self, charts_home_url: str, *, force_warmup: bool = False, timeout: float
    ) -> cffi_requests.AsyncSession:
        now = time.monotonic()
        if self.session is None:
            proxy = self._next_proxy()
            proxies = {"http": proxy, "https": proxy} if proxy else None
            self.session = cffi_requests.AsyncSession(
                impersonate=self._current_profile(),
                proxies=proxies,
            )
            self.warmed_at = 0.0

        stale = (now - self.warmed_at) > self.settings.session_warmup_ttl_seconds
        if force_warmup or self.warmed_at == 0.0 or stale:
            try:
                await self.session.get(
                    charts_home_url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
                    },
                    timeout=timeout,
                )
                self.warmed_at = time.monotonic()
            except Exception as exc:
                logger.debug("IRCTC session warmup note: %s", exc)
        return self.session

    async def post_json(
        self,
        *,
        charts_home_url: str,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        force_warmup: bool,
        timeout: float,
    ) -> tuple[int, Any]:
        """Serialize warmup, POST, and session rotation within this lane."""
        async with self.lock:
            try:
                session = await self._ensure_session_unlocked(
                    charts_home_url, force_warmup=force_warmup, timeout=timeout
                )
                resp = await session.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=timeout,
                )
                if resp.status_code in (403, 429, 502, 503, 504):
                    await self._reset_unlocked()
                    return resp.status_code, None
                if resp.status_code != 200:
                    return resp.status_code, None
                try:
                    return 200, resp.json()
                except Exception as exc:
                    await self._reset_unlocked()
                    raise ValueError(f"IRCTC returned non-JSON response: {exc}") from exc
            except ValueError:
                raise
            except Exception:
                await self._reset_unlocked()
                raise

    async def close(self) -> None:
        async with self.lock:
            await self._reset_unlocked()


class IRCTCChartClient:
    """Async IRCTC chart checker with dedicated high-priority UI lane and yielding background lane."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._ui_lane = _SessionLane(settings, profile_offset=0)
        self._bg_lane = _SessionLane(settings, profile_offset=1)
        self._interactive_inflight = 0
        self._ui_busy_until = 0.0

    @property
    def _charts_home_url(self) -> str:
        return f"{self.settings.irctc_charts_base_url}/"

    @property
    def _composition_url(self) -> str:
        return f"{self.settings.irctc_charts_base_url}/api/trainComposition"

    @property
    def is_ui_priority_active(self) -> bool:
        return self._interactive_inflight > 0 or time.monotonic() < self._ui_busy_until

    def mark_ui_activity(self, cooldown_seconds: float = 2.0) -> None:
        """Signal that interactive UI work is active so background polling yields."""
        self._ui_busy_until = max(
            self._ui_busy_until, time.monotonic() + cooldown_seconds
        )

    @asynccontextmanager
    async def interactive_priority(self) -> AsyncIterator[None]:
        self._interactive_inflight += 1
        self.mark_ui_activity(2.0)
        try:
            yield
        finally:
            self._interactive_inflight = max(0, self._interactive_inflight - 1)
            self.mark_ui_activity(1.5)

    async def close(self) -> None:
        await self._ui_lane.close()
        await self._bg_lane.close()

    async def check_chart_status(
        self,
        train_no: str,
        journey_date: str,
        station_code: str,
        *,
        interactive: bool = False,
    ) -> ChartCheckResult:
        """Query IRCTC trainComposition API; interactive=True bypasses background queue with top priority."""
        if interactive:
            async with self.interactive_priority():
                return await self._execute_chart_check(
                    train_no, journey_date, station_code, interactive=True
                )
        return await self._execute_chart_check(
            train_no, journey_date, station_code, interactive=False
        )

    async def _execute_chart_check(
        self,
        train_no: str,
        journey_date: str,
        station_code: str,
        *,
        interactive: bool,
    ) -> ChartCheckResult:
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

        lane = self._ui_lane if interactive else self._bg_lane
        timeout = (
            min(15.0, max(10.0, self.settings.http_timeout_seconds))
            if interactive
            else self.settings.http_timeout_seconds
        )
        attempts = 3 if interactive else (self.settings.max_retries + 1)
        last_err: str = "IRCTC request failed."

        for attempt in range(attempts):
            if not interactive and attempt > 0 and self.is_ui_priority_active:
                last_err = "Background check yielded to interactive UI priority."
                break
            try:
                status_code, data = await lane.post_json(
                    charts_home_url=self._charts_home_url,
                    url=self._composition_url,
                    payload=payload,
                    headers=headers,
                    force_warmup=(attempt > 0),
                    timeout=timeout,
                )

                if status_code in (403, 429, 502, 503, 504):
                    last_err = f"IRCTC returned HTTP {status_code}"
                    logger.warning(
                        "IRCTC %s [%s] for %s/%s/%s (attempt %d/%d)",
                        status_code,
                        "UI" if interactive else "BG",
                        train_no,
                        journey_date,
                        station_code,
                        attempt + 1,
                        attempts,
                    )
                    if (
                        status_code == 403
                        and self.settings.irctc_dev_api_key
                        and not self.settings.proxies
                    ):
                        # Datacenter IP blocked directly without proxies: switch straight to irctc.dev
                        break
                elif status_code != 200:
                    last_err = f"IRCTC returned HTTP {status_code}"
                else:
                    return parse_irctc_composition_response(
                        train_no, journey_date, station_code.upper(), data
                    )
            except Exception as exc:
                last_err = f"IRCTC connection error: {exc}"
                logger.warning(
                    "IRCTC error [%s] for %s/%s/%s (attempt %d/%d): %s",
                    "UI" if interactive else "BG",
                    train_no,
                    journey_date,
                    station_code,
                    attempt + 1,
                    attempts,
                    exc,
                )

            if attempt + 1 < attempts:
                if interactive:
                    await asyncio.sleep(0.35)
                else:
                    if self.is_ui_priority_active:
                        break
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
                resp = await client.get(
                    f"https://api.irctc.dev/api/v1/trains/{train_no.strip()}/chart-vacant",
                    params={
                        "boardingStation": station_code.upper(),
                        "date": journey_date.strip(),
                        "class": "ALL",
                    },
                    headers={"x-api-key": self.settings.irctc_dev_api_key},
                )
                if resp.status_code != 200:
                    return None
                raw = resp.json()
                if isinstance(raw, dict):
                    return parse_irctc_dev_response(
                        train_no, journey_date, station_code.upper(), raw
                    )
        except Exception as exc:
            logger.debug("irctc.dev fallback failed: %s", exc)
        return None

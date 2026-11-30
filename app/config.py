"""Configuration management loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Exact external redirect URLs required by workflow specifications
VACANT_SEAT_URL = "https://www.trainticketdatecalculator.in/vacant-seat-finder"
GAPSEAT_VACANT_URL = "https://gapseat.in/"
LASTBERTH_URL = "https://lastberth.com"
TRAVELADDA_CHART_TIME_URL = "https://traveladda.in/rail/chart-time"
RAILRADAR_URL = "https://railradar.in/"


def _parse_proxies(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    """Application runtime configuration."""

    telegram_bot_token: str
    sqlite_db_path: Path = Path("data/chart_alerts.db")
    turso_database_url: str = ""
    turso_auth_token: str = ""
    app_timezone: str = "Asia/Kolkata"

    poll_interval_seconds: float = 10.0
    priority_allocation_ratio: float = 0.75
    http_timeout_seconds: float = 15.0
    max_retries: int = 2
    backoff_base_seconds: float = 5.0
    backoff_max_seconds: float = 120.0
    session_warmup_ttl_seconds: int = 900

    irctc_charts_base_url: str = "https://www.irctc.co.in/online-charts"
    proxies: list[str] = field(default_factory=list)

    irctc_dev_api_key: str = ""
    railradar_api_key: str = ""
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> Settings:
        """Load settings from environment variables and optional .env file."""
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)

        poll_interval = float(os.getenv("POLL_INTERVAL_SECONDS", "10"))
        poll_interval = max(3.0, poll_interval)

        priority_ratio = float(os.getenv("PRIORITY_ALLOCATION_RATIO", "0.75"))
        priority_ratio = min(0.99, max(0.50, priority_ratio))

        return cls(
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            sqlite_db_path=Path(os.getenv("SQLITE_DB_PATH", "data/chart_alerts.db")),
            turso_database_url=os.getenv("TURSO_DATABASE_URL", "").strip(),
            turso_auth_token=os.getenv("TURSO_AUTH_TOKEN", "").strip(),
            app_timezone=os.getenv("APP_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
            poll_interval_seconds=poll_interval,
            priority_allocation_ratio=priority_ratio,
            http_timeout_seconds=float(os.getenv("HTTP_TIMEOUT_SECONDS", "15.0")),
            max_retries=max(0, int(os.getenv("MAX_RETRIES", "2"))),
            backoff_base_seconds=float(os.getenv("BACKOFF_BASE_SECONDS", "5.0")),
            backoff_max_seconds=float(os.getenv("BACKOFF_MAX_SECONDS", "120.0")),
            session_warmup_ttl_seconds=int(os.getenv("SESSION_WARMUP_TTL_SECONDS", "900")),
            irctc_charts_base_url=os.getenv(
                "IRCTC_CHARTS_BASE_URL", "https://www.irctc.co.in/online-charts"
            ).rstrip("/"),
            proxies=_parse_proxies(os.getenv("IRCTC_PROXY_URL", "")),
            irctc_dev_api_key=os.getenv("IRCTC_DEV_API_KEY", "").strip(),
            railradar_api_key=os.getenv("RAILRADAR_API_KEY", "").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )

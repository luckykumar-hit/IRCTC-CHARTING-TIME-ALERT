"""Application entrypoint running the Telegram Bot and background IRCTC polling worker."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys

from telegram.ext import Application

from app.config import Settings
from app.database import TrackerDatabase
from app.handlers import BotDependencies, register_handlers
from app.irctc_client import IRCTCChartClient
from app.route_service import RouteLookupService
from app.worker import ChartPollingWorker


async def start_health_server(port: int) -> asyncio.AbstractServer:
    """Minimal HTTP /health endpoint for free PaaS Web Service health checks."""

    async def _handle_client(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            await asyncio.wait_for(reader.read(1024), timeout=2.0)
            body = json.dumps({"status": "ok"}).encode("utf-8")
            response = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                b"Connection: close\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
                + body
            )
            writer.write(response)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(_handle_client, host="0.0.0.0", port=port)
    logging.info("Health check HTTP server listening on 0.0.0.0:%d", port)
    return server


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def build_application(settings: Settings) -> tuple[Application, TrackerDatabase, ChartPollingWorker]:
    """Construct the Telegram Application, SQLite/Turso DB, and background polling worker."""
    db = TrackerDatabase(
        settings.sqlite_db_path,
        turso_url=settings.turso_database_url,
        turso_auth_token=settings.turso_auth_token,
    )
    route_service = RouteLookupService(settings=settings, db=db)
    irctc_client = IRCTCChartClient(settings=settings)
    deps = BotDependencies(
        settings=settings,
        db=db,
        route_service=route_service,
        irctc_client=irctc_client,
    )

    health_server: asyncio.AbstractServer | None = None

    async def _post_init(app: Application) -> None:
        nonlocal health_server
        port_raw = os.getenv("PORT", "").strip() or os.getenv("HEALTH_PORT", "").strip()
        if port_raw.isdigit() and int(port_raw) > 0:
            health_server = await start_health_server(int(port_raw))
        worker.start()

    async def _post_shutdown(app: Application) -> None:
        if health_server is not None:
            health_server.close()
            await health_server.wait_closed()
        await worker.stop()
        await irctc_client.close()
        db.close()

    application = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .concurrent_updates(True)
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)
        .build()
    )

    worker = ChartPollingWorker(
        settings=settings,
        db=db,
        irctc_client=irctc_client,
        bot=application.bot,
    )
    application.bot_data["worker"] = worker

    register_handlers(application, deps)
    return application, db, worker


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)

    if not settings.telegram_bot_token:
        logging.critical(
            "TELEGRAM_BOT_TOKEN is not set. Add your token to .env and restart."
        )
        sys.exit(1)

    application, _, _ = build_application(settings)
    logging.info("Starting IRCTC Chart Alert Bot (polling mode)...")
    application.run_polling(drop_pending_updates=False)


if __name__ == "__main__":
    main()

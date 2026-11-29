"""Tests for the optional HTTP /health server used on free PaaS Web Service tiers."""

import asyncio
import json

import pytest

from app.main import start_health_server


@pytest.mark.asyncio
async def test_health_server_responds_200_ok():
    server = await start_health_server(0)
    try:
        sock = server.sockets[0]
        port = sock.getsockname()[1]

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(1024), timeout=2.0)
        writer.close()
        await writer.wait_closed()

        text = raw.decode("utf-8")
        assert text.startswith("HTTP/1.1 200 OK")
        body = text.split("\r\n\r\n", 1)[1]
        assert json.loads(body) == {"status": "ok"}
    finally:
        server.close()
        await server.wait_closed()

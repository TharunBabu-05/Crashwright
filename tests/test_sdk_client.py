"""The server against the official MCP Python SDK client.

This is the check that matters most: the SDK is written by the protocol's
authors, so if it can initialize, list tools and call them over both transports
and both protocol eras, the wire format is right.
"""
from __future__ import annotations

import sys

import httpx2
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from conftest import FIXTURES, TOKEN

pytestmark = pytest.mark.anyio

STDIO = StdioServerParameters(command=sys.executable, args=["-m", "crashwright", "stdio", "--artifacts", str(FIXTURES)])


@pytest.fixture(params=["asyncio"])
def anyio_backend(request):
    return request.param


async def exercise(session: ClientSession) -> None:
    tools = await session.list_tools()
    names = {t.name for t in tools.tools}
    assert {"map_summary", "map_diff", "map_lookup", "decode_esp_panic", "decode_cortexm_fault"} <= names
    for t in tools.tools:
        assert t.annotations is not None and t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False

    res = await session.call_tool("map_lookup", {"map": "stm32f407_app.map", "addresses": ["0x080003a8", 0x08000a10]})
    assert not res.is_error
    rows = res.structured_content["results"]
    assert rows[0]["symbol"] == "uart_cmd_parse" and rows[0]["offset"] == "+0x4"
    assert rows[1]["symbol"] == "SystemInit"

    bad = await session.call_tool("map_lookup", {"map": "../secret", "addresses": [1]})
    assert bad.is_error
    missing = await session.call_tool("map_summary", {})
    assert missing.is_error

    panic = (FIXTURES / "esp32_panic.txt").read_text()
    res = await session.call_tool("decode_esp_panic", {"text": panic, "map": "esp32_app.map"})
    assert not res.is_error
    assert res.structured_content["cause"]["name"] == "LoadProhibited"
    assert res.structured_content["frames"][0]["symbol"] == "parse_packet"


async def test_stdio_handshake_era() -> None:
    async with stdio_client(STDIO) as (r, w), ClientSession(r, w) as s:
        init = await s.initialize()
        assert init.server_info.name == "crashwright"
        assert init.protocol_version in ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        await exercise(s)


async def test_stdio_stateless_era() -> None:
    async with stdio_client(STDIO) as (r, w), ClientSession(r, w) as s:
        d = await s.discover()
        assert "2026-07-28" in d.supported_versions
        assert "2025-11-25" in d.supported_versions
        await exercise(s)


async def test_http_handshake_era(http_url: str) -> None:
    client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"})
    async with streamable_http_client(http_url, http_client=client) as (r, w, *_), ClientSession(r, w) as s:
        await s.initialize()
        await exercise(s)


async def test_http_stateless_era(http_url: str) -> None:
    client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"})
    async with streamable_http_client(http_url, http_client=client) as (r, w, *_), ClientSession(r, w) as s:
        await s.discover()
        await exercise(s)


async def test_http_rejects_missing_token(http_url: str) -> None:
    client = httpx2.AsyncClient()
    with pytest.raises(BaseException):
        async with streamable_http_client(http_url, http_client=client) as (r, w, *_), ClientSession(r, w) as s:
            await s.initialize()

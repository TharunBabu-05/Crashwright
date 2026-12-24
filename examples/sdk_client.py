"""Talk to Crashwright with the official MCP Python SDK client.

Runs the same three steps (list tools, decode a panic, diff two builds) over
stdio and over HTTP, each in both protocol eras. Run it from the repository root:

    pip install -e . mcp
    python examples/sdk_client.py
"""
from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from crashwright.devserver import make_server
from crashwright.httpapi import HttpConfig
from crashwright.protocol import Server
from crashwright.store import Artifacts, LocalStore

ART = Path(__file__).resolve().parent / "artifacts"
PANIC = (ART / "esp32_panic.txt").read_text()
TOKEN = "demo-token-" + "x" * 20


async def session_steps(s: ClientSession, label: str, era: str) -> None:
    if era == "handshake":
        init = await s.initialize()
        print(f"{label:<24} initialize -> {init.protocol_version}, server {init.server_info.name} {init.server_info.version}")
    else:
        d = await s.discover()
        print(f"{label:<24} server/discover -> supports {d.supported_versions[0]} .. {d.supported_versions[-1]}")
    tools = await s.list_tools()
    ro = sum(1 for t in tools.tools if t.annotations and t.annotations.read_only_hint)
    print(f"{'':<24} tools/list -> {len(tools.tools)} tools, {ro} read-only")
    res = await s.call_tool("decode_esp_panic", {"text": PANIC, "map": "esp32_app.map"})
    frames = " <- ".join(f["symbol"] for f in res.structured_content["frames"])
    print(f"{'':<24} decode_esp_panic -> {res.structured_content['cause']['name']}: {frames}")
    res = await s.call_tool("map_diff", {"before": "gcc_v1.map", "after": "gcc_v2.map", "top": 1})
    top = res.structured_content["by_item"]["top"][0]
    print(f"{'':<24} map_diff -> {top['name']} {top['delta']:+d} bytes")


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=["-m", "crashwright", "stdio", "--artifacts", str(ART)])
    for era in ("handshake", "stateless"):
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await session_steps(s, f"stdio, {era}", era)

    httpd = make_server(Server(Artifacts(LocalStore(ART))), "127.0.0.1", 0, HttpConfig(token=TOKEN))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
    for era in ("handshake", "stateless"):
        client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"})
        async with streamable_http_client(url, http_client=client) as (r, w, *_), ClientSession(r, w) as s:
            await session_steps(s, f"http + token, {era}", era)
    httpd.shutdown()


if __name__ == "__main__":
    asyncio.run(main())

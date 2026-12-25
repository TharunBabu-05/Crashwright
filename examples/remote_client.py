"""Call a deployed Crashwright (Lambda Function URL) with the official MCP SDK client.

    set CRASHWRIGHT_URL=https://xxxx.lambda-url.<region>.on.aws/mcp
    set CRASHWRIGHT_TOKEN=<the value in SSM /crashwright/token>
    python examples/remote_client.py

The panic text is sent in the request; the map files are read by the function from S3.
"""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = os.environ["CRASHWRIGHT_URL"]
TOKEN = os.environ["CRASHWRIGHT_TOKEN"]
PANIC = (Path(__file__).resolve().parent / "artifacts" / "esp32_panic.txt").read_text()


async def run(era: str) -> None:
    client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30)
    async with streamable_http_client(URL, http_client=client) as (r, w, *_), ClientSession(r, w) as s:
        if era == "handshake":
            init = await s.initialize()
            print(f"[{era}] initialize -> {init.protocol_version}")
        else:
            d = await s.discover()
            print(f"[{era}] server/discover -> {d.supported_versions[-1]} supported")
        t0 = time.perf_counter()
        listing = await s.call_tool("list_artifacts", {})
        names = [a["name"] for a in listing.structured_content["artifacts"]]
        print(f"[{era}] list_artifacts -> {names} ({(time.perf_counter() - t0) * 1000:.0f} ms)")
        t0 = time.perf_counter()
        res = await s.call_tool("decode_esp_panic", {"text": PANIC, "map": "esp32_app.map"})
        out = res.structured_content
        frames = " <- ".join(f"{f['symbol']}{f['offset']}" for f in out["frames"])
        print(f"[{era}] decode_esp_panic -> {out['cause']['name']}: {frames} ({(time.perf_counter() - t0) * 1000:.0f} ms)")
        res = await s.call_tool("map_diff", {"before": "gcc_v1.map", "after": "gcc_v2.map", "top": 1})
        top = res.structured_content["by_item"]["top"][0]
        print(f"[{era}] map_diff -> {top['name']} {top['delta']:+d} bytes")


async def main() -> None:
    for era in ("handshake", "stateless"):
        await run(era)


if __name__ == "__main__":
    asyncio.run(main())

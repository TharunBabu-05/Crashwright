"""Command line: run the server over stdio or HTTP, or call a tool directly."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__, render
from .httpapi import HttpConfig
from .protocol import Server
from .store import Artifacts, LocalStore, S3Store
from .tools import TOOLS, call_tool
from .util import ToolError


def _artifacts(args: argparse.Namespace) -> Artifacts:
    if getattr(args, "s3_bucket", None):
        return Artifacts(S3Store(args.s3_bucket, args.s3_prefix or ""))
    return Artifacts(LocalStore(args.artifacts))


def _add_source(p: argparse.ArgumentParser) -> None:
    p.add_argument("--artifacts", default=os.environ.get("CRASHWRIGHT_DIR", "."), help="directory with map files and regmaps (default: the current directory)")
    p.add_argument("--s3-bucket", help="read artifacts from this S3 bucket instead")
    p.add_argument("--s3-prefix", help="key prefix inside the bucket")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="crashwright", description="MCP server for firmware crash debugging.")
    ap.add_argument("--version", action="version", version=f"crashwright {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("stdio", help="serve MCP over stdin/stdout (for Kiro and other local clients)")
    _add_source(p)

    p = sub.add_parser("http", help="serve MCP over HTTP on this machine (development)")
    _add_source(p)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8808)
    p.add_argument("--token-env", help="name of an environment variable holding a bearer token to require")

    sub.add_parser("tools", help="list the tools")

    p = sub.add_parser("panic", help="decode an ESP-IDF panic dump from a file and print it as text")
    _add_source(p)
    p.add_argument("file", help="text file with the panic output ('-' for stdin)")
    p.add_argument("--map", help="map artifact name, to resolve addresses")

    p = sub.add_parser("fault", help="decode Cortex-M fault registers and print them as text")
    _add_source(p)
    p.add_argument("--cfsr", required=True)
    for name in ("hfsr", "mmfar", "bfar", "exc-return", "pc", "lr", "map"):
        p.add_argument(f"--{name}")

    p = sub.add_parser("diff", help="compare two map artifacts and print what changed")
    _add_source(p)
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--top", type=int, default=6)

    p = sub.add_parser("lookup", help="resolve addresses against a map artifact")
    _add_source(p)
    p.add_argument("map")
    p.add_argument("addresses", nargs="+")

    p = sub.add_parser("call", help="call one tool directly and print the JSON result")
    _add_source(p)
    p.add_argument("tool")
    p.add_argument("--args", default="{}", help="tool arguments as a JSON object")

    args = ap.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=os.environ.get("CRASHWRIGHT_LOG", "INFO"), format="%(asctime)s %(levelname)s %(message)s")

    if args.cmd == "tools":
        for t in TOOLS:
            print(f"{t.name:22} {t.title}")
        return 0
    try:
        arts = _artifacts(args)
        if args.cmd == "stdio":
            from .stdio import serve

            serve(Server(arts))
            return 0
        if args.cmd == "http":
            from .devserver import make_server

            token = os.environ.get(args.token_env) if args.token_env else None
            if args.token_env and not token:
                print(f"environment variable {args.token_env} is empty", file=sys.stderr)
                return 2
            httpd = make_server(Server(arts), args.host, args.port, HttpConfig(token=token))
            print(f"crashwright http on http://{args.host}:{args.port}/mcp  (auth: {'bearer token' if token else 'none'})", file=sys.stderr)
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            return 0
        if args.cmd == "panic":
            text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8", errors="replace").read()
            targs = {"text": text, **({"map": args.map} if args.map else {})}
            print(render.panic(call_tool("decode_esp_panic", targs, arts)))
            return 0
        if args.cmd == "fault":
            targs = {k: v for k, v in vars(args).items() if k in ("cfsr", "hfsr", "mmfar", "bfar", "pc", "lr", "map") and v}
            if args.exc_return:
                targs["exc_return"] = args.exc_return
            print(render.fault(call_tool("decode_cortexm_fault", targs, arts)))
            return 0
        if args.cmd == "diff":
            res = call_tool("map_diff", {"before": args.before, "after": args.after, "top": max(1, min(args.top, 50))}, arts)
            print(render.diff(res, args.top))
            return 0
        if args.cmd == "lookup":
            print(render.lookup(call_tool("map_lookup", {"map": args.map, "addresses": args.addresses}, arts)))
            return 0
        if args.cmd == "call":
            try:
                tool_args = json.loads(args.args)
            except json.JSONDecodeError as e:
                print(f"--args is not valid JSON: {e}", file=sys.stderr)
                return 2
            print(json.dumps(call_tool(args.tool, tool_args, arts), indent=2))
            return 0
    except ToolError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

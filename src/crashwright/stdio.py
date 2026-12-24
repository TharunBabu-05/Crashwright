"""stdio transport: one JSON-RPC message per line on stdin, replies on stdout.

stdout carries protocol messages only. Logs go to stderr.
"""
from __future__ import annotations

import json
import sys
from typing import IO

from .protocol import PARSE_ERROR, Server, error_body
from .util import dumps

MAX_LINE_BYTES = 4 * 1024 * 1024


def serve(server: Server, stdin: IO[bytes] | None = None, stdout: IO[bytes] | None = None) -> None:
    rd = stdin if stdin is not None else sys.stdin.buffer
    wr = stdout if stdout is not None else sys.stdout.buffer
    while True:
        line = rd.readline(MAX_LINE_BYTES + 1)
        if not line:
            return  # EOF: the client closed the pipe
        if len(line) > MAX_LINE_BYTES:
            _drain_line(rd, line)
            _send(wr, error_body(-32600, "message too large"))
            continue
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            _send(wr, error_body(PARSE_ERROR, "parse error"))
            continue
        reply = server.handle(msg)
        if reply.body is not None:
            _send(wr, reply.body)


def _drain_line(rd: IO[bytes], first: bytes) -> None:
    # Discard the rest of an oversized line so the next read starts on a message boundary.
    chunk = first
    while chunk and not chunk.endswith(b"\n"):
        chunk = rd.readline(MAX_LINE_BYTES)


def _send(wr: IO[bytes], body: dict) -> None:
    wr.write(dumps(body).encode("ascii") + b"\n")
    wr.flush()

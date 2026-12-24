"""A local HTTP server for development and for the tests. Not for production: use Lambda."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .httpapi import MAX_BODY_BYTES, HttpConfig, handle_http
from .protocol import Server


def make_server(server: Server, host: str, port: int, cfg: HttpConfig) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _run(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            if length > MAX_BODY_BYTES:
                body = b""
                self.close_connection = True
                resp_status = 413
                self._write(resp_status, b'{"error":"body too large"}', {"content-type": "application/json"})
                return
            body = self.rfile.read(length) if length else b""
            resp = handle_http(server, self.command, self.path, dict(self.headers.items()), body, cfg)
            self._write(resp.status, resp.body, resp.headers)

        def _write(self, status: int, body: bytes, headers: dict[str, str]) -> None:
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET = do_DELETE = do_PUT = do_OPTIONS = _run

        def log_message(self, fmt: str, *args: object) -> None:  # keep the console quiet
            pass

    return ThreadingHTTPServer((host, port), Handler)

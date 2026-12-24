"""Streamable HTTP transport as a pure function: request in, response out.

The same function sits behind the AWS Lambda handler and the local
development server, so tests exercise the code that runs in the cloud.
Only POST is served. Both eras are accepted (see :mod:`crashwright.protocol`).
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
from dataclasses import dataclass, field

from .protocol import (
    HANDSHAKE_VERSIONS,
    HEADER_MISMATCH,
    INVALID_REQUEST,
    PARSE_ERROR,
    SUPPORTED_VERSIONS,
    UNSUPPORTED_VERSION,
    Server,
    error_body,
    requested_version,
)
from .util import clean, dumps

MAX_BODY_BYTES = 1024 * 1024
ENDPOINT_PATHS = ("/", "/mcp")


@dataclass(slots=True)
class HttpResponse:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class HttpConfig:
    token: str | None = None  # bearer token; None disables auth (local development only)
    allowed_origins: tuple[str, ...] = ()  # a request with an Origin header must match one of these


def _json(status: int, body: dict, extra: dict[str, str] | None = None) -> HttpResponse:
    h = {"content-type": "application/json"}
    if extra:
        h.update(extra)
    return HttpResponse(status, dumps(body).encode("ascii"), h)


def _decode_name(value: str) -> str | None:
    if value.startswith("=?base64?") and value.endswith("?="):
        try:
            return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return None
    return value


def handle_http(server: Server, method: str, path: str, headers: dict[str, str], body: bytes, cfg: HttpConfig) -> HttpResponse:
    h = {k.lower(): v for k, v in headers.items()}

    if cfg.token is not None:
        auth = h.get("authorization", "")
        scheme, _, supplied = auth.partition(" ")
        ok = scheme.lower() == "bearer" and hmac.compare_digest(supplied.strip().encode("utf-8"), cfg.token.encode("utf-8"))
        if not ok:
            return HttpResponse(401, b'{"error":"unauthorized"}', {"content-type": "application/json", "www-authenticate": "Bearer"})

    origin = h.get("origin")
    if origin is not None and origin not in cfg.allowed_origins:
        return HttpResponse(403, b'{"error":"origin not allowed"}', {"content-type": "application/json"})

    if path.split("?", 1)[0] not in ENDPOINT_PATHS:
        return HttpResponse(404, b'{"error":"not found"}', {"content-type": "application/json"})
    if method.upper() != "POST":
        return HttpResponse(405, b'{"error":"method not allowed"}', {"content-type": "application/json", "allow": "POST"})
    if "application/json" not in h.get("content-type", "").lower():
        return HttpResponse(415, b'{"error":"content-type must be application/json"}', {"content-type": "application/json"})
    if len(body) > MAX_BODY_BYTES:
        return HttpResponse(413, b'{"error":"body too large"}', {"content-type": "application/json"})

    try:
        msg = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _json(400, error_body(PARSE_ERROR, "parse error"))
    if not isinstance(msg, dict):
        return _json(400, error_body(INVALID_REQUEST, "a single JSON-RPC message is required"))

    problem = _check_headers(msg, h)
    if problem is not None:
        return problem

    reply = server.handle(msg)
    if reply.body is None:
        return HttpResponse(202)
    return _json(reply.status, reply.body)


def _check_headers(msg: dict, h: dict[str, str]) -> HttpResponse | None:
    """Header rules for the stateless era, plus the version header of the handshake era."""
    req_id = msg.get("id") if isinstance(msg.get("id"), (str, int)) and not isinstance(msg.get("id"), bool) else None
    hdr_version = h.get("mcp-protocol-version")
    body_version = requested_version(msg)

    if body_version is not None:
        # Stateless era: headers must mirror the body.
        if hdr_version is None:
            return _json(400, error_body(HEADER_MISMATCH, "Header mismatch: MCP-Protocol-Version header is missing", req_id))
        if hdr_version != body_version:
            return _json(
                400,
                error_body(HEADER_MISMATCH, f"Header mismatch: MCP-Protocol-Version header '{clean(hdr_version, 30)}' does not match body '{clean(body_version, 30)}'", req_id),
            )
        method = msg.get("method")
        if isinstance(method, str) and "id" in msg:
            if h.get("mcp-method") != method:
                return _json(400, error_body(HEADER_MISMATCH, "Header mismatch: Mcp-Method header does not match the request body", req_id))
            if method == "tools/call":
                params = msg.get("params")
                name = params.get("name") if isinstance(params, dict) else None
                got = _decode_name(h["mcp-name"]) if "mcp-name" in h else None
                if got is None or got != name:
                    return _json(400, error_body(HEADER_MISMATCH, "Header mismatch: Mcp-Name header does not match the request body", req_id))
        return None

    if hdr_version is not None:
        if hdr_version not in HANDSHAKE_VERSIONS:
            if hdr_version in SUPPORTED_VERSIONS:  # a stateless-era header on a body without _meta
                return _json(400, error_body(HEADER_MISMATCH, "Header mismatch: the body has no protocol version in _meta", req_id))
            return _json(
                400,
                error_body(UNSUPPORTED_VERSION, f"unsupported protocol version {clean(hdr_version, 40)}", req_id, {"supported": list(SUPPORTED_VERSIONS), "requested": clean(hdr_version, 40)}),
            )
    return None

"""AWS Lambda entry point for a Function URL or an API Gateway HTTP API (payload format 2.0).

Configuration comes from environment variables:

* ``CRASHWRIGHT_S3_BUCKET`` and optional ``CRASHWRIGHT_S3_PREFIX``: where the artifacts live.
* ``CRASHWRIGHT_TOKEN_PARAM``: name of an SSM SecureString parameter that holds the bearer token.
* ``CRASHWRIGHT_ALLOWED_ORIGINS``: comma separated browser origins to accept (default none).

If no token can be loaded the handler refuses every request. It never runs open.
"""
from __future__ import annotations

import base64
import logging
import os
import time
from typing import Any

from .httpapi import HttpConfig, HttpResponse, handle_http
from .protocol import Server
from .store import Artifacts, S3Store

log = logging.getLogger("crashwright")
log.setLevel(logging.INFO)

TOKEN_TTL_SECONDS = 300

_server: Server | None = None
_token: tuple[float, str] | None = None
_ssm: Any = None


def _get_server() -> Server:
    global _server
    if _server is None:
        bucket = os.environ.get("CRASHWRIGHT_S3_BUCKET", "")
        _server = Server(Artifacts(S3Store(bucket, os.environ.get("CRASHWRIGHT_S3_PREFIX", ""))))
    return _server


def _get_token() -> str | None:
    """Read the bearer token from SSM, cached for a few minutes so rotation takes effect without a redeploy."""
    global _token, _ssm
    now = time.monotonic()
    if _token is not None and now - _token[0] < TOKEN_TTL_SECONDS:
        return _token[1]
    param = os.environ.get("CRASHWRIGHT_TOKEN_PARAM")
    if not param:
        return None
    if _ssm is None:
        import boto3

        _ssm = boto3.client("ssm")
    value = _ssm.get_parameter(Name=param, WithDecryption=True)["Parameter"]["Value"]
    if len(value) < 16:
        return None  # a short token is a misconfiguration, not a credential
    _token = (now, value)
    return value


def _response(r: HttpResponse) -> dict[str, Any]:
    return {"statusCode": r.status, "headers": r.headers, "body": r.body.decode("utf-8") if r.body else ""}


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    try:
        token = _get_token()
    except Exception:
        log.exception("could not read the token parameter")
        token = None
    if token is None:
        return {"statusCode": 503, "headers": {"content-type": "application/json"}, "body": '{"error":"server is not configured"}'}

    http = event.get("requestContext", {}).get("http", {})
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode("utf-8")
    origins = tuple(o.strip() for o in os.environ.get("CRASHWRIGHT_ALLOWED_ORIGINS", "").split(",") if o.strip())
    cfg = HttpConfig(token=token, allowed_origins=origins)
    try:
        resp = handle_http(_get_server(), http.get("method", "POST"), event.get("rawPath", "/"), event.get("headers") or {}, raw, cfg)
    except Exception:
        log.exception("request failed")
        return {"statusCode": 500, "headers": {"content-type": "application/json"}, "body": '{"error":"internal error"}'}
    return _response(resp)

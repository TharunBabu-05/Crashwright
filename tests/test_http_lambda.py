from __future__ import annotations

import base64
import json
import sys
import urllib.error
import urllib.request

import pytest

from crashwright import lambda_handler
from crashwright.httpapi import MAX_BODY_BYTES, HttpConfig, handle_http
from crashwright.protocol import Server

from conftest import TOKEN

V = "io.modelcontextprotocol/protocolVersion"
META = {V: "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"}, "io.modelcontextprotocol/clientCapabilities": {}}
JSON = {"content-type": "application/json"}
AUTH = {"authorization": f"Bearer {TOKEN}"}
CFG = HttpConfig(token=TOKEN)


def post(server: Server, msg, headers: dict | None = None, cfg: HttpConfig = CFG, path: str = "/mcp", body: bytes | None = None):
    h = {**JSON, **AUTH, **(headers or {})}
    return handle_http(server, "POST", path, h, body if body is not None else json.dumps(msg).encode(), cfg)


def modern_call(name: str = "list_artifacts", args: dict | None = None) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}, "_meta": META}}


def modern_headers(method: str = "tools/call", name: str | None = "list_artifacts") -> dict:
    h = {"mcp-protocol-version": "2026-07-28", "mcp-method": method}
    if name is not None:
        h["mcp-name"] = name
    return h


# ---------------------------------------------------------------- authentication


@pytest.mark.parametrize(
    "auth",
    [None, "", "Bearer", "Bearer ", "Bearer wrong", f"Bearer {TOKEN}x", f"Bearer {TOKEN[:-1]}", f"Basic {TOKEN}", TOKEN, "bearer", f"Bearer  {TOKEN} extra"],
)
def test_bad_credentials_get_401_before_anything_else(server: Server, auth) -> None:
    h = dict(JSON)
    if auth is not None:
        h["authorization"] = auth
    r = handle_http(server, "POST", "/mcp", h, b"{}", CFG)
    assert r.status == 401 and r.headers["www-authenticate"] == "Bearer"
    assert b"stm32" not in r.body and TOKEN.encode() not in r.body


def test_unauthenticated_requests_never_reach_the_tools(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    called = []
    monkeypatch.setattr(server, "handle", lambda m: called.append(m))
    handle_http(server, "POST", "/mcp", JSON, json.dumps(modern_call()).encode(), CFG)
    handle_http(server, "GET", "/nope", {}, b"", CFG)
    assert called == []


def test_good_token_works_case_insensitive_scheme(server: Server) -> None:
    r = post(server, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"authorization": f"bearer {TOKEN}"})
    assert r.status == 200


def test_no_token_configured_means_open_for_local_dev(server: Server) -> None:
    r = handle_http(server, "POST", "/mcp", JSON, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode(), HttpConfig())
    assert r.status == 200


# ---------------------------------------------------------------- origin, path, method, size


def test_browser_origins_are_refused_unless_listed(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert post(server, msg, headers={"origin": "https://evil.example"}).status == 403
    assert post(server, msg, headers={"origin": "null"}).status == 403
    allowed = HttpConfig(token=TOKEN, allowed_origins=("https://ok.example",))
    assert post(server, msg, headers={"origin": "https://ok.example"}, cfg=allowed).status == 200
    assert post(server, msg, headers={"origin": "https://ok.example.evil.example"}, cfg=allowed).status == 403
    assert post(server, msg).status == 200  # no Origin header: a non-browser client


def test_paths_and_methods(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert post(server, msg, path="/").status == 200
    assert post(server, msg, path="/mcp?x=1").status == 200
    assert post(server, msg, path="/admin").status == 404
    for m in ("GET", "DELETE", "PUT", "OPTIONS"):
        r = handle_http(server, m, "/mcp", {**JSON, **AUTH}, b"", CFG)
        assert r.status == 405 and r.headers["allow"] == "POST"


def test_content_type_and_size_and_json(server: Server) -> None:
    assert handle_http(server, "POST", "/mcp", {**AUTH, "content-type": "text/plain"}, b"{}", CFG).status == 415
    assert post(server, None, body=b"x" * (MAX_BODY_BYTES + 1)).status == 413
    assert json.loads(post(server, None, body=b"{not json").body)["error"]["code"] == -32700
    assert post(server, None, body=b"\xff\xfe").status == 400
    assert post(server, None, body=b"[1,2]").status == 400
    assert post(server, None, body=b"123").status == 400


def test_notification_returns_202_and_empty_body(server: Server) -> None:
    r = post(server, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status == 202 and r.body == b""


def test_responses_are_ascii_json(server: Server) -> None:
    r = post(server, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.headers["content-type"] == "application/json"
    r.body.decode("ascii")


# ---------------------------------------------------------------- stateless-era header rules


def test_stateless_request_with_matching_headers(server: Server) -> None:
    r = post(server, modern_call(), headers=modern_headers())
    assert r.status == 200 and json.loads(r.body)["result"]["resultType"] == "complete"


@pytest.mark.parametrize(
    "headers, why",
    [
        ({}, "no headers at all"),
        ({"mcp-method": "tools/call", "mcp-name": "list_artifacts"}, "no version header"),
        ({**modern_headers(), "mcp-protocol-version": "2025-06-18"}, "version header differs from the body"),
        ({**modern_headers(), "mcp-method": "tools/list"}, "method header differs"),
        ({"mcp-protocol-version": "2026-07-28", "mcp-name": "list_artifacts"}, "method header missing"),
        (modern_headers(name=None), "name header missing"),
        (modern_headers(name="map_summary"), "name header differs"),
        (modern_headers(name="=?base64?!!!?="), "name header is bad base64"),
    ],
)
def test_header_mismatch_is_400_with_code_32020(server: Server, headers: dict, why: str) -> None:
    r = post(server, modern_call(), headers=headers)
    assert r.status == 400, why
    err = json.loads(r.body)["error"]
    assert err["code"] == -32020 and "Header mismatch" in err["message"], why


def test_base64_encoded_name_header_is_decoded(server: Server) -> None:
    enc = "=?base64?" + base64.b64encode(b"list_artifacts").decode() + "?="
    assert post(server, modern_call(), headers=modern_headers(name=enc)).status == 200


def test_unsupported_version_is_400_with_supported_list(server: Server) -> None:
    msg = modern_call()
    msg["params"]["_meta"] = {V: "2030-01-01"}
    r = post(server, msg, headers={**modern_headers(), "mcp-protocol-version": "2030-01-01"})
    assert r.status == 400
    err = json.loads(r.body)["error"]
    assert err["code"] == -32022 and "2026-07-28" in err["data"]["supported"]


def test_unknown_method_is_404_in_the_stateless_era(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "resources/list", "params": {"_meta": META}}
    r = post(server, msg, headers=modern_headers("resources/list", None))
    assert r.status == 404 and json.loads(r.body)["error"]["code"] == -32601


# ---------------------------------------------------------------- handshake-era header rules


def test_handshake_era_accepts_a_supported_version_header_or_none(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert post(server, msg).status == 200
    assert post(server, msg, headers={"mcp-protocol-version": "2025-06-18"}).status == 200


def test_handshake_era_rejects_unknown_version_header(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r = post(server, msg, headers={"mcp-protocol-version": "1999-01-01"})
    assert r.status == 400 and json.loads(r.body)["error"]["code"] == -32022


def test_stateless_header_on_a_body_without_meta_is_a_mismatch(server: Server) -> None:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r = post(server, msg, headers={"mcp-protocol-version": "2026-07-28"})
    assert r.status == 400 and json.loads(r.body)["error"]["code"] == -32020


# ---------------------------------------------------------------- a real socket


def test_real_socket_roundtrip(http_url: str) -> None:
    def send(headers: dict, data: bytes = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'):
        rq = urllib.request.Request(http_url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(rq, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    assert send({**JSON, **AUTH})[0] == 200
    assert send(JSON)[0] == 401
    status, body = send({**JSON, **AUTH}, b"{bad")
    assert status == 400 and json.loads(body)["error"]["code"] == -32700
    assert send({**JSON, **AUTH, "Origin": "https://evil.example"})[0] == 403
    status, _ = send({**JSON, **AUTH}, b'{"jsonrpc":"2.0","method":"notifications/initialized"}')
    assert status == 202


# ---------------------------------------------------------------- Lambda handler


class FakeSSM:
    def __init__(self, value: str):
        self.value = value
        self.calls = 0

    def get_parameter(self, Name: str, WithDecryption: bool):  # noqa: N803 - boto3 signature
        self.calls += 1
        assert WithDecryption is True
        return {"Parameter": {"Value": self.value}}


@pytest.fixture()
def lam(monkeypatch: pytest.MonkeyPatch, arts):
    monkeypatch.setattr(lambda_handler, "_server", Server(arts))
    monkeypatch.setattr(lambda_handler, "_token", None)
    ssm = FakeSSM(TOKEN)
    monkeypatch.setattr(lambda_handler, "_ssm", ssm)
    monkeypatch.setenv("CRASHWRIGHT_TOKEN_PARAM", "/crashwright/token")
    monkeypatch.delenv("CRASHWRIGHT_ALLOWED_ORIGINS", raising=False)
    return ssm


def event(msg, headers: dict | None = None, b64: bool = False, method: str = "POST", path: str = "/mcp") -> dict:
    body = json.dumps(msg)
    if b64:
        body = base64.b64encode(body.encode()).decode()
    return {
        "version": "2.0",
        "rawPath": path,
        "headers": {**JSON, **AUTH, **(headers or {})},
        "requestContext": {"http": {"method": method, "path": path}},
        "body": body,
        "isBase64Encoded": b64,
    }


def test_lambda_serves_a_tool_call(lam) -> None:
    out = lambda_handler.handler(event(modern_call("map_lookup", {"map": "stm32f407_app.map", "addresses": ["0x080003a8"]}), modern_headers(name="map_lookup")))
    assert out["statusCode"] == 200 and out["headers"]["content-type"] == "application/json"
    assert json.loads(out["body"])["result"]["structuredContent"]["results"][0]["symbol"] == "uart_cmd_parse"


def test_lambda_decodes_base64_bodies(lam) -> None:
    out = lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}, b64=True))
    assert out["statusCode"] == 200


def test_lambda_rejects_wrong_token_and_wrong_method(lam) -> None:
    assert lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"authorization": "Bearer nope"}))["statusCode"] == 401
    assert lambda_handler.handler(event({}, method="GET"))["statusCode"] == 405


def test_lambda_caches_the_token_for_a_while(lam) -> None:
    for _ in range(3):
        lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}))
    assert lam.calls == 1


def test_lambda_fails_closed_without_a_token(monkeypatch: pytest.MonkeyPatch, lam) -> None:
    monkeypatch.delenv("CRASHWRIGHT_TOKEN_PARAM")
    out = lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}))
    assert out["statusCode"] == 503 and "tools" not in out["body"]


def test_lambda_fails_closed_on_a_short_token(monkeypatch: pytest.MonkeyPatch, lam) -> None:
    lam.value = "short"
    assert lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"authorization": "Bearer short"}))["statusCode"] == 503


def test_lambda_fails_closed_when_ssm_errors(monkeypatch: pytest.MonkeyPatch, lam) -> None:
    def boom(**kw):
        raise RuntimeError("AccessDenied")

    monkeypatch.setattr(lam, "get_parameter", boom)
    out = lambda_handler.handler(event({"jsonrpc": "2.0", "id": 1, "method": "ping"}))
    assert out["statusCode"] == 503 and "AccessDenied" not in out["body"]


def test_lambda_origin_allow_list_from_env(monkeypatch: pytest.MonkeyPatch, lam) -> None:
    ev = event({"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"origin": "https://ok.example"})
    assert lambda_handler.handler(ev)["statusCode"] == 403
    monkeypatch.setenv("CRASHWRIGHT_ALLOWED_ORIGINS", "https://ok.example, https://b.example")
    assert lambda_handler.handler(ev)["statusCode"] == 200

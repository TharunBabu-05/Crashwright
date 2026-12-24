from __future__ import annotations

import io
import json

import pytest

from crashwright import protocol, stdio
from crashwright.protocol import (
    HANDSHAKE_VERSIONS,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    SUPPORTED_VERSIONS,
    UNSUPPORTED_VERSION,
    Server,
)

V = "io.modelcontextprotocol/protocolVersion"
MODERN = "2026-07-28"


def req(method: str, params: dict | None = None, id: int = 1, version: str | None = None) -> dict:
    p = dict(params or {})
    if version:
        p["_meta"] = {V: version, "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"}, "io.modelcontextprotocol/clientCapabilities": {}}
    msg = {"jsonrpc": "2.0", "id": id, "method": method}
    if p:
        msg["params"] = p
    return msg


# ---------------------------------------------------------------- handshake era


@pytest.mark.parametrize("v", HANDSHAKE_VERSIONS)
def test_initialize_echoes_each_handshake_version(server: Server, v: str) -> None:
    r = server.handle(req("initialize", {"protocolVersion": v, "capabilities": {}, "clientInfo": {"name": "c", "version": "1"}}))
    res = r.body["result"]
    assert res["protocolVersion"] == v and res["serverInfo"]["name"] == "crashwright"
    assert res["capabilities"] == {"tools": {"listChanged": False}}
    assert "resultType" not in res and r.era == "handshake"


def test_initialize_with_unknown_version_offers_the_latest_handshake_version(server: Server) -> None:
    for asked in ("1999-01-01", MODERN, "banana"):
        r = server.handle(req("initialize", {"protocolVersion": asked}))
        assert r.body["result"]["protocolVersion"] == HANDSHAKE_VERSIONS[-1]


def test_initialize_requires_a_version(server: Server) -> None:
    r = server.handle(req("initialize", {}))
    assert r.body["error"]["code"] == INVALID_PARAMS


def test_initialize_cannot_be_combined_with_a_stateless_request(server: Server) -> None:
    r = server.handle(req("initialize", {"protocolVersion": "2025-06-18"}, version=MODERN))
    assert r.body["error"]["code"] == INVALID_REQUEST


def test_notifications_get_no_body(server: Server) -> None:
    for m in ("notifications/initialized", "notifications/cancelled", "notifications/whatever"):
        r = server.handle({"jsonrpc": "2.0", "method": m})
        assert r.body is None and r.status == 202


def test_ping_and_tools_list_in_the_handshake_era(server: Server) -> None:
    assert server.handle(req("ping")).body["result"] == {}
    res = server.handle(req("tools/list")).body["result"]
    assert len(res["tools"]) == 8 and "ttlMs" not in res
    t = next(t for t in res["tools"] if t["name"] == "map_diff")
    assert t["annotations"]["readOnlyHint"] is True and set(t["inputSchema"]["required"]) == {"before", "after"}


# ---------------------------------------------------------------- stateless era


def test_discover(server: Server) -> None:
    r = server.handle(req("server/discover", version=MODERN))
    res = r.body["result"]
    assert res["resultType"] == "complete" and res["supportedVersions"] == list(SUPPORTED_VERSIONS)
    assert res["capabilities"] == {"tools": {}}
    assert res["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "crashwright"
    assert isinstance(res["ttlMs"], int) and res["cacheScope"] in ("public", "private")
    assert r.era == "modern"


def test_discover_also_works_without_meta(server: Server) -> None:
    assert "supportedVersions" in server.handle(req("server/discover")).body["result"]


def test_stateless_tools_list_carries_cache_fields(server: Server) -> None:
    res = server.handle(req("tools/list", version=MODERN)).body["result"]
    assert res["resultType"] == "complete" and res["ttlMs"] > 0 and res["cacheScope"] == "public" and len(res["tools"]) == 8


def test_stateless_tools_call_needs_no_handshake(server: Server) -> None:
    r = server.handle(req("tools/call", {"name": "map_lookup", "arguments": {"map": "stm32f407_app.map", "addresses": ["0x080003a8"]}}, version=MODERN))
    res = r.body["result"]
    assert res["resultType"] == "complete" and res["isError"] is False
    assert res["structuredContent"]["results"][0]["symbol"] == "uart_cmd_parse"
    assert json.loads(res["content"][0]["text"]) == res["structuredContent"]


@pytest.mark.parametrize("bad", ["2099-01-01", "2025-06-18", "2024-11-05", "nope"])
def test_unsupported_version_lists_what_is_supported(server: Server, bad: str) -> None:
    r = server.handle(req("tools/list", version=bad))
    err = r.body["error"]
    assert err["code"] == UNSUPPORTED_VERSION == -32022
    assert err["data"]["supported"] == list(SUPPORTED_VERSIONS) and err["data"]["requested"] == bad
    assert r.status == 400 and r.body["id"] == 1


def test_unknown_method_in_each_era(server: Server) -> None:
    modern = server.handle(req("resources/list", version=MODERN))
    assert modern.body["error"]["code"] == METHOD_NOT_FOUND and modern.status == 404
    legacy = server.handle(req("resources/list"))
    assert legacy.body["error"]["code"] == METHOD_NOT_FOUND and legacy.status == 200  # a 404 would read as 'session gone'


# ---------------------------------------------------------------- tools/call results


def test_tool_errors_are_results_not_protocol_errors(server: Server) -> None:
    r = server.handle(req("tools/call", {"name": "map_summary", "arguments": {"map": "../etc/passwd"}}))
    res = r.body["result"]
    assert res["isError"] is True and "invalid artifact name" in res["content"][0]["text"]
    assert "structuredContent" not in res


def test_unknown_tool_is_invalid_params(server: Server) -> None:
    r = server.handle(req("tools/call", {"name": "format_disk", "arguments": {}}))
    assert r.body["error"]["code"] == INVALID_PARAMS


@pytest.mark.parametrize("params", [{}, {"name": 5}, {"name": "map_summary", "arguments": [1]}])
def test_bad_tools_call_params(server: Server, params: dict) -> None:
    assert server.handle(req("tools/call", params)).body["error"]["code"] == INVALID_PARAMS


def test_null_arguments_mean_empty(server: Server) -> None:
    r = server.handle(req("tools/call", {"name": "list_artifacts", "arguments": None}))
    assert r.body["result"]["isError"] is False


def test_internal_errors_do_not_leak_details(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("secret path C:/Users/x/.aws/credentials")

    monkeypatch.setattr(protocol, "call_tool", boom)
    r = server.handle(req("tools/call", {"name": "map_summary", "arguments": {"map": "a"}}))
    assert r.body["error"]["code"] == INTERNAL_ERROR and "secret" not in json.dumps(r.body)


def test_unreadable_artifact_does_not_leak_the_os_error(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a, **k):
        raise PermissionError("[Errno 13] C:/very/private/path")

    monkeypatch.setattr(protocol, "call_tool", boom)
    res = server.handle(req("tools/call", {"name": "map_summary", "arguments": {"map": "a"}})).body["result"]
    assert res["isError"] is True and "private" not in json.dumps(res)


def test_logs_carry_the_tool_name_but_never_the_arguments(server: Server, caplog: pytest.LogCaptureFixture) -> None:
    secret = "SECRET-PANIC-TEXT-0123"
    with caplog.at_level("DEBUG", logger="crashwright"):
        server.handle(req("tools/call", {"name": "decode_esp_panic", "arguments": {"text": secret}}))
        server.handle(req("tools/call", {"name": "map_summary", "arguments": {"map": "../" + secret}}))
    assert "tool=decode_esp_panic" in caplog.text and "tool=map_summary" in caplog.text
    assert secret not in caplog.text


# ---------------------------------------------------------------- malformed messages


@pytest.mark.parametrize(
    "msg",
    [
        [],
        [req("ping")],
        "ping",
        42,
        None,
        {"id": 1, "method": "ping"},
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": 5},
        {"jsonrpc": "2.0", "id": True, "method": "ping"},
        {"jsonrpc": "2.0", "id": [1], "method": "ping"},
        {"jsonrpc": "2.0", "id": 1.5, "method": "ping"},
    ],
)
def test_malformed_messages_get_an_error_not_an_exception(server: Server, msg) -> None:
    r = server.handle(msg)
    assert r.body["error"]["code"] == INVALID_REQUEST and r.status == 400


def test_params_must_be_an_object(server: Server) -> None:
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": [1]})
    assert r.body["error"]["code"] == INVALID_PARAMS


def test_responses_from_the_client_are_ignored(server: Server) -> None:
    assert server.handle({"jsonrpc": "2.0", "id": 9, "result": {}}).body is None


def test_string_ids_are_echoed(server: Server) -> None:
    assert server.handle(req("ping", id="abc")).body["id"] == "abc"  # type: ignore[arg-type]


# ---------------------------------------------------------------- stdio framing


def run_stdio(server: Server, data: bytes) -> list[dict]:
    out = io.BytesIO()
    stdio.serve(server, io.BytesIO(data), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_stdio_roundtrip(server: Server) -> None:
    lines = b"\n".join(json.dumps(m).encode() for m in (req("ping", id=1), {"jsonrpc": "2.0", "method": "notifications/initialized"}, req("tools/list", id=2))) + b"\n"
    out = run_stdio(server, lines)
    assert [o["id"] for o in out] == [1, 2] and len(out[1]["result"]["tools"]) == 8


def test_stdio_survives_garbage_and_blank_lines(server: Server) -> None:
    data = b"\n   \nnot json\n\xff\xfe\n" + json.dumps(req("ping", id=5)).encode() + b"\n"
    out = run_stdio(server, data)
    assert [o.get("id") for o in out] == [None, None, 5]
    assert out[0]["error"]["code"] == protocol.PARSE_ERROR


def test_stdio_oversized_line_is_refused_and_framing_recovers(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stdio, "MAX_LINE_BYTES", 64)
    big = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":"' + b"a" * 500 + b'"}}\n'
    out = run_stdio(server, big + json.dumps(req("ping", id=2)).encode() + b"\n")
    assert out[0]["error"]["code"] == INVALID_REQUEST and out[-1]["id"] == 2 and len(out) == 2


def test_stdio_ends_on_eof_without_trailing_newline(server: Server) -> None:
    assert run_stdio(server, json.dumps(req("ping", id=3)).encode())[0]["id"] == 3


def test_stdout_is_ascii_only(server: Server) -> None:
    out = io.BytesIO()
    msg = req("tools/call", {"name": "map_summary", "arguments": {"map": "caf\u00e9\u202e.map"}})
    stdio.serve(server, io.BytesIO(json.dumps(msg).encode() + b"\n"), out)
    out.getvalue().decode("ascii")

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import FIXTURES


def run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CRASHWRIGHT_LOG": "INFO"}
    return subprocess.run([sys.executable, "-m", "crashwright", *args], capture_output=True, text=True, input=stdin, timeout=60, env=env)


def test_tools_listing() -> None:
    r = run("tools")
    assert r.returncode == 0 and "map_diff" in r.stdout and len(r.stdout.splitlines()) == 8


def test_call_prints_json() -> None:
    r = run("call", "map_lookup", "--artifacts", str(FIXTURES), "--args", json.dumps({"map": "stm32f407_app.map", "addresses": ["0x08000a10"]}))
    assert r.returncode == 0
    assert json.loads(r.stdout)["results"][0]["symbol"] == "SystemInit"


def test_call_reports_errors_without_a_traceback() -> None:
    r = run("call", "map_summary", "--artifacts", str(FIXTURES), "--args", '{"map": "nope.map"}')
    assert r.returncode == 1 and "no such artifact" in r.stderr and "Traceback" not in r.stderr
    r = run("call", "map_summary", "--artifacts", str(FIXTURES), "--args", "{not json")
    assert r.returncode == 2
    r = run("call", "map_summary", "--artifacts", str(FIXTURES / "missing_dir"))
    assert r.returncode == 1 and "does not exist" in r.stderr


def test_stdio_server_process_speaks_json_rpc_on_stdout_only() -> None:
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "decode_cortexm_fault", "arguments": {"cfsr": "0x00000400"}}},
    ]
    r = run("stdio", "--artifacts", str(FIXTURES), stdin="\n".join(json.dumps(m) for m in msgs) + "\n")
    lines = [json.loads(line) for line in r.stdout.splitlines()]
    assert [m["id"] for m in lines] == [1, 2]
    assert lines[1]["result"]["structuredContent"]["cfsr_bits"][0]["name"] == "IMPRECISERR"
    assert "tool=decode_cortexm_fault" in r.stderr  # logs go to stderr, never stdout


def test_stdio_server_exits_cleanly_when_stdin_closes() -> None:
    assert run("stdio", "--artifacts", str(FIXTURES), stdin="").returncode == 0


def test_http_refuses_to_start_with_an_empty_token_variable(monkeypatch) -> None:
    import os

    env = {**os.environ, "CW_TEST_TOKEN": ""}
    r = subprocess.run([sys.executable, "-m", "crashwright", "http", "--artifacts", str(FIXTURES), "--port", "0", "--token-env", "CW_TEST_TOKEN"], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 2 and "empty" in r.stderr


def test_example_mcp_configs_are_valid_and_name_real_tools() -> None:
    from crashwright.tools import BY_NAME

    root = Path(__file__).resolve().parent.parent
    files = list((root / "examples").glob("*.mcp.json"))
    assert len(files) == 2
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        cfg = json.loads(raw)
        for server in cfg["mcpServers"].values():
            assert set(server["autoApprove"]) == set(BY_NAME)  # only read-only tools are auto-approved


def test_panic_command_prints_named_frames() -> None:
    r = run("panic", str(FIXTURES / "esp32_panic.txt"), "--map", "esp32_app.map", "--artifacts", str(FIXTURES))
    assert r.returncode == 0
    assert "LoadProhibited" in r.stdout and "NULL pointer + 0x10" in r.stdout
    assert "#0 0x400d0140  parse_packet+0x38" in r.stdout and "#2 0x400d0030  app_main+0x10" in r.stdout
    assert all(len(line) <= 120 for line in r.stdout.splitlines())


def test_panic_command_reads_stdin_and_handles_nonsense() -> None:
    r = run("panic", "-", "--artifacts", str(FIXTURES), stdin="nothing useful here")
    assert r.returncode == 0 and "no ESP-IDF register dump" in r.stdout


def test_fault_command() -> None:
    r = run("fault", "--cfsr", "0x00020000", "--pc", "0x080003b4", "--map", "stm32f407_app.map", "--artifacts", str(FIXTURES))
    assert r.returncode == 0 and "UFSR.INVSTATE" in r.stdout and "uart_cmd_parse+0x10" in r.stdout
    assert run("fault", "--cfsr", "zzz", "--artifacts", str(FIXTURES)).returncode == 1


def test_diff_and_lookup_commands() -> None:
    r = run("diff", "gcc_v1.map", "gcc_v2.map", "--artifacts", str(FIXTURES))
    assert r.returncode == 0 and "+3072  bufbss" in r.stdout and "crc_lut (new)" in r.stdout
    r = run("lookup", "stm32f407_app.map", "0x08000978", "0x080001fa", "--artifacts", str(FIXTURES))
    assert "sensor_filter+0x0" in r.stdout and "(no symbol)" in r.stdout


def test_template_has_no_wildcard_permissions() -> None:
    text = (Path(__file__).resolve().parent.parent / "template.yaml").read_text()
    assert 'Resource: "*"' not in text and "Resource: '*'" not in text and "Resource: *" not in text
    assert "Action: '*'" not in text and 'Action: "*"' not in text and "Action: *" not in text
    assert "AdministratorAccess" not in text and "ManagedPolicyArns" not in text
    assert "BlockPublicAcls: true" in text and "aws:SecureTransport" in text


def test_example_artifacts_match_the_test_fixtures() -> None:
    root = Path(__file__).resolve().parent.parent
    for p in (root / "examples" / "artifacts").iterdir():
        assert p.read_bytes() == (FIXTURES / p.name).read_bytes(), p.name

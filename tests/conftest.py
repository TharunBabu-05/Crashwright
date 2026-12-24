from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from crashwright.devserver import make_server  # noqa: E402
from crashwright.httpapi import HttpConfig  # noqa: E402
from crashwright.protocol import Server  # noqa: E402
from crashwright.store import Artifacts, LocalStore  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
TOKEN = "t" * 32


@pytest.fixture(scope="session")
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture()
def arts() -> Artifacts:
    return Artifacts(LocalStore(FIXTURES))


@pytest.fixture()
def server(arts: Artifacts) -> Server:
    return Server(arts)


@pytest.fixture()
def http_url(arts: Artifacts):
    """A real HTTP server on localhost that requires a bearer token."""
    httpd = make_server(Server(arts), "127.0.0.1", 0, HttpConfig(token=TOKEN))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
    httpd.shutdown()
    httpd.server_close()

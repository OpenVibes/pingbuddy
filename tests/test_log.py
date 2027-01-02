"""What the server writes into its log: every request, and nothing in it that would let a reader of the log in."""

from __future__ import annotations

import http.client
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

SECRET = "q7" * 16
ASKED = (          # method, address, the same address in the log
    ("POST", "/api/v1/events/7/pbe_{s}", "/api/v1/events/7/***"),
    ("GET", "/api/v1/auth/sso/callback?code={s}&state={s}", "/api/v1/auth/sso/callback?code=***&state=***"),
    ("GET", "/api/v1/health?wait=25&x=pbk_{s}&c%6fde={s}", "/api/v1/health?wait=25&x=pbk_***&c%6fde=***"),
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ask(port: int, method: str, address: str) -> int:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        c.request(method, address)
        return c.getresponse().status
    finally:
        c.close()


def test_no_secret_reaches_the_log(tmp_path: Path) -> None:
    """A real server as it runs in its container, with everything it writes."""
    port, log = _free_port(), tmp_path / "log"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PINGBUDDY_", "SSO_", "NOTIFY_"))}
    env |= {"PINGBUDDY_DATA": str(tmp_path / "data"), "PINGBUDDY_BIND": "127.0.0.1", "PINGBUDDY_PORT": str(port)}
    with log.open("wb") as out:
        server = subprocess.Popen([sys.executable, "-m", "pingbuddy_server.cli", "serve"], stdout=out, stderr=subprocess.STDOUT, env=env)
    try:
        for _ in range(300):
            try:
                _ask(port, "GET", "/api/v1/health")
                break
            except OSError:
                time.sleep(0.1)
        answers = [_ask(port, method, address.format(s=SECRET)) for method, address, _ in ASKED]
    finally:
        server.terminate()
        server.wait(20)

    lines = log.read_text()
    assert SECRET not in lines, "a secret is in the log"
    for (method, _, shown), status in zip(ASKED, answers):          # every request still has its line, with who asked and what came of it
        assert re.search(rf'INFO: +127\.0\.0\.1:\d+ - "{method} {re.escape(shown)} HTTP/1\.1" {status}\b', lines), f"no line for {shown}"
    assert f"Uvicorn running on http://127.0.0.1:{port}" in lines

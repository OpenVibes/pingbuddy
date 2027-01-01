"""How PingBuddy works, for test_accounts_kit.py."""

from __future__ import annotations

from conftest import settings
from pingbuddy_server import access
from pingbuddy_server.app import create_app
from pingbuddy_server.sso import SsoSettings

HEADER, SCHEME, RULES = "X-PingBuddy", "com.openvibes.pingbuddy", access.RULES
KEY = {"name": "agent", "scope": "full"}
PEOPLE = "/app/#/settings/people"
ACCOUNT = "/app/#/settings/account"
V = "/api/v1"

PROBES = {
    "see": [
        ("GET", f"{V}/today", None),
        ("GET", f"{V}/tasks", None),
        ("GET", f"{V}/runs", None),
        ("GET", f"{V}/agents", None),
        ("GET", f"{V}/pings", None),
        ("GET", f"{V}/pings/digest/preview", None),
        ("GET", f"{V}/settings", None),
        ("GET", f"{V}/runners", None),
        ("GET", f"{V}/activity", None),
        ("GET", f"{V}/changes", None),
        ("POST", f"{V}/schedule/preview", {"schedule": {"kind": "manual"}}),
        ("POST", f"{V}/schedule/parse", {"text": "daily at 9"}),
    ],
    "run": [
        ("POST", f"{V}/tasks", {"title": "probe", "prompt": "p"}),
        ("POST", f"{V}/agents", {"name": "probe-agent"}),
        ("POST", f"{V}/tasks/1/run", {}),
        ("POST", f"{V}/tasks/1/pause", {}),
        ("POST", f"{V}/runs/1/stop", {}),
        ("POST", f"{V}/activity/1/undo", {}),
    ],
    "agents": [
        ("GET", f"{V}/keys", None),
    ],
}

TOOLS = {
    "see": [("overview", {}), ("list_tasks", {}), ("list_pings", {})],
    "run": [("create_task", {"title": "probe", "prompt": "p"})],
}

PUBLIC = (
    "* ",                  # the landing page, same for everybody
    "* /app",               # the web app and its assets, same for everybody
    "GET /app",             # redirect to /app/
    "GET /runner.py",       # public runner Python script, same for everybody, no secrets
)


def make(tmp_path, sso_url):
    return create_app(settings(tmp_path, sso=SsoSettings(sso_url, "pingbuddy")))

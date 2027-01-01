"""PingBuddy-specific account, runner, webhook, admin and CLI tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pingbuddy_server.app import create_app
from pingbuddy_server.cli import main as cli_main

from .conftest import API, OWNER, bearer, new_task, settings

PW = "correct-horse-2"


def _browser(app):
    return TestClient(app, headers={"X-PingBuddy": "1"}, follow_redirects=False)


def _register(app, email, password=PW):
    c = _browser(app)
    r = c.post(API + "/auth/register", json={"email": email, "password": password, "name": email.split("@")[0]})
    assert r.status_code == 200, r.text
    return c


def test_shared_workspace_with_see_and_run_rights(app):
    owner = _register(app, OWNER["email"], OWNER["password"])
    viewer = _register(app, "viewer@example.com")
    worker = _register(app, "worker@example.com")
    vid = viewer.get(API + "/auth/me").json()["user"]["id"]
    wid = worker.get(API + "/auth/me").json()["user"]["id"]

    # New accounts start with nothing switched on.
    assert viewer.get(API + "/auth/me").json()["user"]["features"] == []
    assert viewer.get(API + "/tasks").status_code == 403

    task = new_task(owner, title="Owner task")

    # Viewer gets `see`: sees the shared workspace, cannot change or run tasks, cannot make keys.
    assert owner.patch(API + f"/users/{vid}", json={"features": ["see"]}).status_code == 200
    assert [t["title"] for t in viewer.get(API + "/tasks").json()["tasks"]] == ["Owner task"]
    assert viewer.post(API + "/tasks", json={"title": "Nope", "prompt": "p"}).status_code == 403
    assert viewer.post(API + f"/tasks/{task['id']}/run", json={}).status_code == 403
    assert viewer.post(API + "/runner/next", json={"name": "pc", "agents": ["claude"], "slots": 1, "busy": 0, "version": "t"}).status_code == 403
    assert viewer.get(API + "/keys").status_code == 403
    assert viewer.patch(API + "/settings", json={"paused": True}).status_code == 403
    assert viewer.post(API + "/pings/digest/send").status_code == 403

    # Worker gets `run` + `agents`: can create/run tasks and make read/full keys, NOT runner keys or admin settings.
    assert owner.patch(API + f"/users/{wid}", json={"features": ["run", "agents"]}).status_code == 200
    assert worker.post(API + "/tasks", json={"title": "Worker task", "prompt": "p"}).status_code == 200
    assert worker.post(API + "/keys", json={"name": "k", "scope": "full"}).status_code == 200
    assert worker.post(API + "/keys", json={"name": "r", "scope": "runner"}).status_code == 403
    assert worker.patch(API + "/settings", json={"paused": True}).status_code == 403
    assert worker.post(API + "/pings/digest/send").status_code == 403


def test_runner_key_and_webhook_keep_working_and_block_stops_runner(app):
    owner = _register(app, OWNER["email"], OWNER["password"])
    rkey = owner.post(API + "/keys", json={"name": "pc runner", "scope": "runner"}).json()["token"]
    task = new_task(owner)
    url = owner.post(API + f"/tasks/{task['id']}/event-token").json()["event_url"]

    # Webhook uses its own event secret, no account or CSRF header required.
    plain = TestClient(app, follow_redirects=False)
    assert plain.post(url, json={"hello": "world"}).status_code == 202

    # Runner key claims and finishes the run, and sends heartbeats.
    rh = bearer(rkey)
    assert plain.post(API + "/runner/heartbeat", json={"name": "pc", "sessions": []}, headers=rh).status_code == 200
    got = plain.post(API + "/runner/next", json={"name": "pc", "agents": ["claude"], "slots": 1, "busy": 0, "version": "t"}, headers=rh).json()
    assert got["run"]["id"] == 1
    assert plain.post(API + "/runner/runs/1/finish", json={"status": "done"}, headers=rh | {"X-PingBuddy-Lease": got["lease"]}).status_code == 200

    # A promoted admin's runner key stops working if the admin is later demoted and blocked.
    member = _register(app, "adm@example.com")
    mid = member.get(API + "/auth/me").json()["user"]["id"]
    assert owner.patch(API + f"/users/{mid}", json={"role": "admin"}).status_code == 200
    assert member.patch(API + "/settings", json={"paused": True}).status_code == 200
    assert member.post(API + "/settings/mail/test").status_code == 200
    assert member.post(API + "/pings/digest/send").status_code == 200
    mrk = member.post(API + "/keys", json={"name": "m runner", "scope": "runner"}).json()["token"]
    assert plain.post(API + "/runner/heartbeat", json={"name": "m", "sessions": []}, headers=bearer(mrk)).status_code == 200
    assert owner.patch(API + f"/users/{mid}", json={"status": "blocked"}).status_code == 200
    assert plain.post(API + "/runner/heartbeat", json={"name": "m", "sessions": []}, headers=bearer(mrk)).status_code == 401


def test_agent_key_cannot_manage_account_or_keys(app):
    owner = _register(app, OWNER["email"], OWNER["password"])
    key = owner.post(API + "/keys", json={"name": "agent", "scope": "full"}).json()["token"]
    kc = TestClient(app, headers=bearer(key), follow_redirects=False)
    assert kc.get(API + "/auth/me").status_code == 200
    assert kc.patch(API + "/auth/me", json={"name": "X"}).status_code == 403
    assert kc.post(API + "/auth/password", json={"current": OWNER["password"], "new": "new-password-9"}).status_code == 403
    assert kc.post(API + "/auth/logout-all", json={}).status_code == 403
    assert kc.get(API + "/keys").status_code == 403
    assert kc.post(API + "/keys", json={"name": "sub", "scope": "full"}).status_code == 403
    assert kc.delete(API + "/keys/1").status_code == 403


def test_registration_closed_stops_new_accounts(tmp_path, clock):
    app = create_app(settings(tmp_path, registration="closed"), now=clock)
    _register(app, OWNER["email"], OWNER["password"])
    c = _browser(app)
    assert c.get(API + "/auth/state").json()["registration_open"] is False
    assert c.post(API + "/auth/register", json={"email": "two@example.com", "password": PW}).status_code == 403


def test_cli_admin_commands(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    monkeypatch.setenv("PINGBUDDY_DATA", str(data))
    app = create_app(settings(tmp_path, run_background=False))
    app.state.auth.register(OWNER["email"], OWNER["password"], "Owner")
    app.state.auth.register("second@example.com", PW, "Second")

    assert cli_main(["admin", "list"]) == 0
    out = capsys.readouterr().out
    assert "owner" in out and "second@example.com" in out

    assert cli_main(["admin", "allow", "second@example.com", "see"]) == 0
    assert app.state.people.can(app.state.auth.find_user("second@example.com"), "see")
    assert not app.state.people.can(app.state.auth.find_user("second@example.com"), "run")

    assert cli_main(["admin", "give", "second@example.com", "--old", "member"]) == 0
    assert app.state.auth.find_user("second@example.com")["role"] == "owner"
    assert app.state.auth.find_user(OWNER["email"])["role"] == "member"


def test_outside_routes_are_safe(app):
    plain = TestClient(app, follow_redirects=False)
    r = plain.get("/runner.py")
    assert r.status_code == 200 and "def main" in r.text
    assert plain.get("/app").status_code in (307, 308)

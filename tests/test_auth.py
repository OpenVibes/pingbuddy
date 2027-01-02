from fastapi.testclient import TestClient

from pingbuddy_server.app import create_app

from .conftest import API, OWNER, bearer, make_key, new_task, settings

READS = [
    ("GET", "/auth/me", None), ("GET", "/keys", None), ("GET", "/today", None), ("GET", "/tasks", None),
    ("GET", "/tasks/1", None), ("GET", "/runs", None), ("GET", "/runs/1", None), ("GET", "/runs/1/events", None),
    ("GET", "/settings", None), ("GET", "/runners", None), ("GET", "/activity", None),
]
WRITES = [
    ("PATCH", "/auth/me", {"name": "Me"}), ("POST", "/keys", {"name": "x"}), ("DELETE", "/keys/9999", None),
    ("POST", "/tasks", {"title": "T", "prompt": "P"}), ("PATCH", "/tasks/1", {"title": "T2"}),
    ("POST", "/tasks/1/run", {}), ("POST", "/tasks/1/pause", {}), ("POST", "/tasks/1/resume", {}),
    ("POST", "/tasks/1/event-token", {}), ("DELETE", "/tasks/1/event-token", None),
    ("POST", "/schedule/preview", {"schedule": {"kind": "manual"}}), ("POST", "/schedule/parse", {"text": "daily at 9"}),
    ("POST", "/runs/1/stop", {}), ("POST", "/runs/1/reply", {"text": "ok"}), ("POST", "/runs/1/retry", {}),
    ("PATCH", "/settings", {"max_parallel": 3}), ("POST", "/settings/mail/test", {}),
    ("POST", "/activity/1/undo", {}), ("DELETE", "/tasks/1", None), ("POST", "/tasks/1/restore", {}),
    ("POST", "/auth/logout", {}),
]
RUNNER = [
    ("POST", "/runner/next", {"name": "pc", "agents": ["claude"], "slots": 1, "busy": 0, "version": "t"}),
    ("POST", "/runner/runs/1/renew", {}), ("POST", "/runner/runs/1/events", {"events": []}),
    ("POST", "/runner/runs/1/finish", {"status": "done"}),
]


def call(c, method, path, body, headers=None):
    return c.request(method, API + path, json=body, headers=headers or {})


def test_every_route_by_scope(client):
    new_task(client)
    client.post(API + "/tasks/1/run", json={})
    keys = {s: make_key(client, s) for s in ("read", "runner", "full")}
    client.cookies.clear()
    del client.headers["X-PingBuddy"]
    for method, path, body in READS + WRITES + RUNNER:
        assert call(client, method, path, body).status_code == 401, (method, path)
    for method, path, body in READS + WRITES:
        assert call(client, method, path, body, bearer(keys["runner"])).status_code == 403, (method, path)
    for method, path, body in RUNNER:
        assert call(client, method, path, body, bearer(keys["runner"])).status_code not in (401, 403), path
    for method, path, body in READS:
        expected = 403 if path == "/keys" else 200
        assert call(client, method, path, body, bearer(keys["read"])).status_code == expected, path
    for method, path, body in WRITES + RUNNER:
        r = call(client, method, path, body, bearer(keys["read"]))
        assert r.status_code == 403, (method, path)
    session_only = {("PATCH", "/auth/me"), ("GET", "/keys"), ("POST", "/keys"), ("DELETE", "/keys/9999")}
    for method, path, body in READS + WRITES + RUNNER:
        r = call(client, method, path, body, bearer(keys["full"]))
        if (method, path) in session_only:
            assert r.status_code == 403, (method, path, r.text)
        else:
            assert r.status_code not in (401, 403, 422), (method, path, r.text)
    for path in ("/health", "/auth/state"):
        assert client.get(API + path).status_code == 200
    assert client.get(API + "/stream").status_code == 401
    assert client.get(API + "/stream", headers=bearer(keys["runner"])).status_code == 403
    assert client.post(API + "/events/1/pbe_nope", json={}).status_code == 404


def test_health_state_and_csrf(client):
    assert client.get(API + "/health").json() == {"app": "pingbuddy", "version": "0.2.1", "ok": True}
    assert client.get(API + "/auth/state").json() == {
        "needs_owner": False,
        "registration_open": True,
        "approval": False,
        "sso": None,
    }
    del client.headers["X-PingBuddy"]
    r = client.post(API + "/tasks", json={"title": "T", "prompt": "P"})
    assert r.status_code == 403 and "X-PingBuddy" in r.json()["detail"]
    assert client.get(API + "/tasks").status_code == 200
    r = client.post(API + "/tasks", json={"title": "T", "prompt": "P"}, headers={"X-PingBuddy": "1"})
    assert r.status_code == 200
    assert client.post(API + "/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]}).status_code == 200


def test_register_login_keys_and_logout_all(client):
    r = client.post(API + "/auth/register", json={"email": "two@example.com", "password": "long-enough-1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "member"
    assert client.post(API + "/auth/login", json={"email": OWNER["email"], "password": "wrong-password"}).status_code == 401
    # Sign back in as owner.
    assert client.post(API + "/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]}).status_code == 200
    me = client.get(API + "/auth/me").json()["user"]
    assert me["role"] == "owner" and me["name"] == "Owner"
    r = client.post(API + "/keys", json={"name": "pc", "scope": "runner"}).json()
    assert r["token"].startswith("pbk_") and r["key"]["scope"] == "runner" and r["key"]["prefix"] == r["token"][:8]
    assert client.post(API + "/keys", json={"scope": "admin"}).status_code == 400
    assert [k["name"] for k in client.get(API + "/keys").json()["keys"]] == ["pc"]
    assert client.post(API + "/auth/password", json={"current": "nope", "new": "another-pass-1"}).status_code == 401
    assert client.post(API + "/auth/password", json={"current": OWNER["password"], "new": "short"}).status_code == 400
    assert client.post(API + "/auth/password", json={"current": OWNER["password"], "new": "another-pass-1"}).status_code == 200
    assert client.post(API + "/auth/logout-all", json={}).status_code == 200
    assert client.get(API + "/auth/me").status_code == 401
    assert client.get(API + "/tasks", headers=bearer(r["token"])).status_code == 401


def test_login_throttle(client):
    for _ in range(5):
        client.post(API + "/auth/login", json={"email": OWNER["email"], "password": "wrong-password"})
    assert client.post(API + "/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]}).status_code == 429


def test_only_the_owner_changes_settings(tmp_path, clock):
    app = create_app(settings(tmp_path, registration="open"), now=clock)
    with TestClient(app) as c:
        c.post(API + "/auth/register", json=OWNER)
        owner_cookies = dict(c.cookies)
        c.cookies.clear()
        r = c.post(API + "/auth/register", json={"email": "two@example.com", "password": "long-enough-1"})
        assert r.json()["user"]["role"] == "member"
        member_id = r.json()["user"]["id"]
        member_cookies = dict(c.cookies)
        c.headers["X-PingBuddy"] = "1"
        # A newcomer has no rights until an admin switches them on.
        assert c.get(API + "/settings").status_code == 403
        assert c.patch(API + "/settings", json={"paused": True}).status_code == 403
        assert c.post(API + "/tasks", json={"title": "Shared", "prompt": "P"}).status_code == 403
        # Grant `see` and `run`.
        c.cookies.clear()
        c.cookies.update(owner_cookies)
        assert c.patch(API + f"/users/{member_id}", json={"features": ["see", "run"]}).status_code == 200
        c.cookies.clear()
        c.cookies.update(member_cookies)
        assert c.get(API + "/settings").status_code == 200
        assert c.patch(API + "/settings", json={"paused": True}).status_code == 403
        assert c.post(API + "/tasks", json={"title": "Shared", "prompt": "P"}).status_code == 200


def test_errors_and_validation(client):
    assert client.get(API + "/tasks/99").status_code == 404
    assert client.post(API + "/tasks", json={"title": "T"}).status_code == 400
    assert client.post(API + "/tasks", json={"title": "T", "prompt": "P", "agent": "robot"}).status_code == 400
    assert client.post(API + "/tasks", json={"title": "T", "prompt": "P", "time_limit_min": 500}).status_code == 400
    assert client.post(API + "/tasks", json={"title": "T", "prompt": "P", "retries": "many"}).status_code == 422
    t = new_task(client)
    assert t["agent"] == "claude" and t["runner"] == "any" and t["time_limit_min"] == 30 and t["overlap"] == "skip"
    assert t["missed"] == "once" and t["notify"] == "failure" and t["mail_priority"] == "normal" and t["tools"] is None
    assert t["schedule"] == {"kind": "manual"} and t["schedule_text"] == "Manual only" and t["next_run_at"] is None
    assert client.patch(API + "/settings", json={"max_parallel": 9}).status_code == 400
    assert client.get(API + "/runs?status=weird").status_code == 400

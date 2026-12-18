import os
import subprocess
import sys
import time

import httpx
from fastapi.testclient import TestClient

from pingbuddy_server.db import SYSTEM
from pingbuddy_server.demo import EMAIL, PASSWORD, FakeRunner, seed

from .conftest import API, free_port, wait_for


def test_seed(app):
    seed(app)
    ws = app.state.ws
    titles = [t["title"] for t in ws.tasks()]
    assert titles == ["Morning brief", "Paper watch", "Post ideas", "Server health", "Deadline nudge", "Weekly cleanup"]
    assert all(t["schedule"]["kind"] != "manual" and t["next_run_at"] for t in ws.tasks())
    runs = ws.db.q("SELECT status, notify, created_at FROM runs")
    assert 35 <= len(runs) <= 50
    assert {r["status"] for r in runs} == {"done", "failed", "timeout", "needs_you"}
    assert {r["notify"] for r in runs if r["status"] == "done"} == {"notify", "quiet"}
    assert min(r["created_at"] for r in runs) >= ws.now() - 10 * 86400 - 1
    assert ws.db.val("SELECT COUNT(DISTINCT kind) FROM events") >= 4
    events = {p["event"]: p for p in ws.pings.list()}
    assert set(events) == {"reply", "needs_you", "result", "failed", "digest"}
    ws.pings.release()  # in quiet hours: the held result stays held
    assert any(p["mail"] == "held" for p in ws.pings.list())
    today = ws.today()
    assert today["needs_you"][0]["question"].startswith("Shall I draft")
    assert today["runners"][0]["name"] == "studio" and today["runners"][0]["online"]
    with TestClient(app) as client:
        assert client.post(API + "/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200


def test_fake_runner_plays_due_runs(app, monkeypatch):
    seed(app)
    ws = app.state.ws
    monkeypatch.setenv("PINGBUDDY_DEMO_TICK", "1")
    fake = FakeRunner(ws)
    fake.step = 0
    run = ws.run_now(SYSTEM, "Morning brief")
    fake.start()
    try:
        done = wait_for(lambda: ws.run(run["id"])["status"] == "done", 15)
    finally:
        fake.stop()
    assert done and ws.run(run["id"])["runner"] == "studio"
    assert len(ws.events(run["id"])["events"]) == 6


def test_demo_command_starts_quickly(tmp_path):
    port = free_port()
    env = dict(os.environ, PINGBUDDY_DATA=str(tmp_path))
    started = time.monotonic()
    proc = subprocess.Popen([sys.executable, "-m", "pingbuddy_server.cli", "demo", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        base = f"http://127.0.0.1:{port}"

        def up():
            try:
                return httpx.get(base + API + "/health", timeout=1).status_code == 200
            except httpx.HTTPError:
                return False

        wait_for(up, 20)
        assert time.monotonic() - started < 10
        with httpx.Client(base_url=base) as c:
            c.post(API + "/auth/login", json={"email": EMAIL, "password": PASSWORD}).raise_for_status()
            assert len(c.get(API + "/tasks").json()["tasks"]) == 6
            assert c.get(API + "/runs?limit=100").json()["runs"]
    finally:
        proc.terminate()
        proc.wait(10)

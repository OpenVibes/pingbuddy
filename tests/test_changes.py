"""`changes`, time ranges on all four list tools/routes, tombstones, zero-byte old-answer compatibility,
migration roundtrip against 0.1.0, privacy (never leaking run text/prompt), auth scope, and transaction safety."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from pingbuddy_server.app import create_app
from pingbuddy_server.mcp_tools import Tools

from .conftest import API, OWNER, Runner, bearer, make_key, new_task, settings

DATA = Path(__file__).parent / "data"
OLD_DB = DATA / "pingbuddy-0.1.0.db"
OLD_ANSWERS = DATA / "pingbuddy-0.1.0-answers.json"
OLD_CODE = Path(__file__).resolve().parents[2] / "_old" / "pingbuddy"
ROW_FIELDS = {"id", "at", "kind", "object", "title", "actor", "summary", "can_undo", "undone"}


class FixedClock:
    def __init__(self, iso_str: str) -> None:
        self.t = datetime.fromisoformat(iso_str).timestamp()

    def set(self, iso_str: str) -> None:
        self.t = datetime.fromisoformat(iso_str).timestamp()

    def advance(self, seconds: float) -> None:
        self.t += seconds

    def __call__(self) -> float:
        return self.t


def _open_old_db(tmp_path: Path, now_iso: str | None = None):
    answers = json.loads(OLD_ANSWERS.read_text())
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OLD_DB, data_dir / "pingbuddy.sqlite")
    clk = FixedClock(now_iso or answers["now"])
    app = create_app(settings(tmp_path, tz=answers["tz"], registration="open"), now=clk)
    return app, answers, clk


# ------------------------------------------------------------------------------------------ 0.1.0 compatibility


def test_old_answers_unchanged_byte_for_byte(tmp_path):
    """Every recorded 0.1.0 REST and MCP answer stays literally byte-for-byte identical in 0.1.1."""
    app, answers, _ = _open_old_db(tmp_path)
    toks = answers["tokens"]
    ids = answers["ids"]
    h_full = bearer(toks["full"])
    h_run = bearer(toks["runner"])
    endpoints = {
        "today": ("GET", "/api/v1/today"),
        "tasks": ("GET", "/api/v1/tasks"),
        "tasks_q": ("GET", "/api/v1/tasks?q=brief"),
        "tasks_deleted": ("GET", "/api/v1/tasks?deleted=1"),
        "task_one": ("GET", f"/api/v1/tasks/{ids['t_morn']}"),
        "runs": ("GET", "/api/v1/runs"),
        "runs_task": ("GET", f"/api/v1/runs?task_id={ids['t_morn']}"),
        "runs_agent": ("GET", "/api/v1/runs?agent=bookkeeper"),
        "run_one": ("GET", f"/api/v1/runs/{ids['r_weekly']}"),
        "run_events": ("GET", f"/api/v1/runs/{ids['r_weekly']}/events"),
        "agents": ("GET", "/api/v1/agents"),
        "agents_deleted": ("GET", "/api/v1/agents?deleted=1"),
        "agent_one": ("GET", "/api/v1/agents/bookkeeper"),
        "pings": ("GET", "/api/v1/pings"),
        "digest_preview": ("GET", "/api/v1/pings/digest/preview"),
        "runners": ("GET", "/api/v1/runners"),
        "activity": ("GET", "/api/v1/activity"),
        "settings": ("GET", "/api/v1/settings"),
    }
    with TestClient(app) as c:
        for name, (method, path) in endpoints.items():
            resp = c.request(method, path, headers=h_full)
            assert resp.status_code == 200, (name, resp.text)
            assert resp.content.decode("utf-8") == answers["rest_raw"][name], f"byte diff in {name}"

        resp_next = c.post(
            "/api/v1/runner/next",
            json={"name": "pc", "agents": ["claude", "codex"], "slots": 2, "busy": 0, "version": "0.1.0"},
            headers=h_run,
        )
        assert resp_next.status_code == 200
        assert resp_next.content.decode("utf-8") == answers["rest_raw"]["runner_next_empty"]

        mcp_tools = Tools(app)
        read_tok_row = app.state.auth.check(toks["mcp_read"])[1] | {"role": "owner"}
        mcp_calls = {
            "overview": ("overview", {}),
            "list_tasks": ("list_tasks", {}),
            "get_task": ("get_task", {"task": "Morning brief"}),
            "list_runs": ("list_runs", {}),
            "get_run": ("get_run", {"run": ids["r_weekly"], "events": True}),
            "list_agents": ("list_agents", {}),
            "get_agent": ("get_agent", {"agent": "bookkeeper"}),
            "list_pings": ("list_pings", {}),
        }
        for name, (tool, args) in mcp_calls.items():
            got = mcp_tools.call(read_tok_row, tool, args)
            assert got == answers["mcp"][name], f"MCP diff in {name}"


def test_old_db_changes_and_no_secret_leaks(tmp_path):
    """Pre-0.1.1 activity, runs and pings appear in `changes` with 30d tombstones enforced and zero text leaks."""
    app, answers, _ = _open_old_db(tmp_path)
    h_read = bearer(answers["tokens"]["read"])
    with TestClient(app) as c:
        r = c.get(API + "/changes?limit=200", headers=h_read)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["next_cursor"] is None
        rows = body["changes"]
        assert rows
        for row in rows:
            assert ROW_FIELDS <= set(row)
            assert row["at"].endswith("+05:30")
            assert row["kind"].startswith("pingbuddy.")
            assert set(row["actor"]) == {"type", "name", "via"}

        kinds = {row["kind"] for row in rows}
        assert {"pingbuddy.task.created", "pingbuddy.agent.created", "pingbuddy.run.finished",
                "pingbuddy.run.failed", "pingbuddy.ping.sent", "pingbuddy.settings.updated"} <= kinds

        # Tombstone expiry at 2026-12-25: 1d-old trash stays visible, 35d-old trash is expired.
        titles = {row["title"] for row in rows}
        assert "Recent trash task" in titles and "Scout" in titles
        assert "Expired trash task" not in titles and "Expired helper" not in titles

        # Zero prompt / result / error / question / message / role leakage anywhere in `changes`.
        dump = json.dumps(rows)
        for secret in ("SECRET_PROMPT", "SECRET_RESULT", "SECRET_ERROR", "SECRET_AGENT",
                       "SECRET_USER_MSG", "SECRET_BODY", "SECRET_QUESTION", "SECRET_ROLE",
                       "SECRET_EXP_PROMPT", "SECRET_REC_PROMPT"):
            assert secret not in dump, f"leaked {secret}"


def test_migration_roundtrip_old_new_old_new(tmp_path):
    """0.1.0 DB -> 0.1.1 writes -> real _old/pingbuddy (0.1.0) reads & writes -> 0.1.1 reads; nothing lost."""
    if not OLD_CODE.is_dir():
        pytest.skip("needs the untouched 0.1.0 beside this folder, in ../_old/pingbuddy")
    app, answers, clk = _open_old_db(tmp_path)
    toks = answers["tokens"]
    h_full = bearer(toks["full"])
    h_run = bearer(toks["runner"])

    with TestClient(app) as c:
        t_new = c.post(API + "/tasks", json={"title": "Added on 0.1.1", "prompt": "SECRET_011_PROMPT"}, headers=h_full).json()
        c.post(f"{API}/tasks/{t_new['id']}/run", json={}, headers=h_full)
        got = c.post(API + "/runner/next", json={"name": "pc", "agents": ["claude"], "slots": 2, "busy": 0, "version": "0.1.0"}, headers=h_run).json()
        assert got["run"]
        c.post(f"{API}/runner/runs/{got['run']['id']}/finish", json={"status": "done", "result": "SECRET_011_OUT\nPINGBUDDY: quiet"},
               headers=h_run | {"X-PingBuddy-Lease": got["lease"]})

    # Run the REAL untouched 0.1.0 codebase against the same migrated database!
    db_file = tmp_path / "data" / "pingbuddy.sqlite"
    script = f"""
import sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, {str(OLD_CODE)!r})
import pingbuddy_server
assert "_old/pingbuddy" in pingbuddy_server.__file__, pingbuddy_server.__file__
from fastapi.testclient import TestClient
from pingbuddy_server.app import create_app
from pingbuddy_server.config import Settings

t = datetime.fromisoformat("2026-12-25T10:05:00+05:30").timestamp()
app = create_app(Settings(data=Path({str(tmp_path / "data")!r}), run_background=False, next_wait=0, tz="Asia/Kolkata", registration="open"), now=lambda: t)
h_full = {{"Authorization": "Bearer " + {toks["full"]!r}}}
h_run = {{"Authorization": "Bearer " + {toks["runner"]!r}}}
with TestClient(app) as c:
    titles = [x["title"] for x in c.get("/api/v1/tasks", headers=h_full).json()["tasks"]]
    assert "Morning brief" in titles and "Added on 0.1.1" in titles, titles
    assert c.get("/api/v1/agents", headers=h_full).status_code == 200
    assert c.get("/api/v1/runs", headers=h_full).status_code == 200
    assert c.get("/api/v1/pings", headers=h_full).status_code == 200
    assert c.get("/api/v1/today", headers=h_full).status_code == 200
    t_old = c.post("/api/v1/tasks", json={{"title": "Written after rollback", "prompt": "SECRET_ROLLBACK_PROMPT"}}, headers=h_full).json()
    c.post(f"/api/v1/tasks/{{t_old['id']}}/run", json={{}}, headers=h_full)
    got = c.post("/api/v1/runner/next", json={{"name": "pc", "agents": ["claude"], "slots": 2, "busy": 0, "version": "0.1.0"}}, headers=h_run).json()
    assert got["run"]
    r = c.post(f"/api/v1/runner/runs/{{got['run']['id']}}/finish", json={{"status": "failed", "error": "SECRET_ROLLBACK_ERR"}},
               headers=h_run | {{"X-PingBuddy-Lease": got["lease"]}})
    assert r.status_code == 200
"""
    proc = subprocess.run([sys.executable, "-c", script], cwd=str(tmp_path), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    # Reopen with 0.1.1: integrity ok, schema_version still 6, rollback writes picked up in changes!
    con = sqlite3.connect(str(db_file))
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("SELECT version FROM schema_version").fetchone()[0] == 6
    con.close()

    clk.set("2026-12-25T10:10:00+05:30")
    app2 = create_app(settings(tmp_path, tz="Asia/Kolkata", registration="open"), now=clk)
    with TestClient(app2) as c:
        titles = {t["title"] for t in c.get(API + "/tasks", headers=h_full).json()["tasks"]}
        assert {"Morning brief", "Weekly cleanup", "Added on 0.1.1", "Written after rollback"} <= titles
        ch = c.get(API + "/changes?limit=200", headers=h_full).json()["changes"]
        pairs = {(x["kind"], x["title"]) for x in ch}
        assert ("pingbuddy.task.created", "Written after rollback") in pairs
        assert ("pingbuddy.run.failed", "Written after rollback") in pairs
        assert ("pingbuddy.run.finished", "Added on 0.1.1") in pairs
        dump = json.dumps(ch)
        assert "SECRET_011" not in dump and "SECRET_ROLLBACK" not in dump


# ------------------------------------------------------------------------------------------ runs, pings, privacy


def test_run_changes_kinds_and_never_leak_text(client, runner, ws):
    t = new_task(client, title="Deploy check", prompt="SECRET_PROMPT_DEPLOY /srv/secret.py")
    # 1) done run
    client.post(f"{API}/tasks/{t['id']}/run", json={"prompt_extra": "SECRET_EXTRA_1"})
    got = runner.next()
    runner.finish(got, status="done", result="SECRET_RESULT_LINE_1\nPINGBUDDY: notify", diffstat="secret.py | 1 +")
    # 2) needs_you run
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    runner.finish(got, status="done", result="SECRET_BODY_2\nPINGBUDDY: ask SECRET_QUESTION_2")
    # 3) failed, timeout, limited runs
    for st, err in (("failed", "SECRET_ERR_FAIL"), ("timeout", "SECRET_ERR_TIME"), ("limited", "SECRET_ERR_LIMIT")):
        client.post(f"{API}/tasks/{t['id']}/run", json={})
        got = runner.next()
        runner.finish(got, status=st, error=err)
    # 4) queued & stopped run (not finished/failed)
    qrun = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    client.post(f"{API}/runs/{qrun['id']}/stop", json={})
    # 5) agent turn finished & failed
    ag = client.post(API + "/agents", json={"name": "Night watch", "role": "SECRET_AGENT_ROLE"}).json()
    got = runner.next()
    runner.finish(got, status="done", result="SECRET_AGENT_SETUP_RESULT\nPINGBUDDY: quiet", session_id="s-nw")
    client.post(f"{API}/agents/{ag['id']}/message", json={"text": "SECRET_CHAT_INPUT"})
    got = runner.next()
    runner.finish(got, status="failed", error="SECRET_AGENT_TURN_ERROR")

    ch = client.get(API + "/changes?limit=100").json()["changes"]
    fin = [x for x in ch if x["kind"] == "pingbuddy.run.finished"]
    fail = [x for x in ch if x["kind"] == "pingbuddy.run.failed"]
    assert len(fin) == 3  # done + needs_you + agent setup
    assert len(fail) == 4  # failed + timeout + limited + agent turn failed
    assert {x["title"] for x in fin} == {"Deploy check", "Night watch"}
    assert {x["title"] for x in fail} == {"Deploy check", "Night watch"}
    assert all(x["actor"] == {"type": "app", "name": "pc", "via": "system"} for x in fin + fail)
    assert all(not x["can_undo"] and not x["undone"] for x in fin + fail)

    # Zero sensitive text anywhere in changes
    dump = json.dumps(ch)
    for bad in ("SECRET_PROMPT", "SECRET_EXTRA", "SECRET_RESULT", "SECRET_BODY", "SECRET_QUESTION",
                "SECRET_ERR", "SECRET_AGENT", "SECRET_CHAT", "/srv/secret.py"):
        assert bad not in dump, f"leaked {bad}"

    # Quiet run lines NEVER leak into old /api/v1/activity
    acts = client.get(API + "/activity?limit=100").json()["activity"]
    assert not any(a["action"] in ("run.finished", "run.failed") for a in acts)


def test_ping_changes_and_quiet_lines_hidden_from_activity(client, runner, mailserver, ws):
    assert client.patch(API + "/settings", json={"mail": {"enabled": True, "url": mailserver.url, "key": "smk_key_1234"}}).status_code == 200
    t = new_task(client, title="Alert task", prompt="Check", notify="result")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    runner.finish(runner.next(), status="done", result="SECRET_PING_BODY\nPINGBUDDY: notify")
    ws.pings.drain()

    mailserver.down = True
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    runner.finish(runner.next(), status="failed", error="SECRET_PING_FAIL_ERR")
    ws.pings.drain()

    ping_ch = client.get(API + "/changes?kinds=ping").json()["changes"]
    assert [x["kind"] for x in ping_ch] == ["pingbuddy.ping.failed", "pingbuddy.ping.sent"]
    assert all(x["title"] == "Alert task" for x in ping_ch)
    dump = json.dumps(ping_ch)
    assert "SECRET_PING_BODY" not in dump and "SECRET_PING_FAIL_ERR" not in dump

    # Old /activity keeps mail.failed and never shows quiet ping.sent / ping.failed / run.finished
    acts = client.get(API + "/activity?limit=100").json()["activity"]
    assert any(a["action"] == "mail.failed" for a in acts)
    assert not any(a["action"].startswith("ping.") or a["action"] in ("run.finished", "run.failed") for a in acts)


# ------------------------------------------------------------------------------------------ auth & visibility


def test_auth_and_scope_on_changes_and_lists(tmp_path, clock):
    app = create_app(settings(tmp_path, registration="open"), now=clock)
    with TestClient(app) as c:
        r = c.post(API + "/auth/register", json=OWNER)
        owner_h = bearer(r.json()["token"])
        read_k = c.post(API + "/keys", json={"name": "ro", "scope": "read"}, headers=owner_h).json()["token"]
        run_k = c.post(API + "/keys", json={"name": "rn", "scope": "runner"}, headers=owner_h).json()["token"]
        full_k = c.post(API + "/keys", json={"name": "rw", "scope": "full"}, headers=owner_h).json()["token"]
        c.post(API + "/tasks", json={"title": "Visible task", "prompt": "Do it"}, headers=owner_h)

        c.cookies.clear()
        mem = c.post(API + "/auth/register", json={"email": "m@example.com", "password": "member-pass-1", "name": "Mem"}).json()
        mem_h = bearer(mem["token"])
        c.cookies.clear()
        assert c.get(API + "/changes", headers=mem_h).status_code == 403       # a newcomer sees nothing until an admin lets them in
        assert c.patch(f"{API}/users/{mem["user"]["id"]}", json={"features": ["see"]}, headers=owner_h).status_code == 200

        # Unauthenticated -> 401
        assert c.get(API + "/changes").status_code == 401
        # Runner key -> 403 on changes and every list
        for path in ("/changes", "/tasks?from=today", "/runs?from=today", "/agents?from=today", "/pings?from=today"):
            assert c.get(API + path, headers=bearer(run_k)).status_code == 403, path
        # Read key -> 200 on changes, 403 on writes
        assert c.get(API + "/changes", headers=bearer(read_k)).status_code == 200
        assert c.post(API + "/tasks", json={"title": "No", "prompt": "No"}, headers=bearer(read_k)).status_code == 403
        # Full key & member -> 200 on changes; member still 403 on settings write
        assert c.get(API + "/changes", headers=bearer(full_k)).status_code == 200
        assert c.get(API + "/changes", headers=mem_h).status_code == 200
        assert c.patch(API + "/settings", json={"paused": True}, headers=mem_h).status_code == 403
        # Revoked key -> 401
        keys = c.get(API + "/keys", headers=owner_h).json()["keys"]
        ro_id = [k["id"] for k in keys if k["name"] == "ro"][0]
        assert c.delete(f"{API}/keys/{ro_id}", headers=owner_h).status_code == 200
        assert c.get(API + "/changes", headers=bearer(read_k)).status_code == 401


# ------------------------------------------------------------------------------------------ tombstones & undo


def test_tombstones_stay_30_days_then_expire(client, ws, clock):
    t = new_task(client, title="Temp task")
    a = client.post(API + "/agents", json={"name": "Temp agent"}).json()
    client.delete(f"{API}/tasks/{t['id']}")
    client.delete(f"{API}/agents/{a['id']}")

    # 29 days later: soft-deleted tombstones are still visible
    clock.advance(29 * 86400)
    titles = {x["title"] for x in client.get(API + "/changes?limit=100").json()["changes"]}
    assert "Temp task" in titles and "Temp agent" in titles

    # 2 more days (31 days after delete): soft-delete entries expired; clean_trash purges them and writes purge tombstones
    clock.advance(2 * 86400)
    titles_before_purge = {x["title"] for x in client.get(API + "/changes?limit=100").json()["changes"]}
    assert "Temp task" not in titles_before_purge and "Temp agent" not in titles_before_purge

    assert ws.clean_trash() == 2
    # Purge tombstones are visible for 30 days after purge (and hidden from old /activity)
    ch_after_purge = client.get(API + "/changes?limit=100").json()["changes"]
    assert {x["kind"] for x in ch_after_purge} >= {"pingbuddy.task.purged", "pingbuddy.agent.purged"}
    assert {x["title"] for x in ch_after_purge if x["kind"].endswith(".purged")} == {"Temp task", "Temp agent"}
    acts = client.get(API + "/activity?limit=100").json()["activity"]
    assert not any(x["action"].endswith(".purged") for x in acts)

    clock.advance(29 * 86400)
    assert {x["title"] for x in client.get(API + "/changes?kinds=task.purged,agent.purged").json()["changes"]} == {
        "Temp task", "Temp agent"
    }

    clock.advance(2 * 86400)
    assert client.get(API + "/changes?kinds=task.purged,agent.purged").json()["changes"] == []


def test_rename_and_undo_keep_title_at_that_moment(client):
    t = new_task(client, title="Alpha")
    client.patch(f"{API}/tasks/{t['id']}", json={"title": "Beta"})
    act_id = client.get(API + "/activity").json()["activity"][0]["id"]
    client.post(f"{API}/activity/{act_id}/undo", json={})

    a = client.post(API + "/agents", json={"name": "FirstBot"}).json()
    client.patch(f"{API}/agents/{a['id']}", json={"name": "SecondBot"})
    act_id = client.get(API + "/activity").json()["activity"][0]["id"]
    client.post(f"{API}/activity/{act_id}/undo", json={})

    t_ch = [x for x in client.get(API + "/changes?kinds=task").json()["changes"] if x["object"] == f"task:{t['id']}"]
    assert [(x["kind"], x["title"]) for x in t_ch] == [
        ("pingbuddy.task.updated", "Alpha"),  # undo restored Alpha
        ("pingbuddy.task.updated", "Beta"),   # rename to Beta
        ("pingbuddy.task.created", "Alpha"),  # created as Alpha
    ]
    a_ch = [x for x in client.get(API + "/changes?kinds=agent").json()["changes"] if x["object"] == f"agent:{a['id']}"]
    assert [(x["kind"], x["title"]) for x in a_ch] == [
        ("pingbuddy.agent.updated", "FirstBot"),
        ("pingbuddy.agent.updated", "SecondBot"),
        ("pingbuddy.agent.created", "FirstBot"),
    ]


# ------------------------------------------------------------------------------------------ time ranges on all 4 lists


def test_ranges_on_all_four_lists_and_inclusive_end(tmp_path):
    """from/to/by work on tasks, runs, agents and pings (REST + MCP), with end of `to` inclusive to the second."""
    app, answers, _ = _open_old_db(tmp_path)
    h = bearer(answers["tokens"]["read"])
    mcp_tools = Tools(app)
    read_tok = app.state.auth.check(answers["tokens"]["mcp_read"])[1] | {"role": "owner"}

    with TestClient(app) as c:
        # Tasks: Weekly cleanup created Dec 15, updated Dec 25; Morning brief created Dec 24; Pause target created Dec 25.
        y_tasks = [x["title"] for x in c.get(API + "/tasks?from=yesterday", headers=h).json()["tasks"]]
        assert y_tasks == ["Morning brief"]
        today_created = [x["title"] for x in c.get(API + "/tasks?from=today&by=created", headers=h).json()["tasks"]]
        assert today_created == ["Pause target"]
        today_updated = [x["title"] for x in c.get(API + "/tasks?from=today&by=updated", headers=h).json()["tasks"]]
        assert set(today_updated) == {"Weekly cleanup", "Pause target"}

        # End of `to` inclusive to the second: Weekly cleanup updated at 2026-12-25T08:30:00+05:30
        hit = c.get(API + "/tasks", params={"from": "2026-12-25T08:30:00+05:30", "to": "2026-12-25T08:30:00+05:30", "by": "updated"}, headers=h).json()["tasks"]
        assert [x["title"] for x in hit] == ["Weekly cleanup"]
        miss = c.get(API + "/tasks", params={"to": "2026-12-25T08:29:59+05:30", "from": "2026-12-25T00:00:00+05:30", "by": "updated"}, headers=h).json()["tasks"]
        assert miss == []

        # Runs: yesterday vs today
        y_runs = c.get(API + "/runs?from=yesterday", headers=h).json()["runs"]
        t_runs = c.get(API + "/runs?from=today", headers=h).json()["runs"]
        assert len(y_runs) >= 3 and len(t_runs) == 1
        assert all(r["created_at"].startswith("2026-12-24") for r in y_runs)

        # Agents: Bookkeeper created Dec 15 (not yesterday, not today)
        assert c.get(API + "/agents?from=yesterday", headers=h).json()["agents"] == []
        dec15_agents = c.get(API + "/agents?from=2026-12-15&to=2026-12-15", headers=h).json()["agents"]
        assert [a["name"] for a in dec15_agents] == ["Bookkeeper"]

        # Pings: yesterday vs today vs Dec 15
        y_pings = c.get(API + "/pings?from=yesterday", headers=h).json()["pings"]
        d15_pings = c.get(API + "/pings?from=2026-12-15&to=2026-12-15", headers=h).json()["pings"]
        assert len(y_pings) >= 2 and len(d15_pings) == 1

        # MCP list tools match REST
        assert [x["title"] for x in mcp_tools.call(read_tok, "list_tasks", {"from": "yesterday"})["tasks"]] == ["Morning brief"]
        assert len(mcp_tools.call(read_tok, "list_runs", {"from": "today"})["runs"]) == 1
        assert [a["name"] for a in mcp_tools.call(read_tok, "list_agents", {"from": "2026-12-15", "to": "2026-12-15"})["agents"]] == ["Bookkeeper"]
        assert len(mcp_tools.call(read_tok, "list_pings", {"from": "yesterday"})["pings"]) == len(y_pings)

        # Bad time -> 400 listing what works; bad `by` -> 400
        for path in ("/changes", "/tasks", "/runs", "/agents", "/pings"):
            bad = c.get(API + path, params={"from": "someday maybe"}, headers=h)
            assert bad.status_code == 400 and "last 7 days" in bad.json()["detail"], (path, bad.text)
        for path in ("/tasks", "/runs", "/agents", "/pings"):
            bad_by = c.get(API + path, params={"by": "title"}, headers=h)
            assert bad_by.status_code == 400 and "created or updated" in bad_by.json()["detail"]


# ------------------------------------------------------------------------------------------ filtering, paging, live MCP


def test_changes_filters_pagination_and_cursor_validation(tmp_path):
    app, answers, _ = _open_old_db(tmp_path)
    h = bearer(answers["tokens"]["read"])
    with TestClient(app) as c:
        # Walk all pages with limit=4 and verify exact match against limit=200 (no dupes, no skips)
        full = c.get(API + "/changes?limit=200", headers=h).json()["changes"]
        seen, cur = [], None
        while True:
            params = {"limit": 4} | ({"cursor": cur} if cur else {})
            page = c.get(API + "/changes", params=params, headers=h).json()
            assert "next_cursor" in page
            seen.extend(page["changes"])
            cur = page["next_cursor"]
            if cur is None:
                break
        assert [x["id"] for x in seen] == [x["id"] for x in full]

        # Bad cursor -> 400
        assert c.get(API + "/changes?cursor=not-a-number", headers=h).status_code == 400

        # kinds filter (with and without app prefix; whole-part boundary)
        f1 = c.get(API + "/changes?kinds=run.failed", headers=h).json()["changes"]
        f2 = c.get(API + "/changes?kinds=pingbuddy.run.failed", headers=h).json()["changes"]
        assert f1 and [x["id"] for x in f1] == [x["id"] for x in f2]
        assert all(x["kind"] == "pingbuddy.run.failed" for x in f1)
        assert c.get(API + "/changes?kinds=run.fail", headers=h).json()["changes"] == []

        # actor filter (by type and by name, case-insensitive)
        by_type = c.get(API + "/changes?actor=agent", headers=h).json()["changes"]
        assert by_type and all(x["actor"]["type"] == "agent" for x in by_type)
        by_name = c.get(API + "/changes?actor=API-FULL", headers=h).json()["changes"]
        assert by_name and all(x["actor"]["name"] == "api-full" for x in by_name)

        # date range: yesterday only
        y = c.get(API + "/changes?from=yesterday", headers=h).json()["changes"]
        assert y and all(x["at"].startswith("2026-12-24") for x in y)


def test_mcp_changes_instructions_and_schema_live(live):
    async def run(key):
        async with streamablehttp_client(live.url + "/mcp", headers={"Authorization": f"Bearer {key}"}) as (r, w, _):
            async with ClientSession(r, w) as s:
                hello = await s.initialize()
                listed = await s.list_tools()
                created = await s.call_tool("create_task", {"title": "Live MCP Task", "prompt": "SECRET_LIVE_PROMPT"}) if key == live.key else None
                res = await s.call_tool("changes", {"from": "last 7 days", "limit": 3})
                bad = await s.call_tool("changes", {"from": "someday maybe"})
                return hello, listed.tools, created, res, bad

    hello, full_tools, _, res_full, bad_full = asyncio.run(run(live.key))
    assert "`changes`" in (hello.instructions or "")
    by_name = {t.name: set((t.inputSchema or {}).get("properties") or {}) for t in full_tools}
    assert {"from", "to", "kinds", "actor", "limit", "cursor"} <= by_name["changes"]
    for list_tool in ("list_tasks", "list_runs", "list_agents", "list_pings"):
        assert {"from", "to", "by"} <= by_name[list_tool], list_tool

    assert not res_full.isError
    got = json.loads(res_full.content[0].text)
    assert "next_cursor" in got and got["changes"]
    assert ROW_FIELDS <= set(got["changes"][0])
    assert "SECRET_LIVE_PROMPT" not in res_full.content[0].text
    assert bad_full.isError and "last 7 days" in bad_full.content[0].text

    # Read key also calls changes cleanly
    _, read_tools, _, res_read, _ = asyncio.run(run(live.read_key))
    assert "changes" in {t.name for t in read_tools}
    assert not res_read.isError
    assert "next_cursor" in json.loads(res_read.content[0].text)


# ------------------------------------------------------------------------------------------ transactions


def test_transaction_atomicity_and_after_callbacks(client, ws):
    fired: list[str] = []
    orig_publish = ws.bus.publish
    ws.bus.publish = lambda ev: fired.append(ev["type"])
    try:
        before_tasks = ws.db.val("SELECT COUNT(*) FROM tasks")
        before_act = ws.db.val("SELECT COUNT(*) FROM activity")
        with pytest.raises(RuntimeError, match="boom"):
            with ws.db.tx():
                ws.create_task(ws.db.one("SELECT 1") and __import__("pingbuddy_server.db", fromlist=["SYSTEM"]).SYSTEM,
                               {"title": "Rolled back", "prompt": "Never saved"})
                ws.db.after(lambda: fired.append("custom-after"))
                raise RuntimeError("boom")
        assert ws.db.val("SELECT COUNT(*) FROM tasks") == before_tasks
        assert ws.db.val("SELECT COUNT(*) FROM activity") == before_act
        assert fired == []

        # Committed transaction runs `after` callbacks only AFTER commit (not while in_transaction)
        states: list[bool] = []
        with ws.db.tx():
            ws.db.after(lambda: states.append(ws.db.conn().in_transaction))
            assert states == []
        assert states == [False]
    finally:
        ws.bus.publish = orig_publish

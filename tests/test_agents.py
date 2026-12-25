"""Agents through the REST API: making them, turns, the queue, sessions, the files map, finishing, undo, migration."""

import sqlite3

from pingbuddy_server import db as D
from pingbuddy_server.db import DB

from .conftest import API, Runner, new_task


def make(client, **kw) -> dict:
    r = client.post(API + "/agents", json={"name": "Trader", "role": "Watches my stock list."} | kw)
    assert r.status_code == 200, r.text
    return r.json()


def message(client, ref, text="Hi") -> dict:
    r = client.post(f"{API}/agents/{ref}/message", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def turns(client, ref) -> list:
    return client.get(API + "/runs", params={"agent": ref}).json()["runs"]


def take_setup(runner, client, ref, session="sess-1", **finish):
    got = runner.next()
    assert got["run"]["trigger"] == "setup"
    runner.finish(got, result="Hi, I'm Trader.\nI watch your list.\nPINGBUDDY: notify", session_id=session, **finish)
    return got


def test_create_defaults_and_setup_turn(client, runner):
    a = make(client)
    assert a["slug"] == "trader" and a["folder"] == "~/Desktop/agents/trader" and a["agent"] == "claude"
    assert a["time_limit_min"] == 20 and a["max_turns_per_day"] == 0 and a["tools"] is None and a["skills"] == []
    assert a["status"] == "working" and a["status_line"] == "Waiting for a runner" and a["turn_count"] == 1
    assert a["pingset"] == {"linked": False, "key_last4": "", "agent_user_id": "", "chat_id": "", "error": ""}
    assert make(client)["slug"] == "trader-2"
    assert make(client, name="Paper watcher", slug="papers")["slug"] == "papers"
    assert client.post(API + "/agents", json={"name": "X", "slug": "papers"}).status_code == 409
    assert client.post(API + "/agents", json={"name": " "}).status_code == 400
    assert client.post(API + "/agents", json={"name": "X", "skills": ["no-slash"]}).status_code == 400
    assert client.patch(API + "/agents/trader", json={"slug": "other"}).status_code == 400
    assert client.get(API + "/agents/trader").json()["id"] == a["id"]

    (setup,) = turns(client, "trader")
    assert setup["trigger"] == "setup" and setup["task_id"] is None and setup["agent_id"] == a["id"]
    assert setup["task_title"] == "Trader" and setup["number"] == 1 and setup["status"] == "queued"
    got = runner.next()
    assert got["run"]["id"] == setup["id"] and got["agent"]["slug"] == "trader"
    assert got["task"]["folder"] == "~/Desktop/agents/trader" and got["task"]["id"] is None
    assert got["task"]["time_limit_min"] == 20 and got["resume"] is None
    assert "You are the agent Trader." in got["prompt"] and "Watches my stock list." in got["prompt"]
    assert "two-line hello" in got["prompt"] and '[PingBuddy] Agent "Trader" · turn 1' in got["prompt"]
    files = got["files"]
    assert {k: v["mode"] for k, v in files.items()} == {
        "CLAUDE.md": "create", "AGENTS.md": "create", "GEMINI.md": "create", "AGENT.md": "create",
        "MEMORY.md": "create", ".gitignore": "create"}  # no SKILLS.md while Tasteful isn't linked
    assert "AGENT.md" in files["CLAUDE.md"]["text"] and "## Skills" in files["AGENT.md"]["text"]
    assert files["MEMORY.md"]["text"] == "# Memory\n"

    done = runner.finish(got, result="Hi, I'm Trader.\nI watch your list.\nPINGBUDDY: notify", session_id="sess-1",
                         commit="abc123", changed=["AGENT.md", "MEMORY.md"],
                         profile={"instructions": "# Trader\n## Skills\n", "memory": "# Memory\n", "skills": []})
    assert done["commit"] == "abc123" and done["changed"] == ["AGENT.md", "MEMORY.md"] and done["input"] == ""
    a = client.get(API + "/agents/trader").json()
    assert a["session_id"] == "sess-1" and a["status"] == "idle" and a["last_turn"]["id"] == setup["id"]
    assert a["profile"]["instructions"].startswith("# Trader") and a["profile"]["commit"] == "abc123"
    assert a["profile"]["updated_at"]


def test_status_off_without_a_runner(client, clock):
    a = make(client)
    client.post(f"{API}/runs/{turns(client, 'trader')[0]['id']}/stop", json={})
    assert client.get(f"{API}/agents/{a['id']}").json()["status"] == "off"
    r = Runner(client, agents=["codex"])
    r.next()
    assert client.get(f"{API}/agents/{a['id']}").json()["status"] == "off"  # this runner has no claude
    Runner(client, name="mac", agents=["claude"]).next()
    assert client.get(f"{API}/agents/{a['id']}").json()["status"] == "idle"
    clock.advance(91)
    assert client.get(f"{API}/agents/{a['id']}").json()["status_line"] == "No runner is online"


def test_messages_fold_while_queued(client, runner):
    make(client)
    take_setup(runner, client, "trader")
    first = message(client, "trader", "Check INFY")
    second = message(client, "trader", "And TCS")
    assert second["id"] == first["id"] and second["input"] == "Check INFY\n\nAnd TCS"
    got = runner.next()
    assert got["run"]["id"] == first["id"] and got["resume"] == "sess-1"
    assert "Message from Owner at" in got["prompt"] and "Check INFY\n\nAnd TCS" in got["prompt"]
    third = message(client, "trader", "Also HDFC")  # a turn is running: a new queued turn
    fourth = message(client, "trader", "and NIFTY")
    assert third["id"] != first["id"] and fourth["id"] == third["id"]
    assert fourth["input"] == "Also HDFC\n\nand NIFTY" and fourth["number"] == 3
    assert runner.next()["run"] is None  # one turn at a time per agent
    runner.finish(got, result="INFY +1%.\nPINGBUDDY: notify", session_id="sess-1")
    assert runner.next()["run"]["id"] == third["id"]


def test_daily_turn_cap(client, runner, clock):
    make(client, max_turns_per_day=2)
    take_setup(runner, client, "trader")
    message(client, "trader", "one")
    message(client, "trader", "folded")  # joins the queued turn: not a new turn
    r = client.post(API + "/agents/trader/message", json={"text": "three"})
    assert r.status_code == 200  # still folded while the turn waits
    runner.finish(runner.next(), result="ok")
    r = client.post(API + "/agents/trader/message", json={"text": "four"})
    assert r.status_code == 409 and r.json()["detail"] == "I've reached today's limit of 2 turns."
    clock.advance(86400)
    assert client.post(API + "/agents/trader/message", json={"text": "next day"}).status_code == 200


def test_session_gone_retries_once_fresh(client, runner):
    a = make(client)
    take_setup(runner, client, "trader")
    turn = message(client, "trader", "What moved?")
    got = runner.next()
    assert got["resume"] == "sess-1"
    runner.finish(got, status="failed", error="No conversation found with session ID: sess-1")
    a = client.get(API + "/agents/trader").json()
    assert a["session_id"] == ""
    retry = turns(client, "trader")[0]
    assert retry["parent_run_id"] == turn["id"] and retry["input"] == "What moved?" and retry["trigger"] == "message"
    got = runner.next()
    assert got["run"]["id"] == retry["id"] and got["resume"] is None
    runner.finish(got, status="failed", error="Prompt is too long")
    assert turns(client, "trader")[0]["id"] == retry["id"]  # only once
    # Other failures don't retry.
    message(client, "trader", "again")
    runner.finish(runner.next(), status="failed", error="exit 1")
    assert turns(client, "trader")[0]["status"] == "failed"


def test_ask_then_reply_continues_the_conversation(client, runner):
    make(client)
    take_setup(runner, client, "trader")
    message(client, "trader", "Add an index fund?")
    got = runner.next()
    done = runner.finish(got, result="I can.\nPINGBUDDY: ask Mid-cap or small-cap?", session_id="sess-2")
    assert done["status"] == "needs_you" and done["question"] == "Mid-cap or small-cap?"
    a = client.get(API + "/agents/trader").json()
    assert a["status"] == "needs_you" and a["status_line"] == "Mid-cap or small-cap?" and a["session_id"] == "sess-2"
    r = client.post(f"{API}/runs/{done['id']}/reply", json={"text": "Mid-cap"})
    assert r.status_code == 200 and r.json()["trigger"] == "reply" and r.json()["input"] == "Mid-cap"
    got = runner.next()
    assert got["resume"] == "sess-2" and "Mid-cap" in got["prompt"]
    assert client.get(API + "/agents/trader").json()["status"] == "working"


def test_a_question_is_answered_by_any_later_message(client, runner, ws):
    make(client)
    take_setup(runner, client, "trader")
    message(client, "trader", "Look at the list")
    asked = runner.finish(runner.next(), result="Looked.\nPINGBUDDY: ask Shall I go on?", session_id="sess-1")
    assert [r["id"] for r in client.get(API + "/today").json()["needs_you"]] == [asked["id"]]
    assert "Shall I go on?" in ws.pings.digest()["body"].split("## Waiting for you")[1]
    yes = message(client, "trader", "Yes")                                      # typed in the chat, not as the turn's reply
    assert client.get(API + "/today").json()["needs_you"] == [] and "## Waiting for you" not in ws.pings.digest()["body"]
    assert client.post(f"{API}/runs/{yes['id']}/stop").json()["status"] == "cancelled"  # taken back before it was read
    assert [r["id"] for r in client.get(API + "/today").json()["needs_you"]] == [asked["id"]]


def test_skills_change_rewrites_on_the_next_turn(client, runner):
    make(client, skills=["writing/short-replies"])
    got = take_setup(runner, client, "trader")
    assert "- writing/short-replies" in got["files"]["AGENT.md"]["text"]
    r = client.patch(API + "/agents/trader", json={"skills": ["writing/short-replies", "finance/watchlist"]})
    assert r.json()["skills"] == ["writing/short-replies", "finance/watchlist"]
    message(client, "trader")
    got = runner.next()
    assert got["files"]["AGENT.md"]["mode"] == "skills"
    assert got["files"]["AGENT.md"]["skills"] == ["writing/short-replies", "finance/watchlist"]
    runner.finish(got, result="ok", profile={"instructions": "x", "memory": "y", "skills": ["finance/watchlist"]})
    assert client.get(API + "/agents/trader").json()["skills"] == ["finance/watchlist"]  # what the runner reported
    message(client, "trader")
    assert runner.next()["files"]["AGENT.md"]["mode"] == "create"


def test_tasks_of_an_agent(client, runner):
    a = make(client, model="opus", effort="high", tools=["smartmail"])
    take_setup(runner, client, "trader")
    t = new_task(client, title="Daily close", agent="codex", folder="elsewhere", retries=2, agent_id=a["id"])
    assert t["agent_id"] == a["id"]
    assert client.post(API + "/tasks", json={"title": "x", "prompt": "y", "agent_id": 999}).status_code == 404
    run = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert run["agent_id"] == a["id"] and run["agent"] == "claude" and run["model"] == "opus"
    message(client, "trader", "hello")  # queued behind the task run
    got = runner.next()
    assert got["run"]["id"] == run["id"] and got["resume"] is None  # tasks start fresh
    assert got["task"]["folder"] == "~/Desktop/agents/trader" and got["task"]["tools"] == ["smartmail"]
    assert got["task"]["title"] == "Daily close" and got["agent"]["id"] == a["id"]
    assert "You are the agent Trader." in got["prompt"] and '[PingBuddy] Task "Daily close"' in got["prompt"]
    assert runner.next()["run"] is None  # the message turn waits for the task run
    runner.finish(got, status="failed", error="boom")
    assert [r["trigger"] for r in turns(client, "trader")][:2] == ["message", "manual"]  # no retry
    assert client.get(f"{API}/runs", params={"agent": "trader"}).json()["runs"][1]["task_id"] == t["id"]


def test_trash_new_session_and_undo(client, runner):
    a = make(client)
    take_setup(runner, client, "trader")
    message(client, "trader", "queued")
    s = client.post(API + "/agents/trader/new-session", json={}).json()
    assert s["session_id"] == ""
    acts = client.get(API + "/activity").json()["activity"]
    assert acts[0]["action"] == "agent.new_session" and acts[0]["can_undo"]
    assert client.post(f"{API}/activity/{acts[0]['id']}/undo", json={}).status_code == 200
    assert client.get(API + "/agents/trader").json()["session_id"] == "sess-1"

    assert client.delete(API + "/agents/trader").json() == {"ok": True}
    assert client.get(API + "/agents").json()["agents"] == []
    assert client.get(API + "/agents?deleted=1").json()["agents"][0]["id"] == a["id"]
    assert turns(client, a["id"])[0]["status"] == "cancelled"
    assert client.post(API + "/agents/trader/message", json={"text": "x"}).status_code == 404
    undo = client.get(API + "/activity").json()["activity"][0]
    client.post(f"{API}/activity/{undo['id']}/undo", json={})
    assert client.get(API + "/agents").json()["agents"][0]["id"] == a["id"]
    client.delete(API + "/agents/trader")
    assert client.post(API + "/agents/trader/restore", json={}).json()["deleted_at"] is None

    client.patch(API + "/agents/trader", json={"name": "Trader Bot", "time_limit_min": 30})
    acts = client.get(API + "/activity").json()["activity"]
    assert acts[0]["summary"] == "Changed name, time_limit_min of “Trader”"
    client.post(f"{API}/activity/{acts[0]['id']}/undo", json={})
    a = client.get(API + "/agents/trader").json()
    assert a["name"] == "Trader" and a["time_limit_min"] == 20
    created = [x for x in client.get(API + "/activity").json()["activity"] if x["action"] == "agent.create"][0]
    client.post(f"{API}/activity/{created['id']}/undo", json={})
    assert client.get(API + "/agents/trader").json()["deleted_at"]


def test_agent_validation(client):
    bad = [{"name": "x", "agent": "gpt"}, {"name": "x", "time_limit_min": 0}, {"name": "x", "max_turns_per_day": -1},
           {"name": "x", "model": "two words"}, {"name": "x", "tools": ["bad name"]}, {"name": "x", "folder": " "},
           {"name": "x", "pingset_key": "psb_x"}]  # no Pingset URL set yet
    for body in bad:
        assert client.post(API + "/agents", json=body).status_code == 400, body
    assert client.get(API + "/agents/nobody").status_code == 404


def test_migration_from_a_0_1_0_database(tmp_path):
    path = tmp_path / "pingbuddy.sqlite"
    c = sqlite3.connect(path)
    c.executescript(D.SCHEMA)
    c.execute("INSERT INTO schema_version(version) VALUES(1)")
    c.execute("INSERT INTO tasks(title,prompt,agent,schedule,time_limit_min,overlap,missed,retries,retry_delay_min,"
              "max_runs_per_day,notify,mail_priority,run_count,created_at,updated_at) "
              "VALUES('Old task','Do it','claude','{\"kind\":\"manual\"}',30,'skip','once',0,10,0,'failure','normal',1,1,1)")
    c.execute("INSERT INTO runs(task_id,number,trigger,status,scheduled_for,created_at,agent,result) "
              "VALUES(1,1,'manual','done',1,1,'claude','kept')")
    c.execute("INSERT INTO events(run_id,seq,at,kind,text) VALUES(1,1,1,'say','hello')")
    c.commit()
    c.close()

    db = DB(path)
    assert db.val("SELECT version FROM schema_version") == D.SCHEMA_VERSION == 6  # 6: contract 1.5
    run = db.one("SELECT * FROM runs WHERE id=1")
    assert run["result"] == "kept" and run["agent_id"] is None and run["changed"] == "[]" and run["commit_sha"] == ""
    assert db.one("SELECT text FROM events WHERE run_id=1")["text"] == "hello"
    assert db.one("SELECT agent_id FROM tasks WHERE id=1")["agent_id"] is None
    assert db.q("PRAGMA foreign_key_check") == []
    db.x("INSERT INTO runs(task_id,number,trigger,status,scheduled_for,created_at,agent) "
         "VALUES(NULL,1,'message','queued',1,1,'claude')")  # task_id may be empty now
    assert {r["name"] for r in db.q("PRAGMA index_list(runs)")} >= {"runs_task", "runs_status", "runs_agent"}
    DB(path)  # opening again changes nothing


def test_fresh_database_gets_the_same_schema(tmp_path):
    fresh = DB(tmp_path / "a.sqlite")
    c = sqlite3.connect(tmp_path / "b.sqlite")
    c.executescript(D.SCHEMA)
    c.execute("INSERT INTO schema_version(version) VALUES(1)")
    c.commit()
    c.close()
    migrated = DB(tmp_path / "b.sqlite")

    def shape(d):
        return [(r["name"], r["sql"]) for r in d.q("SELECT name, sql FROM sqlite_master ORDER BY name")]

    assert shape(fresh) == shape(migrated)


def test_session_gone_pattern():
    from pingbuddy_server.agents import SESSION_GONE
    for gone in ("No conversation found with session ID: abc", "Session abc no longer exists",
                 "Error: prompt is too long: 210000 tokens", "context window exceeded"):
        assert SESSION_GONE.search(gone), gone
    for other in ("session started", "Failed to start session: network error", "exit code 1"):
        assert not SESSION_GONE.search(other), other

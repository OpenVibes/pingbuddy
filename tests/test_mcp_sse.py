import asyncio
import json
import threading

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from pingbuddy_server.db import SYSTEM


async def _session(live, key, fn):
    async with streamablehttp_client(live.url + "/mcp", headers={"Authorization": f"Bearer {key}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def tools(live, key):
    return {t.name for t in asyncio.run(_session(live, key, lambda s: s.list_tools())).tools}


def call(live, key, name, **args):
    async def go(s):
        return await s.call_tool(name, args)

    res = asyncio.run(_session(live, key, go))
    text = res.content[0].text
    return (False, text) if res.isError else (True, json.loads(text))


def ok(live, key, name, **args):
    good, out = call(live, key, name, **args)
    assert good, out
    return out


def test_mcp_tools_by_scope(live):
    read = {"overview", "list_tasks", "get_task", "list_runs", "get_run", "next_runs", "list_agents", "get_agent",
            "list_pings", "changes"}  # contract 1.3 + changes
    write = {"create_task", "update_task", "delete_task", "run_now", "pause_task", "resume_task", "stop_run", "reply",
             "create_agent", "update_agent", "message_agent", "new_session",  # agent tools: contract 1.1
             "undo_change",  # contract 1.2
             "update_pings", "send_digest",  # contract 1.3
             "continue_run"}  # contract 1.5
    assert tools(live, live.read_key) == read
    assert tools(live, live.key) == read | write
    good, err = call(live, live.read_key, "create_task", title="X", prompt="Y")
    assert not good and "full API key" in err
    for key in (live.runner_key, "pbk_unknown"):
        r = httpx.post(live.url + "/mcp", json={}, headers={"Authorization": "Bearer " + key})
        assert r.status_code in (401, 403)


def test_mcp_create_with_when_and_title_lookup(live):
    t = ok(live, live.key, "create_task", title="Morning brief", prompt="Write it.", when="every weekday at 9:30")
    assert t["schedule"] == {"kind": "weekly", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["09:30"]}
    good, err = call(live, live.key, "create_task", title="Nope", prompt="x", when="whenever you feel like it")
    assert not good and "Couldn't read" in err
    assert [x["title"] for x in ok(live, live.key, "list_tasks")["tasks"]] == ["Morning brief"]
    ok(live, live.key, "create_task", title="Morning walk", prompt="Remind me.")
    assert ok(live, live.key, "get_task", task="BRIEF")["id"] == t["id"]
    assert ok(live, live.key, "get_task", task=str(t["id"]))["title"] == "Morning brief"
    good, err = call(live, live.key, "get_task", task="morning")
    assert not good and "Several tasks match" in err
    up = ok(live, live.key, "update_task", task="brief", when="daily at 8:30", agent="codex")
    assert up["agent"] == "codex" and up["schedule_text"] == "Daily at 08:30"
    paused = ok(live, live.key, "pause_task", task="walk")
    assert paused["paused"] is True and ok(live, live.key, "resume_task", task="walk")["paused"] is False
    run = ok(live, live.key, "run_now", task="brief", prompt_extra="Short today.")
    assert run["trigger"] == "manual"
    got = ok(live, live.read_key, "get_run", run=run["id"], events=True)
    assert "Short today." in got["prompt"] and got["events"] == []
    assert ok(live, live.read_key, "list_runs", task="brief")["runs"][0]["id"] == run["id"]
    assert ok(live, live.key, "stop_run", run=run["id"])["status"] == "cancelled"
    assert ok(live, live.read_key, "next_runs", schedule={"kind": "daily", "times": ["09:00"]}, count=2)["text"] == "Daily at 09:00"
    assert "next" in ok(live, live.read_key, "overview")
    good, err = call(live, live.key, "reply", run=run["id"], text="hi")
    assert not good
    assert ok(live, live.key, "delete_task", task="walk") == {"ok": True}
    acts = [a for a in live.app.state.ws.activity(50) if a["action"].startswith("task.")]
    assert acts[0]["via"] == "mcp" and acts[0]["who"] == "test agent" and acts[0]["can_undo"]
    live.app.state.ws.undo(SYSTEM, acts[0]["id"])
    assert len(ok(live, live.key, "list_tasks")["tasks"]) == 2


def test_sse_stream(live):
    frames, ready = [], threading.Event()

    def listen():
        with httpx.stream("GET", live.url + "/api/v1/stream", headers={"Authorization": "Bearer " + live.read_key},
                          timeout=10) as r:
            assert r.headers["content-type"].startswith("text/event-stream")
            for line in r.iter_lines():
                ready.set()
                if line.startswith("data: "):
                    frames.append(json.loads(line[6:]))
                    if frames[-1]["type"] == "run.queued":
                        return

    th = threading.Thread(target=listen, daemon=True)
    th.start()
    assert ready.wait(5)
    h = {"Authorization": "Bearer " + live.key}
    t = httpx.post(live.url + "/api/v1/tasks", json={"title": "Live", "prompt": "Go"}, headers=h).json()
    httpx.post(f"{live.url}/api/v1/tasks/{t['id']}/run", json={}, headers=h)
    th.join(10)
    assert {"type": "task.changed", "id": t["id"]} in frames and frames[-1]["type"] == "run.queued"


def test_mcp_agent_tools(live):
    async def create(s):  # `name` is also ok()'s own argument
        return await s.call_tool("create_agent", {"name": "Paper watcher", "role": "Finds papers.", "agent": "codex",
                                                  "skills": ["research/papers"], "time_limit_min": 15})

    a = json.loads(asyncio.run(_session(live, live.key, create)).content[0].text)
    assert a["slug"] == "paper-watcher" and a["agent"] == "codex" and a["time_limit_min"] == 15
    assert [x["slug"] for x in ok(live, live.read_key, "list_agents")["agents"]] == ["paper-watcher"]
    assert ok(live, live.read_key, "get_agent", agent="Paper Watcher")["id"] == a["id"]
    assert ok(live, live.read_key, "get_agent", agent=a["id"])["slug"] == "paper-watcher"
    up = ok(live, live.key, "update_agent", agent="paper-watcher", cli="claude", model="sonnet", role="Reads papers.")
    assert up["agent"] == "claude" and up["model"] == "sonnet" and up["role"] == "Reads papers."
    run = ok(live, live.key, "message_agent", agent="paper-watcher", text="Anything new?")
    assert run["trigger"] == "message" and run["agent_id"] == a["id"] and run["task_title"] == "Paper watcher"
    assert ok(live, live.key, "new_session", agent="paper-watcher")["session_id"] == ""
    undo = ok(live, live.key, "undo_change", agent="paper-watcher", commit="abc1234")
    assert undo["trigger"] == "undo" and undo["input"] == "abc1234"
    good, err = call(live, live.read_key, "message_agent", agent="paper-watcher", text="x")
    assert not good and "full API key" in err
    acts = [x for x in live.app.state.ws.activity(50) if x["action"].startswith("agent.")]
    assert {x["via"] for x in acts} == {"mcp"} and acts[-1]["action"] == "agent.create"


def test_sse_agent_changed(live):
    frames, ready = [], threading.Event()

    def listen():
        with httpx.stream("GET", live.url + "/api/v1/stream", headers={"Authorization": "Bearer " + live.read_key},
                          timeout=10) as r:
            for line in r.iter_lines():
                ready.set()
                if line.startswith("data: "):
                    frames.append(json.loads(line[6:]))
                    if frames[-1]["type"] == "agent.changed":
                        return

    th = threading.Thread(target=listen, daemon=True)
    th.start()
    assert ready.wait(5)
    a = httpx.post(live.url + "/api/v1/agents", json={"name": "Trader"},
                   headers={"Authorization": "Bearer " + live.key}).json()
    th.join(10)
    assert frames[-1] == {"type": "agent.changed", "id": a["id"]}


def test_mcp_pings_tools(live):
    out = ok(live, live.key, "update_pings", quiet={"enabled": True, "from": "22:00"}, long_reply_chars=900)
    assert out["quiet"] == {"enabled": True, "from": "22:00", "to": "08:00"} and out["long_reply_chars"] == 900
    good, err = call(live, live.key, "update_pings", routes={"reply": {"mail": "sometimes"}})
    assert not good and "if_long" in err
    assert ok(live, live.read_key, "list_pings") == {"pings": []}
    assert ok(live, live.key, "send_digest") == {"ok": False, "error": "Link Ping Mail in Settings first."}
    act = live.app.state.ws.activity(1)[0]
    assert act["via"] == "mcp" and act["summary"] == "Changed quiet hours; changed the long-reply length"

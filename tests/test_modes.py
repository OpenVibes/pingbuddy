"""Visible and ping modes, Continue (contract 1.5): the server side."""

from .conftest import API, bearer, make_key, new_task


def last_activity(client):
    return client.get(API + "/activity").json()["activity"][0]


def finished(client, runner, task_id=None, **finish):
    """A run of a task taken and finished by the runner."""
    task = new_task(client, agent="claude") if task_id is None else {"id": task_id}
    client.post(f"{API}/tasks/{task['id']}/run", json={})
    got = runner.next()
    runner.finish(got, **({"result": "Done.", "session_id": "sess-1"} | finish))
    return got["run"]


def test_ping_target_is_required_for_ping_mode_and_undoable(client):
    r = client.post(API + "/tasks", json={"title": "Nudge", "prompt": "Go on.", "mode": "ping"})
    assert r.status_code == 400 and r.json()["detail"] == "Pick the tmux session to type into (ping_target)."
    r = client.post(API + "/tasks", json={"title": "Nudge", "prompt": "Go on.", "mode": "ping", "ping_target": "a b"})
    assert r.status_code == 400 and "ping_target" in r.json()["detail"]
    t = new_task(client, mode="ping", ping_target="work:1.0")
    assert t["mode"] == "ping" and t["ping_target"] == "work:1.0"
    r = client.patch(f"{API}/tasks/{t['id']}", json={"ping_target": ""})
    assert r.status_code == 400  # still in ping mode
    t2 = client.patch(f"{API}/tasks/{t['id']}", json={"mode": "fresh", "ping_target": ""}).json()
    assert t2["mode"] == "fresh" and t2["ping_target"] == ""
    a = last_activity(client)
    assert a["summary"] == "Changed mode, ping_target of “Morning brief”"
    assert client.post(f"{API}/activity/{a['id']}/undo", json={}).json() == {"ok": True}
    t3 = client.get(f"{API}/tasks/{t['id']}").json()
    assert t3["mode"] == "ping" and t3["ping_target"] == "work:1.0"
    assert new_task(client, title="Plain")["ping_target"] == ""


def test_runner_gets_mode_and_target(client, runner):
    t = new_task(client, mode="ping", ping_target="work")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    assert got["run"]["mode"] == "ping" and got["task"]["ping_target"] == "work"


def test_heartbeat_sessions_show_on_runners(client, runner):
    runner.next()  # the runner's row
    sessions = [{"target": "work", "agent": "claude", "cwd": "/home/u/x", "sandboxed": True,
                 "since": "2026-12-18T03:00:00+00:00"},
                {"target": "bare:0.1", "agent": "codex", "cwd": "", "sandboxed": False},
                {"target": "odd", "agent": "vim", "cwd": "", "sandboxed": False}]
    r = client.post(API + "/runner/heartbeat", json={"name": "pc", "sessions": sessions}, headers=runner.h)
    assert r.json() == {"ok": True}
    got = client.get(API + "/runners").json()["runners"][0]["sessions"]
    assert got == [sessions[0], sessions[1] | {"since": None}]  # unknown CLIs dropped
    many = [{"target": f"s{i}", "agent": "claude", "cwd": "", "sandboxed": True} for i in range(70)]
    client.post(API + "/runner/heartbeat", json={"name": "pc", "sessions": many}, headers=runner.h)
    assert len(client.get(API + "/runners").json()["runners"][0]["sessions"]) == 50
    assert client.post(API + "/runner/heartbeat", json={"name": "pc"}, headers=bearer(make_key(client, "read"))
                       ).status_code == 403


def test_continue_reopens_a_finished_run_visibly(client, runner):
    first = finished(client, runner)
    r = client.post(f"{API}/runs/{first['id']}/continue", json={"text": "Also check the logs."})
    assert r.status_code == 200
    run = r.json()
    assert (run["trigger"], run["mode"], run["parent_run_id"], run["agent"]) == ("continue", "visible", first["id"],
                                                                               "claude")
    got = runner.next()
    assert got["run"]["id"] == run["id"] and got["resume"] == "sess-1"
    assert got["prompt"] == "Also check the logs."  # the conversation has its context already
    assert last_activity(client)["summary"] == "Continued run 1 of “Morning brief”"
    runner.finish(got, result="Checked.", session_id="sess-1")
    again = client.post(f"{API}/runs/{run['id']}/continue", json={}).json()  # no text: just reopen it
    assert runner.next()["prompt"] == "" and again["mode"] == "visible"


def test_continue_refusals(client, runner):
    t = new_task(client, agent="agy")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    r = client.post(f"{API}/runs/{got['run']['id']}/continue", json={})
    assert r.status_code == 409  # still going
    runner.finish(got, result="ok", session_id="c-1")
    r = client.post(f"{API}/runs/{got['run']['id']}/continue", json={})
    assert r.status_code == 400 and r.json()["detail"] == "This agent can't reopen a conversation"
    no_session = finished(client, runner, session_id="")
    assert client.post(f"{API}/runs/{no_session['id']}/continue", json={}).status_code == 409
    read = bearer(make_key(client, "read"))
    first = finished(client, runner)
    assert client.post(f"{API}/runs/{first['id']}/continue", json={}, headers=read).status_code == 403


def test_continue_an_agent_turn_keeps_that_conversation(client, runner):
    client.post(API + "/agents", json={"name": "Trader", "role": "Watches my stocks."})
    setup = runner.next()
    runner.finish(setup, result="Hi.", session_id="old-sess")
    client.post(API + "/agents/trader/message", json={"text": "Hello"})
    runner.finish(runner.next(), result="Hey.", session_id="new-sess")
    run = client.post(f"{API}/runs/{setup['run']['id']}/continue", json={"text": "Back to that"}).json()
    assert run["agent_id"] and run["task_id"] is None and run["mode"] == "visible"
    got = runner.next()
    assert got["resume"] == "old-sess" and got["prompt"] == "Back to that"


def test_runner_can_finish_needs_you_with_the_screen_and_send_log_events(client, runner):
    t = new_task(client, mode="visible")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    assert runner.call(got, "events", {"events": [{"kind": "log", "text": "Reading files…"}]}).status_code == 200
    done = runner.finish(got, status="needs_you", result="Halfway.", session_id="s-9",
                         question="Shall I delete the old files? (y/n)")
    assert (done["status"], done["question"], done["session_id"]) == ("needs_you", "Shall I delete the old files? (y/n)",
                                                                       "s-9")
    events = client.get(f"{API}/runs/{got['run']['id']}/events").json()["events"]
    assert events[-1]["kind"] == "log"
    reply = client.post(f"{API}/runs/{got['run']['id']}/reply", json={"text": "y"}).json()
    assert reply["mode"] == "visible" and runner.next()["resume"] == "s-9"

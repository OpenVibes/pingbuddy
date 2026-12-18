"""The Pingset link and Tasteful, against in-process fakes of both (no real network)."""

from .conftest import API, FakePingset, FakeTasteful, new_task, wait_for


def link(client, pingset, **kw) -> dict:
    assert client.patch(API + "/settings", json={"pingset": {"url": pingset.url}}).status_code == 200
    r = client.post(API + "/agents", json={"name": "Trader", "pingset_key": FakePingset.KEY} | kw)
    assert r.status_code == 200, r.text
    return r.json()


def turn_done(runner, ws, **finish) -> dict:
    got = runner.next()
    assert got["run"], "no turn waiting"
    runner.finish(got, **finish)
    ws.pingset.drain()
    return got


def test_settings_links(client, pingset, tasteful_server):
    s = client.patch(API + "/settings", json={"pingset": {"url": pingset.url + "/"},
                                              "tasteful": {"url": tasteful_server.url, "key": "wrong"}}).json()
    assert s["pingset"] == {"url": pingset.url}
    assert s["tasteful"]["ok"] is False and s["tasteful"]["error"] == "Tasteful didn't accept the key."
    s = client.patch(API + "/settings", json={"tasteful": {"key": FakeTasteful.KEY}}).json()
    assert s["tasteful"] == {"url": tasteful_server.url, "key_last4": "9876", "ok": True, "error": ""}
    assert FakeTasteful.KEY not in client.get(API + "/settings").text
    assert client.patch(API + "/settings", json={"pingset": {"url": "ftp://x"}}).status_code == 400
    acts = [a["summary"] for a in client.get(API + "/activity").json()["activity"]]
    assert "Changed the Tasteful link" in acts and any("Pingset URL" in a for a in acts)


def test_key_is_checked_and_never_returned(client, pingset):
    client.patch(API + "/settings", json={"pingset": {"url": pingset.url}})
    r = client.post(API + "/agents", json={"name": "Trader", "pingset_key": "psb_wrong"})
    assert r.status_code == 400 and r.json()["detail"].startswith("Pingset didn't accept the key.")
    a = link(client, pingset)
    assert a["pingset"] == {"linked": True, "key_last4": "1234", "agent_user_id": "u-bot", "chat_id": "", "error": ""}
    assert FakePingset.KEY not in client.get(API + "/agents/trader").text
    assert FakePingset.KEY not in str(client.app.state.ws.db.q("SELECT * FROM activity"))
    a = client.patch(API + "/agents/trader", json={"pingset_key": ""}).json()
    assert a["pingset"]["linked"] is False and a["pingset"]["agent_user_id"] == ""


def test_chat_turn_round_trip(client, runner, pingset, ws):
    link(client, pingset)
    turn_done(runner, ws, result="Hi, I'm Trader.\nPINGBUDDY: notify")  # the setup turn has no chat
    assert pingset.sent == [] and pingset.profiles[-1]["name"] == "Trader"

    mid = pingset.message("How did INFY do?")
    turn = wait_for(lambda: [r for r in client.get(API + "/runs?agent=trader").json()["runs"] if r["chat_id"]])[0]
    assert turn["trigger"] == "message" and turn["chat_id"] == "c-1" and turn["input"] == "How did INFY do?"
    assert client.get(API + "/agents/trader").json()["pingset"]["chat_id"] == "c-1"
    got = runner.next()
    assert "Message from Maya at" in got["prompt"]
    ws.pingset.drain()
    assert pingset.statuses[-1] == {"state": "working", "line": "Starting", "chat_id": "c-1"}
    ws.pingset.lines[got["run"]["id"]] = (0.0, "Starting")  # pretend the last line went out long ago
    runner.call(got, "events", {"events": [{"kind": "tool", "text": "Bash: ls -la"},
                                           {"kind": "tool", "text": "Read: /srv/agents/trader/NOTES.md"}]})
    runner.call(got, "events", {"events": [{"kind": "tool", "text": "WebSearch: INFY results"}]})  # within 5 s
    ws.pingset.drain()
    assert pingset.statuses[-1] == {"state": "working", "line": "Reading NOTES.md", "chat_id": "c-1"}
    assert client.get(API + "/agents/trader").json()["status_line"] == "Searching the web"

    runner.finish(got, result="INFY closed up 1.2%.\nPINGBUDDY: notify", commit="c0ffee",
                  changed=["MEMORY.md", "AGENT.md", "notes.md"],
                  profile={"instructions": "# Trader", "memory": "# Memory\n- likes short replies", "skills": []})
    ws.pingset.drain()
    reply, memory, instructions = pingset.sent[-3:]
    assert reply == {"chat_id": "c-1", "body": "INFY closed up 1.2%.", "reply_to_id": mid, "id": reply["id"]}
    # 1.2: the change lines are cards with an Undo button instead of notes.
    undo = [{"id": "undo:c0ffee", "label": "Undo", "style": "plain"}]
    assert memory["card"] == {"text": "Memory updated: Turn 2: INFY closed up 1.2%.", "buttons": undo, "single_use": True}
    assert instructions["card"]["text"] == "Instructions updated: Turn 2: INFY closed up 1.2%."
    assert pingset.statuses[-1] == {"state": "idle", "line": "", "chat_id": "c-1"}
    p = pingset.profiles[-1]
    assert p["memory"] == "# Memory\n- likes short replies" and p["runs_on"]["folder"] == "~/Desktop/agents/trader"
    assert set(p) == {"name", "role", "instructions", "memory", "skills", "runs_on", "schedules", "updated_at",
                      "history"}  # history: 1.2


def test_updates_media_press_and_self(client, runner, pingset, ws):
    link(client, pingset)
    turn_done(runner, ws, result="hello")
    pingset.message("I am the bot talking", sender="u-bot")
    pingset.message("", kind="pdf", media={"id": "md-1", "filename": "q3.pdf", "category": "pdf"})
    pingset.chat["c-1"] = [{"id": "card-1", "card": {"text": "Buy?", "buttons": [{"id": "b1", "label": "Track it"}]}}]
    pingset.push("press", message_id="card-1", button_id="b1", user_id="u-maya", chat_id="c-1")
    pingset.push("chat", chat={"id": "c-9"})
    turn = wait_for(lambda: [r for r in client.get(API + "/runs?agent=trader").json()["runs"]
                             if "Button" in r["input"]])[0]
    assert turn["input"] == "[pdf attached: q3.pdf; attachments aren't read yet]\n\n[Button pressed: Track it]"
    assert turn["trigger"] == "message"  # the press joined the queued turn of the same chat
    assert len(client.get(API + "/runs?agent=trader").json()["runs"]) == 2  # the bot's own message made nothing


def test_failure_lines_and_long_results(client, runner, pingset, ws):
    link(client, pingset, time_limit_min=7)
    turn_done(runner, ws, result="hello")
    cases = [("failed", {"error": "Traceback\nboom"}, "I couldn't finish: Traceback"),
             ("timeout", {}, "I stopped at my time limit (7 min)."),
             ("limited", {}, "I hit a usage limit; try again later."),
             ("done", {"result": "x" * 13_000}, None)]
    for i, (status, extra, text) in enumerate(cases):
        pingset.message(f"try {i}")
        wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
        got = turn_done(runner, ws, status=status, **extra)
        body = pingset.sent[-1]["body"]
        if text:
            assert body == text
        else:
            assert len(body) < 12_100 and body.endswith(f"… (the rest is in PingBuddy: /app/#/run/{got['run']['id']})")
    pingset.message("try stop")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    before = len(pingset.sent)
    turn_done(runner, ws, status="stopped")
    assert len(pingset.sent) == before  # 1.3: stopped runs never ping


def test_needs_you_and_cap(client, runner, pingset, ws):
    link(client, pingset, max_turns_per_day=2)
    turn_done(runner, ws, result="hello")
    pingset.message("Add a fund?")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    turn_done(runner, ws, result="I can.\nPINGBUDDY: ask Mid-cap or small-cap?")
    assert pingset.sent[-1]["body"] == "I can.\n\nMid-cap or small-cap?"
    assert pingset.statuses[-1] == {"state": "needs_you", "line": "Mid-cap or small-cap?", "chat_id": "c-1"}
    mid = pingset.message("Third turn today")
    wait_for(lambda: pingset.sent[-1]["body"] == "I've reached today's limit of 2 turns.")
    assert pingset.sent[-1]["reply_to_id"] == mid


def test_scheduled_results_go_to_the_home_chat(client, runner, pingset, ws):
    a = link(client, pingset)
    turn_done(runner, ws, result="hello")
    t = new_task(client, title="Close report", notify="changed", agent_id=a["id"],
                 schedule={"kind": "daily", "times": ["18:00"]})
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    turn_done(runner, ws, result="Nothing new.\nPINGBUDDY: quiet")
    assert pingset.sent == []  # quiet, and no home chat yet anyway
    pingset.message("hi")
    wait_for(lambda: client.get(API + "/agents/trader").json()["pingset"]["chat_id"] == "c-1")
    turn_done(runner, ws, result="Hello.")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    turn_done(runner, ws, result="TCS fell 3%.\nPINGBUDDY: notify")
    assert pingset.sent[-1] == {"chat_id": "c-1", "body": "TCS fell 3%.", "id": pingset.sent[-1]["id"]}
    assert pingset.profiles[-1]["schedules"][0]["title"] == "Close report"
    assert pingset.profiles[-1]["schedules"][0]["schedule_text"].startswith("Daily at 18:00")
    client.patch(f"{API}/tasks/{t['id']}", json={"notify": "never"})
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    before = len(pingset.sent)
    turn_done(runner, ws, result="Again.\nPINGBUDDY: notify")
    assert len(pingset.sent) == before


def test_back_off_and_error(client, pingset, ws):
    link(client, pingset)
    pingset.down = True
    wait_for(lambda: client.get(API + "/agents/trader").json()["pingset"]["error"] == "Pingset answered 503: down.")
    pingset.down = False
    wait_for(lambda: client.get(API + "/agents/trader").json()["pingset"]["error"] == "", 15)


def test_polls_follow_agents_and_settings(client, pingset, ws):
    a = link(client, pingset)
    wait_for(lambda: a["id"] in ws.pingset.polls)
    client.patch(API + "/agents/trader", json={"enabled": False})
    assert a["id"] not in ws.pingset.polls
    client.patch(API + "/agents/trader", json={"enabled": True})
    assert a["id"] in ws.pingset.polls
    client.patch(API + "/settings", json={"pingset": {"url": ""}})
    assert ws.pingset.polls == {}
    client.patch(API + "/settings", json={"pingset": {"url": pingset.url}})
    client.delete(API + "/agents/trader")
    assert ws.pingset.polls == {}


def test_skills_from_tasteful(client, runner, tasteful_server):
    client.patch(API + "/settings", json={"tasteful": {"url": tasteful_server.url, "key": FakeTasteful.KEY}})
    client.post(API + "/agents", json={"name": "Trader", "skills": ["writing/short-replies", "finance/missing"]})
    got = runner.next()
    text = got["files"]["SKILLS.md"]["text"]
    assert got["files"]["SKILLS.md"]["mode"] == "replace"
    assert text.startswith("# writing/short-replies\n\n# Short replies\n\n- Keep it under three lines.")
    assert "# finance/missing\n\nCouldn't fetch this skill: Tasteful answered 404." in text

"""Pings (contract 1.3): the routing table, quiet hours and held results, the long split, agent mails and replies,
the digest, retries, the routes. Pingset and Ping Mail are in-process fakes; the clock is moved by hand
(it starts at 09:00 in Asia/Kolkata, a Friday)."""

from pingbuddy_server.app import create_app
from pingbuddy_server.pingrules import MORE, inside, short

from .conftest import API, FakePingset, bearer, make_key, new_task, settings, wait_for

TRADER_TURN = "Turn 3: INFY closed up."


def link_mail(client, mailserver):
    r = client.patch(API + "/settings", json={"mail": {"enabled": True, "url": mailserver.url, "key": "smk_send_key_1234"}})
    assert r.status_code == 200, r.text


def make_agent(client, runner, pingset, ws, **kw) -> dict:
    """Trader, linked to the fake Pingset, set up, with its home chat c-1 known."""
    assert client.patch(API + "/settings", json={"pingset": {"url": pingset.url}}).status_code == 200
    r = client.post(API + "/agents", json={"name": "Trader", "pingset_key": FakePingset.KEY} | kw)
    assert r.status_code == 200, r.text
    finish(runner, ws, result="Hi, I'm Trader.")  # the setup turn: no chat yet, short, so no ping
    pingset.message("hi")
    wait_for(lambda: client.get(API + "/agents/trader").json()["pingset"]["chat_id"] == "c-1")
    finish(runner, ws, result="Hello.")
    return r.json()


def finish(runner, ws, **body) -> dict:
    got = runner.next()
    assert got["run"], "nothing waiting"
    runner.finish(got, **body)
    ws.pingset.drain()
    return got


def pings(client, **q) -> list[dict]:
    return client.get(API + "/pings", params=q).json()["pings"]


def tick(ws) -> None:
    ws.pings.tick()
    ws.pings.drain()


# ---------------------------------------------------------------------------------------------- rules


def test_settings_defaults_validation_and_undo(client):
    p = client.get(API + "/settings").json()["pings"]
    assert p["routes"] == {
        "reply": {"chat": True, "mail": "if_long", "priority": "normal"},
        "needs_you": {"chat": True, "mail": "always", "priority": "high"},
        "result": {"chat": True, "mail": "always", "priority": "normal"},
        "failed": {"chat": True, "mail": "always", "priority": "high"},
    }
    assert p["quiet"] == {"enabled": False, "from": "23:00", "to": "08:00"}
    assert p["digest"] == {"enabled": False, "at": "21:00"} and p["long_reply_chars"] == 1500

    s = client.patch(API + "/settings", json={"pings": {"routes": {"reply": {"mail": "always"}},
                                                        "quiet": {"enabled": True}}}).json()["pings"]
    assert s["routes"]["reply"] == {"chat": True, "mail": "always", "priority": "normal"}
    assert s["quiet"] == {"enabled": True, "from": "23:00", "to": "08:00"}
    for bad in ({"routes": {"lunch": {"chat": True}}}, {"routes": {"reply": {"mail": "sometimes"}}},
                {"routes": {"reply": {"priority": "max"}}}, {"routes": {"reply": {"chat": "yes"}}},
                {"quiet": {"from": "25:00"}}, {"quiet": {"from": "08:00"}}, {"digest": {"at": "9pm"}},
                {"long_reply_chars": 299}, {"long_reply_chars": 12_001}, {"colour": "red"}):
        r = client.patch(API + "/settings", json={"pings": bad})
        assert r.status_code == 400, bad
    act = client.get(API + "/activity").json()["activity"][0]
    assert act["summary"] == "Changed the ping routes; changed quiet hours" and act["can_undo"]
    assert client.post(f"{API}/activity/{act['id']}/undo").status_code == 200
    assert client.get(API + "/settings").json()["pings"]["routes"]["reply"]["mail"] == "if_long"


def test_agent_pings_validation_and_undo(client):
    a = client.post(API + "/agents", json={"name": "Trader"}).json()
    assert a["pings"] == {"hours": None, "routes": {}}
    body = {"hours": ["22:00", "06:00"], "routes": {"reply": {"chat": False}}}
    a = client.patch(API + "/agents/trader", json={"pings": body}).json()
    assert a["pings"] == body
    for bad in ({"hours": ["09:00"]}, {"hours": ["09:00", "09:00"]}, {"routes": {"reply": {"mail": "x"}}},
                {"mute": True}):
        assert client.patch(API + "/agents/trader", json={"pings": bad}).status_code == 400, bad
    act = client.get(API + "/activity").json()["activity"][0]
    assert act["summary"] == "Changed pings of “Trader”"
    client.post(f"{API}/activity/{act['id']}/undo")
    assert client.get(API + "/agents/trader").json()["pings"] == {"hours": None, "routes": {}}


def test_windows_and_the_long_cut():
    assert inside(9 * 60, "08:30", "09:30") and not inside(10 * 60, "08:30", "09:30")
    assert inside(23 * 60 + 30, "23:00", "08:00") and inside(3 * 60, "23:00", "08:00")  # wraps midnight
    assert not inside(8 * 60, "23:00", "08:00") and not inside(12 * 60, "23:00", "08:00")

    para = "First paragraph.\n\n" + "word " * 200
    assert short(para) == "First paragraph." + MORE
    sentences = ("This is a sentence. " * 40).strip()  # 800 chars, a sentence end every 20
    cut = short(sentences)
    body = cut.removesuffix(MORE)
    assert cut.endswith("\n\n… the full reply is in Ping Mail.") and body.endswith(".") and len(body) <= 600
    assert len(body) > 580  # the last sentence end before 600, not an earlier one
    assert len(short("x" * 900).removesuffix(MORE)) == 600  # no end at all: a hard cut


# ---------------------------------------------------------------------------------------------- the table


def test_reply_short_goes_to_chat_only(client, runner, pingset, mailserver, ws):
    link_mail(client, mailserver)
    make_agent(client, runner, pingset, ws)
    mid = pingset.message("How did INFY do?")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    got = finish(runner, ws, result="INFY closed up 1.2%.")
    assert pingset.sent[-1]["body"] == "INFY closed up 1.2%." and pingset.sent[-1]["reply_to_id"] == mid
    assert mailserver.mails == []  # if_long, and it's short
    p = pings(client)[0]
    assert (p["event"], p["chat"], p["mail"], p["priority"], p["run_id"]) == ("reply", "sent", "off", "normal",
                                                                              got["run"]["id"])
    assert p["title"] == "Trader" and p["summary"] == "INFY closed up 1.2%."


def test_long_reply_short_in_chat_full_in_mail(client, runner, pingset, mailserver, ws):
    ws.settings.public_url = "http://100.64.0.1:8750"
    link_mail(client, mailserver)
    make_agent(client, runner, pingset, ws)
    pingset.message("Write me the long version")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    long = "Markets were busy today.\n\n" + "INFY rose on strong results and a raised outlook. " * 40
    got = finish(runner, ws, result=long)
    chat = pingset.sent[-1]["body"]
    assert chat.startswith("Markets were busy today.\n\nINFY rose") and chat.endswith(".\n\n… the full reply is in Ping Mail.")
    assert len(chat.removesuffix(MORE)) <= 600 and chat == short(long)
    mail = mailserver.mails[-1]
    run_id = got["run"]["id"]
    assert mail["thread"] == "agent-trader" and mail["sender"] == "Trader" and mail["kind"] == "agent"
    assert mail["subject"] == "Trader: Markets were busy today." and mail["priority"] == "normal"
    assert mail["body"] == long.strip() + f"\n\nhttp://100.64.0.1:8750/app/#/run/{run_id}"
    assert "needs_reply" not in mail
    p = pings(client)[0]
    assert (p["chat"], p["mail"], p["mail_id"]) == ("sent", "sent", mail["id"])


def test_if_long_without_a_mail_link_sends_the_whole_reply(client, runner, pingset, ws):
    make_agent(client, runner, pingset, ws)
    pingset.message("Long one please")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    long = "Line of text. " * 200
    finish(runner, ws, result=long)
    assert pingset.sent[-1]["body"] == long.strip()
    assert pings(client)[0]["mail"] == "off"


def test_needs_you_and_mail_reply_becomes_a_turn_in_that_chat(client, runner, pingset, mailserver, ws):
    mailserver.old = True  # 1.4: without mailboxes (Ping Mail before 0.3.0) the 1.3 reply watcher still answers
    link_mail(client, mailserver)
    make_agent(client, runner, pingset, ws)
    pingset.message("Add a fund?", chat_id="c-7")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    asked = finish(runner, ws, result="I can.\nPINGBUDDY: ask Mid-cap or small-cap?", session_id="sess-1")
    assert pingset.sent[-1] == {"chat_id": "c-7", "body": "I can.\n\nMid-cap or small-cap?",
                                "reply_to_id": pingset.sent[-1]["reply_to_id"], "id": pingset.sent[-1]["id"]}
    mail = mailserver.mails[-1]
    assert mail["subject"] == "Mid-cap or small-cap?" and mail["needs_reply"] is True and mail["priority"] == "high"
    assert mail["thread"] == "agent-trader" and mail["body"] == "I can.\n\nMid-cap or small-cap?"
    p = pings(client)[0]
    assert (p["event"], p["chat"], p["mail"], p["priority"]) == ("needs_you", "sent", "sent", "high")

    mailserver.answer(mail["id"], "Small-cap, please")
    turn = wait_for(lambda: [r for r in client.get(API + "/runs?agent=trader").json()["runs"]
                             if r["input"] == "Small-cap, please"])[0]
    assert turn["trigger"] == "message" and turn["chat_id"] == "c-7" and turn["parent_run_id"] == asked["run"]["id"]
    nxt = runner.next()
    assert nxt["resume"] == "sess-1"  # resuming as usual
    act = client.get(API + "/activity").json()["activity"][0]
    assert act["action"] == "run.reply" and act["who"] == "Ping Mail"


def test_results_and_failures(client, runner, pingset, mailserver, ws):
    link_mail(client, mailserver)
    a = make_agent(client, runner, pingset, ws)
    t = new_task(client, title="Close report", notify="result", mail_priority="low", agent_id=a["id"])
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, result="TCS fell 3%.\nPINGBUDDY: notify")
    assert pingset.sent[-1] == {"chat_id": "c-1", "body": "TCS fell 3%.", "id": pingset.sent[-1]["id"]}
    mail = mailserver.mails[-1]
    assert mail["priority"] == "low" and mail["thread"] == f"pingbuddy-task-{t['id']}"  # the 1.0 composition
    p = pings(client, task=t["id"])[0]
    assert (p["event"], p["chat"], p["mail"], p["priority"]) == ("result", "sent", "sent", "low")

    plain = new_task(client, title="Backup", notify="failure")  # no agent: no chat
    client.post(f"{API}/tasks/{plain['id']}/run", json={})
    finish(runner, ws, status="failed", error="disk full")
    p = pings(client, task=plain["id"])[0]
    assert (p["event"], p["chat"], p["mail"], p["priority"]) == ("failed", "off", "sent", "high")
    assert mailserver.mails[-1]["subject"] == "Run 1 failed"

    silent = new_task(client, title="Silent", notify="never")
    client.post(f"{API}/tasks/{silent['id']}/run", json={})
    finish(runner, ws, status="failed", error="boom")
    assert pings(client, task=silent["id"]) == []

    pingset.message("try something")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    finish(runner, ws, status="timeout")
    assert pingset.sent[-1]["body"] == "I stopped at my time limit (20 min)."
    assert mailserver.mails[-1]["subject"] == "Trader: I stopped at my time limit (20 min)."
    assert pings(client)[0]["event"] == "failed"


def test_routes_and_agent_overrides(client, runner, pingset, mailserver, ws):
    link_mail(client, mailserver)
    make_agent(client, runner, pingset, ws)
    client.patch(API + "/settings", json={"pings": {"routes": {"reply": {"mail": "always", "priority": "urgent"}}}})
    pingset.message("one")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    finish(runner, ws, result="Short answer.")
    assert mailserver.mails[-1]["priority"] == "urgent" and pingset.sent[-1]["body"] == "Short answer."
    client.patch(API + "/agents/trader", json={"pings": {"routes": {"reply": {"chat": False, "priority": "low"}}}})
    before = len(pingset.sent)
    pingset.message("two")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    finish(runner, ws, result="Mail only.")
    assert len(pingset.sent) == before and mailserver.mails[-1]["priority"] == "low"
    assert pingset.statuses[-1]["state"] == "idle"  # the status still follows the turn
    p = pings(client, agent="trader")[0]
    assert (p["chat"], p["mail"]) == ("off", "sent")


# ---------------------------------------------------------------------------------------------- quiet hours


def test_quiet_hours_hold_results_and_release_them(client, runner, pingset, mailserver, ws, clock):
    link_mail(client, mailserver)
    a = make_agent(client, runner, pingset, ws)
    client.patch(API + "/settings", json={"pings": {"quiet": {"enabled": True, "from": "23:00", "to": "09:30"}}})
    t = new_task(client, title="Close report", notify="result", agent_id=a["id"])
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    sent, mails = len(pingset.sent), len(mailserver.mails)
    finish(runner, ws, result="TCS fell 3%.\n\nDetails follow.\nPINGBUDDY: notify")
    assert len(pingset.sent) == sent and len(mailserver.mails) == mails  # held
    held = pings(client)[0]
    assert (held["event"], held["chat"], held["mail"]) == ("result", "held", "held")

    pingset.message("still there?")  # replies go out as usual in quiet hours
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    finish(runner, ws, result="Yes.")
    assert pingset.sent[-1]["body"] == "Yes."

    tick(ws)  # 09:00: still quiet
    assert pings(client, task=t["id"])[0]["chat"] == "held"
    clock.advance(30 * 60)  # 09:30
    tick(ws)
    assert pingset.sent[-1]["body"] == "While you were away:\n• Close report: TCS fell 3%."
    mail = mailserver.mails[-1]
    assert mail["subject"] == "Held results" and mail["priority"] == "low" and mail["thread"] == "pingbuddy-held"
    assert mail["sender"] == "PingBuddy" and mail["body"] == "## Close report\n\nTCS fell 3%.\n\nDetails follow."
    release = pings(client)[0]
    assert (release["event"], release["chat"], release["mail"]) == ("held", "sent", "sent")
    assert (lambda p: (p["chat"], p["mail"]))(pings(client, task=t["id"])[0]) == ("sent", "sent")
    tick(ws)
    assert len([p for p in pings(client) if p["event"] == "held"]) == 1  # released once


def test_held_results_survive_a_restart(client, runner, pingset, mailserver, ws, clock, tmp_path):
    link_mail(client, mailserver)
    client.patch(API + "/settings", json={"pings": {"quiet": {"enabled": True, "from": "08:00", "to": "09:30"}}})
    t = new_task(client, title="Backup", notify="result")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, result="Backed up 3 GB.\nPINGBUDDY: notify")
    assert pings(client)[0]["mail"] == "held" and mailserver.mails == []

    again = create_app(settings(tmp_path), now=clock).state.ws  # a new server on the same data
    clock.advance(40 * 60)
    tick(again)
    assert mailserver.mails[-1]["subject"] == "Held results"
    assert mailserver.mails[-1]["body"] == "## Backup\n\nBacked up 3 GB."
    assert pings(client, task=t["id"])[0]["mail"] == "sent"
    again.stop()


def test_agent_hours_hold_its_task_results(client, runner, pingset, ws, clock):
    a = make_agent(client, runner, pingset, ws)
    client.patch(API + "/agents/trader", json={"pings": {"hours": ["10:00", "18:00"]}})
    t = new_task(client, title="Close report", notify="result", agent_id=a["id"])
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    before = len(pingset.sent)
    finish(runner, ws, result="Quiet morning.\nPINGBUDDY: notify")
    assert len(pingset.sent) == before and pings(client)[0]["chat"] == "held"
    clock.advance(59 * 60)  # 09:59
    tick(ws)
    assert len(pingset.sent) == before
    clock.advance(60)  # 10:00, the agent's hours begin
    tick(ws)
    assert pingset.sent[-1]["body"] == "While you were away:\n• Close report: Quiet morning."


# ---------------------------------------------------------------------------------------------- retries


def test_mail_retries_then_error(client, runner, mailserver, ws, clock):
    link_mail(client, mailserver)
    mailserver.down = True
    t = new_task(client, title="Backup")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    run = finish(runner, ws, status="failed", error="disk full")
    assert client.get(f"{API}/runs/{run['run']['id']}").json()["run"]["status"] == "failed"  # the run is unaffected
    p = pings(client)[0]
    assert p["mail"] == "error" and p["error"].endswith("Trying again.")
    for minutes in (1, 3, 6):  # three more tries over 10 minutes
        clock.advance(minutes * 60 - 1)
        tick(ws)
        assert pings(client)[0]["error"].endswith("Trying again.")
        clock.advance(1)
        tick(ws)
    p = pings(client)[0]
    assert p["mail"] == "error" and p["error"] == "Ping Mail answered 503."
    assert ws.db.val("SELECT tries FROM pings WHERE id=?", (p["id"],)) == 3
    assert client.get(API + "/activity").json()["activity"][0]["summary"].startswith("mail not sent after 3 more tries")
    mailserver.down = False
    clock.advance(3600)
    tick(ws)
    assert mailserver.mails == []  # given up


def test_chat_retry_succeeds(client, runner, pingset, ws, clock):
    make_agent(client, runner, pingset, ws)
    pingset.message("hello?")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    got = runner.next()
    pingset.down = True
    runner.finish(got, result="Here I am.")
    ws.pingset.drain()
    assert pings(client)[0]["chat"] == "error"
    pingset.down = False
    clock.advance(60)
    tick(ws)
    assert pingset.sent[-1]["body"] == "Here I am."
    p = pings(client)[0]
    assert (p["chat"], p["error"]) == ("sent", "")


# ---------------------------------------------------------------------------------------------- the digest


def test_digest_content_and_order(client, runner, pingset, mailserver, ws):
    a = make_agent(client, runner, pingset, ws)
    pingset.message("Remember I like short replies")
    wait_for(lambda: client.get(API + "/agents/trader").json()["status"] == "working")
    finish(runner, ws, result="INFY closed up.", commit="c0ffee", changed=["MEMORY.md"])
    t = new_task(client, title="Close report", notify="result", agent_id=a["id"])
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, result="TCS fell 3%.\nPINGBUDDY: notify")
    b = new_task(client, title="Backup")
    client.post(f"{API}/tasks/{b['id']}/run", json={})
    finish(runner, ws, status="failed", error="disk full")
    q = new_task(client, title="Post ideas")
    client.post(f"{API}/tasks/{q['id']}/run", json={})
    finish(runner, ws, result="Three ideas.\nPINGBUDDY: ask Draft the first one?")

    d = client.get(API + "/pings/digest/preview").json()
    assert d["subject"] == "PingBuddy · Friday, 18 Dec" and d["empty"] is False
    body = d["body"]
    order = [body.index(h) for h in ("## Failed", "## Waiting for you", "## Agents", "## Tasks")]
    assert order == sorted(order)
    assert "- 09:00 · Backup run 1 failed: disk full" in body
    assert "- 09:00 · Post ideas: Draft the first one?" in body
    assert "### Trader" in body and "- 09:00 · turn 3 · done · INFY closed up." in body
    assert f"- Memory updated: {TRADER_TURN}" in body
    assert "### Close report\n\n- 09:00 · run 1 · done · TCS fell 3%." in body
    assert body.index("### Backup") < body.index("### Close report") < body.index("### Post ideas")


def test_digest_send_empty_and_the_clock(client, runner, mailserver, ws, clock):
    assert client.post(API + "/pings/digest/send", json={}).json() == {
        "ok": False, "error": "Link Ping Mail in Settings first."}
    link_mail(client, mailserver)
    assert client.get(API + "/pings/digest/preview").json()["empty"] is True
    send = client.post(API + "/pings/digest/send", json={}).json()
    assert send["ok"] is False and mailserver.mails == []  # nothing happened: no mail

    client.patch(API + "/settings", json={"pings": {"digest": {"enabled": True, "at": "09:05"}}})
    t = new_task(client, title="Backup", notify="never")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, result="Backed up.")
    tick(ws)
    assert mailserver.mails == []  # 09:00: not yet
    clock.advance(3 * 3600)  # the server "was down" at 09:05: one catch-up at its next tick
    tick(ws)
    tick(ws)
    clock.advance(3600)
    tick(ws)
    digests = [m for m in mailserver.mails if m["thread"] == "pingbuddy-digest"]
    assert len(digests) == 1
    m = digests[0]
    assert m["subject"] == "PingBuddy · Friday, 18 Dec" and m["priority"] == "low" and m["sender"] == "PingBuddy"
    assert pings(client)[0]["event"] == "digest" and pings(client)[0]["mail"] == "sent"
    clock.advance(20 * 3600)  # Saturday 09:00; a run, then the 09:05 digest
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, result="Backed up again.")
    clock.advance(5 * 60)
    tick(ws)
    assert len([m for m in mailserver.mails if m["thread"] == "pingbuddy-digest"]) == 2
    clock.advance(24 * 3600)  # Sunday: nothing happened in the last 24 h
    tick(ws)
    assert len([m for m in mailserver.mails if m["thread"] == "pingbuddy-digest"]) == 2


# ---------------------------------------------------------------------------------------------- the routes


def test_routes_keys_and_events(client, runner, mailserver, ws):
    link_mail(client, mailserver)
    seen = []
    publish = ws.bus.publish
    ws.bus.publish = lambda e: (seen.append(e), publish(e))
    t = new_task(client, title="Backup")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    finish(runner, ws, status="failed", error="disk full")
    p = pings(client)[0]
    assert {"type": "ping.new", "id": p["id"]} in seen
    assert set(p) == {"id", "at", "run_id", "agent_id", "task_id", "event", "chat", "mail", "priority", "mail_id",
                      "error", "title", "summary"}
    read = make_key(client, "read")
    client.cookies.clear()
    assert client.get(API + "/pings", headers=bearer(read)).json()["pings"][0]["id"] == p["id"]
    assert client.get(API + "/pings/digest/preview", headers=bearer(read)).status_code == 200
    assert client.post(API + "/pings/digest/send", json={}, headers=bearer(read)).status_code == 403
    assert client.get(API + "/pings?agent=nobody", headers=bearer(read)).status_code == 404

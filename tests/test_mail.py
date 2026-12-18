from .conftest import API, new_task, wait_for


def link(client, mailserver, key="smk_send_key_1234"):
    r = client.patch(API + "/settings", json={"mail": {"enabled": True, "url": mailserver.url, "key": key}})
    assert r.status_code == 200, r.text
    return r.json()


def finish_run(client, runner, task, status="done", **kw):
    client.post(f"{API}/tasks/{task['id']}/run", json={})
    run = runner.finish(runner.next(), status, **kw)
    client.app.state.ws.mail.drain()
    return run


def test_settings_keep_the_key_sealed(client, mailserver):
    s = link(client, mailserver)
    assert s["mail"] == {"enabled": True, "url": mailserver.url, "key_last4": "1234", "ok": True, "error": ""}
    stored = client.app.state.db.meta("settings")
    assert "smk_send_key_1234" not in str(stored) and stored["mail"]["key"]
    assert client.get(API + "/settings").json()["mail"]["key_last4"] == "1234"
    assert client.post(API + "/settings/mail/test", json={}).json() == {"ok": True, "error": ""}
    mailserver.down = True
    test = client.post(API + "/settings/mail/test", json={}).json()
    assert test["ok"] is False and test["error"]
    assert client.get(API + "/settings").json()["mail"]["ok"] is False
    bad = client.patch(API + "/settings", json={"mail": {"url": "ftp://x"}})
    assert bad.status_code == 400


def test_notify_rules(client, runner, mailserver):
    link(client, mailserver)
    failure = new_task(client, title="Failure only")
    finish_run(client, runner, failure, result="All fine.\nPINGBUDDY: notify")
    assert mailserver.mails == []
    finish_run(client, runner, failure, "failed", error="exit 2")
    mail = mailserver.mails[-1]
    assert mail["priority"] == "high" and mail["subject"] == "Run 2 failed" and mail["body"] == "exit 2\n\nError: exit 2"
    assert mail["thread"] == f"pingbuddy-task-{failure['id']}" and mail["sender"] == "PingBuddy · Failure only"
    assert mail["kind"] == "agent" and "needs_reply" not in mail and mailserver.auth[-1] == "Bearer smk_send_key_1234"

    result = new_task(client, title="Every result", notify="result", mail_priority="low")
    count = len(mailserver.mails)
    finish_run(client, runner, result, result="Nothing new.\nPINGBUDDY: quiet")
    assert len(mailserver.mails) == count  # 1.3: quiet runs never ping
    finish_run(client, runner, result, result="Something new.\nPINGBUDDY: notify")
    assert mailserver.mails[-1]["priority"] == "low" and mailserver.mails[-1]["subject"] == "Something new."
    finish_run(client, runner, result, "timeout", error="stopped at the time limit (30 min)")
    assert mailserver.mails[-1]["priority"] == "high" and "time limit" in mailserver.mails[-1]["subject"]

    changed = new_task(client, title="Only news", notify="changed", fallback_agent="codex")
    count = len(mailserver.mails)
    finish_run(client, runner, changed, result="Same.\nPINGBUDDY: quiet")
    assert len(mailserver.mails) == count
    finish_run(client, runner, changed, result="Big news.\n\nDetails here.\nPINGBUDDY: notify")
    assert mailserver.mails[-1]["subject"] == "Big news." and mailserver.mails[-1]["body"].startswith("Big news.")
    finish_run(client, runner, changed, "limited")  # the fallback will report; no mail
    assert len(mailserver.mails) == count + 1
    runner.finish(runner.next(), "done", result="ok\nPINGBUDDY: quiet")  # the fallback run

    never = new_task(client, title="Silent", notify="never")
    finish_run(client, runner, never, "failed")
    assert len(mailserver.mails) == count + 1
    finish_run(client, runner, never, result="Q\nPINGBUDDY: ask Should I?")  # 1.3: any run's question pings
    assert mailserver.mails[-1]["subject"] == "Should I?" and len(mailserver.mails) == count + 2


def test_needs_you_mail_and_reply_by_mail(client, runner, mailserver, ws):
    ws.settings.public_url = "http://100.64.0.1:8750"
    link(client, mailserver)
    t = new_task(client, title="Post ideas", notify="failure")
    asked = finish_run(client, runner, t, result="Three ideas.\nPINGBUDDY: ask Draft the first one?", session_id="s-9")
    mail = mailserver.mails[-1]
    assert mail["needs_reply"] is True and mail["priority"] == "high" and mail["subject"] == "Draft the first one?"
    assert mail["links"] == [{"label": "Open the run", "url": f"http://100.64.0.1:8750/app/#/run/{asked['id']}"}]
    assert mail["body"].startswith("Three ideas.")
    mail_id = wait_for(lambda: client.get(f"{API}/runs/{asked['id']}").json()["run"]["mail_id"])
    assert mail_id == mail["id"]
    mailserver.answer(mail_id, "Yes, the second one")
    follow = wait_for(lambda: [r for r in client.get(API + "/runs").json()["runs"] if r["trigger"] == "reply"])[0]
    assert follow["parent_run_id"] == asked["id"] and follow["reply"] == "Yes, the second one"
    assert follow["session_id"] == "s-9"
    act = client.get(API + "/activity").json()["activity"][0]
    assert act["action"] == "run.reply" and act["who"] == "Ping Mail" and act["via"] == "system"


def test_answering_in_the_app_first_stops_polling(client, runner, mailserver, ws):
    link(client, mailserver)
    t = new_task(client)
    asked = finish_run(client, runner, t, result="Hm.\nPINGBUDDY: ask Go?")
    wait_for(lambda: ws.mail.pollers.get(asked["id"]))
    client.post(f"{API}/runs/{asked['id']}/reply", json={"text": "Go"})
    mailserver.answer(mailserver.mails[-1]["id"], "No")
    wait_for(lambda: not ws.mail.pollers[asked["id"]].is_alive())
    replies = [r for r in client.get(API + "/runs").json()["runs"] if r["trigger"] == "reply"]
    assert len(replies) == 1 and replies[0]["reply"] == "Go"


def test_mail_server_down_never_fails_a_run(client, runner, mailserver):
    link(client, mailserver)
    mailserver.down = True
    t = new_task(client)
    run = finish_run(client, runner, t, "failed", error="boom")
    assert client.get(f"{API}/runs/{run['id']}").json()["run"]["status"] == "failed"
    act = client.get(API + "/activity").json()["activity"][0]
    assert act["action"] == "mail.failed" and act["summary"].startswith("mail not sent:")
    assert client.get(API + "/settings").json()["mail"]["ok"] is False
    mailserver.stop()
    done = finish_run(client, runner, t, result="fine\nPINGBUDDY: notify")
    assert done["status"] == "done"


def test_mail_off_sends_nothing(client, runner, mailserver):
    link(client, mailserver)
    client.patch(API + "/settings", json={"mail": {"enabled": False}})
    finish_run(client, runner, new_task(client), "failed")
    assert mailserver.mails == []

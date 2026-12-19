"""Agent mailboxes (contract 1.4) against the fake Ping Mail: opening, the inbox cursor, mail turns and their
answers, joined mails, one source for replies, attachments."""

import base64
import shutil
import time

import pytest

from pingbuddy_server import mailbox as MB
from pingbuddy_server import runner as R
from pingbuddy_server.mailbox import safe_name

from .conftest import API, FakePingset, new_task, wait_for


def link_mail(client, mailserver):
    r = client.patch(API + "/settings", json={"mail": {"enabled": True, "url": mailserver.url, "key": "smk_send_key_1234"}})
    assert r.status_code == 200, r.text


def agent_box(client) -> dict:
    return client.get(API + "/agents/trader").json()["mailbox"]


def make_agent(client, runner, ws, **kw) -> dict:
    a = client.post(API + "/agents", json={"name": "Trader", "role": "Watches my stocks."} | kw).json()
    got = runner.next()
    runner.finish(got, result="Hi, I'm Trader.", session_id="sess-1")
    ws.pingset.drain()
    return a


def open_box(client, runner, ws, mailserver, **kw) -> dict:
    link_mail(client, mailserver)
    a = make_agent(client, runner, ws, **kw)
    wait_for(lambda: agent_box(client)["ok"] is True)
    wait_for(lambda: ws.db.val("SELECT mail_cursor FROM agents WHERE id=?", (a["id"],)) is not None)
    return a


def mail_turns(client) -> list[dict]:
    return client.get(API + "/runs", params={"agent": "trader", "trigger": "mail"}).json()["runs"]


def test_opening_status_and_rename(client, runner, ws, mailserver):
    a = make_agent(client, runner, ws)
    assert a["mailbox"] == {"address": "", "ok": None, "error": ""}  # no mail link: no address
    link_mail(client, mailserver)
    wait_for(lambda: agent_box(client)["ok"] is True)
    assert agent_box(client) == {"address": "trader@agents", "ok": True, "error": ""}
    assert mailserver.boxes["trader"] == {"name": "trader", "display": "Trader", "description": "Watches my stocks."}
    client.patch(API + "/agents/trader", json={"name": "Stock Trader"})
    wait_for(lambda: mailserver.boxes["trader"]["display"] == "Stock Trader")


def test_old_ping_mail_and_retry(client, runner, ws, mailserver, monkeypatch):
    monkeypatch.setattr(MB, "REOPEN_S", 0.3)
    mailserver.old = True
    link_mail(client, mailserver)
    make_agent(client, runner, ws)
    wait_for(lambda: agent_box(client)["error"] == "Ping Mail 0.3.0 or newer is needed")
    assert agent_box(client)["ok"] is False
    mailserver.old = False  # upgraded: the next try (every 10 minutes; 0.3 s here) opens it
    wait_for(lambda: agent_box(client)["ok"] is True)


def test_taken_mailbox_waits_for_a_save(client, runner, ws, mailserver):
    mailserver.taken.add("trader")
    link_mail(client, mailserver)
    make_agent(client, runner, ws)
    wait_for(lambda: agent_box(client)["ok"] is False)
    assert agent_box(client)["error"].startswith("Another key reads this mailbox")
    mailserver.taken.clear()
    time.sleep(1.5)
    assert agent_box(client)["ok"] is False  # no retry on its own
    client.patch(API + "/agents/trader", json={"role": "Watches my stocks closely."})
    wait_for(lambda: agent_box(client)["ok"] is True)


def test_old_mail_never_starts_a_turn(client, runner, ws, mailserver):
    mailserver.boxes["trader"] = {"name": "trader"}
    old = mailserver.write("trader", "From last week", "Old news.")
    open_box(client, runner, ws, mailserver)
    assert ws.db.val("SELECT mail_cursor FROM agents WHERE slug='trader'") == old["id"]
    time.sleep(1.5)
    assert mail_turns(client) == []
    mailserver.write("trader", "Today", "New news.")
    wait_for(lambda: mail_turns(client))
    assert len(mail_turns(client)) == 1


def test_mail_turn_attachment_and_answer(client, runner, ws, mailserver, pingset):
    ws.settings.public_url = "http://100.64.0.1:8750"
    client.patch(API + "/settings", json={"pingset": {"url": pingset.url}})
    open_box(client, runner, ws, mailserver, pingset_key=FakePingset.KEY)
    pdf = b"%PDF-1.4 fake report\x00\x01"
    m = mailserver.write("trader", "Q3 report", "Please read the report.", files=[("report.pdf", pdf)])
    turn = wait_for(lambda: mail_turns(client))[0]
    rel = f"work/mail/{m['id']}/report.pdf"
    assert turn["input"] == f"Mail from Maya · Q3 report\n\nPlease read the report.\n\nAttachment: {rel}"
    assert turn["chat_id"] == "" and ws.db.val("SELECT sender FROM runs WHERE id=?", (turn["id"],)) == "Maya"
    assert (ws.settings.data / "mailfiles" / str(m["id"]) / "report.pdf").read_bytes() == pdf

    got = runner.next()
    assert got["run"]["trigger"] == "mail" and got["resume"] == "sess-1"  # the agent's one conversation
    assert base64.b64decode(got["files"][rel]["data"]) == pdf and got["files"][rel]["mode"] == "replace"
    assert "Mail to you (trader@agents)" in got["prompt"] and "Please read the report." in got["prompt"]
    sent = len(pingset.sent)
    runner.finish(got, result="Revenue grew 12%.\n\nMargins held.")
    ws.pingset.drain()
    answer = mailserver.mails[-1]
    assert answer["reply_to"] == m["id"] and answer["mailbox"] == "trader" and answer["thread_id"] == m["thread_id"]
    assert answer["subject"] == "Re: Q3 report" and answer["sender"] == "Trader" and answer["kind"] == "agent"
    assert answer["priority"] == "normal" and "thread" not in answer and "needs_reply" not in answer
    assert answer["body"] == f"Revenue grew 12%.\n\nMargins held.\n\nhttp://100.64.0.1:8750/app/#/run/{turn['id']}"
    assert len(pingset.sent) == sent and pingset.statuses[-1]["state"] == "idle"  # the chat gets nothing but status
    p = client.get(API + "/pings").json()["pings"][0]
    assert (p["event"], p["chat"], p["mail"], p["run_id"]) == ("reply", "off", "sent", turn["id"])

    mailserver.write("trader", "One more", "Is the dividend safe?")
    wait_for(lambda: len(mail_turns(client)) == 2)
    runner.finish(runner.next(), status="failed", error="boom")
    ws.pingset.drain()
    assert mailserver.mails[-1]["subject"] == "Re: One more" and mailserver.mails[-1]["priority"] == "high"
    assert mailserver.mails[-1]["body"].startswith("I couldn't finish: boom")


def test_two_mails_during_a_turn_become_one_next_turn(client, runner, ws, mailserver):
    open_box(client, runner, ws, mailserver)
    first = mailserver.write("trader", "First", "One.")
    wait_for(lambda: mail_turns(client))
    got = runner.next()  # the first turn is running
    second = mailserver.write("trader", "Second", "Two.")
    third = mailserver.write("trader", "Third", "Three.")
    wait_for(lambda: len(mail_turns(client)) == 2 and "Three." in mail_turns(client)[0]["input"])
    queued = mail_turns(client)[0]
    assert queued["status"] == "queued"
    assert queued["input"] == "Mail from Maya · Second\n\nTwo.\n\nMail from Maya · Third\n\nThree."
    runner.finish(got, result="Done one.")
    ws.pingset.drain()
    assert mailserver.mails[-1]["reply_to"] == first["id"]
    runner.finish(runner.next(), result="Done both.")
    ws.pingset.drain()
    assert mailserver.mails[-1]["reply_to"] == third["id"] and mailserver.mails[-1]["subject"] == "Re: Third"
    assert len(mail_turns(client)) == 2 and second["id"] < third["id"]


def test_reply_in_agent_thread_starts_exactly_one_turn(client, runner, ws, mailserver):
    open_box(client, runner, ws, mailserver)
    client.post(API + "/agents/trader/message", json={"text": "Add a fund?"})
    asked = runner.next()
    runner.finish(asked, result="I can.\nPINGBUDDY: ask Mid-cap or small-cap?")
    ws.pingset.drain()
    q = mailserver.mails[-1]
    assert q["mailbox"] == "trader" and q["thread"] == "agent-trader" and q["needs_reply"] is True
    assert asked["run"]["id"] not in ws.mail.pollers  # the mailbox covers replies; no watcher
    mailserver.answer(q["id"], "Small-cap, please")
    turn = wait_for(lambda: mail_turns(client))[0]
    assert turn["input"] == "Mail from Maya · Re: Mid-cap or small-cap?\n\nSmall-cap, please"
    time.sleep(2)  # long enough for a watcher (mail_wait=1) to have made a second turn
    turns = client.get(API + "/runs", params={"agent": "trader"}).json()["runs"]
    assert [r["trigger"] for r in turns].count("mail") == 1 and "reply" not in [r["trigger"] for r in turns]
    ws.mail.watch_all()
    assert asked["run"]["id"] not in ws.mail.pollers


def test_task_without_agent_keeps_the_reply_watcher(client, runner, ws, mailserver):
    open_box(client, runner, ws, mailserver)
    t = new_task(client, title="Post ideas")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    asked = runner.next()
    runner.finish(asked, result="Ideas.\nPINGBUDDY: ask Draft the first?", session_id="s-9")
    ws.pingset.drain()
    q = mailserver.mails[-1]
    assert "mailbox" not in q and q["thread"] == f"pingbuddy-task-{t['id']}"
    wait_for(lambda: ws.mail.pollers.get(asked["run"]["id"]))
    mailserver.answer(q["id"], "Yes")
    follow = wait_for(lambda: [r for r in client.get(API + "/runs").json()["runs"] if r["trigger"] == "reply"])[0]
    assert follow["task_id"] == t["id"] and follow["reply"] == "Yes"
    assert mail_turns(client) == []


def test_attachment_names_stay_in_the_folder(client, runner, ws, mailserver, tmp_path):
    taken: set[str] = set()
    assert safe_name("../../etc/passwd", taken) == "passwd"
    assert safe_name("..\\..\\boot.ini", taken) == "boot.ini"
    assert safe_name(".bashrc", taken) == "bashrc"
    assert safe_name("", taken) == "file" and safe_name(None, taken) == "file-2"
    assert safe_name("my report (final).pdf", taken) == "my_report_final_.pdf"
    assert safe_name("passwd", taken) == "passwd-2"
    assert safe_name("/", taken) == "file-3" and safe_name("..", taken) == "file-4"

    open_box(client, runner, ws, mailserver)
    m = mailserver.write("trader", "Files", "See attached.", files=[("../../../.ssh/authorized_keys", b"x"),
                                                                     ("../evil.sh", b"echo hi")])
    wait_for(lambda: mail_turns(client))
    got = runner.next()
    keys = sorted(k for k in got["files"] if k.startswith("work/"))
    assert keys == [f"work/mail/{m['id']}/authorized_keys", f"work/mail/{m['id']}/evil.sh"]
    folder = tmp_path / "agent"
    folder.mkdir()
    R.write_files(str(folder), {k: got["files"][k] for k in keys})
    assert (folder / "work" / "mail" / str(m["id"]) / "evil.sh").read_bytes() == b"echo hi"
    assert sorted(p.name for p in (ws.settings.data / "mailfiles" / str(m["id"])).iterdir()) == ["authorized_keys",
                                                                                                "evil.sh"]


@pytest.mark.skipif(not shutil.which("git"), reason="git isn't installed")
def test_attachments_stay_out_of_the_agent_commit(tmp_path):
    folder = tmp_path / "agent"
    R.write_files(str(folder), {"work/mail/7/report.pdf": {"mode": "replace", "text": "", "data": "JVBERg=="},
                                "AGENT.md": {"mode": "create", "text": "# Trader\n"}})
    assert (folder / "work/mail/7/report.pdf").read_bytes() == b"%PDF"
    commit, changed, note = R.commit_turn(str(folder), 1, "Read it.")
    assert note == "" and commit and changed == ["AGENT.md"]

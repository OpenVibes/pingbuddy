"""Contract 1.2: Pingset actions, Undo cards and undo runs, history, and the next turn's undo line."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from pingbuddy_server import runner as R

from .conftest import API, FakePingset, wait_for
from .test_runner import cfg, fake_bin, temp_files  # noqa: F401  (fixtures)

needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git isn't installed")
PROFILE = {"instructions": "# Trader", "memory": "# Memory", "skills": [],
           "history": [{"commit": "abc1234", "subject": "Turn 2: Noted.", "at": "2026-12-18T03:30:00Z",
                        "files": ["MEMORY.md"]}]}


def link(client, pingset, **kw) -> dict:
    client.patch(API + "/settings", json={"pingset": {"url": pingset.url}})
    r = client.post(API + "/agents", json={"name": "Trader", "pingset_key": FakePingset.KEY} | kw)
    assert r.status_code == 200, r.text
    return r.json()


def runs(client) -> list:
    return client.get(API + "/runs?agent=trader").json()["runs"]


def chat_turn(client, runner, ws, pingset, text="hi", **finish) -> dict:
    pingset.message(text)
    wait_for(lambda: runs(client)[0]["status"] == "queued" and runs(client)[0]["trigger"] != "setup")
    got = runner.next()
    runner.finish(got, **finish)
    ws.pingset.drain()
    return got


def test_stop_and_new_conversation_actions(client, runner, pingset, ws):
    link(client, pingset)
    runner.finish(runner.next(), result="hello", session_id="sess-1")
    pingset.message("long job")
    wait_for(lambda: runs(client)[0]["trigger"] == "message")
    running = runner.next()
    pingset.message("and then this")
    queued = wait_for(lambda: [r for r in runs(client) if r["status"] == "queued"])[0]
    pingset.push("action", action="stop", value="", user_id="u-bot", chat_id="c-1")  # the agent itself: ignored
    pingset.push("action", action="stop", value="", user_id="u-maya", chat_id="c-1")
    wait_for(lambda: client.get(f"{API}/runs/{queued['id']}").json()["run"]["status"] == "cancelled")
    assert runner.call(running, "renew").json()["stop"] is True
    runner.finish(running, status="stopped")
    pingset.push("action", action="new_conversation", value="", user_id="u-maya", chat_id="c-1")
    wait_for(lambda: client.get(API + "/agents/trader").json()["session_id"] == "")
    wait_for(lambda: pingset.sent and pingset.sent[-1].get("body") == "Starting a new conversation.")
    assert pingset.sent[-1]["note"] is True
    acts = [a["action"] for a in client.get(API + "/activity").json()["activity"]]
    assert "agent.new_session" in acts and "run.stop" in acts


def test_undo_card_press_and_undo_run(client, runner, pingset, ws):
    link(client, pingset, max_turns_per_day=2)
    runner.finish(runner.next(), result="hello", session_id="sess-1")
    chat_turn(client, runner, ws, pingset, "Remember: moves above 2% only", result="Noted.", commit="abc1234",
              changed=["MEMORY.md"], profile=PROFILE)
    card = pingset.sent[-1]["card"]
    assert card["buttons"] == [{"id": "undo:abc1234", "label": "Undo", "style": "plain"}] and card["single_use"]
    assert client.get(API + "/agents/trader").json()["profile"]["history"] == PROFILE["history"]
    assert pingset.profiles[-1]["history"] == PROFILE["history"]

    pingset.push("press", message_id="m-9", button_id="undo:abc1234", user_id="u-maya", chat_id="c-1")
    undo = wait_for(lambda: [r for r in runs(client) if r["trigger"] == "undo"])[0]
    assert undo["input"] == "abc1234" and undo["chat_id"] == "c-1" and undo["agent"] == "claude"
    assert client.get(API + "/agents/trader").json()["status"] == "working"  # waits in the agent's queue
    got = runner.next()
    assert got["run"]["trigger"] == "undo" and got["files"] is None and got["task"]["time_limit_min"] == 2
    assert got["resume"] is None
    ws.pingset.drain()
    assert pingset.statuses[-1]["line"] == "Undoing a change"
    history = [{"commit": "def5678", "subject": "Undo: Turn 2: Noted.", "at": "2026-12-18T03:31:00Z",
                "files": ["MEMORY.md"]}] + PROFILE["history"]
    runner.finish(got, result="Undone: Turn 2: Noted.", commit="def5678", changed=["MEMORY.md"],
                  profile=PROFILE | {"history": history})
    ws.pingset.drain()
    assert pingset.sent[-1] == {"chat_id": "c-1", "body": "Undone: Turn 2: Noted.", "note": True,
                                "id": pingset.sent[-1]["id"]}  # a note, and no new Undo card
    assert pingset.profiles[-1]["history"][0]["subject"] == "Undo: Turn 2: Noted."
    assert client.get(API + "/agents/trader").json()["profile"]["history"] == history
    act = [a for a in client.get(API + "/activity").json()["activity"] if a["action"] == "agent.undo"][0]
    assert act["via"] == "system" and not act["can_undo"]

    # The undo didn't count toward the cap of 2 (setup + one message): the cap is hit by the next message.
    mid = pingset.message("third")
    wait_for(lambda: pingset.sent[-1].get("body") == "I've reached today's limit of 2 turns.")
    assert pingset.sent[-1]["reply_to_id"] == mid


def test_next_turn_hears_about_the_undo_once(client, runner):
    client.post(API + "/agents", json={"name": "Trader"})
    runner.finish(runner.next(), result="hello")
    r = client.post(API + "/agents/trader/undo", json={"commit": "abc1234def"})
    assert r.status_code == 200 and r.json()["trigger"] == "undo"
    runner.finish(runner.next(), result="Undone: Turn 2: Noted.", commit="f00")
    line = 'The owner undid your change "Turn 2: Noted." (abc1234). The files are the truth; don\'t redo it unless asked.'
    client.post(API + "/agents/trader/message", json={"text": "hello again"})
    got = runner.next()
    assert line in got["prompt"]
    runner.finish(got, result="ok")
    client.post(API + "/agents/trader/message", json={"text": "and again"})
    assert line not in runner.next()["prompt"]
    assert client.post(API + "/agents/trader/undo", json={"commit": " "}).status_code == 400


def test_failed_undo_is_one_short_line(client, runner, pingset, ws):
    link(client, pingset)
    runner.finish(runner.next(), result="hello")
    pingset.message("hi")  # sets the home chat
    wait_for(lambda: client.get(API + "/agents/trader").json()["pingset"]["chat_id"] == "c-1")
    runner.finish(runner.next(), result="hi")
    pingset.push("action", action="undo", value="nothex", user_id="u-maya", chat_id="")
    wait_for(lambda: runs(client)[0]["trigger"] == "undo")
    runner.finish(runner.next(), status="failed", error=R.NOT_IN_HISTORY)
    ws.pingset.drain()
    assert pingset.sent[-1] == {"chat_id": "c-1", "body": "That change isn't in this agent's history.",
                                "id": pingset.sent[-1]["id"]}


# ---------------------------------------------------------------------------------------------- the runner


def repo_with_turns(folder: Path) -> list[str]:
    folder.mkdir(parents=True)
    (folder / "AGENT.md").write_text("# Trader\n\n## Skills\n")
    (folder / "MEMORY.md").write_text("# Memory\n")
    first = R.commit_turn(str(folder), 1, "Hello.")[0]
    (folder / "MEMORY.md").write_text("# Memory\n- 2026-12-18: moves above 2% only\n")
    second = R.commit_turn(str(folder), 2, "Noted: moves above 2% only.\nPINGBUDDY: notify")[0]
    return [first, second]


def undo_got(folder: Path, commit: str) -> dict:
    return {"run": {"id": 9, "agent": "claude", "trigger": "undo", "input": commit, "number": 3},
            "task": {"id": None, "folder": str(folder), "time_limit_min": 2}, "lease": "l", "prompt": "", "files": None}


class Link:
    def __init__(self):
        self.events = []

    def add(self, kind, text):
        self.events.append((kind, text))


def git_out(folder, *args) -> str:
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=True).stdout


@needs_git
def test_undo_a_memory_change(cfg, fake_bin):
    folder = Path(cfg["roots"][0]) / "trader"
    _, second = repo_with_turns(folder)
    body = R.work(Link(), cfg, undo_got(folder, second[:7]), [])
    assert body["status"] == "done" and body["result"] == "Undone: Turn 2: Noted: moves above 2% only."
    assert (folder / "MEMORY.md").read_text() == "# Memory\n" and body["changed"] == ["MEMORY.md"]
    assert git_out(folder, "log", "-1", "--format=%s").strip() == "Undo: Turn 2: Noted: moves above 2% only."
    assert body["commit"] == git_out(folder, "rev-parse", "HEAD").strip()
    assert body["profile"]["history"][0]["subject"].startswith("Undo: Turn 2") and body["profile"]["memory"] == "# Memory\n"
    assert not fake_bin.exists()  # no agent CLI was started
    again = R.undo_commit(str(folder), second)
    assert again == {"status": "failed", "error": "That change is already undone."}
    assert git_out(folder, "status", "--porcelain") == ""


@needs_git
def test_undo_of_something_not_in_the_history(cfg, tmp_path):
    folder = Path(cfg["roots"][0]) / "trader"
    first, second = repo_with_turns(folder)
    other = tmp_path / "other"
    repo_with_turns(other)
    (other / "MEMORY.md").write_text("# Memory\n- only in the other repo\n")
    foreign = R.commit_turn(str(other), 3, "Elsewhere.")[0]
    head = git_out(folder, "rev-parse", "HEAD")
    for commit in ("nothex", "abc12", "HEAD", "--all", "0" * 40, foreign, first + "0"):
        body = R.work(Link(), cfg, undo_got(folder, commit), [])
        assert body["status"] == "failed" and body["error"] == R.NOT_IN_HISTORY, commit
    assert git_out(folder, "rev-parse", "HEAD") == head and git_out(folder, "status", "--porcelain") == ""
    assert R.undo_commit(str(tmp_path / "trader-without-repo"), first)["status"] == "failed"


@needs_git
def test_conflicting_undo_changes_nothing(cfg):
    folder = Path(cfg["roots"][0]) / "trader"
    _, second = repo_with_turns(folder)
    (folder / "MEMORY.md").write_text("# Memory\n- 2026-12-18: moves above 3% only\n")
    R.commit_turn(str(folder), 3, "Changed to 3%.")
    head = git_out(folder, "rev-parse", "HEAD")
    body = R.undo_commit(str(folder), second)
    assert body == {"status": "failed", "error": "Can't undo: later changes touch the same lines."}
    assert git_out(folder, "rev-parse", "HEAD") == head and git_out(folder, "status", "--porcelain") == ""
    assert not (folder / ".git" / "REVERT_HEAD").exists()
    assert "3% only" in (folder / "MEMORY.md").read_text()


@needs_git
def test_history_from_git_log(tmp_path):
    folder = tmp_path / "trader"
    repo_with_turns(folder)
    for n in range(3, 25):
        (folder / f"note-{n}.md").write_text(str(n))
        R.commit_turn(str(folder), n, f"Note {n}")
    items = R.history(str(folder))
    assert len(items) == 20 and items[0]["subject"] == "Turn 24: Note 24" and items[0]["files"] == ["note-24.md"]
    assert items[0]["commit"] == git_out(folder, "rev-parse", "HEAD").strip()
    assert items[0]["at"].endswith("Z") and len(items[0]["at"]) == 20
    assert R.history(str(tmp_path)) == []  # not a repo of its own


@needs_git
def test_undo_end_to_end(live, fake_bin, cfg, tmp_path):
    h = {"Authorization": "Bearer " + live.key}
    folder = Path(cfg["roots"][0]) / "agents" / "trader"
    httpx.post(live.url + "/api/v1/agents", headers=h, json={"name": "Trader", "folder": str(folder)})
    conf = tmp_path / "runner.json"
    conf.write_text(json.dumps(cfg | {"server": live.url, "key": live.runner_key, "name": "pc", "slots": 1}))

    def once():
        out = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "once"], capture_output=True,
                             text=True, timeout=60)
        assert out.returncode == 0, out.stderr

    once()  # the setup turn makes the first commit
    a = httpx.get(f"{live.url}/api/v1/agents/trader", headers=h).json()
    (setup,) = a["profile"]["history"]
    assert setup["subject"] == "Turn 1: All done." and "MEMORY.md" in setup["files"]
    run = httpx.post(f"{live.url}/api/v1/agents/trader/undo", headers=h, json={"commit": setup["commit"]}).json()
    os.unlink(fake_bin)
    once()
    assert not fake_bin.exists()  # the undo run didn't start the agent
    done = httpx.get(f"{live.url}/api/v1/runs/{run['id']}", headers=h).json()["run"]
    assert done["status"] == "done" and done["result"] == "Undone: Turn 1: All done."
    assert not (folder / "MEMORY.md").exists()
    a = httpx.get(f"{live.url}/api/v1/agents/trader", headers=h).json()
    assert [x["subject"] for x in a["profile"]["history"]] == ["Undo: Turn 1: All done.", "Turn 1: All done."]

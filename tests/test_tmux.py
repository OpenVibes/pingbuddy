"""Visible and ping runs (contract 1.5) in a real tmux server with its own socket, against a fake CLI."""

import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

from pingbuddy_server import runner as R

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="tmux isn't installed")
SOCKET = "pingbuddy-test"
FAKE = Path(__file__).with_name("fake_tui.py")
BWRAP = """import subprocess, sys
sys.exit(subprocess.call(sys.argv[1:]))  # a stand-in jail: stays the CLI's parent, like the real bwrap
"""


class FakeLink:
    def __init__(self):
        self.events, self.stop, self.lost = [], threading.Event(), threading.Event()

    def add(self, kind, text):
        self.events.append((kind, text))


def script(path, body):
    path.write_text(f"#!{sys.executable}\n" + body)
    path.chmod(0o755)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A temp bin with fake CLIs first on PATH, Claude/Codex homes, and a tmux server killed afterwards."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name in R.AGENTS:
        script(bin_ / name, FAKE.read_text())
    script(bin_ / "bwrap", BWRAP)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    # tmux runs a one-word command through $SHELL, whose startup files may put the real CLIs first on PATH.
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "starts.log"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setattr(R, "POLL_S", 0.2)
    cfg = {"tmux_socket": SOCKET, "idle_s": 1.5, "log_s": 0.5, "keep_min": 5, "workdir": str(tmp_path / "work"),
           "roots": [str(tmp_path)]}
    cfg["bin"] = bin_
    yield cfg, tmp_path
    R.tmux(cfg, "kill-server")


def got(tmp, run_id=7, agent="codex", prompt="Hello there", mode="visible", resume=None, **task):
    return {"run": {"id": run_id, "agent": agent, "mode": mode, "number": 1, "model": "", "effort": ""},
            "task": {"folder": str(tmp / "folder"), "time_limit_min": 1, "tools": None} | task,
            "prompt": prompt, "resume": resume, "files": None, "agent": None}


def starts(tmp):
    path = tmp / "starts.log"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def sessions(cfg):
    return {row[0]: row for row in R.run_sessions(cfg)}


def wait_for(check, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("timed out")


def in_thread(fn, *args):
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("body", fn(*args)), daemon=True)
    t.start()
    return t, out


def own_session(cfg, name, *argv, cwd):
    """A session of 'my own' with a fake CLI in it, as a ping target. Fakes go by absolute path: never a real CLI."""
    argv = [str(cfg["bin"] / a) if (cfg["bin"] / a).exists() else a for a in argv]
    assert all(os.path.isabs(a) or a not in R.AGENTS for a in argv)
    R.tmux(cfg, "new-session", "-d", "-s", name, "-c", str(cwd), "-x", "200", "-y", "50", *argv)
    wait_for(lambda: "ready" in "\n".join(R.screen(cfg, R.exact(name)) or []))


# ---------------------------------------------------------------------------------------------- visible


def test_visible_run_finishes_by_idling_and_stays_open(env):
    cfg, tmp = env
    link = FakeLink()
    body = R.work(link, cfg, got(tmp, prompt="Hello there\nwith a second line"), [])
    assert body["status"] == "done" and "Answer: Hello there" in body["result"]
    assert starts(tmp) == [{"name": "codex", "args": ["Hello there\nwith a second line"], "cwd": str(tmp / "folder")}]
    assert ("info", f"codex in tmux session pb-7 ({tmp / 'folder'})") in link.events
    assert any(k == "log" and "Answer: Hello there" in t for k, t in link.events)
    name, until, _ = sessions(cfg)["pb-7"]  # kept open for keep_min, then the sweep ends it
    assert time.time() + 4 * 60 < float(until) <= time.time() + 5 * 60
    R.sweep(cfg)
    assert "pb-7" in sessions(cfg)
    R.tmux(cfg, "set-option", "-t", "=pb-7:", "@pb_until", str(int(time.time()) - 1))
    R.sweep(cfg)
    assert "pb-7" not in sessions(cfg)


def test_claude_visible_run_uses_its_status_file_and_transcript(env, monkeypatch):
    cfg, tmp = env
    monkeypatch.setenv("FAKE_FILES", "1")
    cfg["idle_s"] = 60  # the screen alone would take a minute: Claude's status file has to say idle
    body = R.work(FakeLink(), cfg, got(tmp, agent="claude", prompt="Summarise the notes"), [])
    args = starts(tmp)[0]["args"]
    assert args[0] == "--session-id" and args[2:] == ["Summarise the notes"]
    assert body["status"] == "done" and body["session_id"] == args[1]
    assert body["result"] == "Answer: Summarise the notes"  # from the transcript, not the screen
    assert sessions(cfg)["pb-7"][2] == args[1]


def test_codex_result_and_session_come_from_its_rollout(env, monkeypatch):
    cfg, tmp = env
    monkeypatch.setenv("FAKE_FILES", "1")
    body = R.work(FakeLink(), cfg, got(tmp, prompt="Check the build"), [])
    assert body["status"] == "done" and body["result"] == "Answer: Check the build"
    assert len(body["session_id"]) == 36


def test_a_question_on_screen_ends_the_run_as_needs_you(env):
    cfg, tmp = env
    body = R.work(FakeLink(), cfg, got(tmp, prompt="Tidy up ASK"), [])
    assert body["status"] == "needs_you"
    assert "Shall I delete the old files? (y/n)" in body["question"]
    assert "pb-7" in sessions(cfg)  # open, so you can attach and answer there


def test_claude_waiting_status_is_needs_you(env, monkeypatch):
    cfg, tmp = env
    monkeypatch.setenv("FAKE_FILES", "1")
    cfg["idle_s"] = 60
    body = R.work(FakeLink(), cfg, got(tmp, agent="claude", prompt="Tidy up ASK"), [])
    assert body["status"] == "needs_you" and "(y/n)" in body["question"]


def test_exit_is_done_and_a_failing_exit_fails(env):
    cfg, tmp = env
    body = R.work(FakeLink(), cfg, got(tmp, prompt="Go EXIT"), [])
    assert body["status"] == "done" and body["exit_code"] == 0 and "Answer: Go EXIT" in body["result"]
    body = R.work(FakeLink(), cfg, got(tmp, run_id=8, prompt="Go FAIL"), [])
    assert body["status"] == "failed" and body["exit_code"] == 3
    assert "Something broke" in body["error"]
    assert "pb-8" not in sessions(cfg)  # only done and needs_you runs stay open


def test_stop_kills_the_session_at_once(env):
    cfg, tmp = env
    cfg["idle_s"] = 60
    link = FakeLink()
    t, out = in_thread(R.work, link, cfg, got(tmp, prompt="Work SLOW"), [])
    wait_for(lambda: "pb-7" in sessions(cfg))
    link.stop.set()
    t.join(10)
    assert out["body"]["status"] == "stopped"
    assert "pb-7" not in sessions(cfg)


def test_time_limit_and_lost_lease_kill_the_session(env, monkeypatch):
    cfg, tmp = env
    cfg["idle_s"] = 60  # SLOW sits quietly; it must not look done before the limit
    monkeypatch.setattr(R, "MINUTE_S", 1)
    body = R.work(FakeLink(), cfg, got(tmp, prompt="Work SLOW", time_limit_min=2), [])
    assert body["status"] == "timeout" and "time limit (2 min)" in body["error"]
    assert "pb-7" not in sessions(cfg)
    monkeypatch.setattr(R, "MINUTE_S", 60)
    link = FakeLink()
    t, out = in_thread(R.work, link, cfg, got(tmp, run_id=8, prompt="Work SLOW"), [])
    wait_for(lambda: "pb-8" in sessions(cfg))
    link.lost.set()
    t.join(10)
    assert out["body"]["status"] == "failed" and "pb-8" not in sessions(cfg)


def test_continue_resumes_and_closes_the_kept_session_of_that_conversation(env):
    cfg, tmp = env
    R.work(FakeLink(), cfg, got(tmp, agent="claude", prompt="First"), [])
    first = starts(tmp)[0]["args"][1]
    body = R.work(FakeLink(), cfg, got(tmp, run_id=8, agent="claude", prompt="Go on", resume=first), [])
    assert starts(tmp)[1]["args"] == ["--resume", first, "Go on"]
    assert body["session_id"] == first
    assert set(sessions(cfg)) == {"pb-8"}  # one CLI per conversation
    R.work(FakeLink(), cfg, got(tmp, run_id=9, agent="codex", prompt="", resume="abc-123"), [])
    assert starts(tmp)[2]["args"] == ["resume", "abc-123"]


def test_cli_commands_follow_their_help(env):
    assert R.visible_command("claude", "m", "high", "", [], "Hi", "u-1") == [
        "claude", "--session-id", "u-1", "--model", "m", "--effort", "high", "Hi"]
    assert R.visible_command("codex", "m", "", "", [], "Hi", "") == ["codex", "-m", "m", "Hi"]
    assert R.visible_command("opencode", "p/m", "", "s-1", [], "Hi", "") == [
        "opencode", "--session", "s-1", "-m", "p/m", "--prompt", "Hi"]
    assert R.visible_command("agy", "", "", "", [], "Hi", "") == ["agy", "-i", "Hi"]
    assert R.visible_command("gemini", "", "", "", [], "Hi", "") == ["gemini", "-i", "Hi"]


def test_a_long_prompt_reaches_the_cli_whole(env):
    cfg, tmp = env
    prompt = "Start\n" + "x" * 60_000 + "\nEXIT"
    body = R.work(FakeLink(), cfg, got(tmp, prompt=prompt), [])
    assert body["status"] == "done"
    assert starts(tmp)[0]["args"] == [prompt]
    assert not list((tmp / "work" / ".pingbuddy").glob("launch-*"))  # the launcher removed its spec


def test_agent_runs_commit_their_folder(env):
    cfg, tmp = env
    g = got(tmp, prompt="Go EXIT")
    g["agent"] = {"id": 1}
    g["files"] = {"AGENT.md": {"mode": "create", "text": "# Helper\n"}}
    body = R.work(FakeLink(), cfg, g, [])
    assert body["status"] == "done" and len(body["commit"]) == 40 and body["changed"] == ["AGENT.md"]


# ---------------------------------------------------------------------------------------------- ping


def test_ping_types_into_a_sandboxed_session_and_leaves_it_running(env):
    cfg, tmp = env
    own_session(cfg, "work", "bwrap", "claude", cwd=tmp)
    link = FakeLink()
    body = R.work(link, cfg, got(tmp, agent="claude", mode="ping", prompt="What changed today?", ping_target="work"), [])
    assert body["status"] == "done" and "Answer: What changed today?" in body["result"]
    assert "session_id" not in body
    assert ("info", "typed the prompt into work (claude)") in link.events
    assert R.pane(cfg, "=work:") is not None  # never killed by PingBuddy


def test_ping_answer_comes_from_the_transcript_or_else_the_new_screen_lines(env, monkeypatch):
    cfg, tmp = env
    monkeypatch.setenv("FAKE_FILES", "1")
    own_session(cfg, "work", "bwrap", "claude", cwd=tmp)
    prompt = "Line one of the prompt\nWhat changed today?"
    body = R.work(FakeLink(), cfg, got(tmp, agent="claude", mode="ping", prompt=prompt, ping_target="work"), [])
    assert body["result"] == "Answer: Line one of the prompt"  # Claude's transcript for the pane's folder
    own_session(cfg, "other", "bwrap", "codex", cwd=tmp)
    body = R.work(FakeLink(), cfg, got(tmp, run_id=8, mode="ping", prompt=prompt, ping_target="other"), [])
    assert body["result"] == "Answer: Line one of the prompt"  # Codex's rollout for that folder
    monkeypatch.setenv("CODEX_HOME", str(tmp / "nowhere"))
    body = R.work(FakeLink(), cfg, got(tmp, run_id=9, mode="ping", prompt="Third ask", ping_target="other"), [])
    assert body["result"] == "Answer: Third ask"  # the screen, without your own typed lines


def test_ping_refuses_unsandboxed_and_missing_sessions(env):
    cfg, tmp = env
    own_session(cfg, "bare", "claude", cwd=tmp)
    body = R.work(FakeLink(), cfg, got(tmp, mode="ping", ping_target="bare"), [])
    assert body == {"status": "failed", "error": "bare isn't sandboxed; PingBuddy only types into sandboxed sessions"}
    assert R.screen(cfg, "=bare:")[-1] == "claude (fake) ready"  # nothing was typed
    body = R.work(FakeLink(), cfg, got(tmp, mode="ping", ping_target="nope"), [])
    assert body == {"status": "failed", "error": "nope isn't running"}
    own_session(cfg, "shell", "bwrap", "/bin/sh", "-c", "echo ready; sleep 60", cwd=tmp)
    body = R.work(FakeLink(), cfg, got(tmp, mode="ping", ping_target="shell"), [])
    assert body == {"status": "failed", "error": "shell isn't running"}  # no agent CLI in it
    body = R.work(FakeLink(), cfg, got(tmp, mode="ping", ping_target="ba"), [])
    assert body["error"] == "ba isn't running"  # exact names only, not a prefix of "bare"


def test_ping_question_and_stop(env):
    cfg, tmp = env
    own_session(cfg, "work", "bwrap", "codex", cwd=tmp)
    body = R.work(FakeLink(), cfg, got(tmp, mode="ping", prompt="Clean up ASK", ping_target="work"), [])
    assert body["status"] == "needs_you" and "(y/n)" in body["question"]
    R.tmux(cfg, "send-keys", "-t", "=work:", "y", "Enter")
    cfg["idle_s"] = 60
    link = FakeLink()
    t, out = in_thread(R.work, link, cfg, got(tmp, run_id=8, mode="ping", prompt="Wait SLOW", ping_target="work"), [])
    wait_for(lambda: any(k == "info" for k, _ in link.events))
    link.stop.set()
    t.join(10)
    assert out["body"]["status"] == "stopped"
    assert R.pane(cfg, "=work:") is not None


def test_heartbeat_lists_agent_sessions(env):
    cfg, tmp = env
    own_session(cfg, "jailed", "bwrap", "claude", cwd=tmp)
    own_session(cfg, "bare", "codex", cwd=tmp)
    R.tmux(cfg, "new-session", "-d", "-s", "shell", "sleep", "60")
    R.tmux(cfg, "split-window", "-t", "=jailed:", "sleep", "60")
    R.work(FakeLink(), cfg, got(tmp, run_id=9, prompt="Hi"), [])  # pb-9: the runner's own, not offered
    found = {s["target"]: s for s in R.agent_sessions(cfg)}
    assert set(found) == {"jailed:0.0", "bare"}
    assert found["jailed:0.0"]["sandboxed"] and found["jailed:0.0"]["agent"] == "claude"
    assert not found["bare"]["sandboxed"] and found["bare"]["cwd"] == str(tmp)
    assert found["bare"]["since"].endswith("+00:00")


def test_sessions_are_found_without_a_utf8_locale(env, monkeypatch):
    cfg, tmp = env
    for name in ("LANG", "LC_CTYPE", "LANGUAGE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LC_ALL", "C")
    folder = tmp / "Büro"
    folder.mkdir()
    own_session(cfg, "jailed", "bwrap", "claude", cwd=folder)
    assert [(s["target"], s["cwd"]) for s in R.agent_sessions(cfg)] == [("jailed", str(folder))]


def test_find_agent_takes_the_cli_below_the_jail():
    table = {
        10: (1, 0, ["-zsh"]),
        11: (10, 0, ["sh", "/x/agent-jail/agent-jail", "/home/u/.local/bin/claude", "-c"]),
        12: (11, 0, ["bwrap", "--die-with-parent", "/home/u/.local/bin/claude"]),
        13: (12, 0, ["/home/u/.local/bin/claude", "--resume", "x"]),
        20: (1, 0, ["-zsh"]),
        21: (20, 0, ["node", "/usr/lib/gemini", "-i"]),
    }
    assert R.find_agent(table, 10) == ("claude", True)
    assert R.find_agent(table, 20) == ("gemini", False)
    assert R.find_agent(table, 13) == ("claude", False)


def test_transcripts_give_the_last_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "projects" / "-x" / "s-1.jsonl"
    path.parent.mkdir(parents=True)
    lines = [{"type": "user", "message": {"content": "First"}},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "Old answer"}]}},
             {"type": "user", "message": {"content": "Second"}},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "Looking"},
                                                            {"type": "tool_use", "name": "Read"}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "content": "…"}]}},
             {"type": "assistant", "message": {"content": [{"type": "text", "text": "New answer"}]}}]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
    assert R.claude_answer("s-1") == "New answer"
    assert R.claude_answer("s-2") == ""

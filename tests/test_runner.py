"""The runner with fake agent CLIs: small Python scripts on PATH that print recorded-style output."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from pingbuddy_server import runner as R

COMMON = f"""#!{sys.executable}
import json, os, signal, subprocess, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
prompt = sys.stdin.read() if not sys.stdin.isatty() else ""
record = {{"argv": sys.argv[1:], "prompt": prompt, "cwd": os.getcwd()}}
if "--mcp-config" in sys.argv:
    path = sys.argv[sys.argv.index("--mcp-config") + 1]
    record["mcp_path"] = path
    record["mcp"] = json.load(open(path))
json.dump(record, open(os.environ["FAKE_RECORD"], "w"))
def out(obj):
    print(json.dumps(obj), flush=True)
def hang():
    if mode == "child":
        child = subprocess.Popen(["sleep", "600"])
        open(os.environ["FAKE_RECORD"] + ".child", "w").write(str(child.pid))
    if mode == "ignoreterm":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open(os.environ["FAKE_RECORD"] + ".child", "w").write("ready")
    time.sleep(600)
"""

CLAUDE = COMMON + """
session = sys.argv[sys.argv.index("--resume") + 1] if "--resume" in sys.argv else "sess-abc"
out({"type": "system", "subtype": "init", "session_id": session, "model": "fake-model"})
if mode in ("hang", "child", "ignoreterm"):
    hang()
if mode == "limit":
    out({"type": "result", "subtype": "success", "is_error": True, "session_id": session,
         "result": "Claude AI usage limit reached|%d" % (time.time() + 3600)})
    sys.exit(1)
out({"type": "assistant", "message": {"content": [{"type": "text", "text": "Reading the notes."},
     {"type": "tool_use", "name": "Bash", "input": {"command": "ls -la"}}]}})
out({"type": "user", "message": {"content": [{"type": "tool_result", "content": [{"type": "text", "text": "NOTES.md"}]}]}})
print("not json at all", flush=True)
print("a warning", file=sys.stderr, flush=True)
answer = "All done.\\nPINGBUDDY: notify"
out({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
out({"type": "result", "subtype": "success", "is_error": False, "result": answer, "session_id": session,
     "usage": {"input_tokens": 100, "cache_read_input_tokens": 50, "output_tokens": 20}, "total_cost_usd": 0.012})
"""

CODEX = COMMON + """
out({"type": "thread.started", "thread_id": "thread-123"})
out({"type": "turn.started"})
if mode == "limit":
    out({"type": "error", "message": "You've hit your usage limit. Try again in 2 hours 5 minutes."})
    out({"type": "turn.failed", "error": {"message": "You've hit your usage limit. Try again in 2 hours 5 minutes."}})
    sys.exit(1)
out({"type": "item.started", "item": {"id": "i1", "type": "command_execution", "command": "bash -lc ls", "status": "in_progress"}})
out({"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "command": "bash -lc ls",
     "aggregated_output": "NOTES.md\\n", "exit_code": 0, "status": "completed"}})
out({"type": "item.completed", "item": {"id": "i2", "type": "reasoning", "text": "thinking"}})
out({"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "Checked.\\nPINGBUDDY: quiet"}})
out({"type": "turn.completed", "usage": {"input_tokens": 300, "cached_input_tokens": 100, "output_tokens": 40}})
"""

AGY = COMMON + """
print(json.dumps({"result": "Nothing due.\\nPINGBUDDY: quiet", "session_id": "conv-7"}))
"""


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("claude", CLAUDE), ("codex", CODEX), ("agy", AGY)):
        p = bin_dir / name
        p.write_text(body)
        p.chmod(0o755)
    # Only the fakes and the system folders: the real agent CLIs (and their sandbox shims) must never be found.
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), "/usr/local/bin", "/usr/bin", "/bin"]))
    for name in R.AGENTS:
        found = shutil.which(name)
        assert found is None or found.startswith(str(bin_dir)), found
    record = tmp_path / "record.json"
    monkeypatch.setenv("FAKE_RECORD", str(record))
    monkeypatch.setenv("FAKE_MODE", "ok")
    return record


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    return {"workdir": str(root / "work"), "roots": [str(root)], "agents": ["claude", "codex", "agy"],
            "mcp": {"smartmail": {"url": "http://127.0.0.1:8770/mcp", "headers": {"Authorization": "Bearer smk_x"}}}}


class FakeLink:
    def __init__(self):
        self.events = []
        self.stop = threading.Event()
        self.lost = threading.Event()

    def add(self, kind, text):
        self.events.append((kind, text))

    def kinds(self):
        return {k for k, _ in self.events}


def got(agent="claude", task=None, resume=None, mode="fresh", model="", effort=""):
    t = {"id": 7, "title": "T", "folder": "", "tools": None, "time_limit_min": 30} | (task or {})
    return {"run": {"id": 1, "agent": agent, "mode": mode, "model": model, "effort": effort}, "task": t,
            "lease": "l", "prompt": "[PingBuddy] do it", "resume": resume}


CLEANUP: list = []


@pytest.fixture(autouse=True)
def temp_files():
    """R.work leaves its temp MCP configs to execute(), which deletes them; here each test deletes them."""
    yield
    while CLEANUP:
        path = CLEANUP.pop()
        if os.path.exists(path):
            os.unlink(path)


def work(cfg, g, link=None):
    temp = []
    try:
        return R.work(link or FakeLink(), cfg, g, temp), list(temp)
    finally:
        CLEANUP.extend(temp)


def test_claude_stream_json(fake_bin, cfg):
    link = FakeLink()
    body, temp = work(cfg, got(model="opus", effort="high", task={"tools": ["smartmail", "nope"]}), link)
    assert body["status"] == "done" and body["exit_code"] == 0
    assert body["result"] == "All done.\nPINGBUDDY: notify" and body["session_id"] == "sess-abc"
    assert (body["tokens_in"], body["tokens_out"], body["cost_usd"]) == (150, 20, 0.012)
    assert body["error"] == "unknown MCP servers: nope"
    assert link.kinds() == {"info", "say", "tool", "tool_result", "stderr"}
    assert ("tool", "Bash: ls -la") in link.events and ("tool_result", "NOTES.md") in link.events
    rec = json.loads(fake_bin.read_text())
    assert rec["argv"][:6] == ["-p", "--output-format", "stream-json", "--verbose", "--dangerously-skip-permissions",
                               "--model"]
    assert rec["argv"][6:10] == ["opus", "--effort", "high", "--mcp-config"] and rec["argv"][-1] == "--strict-mcp-config"
    assert rec["prompt"] == "[PingBuddy] do it" and rec["cwd"].endswith("work/task-7")
    assert rec["mcp"] == {"mcpServers": {"smartmail": {"url": "http://127.0.0.1:8770/mcp", "type": "http",
                                                       "headers": {"Authorization": "Bearer smk_x"}}}}
    assert temp == [rec["mcp_path"]] and oct(os.stat(temp[0]).st_mode & 0o777) == "0o600"
    # Inside the work folder (a sandboxed agent may not see the host's /tmp), in a private folder.
    assert os.path.dirname(temp[0]) == os.path.join(cfg["workdir"], ".pingbuddy")
    assert oct(os.stat(os.path.dirname(temp[0])).st_mode & 0o777) == "0o700"


def test_claude_usage_limit(fake_bin, cfg, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "limit")
    body, _ = work(cfg, got(resume="sess-old"))
    assert body["status"] == "limited" and 3500 <= body["retry_after_s"] <= 3600
    assert body["session_id"] == "sess-old" and "--resume" in json.loads(fake_bin.read_text())["argv"]


def test_codex_json(fake_bin, cfg):
    link = FakeLink()
    body, _ = work(cfg, got("codex", model="gpt-x", effort="high", task={"tools": ["smartmail"]}), link)
    assert body["status"] == "done" and body["session_id"] == "thread-123"
    assert body["result"] == "Checked.\nPINGBUDDY: quiet" and (body["tokens_in"], body["tokens_out"]) == (300, 40)
    assert ("tool", "$ bash -lc ls") in link.events and ("tool_result", "NOTES.md\n") in link.events
    assert not any("thinking" in t for _, t in link.events)
    argv = json.loads(fake_bin.read_text())["argv"]
    assert argv[:4] == ["exec", "--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox"]
    assert argv[4:8] == ["-m", "gpt-x", "-c", 'model_reasoning_effort="high"'] and argv[-1] == "-"
    assert 'mcp_servers.smartmail.url="http://127.0.0.1:8770/mcp"' in argv
    assert 'mcp_servers.smartmail.http_headers={"Authorization" = "Bearer smk_x"}' in argv


def test_codex_resume_and_rate_limit(fake_bin, cfg, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "limit")
    body, _ = work(cfg, got("codex", resume="thread-9"))
    assert body["status"] == "limited" and body["retry_after_s"] == 7500
    argv = json.loads(fake_bin.read_text())["argv"]
    assert argv[:2] == ["exec", "resume"] and argv[-2:] == ["thread-9", "-"]


def test_whole_output_agents(fake_bin, cfg):
    link = FakeLink()
    body, _ = work(cfg, got("agy", model="m1", task={"tools": ["smartmail"]}), link)
    assert body["status"] == "done" and body["result"] == "Nothing due.\nPINGBUDDY: quiet"
    assert body["session_id"] == "conv-7" and ("say", "Nothing due.\nPINGBUDDY: quiet") in link.events
    assert "agy uses its own MCP setup" in body["error"]
    argv = json.loads(fake_bin.read_text())["argv"]
    assert argv == ["--output-format", "json", "--dangerously-skip-permissions", "--model", "m1", "-p",
                    "[PingBuddy] do it"]


def test_time_limit(fake_bin, cfg, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    monkeypatch.setattr(R, "MINUTE_S", 0.5)
    started = time.monotonic()
    body, _ = work(cfg, got(task={"time_limit_min": 1}))
    assert body["status"] == "timeout" and body["error"] == "stopped at the time limit (1 min)"
    assert time.monotonic() - started < 8


def gone(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state in ("Z", "X")
    except FileNotFoundError:
        return True


def test_stop_kills_the_whole_group(fake_bin, cfg, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "child")
    link = FakeLink()
    child = Path(str(fake_bin) + ".child")

    def stopper():
        for _ in range(100):
            if child.exists() and child.read_text():
                break
            time.sleep(0.05)
        link.stop.set()

    threading.Thread(target=stopper, daemon=True).start()
    body, _ = work(cfg, got(), link)
    assert body["status"] == "stopped"
    pid = int(child.read_text())
    for _ in range(50):
        if gone(pid):
            break
        time.sleep(0.1)
    assert gone(pid)


def test_term_ignored_then_killed(fake_bin, cfg, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "ignoreterm")
    monkeypatch.setattr(R, "MINUTE_S", 1)
    monkeypatch.setattr(R, "KILL_GRACE_S", 0.3)
    started = time.monotonic()
    body, _ = work(cfg, got(task={"time_limit_min": 1}))
    assert body["status"] == "timeout" and time.monotonic() - started < 6


def test_refusals(fake_bin, cfg, tmp_path, monkeypatch):
    which = R.shutil.which
    with monkeypatch.context() as m:
        m.setattr(R.shutil, "which", lambda name, *a, **kw: None if name == "tmux" else which(name, *a, **kw))
        for mode in ("visible", "ping"):  # 1.5: these run in tmux (tests/test_tmux.py)
            assert work(cfg, got(mode=mode))[0] == {"status": "failed", "error": "tmux isn't installed on this runner"}
    assert work(cfg, got(task={"folder": "../../outside"}))[0]["error"] == "folder outside the allowed roots"
    assert work(cfg, got("gemini"))[0]["error"].startswith("couldn't start gemini")


def test_folder_confinement(cfg, tmp_path):
    root = Path(cfg["roots"][0])
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "escape").symlink_to(outside)
    for folder in ("../../outside", "../..", str(outside), str(root / "escape"), str(root / "escape" / "deeper"),
                   "/etc"):
        with pytest.raises(R.Refused):
            R.resolve_folder(cfg, {"id": 1, "folder": folder})
    assert not (outside / "deeper").exists()
    assert R.resolve_folder(cfg, {"id": 3, "folder": "../"}) == str(root)  # the root itself is allowed
    assert R.resolve_folder(cfg, {"id": 3, "folder": ""}) == str(root / "work" / "task-3")
    assert R.resolve_folder(cfg, {"id": 3, "folder": "projects/a"}) == str(root / "work" / "projects" / "a")
    assert R.resolve_folder(cfg, {"id": 3, "folder": str(root / "elsewhere")}) == str(root / "elsewhere")


def test_commands_from_the_config(cfg):
    cfg["commands"] = {"claude": ["/opt/jail", "claude", "-p", "--model={model}", "--resume", "{resume}", "{mcp}"]}
    argv, stdin = R.build_command(cfg, "claude", "", "", "s1", ["--mcp-config", "f"], "P")
    assert argv == ["/opt/jail", "claude", "-p", "--resume", "s1", "--mcp-config", "f"] and stdin is True
    cfg["commands"] = {"gemini": ["gemini", "-p", "{prompt}"]}
    assert R.build_command(cfg, "gemini", "", "", "", [], "P") == (["gemini", "-p", "P"], False)
    assert R.program(cfg, "gemini") == "gemini"
    assert R.default_command("opencode", "a/b", "high", "s", [], "P")[0] == [
        "opencode", "run", "--format", "json", "--auto", "-m", "a/b", "--variant", "high", "-s", "s", "P"]


def test_retry_after_parsing():
    now = datetime(2026, 12, 18, 10, 0).astimezone()
    assert R.retry_after(f"limit reached|{int(now.timestamp()) + 600}", now) == 600
    assert R.retry_after("Try again in 2 hours 5 minutes.", now) == 7500
    assert R.retry_after("Try again in 45 minutes", now) == 2700
    assert R.retry_after("5-hour limit reached ∙ resets 3pm", now) == 5 * 3600
    assert R.retry_after("You've hit your limit · resets 9am", now) == 23 * 3600
    assert R.retry_after("usage limit reached", now) is None


def test_event_buffer_drops_the_oldest(monkeypatch):
    monkeypatch.setattr(R, "BUFFER_MAX", 5)
    sent = []

    class Api:
        down = True

        def call(self, method, path, body=None, lease=None, timeout=20):
            if self.down:
                raise OSError("offline")
            sent.extend(body["events"])
            return {"seq": len(sent)}

    api = Api()
    link = R.Link(api, 1, "lease")
    for i in range(8):
        link.add("say", f"line {i}")
    assert link.dropped == 3 and len(link.buffer) == 5
    assert link.flush() is False and len(link.buffer) == 6 and link.buffer[0]["kind"] == "info"
    api.down = False
    assert link.flush() is True
    assert sent[0] == {"kind": "info", "text": "3 older events were dropped while the server was unreachable."}
    assert [e["text"] for e in sent[1:]] == [f"line {i}" for i in range(3, 8)]
    assert R.cut("x" * 9000, R.TEXT_CAP).endswith("…")


def test_unit_keeps_path(monkeypatch):
    monkeypatch.setenv("PATH", "/shims/agent-jail:/usr/bin")
    unit = R.unit_text(["/usr/bin/python3", "/x/runner.py", "--config", "/c.json", "run"])
    assert 'Environment="PATH=/shims/agent-jail:/usr/bin"' in unit
    assert 'ExecStart="/usr/bin/python3" "/x/runner.py" "--config" "/c.json" "run"' in unit


@pytest.mark.skipif(not shutil.which("git"), reason="git isn't installed")
def test_diffstat(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-q")
    (repo / "a.txt").write_text("one\n")
    run("add", "a.txt")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "first")
    (repo / "a.txt").write_text("one\ntwo\n")
    assert "a.txt" in R.diffstat(str(repo)) and "1 file changed" in R.diffstat(str(repo))
    assert R.diffstat(str(tmp_path)) == ""


# ---------------------------------------------------------------------------------------------- end to end


def test_runner_once_end_to_end(live, fake_bin, cfg, tmp_path):
    h = {"Authorization": "Bearer " + live.key}
    assert httpx.get(live.url + "/runner.py").text == Path(R.__file__).read_text()
    folder = str(Path(cfg["roots"][0]) / "notes")
    task = httpx.post(live.url + "/api/v1/tasks", headers=h, json={
        "title": "Notes check", "prompt": "Check the notes.", "folder": folder, "tools": ["smartmail"]}).json()
    run = httpx.post(f"{live.url}/api/v1/tasks/{task['id']}/run", headers=h, json={}).json()
    conf = tmp_path / "runner.json"
    conf.write_text(json.dumps(cfg | {"server": live.url, "key": live.runner_key, "name": "pc", "slots": 1}))
    env = dict(os.environ, PINGBUDDY_SECRET="not for agents")
    out = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "once"], env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    done = httpx.get(f"{live.url}/api/v1/runs/{run['id']}", headers=h).json()
    r = done["run"]
    assert r["status"] == "done" and r["result"] == "All done." and r["notify"] == "notify"
    assert r["session_id"] == "sess-abc" and r["tokens_in"] == 150 and r["tokens_out"] == 20 and r["cost_usd"] == 0.012
    assert r["runner"] == "pc" and r["started_at"] and r["duration_s"] is not None
    events = httpx.get(f"{live.url}/api/v1/runs/{run['id']}/events", headers=h).json()
    assert events["done"] and {"say", "tool", "tool_result", "info"} <= {e["kind"] for e in events["events"]}
    rec = json.loads(fake_bin.read_text())
    assert rec["cwd"] == folder and rec["prompt"] == done["prompt"] and "Folder: " + cfg["workdir"] not in rec["prompt"]
    assert not os.path.exists(rec["mcp_path"])  # the temp MCP config is gone

    follow = httpx.post(f"{live.url}/api/v1/runs/{run['id']}/reply", headers=h, json={"text": "Now add a summary"}).json()
    out = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "once"], env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    rec = json.loads(fake_bin.read_text())
    assert rec["argv"][rec["argv"].index("--resume") + 1] == "sess-abc" and "Now add a summary" in rec["prompt"]
    r2 = httpx.get(f"{live.url}/api/v1/runs/{follow['id']}", headers=h).json()["run"]
    assert r2["status"] == "done" and r2["session_id"] == "sess-abc" and r2["trigger"] == "reply"

    status = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "status"], env=env,
                            capture_output=True, text=True, timeout=30)
    assert status.returncode == 0 and "accepted (runner key)" in status.stdout
    nothing = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "once"], env=env,
                             capture_output=True, text=True, timeout=60)
    assert nothing.stdout.strip() == "No run waiting."


def test_setup_writes_a_private_config(live, tmp_path):
    conf = tmp_path / "cfg" / "runner.json"
    out = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "setup", "--server", live.url + "/",
                          "--key", live.runner_key, "--name", "laptop"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    saved = json.loads(conf.read_text())
    assert saved["server"] == live.url and saved["name"] == "laptop" and saved["workdir"] == "~/Desktop/pingbuddy-tasks"
    assert saved["roots"] == ["~/Desktop"] and oct(conf.stat().st_mode & 0o777) == "0o600"
    bad = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "setup", "--server", live.url,
                          "--key", "nope"], capture_output=True, text=True, timeout=30)
    assert bad.returncode != 0 and "pbk_" in bad.stderr


def test_agent_env_hides_pingbuddy_vars(monkeypatch):
    monkeypatch.setenv("PINGBUDDY_DATA", "/data")
    assert "PINGBUDDY_DATA" not in R.agent_env()



def test_installed_without_agents_list(fake_bin, cfg):
    # A hand-written runner.json without "agents" offers every known agent found on PATH, not none.
    cfg.pop("agents")
    assert set(R.installed(cfg)) >= {"claude", "codex", "agy"}

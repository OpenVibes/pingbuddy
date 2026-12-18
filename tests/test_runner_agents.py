"""The runner's agent parts: the files the server sends, the `## Skills` rewrite, the commit after each turn."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from pingbuddy_server import runner as R

from .test_runner import cfg, fake_bin, got, temp_files, work  # noqa: F401  (fixtures)

needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git isn't installed")


def agent_got(folder, files=None, number=3):
    g = got(task={"folder": str(folder)})
    g["run"]["number"] = number
    g["agent"] = {"id": 1, "slug": "trader", "name": "Trader"}
    g["files"] = files or {}
    return g


def git_out(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize("path", ["../escape.md", "/etc/passwd", "a/../../b.md", ".git/hooks/post-commit", "",
                                  "./AGENT.md", "a\\b.md"])
def test_bad_paths_fail_the_run(fake_bin, cfg, path):
    folder = Path(cfg["roots"][0]) / "agent"
    body, _ = work(cfg, agent_got(folder, {path: {"text": "x", "mode": "replace"}}))
    assert body["status"] == "failed" and "refused file path" in body["error"]
    assert not fake_bin.exists()  # the agent never started


def test_symlinks_are_refused(fake_bin, cfg, tmp_path):
    folder = Path(cfg["roots"][0]) / "agent"
    folder.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (folder / "linked").symlink_to(outside)
    (folder / "MEMORY.md").symlink_to(outside / "secret.txt")
    for path in ("linked/x.md", "MEMORY.md"):
        body, _ = work(cfg, agent_got(folder, {path: {"text": "x", "mode": "replace"}}))
        assert body["status"] == "failed" and "symlink" in body["error"], path
    assert list(outside.iterdir()) == []


def test_file_modes(tmp_path):
    folder = tmp_path / "agent"
    folder.mkdir()
    (folder / "MEMORY.md").write_text("- kept\n")
    R.write_files(str(folder), {
        "MEMORY.md": {"text": "# Memory\n", "mode": "create"},
        "SKILLS.md": {"text": "# a/b\n", "mode": "replace"},
        "notes/today.md": {"text": "hi", "mode": "create"},
        "AGENT.md": {"mode": "skills", "skills": ["a/b"], "text": "# Trader\n\n## Skills\n"},
    })
    assert (folder / "MEMORY.md").read_text() == "- kept\n"
    assert (folder / "SKILLS.md").read_text() == "# a/b\n" and (folder / "notes/today.md").read_text() == "hi"
    assert (folder / "AGENT.md").read_text() == "# Trader\n\n## Skills\n- a/b\n"
    with pytest.raises(R.Refused):
        R.write_files(str(folder), {"x.md": {"mode": "delete"}})


def test_skills_rewrite():
    text = "# Trader\n\n## Skills\n- old/one\n* `old/two`\nSome words.\n\n## Rules\n- keep this\n"
    out = R.rewrite_skills(text, ["new/one", "new/two"])
    assert out == "# Trader\n\n## Skills\n- new/one\n- new/two\nSome words.\n\n## Rules\n- keep this\n"
    assert R.read_skills(out) == ["new/one", "new/two"]
    assert R.rewrite_skills("# Trader\n", ["a/b"]) == "# Trader\n\n## Skills\n- a/b\n"
    assert R.rewrite_skills("## skills  \nNone yet.\n", []) == "## skills  \nNone yet.\n"
    assert R.read_skills("# No list here\n- a/b\n") == []


@needs_git
def test_commit_after_each_turn(fake_bin, cfg, monkeypatch):
    folder = Path(cfg["roots"][0]) / "agent"
    files = {"AGENT.md": {"text": "# Trader\n\n## Skills\n- writing/short\n", "mode": "create"},
             "MEMORY.md": {"text": "# Memory\n", "mode": "create"}}
    body, _ = work(cfg, agent_got(folder, files, number=1))
    assert body["status"] == "done" and len(body["commit"]) == 40
    assert set(body["changed"]) == {"AGENT.md", "MEMORY.md"}
    assert body["profile"] == {"instructions": "# Trader\n\n## Skills\n- writing/short\n", "memory": "# Memory\n",
                               "skills": ["writing/short"], "history": body["profile"]["history"]}  # 1.2: history
    assert git_out(folder, "log", "-1", "--format=%s|%an|%ae").strip() == "Turn 1: All done.|PingBuddy|pingbuddy@localhost"

    again, _ = work(cfg, agent_got(folder, files, number=2))  # nothing changed: no commit, same head
    assert again["changed"] == [] and again["commit"] == body["commit"] and again["profile"]["skills"]

    monkeypatch.setenv("FAKE_MODE", "limit")
    (folder / "MEMORY.md").write_text("# Memory\n- 2026-12-18: likes short replies\n")
    failed, _ = work(cfg, agent_got(folder, files, number=3))
    assert failed["status"] == "limited" and failed["changed"] == ["MEMORY.md"]  # committed whatever the status
    assert git_out(folder, "log", "-1", "--format=%s").strip() == "Turn 3: Claude AI usage limit reached|" + \
        failed["result"].split("|")[1]


@needs_git
def test_commit_never_uses_a_parent_repo_or_risky_config(cfg, tmp_path):
    parent = Path(cfg["roots"][0])
    git_out(parent, "init", "-q")
    folder = parent / "agent"
    folder.mkdir()
    (folder / "a.md").write_text("x")
    commit, changed, note = R.commit_turn(str(folder), 1, "Hello\nPINGBUDDY: quiet")
    assert commit and changed == ["a.md"] and note == "" and (folder / ".git").is_dir()
    assert git_out(folder, "log", "-1", "--format=%s").strip() == "Turn 1: Hello"
    git_out(folder, "config", "core.fsmonitor", "touch pwned")
    (folder / "b.md").write_text("y")
    commit, changed, note = R.commit_turn(str(folder), 2, "")
    assert commit == "" and "core.fsmonitor" in note and not (folder / "pwned").exists()


def test_no_git_leaves_commit_empty(fake_bin, cfg, monkeypatch):
    monkeypatch.setattr(R.shutil, "which", lambda name: None)
    assert R.commit_turn(str(Path(cfg["roots"][0])), 1, "x") == ("", [], "")


@needs_git
def test_agent_turn_end_to_end(live, fake_bin, cfg, tmp_path):
    h = {"Authorization": "Bearer " + live.key}
    folder = Path(cfg["roots"][0]) / "agents" / "trader"
    a = httpx.post(live.url + "/api/v1/agents", headers=h, json={
        "name": "Trader", "role": "Watches stocks.", "folder": str(folder), "skills": ["finance/watchlist"]}).json()
    conf = tmp_path / "runner.json"
    conf.write_text(json.dumps(cfg | {"server": live.url, "key": live.runner_key, "name": "pc", "slots": 1}))

    def once():
        out = subprocess.run([sys.executable, R.__file__, "--config", str(conf), "once"], capture_output=True,
                             text=True, timeout=60)
        assert out.returncode == 0, out.stderr

    once()  # the setup turn
    assert sorted(os.listdir(folder)) == [".git", ".gitignore", "AGENT.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
                                          "MEMORY.md"]
    a = httpx.get(f"{live.url}/api/v1/agents/trader", headers=h).json()
    assert a["session_id"] == "sess-abc" and a["profile"]["skills"] == ["finance/watchlist"]
    assert a["profile"]["instructions"].startswith("# Trader") and len(a["profile"]["commit"]) == 40
    setup = httpx.get(f"{live.url}/api/v1/runs?agent=trader", headers=h).json()["runs"][0]
    assert setup["commit"] == a["profile"]["commit"] and "AGENT.md" in setup["changed"]

    turn = httpx.post(f"{live.url}/api/v1/agents/trader/message", headers=h, json={"text": "Hi"}).json()
    once()
    rec = json.loads(fake_bin.read_text())
    assert rec["cwd"] == str(folder) and rec["argv"][rec["argv"].index("--resume") + 1] == "sess-abc"
    done = httpx.get(f"{live.url}/api/v1/runs/{turn['id']}", headers=h).json()["run"]
    assert done["status"] == "done" and done["changed"] == [] and done["commit"] == setup["commit"]

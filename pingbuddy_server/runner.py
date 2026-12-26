#!/usr/bin/env python3
"""PingBuddy runner: takes runs from a PingBuddy server and starts the coding agent CLIs on this computer.

Python 3.9+, standard library only. Commands:
  setup --server URL --key pbk_… [--name NAME]   write ~/.config/pingbuddy/runner.json (mode 600)
  run                                            the loop (what the service runs)
  once                                           take one run, do it, exit
  status                                         show the config and check the server and key
  install-service                                a systemd user unit (Linux) or a LaunchAgent (macOS)

The agents run with their autopilot flags. That is only acceptable because the machine's sandbox is the
boundary: put your sandbox shims first on PATH; the runner calls the bare agent names and never sudo.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import platform
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = "0.1.0"
CONFIG = "~/.config/pingbuddy/runner.json"
WORKDIR = "~/Desktop/pingbuddy-tasks"
ROOTS = ["~/Desktop"]
AGENTS = ("claude", "codex", "agy", "opencode", "gemini")
USER_AGENT = "pingbuddy-runner/" + VERSION
RENEW_S = 30
KILL_GRACE_S = 10
MINUTE_S = 60
FLUSH_S = 1.0
BUFFER_MAX = 5000
BATCH = 200
TEXT_CAP = 8 * 1024
TOOL_RESULT_CAP = 2048
DIFF_CAP = 4096
LIMIT_WORDS = re.compile(
    r"usage limit|limit reached|5-hour limit|hit your (usage )?limit|rate limit|quota exceeded|resets? (at )?\d",
    re.I,
)
LAST_LINE = re.compile(r"^[\s`*_>]*PINGBUDDY:\s*(notify|quiet|ask)\b", re.I)
HEADING = re.compile(r"^#{1,6}\s")
SKILLS_HEADING = re.compile(r"^##\s+skills\s*$", re.I)
SKILL_LINE = re.compile(r"^\s*[-*]\s+`?([^\s`]+)`?")
INSTRUCTIONS_CAP = 32 * 1024
HISTORY_MAX = 20
HEX = re.compile(r"[0-9a-fA-F]{7,40}")
NOT_IN_HISTORY = "That change isn't in this agent's history."
CONFLICT = "Can't undo: later changes touch the same lines."
ALREADY_UNDONE = "That change is already undone."
MEMORY_CAP = 16 * 1024
# Local git settings a commit may run with. Others (hooks, fsmonitor, filters, includes…) could start programs
# the agent wrote, outside its sandbox, so the runner doesn't commit in such a repo.
SAFE_GIT = re.compile(
    r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf"
    r"|eol|safecrlf)|user\.(name|email)|init\.[\w.]+|extensions\.objectformat|remote\.[^=]+\.(url|fetch|pushurl)"
    r"|branch\.[^=]+\.(remote|merge|rebase))=", re.I)
LIVE_GROUPS = set()  # process groups of running agents, stopped when the runner itself stops


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, file=sys.stderr, flush=True)


def cut(text, cap):
    text = text or ""
    return text if len(text) <= cap else text[: cap - 1] + "…"


# ---------------------------------------------------------------------------------------------- server link


class ApiError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Api:
    def __init__(self, server, key):
        self.server = server.rstrip("/")
        self.key = key
        self.opener = urllib.request.build_opener(NoRedirect())

    def call(self, method, path, body=None, lease=None, timeout=20):
        headers = {"Authorization": "Bearer " + self.key, "User-Agent": USER_AGENT,
                   "Content-Type": "application/json"}
        if lease:
            headers["X-PingBuddy-Lease"] = lease
        req = urllib.request.Request(self.server + "/api/v1" + path, method=method, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            try:
                detail = json.load(e).get("detail", "")
            except (ValueError, AttributeError):
                detail = e.reason
            raise ApiError(e.code, detail) from None


class Link:
    """One run's line to the server: lease renewals, buffered events with backoff, the stop and lost flags."""

    def __init__(self, api, run_id, lease):
        self.api, self.run_id, self.lease = api, run_id, lease
        self.buffer = deque()
        self.dropped = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.lost = threading.Event()
        self.done = threading.Event()
        self.threads = []

    def path(self, what):
        return f"/runner/runs/{self.run_id}/{what}"

    def post(self, what, body, timeout=20):
        try:
            return self.api.call("POST", self.path(what), body, self.lease, timeout)
        except ApiError as e:
            if e.status in (401, 403, 404, 409):
                self.lost.set()
            raise

    def add(self, kind, text):
        text = cut(text, TEXT_CAP)
        if not text.strip():
            return
        with self.lock:
            if len(self.buffer) >= BUFFER_MAX:
                self.buffer.popleft()
                self.dropped += 1
            self.buffer.append({"kind": kind, "text": text})

    def flush(self):
        """Send what is buffered; False if the server can't be reached right now."""
        while not self.lost.is_set():
            with self.lock:
                if self.dropped:
                    note = {"kind": "info",
                            "text": f"{self.dropped} older events were dropped while the server was unreachable."}
                    self.buffer.appendleft(note)
                    self.dropped = 0
                batch = [self.buffer[i] for i in range(min(BATCH, len(self.buffer)))]
            if not batch:
                return True
            try:
                self.post("events", {"events": batch})
            except (OSError, ApiError):
                return False
            with self.lock:
                for _ in batch:
                    self.buffer.popleft()
        return False

    def _renew_loop(self):
        wait, backoff = 0, 2
        while not self.done.wait(wait):
            try:
                if self.post("renew", {}).get("stop"):
                    self.stop.set()
                wait, backoff = RENEW_S, 2
            except ApiError:
                return
            except OSError:
                wait, backoff = backoff, min(RENEW_S, backoff * 2)

    def _flush_loop(self):
        wait = FLUSH_S
        while not self.done.wait(wait) and not self.lost.is_set():
            wait = FLUSH_S if self.flush() else min(30.0, wait * 2)

    def start(self):
        for target in (self._renew_loop, self._flush_loop):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)

    def close(self):
        self.done.set()
        for t in self.threads:
            t.join(25)
        for delay in (0, 1, 2, 4, 8):
            time.sleep(delay)
            if self.flush() or self.lost.is_set():
                return

    def finish(self, body):
        delay = 1
        while not self.lost.is_set():
            try:
                return self.post("finish", body, timeout=30)
            except ApiError as e:
                log(f"run {self.run_id}: the server refused the result ({e})")
                return None
            except OSError as e:
                log(f"run {self.run_id}: can't reach the server ({e}); trying again in {delay} s")
                time.sleep(delay)
                delay = min(60, delay * 2)
        return None


# ---------------------------------------------------------------------------------------------- folders and MCP


class Refused(Exception):
    pass


def inside(path, roots):
    return any(path == r or path.startswith(r.rstrip(os.sep) + os.sep) for r in roots)


def resolve_folder(cfg, task):
    """The task's folder, made if missing; refused unless its real path is inside one of the roots."""
    workdir = os.path.expanduser(cfg.get("workdir") or WORKDIR)
    roots = [os.path.realpath(os.path.expanduser(r)) for r in (cfg.get("roots") or ROOTS)]
    raw = (task.get("folder") or "").strip() or f"task-{task['id']}"
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        path = os.path.join(workdir, path)
    if not inside(os.path.realpath(path), roots):
        raise Refused("folder outside the allowed roots")
    os.makedirs(path, exist_ok=True)
    real = os.path.realpath(path)
    if not inside(real, roots):
        raise Refused("folder outside the allowed roots")
    return real


def safe_target(folder, rel):
    """The full path for a file the server sends; refused for absolute paths, .., .git and symlinks."""
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel or os.path.isabs(rel):
        raise Refused(f"refused file path {rel!r}")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or parts[0] == ".git":
        raise Refused(f"refused file path {rel!r}")
    for i in range(1, len(parts) + 1):
        if os.path.islink(os.path.join(folder, *parts[:i])):
            raise Refused(f"refused file path {rel!r}: a symlink")
    return os.path.join(folder, *parts)


def read_text(path, cap=None):
    """A file's text without following a symlink; "" when missing."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return ""
    with os.fdopen(fd, "rb") as f:
        raw = f.read(cap + 4 if cap else -1)
    text = raw.decode("utf-8", "replace")
    return cut(text, cap) if cap else text


def write_text(path, text, exclusive=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | (os.O_EXCL if exclusive else os.O_TRUNC)
    with os.fdopen(os.open(path, flags, 0o644), "w", encoding="utf-8") as f:
        f.write(text)


def write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o644), "wb") as f:
        f.write(data)


def rewrite_skills(text, skills):
    """Replace the `- <key>` lines under `## Skills` (up to the next heading); add the heading when missing."""
    items = [f"- {k}" for k in skills]
    lines = text.split("\n")
    start = next((i for i, x in enumerate(lines) if SKILLS_HEADING.match(x.strip())), None)
    if start is None:
        body = text.rstrip("\n")
        return (body + "\n\n" if body else "") + "## Skills\n" + "".join(x + "\n" for x in items)
    end = next((j for j in range(start + 1, len(lines)) if HEADING.match(lines[j])), len(lines))
    section, placed = [], False
    for x in lines[start + 1:end]:
        if SKILL_LINE.match(x):
            if not placed:
                section += items
                placed = True
            continue
        section.append(x)
    if not placed:
        section = items + section
    return "\n".join(lines[:start + 1] + section + lines[end:])


def read_skills(text):
    lines = text.split("\n")
    start = next((i for i, x in enumerate(lines) if SKILLS_HEADING.match(x.strip())), None)
    if start is None:
        return []
    keys = []
    for x in lines[start + 1:]:
        if HEADING.match(x):
            break
        m = SKILL_LINE.match(x)
        if m and m.group(1) not in keys:
            keys.append(m.group(1))
    return keys


def write_files(folder, files):
    """Write what the server sent into the run's folder: create (when missing), replace, or skills. A file with
    `data` (base64, a mail attachment) is written as bytes."""
    targets = [(rel, spec, safe_target(folder, rel)) for rel, spec in (files or {}).items()]
    for rel, spec, path in targets:
        mode = spec.get("mode")
        if spec.get("data") is not None and mode in ("create", "replace"):
            if mode == "replace" or not os.path.lexists(path):
                write_bytes(path, base64.b64decode(spec["data"]))
        elif mode == "create":
            if not os.path.lexists(path):
                write_text(path, spec.get("text") or "", exclusive=True)
        elif mode == "replace":
            write_text(path, spec.get("text") or "")
        elif mode == "skills":
            base = read_text(path) if os.path.exists(path) else (spec.get("text") or "")
            write_text(path, rewrite_skills(base, [str(k) for k in spec.get("skills") or []]))
        else:
            raise Refused(f"unknown file mode {mode!r} for {rel}")


def subject(number, result):
    lines = [x for x in (result or "").splitlines() if x.strip() and not LAST_LINE.match(x)]
    return f"Turn {number}: {cut(lines[0].strip(), 72)}" if lines else f"Turn {number}"


def git(folder, *args):
    env = {k: v for k, v in agent_env().items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", folder, "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
                          + list(args), capture_output=True, text=True, timeout=120, env=env, stdin=subprocess.DEVNULL)


def own_repo(folder):
    """The folder is the top of its own git repo (never a parent folder's repo)."""
    top = git(folder, "rev-parse", "--show-toplevel")
    return top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(folder)


def risky_config(folder):
    local = git(folder, "config", "--local", "--list").stdout.splitlines()
    return [x.split("=", 1)[0] for x in local if not SAFE_GIT.match(x)]


def changed_in(folder, rev):
    names = git(folder, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", rev).stdout
    return [x for x in names.split("\0") if x]


def commit_turn(folder, number, result):
    """(commit, changed files, note): commit everything in the agent folder, making the repo if needed."""
    if not shutil.which("git"):
        return "", [], ""
    try:
        if not own_repo(folder):
            if git(folder, "init", "-q").returncode:
                return "", [], "git init failed"
            git(folder, "config", "user.name", "PingBuddy")
            git(folder, "config", "user.email", "pingbuddy@localhost")
        risky = risky_config(folder)
        if risky:
            return "", [], "not committed: the folder's git config has " + ", ".join(risky[:5])
        git(folder, "add", "-A", "--", ".", ":(exclude)work/mail")  # mail attachments are input, not the agent's work
        names = git(folder, "diff", "--cached", "--name-only", "-z").stdout
        changed = [x for x in names.split("\0") if x]
        if changed:
            done = git(folder, "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m",
                       subject(number, result))
            if done.returncode:
                return "", changed, "git commit failed: " + cut((done.stderr or done.stdout).strip(), 300)
        head = git(folder, "rev-parse", "HEAD")
        return (head.stdout.strip() if head.returncode == 0 else ""), changed, ""
    except (OSError, subprocess.SubprocessError) as e:
        return "", [], f"git: {e}"


def undo_commit(folder, commit):
    """The /finish body of an undo run: revert one commit of the agent folder, or fail without changing it."""
    if not shutil.which("git"):
        return {"status": "failed", "error": "git isn't installed on this runner."}
    try:
        if not own_repo(folder):
            return {"status": "failed", "error": NOT_IN_HISTORY}
        risky = risky_config(folder)
        if risky:
            return {"status": "failed", "error": "Can't undo: the folder's git config has " + ", ".join(risky[:5])}
        if not HEX.fullmatch(commit) or git(folder, "merge-base", "--is-ancestor", commit, "HEAD").returncode:
            return {"status": "failed", "error": NOT_IN_HISTORY}
        title = git(folder, "log", "-1", "--format=%s", commit).stdout.strip()
        done = git(folder, "-c", "commit.gpgsign=false", "revert", "--no-edit", commit)
        if done.returncode:
            conflict = git(folder, "diff", "--name-only", "--diff-filter=U").stdout.strip()
            git(folder, "revert", "--abort")
            said = (done.stdout + "\n" + done.stderr).strip()
            if conflict or not said:
                error = CONFLICT
            elif "nothing to commit" in said:
                error = ALREADY_UNDONE
            else:
                error = "Can't undo: " + cut(said.splitlines()[0], 200)
            return {"status": "failed", "error": error}
        git(folder, "-c", "commit.gpgsign=false", "commit", "--amend", "-q", "--no-verify", "-m", "Undo: " + title)
        head = git(folder, "rev-parse", "HEAD").stdout.strip()
        return {"status": "done", "result": "Undone: " + title, "commit": head, "changed": changed_in(folder, head)}
    except (OSError, subprocess.SubprocessError) as e:
        return {"status": "failed", "error": f"git: {e}"}


def history(folder):
    """The last commits of the agent folder, newest first."""
    try:
        if not shutil.which("git") or not own_repo(folder):
            return []
        out = git(folder, "log", f"-{HISTORY_MAX}", "--format=%x1e%H%x1f%s%x1f%ct", "--name-only")
    except (OSError, subprocess.SubprocessError):
        return []
    items = []
    for chunk in out.stdout.split("\x1e")[1:] if out.returncode == 0 else []:
        head, _, names = chunk.partition("\n")
        commit, title, at = head.split("\x1f")
        items.append({"commit": commit, "subject": title,
                      "at": datetime.fromtimestamp(int(at), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "files": [n for n in names.splitlines() if n.strip()]})
    return items


def profile(folder):
    instructions = read_text(os.path.join(folder, "AGENT.md"), INSTRUCTIONS_CAP)
    return {"instructions": instructions, "memory": read_text(os.path.join(folder, "MEMORY.md"), MEMORY_CAP),
            "skills": read_skills(read_text(os.path.join(folder, "AGENT.md"))), "history": history(folder)}


def undo_run(link, cfg, got):
    """An undo run: no agent CLI, only the revert in the agent's folder."""
    try:
        folder = resolve_folder(cfg, got["task"])
    except (Refused, OSError) as e:
        return {"status": "failed", "error": str(e)}
    commit = (got["run"].get("input") or "").strip()
    link.add("info", f"undo of {commit} in {folder}")
    body = undo_commit(folder, commit)
    link.add("info", body.get("result") or body.get("error") or "")
    body["profile"] = profile(folder)
    return body


def toml_value(v):
    if isinstance(v, dict):
        return "{" + ", ".join(f"{json.dumps(str(k))} = {toml_value(x)}" for k, x in v.items()) + "}"
    return json.dumps(v)


def private_dir(cfg):
    # Under the work folder, not /tmp: sandboxes such as agent-jail give the agent its own /tmp.
    private = os.path.join(os.path.expanduser(cfg.get("workdir") or WORKDIR), ".pingbuddy")
    os.makedirs(private, mode=0o700, exist_ok=True)
    os.chmod(private, 0o700)
    return private


def mcp_setup(cfg, agent, tools, temp_files):
    """Extra CLI arguments that give the agent exactly the task's MCP servers, and a note for `error`."""
    if tools is None:
        return [], ""
    servers = cfg.get("mcp") or {}
    known = [t for t in tools if t in servers]
    unknown = [t for t in tools if t not in servers]
    notes = ["unknown MCP servers: " + ", ".join(unknown)] if unknown else []
    if agent == "claude":
        conf = {}
        for name in known:
            s = dict(servers[name])
            if s.get("url"):
                s.setdefault("type", "http")
            conf[name] = s
        fd, path = tempfile.mkstemp(prefix="mcp-", suffix=".json", dir=private_dir(cfg))
        with os.fdopen(fd, "w") as f:
            json.dump({"mcpServers": conf}, f)
        os.chmod(path, 0o600)
        temp_files.append(path)
        return ["--mcp-config", path, "--strict-mcp-config"], "; ".join(notes)
    if agent == "codex":
        args = []
        for name in known:
            s = servers[name]
            keys = ("url", "http_headers") if s.get("url") else ("command", "args", "env")
            values = dict(s, http_headers=s.get("headers") or s.get("http_headers"))
            for k in keys:
                if values.get(k):
                    args += ["-c", f"mcp_servers.{name}.{k}={toml_value(values[k])}"]
        return args, "; ".join(notes)
    notes.append(f"{agent} uses its own MCP setup; the task's tool list was not applied")
    return [], "; ".join(notes)


# ---------------------------------------------------------------------------------------------- commands


def default_command(agent, model, effort, resume, mcp_args, prompt):
    """(argv, prompt on stdin?) for each agent's headless mode."""
    if agent == "claude":
        argv = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--dangerously-skip-permissions"]
        argv += ["--model", model] if model else []
        argv += ["--effort", effort] if effort else []
        argv += ["--resume", resume] if resume else []
        return argv + mcp_args, True
    if agent == "codex":
        argv = ["codex", "exec"] + (["resume"] if resume else [])
        argv += ["--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox"]
        argv += ["-m", model] if model else []
        argv += ["-c", f"model_reasoning_effort={json.dumps(effort)}"] if effort else []
        return argv + mcp_args + ([resume] if resume else []) + ["-"], True
    if agent == "agy":
        argv = ["agy", "--output-format", "json", "--dangerously-skip-permissions"]
        argv += ["--model", model] if model else []
        argv += ["--effort", effort] if effort else []
        argv += ["--conversation", resume] if resume else []
        return argv + ["-p", prompt], False
    if agent == "opencode":
        argv = ["opencode", "run", "--format", "json", "--auto"]
        argv += ["-m", model] if model else []
        argv += ["--variant", effort] if effort else []
        argv += ["-s", resume] if resume else []
        return argv + [prompt], False
    argv = ["gemini", "--output-format", "json", "--yolo"]
    argv += ["-m", model] if model else []
    return argv + ["-p", prompt], False


def template_command(parts, values):
    """A `commands` entry from runner.json: {model} {effort} {resume} {prompt} are filled in, an argument whose
    placeholder is empty is left out, and "{mcp}" on its own expands to the MCP arguments. Without {prompt}
    the prompt goes to stdin."""
    argv, on_stdin = [], True
    for part in parts:
        if part == "{mcp}":
            argv += values["mcp"]
            continue
        names = re.findall(r"\{(\w+)\}", part)
        if any(not values.get(n) for n in names):
            continue
        on_stdin = on_stdin and "prompt" not in names
        argv.append(re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]), part))
    return argv, on_stdin


def build_command(cfg, agent, model, effort, resume, mcp_args, prompt):
    custom = (cfg.get("commands") or {}).get(agent)
    if custom:
        if not isinstance(custom, list) or not all(isinstance(p, str) for p in custom):
            raise Refused(f"commands.{agent} in runner.json must be a list of strings")
        values = {"model": model, "effort": effort, "resume": resume, "mcp": mcp_args, "prompt": prompt}
        return template_command(custom, values)
    return default_command(agent, model, effort, resume, mcp_args, prompt)


def program(cfg, agent):
    custom = (cfg.get("commands") or {}).get(agent)
    return custom[0] if isinstance(custom, list) and custom else agent


def installed(cfg):
    return [a for a in cfg.get("agents") or AGENTS if a in AGENTS and shutil.which(program(cfg, a))]


# ---------------------------------------------------------------------------------------------- output parsers


def tool_line(name, data):
    data = data if isinstance(data, dict) else {}
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description"):
        if isinstance(data.get(key), str):
            return f"{name}: {cut(data[key], 300)}"
    return f"{name}: {cut(json.dumps(data, ensure_ascii=False), 300)}" if data else name


class Parser:
    """Turns an agent's stdout into events and remembers the result, session, tokens and errors."""

    def __init__(self, emit):
        self.emit = emit
        self.session = ""
        self.result = ""
        self.error = ""
        self.is_error = False
        self.tokens_in = None
        self.tokens_out = None
        self.cost = None
        self.seen = []  # text that might carry a usage-limit message

    def line(self, raw):
        self.emit("info", raw)

    def end(self):
        pass


class ClaudeParser(Parser):
    def line(self, raw):
        try:
            ev = json.loads(raw)
        except ValueError:
            self.emit("info", raw)
            self.seen.append(raw)
            return
        if not isinstance(ev, dict):
            return
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            self.session = ev.get("session_id") or self.session
            self.emit("info", "claude started" + (f" with {ev['model']}" if ev.get("model") else ""))
        elif kind == "assistant":
            for block in (ev.get("message") or {}).get("content") or []:
                if block.get("type") == "text" and (block.get("text") or "").strip():
                    self.emit("say", block["text"])
                    self.seen.append(block["text"])
                elif block.get("type") == "tool_use":
                    self.emit("tool", tool_line(block.get("name") or "tool", block.get("input")))
        elif kind == "user":
            content = (ev.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if block.get("type") == "tool_result":
                    body = block.get("content")
                    if isinstance(body, list):
                        body = "\n".join(x.get("text", "") for x in body if isinstance(x, dict))
                    self.emit("tool_result", cut(str(body or ""), TOOL_RESULT_CAP))
        elif kind == "result":
            self.session = ev.get("session_id") or self.session
            self.result = ev.get("result") or ""
            self.is_error = bool(ev.get("is_error")) or str(ev.get("subtype", "")).startswith("error")
            if self.is_error:
                self.error = self.result or str(ev.get("subtype"))
                self.seen.append(self.result)
            usage = ev.get("usage") or {}
            if usage:
                self.tokens_in = sum(int(usage.get(k) or 0) for k in
                                     ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                self.tokens_out = int(usage.get("output_tokens") or 0)
            if ev.get("total_cost_usd") is not None:
                self.cost = float(ev["total_cost_usd"])


class CodexParser(Parser):
    def line(self, raw):
        try:
            ev = json.loads(raw)
        except ValueError:
            self.emit("info", raw)
            self.seen.append(raw)
            return
        if not isinstance(ev, dict):
            return
        kind = ev.get("type")
        if kind == "thread.started":
            self.session = ev.get("thread_id") or self.session
        elif kind in ("item.started", "item.completed"):
            self.item(kind, ev.get("item") or {})
        elif kind == "turn.completed":
            usage = ev.get("usage") or {}
            self.tokens_in = (self.tokens_in or 0) + int(usage.get("input_tokens") or 0)
            self.tokens_out = (self.tokens_out or 0) + int(usage.get("output_tokens") or 0)
        elif kind in ("turn.failed", "error"):
            msg = ev.get("message") or (ev.get("error") or {}).get("message") or json.dumps(ev)
            self.is_error, self.error = True, msg
            self.seen.append(msg)
            self.emit("stderr", msg)

    def item(self, kind, item):
        t = item.get("type") or item.get("item_type")
        if kind == "item.started":
            if t == "command_execution":
                self.emit("tool", f"$ {cut(str(item.get('command')), 300)}")
            return
        if t in ("agent_message", "assistant_message"):
            self.result = item.get("text") or ""
            self.emit("say", self.result)
            self.seen.append(self.result)
        elif t == "command_execution":
            out = item.get("aggregated_output") or ""
            code = item.get("exit_code")
            self.emit("tool_result", cut(out + (f"\n(exit {code})" if code not in (None, 0) else ""), TOOL_RESULT_CAP))
        elif t == "file_change":
            paths = ", ".join(c.get("path", "") for c in item.get("changes") or [])
            self.emit("tool", "edit: " + cut(paths, 300))
        elif t == "mcp_tool_call":
            self.emit("tool", f"{item.get('server')}.{item.get('tool')}")
        elif t == "web_search":
            self.emit("tool", "search: " + cut(str(item.get("query")), 300))
        elif t == "error":
            self.emit("info", item.get("message") or "")


class WholeParser(Parser):
    """For CLIs without a stream: the whole output is one `say` event and the result."""

    def __init__(self, emit):
        super().__init__(emit)
        self.lines = []

    def line(self, raw):
        self.lines.append(raw)

    def end(self):
        text = "\n".join(self.lines).strip()
        objs = []
        try:
            objs = [json.loads(text)]
        except ValueError:
            with contextlib.suppress(ValueError):
                objs = [json.loads(x) for x in self.lines if x.strip()]
        objs = [o for o in objs if isinstance(o, dict)]
        if objs:
            texts = []
            for o in objs:
                part = o.get("part") if isinstance(o.get("part"), dict) else {}
                for value in (o.get("result"), o.get("response"), o.get("text"), part.get("text")):
                    if isinstance(value, str) and value.strip():
                        texts.append(value)
                        break
                self.session = str(o.get("session_id") or o.get("sessionId") or o.get("sessionID")
                                   or part.get("sessionID") or self.session)
                err = o.get("error")
                if err or o.get("is_error"):
                    self.is_error = True
                    self.error = err.get("message", json.dumps(err)) if isinstance(err, dict) else str(err or "error")
            text = "\n\n".join(texts) if texts else text
        self.result = text
        self.seen.append(text + "\n" + self.error)
        self.emit("say", text)


PARSERS = {"claude": ClaudeParser, "codex": CodexParser}


# ---------------------------------------------------------------------------------------------- usage limits


def retry_after(text, now=None):
    """Seconds until a usage limit resets, when the message says when."""
    now = now or datetime.now().astimezone()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return max(60, int(m.group(1)) - int(now.timestamp()))
    m = re.search(r"(?:try again|resets?) in (?:(\d+)\s*h\w*)?[ ,]*(?:(\d+)\s*m\w*)?", text, re.I)
    if m and (m.group(1) or m.group(2)):
        return max(60, int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60)
    m = re.search(r"(?:resets?|try again)(?: at)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s*\(([\w/+-]+)\))?",
                  text, re.I)
    if not m:
        return None
    hour, minute, half, zone = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), m.group(4)
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    if zone:
        with contextlib.suppress(Exception):
            from zoneinfo import ZoneInfo

            now = now.astimezone(ZoneInfo(zone))
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if at <= now:
        at += timedelta(days=1)
    return max(60, int((at - now).total_seconds()))


# ---------------------------------------------------------------------------------------------- one run


def stop_group(proc, grace):
    """SIGTERM to the agent's process group, SIGKILL after `grace` seconds to whatever is left."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(grace)
    except subprocess.TimeoutExpired:
        pass
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def diffstat(folder):
    try:
        probe = subprocess.run(["git", "-C", folder, "rev-parse", "--is-inside-work-tree"],
                               capture_output=True, text=True, timeout=15)
        if probe.returncode or probe.stdout.strip() != "true":
            return ""
        out = subprocess.run(["git", "-C", folder, "diff", "--stat"], capture_output=True, text=True, timeout=30)
        return cut(out.stdout.strip(), DIFF_CAP)
    except (OSError, subprocess.SubprocessError):
        return ""


def agent_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("PINGBUDDY_")}


# ---------------------------------------------------------------------------------------------- tmux: visible and ping runs


IDLE_S = 90
IDLE_CPU = 0.02
KEEP_MIN = 60
LOG_S = 15
POLL_S = 1.0
HEARTBEAT_S = 30
SESSIONS_MAX = 50
PANE_LINES = 80
QUESTION_LINES = 40
HISTORY_LINES = 2000
RUNNER = os.path.abspath(__file__)
RESUMABLE = ("claude", "codex", "opencode")
RUN_SESSION = re.compile(r"^pb-\d+$")
PASTE_MARK = re.compile(r"(?:\x1b|\^\[)\[20[01]~")  # bracketed-paste markers, raw or as a terminal echoes them
DEAD_PANE = re.compile(r"^Pane is dead \(")  # tmux's own line under a CLI that exited
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
# What a CLI shows when it waits for you rather than being done.
WAITING = re.compile(r"\((?:y/n|yes/no)\)|\[(?:y/n|yes/no)\]|\bdo you want to\b|\bwould you like to\b|\ballow\b.*\?|"
                     r"\bapprove\b|\bpress enter to\b|^\s*[❯>›]\s*1[.)]\s", re.I | re.M)
LIVE_SESSIONS = {}  # tmux sessions of visible runs going now -> their tmux socket ("" = the default server)


def tmux(cfg, *args, stdin=None):
    sock = cfg.get("tmux_socket") or ""
    # -u: without a UTF-8 locale (a bare server, a container) tmux prints "_" for every tab and accent it lists.
    return subprocess.run(["tmux", "-u"] + (["-L", sock] if sock else []) + list(args), input=stdin,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=15)


def exact(target):
    """A target that names exactly this session (tmux would otherwise also take a name it only starts with)."""
    if target.startswith(("=", "%")):
        return target
    return "=" + target if ":" in target else "=" + target + ":"


def pane(cfg, target):
    """{id, pid, dead, status, cwd} of the pane, or None when it doesn't exist."""
    if tmux(cfg, "capture-pane", "-p", "-t", target).returncode:
        return None
    r = tmux(cfg, "display-message", "-p", "-t", target,
             "#{pane_id}\t#{pane_pid}\t#{pane_dead}\t#{pane_dead_status}\t#{pane_current_path}")
    parts = (r.stdout.rstrip("\n").split("\t") + [""] * 5)[:5]
    if r.returncode or not parts[0].startswith("%"):
        return None
    return {"id": parts[0], "pid": int(parts[1] or 0), "dead": parts[2] == "1",
            "status": int(parts[3]) if parts[3].lstrip("-").isdigit() else None, "cwd": parts[4]}


def screen(cfg, pane_id, history=False):
    """The pane's text as lines (ANSI stripped, trailing blanks dropped); None when the pane is gone."""
    r = tmux(cfg, "capture-pane", "-p", "-J", "-t", pane_id, *(["-S", f"-{HISTORY_LINES}"] if history else []))
    if r.returncode:
        return None
    lines = [ANSI.sub("", x).rstrip() for x in r.stdout.split("\n")]
    while lines and (not lines[-1] or DEAD_PANE.match(lines[-1])):
        lines.pop()
    return lines


def new_lines(before, after):
    """Lines of `after` that `before` didn't have, in order (TUIs redraw, so position means little)."""
    seen = set(before)
    return [x for x in after if x.strip() and x not in seen]


def last_lines(lines, n):
    return "\n".join([x for x in lines if x.strip()][-n:])


def cpu_seconds(text):
    days, _, clock = text.rpartition("-")
    total = 0.0
    for part in clock.split(":"):
        total = total * 60 + float(part)
    return total + (int(days) * 86400 if days else 0)


def processes():
    """{pid: (ppid, cpu seconds, argv words)} from ps (Linux and macOS)."""
    try:
        # -ww: ps may cut lines at 80 columns, which hides the agent's or the jail's name behind a long path.
        out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,ppid=,time=,args="], capture_output=True, text=True,
                             timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        with contextlib.suppress(ValueError, IndexError):
            table[int(parts[0])] = (int(parts[1]), cpu_seconds(parts[2]), parts[3].split() if len(parts) > 3 else [])
    return table


def tree(table, root):
    """(pid, depth) of root and everything below it."""
    kids = {}
    for pid, (ppid, _, _) in table.items():
        if pid != ppid:
            kids.setdefault(ppid, []).append(pid)
    out, todo, seen = [], [(root, 0)], set()
    while todo:
        pid, depth = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        out.append((pid, depth))
        todo += [(k, depth + 1) for k in kids.get(pid, ())]
    return out


def program_names(words):
    # A script shows as `sh /path/claude` or `node /path/gemini`: the name can be the first or second word.
    return [os.path.basename(w) for w in words[:2]]


def find_agent(table, root):
    """(agent, sandboxed) for the deepest agent CLI under the pane's first process, or None. Sandboxed means a
    bwrap or agent-jail process sits between the pane and the CLI (the jail's own wrapper names the CLI too,
    which is why the deepest one counts)."""
    best = None
    for pid, depth in tree(table, root):
        hit = next((n for n in program_names(table[pid][2]) if n in AGENTS), None) if pid in table else None
        if hit and (best is None or depth > best[2]):
            best = (hit, pid, depth)
    if not best:
        return None
    pid, sandboxed = best[1], False
    while pid != root and pid in table:
        pid = table[pid][0]
        words = table[pid][2] if pid in table else []
        if "bwrap" in program_names(words) or any(os.path.basename(w) == "agent-jail" for w in words[:3]):
            sandboxed = True
            break
    return best[0], sandboxed


def cpu_of(table, root):
    return sum(table[pid][1] for pid, _ in tree(table, root) if pid in table)


def claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def codex_dir():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def claude_state(session="", cwd=""):
    """Claude's own status file (~/.claude/sessions/<pid>.json) for that session id, or the only one in `cwd`.
    The pid in its name is the one inside the sandbox, so it is matched by session or folder instead."""
    found = []
    for path in (claude_dir() / "sessions").glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if session and data.get("sessionId") == session:
            return data
        if not session and cwd and data.get("cwd") == cwd:
            found.append(data)
    return found[0] if len(found) == 1 else None


def epoch(value):
    """Seconds from a number of seconds or milliseconds, or an ISO time."""
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def jsonl(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                with contextlib.suppress(ValueError):
                    item = json.loads(line)
                    if isinstance(item, dict):
                        yield item
    except OSError:
        return


def texts(content, kind):
    if isinstance(content, str):
        return [content] if kind == "text" else []
    return [c.get("text") or "" for c in content or [] if isinstance(c, dict) and c.get("type") == kind]


def claude_answer(session):
    """The last text Claude wrote in that session's transcript after your last message."""
    answer = ""
    for path in (claude_dir() / "projects").glob(f"*/{session}.jsonl"):
        for item in jsonl(path):
            content = (item.get("message") or {}).get("content")
            if item.get("type") == "user" and texts(content, "text"):
                answer = ""
            elif item.get("type") == "assistant":
                answer = next((t for t in reversed(texts(content, "text")) if t.strip()), answer)
    return answer.strip()


def codex_rollout(started, cwd, session="", running=False):
    """(session id, file) of that session's rollout, else the newest one in `cwd` that started after `started`
    (or, for a session that was `running` already, that was written to after it)."""
    best = (0.0, "", None)
    for path in (codex_dir() / "sessions").glob("*/*/*/rollout-*.jsonl"):
        if session and not path.name.endswith(session + ".jsonl"):
            continue
        modified = path.stat().st_mtime
        if not session and modified < started:
            continue
        meta = next(jsonl(path), {}).get("payload") or {}
        at = modified if running else epoch(meta.get("timestamp") or 0)
        if session or (at >= started - 5 and (not cwd or meta.get("cwd") == cwd) and at > best[0]):
            best = (at, meta.get("id") or session, path)
    return best[1], best[2]


def codex_answer(path, since=0.0):
    """Codex's last answer in a rollout file, written after `since`."""
    answer = ""
    for item in jsonl(path):
        if since and epoch(item.get("timestamp") or 0) < since:
            continue
        p = item.get("payload") or {}
        if item.get("type") == "event_msg" and p.get("type") == "task_complete" and p.get("last_agent_message"):
            answer = p["last_agent_message"]
        elif item.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "assistant":
            answer = "\n".join(texts(p.get("content"), "output_text")).strip() or answer
    return answer.strip()


def visible_command(agent, model, effort, resume, mcp_args, text, session):
    """argv of the CLI's interactive mode, with `text` as the first message ("" for none)."""
    first = [text] if text else []
    if agent == "claude":
        argv = ["claude"] + (["--resume", resume] if resume else ["--session-id", session])
        argv += (["--model", model] if model else []) + (["--effort", effort] if effort else [])
        return argv + mcp_args + first
    if agent == "codex":
        argv = ["codex"] + (["resume"] if resume else []) + (["-m", model] if model else [])
        argv += ["-c", f"model_reasoning_effort={json.dumps(effort)}"] if effort else []
        return argv + mcp_args + ([resume] if resume else []) + first
    if agent == "opencode":
        argv = ["opencode"] + (["--session", resume] if resume else []) + (["-m", model] if model else [])
        return argv + (["--prompt", text] if text else [])
    if agent == "agy":  # agy --help lists no positional prompt; -i runs a first prompt and stays interactive
        argv = ["agy"] + (["--model", model] if model else []) + (["--effort", effort] if effort else [])
        return argv + (["-i", text] if text else [])
    return ["gemini"] + (["-m", model] if model else []) + (["-i", text] if text else [])


def launch(path):
    """The pane's first command: start the CLI from the spec the runner wrote. Long prompts can't go through tmux's
    own arguments (its client messages are small), so they travel in this file."""
    with open(path) as f:
        spec = json.load(f)
    os.unlink(path)
    for k in [k for k in os.environ if k.startswith("PINGBUDDY_")]:
        del os.environ[k]
    os.environ["PATH"] = spec["path"]
    os.chdir(spec["cwd"])
    try:
        os.execvp(spec["argv"][0], spec["argv"])
    except OSError as e:
        print(f"couldn't start {spec['argv'][0]}: {e.strerror or e}", flush=True)
    return 127


def open_session(cfg, name, folder, argv):
    """Start a tmux session running argv in folder; returns its pane. The pane stays after the CLI exits."""
    fd, path = tempfile.mkstemp(prefix="launch-", suffix=".json", dir=private_dir(cfg))
    with os.fdopen(fd, "w") as f:
        json.dump({"argv": argv, "cwd": folder, "path": os.environ.get("PATH", "")}, f)
    tmux(cfg, "kill-session", "-t", exact(name))
    args = ["new-session", "-d", "-s", name, "-c", folder, "-x", "200", "-y", "50",
            sys.executable, RUNNER, "launch", path, ";", "set-option", "-t", exact(name), "remain-on-exit", "on"]
    if tmux(cfg, "list-sessions").returncode and shutil.which("systemd-run"):
        # No tmux server yet: this command starts it. Start it in its own systemd scope, or it would live in the
        # runner's service and a runner restart would kill every tmux session on the machine, yours included.
        sock = cfg.get("tmux_socket") or ""
        r = subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "tmux"]
                           + (["-L", sock] if sock else []) + args, capture_output=True, text=True, timeout=15)
        if r.returncode and pane(cfg, exact(name)) is None:  # no user systemd here (a container, a bare ssh)
            r = tmux(cfg, *args)
    else:
        r = tmux(cfg, *args)
    info = pane(cfg, exact(name)) if r.returncode == 0 else None
    if info is None:
        with contextlib.suppress(OSError):
            os.unlink(path)
        raise Refused(f"couldn't open the tmux session {name}: {r.stderr.strip() or 'it closed at once'}")
    return info


def kill_session(cfg, name):
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        tmux(cfg, "kill-session", "-t", exact(name))


def keep_session(cfg, name, session_id):
    """Leave a finished run's session open for keep_min minutes so you can attach and steer; sweep() ends it."""
    until = time.time() + float(cfg.get("keep_min", KEEP_MIN)) * MINUTE_S
    tmux(cfg, "set-option", "-t", exact(name), "@pb_until", str(int(until)))
    if session_id:
        tmux(cfg, "set-option", "-t", exact(name), "@pb_session", session_id)


def run_sessions(cfg):
    """(name, until, conversation) of the runner's own tmux sessions (pb-<run id>)."""
    try:
        r = tmux(cfg, "list-sessions", "-F", "#{session_name}\t#{@pb_until}\t#{@pb_session}")
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [(line.split("\t") + ["", ""])[:3] for line in r.stdout.splitlines()] if r.returncode == 0 else []
    return [row for row in rows if RUN_SESSION.match(row[0])]


def sweep(cfg):
    """Kill kept sessions whose time is up, and run sessions left behind by a runner that stopped mid-run."""
    for name, until, _ in run_sessions(cfg):
        if name in LIVE_SESSIONS:
            continue
        try:
            expired = not until or float(until) <= time.time()
        except ValueError:
            expired = True
        if expired:
            kill_session(cfg, name)


def close_conversation(cfg, session_id):
    """A kept session of this conversation is closed before it is reopened: one CLI per conversation."""
    for name, _, conversation in run_sessions(cfg):
        if conversation == session_id and name not in LIVE_SESSIONS:
            kill_session(cfg, name)


def agent_sessions(cfg):
    """The heartbeat's `sessions`: tmux panes with an agent CLI in them, other than the runner's own."""
    fmt = "\t".join(("#{session_name}", "#{window_index}", "#{pane_index}", "#{pane_pid}", "#{pane_current_path}",
                     "#{session_created}", "#{session_windows}", "#{window_panes}"))
    r = tmux(cfg, "list-panes", "-a", "-F", fmt)
    if r.returncode:
        return []
    table, out = processes(), []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 8 or RUN_SESSION.match(parts[0]) or not parts[3].isdigit():
            continue
        found = find_agent(table, int(parts[3]))
        if not found:
            continue
        whole = parts[6] == "1" and parts[7] == "1"
        since = datetime.fromtimestamp(int(parts[5]), timezone.utc).isoformat() if parts[5].isdigit() else None
        out.append({"target": parts[0] if whole else f"{parts[0]}:{parts[1]}.{parts[2]}", "agent": found[0],
                    "cwd": parts[4], "sandboxed": found[1], "since": since})
    return out[:SESSIONS_MAX]


def heartbeat_loop(api, cfg):
    name = cfg.get("name") or socket.gethostname()
    while True:
        try:
            sweep(cfg)
            api.call("POST", "/runner/heartbeat", {"name": name, "sessions": agent_sessions(cfg)})
        except (OSError, ApiError, ValueError, subprocess.SubprocessError):
            pass  # an older server has no heartbeat; the runner works without it
        time.sleep(HEARTBEAT_S)


class Watch:
    """Watches an agent's pane until it is done: the CLI exited, Claude's status file says idle or waiting, or the
    screen stayed the same for idle_s while the CLI used under 2 % CPU. Sends the new lines as `log` events."""

    def __init__(self, link, cfg, info, limit_s, claude="", claude_cwd=""):
        self.link, self.cfg, self.info, self.limit_s = link, cfg, info, limit_s
        self.claude, self.claude_cwd = claude, claude_cwd
        self.idle_s = float(cfg.get("idle_s", IDLE_S))
        self.log_s = float(cfg.get("log_s", LOG_S))
        self.started = time.time()
        self.first = screen(cfg, info["id"]) or []
        self.last = self.logged = self.prev = self.first
        self.status = None

    def log_new(self, lines):
        fresh = new_lines(self.logged, lines)
        if fresh:
            self.link.add("log", "\n".join(fresh))
        self.logged = lines

    @staticmethod
    def claude_says(status, worked):
        """idle (only once it has worked on the message: it is idle before it starts too) or waiting."""
        if status == "busy":
            return None
        if status == "idle":
            return "idle" if worked else None
        return "waiting"

    def run(self):
        """How the watch ended: exited, idle, waiting, stopped, timeout, lost or gone."""
        start, last_log = time.monotonic(), time.monotonic()
        changed, quiet_since, cpu_mark = False, None, 0.0
        worked, first_update, said = False, None, []
        while True:
            now = time.monotonic()
            if self.link.lost.is_set():
                return "lost"
            if self.link.stop.is_set():
                return "stopped"
            if now - start >= self.limit_s:
                return "timeout"
            lines = screen(self.cfg, self.info["id"])
            info = pane(self.cfg, self.info["id"]) if lines is not None else None
            if info is None:
                return "gone"
            self.last = lines
            if now - last_log >= self.log_s:
                self.log_new(lines)
                last_log = now
            if info["dead"]:
                self.status = info["status"]
                return "exited"
            state = claude_state(self.claude, self.claude_cwd) if (self.claude or self.claude_cwd) else None
            if state:
                # Busy, or a later write of the file than the first one seen (a short busy spell between polls).
                update = state.get("statusUpdatedAt")
                first_update = update if first_update is None else first_update
                worked = worked or state.get("status") == "busy" or update != first_update
                said = (said + [self.claude_says(state.get("status"), worked)])[-2:]
                if said[-1] and said == [said[-1]] * 2:  # the same answer twice in a row, not a passing state
                    return said[-1]
            # The screen and CPU decide for the other CLIs, and for Claude when its status file doesn't.
            if state and state.get("status") == "busy":
                quiet_since = None
            elif lines != self.prev:
                changed, quiet_since, self.prev = True, None, lines
            elif changed:
                table = processes() if quiet_since is None or now - quiet_since >= self.idle_s else None
                if quiet_since is None:
                    quiet_since, cpu_mark = now, cpu_of(table, self.info["pid"])
                elif table is not None:
                    used = cpu_of(table, self.info["pid"]) - cpu_mark
                    if used < IDLE_CPU * (now - quiet_since):
                        return "waiting" if WAITING.search("\n".join(lines[-QUESTION_LINES:])) else "idle"
                    quiet_since, cpu_mark = now, cpu_of(table, self.info["pid"])
            time.sleep(POLL_S)


def pane_finish(watch, ended, minutes):
    """The finish body's status and error for how the watch ended."""
    if ended == "idle":
        return {"status": "done"}
    if ended == "waiting":
        return {"status": "needs_you", "question": last_lines(watch.last, QUESTION_LINES)}
    if ended == "stopped":
        return {"status": "stopped"}
    if ended == "timeout":
        return {"status": "timeout", "error": f"stopped at the time limit ({minutes} min)"}
    if ended == "lost":
        return {"status": "failed"}
    if ended == "gone":
        return {"status": "failed", "error": "the tmux session was closed"}
    tail = last_lines(watch.last, 20)
    if watch.status in (0, None):
        return {"status": "done", "exit_code": watch.status}
    if LIMIT_WORDS.search(tail):
        return {"status": "limited", "exit_code": watch.status, "retry_after_s": retry_after(tail),
                "error": cut(tail, 2000)}
    return {"status": "failed", "exit_code": watch.status, "error": cut(tail or f"exited with code {watch.status}", 4000)}


def visible_work(link, cfg, got, temp_files):
    """A visible run: the CLI's interactive mode in tmux session pb-<run id>, kept open for a while afterwards."""
    run, task, prompt = got["run"], got["task"], got["prompt"] or ""
    agent, resume = run["agent"], got.get("resume") or ""
    notes = []
    if resume and agent not in RESUMABLE:
        notes.append(f"{agent} can't reopen a conversation by id; started a new one")
        resume = ""
    try:
        folder = resolve_folder(cfg, task)
        write_files(folder, got.get("files"))
        mcp_args, note = mcp_setup(cfg, agent, task.get("tools"), temp_files)
    except (Refused, OSError) as e:
        return {"status": "failed", "error": str(e)}
    notes.append(note)
    session = resume or (str(uuid.uuid4()) if agent == "claude" else "")
    argv = visible_command(agent, run.get("model") or "", run.get("effort") or "", resume, mcp_args, prompt, session)
    name = f"pb-{run['id']}"
    if resume:
        close_conversation(cfg, resume)
    LIVE_SESSIONS[name] = cfg.get("tmux_socket") or ""
    try:
        info = open_session(cfg, name, folder, argv)
        link.add("info", f"{agent} in tmux session {name} ({folder})")
        minutes = max(1, int(task.get("time_limit_min") or 30))
        watch = Watch(link, cfg, info, minutes * MINUTE_S, claude=session if agent == "claude" else "")
        started = watch.started
        ended = watch.run()
        if ended in ("stopped", "timeout", "lost"):
            kill_session(cfg, name)
        else:
            watch.log_new(screen(cfg, info["id"]) or watch.last)
        body = pane_finish(watch, ended, minutes)
        result = ""
        if agent == "claude":
            result = claude_answer(session)
        elif agent == "codex":
            found, path = codex_rollout(started, folder, resume)
            session = found or session
            result = codex_answer(path, started) if path else ""
        body["result"] = result or last_lines(screen(cfg, info["id"], history=True) or watch.last, PANE_LINES)
        if body["status"] in ("done", "needs_you"):
            keep_session(cfg, name, session)
        else:
            kill_session(cfg, name)
    except Refused as e:
        return {"status": "failed", "error": "\n".join(x for x in notes + [str(e)] if x)}
    finally:
        LIVE_SESSIONS.pop(name, None)
    body["session_id"] = session
    body["diffstat"] = diffstat(folder)
    if got.get("agent"):
        body["commit"], body["changed"], git_note = commit_turn(folder, run.get("number") or 0, body["result"])
        body["profile"] = profile(folder)
        notes.append(git_note)
    body["error"] = "\n".join(x for x in notes + [body.get("error") or ""] if x)
    return {k: v for k, v in body.items() if v is not None}


def ping_work(link, cfg, got):
    """A ping run: paste the prompt into an agent session that already runs (only a sandboxed one) and wait."""
    run, task, prompt = got["run"], got["task"], got["prompt"] or ""
    target = (task.get("ping_target") or "").strip()
    info = pane(cfg, exact(target)) if target else None
    found = find_agent(processes(), info["pid"]) if info and not info["dead"] else None
    if not found:
        return {"status": "failed", "error": f"{target or 'The ping target'} isn't running"}
    agent, sandboxed = found
    if not sandboxed:
        return {"status": "failed", "error": f"{target} isn't sandboxed; PingBuddy only types into sandboxed sessions"}
    before = screen(cfg, info["id"], history=True) or []
    claude = claude_state(cwd=info["cwd"]) if agent == "claude" else None
    minutes = max(1, int(task.get("time_limit_min") or 30))
    watch = Watch(link, cfg, info, minutes * MINUTE_S, claude=(claude or {}).get("sessionId") or "",
                  claude_cwd=info["cwd"] if agent == "claude" and not claude else "")
    buffer = f"pb-{run['id']}"
    tmux(cfg, "load-buffer", "-b", buffer, "-", stdin=prompt)
    tmux(cfg, "paste-buffer", "-p", "-d", "-b", buffer, "-t", info["id"])
    time.sleep(0.5)  # let the CLI take the paste before Enter sends it
    tmux(cfg, "send-keys", "-t", info["id"], "Enter")
    link.add("info", f"typed the prompt into {target} ({agent})")
    ended = watch.run()
    if ended in ("stopped", "timeout"):
        tmux(cfg, "send-keys", "-t", info["id"], "Escape")
    body = pane_finish(watch, ended, minutes)
    result = ""
    if claude and claude.get("sessionId"):
        result = claude_answer(claude["sessionId"])
    elif agent == "codex":
        _, path = codex_rollout(watch.started, info["cwd"], running=True)
        result = codex_answer(path, watch.started) if path else ""
    after = screen(cfg, info["id"], history=True) or watch.last
    typed = {x.strip() for x in prompt.split("\n")}  # the CLI shows your message too: not part of the answer
    answer = [x for x in new_lines(before, after) if PASTE_MARK.sub("", x).strip() not in typed]
    body["result"] = result or last_lines(answer, PANE_LINES)
    return {k: v for k, v in body.items() if v is not None}


def tmux_work(link, cfg, got, temp_files):
    if not shutil.which("tmux"):
        return {"status": "failed", "error": "tmux isn't installed on this runner"}
    if got["run"].get("mode") == "ping":
        return ping_work(link, cfg, got)
    return visible_work(link, cfg, got, temp_files)


def work(link, cfg, got, temp_files):
    """Run the agent for one run; returns the body for /finish."""
    run, task, prompt = got["run"], got["task"], got["prompt"] or ""
    if run.get("trigger") == "undo":
        return undo_run(link, cfg, got)
    if run.get("mode", "fresh") != "fresh":
        return tmux_work(link, cfg, got, temp_files)
    try:
        folder = resolve_folder(cfg, task)
        write_files(folder, got.get("files"))
        mcp_args, note = mcp_setup(cfg, run["agent"], task.get("tools"), temp_files)
        argv, on_stdin = build_command(cfg, run["agent"], run.get("model") or "", run.get("effort") or "",
                                       got.get("resume") or "", mcp_args, prompt)
    except (Refused, OSError) as e:
        return {"status": "failed", "error": str(e)}
    if got.get("resume") and run["agent"] == "gemini":
        note = "; ".join(x for x in (note, "gemini can't resume a session by id; started fresh") if x)
    parser = PARSERS.get(run["agent"], WholeParser)(link.add)
    link.add("info", f"{argv[0]} in {folder}")
    try:
        proc = subprocess.Popen(argv, cwd=folder, stdin=subprocess.PIPE if on_stdin else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                env=agent_env(), text=True, encoding="utf-8", errors="replace", bufsize=1)
    except OSError as e:
        return {"status": "failed", "error": f"couldn't start {argv[0]}: {e.strerror or e}"}
    LIVE_GROUPS.add(proc)
    tail = deque(maxlen=20)

    def feed():
        with contextlib.suppress(BrokenPipeError, OSError):
            proc.stdin.write(prompt)
        with contextlib.suppress(BrokenPipeError, OSError):
            proc.stdin.close()

    def read_out():
        for raw in iter(proc.stdout.readline, ""):
            if raw.strip():
                try:
                    parser.line(raw.rstrip("\n"))
                except Exception as e:  # a strange line must not end the run
                    link.add("info", f"couldn't read a line of output: {e}")

    def read_err():
        for raw in iter(proc.stderr.readline, ""):
            if raw.strip():
                tail.append(raw.rstrip())
                link.add("stderr", raw.rstrip())

    readers = [threading.Thread(target=f, daemon=True) for f in ((feed, read_out, read_err) if on_stdin
                                                                  else (read_out, read_err))]
    for t in readers:
        t.start()
    started = time.monotonic()
    minutes = max(1, int(task.get("time_limit_min") or 30))
    limit_s = minutes * MINUTE_S
    ended = None
    while proc.poll() is None:
        if link.lost.is_set():
            ended = "lost"
        elif link.stop.is_set():
            ended = "stopped"
        elif time.monotonic() - started >= limit_s:
            ended = "timeout"
        if ended:
            stop_group(proc, KILL_GRACE_S)
            break
        time.sleep(0.2)
    # Leftovers the agent started in its group would hold the pipes open; they go with the run.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    for t in readers:
        t.join(5)
    LIVE_GROUPS.discard(proc)
    parser.end()

    body = {"exit_code": proc.returncode, "session_id": parser.session, "result": parser.result,
            "tokens_in": parser.tokens_in, "tokens_out": parser.tokens_out, "cost_usd": parser.cost,
            "diffstat": diffstat(folder)}
    errors = [note] if note else []
    if ended == "stopped":
        body["status"] = "stopped"
    elif ended == "timeout":
        body["status"] = "timeout"
        errors.append(f"stopped at the time limit ({minutes} min)")
    elif ended == "lost":
        body["status"] = "failed"
    else:
        failed = proc.returncode != 0 or parser.is_error
        hint = "\n".join(parser.seen[-5:] + ([parser.error] if parser.error else []) + list(tail)[-5:])
        if (failed or not parser.result.strip()) and LIMIT_WORDS.search(hint):
            body["status"] = "limited"
            body["retry_after_s"] = retry_after(hint)
            errors.append(cut(parser.error or "usage limit reached", 2000))
        elif failed:
            body["status"] = "failed"
            errors.append(cut(parser.error or "\n".join(tail) or f"{argv[0]} exited with code {proc.returncode}",
                              4000))
        else:
            body["status"] = "done"
    if got.get("agent"):
        body["commit"], body["changed"], git_note = commit_turn(folder, run.get("number") or 0, parser.result)
        body["profile"] = profile(folder)
        errors.append(git_note)
    body["error"] = "\n".join(e for e in errors if e)
    return {k: v for k, v in body.items() if v is not None}


def execute(api, cfg, got):
    """Do one claimed run and report it; returns the final status, or None if the lease was lost."""
    run_id = got["run"]["id"]
    link = Link(api, run_id, got["lease"])
    link.start()
    temp_files = []
    try:
        body = work(link, cfg, got, temp_files)
    except Exception as e:  # report anything unexpected as a failed run instead of losing it
        body = {"status": "failed", "error": f"runner error: {type(e).__name__}: {e}"}
    finally:
        for path in temp_files:
            with contextlib.suppress(OSError):
                os.unlink(path)
    link.close()
    if link.lost.is_set():
        log(f"run {run_id}: the lease was lost; the server will retry it if the task allows")
        return None
    done = link.finish(body)
    status = done["status"] if done else None
    log(f"run {run_id}: {status or 'not reported'}")
    return status


# ---------------------------------------------------------------------------------------------- loop and commands


def take(api, cfg, busy):
    body = {"name": cfg.get("name") or socket.gethostname(), "agents": installed(cfg),
            "slots": int(cfg.get("slots") or 2), "busy": busy, "version": VERSION,
            "workdir": cfg.get("workdir") or WORKDIR}
    return api.call("POST", "/runner/next", body, timeout=45)


def loop(api, cfg):
    slots = max(1, int(cfg.get("slots") or 2))
    active = set()
    backoff = 1
    log(f"PingBuddy runner {VERSION}: {len(installed(cfg))} agents, {slots} slots, server {api.server}")
    if shutil.which("tmux"):
        threading.Thread(target=heartbeat_loop, args=(api, cfg), daemon=True).start()
    while True:
        active = {t for t in active if t.is_alive()}
        if len(active) >= slots:
            time.sleep(1)
            continue
        try:
            got = take(api, cfg, len(active))
            backoff = 1
        except (OSError, ApiError, ValueError) as e:
            log(f"can't get work from the server ({e}); trying again in {backoff} s")
            time.sleep(backoff)
            backoff = min(60, backoff * 2)
            continue
        if got.get("run"):
            log(f"run {got['run']['id']}: {got['task']['title']} with {got['run']['agent']}")
            t = threading.Thread(target=execute, args=(api, cfg, got), daemon=True)
            t.start()
            active.add(t)


def write_config(path, cfg):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(cfg, f, indent=2)


def setup(path, server, key, name):
    if not key.startswith("pbk_"):
        raise SystemExit("Use a PingBuddy key (pbk_…); a runner key is best.")
    api = Api(server, key)
    try:
        health = api.call("GET", "/health", timeout=10)
    except (OSError, ApiError, ValueError) as e:
        raise SystemExit(f"Can't reach PingBuddy at {server}: {e}") from None
    if health.get("app") != "pingbuddy":
        raise SystemExit(f"{server} isn't a PingBuddy server.")
    cfg = json.loads(path.read_text()) if path.exists() else {}
    cfg.update(server=api.server, key=key, name=name or cfg.get("name") or socket.gethostname())
    cfg.setdefault("agents", [a for a in AGENTS if shutil.which(a)] or ["claude", "codex"])
    cfg.setdefault("slots", 2)
    cfg.setdefault("workdir", WORKDIR)
    cfg.setdefault("roots", list(ROOTS))
    cfg.setdefault("commands", {})
    cfg.setdefault("mcp", {})
    write_config(path, cfg)
    print(f"Saved {path}. Agents: {', '.join(cfg['agents'])}. Start it with: runner.py run (or install-service)")


def status(path, cfg):
    print(f"config   {path}")
    print(f"server   {cfg['server']}")
    print(f"name     {cfg.get('name') or socket.gethostname()}")
    print(f"key      {cfg['key'][:8]}…")
    found = installed(cfg)
    print("agents   " + ", ".join(a + ("" if a in found else " (not on PATH)") for a in cfg.get("agents") or []))
    print(f"workdir  {cfg.get('workdir') or WORKDIR}")
    print(f"roots    {', '.join(cfg.get('roots') or ROOTS)}")
    api = Api(cfg["server"], cfg["key"])
    try:
        print(f"server   {api.call('GET', '/health', timeout=10).get('app')} answers")
        api.call("GET", "/runners", timeout=10)
        print("key      accepted")
    except ApiError as e:
        print("key      accepted (runner key)" if e.status == 403 else f"key      refused ({e.detail})")
    except (OSError, ValueError) as e:
        print(f"server   unreachable ({e})")
        return 1
    return 0


def unit_text(args):
    def quote(s):
        return '"' + s.replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"') + '"'

    return ("[Unit]\nDescription=PingBuddy runner\nAfter=network-online.target\n[Service]\nExecStart="
            + " ".join(quote(s) for s in args) + "\nEnvironment=" + quote("PATH=" + os.environ.get("PATH", ""))
            + "\nRestart=on-failure\nRestartSec=5\nKillMode=mixed\n[Install]\nWantedBy=default.target\n")


def install(config):
    args = [sys.executable, str(Path(__file__).resolve()), "--config", str(config), "run"]
    if platform.system() == "Darwin":
        path = Path("~/Library/LaunchAgents/com.pingbuddy.runner.plist").expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(dict(Label="com.pingbuddy.runner", ProgramArguments=args, RunAtLoad=True,
                                             KeepAlive=True,
                                             EnvironmentVariables={"PATH": os.environ.get("PATH", "")})))
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/com.pingbuddy.runner"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=True)
    else:
        path = Path("~/.config/systemd/user/pingbuddy-runner.service").expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(unit_text(args))
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", "pingbuddy-runner.service"], check=True)
    print(f"Installed {path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=CONFIG)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup")
    s.add_argument("--server", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--name", default="")
    for cmd in ("run", "once", "status", "install-service"):
        sub.add_parser(cmd)
    sub.add_parser("launch", help="(used inside tmux) start an agent from a spec file").add_argument("spec")
    a = parser.parse_args(argv)
    if a.cmd == "launch":
        return launch(a.spec)
    path = Path(a.config).expanduser()
    if a.cmd == "setup":
        setup(path, a.server, a.key, a.name)
        return 0
    if not path.exists():
        parser.error(f"No config at {path}. Run setup first.")
    cfg = json.loads(path.read_text())
    if not cfg.get("server") or not cfg.get("key"):
        parser.error("The config needs server and key. Run setup again.")
    api = Api(cfg["server"], cfg["key"])
    if a.cmd == "status":
        return status(path, cfg)
    if a.cmd == "install-service":
        install(path)
        return 0
    if a.cmd == "once":
        got = take(api, cfg, 0)
        if not got.get("run"):
            print("No run waiting.")
            return 0
        return 0 if execute(api, cfg, got) else 1
    loop(api, cfg)
    return 0


def shutdown(signum, frame):
    for proc in list(LIVE_GROUPS):
        stop_group(proc, 3)
    for name, sock in list(LIVE_SESSIONS.items()):
        kill_session({"tmux_socket": sock}, name)
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    sys.exit(main())

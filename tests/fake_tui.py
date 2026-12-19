"""A stand-in for an interactive agent CLI in a tmux pane (no real agent ever starts in the tests).

Installed by the tests as claude, codex, … in a temp bin folder. It takes the first message from its arguments,
then reads one line at a time. Words in a message pick what it does:
  ASK   prints a yes/no question and waits for the answer      EXIT  answers, then exits 0
  FAIL  prints an error and exits 3                           SLOW  waits 30 s quietly before answering
  BUSY  prints a progress line every second for 60 s
Like real TUIs it turns on bracketed paste, so a pasted prompt arrives as one message.
anything else is answered with "Answer: <first line>". With FAKE_FILES=1, claude also writes Claude's status file
and transcript, and codex a rollout file, under CLAUDE_CONFIG_DIR / CODEX_HOME. Each start is logged to FAKE_LOG.
"""

import json
import os
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

NAME = Path(sys.argv[0]).name
ARGS = sys.argv[1:]
FILES = os.environ.get("FAKE_FILES") == "1"


def flag(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS[:-1] else ""


def first_message():
    for name in ("--prompt", "-i"):
        if flag(name):
            return flag(name)
    if ARGS and not ARGS[-1].startswith("-") and ARGS[-1] not in (flag("--session-id"), flag("--resume")):
        return ARGS[-1]
    return ""


SESSION = flag("--session-id") or flag("--resume") or str(uuid.uuid4())
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR", "/nonexistent"))
CODEX = Path(os.environ.get("CODEX_HOME", "/nonexistent"))


def now_iso():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def claude_status(status):
    if FILES and NAME == "claude":
        (CLAUDE / "sessions").mkdir(parents=True, exist_ok=True)
        data = {"pid": 2, "sessionId": SESSION, "cwd": os.getcwd(), "status": status,
                "statusUpdatedAt": int(time.time() * 1000)}
        (CLAUDE / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(data))


def transcript(kind, text):
    if not FILES:
        return
    if NAME == "claude":
        path = CLAUDE / "projects" / "-fake" / f"{SESSION}.jsonl"
        content = text if kind == "user" else [{"type": "text", "text": text}]
        item = {"type": kind, "message": {"role": kind, "content": content}}
    elif NAME == "codex":
        day = datetime.now().strftime("%Y/%m/%d")
        path = CODEX / "sessions" / day / f"rollout-x-{SESSION}.jsonl"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            meta = {"type": "session_meta", "timestamp": now_iso(),
                    "payload": {"id": SESSION, "cwd": os.getcwd(), "timestamp": now_iso()}}
            path.write_text(json.dumps(meta) + "\n")
        item = ({"type": "event_msg", "timestamp": now_iso(), "payload": {"type": "task_complete",
                 "last_agent_message": text}} if kind == "assistant" else
                {"type": "response_item", "timestamp": now_iso(),
                 "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})
    else:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(item) + "\n")


def say(text):
    print(text, flush=True)
    transcript("assistant", text)


def handle(text):
    claude_status("busy")
    transcript("user", text)
    time.sleep(0.5)  # thinking
    if "SLOW" in text:
        time.sleep(30)
    if "BUSY" in text:
        for i in range(60):
            print(f"working… step {i + 1}", flush=True)
            time.sleep(1)
    if "FAIL" in text:
        print("Something broke: the fake failed on purpose", flush=True)
        sys.exit(3)
    if "ASK" in text:
        say("Shall I delete the old files? (y/n)")
        claude_status("waiting")
        answer = sys.stdin.readline()
        claude_status("busy")
        say(f"You said {answer.strip()!r}. Done.")
    else:
        say("Answer: " + text.strip().split("\n")[0][:60])
    if "EXIT" in text:
        sys.exit(0)
    claude_status("idle")


def read_message():
    """One line, or a whole bracketed paste (ESC[200~ … ESC[201~) as one message; None at the end of input."""
    line = sys.stdin.readline()
    if not line or not line.startswith("\x1b[200~"):
        return line or None
    text = line[len("\x1b[200~"):]
    while "\x1b[201~" not in text:
        more = sys.stdin.readline()
        if not more:
            break
        text += more
    return text.split("\x1b[201~")[0]


def quit_(signum, frame):
    sys.exit(0)


def main():
    signal.signal(signal.SIGHUP, quit_)  # tmux closing the pane
    signal.signal(signal.SIGTERM, quit_)
    if os.environ.get("FAKE_LOG"):
        with open(os.environ["FAKE_LOG"], "a") as f:
            f.write(json.dumps({"name": NAME, "args": ARGS, "cwd": os.getcwd()}) + "\n")
    print("\x1b[?2004h" + f"{NAME} (fake) ready", flush=True)
    claude_status("idle")
    text = first_message()
    if text:
        handle(text)
    while True:
        text = read_message()
        if text is None:
            return
        if text.strip():
            handle(text)


if __name__ == "__main__":
    try:
        main()
    finally:  # like Claude, the status file lives as long as the CLI
        if FILES and NAME == "claude":
            (CLAUDE / "sessions" / f"{os.getpid()}.json").unlink(missing_ok=True)

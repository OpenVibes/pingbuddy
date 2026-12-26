"""`pingbuddy demo`: a throwaway server with made-up tasks, ten days of runs, two agents with a few turns each,
the pings those runs sent, and a fake runner "studio".
With PINGBUDDY_DEMO_TICK=1 the fake runner "runs" due tasks with canned transcripts. No agent CLI is started."""

from __future__ import annotations

import os
import random
import signal
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .agents import template
from .db import Actor, iso, jdump
from .prompt import commit_subject

EMAIL = "demo@example.com"
PASSWORD = "demo-password-1"
RUNNER = "studio"
ME = Actor("Demo", "web")

TASKS = [
    dict(title="Morning brief", agent="claude", notify="result", mail_priority="normal",
         schedule={"kind": "weekly", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["08:30"]},
         prompt="Read the notes in inbox/ and my calendar export, then write a short brief: what changed since "
                "yesterday, what is due today, and one thing I should not forget."),
    dict(title="Paper watch", agent="codex", notify="changed", folder="papers",
         schedule={"kind": "every", "minutes": 180, "window": ["08:00", "22:00"]},
         prompt="Check the arXiv listings for cs.LG and cs.CL for papers on small code models and agent "
                "evaluation. Add new ones to papers.md with one line each. Skip anything already listed."),
    dict(title="Post ideas", agent="claude", notify="changed", tools=["smartmail"],
         schedule={"kind": "weekly", "days": ["mon", "wed", "fri"], "times": ["17:00"]},
         prompt="Look at this week's commits in ~/Desktop/projects and suggest three short posts about real "
                "progress. Ask me before you pick one to draft in full."),
    dict(title="Server health", agent="codex", notify="failure", retries=1, retry_delay_min=5, time_limit_min=5,
         schedule={"kind": "every", "minutes": 15, "window": None},
         prompt="Check that the web apps on my-server answer and that the disk is below 85%. Report only problems."),
    dict(title="Deadline nudge", agent="agy", notify="changed",
         schedule={"kind": "daily", "times": ["09:00", "18:00"]},
         prompt="Read deadlines.md. If anything is due in the next 48 hours and not marked done, tell me."),
    dict(title="Weekly cleanup", agent="claude", notify="result", time_limit_min=20, folder="cleanup",
         schedule={"kind": "weekly", "days": ["sun"], "times": ["21:00"]},
         prompt="Tidy the Downloads folder: sort files older than a week into dated folders and list what you moved."),
]

RESULTS = {
    "Morning brief": [
        ("notify", "Two things due today: the grant report draft and the dentist at 16:00.\n\n"
                   "- Yesterday you merged the parser fix and closed 3 issues.\n- Remember to send the invoice."),
        ("quiet", "Nothing new since yesterday's brief."),
    ],
    "Paper watch": [
        ("notify", "3 new papers on agent evaluation added to papers.md.\n\n- SWE-style tasks with hidden tests\n"
                   "- A study of tool-call errors in small models\n- Cheap evals for code review agents"),
        ("quiet", "No new papers matched since the last check."),
    ],
    "Post ideas": [
        ("notify", "Three post ideas from this week's work.\n\n1. The parser now handles nested quotes.\n"
                   "2. Build time dropped from 40 s to 12 s.\n3. A short clip of the new schedule preview."),
    ],
    "Server health": [("quiet", "All 7 apps answer; disk at 61%.")],
    "Deadline nudge": [
        ("notify", "The conference camera-ready is due tomorrow at 23:59 and is not marked done."),
        ("quiet", "Nothing due in the next 48 hours."),
    ],
    "Weekly cleanup": [("notify", "Moved 42 files into Downloads/2026-12/; removed 6 empty folders.")],
}

TRANSCRIPT = [
    ("info", "{agent} started"),
    ("tool", "Read: NOTES.md"),
    ("tool_result", "Last run: checked the list, nothing urgent. Reported the camera-ready deadline."),
    ("say", "I read the notes from the last run. Now checking what changed."),
    ("tool", "Bash: ls -la"),
    ("tool_result", "total 24\n-rw-r--r-- 1 me me 2201 notes.md\n-rw-r--r-- 1 me me  812 NOTES.md"),
]


AGENTS = [
    dict(slug="trader", name="Trader", agent="claude", skills=["finance/watchlist-notes"],
         role="Keeps an eye on my small stock watchlist and tells me plainly what moved and why. Never trades.",
         memory="# Memory\n- 2026-12-12: Watchlist is Alder Foods, Tern Shipping, Quill Bank and one index fund.\n"
                "- 2026-12-15: Owner prefers moves above 2% only; skip smaller ones.\n",
         turns=[
             ("setup", "", "Hi, I'm Trader. I watch your list and tell you what moved and why.\nI never buy or sell.",
              "done", 6),
             ("message", "Only tell me about moves above 2% from now on.",
              "Got it: I'll only mention moves above 2%. I've noted that in my memory.", "done", 5),
             ("message", "How did the list do this week?",
              "A quiet week: nothing moved more than 2%. Tern Shipping was the biggest mover at +1.6% after its update.",
              "done", 2),
             ("message", "Should I add an index fund to the list?",
              "That one is already there. I could also track a mid-cap index fund.", "needs_you", 0.1),
         ]),
    dict(slug="paper-watcher", name="Paper watcher", agent="codex", skills=["research/paper-summaries"],
         role="Finds new papers on small code models and agent evaluation and keeps a short reading list.",
         memory="# Memory\n- 2026-12-10: Owner reads on Sundays; keep the list under 10 papers.\n",
         turns=[
             ("setup", "", "Hello! I'm Paper watcher.\nI'll keep a short reading list on code models and agent evals.",
              "done", 8),
             ("message", "Anything good this week?",
              "Two worth reading: a study of tool-call errors in small models, and cheap evals for review agents. "
              "Both are in reading-list.md.", "done", 3),
             ("message", "Summarise the first one in three lines.",
              "Small models fail tool calls mostly on argument formats, not tool choice.\nA strict schema in the "
              "prompt halves those errors.\nThe effect shrinks above 7B parameters.", "done", 1),
         ]),
]
QUESTION = "Shall I start tracking a mid-cap index fund too, or keep the list as it is?"


def _insert_agent(ws: Any, spec: dict[str, Any], now: float) -> None:
    created = now - 9 * 86400
    aid = ws.db.x(
        "INSERT INTO agents(slug,name,role,agent,folder,skills,time_limit_min,max_turns_per_day,session_id,instructions,"
        "memory,profile_skills,profile_commit,profile_at,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,20,50,?,?,?,?,?,?,?,?)",
        (spec["slug"], spec["name"], spec["role"], spec["agent"], f"~/Desktop/agents/{spec['slug']}",
         jdump(spec["skills"]), f"demo-session-{spec['slug']}", template(spec["name"], spec["role"], spec["skills"]),
         spec["memory"], jdump(spec["skills"]), "3f9c2e1", now - 3600, created, created),
    ).lastrowid
    history = []
    for number, (trigger, text, result, status, days_ago) in enumerate(spec["turns"], 1):
        at = now - days_ago * 86400
        changed = ["AGENT.md", "MEMORY.md", "CLAUDE.md", "AGENTS.md", "GEMINI.md"] if trigger == "setup" else (
            ["MEMORY.md"] if "memory" in result else [])
        if changed:
            history.insert(0, {"commit": f"{number:02d}a7c4e", "subject": commit_subject(number, result),
                               "at": iso(at + 42), "files": changed})
        rid = ws.db.x(
            "INSERT INTO runs(task_id,agent_id,number,trigger,status,scheduled_for,created_at,started_at,finished_at,"
            "runner,agent,mode,session_id,resume,attempt,exit_code,duration_s,result,summary,notify,question,input,"
            "sender,commit_sha,changed,prompt) VALUES(NULL,?,?,?,?,?,?,?,?,?,?,'fresh',?,?,1,0,40,?,?,?,?,?,?,?,?,?)",
            (aid, number, trigger, status, at, at, at + 2, at + 42, RUNNER, spec["agent"],
             f"demo-session-{spec['slug']}", "" if number == 1 else f"demo-session-{spec['slug']}", result,
             result.splitlines()[0][:200], None if status == "needs_you" else "notify",
             QUESTION if status == "needs_you" else "", text, "" if trigger == "setup" else "Demo",
             f"{number:02d}a7c4e", jdump(changed), f'[PingBuddy] Agent "{spec["name"]}" · turn {number}'),
        ).lastrowid
        events = [("info", f"{spec['agent']} started"), ("tool", "Read: AGENT.md"), ("tool", "Read: MEMORY.md"),
                  ("say", result)]
        for seq, (kind, ev) in enumerate(events, 1):
            ws.db.x("INSERT INTO events(run_id,seq,at,kind,text) VALUES(?,?,?,?,?)", (rid, seq, at + 2 + seq * 8, kind, ev))
        ws.db.x("UPDATE runs SET event_count=? WHERE id=?", (len(events), rid))
    ws.db.x("UPDATE agents SET turn_count=?, history=? WHERE id=?", (len(spec["turns"]), jdump(history), aid))


def _insert_run(ws: Any, task: dict[str, Any], at: float, status: str, *, notify: str | None = None,
                result: str = "", error: str = "", question: str = "", trigger: str = "schedule",
                duration: float = 95.0) -> int:
    number = task["run_count"] + 1
    task["run_count"] = number
    summary = result.strip().splitlines()[0][:200] if result.strip() else ""
    finished = at + duration
    rid = ws.db.x(
        "INSERT INTO runs(task_id,number,trigger,status,scheduled_for,created_at,started_at,finished_at,runner,agent,"
        "mode,session_id,attempt,exit_code,duration_s,tokens_in,tokens_out,cost_usd,result,summary,notify,question,"
        "error,diffstat,prompt) VALUES(?,?,?,?,?,?,?,?,?,?,'fresh',?,1,?,?,?,?,?,?,?,?,?,?,?,?)",
        (task["id"], number, trigger, status, at, at, at + 2, finished, RUNNER, task["agent"],
         f"demo-session-{task['id']}-{number}", 0 if status in ("done", "needs_you") else 1, duration,
         random.randint(8000, 60000), random.randint(400, 4000), round(random.uniform(0.02, 0.6), 2),
         result, summary, notify, question, error,
         " papers.md | 4 ++++\n 1 file changed, 4 insertions(+)" if task["title"] == "Paper watch" else "",
         f'[PingBuddy] Task "{task["title"]}" · run {number}\n\n{task["prompt"]}'),
    ).lastrowid
    events = [(k, t.format(agent=task["agent"])) for k, t in TRANSCRIPT]
    if result:
        events.append(("say", result))
    if error:
        events.append(("stderr", error))
    for seq, (kind, text) in enumerate(events, 1):
        ws.db.x("INSERT INTO events(run_id,seq,at,kind,text) VALUES(?,?,?,?,?)",
                (rid, seq, at + 2 + seq * duration / (len(events) + 1), kind, text))
    ws.db.x("UPDATE runs SET event_count=? WHERE id=?", (len(events), rid))
    ws.db.x("UPDATE tasks SET run_count=? WHERE id=?", (number, task["id"]))
    return rid


def _insert_pings(ws: Any, now: float) -> None:
    """A Ping log for the latest runs: what went to the chat and to Ping Mail, one held result, one retry."""
    def add(r: dict[str, Any] | None, event: str, chat: str, mail: str, priority: str, error: str = "",
            at: float | None = None) -> None:
        ws.db.x("INSERT INTO pings(at,run_id,agent_id,task_id,event,chat,mail,priority,mail_id,error) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (at or r["finished_at"] + 1, r["id"] if r else None, r["agent_id"] if r else None,
                 r["task_id"] if r else None, event, chat, mail, priority, 500 + ws.db.val("SELECT COUNT(*) FROM pings")
                 if mail == "sent" else None, error))

    def last(where: str, *args: Any) -> dict[str, Any] | None:
        return ws.db.one(f"SELECT * FROM runs WHERE {where} ORDER BY finished_at DESC LIMIT 1", args)

    for turn in ws.db.q("SELECT * FROM runs WHERE task_id IS NULL AND trigger<>'setup' ORDER BY finished_at"):
        add(turn, "needs_you" if turn["status"] == "needs_you" else "reply", "sent",
            "sent" if turn["status"] == "needs_you" or len(turn["result"]) > 1500 else "off",
            "high" if turn["status"] == "needs_you" else "normal")
    titles = {t: ws.db.val("SELECT id FROM tasks WHERE title=?", (t,)) for t in ("Server health", "Weekly cleanup",
                                                                               "Post ideas", "Paper watch")}
    failed = last("task_id=? AND status='failed'", titles["Server health"])
    add(failed, "failed", "off", "sent", "high")
    add(last("task_id=? AND status='done' AND notify='notify'", titles["Weekly cleanup"]), "result", "off", "sent", "normal")
    add(last("task_id=? AND status='needs_you'", titles["Post ideas"]), "needs_you", "off", "error", "high",
        "Can't reach Ping Mail (ConnectError). Trying again.")
    paper = last("task_id=? AND status='done'", titles["Paper watch"])
    add(paper, "result", "off", "held", "normal", at=now - 1800)
    add(None, "digest", "off", "sent", "low", at=now - 12 * 3600)


def seed(app: Any) -> None:
    ws, auth = app.state.ws, app.state.auth
    random.seed(7)
    auth.register(EMAIL, PASSWORD, "Demo")
    now = ws.now()
    made = [ws.create_task(ME, spec) for spec in TASKS]
    with ws.db.tx():
        rows = {t["title"]: ws.db.one("SELECT * FROM tasks WHERE id=?", (t["id"],)) for t in made}
        for spec in AGENTS:  # first, so the task's question stays the newest one waiting
            _insert_agent(ws, spec, now)
        for day in range(10, 0, -1):
            base = now - day * 86400
            for i, title in enumerate(["Morning brief", "Paper watch", "Server health", "Deadline nudge"]):
                if title == "Morning brief" and day % 7 in (2, 3):
                    continue
                notify, result = random.choice(RESULTS[title])
                _insert_run(ws, rows[title], base + i * 3600, "done", notify=notify, result=result)
        t = rows["Server health"]
        _insert_run(ws, t, now - 3 * 86400 + 600, "failed", error="curl: (7) Failed to connect to my-server port 8930")
        _insert_run(ws, t, now - 3 * 86400 + 900, "done", notify="quiet", trigger="retry",
                    result="All 7 apps answer again; disk at 61%.")
        cleanup = rows["Weekly cleanup"]
        _insert_run(ws, cleanup, now - 8 * 86400, "timeout", error="stopped at the time limit (20 min)", duration=1200)
        _insert_run(ws, cleanup, now - 86400, "done", notify="notify", result=RESULTS["Weekly cleanup"][0][1])
        posts = rows["Post ideas"]
        _insert_run(ws, posts, now - 5 * 86400, "done", notify="notify", result=RESULTS["Post ideas"][0][1])
        _insert_run(ws, posts, now - 2 * 3600, "needs_you", result=RESULTS["Post ideas"][0][1],
                    question="Shall I draft the post about the parser fix today, or wait for the benchmark numbers?")
        _insert_pings(ws, now)
        ws.db.x("UPDATE agents SET pings=? WHERE slug='paper-watcher'",
                (jdump({"hours": ["08:00", "22:00"], "routes": {"reply": {"mail": "always"}}}),))
        # Quiet hours from an hour ago, so the held result stays held while the demo is looked at.
        start = datetime.fromtimestamp(now - 3600, ws.tz)
        cfg = ws.config()
        cfg["pings"]["quiet"] = {"enabled": True, "from": f"{start:%H}:00", "to": f"{(start.hour + 9) % 24:02d}:00"}
        ws.save_config(cfg)
    ws.seen(RUNNER, ["claude", "codex", "agy"], 2, 0, "0.1.0", "~/Desktop/pingbuddy-tasks")


class FakeRunner:
    """Keeps "studio" online; with PINGBUDDY_DEMO_TICK=1 it also takes due runs and plays a canned transcript."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.step = 1.0  # seconds between canned events
        self.tick = os.getenv("PINGBUDDY_DEMO_TICK", "0") not in ("", "0", "off")
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True, name="pingbuddy-demo-runner")

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.thread.join(5)

    def loop(self) -> None:
        while not self.stopping.wait(2):
            self.ws.seen(RUNNER, ["claude", "codex", "agy"], 2, 0, "0.1.0", "~/Desktop/pingbuddy-tasks")
            if self.tick:
                got = self.ws.claim(RUNNER, ["claude", "codex", "agy"])
                if got:
                    self.play(got)

    def play(self, got: dict[str, Any]) -> None:
        run, lease = got["run"], got["lease"]
        self.ws.renew(run["id"], lease)
        for kind, text in TRANSCRIPT:
            if self.stopping.wait(self.step):
                return
            self.ws.add_events(run["id"], lease, [{"kind": kind, "text": text.format(agent=run["agent"])}])
        notify, result = random.choice(RESULTS.get(run["task_title"], [("quiet", "Nothing new.")]))
        body = {"result": f"{result}\n\nPINGBUDDY: {notify}", "session_id": f"demo-session-{run['id']}",
                "exit_code": 0, "tokens_in": 12000, "tokens_out": 900, "cost_usd": 0.08}
        self.ws.finish(run["id"], lease, dict(body, status="done"))


def run_demo(host: str, port: int) -> int:
    import uvicorn

    from .app import create_app
    from .config import Settings

    # uvicorn re-raises SIGTERM after it shuts down; as an exit it still lets the temp data folder be removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="pingbuddy-demo-") as tmp:
        st = Settings(data=Path(tmp), port=port, demo=True, tz=os.getenv("PINGBUDDY_TZ") or "UTC")
        app = create_app(st)
        seed(app)
        print(f"PingBuddy demo on http://{host}:{port}/app/  ({EMAIL} / {PASSWORD})", flush=True)
        uvicorn.run(app, host=host, port=port, access_log=False, log_level="warning")
    return 0


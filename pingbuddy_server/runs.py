"""The run queue: making runs (overlap, daily cap), the runner protocol with leases, finishing, retries."""

from __future__ import annotations

import posixpath
import secrets
from datetime import datetime
from typing import Any

from . import changes
from . import prompt as P
from .db import SYSTEM, Actor, Conflict, Invalid, NotFound, TooLarge, iso, jdump, jload
from .tasks import AGENTS, TRASH_DAYS, token_hash

ACTIVE = ("queued", "taken", "running")
LIVE = ("taken", "running")
# A question still open. In an agent's chat any later word from a person answers it, not only the reply to that turn.
ASKING = ("r.status='needs_you' AND r.reply='' AND NOT (r.task_id IS NULL AND EXISTS (SELECT 1 FROM runs n "
          "WHERE n.agent_id=r.agent_id AND n.task_id IS NULL AND n.id>r.id AND n.status<>'cancelled' "
          "AND n.trigger IN ('message','press','reply','mail','continue')))")
FINISH = ("done", "failed", "timeout", "stopped", "limited", "needs_you")
SESSIONS_MAX = 50
RESUMABLE = ("claude", "codex", "opencode")  # CLIs whose interactive mode reopens a conversation by id
STATUSES = ("queued", "taken", "running", "done", "failed", "stopped", "timeout", "limited", "needs_you",
            "cancelled", "skipped")
KINDS = ("say", "tool", "tool_result", "info", "stderr", "log")
LEASE_S = 120
EVENT_CAP = 8 * 1024
EVENTS_PER_CALL = 200
EVENTS_PER_RUN = 20_000
DEFAULT_WORKDIR = "~/Desktop/pingbuddy-tasks"
CAPPED = ("schedule", "catchup", "event")
LIMIT_RETRY_S = 3600
# Turns have no task: their title is the agent's name.
RUNS = ("SELECT r.*, COALESCE(t.title, a.name, '') AS task_title FROM runs r "
        "LEFT JOIN tasks t ON t.id=r.task_id LEFT JOIN agents a ON a.id=r.agent_id")


def _cut(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[: cap - 1] + "…"


UNACKED: dict[int, int] = {}  # run id -> times put back after a lease lapsed before the runner acknowledged it
UNACKED_MAX = 2


class Runs:
    # ------------------------------------------------------------------------------------------ reading

    def run_row(self, run_id: int) -> dict[str, Any]:
        r = self.db.one(f"{RUNS} WHERE r.id=?",
                        (run_id,))
        if not r:
            raise NotFound("No such run.")
        return r

    @staticmethod
    def run_out(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"], "task_id": r["task_id"], "task_title": r["task_title"], "number": r["number"],
            "trigger": r["trigger"], "status": r["status"], "scheduled_for": iso(r["scheduled_for"]),
            "created_at": iso(r["created_at"]), "started_at": iso(r["started_at"]),
            "finished_at": iso(r["finished_at"]), "runner": r["runner"], "agent": r["agent"], "model": r["model"],
            "mode": r["mode"], "session_id": r["session_id"], "parent_run_id": r["parent_run_id"],
            "attempt": r["attempt"], "exit_code": r["exit_code"], "duration_s": r["duration_s"],
            "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"], "cost_usd": r["cost_usd"],
            "result": r["result"], "summary": r["summary"], "notify": r["notify"], "question": r["question"],
            "reply": r["reply"], "error": r["error"], "diffstat": r["diffstat"], "payload": jload(r["payload"]),
            "mail_id": r["mail_id"], "agent_id": r["agent_id"], "chat_id": r["chat_id"], "input": r["input"],
            "commit": r["commit_sha"], "changed": jload(r["changed"], []),
        }

    def run(self, run_id: int) -> dict[str, Any]:
        return self.run_out(self.run_row(run_id))

    def runs(self, task_id: int | None = None, status: str | None = None, before: int | None = None,
             limit: int = 50, agent_id: int | None = None, trigger: str = "",
             start: str | None = None, end: str | None = None, by: str | None = None) -> tuple[list[dict[str, Any]], bool]:
        extra, eargs = changes.within(self, start, end, by, "r.created_at",
                                      "COALESCE(r.finished_at, r.started_at, r.created_at)")
        limit = max(1, min(100, limit))
        wanted = [s for s in (status or "").split(",") if s]
        if any(s not in STATUSES for s in wanted):
            raise Invalid("status must be one of " + ", ".join(STATUSES) + ".")
        sql = f"{RUNS} WHERE 1=1"
        args: list[Any] = []
        if task_id is not None:
            sql += " AND r.task_id=?"
            args.append(task_id)
        if agent_id is not None:
            sql += " AND r.agent_id=?"
            args.append(agent_id)
        if trigger:
            sql += " AND r.trigger=?"
            args.append(trigger)
        if wanted:
            sql += f" AND r.status IN ({','.join('?' * len(wanted))})"
            args += wanted
        if before is not None:
            sql += " AND r.id<?"
            args.append(before)
        for clause, val in zip(extra, eargs):
            sql += f" AND {clause}"
            args.append(val)
        rows = self.db.q(sql + " ORDER BY r.id DESC LIMIT ?", (*args, limit + 1))
        return [self.run_out(r) for r in rows[:limit]], len(rows) > limit

    def events(self, run_id: int, after: int = 0) -> dict[str, Any]:
        r = self.run_row(run_id)
        rows = self.db.q("SELECT seq,at,kind,text FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT 500",
                         (run_id, after))
        return {"events": [dict(e, at=iso(e["at"])) for e in rows], "done": r["status"] not in ACTIVE}

    def last_events(self, run_id: int, n: int = 200) -> list[dict[str, Any]]:
        rows = self.db.q("SELECT seq,at,kind,text FROM events WHERE run_id=? ORDER BY seq DESC LIMIT ?", (run_id, n))
        return [dict(e, at=iso(e["at"])) for e in reversed(rows)]

    def runners(self) -> list[dict[str, Any]]:
        now = self.now()
        rows = self.db.q("SELECT * FROM runners WHERE last_seen>? ORDER BY name", (now - 7 * 86400,))
        busy = {r["runner"]: r["n"] for r in self.db.q(
            "SELECT runner, COUNT(*) n FROM runs WHERE status IN ('taken','running') GROUP BY runner")}
        return [{"name": r["name"], "agents": jload(r["agents"], []), "slots": r["slots"],
                 "busy": busy.get(r["name"], 0), "version": r["version"], "last_seen": iso(r["last_seen"]),
                 "online": now - r["last_seen"] < 90, "sessions": jload(r["sessions"], [])} for r in rows]

    def today(self) -> dict[str, Any]:
        def q(where: str, order: str, n: int) -> list[dict[str, Any]]:
            return [self.run_out(r) for r in self.db.q(
                f"{RUNS} WHERE {where} "
                f"ORDER BY {order} LIMIT {n}")]

        nxt = self.db.q("SELECT * FROM tasks WHERE next_run_at IS NOT NULL AND deleted_at IS NULL "
                        "ORDER BY next_run_at LIMIT 10")
        return {
            "now": iso(self.now()), "tz": self.settings.tz, "paused": self.paused_all(),
            "running": q("r.status IN ('taken','running')", "r.id", 50),
            "next": [{"task": self.task_out(t), "at": iso(t["next_run_at"])} for t in nxt],
            "needs_you": q(ASKING, "r.id DESC", 50),
            "recent": q("r.status NOT IN ('queued','taken','running')", "r.finished_at DESC, r.id DESC", 20),
            "runners": self.runners(),
        }

    # ------------------------------------------------------------------------------------------ the prompt

    def _folder_shown(self, task: dict[str, Any], workdir: str) -> str:
        f = task["folder"]
        if f.startswith(("/", "~")):
            return f
        return posixpath.join(workdir or DEFAULT_WORKDIR, f or f"task-{task['id']}")

    def _prompt(self, run: dict[str, Any], task: dict[str, Any] | None, workdir: str = "") -> str:
        if run["trigger"] == "continue":  # the conversation already has its context; only your message goes in
            return run["input"]
        agent = self.db.one("SELECT * FROM agents WHERE id=?", (run["agent_id"],)) if run["agent_id"] else None
        if task is None:
            return self.turn_prompt(run, agent, workdir)
        prev = self.db.one(
            "SELECT * FROM runs WHERE task_id=? AND id<? AND finished_at IS NOT NULL "
            "AND status NOT IN ('skipped','cancelled') ORDER BY id DESC LIMIT 1",
            (task["id"], run["id"]),
        )
        if prev:
            last = f"Last run: {self.local(prev['finished_at'])}, {prev['status']}"
            last += f": {prev['summary']}" if prev["summary"] else ""
        else:
            last = "This is the first run."
        return P.build(
            title=task["title"], number=run["number"], local_time=self.local(self.now()), tz=self.settings.tz,
            last=last, folder=self.agent_folder(agent, workdir) if agent else self._folder_shown(task, workdir),
            prompt=task["prompt"], prompt_extra=run["prompt_extra"], payload=jload(run["payload"]), reply=run["reply"],
            agent_name=agent["name"] if agent else "",
            undone=self.undone_lines(agent["id"]) if agent else None,
        )

    def local(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m-%d %H:%M")

    def local_day_start(self, ts: float) -> float:
        d = datetime.fromtimestamp(ts, self.tz)
        return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    # ------------------------------------------------------------------------------------------ making runs

    def new_run(self, task: dict[str, Any], trigger: str, *, scheduled_for: float | None = None,
                status: str = "queued", error: str = "", agent: str | None = None, model: str | None = None,
                effort: str | None = None, attempt: int = 1, parent: int | None = None, resume: str = "",
                reply: str = "", payload: Any = None, prompt_extra: str = "", mode: str | None = None,
                text: str = "") -> dict[str, Any]:
        """`mode` set by the caller (Continue) wins over the task's; `text` is the run's input."""
        now = self.now()
        owner = self.db.one("SELECT * FROM agents WHERE id=?", (task["agent_id"],)) if task["agent_id"] else None
        if owner:  # an agent's task: its CLI, model and effort, a fresh conversation unless continued
            agent, model, effort = owner["agent"], owner["model"], owner["effort"]
            resume, mode = (resume, mode) if mode else ("", "fresh")
        else:
            mode = mode or task["mode"]
        with self.db.tx():
            number = self.db.val("SELECT run_count FROM tasks WHERE id=?", (task["id"],), 0) + 1
            self.db.x("UPDATE tasks SET run_count=? WHERE id=?", (number, task["id"]))
            if owner:
                self.db.x("UPDATE agents SET turn_count=turn_count+1 WHERE id=?", (owner["id"],))
            rid = self.db.x(
                "INSERT INTO runs(task_id,number,trigger,status,scheduled_for,created_at,finished_at,agent,model,"
                "effort,mode,resume,session_id,parent_run_id,attempt,error,reply,payload,prompt_extra,agent_id,input,"
                "change_logged) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task["id"], number, trigger, status, now if scheduled_for is None else scheduled_for, now,
                 None if status == "queued" else now, agent or task["agent"],
                 task["model"] if model is None else model, task["effort"] if effort is None else effort,
                 mode, resume, resume, parent, attempt, error, reply,
                 None if payload is None else jdump(payload), prompt_extra, owner["id"] if owner else None, text,
                 None if status == "queued" else 1),
            ).lastrowid
            row = self.db.one("SELECT * FROM runs WHERE id=?", (rid,))
            self.db.x("UPDATE runs SET prompt=? WHERE id=?", (self._prompt(row, task), rid))
        self._pub({"type": "run.queued" if status == "queued" else "run.finished", "id": rid})
        self._pub({"type": "task.changed", "id": task["id"]})
        if owner:
            self._pub({"type": "agent.changed", "id": owner["id"]})
        return self.run(rid)

    def due_run(self, task: dict[str, Any], trigger: str, scheduled_for: float | None = None,
                **kw: Any) -> dict[str, Any]:
        """A run that obeys the task's daily cap and overlap rule (skip, queue, stop)."""
        now = self.now()
        if trigger in CAPPED and task["max_runs_per_day"]:
            made = self.db.val(
                "SELECT COUNT(*) FROM runs WHERE task_id=? AND created_at>=? AND status NOT IN ('skipped','cancelled')",
                (task["id"], self.local_day_start(now)), 0)
            if made >= task["max_runs_per_day"]:
                return self.new_run(task, trigger, scheduled_for=scheduled_for, status="skipped",
                                    error="daily cap reached", **kw)
        going = self.db.q("SELECT * FROM runs WHERE task_id=? AND status IN ('queued','taken','running')",
                          (task["id"],))
        if going:
            if task["overlap"] == "skip":
                return self.new_run(task, trigger, scheduled_for=scheduled_for, status="skipped",
                                    error="another run of this task was still going", **kw)
            if task["overlap"] == "queue" and any(r["status"] == "queued" for r in going):
                return self.new_run(task, trigger, scheduled_for=scheduled_for, status="skipped",
                                    error="a run of this task is already waiting", **kw)
            if task["overlap"] == "stop":
                for r in going:
                    self._ask_stop(r)
        return self.new_run(task, trigger, scheduled_for=scheduled_for, **kw)

    def run_now(self, a: Actor, ref: Any, prompt_extra: str = "") -> dict[str, Any]:
        task = self.task_row(ref)
        if len(prompt_extra) > 20_000:
            raise Invalid("The extra prompt is too long (20,000 characters at most).")
        with self.db.tx():
            run = self.due_run(task, "manual", prompt_extra=prompt_extra.strip())
            self.log(a, "run.manual", f"run:{run['id']}", f"Ran “{task['title']}” now",
                     kind="pingbuddy.run.started", title=task["title"])
        return run

    def retry_run(self, a: Actor, run_id: int) -> dict[str, Any]:
        old = self.run_row(run_id)
        if old["task_id"] is None:
            agent = self.agent_row(old["agent_id"])
            with self.db.tx():
                run = self.agent_turn(agent, old["trigger"], old["input"], chat_id=old["chat_id"], sender=old["sender"],
                                      reply_to=old["reply_to"])
                if run is None:
                    raise Conflict(self.cap_text(agent))
                self.log(a, "run.retry", f"run:{run['id']}", f"Ran turn {old['number']} of “{agent['name']}” again",
                         kind="pingbuddy.run.retried", title=agent["name"])
            return run
        task = self.task_row(old["task_id"])
        with self.db.tx():
            run = self.due_run(task, "manual")
            self.log(a, "run.retry", f"run:{run['id']}", f"Ran “{task['title']}” again after run {old['number']}",
                     kind="pingbuddy.run.retried", title=task["title"])
        return run

    def reply(self, a: Actor, run_id: int, text: str, turn_trigger: str = "reply") -> dict[str, Any]:
        """Answer a run. A turn's answer is the agent's next turn (`message` when it came by mail, contract 1.3)."""
        text = (text or "").strip()
        if not text or len(text) > 20_000:
            raise Invalid("Write a reply of 1 to 20,000 characters.")
        r = self.run_row(run_id)
        if not (r["status"] == "needs_you" or (r["status"] in ("done", "failed") and r["session_id"])):
            raise Conflict("Only a run that asked a question, or a finished run with a session, takes a reply.")
        if r["status"] == "needs_you" and r["reply"]:
            raise Conflict("This question was already answered.")
        task = self.task_row(r["task_id"]) if r["task_id"] is not None else None
        agent = self.agent_row(r["agent_id"]) if task is None else None
        with self.db.tx():
            if not self.db.x("UPDATE runs SET reply=? WHERE id=? AND reply=''", (text, run_id)).rowcount and r["status"] == "needs_you":
                raise Conflict("This question was already answered.")
            if agent:  # a turn's answer is the next turn in the agent's conversation
                run = self.agent_turn(agent, turn_trigger, text, chat_id=r["chat_id"], sender=a.who, parent=run_id)
            else:
                run = self.new_run(task, "reply", agent=r["agent"], model=r["model"], effort=r["effort"],
                                   parent=run_id, resume=r["session_id"], reply=text)
            self.log(a, "run.reply", f"run:{run['id']}", f"Answered run {r['number']} of “{r['task_title']}”",
                     kind="pingbuddy.run.replied", title=r["task_title"])
        self._pub({"type": "run.finished", "id": run_id})
        return run

    def continue_run(self, a: Actor, run_id: int, text: str = "") -> dict[str, Any]:
        """Reopen a finished run's conversation in a visible tmux session (contract 1.5)."""
        text = (text or "").strip()
        if len(text) > 20_000:
            raise Invalid("The message is too long (20,000 characters at most).")
        r = self.run_row(run_id)
        if r["status"] in ACTIVE or not r["session_id"]:
            raise Conflict("Only a finished run with a conversation can be continued.")
        if r["agent"] not in RESUMABLE:
            raise Invalid("This agent can't reopen a conversation")
        with self.db.tx():
            if r["task_id"] is not None:
                task = self.task_row(r["task_id"])
                run = self.new_run(task, "continue", agent=r["agent"], model=r["model"], effort=r["effort"],
                                   parent=run_id, resume=r["session_id"], mode="visible", text=text)
            else:
                run = self.agent_turn(self.agent_row(r["agent_id"]), "continue", text, parent=run_id,
                                      mode="visible", resume=r["session_id"])
            self.log(a, "run.continue", f"run:{run['id']}", f"Continued run {r['number']} of “{r['task_title']}”",
                     kind="pingbuddy.run.continued", title=r["task_title"])
        return run

    def _ask_stop(self, r: dict[str, Any]) -> None:
        if r["status"] == "queued":
            self.db.x("UPDATE runs SET status='cancelled', finished_at=?, change_logged=1 WHERE id=?",
                      (self.now(), r["id"]))
            self._pub({"type": "run.finished", "id": r["id"]})
        elif r["status"] in LIVE:
            self.db.x("UPDATE runs SET stop_requested=1 WHERE id=?", (r["id"],))
            self._pub({"type": "run.event", "id": r["id"]})

    def stop_run(self, a: Actor, run_id: int) -> dict[str, Any]:
        r = self.run_row(run_id)
        if r["status"] not in ACTIVE:
            raise Conflict("This run isn't going.")
        with self.db.tx():
            self._ask_stop(r)
            self.log(a, "run.stop", f"run:{run_id}", f"Stopped run {r['number']} of “{r['task_title']}”",
                     kind="pingbuddy.run.stopped", title=r["task_title"])
        return self.run(run_id)

    def webhook(self, task_id: int, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,))
        if not row or not row["event_hash"] or not secrets.compare_digest(row["event_hash"], token_hash(token)):
            raise NotFound("No such event link.")
        if not row["enabled"]:
            raise Conflict("This task is turned off.")
        self.hits.check(task_id)
        return self.due_run(row, "event", payload=payload)

    # ------------------------------------------------------------------------------------------ runners

    def seen(self, name: str, agents: list[str], slots: int, busy: int, version: str, workdir: str) -> None:
        old = self.db.one("SELECT last_seen FROM runners WHERE name=?", (name,))
        self.db.x(
            "INSERT INTO runners(name,agents,slots,busy,version,workdir,last_seen) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET agents=excluded.agents, slots=excluded.slots, busy=excluded.busy, "
            "version=excluded.version, workdir=excluded.workdir, last_seen=excluded.last_seen",
            (name, jdump(agents), slots, busy, version[:40], workdir[:300], self.now()),
        )
        if not old or self.now() - old["last_seen"] >= 90:
            self.bus.publish({"type": "runner.changed", "id": 0})

    def heartbeat(self, name: str, sessions: list[dict[str, Any]]) -> None:
        """The agent sessions in the runner's tmux panes, offered as ping targets (contract 1.5)."""
        clean = [{"target": x["target"][:200], "agent": x["agent"], "cwd": x["cwd"][:1000],
                  "sandboxed": bool(x["sandboxed"]), "since": (x.get("since") or "")[:40] or None}
                 for x in sessions if x["agent"] in AGENTS][:SESSIONS_MAX]
        old = self.db.one("SELECT sessions FROM runners WHERE name=?", (name.strip()[:80],))
        if not old:  # its first /runner/next makes the row
            return
        self.db.x("UPDATE runners SET sessions=?, last_seen=? WHERE name=?", (jdump(clean), self.now(), name.strip()[:80]))
        if jload(old["sessions"], []) != clean:
            self.bus.publish({"type": "runner.changed", "id": 0})

    def claim(self, name: str, agents: list[str], workdir: str = "") -> dict[str, Any] | None:
        agents = [x for x in agents if x in AGENTS]
        if not agents:
            return None
        now = self.now()
        with self.db.tx():
            cfg = self.config()
            if cfg["paused"]:
                return None
            if self.db.val("SELECT COUNT(*) FROM runs WHERE status IN ('taken','running')", (), 0) >= cfg["max_parallel"]:
                return None
            # An agent's runs (turns and tasks) go one at a time, on the agent's runner.
            r = self.db.one(
                "SELECT r.* FROM runs r LEFT JOIN tasks t ON t.id=r.task_id LEFT JOIN agents a ON a.id=r.agent_id "
                "WHERE r.status='queued' AND r.scheduled_for<=? "
                f"AND COALESCE(a.runner, t.runner) IN ('any', ?) AND r.agent IN ({','.join('?' * len(agents))}) "
                "AND (r.task_id IS NULL OR NOT EXISTS "
                "(SELECT 1 FROM runs o WHERE o.task_id=r.task_id AND o.status IN ('taken','running'))) "
                "AND (r.agent_id IS NULL OR NOT EXISTS "
                "(SELECT 1 FROM runs o WHERE o.agent_id=r.agent_id AND o.status IN ('taken','running'))) "
                "ORDER BY r.scheduled_for, r.id LIMIT 1",
                (now, name, *agents),
            )
            if not r:
                return None
            task = self.db.one("SELECT * FROM tasks WHERE id=?", (r["task_id"],)) if r["task_id"] else None
            agent = self.db.one("SELECT * FROM agents WHERE id=?", (r["agent_id"],)) if r["agent_id"] else None
            resume = r["resume"]
            undo = r["trigger"] == "undo"
            # A chat turn continues the agent's conversation; Continue reopens the run's own.
            if agent and task is None and not undo and r["trigger"] != "continue":
                resume = agent["session_id"]
                self.db.x("UPDATE runs SET resume=?, session_id=? WHERE id=?", (resume, resume, r["id"]))
            if agent and agent["skills_dirty"] and not undo:
                self.db.x("UPDATE agents SET skills_dirty=0 WHERE id=?", (agent["id"],))
            lease = secrets.token_urlsafe(24)
            prompt = self._prompt(r, task, workdir)
            self.db.x("UPDATE runs SET status='taken', runner=?, lease_hash=?, lease_until=?, prompt=? WHERE id=?",
                      (name, token_hash(lease), now + LEASE_S, prompt, r["id"]))
            if agent and not undo:  # this prompt carries the undos made so far
                self.db.x("UPDATE runs SET told=1 WHERE agent_id=? AND trigger='undo' AND status='done'", (agent["id"],))
        self.bus.publish({"type": "run.started", "id": r["id"]})
        out = {"run": self.run(r["id"]), "lease": lease, "task": None, "prompt": prompt, "resume": resume or None,
               "agent": None, "files": None}
        if agent:
            self.bus.publish({"type": "agent.changed", "id": agent["id"]})
            out["task"] = self.as_task(agent, self.task_out(task, for_runner=True) if task else None, undo)
            out["agent"] = self.agent_out(agent)
            out["files"] = None if undo else self.agent_files(agent, bool(agent["skills_dirty"]))
            if r["trigger"] == "mail":
                out["files"] |= self.mailbox.files(r)
            self.pingset.run_started(r["id"])
        else:
            out["task"] = self.task_out(task, for_runner=True)
        return out

    def leased(self, run_id: int, lease: str | None) -> dict[str, Any]:
        r = self.run_row(run_id)
        if r["status"] not in LIVE or not lease or not secrets.compare_digest(r["lease_hash"] or "", token_hash(lease)):
            raise Conflict("This lease isn't valid any more.")
        if r["lease_until"] < self.now():
            self.lose(r)
            raise Conflict("The lease ran out; the run was marked as failed.")
        return r

    def _running(self, r: dict[str, Any]) -> None:
        if r["status"] == "taken":
            self.db.x("UPDATE runs SET status='running', started_at=? WHERE id=? AND status='taken'",
                      (self.now(), r["id"]))
            self._pub({"type": "run.started", "id": r["id"]})

    def renew(self, run_id: int, lease: str | None) -> dict[str, Any]:
        r = self.leased(run_id, lease)
        until = self.now() + LEASE_S
        self.db.x("UPDATE runs SET lease_until=? WHERE id=?", (until, run_id))
        self._running(r)
        return {"stop": bool(r["stop_requested"]), "lease_until": iso(until)}

    def add_events(self, run_id: int, lease: str | None, events: list[dict[str, str]]) -> int:
        if len(events) > EVENTS_PER_CALL:
            raise TooLarge(f"Send at most {EVENTS_PER_CALL} events per call.")
        if any(e["kind"] not in KINDS for e in events):
            raise Invalid("Event kind must be one of " + ", ".join(KINDS) + ".")
        r = self.leased(run_id, lease)
        now = self.now()
        with self.db.tx():
            seq = self.db.val("SELECT event_count FROM runs WHERE id=?", (run_id,), 0)
            room = max(0, EVENTS_PER_RUN - seq)
            for e in events[:room]:
                seq += 1
                self.db.x("INSERT INTO events(run_id,seq,at,kind,text) VALUES(?,?,?,?,?)",
                          (run_id, seq, now, e["kind"], _cut(e["text"], EVENT_CAP)))
            self.db.x("UPDATE runs SET event_count=? WHERE id=?", (seq, run_id))
            self._running(r)
        if events[:room]:
            self.bus.publish({"type": "run.event", "id": run_id})
            if r["agent_id"]:
                tools = [e["text"] for e in events[:room] if e["kind"] == "tool"]
                if tools:
                    self.bus.publish({"type": "agent.changed", "id": r["agent_id"]})
                    self.pingset.run_event(run_id, tools[-1])
        return seq

    def finish(self, run_id: int, lease: str | None, body: dict[str, Any]) -> dict[str, Any]:
        if body["status"] not in FINISH:
            raise Invalid("status must be one of " + ", ".join(FINISH) + ".")
        r = self.leased(run_id, lease)
        if not self.complete(r, body["status"], body):
            raise Conflict("This lease isn't valid any more.")
        return self.run(run_id)

    # ------------------------------------------------------------------------------------------ finishing

    def complete(self, r: dict[str, Any], status: str, body: dict[str, Any]) -> bool:
        """Finish a taken or running run; False when it had already finished."""
        now = self.now()
        result, notify, question = (body.get("result") or "").strip(), None, ""
        if status == "needs_you":  # a visible or ping run whose CLI waits for an answer: its screen is the question
            question = (body.get("question") or "").strip() or "The agent is waiting for you."
        elif status == "done":
            result, notify, question = P.parse_result(result)
            if notify is None:
                status = "needs_you"
        started = r["started_at"] or r["created_at"]
        with self.db.tx():
            done = self.db.x(
                "UPDATE runs SET status=?, finished_at=?, started_at=COALESCE(started_at,?), exit_code=?, "
                "session_id=?, result=?, summary=?, notify=?, question=?, error=?, tokens_in=?, tokens_out=?, "
                "cost_usd=?, diffstat=?, duration_s=?, commit_sha=?, changed=?, lease_hash=NULL, lease_until=NULL, "
                "change_logged=1 WHERE id=? AND status IN ('taken','running')",
                (status, now, started, body.get("exit_code"), (body.get("session_id") or r["session_id"])[:200],
                 result, P.first_line(result), notify, _cut(question, 2000), _cut(body.get("error") or "", 8000),
                 body.get("tokens_in"), body.get("tokens_out"), body.get("cost_usd"),
                 _cut(body.get("diffstat") or "", 4096), round(max(0.0, now - started), 1),
                 (body.get("commit") or "")[:80], jdump([str(x)[:300] for x in (body.get("changed") or [])][:500]),
                 r["id"]),
            ).rowcount
            if not done:
                return False
            row = self.db.one(f"{RUNS} WHERE r.id=?", (r["id"],))
            said = changes.run_change(row, status)
            if said:
                kind, summary = said
                self.log(Actor(row["runner"] or "PingBuddy", "system"), kind.removeprefix("pingbuddy."),
                         f"run:{row['id']}", summary, kind=kind, title=row["task_title"], quiet=True)
            if row["agent_id"]:
                self.agent_finished(row, body)
            else:
                self.follow_up(row, body.get("retry_after_s"))
        self._pub({"type": "run.finished", "id": r["id"]})
        if r["task_id"] is not None:
            self._pub({"type": "task.changed", "id": r["task_id"]})
        if r["agent_id"]:
            self._pub({"type": "agent.changed", "id": r["agent_id"]})
        self.pings.run_finished(r["id"])
        return True

    def follow_up(self, r: dict[str, Any], retry_after_s: int | None) -> None:
        task = self.db.one("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (r["task_id"],))
        if not task or r["stop_requested"]:
            return
        same = dict(parent=r["id"], resume=r["resume"], reply=r["reply"], payload=jload(r["payload"]),
                    prompt_extra=r["prompt_extra"], agent=r["agent"], model=r["model"], effort=r["effort"])
        if r["status"] in ("failed", "timeout") and r["attempt"] <= task["retries"]:
            self.new_run(task, "retry", scheduled_for=self.now() + task["retry_delay_min"] * 60,
                         attempt=r["attempt"] + 1, **same)
        elif r["status"] == "limited":
            if task["fallback_agent"] and task["fallback_agent"] != r["agent"]:
                # The fallback can't continue another agent's session, and models are per agent.
                same.update(agent=task["fallback_agent"], model="", effort="", resume="")
                self.new_run(task, "fallback", attempt=r["attempt"], **same)
            else:
                wait = retry_after_s if retry_after_s and retry_after_s > 0 else LIMIT_RETRY_S
                self.new_run(task, "retry", scheduled_for=self.now() + wait, attempt=r["attempt"], **same)

    def lose(self, r: dict[str, Any]) -> None:
        """A run whose lease lapsed: failed with "runner lost", then the retry rule. A run the runner never
        acknowledged (still taken: no renew, no events) never started on any machine, e.g. a long-poll whose
        runner went away just as it was handed out, so it goes back in the queue (at most twice)."""
        if r["status"] == "taken" and UNACKED.get(r["id"], 0) < UNACKED_MAX:
            UNACKED[r["id"]] = UNACKED.get(r["id"], 0) + 1
            with self.db.tx():
                self.db.x("UPDATE runs SET status='queued', runner='', lease_hash=NULL, lease_until=NULL, "
                          "started_at=NULL WHERE id=? AND status='taken'", (r["id"],))
                if r.get("agent_id"):  # the claim cleared it; the next claim must send the skills list again
                    self.db.x("UPDATE agents SET skills_dirty=1 WHERE id=?", (r["agent_id"],))
            self.bus.publish({"type": "run.queued", "id": r["id"]})
            return
        self.complete(r, "failed", {"error": "runner lost"})

    def watchdog(self) -> int:
        lapsed = self.db.q("SELECT * FROM runs WHERE status IN ('taken','running') AND lease_until<?", (self.now(),))
        for r in lapsed:
            self.lose(r)
        return len(lapsed)

    def history_cleanup(self) -> int:
        cutoff = self.now() - self.settings.history_days * 86400
        return self.db.x(
            "DELETE FROM runs WHERE created_at<? AND status NOT IN ('queued','taken','running') AND id NOT IN "
            "(SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY COALESCE(task_id, -agent_id) ORDER BY id DESC) n "
            "FROM runs) "
            "WHERE n<=20)",
            (cutoff,),
        ).rowcount

    def clean_trash(self) -> int:
        cutoff = self.now() - TRASH_DAYS * 86400
        with self.db.tx():
            gone = self.db.q("SELECT id, title FROM tasks WHERE deleted_at IS NOT NULL AND deleted_at<?", (cutoff,))
            tasks = self.db.x("DELETE FROM tasks WHERE deleted_at IS NOT NULL AND deleted_at<?", (cutoff,)).rowcount
            for t in gone:
                self.log(SYSTEM, "task.purged", f"task:{t['id']}", f"Deleted “{t['title']}” for good",
                         kind="pingbuddy.task.purged", title=t["title"], quiet=True)
            agents = self.clean_agent_trash(cutoff)
        return tasks + agents

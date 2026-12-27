"""`changes`: what happened in PingBuddy, built on the activity table per docs/CHANGES.md.

Covers agents, tasks, runs, pings and settings. Finished and failed runs carry the task or agent name and never the
run's prompt, result, question, reply, input or error text. Deleted tasks and agents stay known for 30 days, then
expire. Pre-0.1.1 activity rows are described on read; pre-0.1.1 finished/failed runs and pings are backfilled once as
quiet rows so `/api/v1/activity` never changes.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Iterable

from . import timewords
from .db import Invalid

if TYPE_CHECKING:
    from .workspace import Workspace

APP = "pingbuddy"
KEPT_DAYS = 30
CHUNK = 300
FAIL_STATUSES = ("failed", "timeout", "limited")
DONE_STATUSES = ("done", "needs_you")
QUOTED = re.compile(r"“([^”]+)”")


def _marks(n: int) -> str:
    return ",".join("?" * n)


def within(ws: "Workspace", start: str | None, end: str | None, by: str | None,
           created: str, updated: str) -> tuple[list[str], list[float]]:
    """SQL range clauses for a list query; empty when no range parameter was passed."""
    if start is None and end is None and by is None:
        return [], []
    try:
        return timewords.within(start, end, by, ws.tz, created, updated, ws.now())
    except timewords.BadTime as e:
        raise Invalid(str(e)) from None


def run_change(r: dict[str, Any], status: str) -> tuple[str, str] | None:
    """(kind, summary) for a finished or failed run, or None when it is not a change. Never includes run text."""
    noun = "Run" if r.get("task_id") is not None else "Turn"
    num = r.get("number")
    label = f"{noun} #{num}" if num else noun
    if status == "done":
        return f"{APP}.run.finished", f"{label} finished"
    if status == "needs_you":
        return f"{APP}.run.finished", f"{label} finished, waiting for you"
    if status == "failed":
        return f"{APP}.run.failed", f"{label} failed"
    if status == "timeout":
        return f"{APP}.run.failed", f"{label} timed out"
    if status == "limited":
        return f"{APP}.run.failed", f"{label} hit a usage limit"
    return None


def ping_change(chat: str, mail: str, event: str) -> tuple[str, str]:
    """(kind, summary) for a ping row. Never includes message bodies or error text."""
    ev = event or "ping"
    if chat == "error" or mail == "error":
        return f"{APP}.ping.failed", f"Ping failed ({ev})"
    if chat == "held" or mail == "held":
        return f"{APP}.ping.held", f"Ping held ({ev})"
    return f"{APP}.ping.sent", f"Ping sent ({ev})"


def actor_type_for(via: str) -> str:
    if via in ("web", "phone"):
        return "me"
    if via in ("api", "mcp"):
        return "agent"
    return "app"


def actor_of(r: dict[str, Any]) -> dict[str, str]:
    via_raw = (r.get("via") or "").strip().lower()
    atype = r.get("actor_type") or actor_type_for(via_raw)
    via = "system" if atype == "app" or via_raw in ("system", "runner", "") else via_raw
    return {"type": atype, "name": r.get("who") or "", "via": via}


def wanted(kinds: str | Iterable[str] | None) -> list[str]:
    if not kinds:
        return []
    raw = kinds.split(",") if isinstance(kinds, str) else [x for k in kinds for x in str(k).split(",")]
    clean = [k.strip().lower().removeprefix(APP + ".") for k in raw if k and k.strip()]
    return [f"{APP}.{k}" for k in clean if k != APP]


def _quoted(text: str) -> str:
    m = QUOTED.search(text or "")
    return m.group(1) if m else ""


def _parse_ref(target: str) -> tuple[str, int | None]:
    kind, _, raw = (target or "").partition(":")
    return kind, int(raw) if raw.isdigit() else None


def _title_for(target: str, summary: str, tasks: dict[int, dict[str, Any]],
               agents: dict[int, dict[str, Any]], runs: dict[int, dict[str, Any]],
               pings: dict[int, dict[str, Any]]) -> str:
    if target == "settings":
        return "Settings"
    obj_kind, oid = _parse_ref(target)
    if oid is not None:
        if obj_kind == "task" and oid in tasks:
            return tasks[oid]["title"]
        if obj_kind == "agent" and oid in agents:
            return agents[oid]["name"]
        if obj_kind == "run" and oid in runs:
            return runs[oid]["task_title"]
        if obj_kind == "ping" and oid in pings:
            return pings[oid]["title"]
    return _quoted(summary)


def derive(r: dict[str, Any], tasks: dict[int, dict[str, Any]], agents: dict[int, dict[str, Any]],
           runs: dict[int, dict[str, Any]], pings: dict[int, dict[str, Any]]) -> tuple[str, str, str, str]:
    """Return (kind, object, title, summary) for a pre-0.1.1 activity row (where `kind` is NULL)."""
    action = r.get("action") or ""
    target = r.get("target") or ""
    summary = r.get("summary") or ""
    title = _title_for(target, summary, tasks, agents, runs, pings)

    if action == "task.create":
        return f"{APP}.task.created", target, title, "Created"
    if action == "task.update":
        return f"{APP}.task.updated", target, title, summary[:200]
    if action == "task.delete":
        return f"{APP}.task.deleted", target, title, "Moved to the trash"
    if action == "task.restore":
        return f"{APP}.task.restored", target, title, "Restored from the trash"
    if action == "task.pause":
        return f"{APP}.task.paused", target, title, "Paused"
    if action == "task.resume":
        return f"{APP}.task.resumed", target, title, "Resumed"
    if action == "task.event_token":
        return f"{APP}.task.updated", target, title, "Updated event link"

    if action == "agent.create":
        return f"{APP}.agent.created", target, title, "Created"
    if action == "agent.update":
        return f"{APP}.agent.updated", target, title, summary[:200]
    if action == "agent.delete":
        return f"{APP}.agent.deleted", target, title, "Moved to the trash"
    if action == "agent.restore":
        return f"{APP}.agent.restored", target, title, "Restored from the trash"
    if action == "agent.new_session":
        return f"{APP}.agent.updated", target, title, "Started a new conversation"
    if action == "agent.message":
        return f"{APP}.agent.messaged", target, title, "Sent a message"
    if action == "agent.undo":
        return f"{APP}.agent.undone", target, title, "Requested undo"

    if action == "run.manual":
        return f"{APP}.run.started", target, title, "Started run now"
    if action == "run.retry":
        return f"{APP}.run.retried", target, title, "Retried run"
    if action == "run.reply":
        return f"{APP}.run.replied", target, title, "Answered run"
    if action == "run.continue":
        return f"{APP}.run.continued", target, title, "Continued run"
    if action == "run.stop":
        return f"{APP}.run.stopped", target, title, "Stopped run"

    if action == "settings.update":
        return f"{APP}.settings.updated", "settings", "Settings", summary[:200]
    if action == "mail.failed":
        return "", target, title, ""

    if action == "undo":
        orig = summary.removeprefix("Undid: ")
        if target == "settings":
            return f"{APP}.settings.updated", "settings", "Settings", summary[:200]
        obj_kind, _ = _parse_ref(target)
        unit = obj_kind if obj_kind in ("task", "agent") else "task"
        if orig.startswith("Created"):
            return f"{APP}.{unit}.deleted", target, title, summary[:200]
        if orig.startswith("Moved"):
            return f"{APP}.{unit}.restored", target, title, summary[:200]
        if orig.startswith("Restored"):
            return f"{APP}.{unit}.deleted", target, title, summary[:200]
        if orig.startswith("Paused"):
            return f"{APP}.{unit}.resumed", target, title, summary[:200]
        if orig.startswith("Resumed"):
            return f"{APP}.{unit}.paused", target, title, summary[:200]
        return f"{APP}.{unit}.updated", target, title, summary[:200]

    return f"{APP}.{action}" if action else "", target, title, summary[:200]


class Changes:
    def __init__(self, ws: "Workspace") -> None:
        self.ws = ws
        self.db = ws.db

    def backfill(self) -> None:
        """Log finished/failed runs and pings written before 0.1.1 (or during a rollback) as quiet rows."""
        with self.db.tx():
            runs = self.db.q(
                "SELECT r.id, r.task_id, r.agent_id, r.number, r.status, r.finished_at, r.runner, "
                "COALESCE(t.title, a.name, '') AS task_title "
                "FROM runs r LEFT JOIN tasks t ON t.id=r.task_id LEFT JOIN agents a ON a.id=r.agent_id "
                "WHERE r.finished_at IS NOT NULL AND r.change_logged IS NULL ORDER BY r.finished_at, r.id"
            )
            for r in runs:
                said = run_change(r, r["status"])
                if said:
                    kind, summary = said
                    self.db.x(
                        "INSERT INTO activity(at,who,via,action,target,summary,undo,kind,title,quiet,actor_type) "
                        "VALUES(?,?,?,?,?,?,NULL,?,?,1,'app')",
                        (r["finished_at"], (r["runner"] or "PingBuddy")[:80], "system",
                         kind.removeprefix(APP + "."), f"run:{r['id']}", summary[:300], kind, r["task_title"]),
                    )
                self.db.x("UPDATE runs SET change_logged=1 WHERE id=?", (r["id"],))

            pings = self.db.q(
                "SELECT p.id, p.at, p.event, p.chat, p.mail, t.title AS task_title, a.name AS agent_name "
                "FROM pings p LEFT JOIN tasks t ON t.id=p.task_id LEFT JOIN agents a ON a.id=p.agent_id "
                "WHERE p.change_logged IS NULL ORDER BY p.at, p.id"
            )
            for p in pings:
                kind, summary = ping_change(p["chat"], p["mail"], p["event"])
                title = (p["task_title"] or p["agent_name"]
                         or {"digest": "Digest", "held": "Held results"}.get(p["event"], ""))
                self.db.x(
                    "INSERT INTO activity(at,who,via,action,target,summary,undo,kind,title,quiet,actor_type) "
                    "VALUES(?,?,?,?,?,?,NULL,?,?,1,'app')",
                    (p["at"], "PingBuddy", "system", kind.removeprefix(APP + "."), f"ping:{p['id']}",
                     summary[:300], kind, title),
                )
                self.db.x("UPDATE pings SET change_logged=1 WHERE id=?", (p["id"],))

    def list(self, start: str | None = None, end: str | None = None,
             kinds: str | Iterable[str] | None = None, actor: str | None = None,
             limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        now = self.ws.now()
        try:
            a, b = timewords.span(start, end, self.ws.tz, now)
        except timewords.BadTime as e:
            raise Invalid(str(e)) from None

        where: list[str] = ["COALESCE(kind, '-') != ''"]
        args: list[Any] = []
        if a is not None:
            where.append("at>=?")
            args.append(a)
        if b is not None:
            where.append("at<?")
            args.append(b)

        cur_at: float | None = None
        cur_id: int | None = None
        if cursor is not None and str(cursor).strip() != "":
            s = str(cursor).strip()
            if not s.isdigit():
                raise Invalid("That cursor isn't one of ours. Start from the first page.")
            cid = int(s)
            row = self.db.one("SELECT at, id FROM activity WHERE id=?", (cid,))
            if row:
                cur_at, cur_id = row["at"], row["id"]
            else:
                cur_id = cid

        limit = max(1, min(200, int(limit)))
        names = wanted(kinds)
        who_filter = (actor or "").strip().lower()
        cutoff = now - KEPT_DAYS * 86400

        found: list[dict[str, Any]] = []
        while len(found) <= limit:
            page_where = list(where)
            page_args = list(args)
            if cur_at is not None and cur_id is not None:
                page_where.append("(at<? OR (at=? AND id<?))")
                page_args.extend([cur_at, cur_at, cur_id])
            elif cur_id is not None:
                page_where.append("id<?")
                page_args.append(cur_id)
            rows = self.db.q(
                f"SELECT * FROM activity WHERE {' AND '.join(page_where)} ORDER BY at DESC, id DESC LIMIT ?",
                (*page_args, CHUNK),
            )
            if not rows:
                break
            for item in self._format_batch(rows, cutoff):
                if names and not any(item["kind"] == k or item["kind"].startswith(k + ".") for k in names):
                    continue
                if who_filter and who_filter not in (item["actor"]["type"], item["actor"]["name"].lower()):
                    continue
                found.append(item)
                if len(found) > limit:
                    break
            if len(rows) < CHUNK:
                break
            cur_at, cur_id = rows[-1]["at"], rows[-1]["id"]

        page = found[:limit]
        return {"changes": page, "next_cursor": str(page[-1]["id"]) if len(found) > limit else None}

    def _format_batch(self, rows: list[dict[str, Any]], cutoff: float) -> list[dict[str, Any]]:
        task_ids: set[int] = set()
        agent_ids: set[int] = set()
        run_ids: set[int] = set()
        ping_ids: set[int] = set()
        for r in rows:
            okind, oid = _parse_ref(r.get("target") or "")
            if oid is None:
                continue
            if okind == "task":
                task_ids.add(oid)
            elif okind == "agent":
                agent_ids.add(oid)
            elif okind == "run":
                run_ids.add(oid)
            elif okind == "ping":
                ping_ids.add(oid)

        runs_map: dict[int, dict[str, Any]] = {}
        if run_ids:
            for x in self.db.q(
                f"SELECT r.id, r.task_id, r.agent_id, COALESCE(t.title, a.name, '') AS task_title "
                f"FROM runs r LEFT JOIN tasks t ON t.id=r.task_id LEFT JOIN agents a ON a.id=r.agent_id "
                f"WHERE r.id IN ({_marks(len(run_ids))})",
                list(run_ids),
            ):
                runs_map[x["id"]] = x
                if x["task_id"] is not None:
                    task_ids.add(x["task_id"])
                if x["agent_id"] is not None:
                    agent_ids.add(x["agent_id"])

        pings_map: dict[int, dict[str, Any]] = {}
        if ping_ids:
            for x in self.db.q(
                f"SELECT p.id, p.task_id, p.agent_id, p.event, t.title AS task_title, a.name AS agent_name "
                f"FROM pings p LEFT JOIN tasks t ON t.id=p.task_id LEFT JOIN agents a ON a.id=p.agent_id "
                f"WHERE p.id IN ({_marks(len(ping_ids))})",
                list(ping_ids),
            ):
                x["title"] = (x["task_title"] or x["agent_name"]
                              or {"digest": "Digest", "held": "Held results"}.get(x["event"], ""))
                pings_map[x["id"]] = x
                if x["task_id"] is not None:
                    task_ids.add(x["task_id"])
                if x["agent_id"] is not None:
                    agent_ids.add(x["agent_id"])

        tasks_map = {
            x["id"]: x for x in (self.db.q(
                f"SELECT id, title, deleted_at FROM tasks WHERE id IN ({_marks(len(task_ids))})",
                list(task_ids),
            ) if task_ids else [])
        }
        agents_map = {
            x["id"]: x for x in (self.db.q(
                f"SELECT id, name, deleted_at FROM agents WHERE id IN ({_marks(len(agent_ids))})",
                list(agent_ids),
            ) if agent_ids else [])
        }

        out: list[dict[str, Any]] = []
        for r in rows:
            if r.get("kind") is not None:
                kind = r["kind"]
                if not kind:
                    continue
                obj = r.get("target") or ""
                title = r["title"] if r.get("title") is not None else _title_for(
                    obj, r.get("summary") or "", tasks_map, agents_map, runs_map, pings_map
                )
                summary = (r.get("summary") or "")[:200]
            else:
                kind, obj, title, summary = derive(r, tasks_map, agents_map, runs_map, pings_map)
                if not kind:
                    continue

            if self._expired(r, kind, obj, tasks_map, agents_map, runs_map, pings_map, cutoff):
                continue

            quiet = bool(r.get("quiet"))
            out.append({
                "id": r["id"],
                "at": timewords.iso(r["at"], self.ws.tz),
                "kind": kind,
                "object": obj,
                "title": title,
                "actor": actor_of(r),
                "summary": summary,
                "can_undo": bool(r["undo"]) and not r["undone"] and not quiet,
                "undone": bool(r["undone"]) and not quiet,
            })
        return out

    @staticmethod
    def _expired(r: dict[str, Any], kind: str, obj: str, tasks: dict[int, dict[str, Any]],
                 agents: dict[int, dict[str, Any]], runs: dict[int, dict[str, Any]],
                 pings: dict[int, dict[str, Any]], cutoff: float) -> bool:
        okind, oid = _parse_ref(obj)
        if oid is not None:
            if okind == "task":
                t = tasks.get(oid)
                if t is None:
                    return r["at"] < cutoff
                if t["deleted_at"] is not None and t["deleted_at"] < cutoff:
                    return True
            elif okind == "agent":
                a = agents.get(oid)
                if a is None:
                    return r["at"] < cutoff
                if a["deleted_at"] is not None and a["deleted_at"] < cutoff:
                    return True
            elif okind == "run":
                run = runs.get(oid)
                if run is None:
                    return r["at"] < cutoff
                t = tasks.get(run["task_id"]) if run["task_id"] is not None else None
                a = agents.get(run["agent_id"]) if run["agent_id"] is not None else None
                if t and t["deleted_at"] is not None and t["deleted_at"] < cutoff and r["at"] < cutoff:
                    return True
                if a and a["deleted_at"] is not None and a["deleted_at"] < cutoff and r["at"] < cutoff:
                    return True
            elif okind == "ping":
                p = pings.get(oid)
                if p is None:
                    return r["at"] < cutoff
        if kind.endswith((".deleted", ".purged")) and r["at"] < cutoff:
            return True
        return False

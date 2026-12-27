"""Tasks, the trash, settings and the activity log with undo."""

from __future__ import annotations

import copy
import hashlib
import re
import secrets
from typing import Any

from . import changes
from . import pingrules
from . import schedule as sched
from . import tasteful
from .db import Actor, Conflict, Invalid, NotFound, iso, jdump, jload

AGENTS = ("claude", "codex", "agy", "opencode", "gemini")
MODES = ("fresh", "visible", "ping")
CHOICES = {
    "overlap": ("skip", "queue", "stop"),
    "missed": ("once", "skip"),
    "notify": ("never", "failure", "result", "changed"),
    "mail_priority": ("low", "normal", "high"),
}
RANGES = {"time_limit_min": (1, 240), "retries": (0, 3), "retry_delay_min": (0, 1440), "max_runs_per_day": (0, 1000)}
DEFAULTS: dict[str, Any] = {
    "agent": "claude", "model": "", "effort": "", "fallback_agent": "", "folder": "", "runner": "any",
    "mode": "fresh", "schedule": {"kind": "manual"}, "enabled": True, "tools": None, "time_limit_min": 30,
    "overlap": "skip", "missed": "once", "retries": 0, "retry_delay_min": 10, "max_runs_per_day": 0,
    "notify": "failure", "mail_priority": "normal", "ping_target": "",
}
TRASH_DAYS = 30
EVENT_PREFIX = "pbe_"
BASE_SETTINGS = {"paused": False, "max_parallel": 2,
                 "mail": {"enabled": False, "url": "", "key": None, "ok": None, "error": ""},
                 "pingset": {"url": ""},
                 "tasteful": {"url": "", "key": None, "ok": None, "error": ""}}
LINKS = ("mail", "pingset", "tasteful")
URL = re.compile(r"^https?://[^\s/]+")
TOOL_NAME = re.compile(r"^[\w.-]{1,64}$")
PING_TARGET = re.compile(r"^[\w.:@%+-]{1,200}$")
NO_TARGET = "Pick the tmux session to type into (ping_target)."


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class Tasks:
    # ------------------------------------------------------------------------------------------ activity

    def log(self, a: Actor, action: str, target: str, summary: str, undo: dict | None = None, *,
            kind: str | None = None, title: str | None = None, quiet: bool = False) -> int:
        atype = changes.actor_type_for(a.via)
        return self.db.x(
            "INSERT INTO activity(at,who,via,action,target,summary,undo,kind,title,quiet,actor_type) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (self.now(), a.who[:80], a.via, action, target, summary[:300], jdump(undo) if undo else None,
             kind, title, 1 if quiet else None, atype),
        ).lastrowid

    def activity(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.q(
            "SELECT * FROM activity WHERE COALESCE(quiet, 0)=0 ORDER BY id DESC LIMIT ?",
            (max(1, min(200, limit)),),
        )
        return [
            {"id": r["id"], "at": iso(r["at"]), "who": r["who"], "via": r["via"], "action": r["action"],
             "target": r["target"], "summary": r["summary"], "can_undo": bool(r["undo"]) and not r["undone"],
             "undone": bool(r["undone"])}
            for r in rows
        ]

    def undo(self, a: Actor, activity_id: int) -> None:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (activity_id,))
        if not r:
            raise NotFound("No such change.")
        if r["undone"]:
            raise Conflict("That change was already undone.")
        u = jload(r["undo"])
        if not u:
            raise Invalid("That change can't be undone.")
        with self.db.tx():
            if u["op"] == "settings":
                self.save_config(u["old"])
                undo_kind, undo_title = "pingbuddy.settings.updated", "Settings"
            elif u["op"].startswith("agent."):
                self.undo_agent(u)
                ag = self.db.one("SELECT name FROM agents WHERE id=?", (u["agent"],))
                undo_title = ag["name"] if ag else (r.get("title") or "")
                undo_kind = {
                    "agent.trash": "pingbuddy.agent.deleted",
                    "agent.restore": "pingbuddy.agent.restored",
                }.get(u["op"], "pingbuddy.agent.updated")
            else:
                t = self.db.one("SELECT * FROM tasks WHERE id=?", (u["task"],))
                if not t:
                    raise Conflict("That task is gone for good.")
                if u["op"] == "trash":
                    self._trash(t)
                    undo_kind, undo_title = "pingbuddy.task.deleted", t["title"]
                elif u["op"] == "restore":
                    self.db.x("UPDATE tasks SET deleted_at=NULL, updated_at=? WHERE id=?", (self.now(), t["id"]))
                    undo_kind, undo_title = "pingbuddy.task.restored", t["title"]
                elif u["op"] == "set":
                    self._write(t["id"], self._columns(u["fields"]))
                    undo_title = u["fields"].get("title", t["title"])
                    undo_kind = {
                        "task.pause": "pingbuddy.task.resumed",
                        "task.resume": "pingbuddy.task.paused",
                    }.get(r["action"], "pingbuddy.task.updated")
                else:
                    undo_kind, undo_title = "pingbuddy.task.updated", t["title"]
                self._replan(t["id"])
            self.db.x("UPDATE activity SET undone=1 WHERE id=?", (activity_id,))
            self.log(a, "undo", r["target"], "Undid: " + r["summary"], kind=undo_kind, title=undo_title)
        self.bus.publish({"type": "activity.undo", "id": activity_id})
        if u["op"] == "settings":
            self.bus.publish({"type": "settings.changed", "id": 0})
            self.pingset.sync()
            self.mailbox.sync()
        elif u["op"].startswith("agent."):
            self._changed_agent(u["agent"])
        else:
            self.bus.publish({"type": "task.changed", "id": u["task"]})

    # ------------------------------------------------------------------------------------------ settings

    def config(self) -> dict[str, Any]:
        stored = self.db.meta("settings") or {}
        out = copy.deepcopy(BASE_SETTINGS)
        out.update({k: v for k, v in stored.items() if k not in LINKS})
        for k in LINKS:
            out[k].update(stored.get(k) or {})
        out["pings"] = pingrules.merged(stored.get("pings"))
        return out

    def save_config(self, cfg: dict[str, Any]) -> None:
        self.db.set_meta("settings", cfg)

    def settings_out(self) -> dict[str, Any]:
        c = self.config()
        key = self.vault.open(c["mail"]["key"])
        return {
            "paused": bool(c["paused"]), "max_parallel": int(c["max_parallel"]), "tz": self.settings.tz,
            "mail": {"enabled": bool(c["mail"]["enabled"]), "url": c["mail"]["url"], "key_last4": key[-4:],
                     "ok": c["mail"]["ok"], "error": c["mail"]["error"]},
            "pingset": {"url": c["pingset"]["url"]},
            "tasteful": {"url": c["tasteful"]["url"], "key_last4": self.vault.open(c["tasteful"]["key"])[-4:],
                         "ok": c["tasteful"]["ok"], "error": c["tasteful"]["error"]},
            "pings": c["pings"],
        }

    def tasteful_target(self) -> tuple[str, str] | None:
        t = self.config()["tasteful"]
        key = self.vault.open(t["key"])
        return (t["url"], key) if t["url"] and key else None

    @staticmethod
    def _url(raw: str, what: str) -> str:
        url = raw.strip().rstrip("/")
        if url and not URL.match(url):
            raise Invalid(f"The {what} URL must start with http:// or https://.")
        return url

    def patch_settings(self, a: Actor, body: dict[str, Any]) -> dict[str, Any]:
        old = self.config()
        new = copy.deepcopy(old)
        said = []
        if body.get("paused") is not None:
            new["paused"] = bool(body["paused"])
            if new["paused"] != old["paused"]:
                said.append("paused all runs" if new["paused"] else "resumed all runs")
        if body.get("max_parallel") is not None:
            n = body["max_parallel"]
            if not 1 <= n <= 8:
                raise Invalid("max_parallel must be from 1 to 8.")
            new["max_parallel"] = n
            if n != old["max_parallel"]:
                said.append(f"set max parallel runs to {n}")
        mail = body.get("mail")
        if mail is not None:
            m = new["mail"]
            if mail.get("url") is not None:
                m["url"] = self._url(mail["url"], "mail server")
            if mail.get("key") is not None:
                m["key"] = self.vault.lock(mail["key"].strip())
            if mail.get("enabled") is not None:
                m["enabled"] = bool(mail["enabled"])
            m["ok"], m["error"] = self.mail.health(m["url"]) if m["url"] else (None, "")
            said.append("changed the mail link")
            if m["url"] != old["mail"]["url"]:  # another Ping Mail: its mail ids start over
                self.db.x("UPDATE agents SET mail_cursor=NULL, mailbox_ok=NULL, mailbox_error=''")
        if (body.get("pingset") or {}).get("url") is not None:
            new["pingset"]["url"] = self._url(body["pingset"]["url"], "Pingset")
            if new["pingset"] != old["pingset"]:
                said.append("changed the Pingset URL")
        tf = body.get("tasteful")
        if tf is not None:
            t = new["tasteful"]
            if tf.get("url") is not None:
                t["url"] = self._url(tf["url"], "Tasteful")
            if tf.get("key") is not None:
                t["key"] = self.vault.lock(tf["key"].strip())
            key = self.vault.open(t["key"])
            t["ok"], t["error"] = tasteful.check(t["url"], key) if t["url"] and key else (None, "")
            said.append("changed the Tasteful link")
        if body.get("pings") is not None:
            new["pings"], parts = pingrules.patch(old["pings"], body["pings"])
            said += [f"changed {p}" for p in parts]
        if new != old:
            with self.db.tx():
                self.save_config(new)
                if said:
                    summary = "; ".join(said)
                    self.log(a, "settings.update", "settings", summary[0].upper() + summary[1:],
                             {"op": "settings", "old": old}, kind="pingbuddy.settings.updated", title="Settings")
            self.bus.publish({"type": "settings.changed", "id": 0})
            self.pingset.sync()
            self.mailbox.sync()
        return self.settings_out()

    def paused_all(self) -> bool:
        return bool(self.config()["paused"])

    # ------------------------------------------------------------------------------------------ tasks

    def _clean(self, data: dict[str, Any], creating: bool) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if creating:
            for need in ("title", "prompt"):
                if not (data.get(need) or "").strip():
                    raise Invalid(f"Give the task a {need}.")
        for k, v in data.items():
            if v is None and k not in ("tools", "agent_id"):
                continue
            if k == "agent_id":
                v = None if v is None else self.agent_row(v)["id"]
            elif k == "title":
                v = " ".join(v.split())
                if not 1 <= len(v) <= 200:
                    raise Invalid("The title must be 1 to 200 characters.")
            elif k == "prompt":
                v = v.strip()
                if not v or len(v) > 100_000:
                    raise Invalid("The prompt must be 1 to 100,000 characters.")
            elif k in ("agent", "fallback_agent"):
                if v not in AGENTS and not (k == "fallback_agent" and v == ""):
                    raise Invalid(f"{k} must be one of {', '.join(AGENTS)}.")
            elif k in ("model", "effort"):
                v = v.strip()
                if len(v) > 100 or any(c.isspace() for c in v):
                    raise Invalid(f"{k} must be a single word of at most 100 characters.")
            elif k == "folder":
                v = v.strip()
                if len(v) > 1000 or "\x00" in v:
                    raise Invalid("That folder path isn't usable.")
            elif k == "runner":
                v = v.strip() or "any"
                if len(v) > 80:
                    raise Invalid("The runner name is too long.")
            elif k == "mode":
                if v not in MODES:
                    raise Invalid("mode must be fresh, visible or ping.")
            elif k == "ping_target":
                v = v.strip()
                if v and not PING_TARGET.match(v):
                    raise Invalid("ping_target must be a tmux session name or session:window.pane.")
            elif k == "schedule":
                v = sched.normalize(v)
            elif k == "tools":
                if v is not None:
                    if len(v) > 30 or not all(TOOL_NAME.match(x) for x in v):
                        raise Invalid("tools must be MCP server names (letters, digits, . _ -), at most 30.")
                    v = list(dict.fromkeys(v))
            elif k in CHOICES:
                if v not in CHOICES[k]:
                    raise Invalid(f"{k} must be one of {', '.join(CHOICES[k])}.")
            elif k in RANGES:
                lo, hi = RANGES[k]
                if not lo <= v <= hi:
                    raise Invalid(f"{k} must be from {lo} to {hi}.")
            elif k == "enabled":
                v = bool(v)
            else:
                continue
            out[k] = v
        return out

    @staticmethod
    def _columns(fields: dict[str, Any]) -> dict[str, Any]:
        cols = dict(fields)
        if "schedule" in cols:
            cols["schedule"] = jdump(cols["schedule"])
        if "tools" in cols:
            cols["tools"] = None if cols["tools"] is None else jdump(cols["tools"])
        for b in ("enabled", "paused"):
            if b in cols:
                cols[b] = int(bool(cols[b]))
        return cols

    @staticmethod
    def _fields(row: dict[str, Any], names: list[str]) -> dict[str, Any]:
        out = {}
        for k in names:
            v = row[k]
            if k == "schedule":
                v = jload(v)
            elif k == "tools":
                v = jload(v)
            elif k in ("enabled", "paused"):
                v = bool(v)
            out[k] = v
        return out

    def _write(self, task_id: int, cols: dict[str, Any]) -> None:
        if cols:
            sets = ", ".join(f"{k}=?" for k in cols)
            self.db.x(f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?", (*cols.values(), self.now(), task_id))

    def plan(self, row: dict[str, Any], after: float | None = None) -> float | None:
        if row["deleted_at"] or not row["enabled"] or row["paused"]:
            return None
        return sched.next_after(jload(row["schedule"]), self.now() if after is None else after, self.tz)

    def _replan(self, task_id: int) -> None:
        row = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        self.db.x("UPDATE tasks SET next_run_at=? WHERE id=?", (self.plan(row), task_id))

    def task_row(self, ref: Any, deleted: bool | None = False) -> dict[str, Any]:
        """A task by id or by title (exact, then a unique substring; case-insensitive)."""
        cond = "" if deleted is None else (" AND deleted_at IS NOT NULL" if deleted else " AND deleted_at IS NULL")
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            row = self.db.one("SELECT * FROM tasks WHERE id=?" + cond, (int(ref),))
            if row:
                return row
            raise NotFound("No such task.")
        words = str(ref or "").strip().lower()
        if not words:
            raise Invalid("Name the task by id or title.")
        rows = self.db.q("SELECT * FROM tasks WHERE 1=1" + cond)
        exact = [r for r in rows if r["title"].lower() == words]
        hits = exact or [r for r in rows if words in r["title"].lower()]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise NotFound(f"No task matches “{ref}”.")
        raise Invalid(f"Several tasks match “{ref}”: " + ", ".join(r["title"] for r in hits[:5]) + ".")

    def task_out(self, r: dict[str, Any], for_runner: bool = False) -> dict[str, Any]:
        s = jload(r["schedule"])
        last = self.db.one(
            "SELECT id,number,status,finished_at,summary FROM runs WHERE task_id=? "
            "AND status NOT IN ('skipped','cancelled') ORDER BY id DESC LIMIT 1",
            (r["id"],),
        )
        token = None if for_runner else self.vault.open(r["event_sealed"])
        return {
            "id": r["id"], "title": r["title"], "prompt": r["prompt"], "agent": r["agent"], "model": r["model"],
            "effort": r["effort"], "fallback_agent": r["fallback_agent"], "folder": r["folder"],
            "runner": r["runner"], "mode": r["mode"], "schedule": s,
            "schedule_text": sched.text(s, self.tz, self.now()), "enabled": bool(r["enabled"]),
            "paused": bool(r["paused"]), "tools": jload(r["tools"]), "time_limit_min": r["time_limit_min"],
            "overlap": r["overlap"], "missed": r["missed"], "retries": r["retries"],
            "retry_delay_min": r["retry_delay_min"], "max_runs_per_day": r["max_runs_per_day"],
            "notify": r["notify"], "mail_priority": r["mail_priority"], "ping_target": r["ping_target"],
            "event_url": f"/api/v1/events/{r['id']}/{token}" if token else None,
            "next_run_at": iso(r["next_run_at"]),
            "last_run": None if not last else {
                "id": last["id"], "number": last["number"], "status": last["status"],
                "finished_at": iso(last["finished_at"]), "summary": last["summary"]},
            "run_count": r["run_count"], "created_at": iso(r["created_at"]), "updated_at": iso(r["updated_at"]),
            "deleted_at": iso(r["deleted_at"]), "agent_id": r["agent_id"],
        }

    def task(self, ref: Any, deleted: bool | None = False) -> dict[str, Any]:
        return self.task_out(self.task_row(ref, deleted))

    def tasks(self, q: str = "", deleted: bool = False, start: str | None = None, end: str | None = None,
              by: str | None = None) -> list[dict[str, Any]]:
        extra, eargs = changes.within(self, start, end, by, "created_at", "updated_at")
        like = f"%{q.strip().lower()}%"
        cond = (" AND " + " AND ".join(extra)) if extra else ""
        rows = self.db.q(
            "SELECT * FROM tasks WHERE (deleted_at IS NOT NULL)=? AND (?='%%' OR lower(title) LIKE ? OR lower(prompt) LIKE ?)"
            + cond + (" ORDER BY deleted_at DESC" if deleted else " ORDER BY id"),
            (int(deleted), like, like, like, *eargs),
        )
        return [self.task_out(r) for r in rows]

    def create_task(self, a: Actor, data: dict[str, Any]) -> dict[str, Any]:
        fields = DEFAULTS | self._clean(data, creating=True)
        if fields["mode"] == "ping" and not fields["ping_target"]:
            raise Invalid(NO_TARGET)
        cols = self._columns(fields)
        t = self.now()
        with self.db.tx():
            tid = self.db.x(
                f"INSERT INTO tasks({','.join(cols)},paused,created_at,updated_at) VALUES({','.join('?' * len(cols))},0,?,?)",
                (*cols.values(), t, t),
            ).lastrowid
            self._replan(tid)
            self.log(a, "task.create", f"task:{tid}", f"Created “{fields['title']}”", {"op": "trash", "task": tid},
                     kind="pingbuddy.task.created", title=fields["title"])
        self._pub({"type": "task.changed", "id": tid})
        return self.task(tid)

    def update_task(self, a: Actor, ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        row = self.task_row(ref)
        fields = self._clean(data, creating=False)
        old = self._fields(row, list(fields))
        changed = {k: v for k, v in fields.items() if old[k] != v}
        after = self._fields(row, ["mode", "ping_target"]) | changed
        if changed and after["mode"] == "ping" and not after["ping_target"]:
            raise Invalid(NO_TARGET)
        if changed:
            with self.db.tx():
                self._write(row["id"], self._columns(changed))
                self._replan(row["id"])
                self.log(a, "task.update", f"task:{row['id']}", f"Changed {', '.join(changed)} of “{row['title']}”",
                         {"op": "set", "task": row["id"], "fields": {k: old[k] for k in changed}},
                         kind="pingbuddy.task.updated", title=changed.get("title", row["title"]))
            self._pub({"type": "task.changed", "id": row["id"]})
        return self.task(row["id"])

    def _trash(self, row: dict[str, Any]) -> None:
        t = self.now()
        self.db.x("UPDATE tasks SET deleted_at=?, next_run_at=NULL, updated_at=? WHERE id=?", (t, t, row["id"]))
        for r in self.db.q("SELECT id FROM runs WHERE task_id=? AND status='queued'", (row["id"],)):
            self.db.x("UPDATE runs SET status='cancelled', finished_at=?, change_logged=1 WHERE id=?", (t, r["id"]))
            self._pub({"type": "run.finished", "id": r["id"]})

    def delete_task(self, a: Actor, ref: Any) -> None:
        row = self.task_row(ref)
        with self.db.tx():
            self._trash(row)
            self.log(a, "task.delete", f"task:{row['id']}", f"Moved “{row['title']}” to the trash",
                     {"op": "restore", "task": row["id"]}, kind="pingbuddy.task.deleted", title=row["title"])
        self._pub({"type": "task.deleted", "id": row["id"]})

    def restore_task(self, a: Actor, ref: Any) -> dict[str, Any]:
        row = self.task_row(ref, deleted=True)
        with self.db.tx():
            self.db.x("UPDATE tasks SET deleted_at=NULL, updated_at=? WHERE id=?", (self.now(), row["id"]))
            self._replan(row["id"])
            self.log(a, "task.restore", f"task:{row['id']}", f"Restored “{row['title']}” from the trash",
                     {"op": "trash", "task": row["id"]}, kind="pingbuddy.task.restored", title=row["title"])
        self._pub({"type": "task.changed", "id": row["id"]})
        return self.task(row["id"])

    def set_paused(self, a: Actor, ref: Any, paused: bool) -> dict[str, Any]:
        row = self.task_row(ref)
        if bool(row["paused"]) != paused:
            with self.db.tx():
                self._write(row["id"], {"paused": int(paused)})
                self._replan(row["id"])
                word = "Paused" if paused else "Resumed"
                self.log(a, "task.pause" if paused else "task.resume", f"task:{row['id']}", f"{word} “{row['title']}”",
                         {"op": "set", "task": row["id"], "fields": {"paused": not paused}},
                         kind="pingbuddy.task.paused" if paused else "pingbuddy.task.resumed", title=row["title"])
            self._pub({"type": "task.changed", "id": row["id"]})
        return self.task(row["id"])

    def set_event_token(self, a: Actor, ref: Any, make: bool) -> dict[str, Any]:
        row = self.task_row(ref)
        raw = EVENT_PREFIX + secrets.token_urlsafe(24) if make else None
        with self.db.tx():
            self._write(row["id"], {"event_hash": token_hash(raw) if raw else None,
                                    "event_sealed": self.vault.lock(raw) if raw else None})
            self.log(a, "task.event_token", f"task:{row['id']}",
                     ("Made a new event link for" if make else "Removed the event link of") + f" “{row['title']}”",
                     kind="pingbuddy.task.updated", title=row["title"])
        self._pub({"type": "task.changed", "id": row["id"]})
        return self.task(row["id"])

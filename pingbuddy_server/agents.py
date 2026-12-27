"""Agents: long-lived helpers with their own folder and conversation. Their turns are runs without a task; chat
turns and the agent's tasks share one queue (one run at a time per agent)."""

from __future__ import annotations

import posixpath
import re
from typing import Any

from . import changes
from . import pingrules
from . import prompt as P
from . import tasteful
from .db import SYSTEM, Actor, Conflict, Invalid, NotFound, iso, jdump, jload
from .mailbox import mail_list
from .tasks import AGENTS, TOOL_NAME

DEFAULTS: dict[str, Any] = {
    "role": "", "agent": "claude", "model": "", "effort": "", "runner": "any", "tools": None, "skills": [],
    "time_limit_min": 20, "max_turns_per_day": 0, "enabled": True, "pings": {"hours": None, "routes": {}},
}
RANGES = {"time_limit_min": (1, 240), "max_turns_per_day": (0, 1000)}
HOME = "~/Desktop/agents"
SKILL_KEY = re.compile(r"^[A-Za-z0-9][\w.-]{0,63}/[A-Za-z0-9][\w.-]{0,63}$")
CHAT = ("message", "press", "setup")  # the triggers max_turns_per_day counts
FOLDS = ("message", "press")
SESSION_GONE = re.compile(r"no (conversation|session) found|(session|conversation)\b.*\b(not found|no longer|does not exist|expired)|prompt is too long|context (window|length)", re.I)
ONLINE_S = 90
UNDO_MINUTES = 2
HISTORY_MAX = 20
INSTRUCTIONS_CAP = 32 * 1024
MEMORY_CAP = 16 * 1024
POINTER = ("Read AGENT.md, MEMORY.md, SKILLS.md and NOTES.md in this folder before you start, "
           "and follow AGENT.md.\n")
GITIGNORE = ".env\n*.log\n__pycache__/\nnode_modules/\n.venv/\n"
FIELDS = ("name", "role", "agent", "model", "effort", "folder", "runner", "tools", "skills", "time_limit_min",
          "max_turns_per_day", "enabled")
VERBS = {"bash": "Running", "$": "Running", "read": "Reading", "write": "Writing", "edit": "Editing",
         "multiedit": "Editing", "notebookedit": "Editing", "glob": "Looking for", "grep": "Searching for",
         "webfetch": "Reading", "task": "Working on"}
WEB = ("websearch", "search", "web_search")


def slugify(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:40].strip("-")


def activity_line(tool_text: str) -> str:
    """A short status line from a tool event ("Bash: ls -la" → "Running ls -la")."""
    text = " ".join((tool_text or "").split())
    if text.startswith("$ "):
        name, arg = "$", text[2:]
    else:
        name, _, arg = text.partition(": ")
    low = name.lower()
    if low in WEB:
        line = "Searching the web"
    elif low in VERBS:
        if low in ("read", "write", "edit", "multiedit", "notebookedit") and "/" in arg:
            arg = arg.rstrip("/").rsplit("/", 1)[-1]
        line = f"{VERBS[low]} {arg}".strip()
    else:
        line = f"Using {name}" if name else "Working"
    return line if len(line) <= 120 else line[:119] + "…"


def clean_history(items: Any) -> list[dict[str, Any]]:
    out = []
    for x in items if isinstance(items, list) else []:
        if isinstance(x, dict) and isinstance(x.get("commit"), str):
            out.append({"commit": x["commit"][:40], "subject": str(x.get("subject") or "")[:300],
                        "at": str(x.get("at") or "")[:30] or None,
                        "files": [str(f)[:300] for f in (x.get("files") or [])][:50]})
    return out[:HISTORY_MAX]


def template(name: str, role: str, skills: list[str]) -> str:
    listed = "".join(f"- {k}\n" for k in skills)
    return (f"# {name}\n\n## Who I am\n{role.strip() or 'A helper for my owner.'}\n\n## What I do\n\n## Rules\n\n"
            f"## How I reply\nShort, plain chat replies.\n\n## Skills\n{listed}")


class Agents:
    # ------------------------------------------------------------------------------------------ reading

    def agent_row(self, ref: Any, deleted: bool | None = False) -> dict[str, Any]:
        """An agent by id, slug or name (case-insensitive)."""
        cond = "" if deleted is None else (" AND deleted_at IS NOT NULL" if deleted else " AND deleted_at IS NULL")
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            row = self.db.one("SELECT * FROM agents WHERE id=?" + cond, (int(ref),))
            if row:
                return row
            raise NotFound("No such agent.")
        words = str(ref or "").strip().lower()
        if not words:
            raise Invalid("Name the agent by id, slug or name.")
        rows = self.db.q("SELECT * FROM agents WHERE (slug=? OR lower(name)=?)" + cond + " ORDER BY id", (words, words))
        if len(rows) == 1 or (rows and rows[0]["slug"] == words):
            return rows[0]
        if not rows:
            raise NotFound(f"No agent matches “{ref}”.")
        raise Invalid(f"Several agents are called “{ref}”; use the slug: " + ", ".join(r["slug"] for r in rows) + ".")

    def agent_out(self, r: dict[str, Any]) -> dict[str, Any]:
        status, line = self.agent_status(r)
        key = self.vault.open(r["pingset_key"])
        last = self.db.one("SELECT id,number,status,finished_at,summary FROM runs WHERE agent_id=? "
                           "AND status NOT IN ('skipped','cancelled') ORDER BY id DESC LIMIT 1", (r["id"],))
        return {
            "id": r["id"], "slug": r["slug"], "name": r["name"], "role": r["role"], "agent": r["agent"],
            "model": r["model"], "effort": r["effort"], "folder": r["folder"], "runner": r["runner"],
            "tools": jload(r["tools"]), "skills": jload(r["skills"], []), "time_limit_min": r["time_limit_min"],
            "pings": pingrules.stored_agent_pings(r["pings"]),
            "max_turns_per_day": r["max_turns_per_day"], "enabled": bool(r["enabled"]), "session_id": r["session_id"],
            "status": status, "status_line": line,
            "pingset": {"linked": bool(key), "key_last4": key[-4:], "agent_user_id": r["pingset_user_id"],
                        "chat_id": r["chat_id"], "error": r["pingset_error"]},
            "mailbox": self.mailbox.out(r),
            "profile": {"instructions": r["instructions"], "memory": r["memory"],
                        "skills": jload(r["profile_skills"], []), "commit": r["profile_commit"],
                        "updated_at": iso(r["profile_at"]), "history": jload(r["history"], [])},
            "last_turn": None if not last else {
                "id": last["id"], "number": last["number"], "status": last["status"],
                "finished_at": iso(last["finished_at"]), "summary": last["summary"]},
            "turn_count": r["turn_count"], "created_at": iso(r["created_at"]), "updated_at": iso(r["updated_at"]),
            "deleted_at": iso(r["deleted_at"]),
        }

    def agent(self, ref: Any, deleted: bool | None = False) -> dict[str, Any]:
        return self.agent_out(self.agent_row(ref, deleted))

    def agents(self, deleted: bool = False, start: str | None = None, end: str | None = None,
               by: str | None = None) -> list[dict[str, Any]]:
        extra, eargs = changes.within(self, start, end, by, "created_at", "updated_at")
        cond = (" AND " + " AND ".join(extra)) if extra else ""
        rows = self.db.q("SELECT * FROM agents WHERE (deleted_at IS NOT NULL)=?" + cond + " ORDER BY "
                         + ("deleted_at DESC" if deleted else "id"), (int(deleted), *eargs))
        return [self.agent_out(r) for r in rows]

    def runner_for(self, r: dict[str, Any]) -> bool:
        """A runner that could take this agent's turns was seen in the last 90 s."""
        for x in self.db.q("SELECT name, agents FROM runners WHERE last_seen>?", (self.now() - ONLINE_S,)):
            if r["agent"] in jload(x["agents"], []) and r["runner"] in ("any", x["name"]):
                return True
        return False

    def agent_status(self, r: dict[str, Any]) -> tuple[str, str]:
        if r["deleted_at"] or not r["enabled"]:
            return "off", "Turned off" if not r["deleted_at"] else "In the trash"
        live = self.db.one("SELECT id, status FROM runs WHERE agent_id=? AND status IN ('queued','taken','running') "
                           "ORDER BY status='queued', id LIMIT 1", (r["id"],))
        if live:
            if live["status"] == "queued":
                return "working", "Waiting for a runner"
            tool = self.db.val("SELECT text FROM events WHERE run_id=? AND kind='tool' ORDER BY seq DESC LIMIT 1",
                               (live["id"],))
            return "working", activity_line(tool) if tool else "Starting"
        last = self.db.one("SELECT status, question, reply FROM runs WHERE agent_id=? AND finished_at IS NOT NULL "
                           "AND status NOT IN ('skipped','cancelled') ORDER BY id DESC LIMIT 1", (r["id"],))
        if last and last["status"] == "needs_you" and not last["reply"]:
            return "needs_you", P.first_line(last["question"], 120)
        if not self.runner_for(r):
            return "off", "No runner is online"
        return "idle", ""

    # ------------------------------------------------------------------------------------------ changing

    def _agent_clean(self, data: dict[str, Any], creating: bool) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if creating and not (data.get("name") or "").strip():
            raise Invalid("Give the agent a name.")
        for k, v in data.items():
            if v is None and k != "tools":
                continue
            if k == "name":
                v = " ".join(v.split())
                if not 1 <= len(v) <= 80:
                    raise Invalid("The name must be 1 to 80 characters.")
            elif k == "role":
                v = v.strip()
                if len(v) > 8000:
                    raise Invalid("The role can be 8,000 characters at most.")
            elif k == "agent":
                if v not in AGENTS:
                    raise Invalid(f"agent must be one of {', '.join(AGENTS)}.")
            elif k in ("model", "effort"):
                v = v.strip()
                if len(v) > 100 or any(c.isspace() for c in v):
                    raise Invalid(f"{k} must be a single word of at most 100 characters.")
            elif k == "folder":
                v = v.strip()
                if not v or len(v) > 1000 or "\x00" in v:
                    raise Invalid("That folder path isn't usable.")
            elif k == "runner":
                v = v.strip() or "any"
                if len(v) > 80:
                    raise Invalid("The runner name is too long.")
            elif k == "tools":
                if v is not None:
                    if len(v) > 30 or not all(TOOL_NAME.match(x) for x in v):
                        raise Invalid("tools must be MCP server names (letters, digits, . _ -), at most 30.")
                    v = list(dict.fromkeys(v))
            elif k == "skills":
                v = list(dict.fromkeys(x.strip() for x in v))
                if len(v) > 30 or not all(SKILL_KEY.match(x) for x in v):
                    raise Invalid("skills must be Tasteful keys like writing/blog-posts, at most 30.")
            elif k in RANGES:
                lo, hi = RANGES[k]
                if not lo <= v <= hi:
                    raise Invalid(f"{k} must be from {lo} to {hi}.")
            elif k == "enabled":
                v = bool(v)
            elif k == "pings":
                v = pingrules.agent_pings(v)
            else:
                continue
            out[k] = v
        return out

    def _free_slug(self, wanted: str) -> str:
        base = slugify(wanted) or "agent"
        slug, n = base, 2
        while self.db.val("SELECT 1 FROM agents WHERE slug=?", (slug,)):
            slug, n = f"{base}-{n}", n + 1
        return slug

    @staticmethod
    def _agent_value(row: dict[str, Any], k: str) -> Any:
        if k == "pings":
            return pingrules.stored_agent_pings(row[k])
        if k in ("tools", "skills"):
            return jload(row[k])
        return bool(row[k]) if k == "enabled" else row[k]

    @staticmethod
    def _agent_columns(fields: dict[str, Any]) -> dict[str, Any]:
        cols = dict(fields)
        if "tools" in cols:
            cols["tools"] = None if cols["tools"] is None else jdump(cols["tools"])
        for k in ("skills", "pings"):
            if k in cols:
                cols[k] = jdump(cols[k])
        if "enabled" in cols:
            cols["enabled"] = int(bool(cols["enabled"]))
        return cols

    def _agent_write(self, agent_id: int, cols: dict[str, Any]) -> None:
        if cols:
            sets = ", ".join(f"{k}=?" for k in cols)
            self.db.x(f"UPDATE agents SET {sets}, updated_at=? WHERE id=?", (*cols.values(), self.now(), agent_id))

    def _key_columns(self, key: str) -> dict[str, Any]:
        """The columns for a new Pingset key ("" unlinks); the key is checked with Pingset first."""
        key = key.strip()
        if not key:
            return {"pingset_key": None, "pingset_user_id": "", "pingset_error": "", "pingset_cursor": None}
        if not key.startswith("psb_") or len(key) > 200:
            raise Invalid("A Pingset bot key starts with psb_.")
        user = self.pingset.me(key)
        return {"pingset_key": self.vault.lock(key), "pingset_user_id": str(user.get("id") or ""),
                "pingset_error": "", "pingset_cursor": None}

    def _changed_agent(self, agent_id: int) -> None:
        self.bus.publish({"type": "agent.changed", "id": agent_id})
        self.pingset.sync()
        self.mailbox.sync()

    def create_agent(self, a: Actor, data: dict[str, Any]) -> dict[str, Any]:
        fields = DEFAULTS | self._agent_clean(data, creating=True)
        slug = slugify(data.get("slug") or "") if data.get("slug") else ""
        if data.get("slug") and not slug:
            raise Invalid("The slug can only have a-z, 0-9 and -.")
        if slug and self.db.val("SELECT 1 FROM agents WHERE slug=?", (slug,)):
            raise Conflict(f"The slug “{slug}” is taken.")
        slug = slug or self._free_slug(fields["name"])
        fields.setdefault("folder", f"{HOME}/{slug}")
        cols = self._agent_columns(fields)
        if data.get("pingset_key"):
            cols |= self._key_columns(data["pingset_key"])
        t = self.now()
        with self.db.tx():
            aid = self.db.x(
                f"INSERT INTO agents(slug,{','.join(cols)},created_at,updated_at) VALUES(?,{','.join('?' * len(cols))},?,?)",
                (slug, *cols.values(), t, t),
            ).lastrowid
            self.log(a, "agent.create", f"agent:{aid}", f"Created the agent “{fields['name']}”",
                     {"op": "agent.trash", "agent": aid}, kind="pingbuddy.agent.created", title=fields["name"])
            self.agent_turn(self.agent_row(aid), "setup", "", sender=a.who)
        self._changed_agent(aid)
        return self.agent(aid)

    def update_agent(self, a: Actor, ref: Any, data: dict[str, Any]) -> dict[str, Any]:
        row = self.agent_row(ref)
        if data.get("slug") is not None and data["slug"] != row["slug"]:
            raise Invalid("The slug can't change after the agent is made.")
        fields = self._agent_clean(data, creating=False)
        old = {k: self._agent_value(row, k) for k in fields}
        changed = {k: v for k, v in fields.items() if old[k] != v}
        cols = self._agent_columns(changed)
        if "skills" in changed:
            cols["skills_dirty"] = 1
        names = list(changed)
        undo_cols = self._agent_columns({k: old[k] for k in changed})
        if data.get("pingset_key") is not None:
            cols |= self._key_columns(data["pingset_key"])
            names.append("Pingset key" if data["pingset_key"].strip() else "Pingset link (removed)")
            undo_cols |= {k: row[k] for k in ("pingset_key", "pingset_user_id", "pingset_cursor")}
        if cols:
            with self.db.tx():
                self._agent_write(row["id"], cols)
                self.log(a, "agent.update", f"agent:{row['id']}", f"Changed {', '.join(names)} of “{row['name']}”",
                         {"op": "agent.set", "agent": row["id"], "cols": undo_cols},
                         kind="pingbuddy.agent.updated", title=changed.get("name", row["name"]))
            self._changed_agent(row["id"])
        return self.agent(row["id"])

    def _trash_agent(self, row: dict[str, Any]) -> None:
        t = self.now()
        self.db.x("UPDATE agents SET deleted_at=?, updated_at=? WHERE id=?", (t, t, row["id"]))
        for r in self.db.q("SELECT id FROM runs WHERE agent_id=? AND status='queued'", (row["id"],)):
            self.db.x("UPDATE runs SET status='cancelled', finished_at=?, change_logged=1 WHERE id=?", (t, r["id"]))
            self._pub({"type": "run.finished", "id": r["id"]})

    def delete_agent(self, a: Actor, ref: Any) -> None:
        row = self.agent_row(ref)
        with self.db.tx():
            self._trash_agent(row)
            self.log(a, "agent.delete", f"agent:{row['id']}", f"Moved the agent “{row['name']}” to the trash",
                     {"op": "agent.restore", "agent": row["id"]}, kind="pingbuddy.agent.deleted", title=row["name"])
        self._changed_agent(row["id"])

    def restore_agent(self, a: Actor, ref: Any) -> dict[str, Any]:
        row = self.agent_row(ref, deleted=True)
        with self.db.tx():
            self.db.x("UPDATE agents SET deleted_at=NULL, updated_at=? WHERE id=?", (self.now(), row["id"]))
            self.log(a, "agent.restore", f"agent:{row['id']}", f"Restored the agent “{row['name']}” from the trash",
                     {"op": "agent.trash", "agent": row["id"]}, kind="pingbuddy.agent.restored", title=row["name"])
        self._changed_agent(row["id"])
        return self.agent(row["id"])

    def new_session(self, a: Actor, ref: Any) -> dict[str, Any]:
        row = self.agent_row(ref)
        with self.db.tx():
            self._agent_write(row["id"], {"session_id": ""})
            self.log(a, "agent.new_session", f"agent:{row['id']}", f"Started a new conversation with “{row['name']}”",
                     {"op": "agent.set", "agent": row["id"], "cols": {"session_id": row["session_id"]}},
                     kind="pingbuddy.agent.updated", title=row["name"])
        self._changed_agent(row["id"])
        return self.agent(row["id"])

    def undo_agent(self, u: dict[str, Any]) -> None:
        row = self.db.one("SELECT * FROM agents WHERE id=?", (u["agent"],))
        if not row:
            raise Conflict("That agent is gone for good.")
        if u["op"] == "agent.trash":
            self._trash_agent(row)
        elif u["op"] == "agent.restore":
            self.db.x("UPDATE agents SET deleted_at=NULL, updated_at=? WHERE id=?", (self.now(), row["id"]))
        else:
            cols = dict(u["cols"])
            if "skills" in cols:
                cols["skills_dirty"] = 1
            self._agent_write(row["id"], cols)

    # ------------------------------------------------------------------------------------------ turns

    def cap_text(self, agent: dict[str, Any]) -> str:
        return f"I've reached today's limit of {agent['max_turns_per_day']} turns."

    def message_agent(self, a: Actor, ref: Any, text: str) -> dict[str, Any]:
        row = self.agent_row(ref)
        text = (text or "").strip()
        if not text or len(text) > 20_000:
            raise Invalid("Write a message of 1 to 20,000 characters.")
        if not row["enabled"]:
            raise Conflict("This agent is turned off.")
        with self.db.tx():
            run = self.agent_turn(row, "message", text, sender=a.who)
            if run is None:
                raise Conflict(self.cap_text(row))
            self.log(a, "agent.message", f"run:{run['id']}", f"Sent “{row['name']}” a message",
                     kind="pingbuddy.agent.messaged", title=row["name"])
        return run

    def undo_change(self, a: Actor, ref: Any, commit: str, chat_id: str = "") -> dict[str, Any]:
        """Queue an undo run: the runner reverts `commit` in the agent's folder (no agent CLI is started)."""
        row = self.agent_row(ref)
        commit = (commit or "").strip()
        if not commit or len(commit) > 200:
            raise Invalid("Name the change by its commit.")
        if not row["enabled"]:
            raise Conflict("This agent is turned off.")
        with self.db.tx():
            run = self.agent_turn(row, "undo", commit, chat_id=chat_id, sender=a.who)
            self.log(a, "agent.undo", f"run:{run['id']}", f"Asked “{row['name']}” to undo {commit[:7]}",
                     kind="pingbuddy.agent.undone", title=row["name"])
        return run

    def stop_agent(self, a: Actor, agent: dict[str, Any], chat_id: str) -> None:
        """Stop the agent's running turn and cancel its queued turns from this chat."""
        rows = self.db.q("SELECT id FROM runs WHERE agent_id=? AND (status IN ('taken','running') OR "
                         "(status='queued' AND task_id IS NULL AND chat_id=?))", (agent["id"], chat_id))
        for r in rows:
            try:
                self.stop_run(a, r["id"])
            except Conflict:  # it finished meanwhile
                pass

    def undone_lines(self, agent_id: int) -> list[str]:
        """The undos no turn of the agent has been told about yet (claim() marks them told)."""
        rows = self.db.q("SELECT input, result FROM runs WHERE agent_id=? AND trigger='undo' AND status='done' "
                         "AND told=0 ORDER BY id", (agent_id,))
        return [P.undone_line(r["result"].removeprefix("Undone: "), r["input"]) for r in rows]

    def agent_turn(self, agent: dict[str, Any], trigger: str, text: str, *, chat_id: str = "", sender: str = "",
                   reply_to: str = "", parent: int | None = None, attempt: int = 1,
                   mail: dict[str, Any] | None = None, mode: str = "fresh", resume: str = "") -> dict[str, Any] | None:
        """Queue a turn, or add the text to this chat's turn that is still queued (mails join mail turns).
        None when today's cap is hit. `mail` is the Ping Mail mail a `mail` turn answers."""
        now = self.now()
        folds = ("mail",) if trigger == "mail" else FOLDS
        with self.db.tx():
            waiting = trigger in folds and self.db.one(
                "SELECT * FROM runs WHERE agent_id=? AND task_id IS NULL AND status='queued' AND chat_id=? "
                f"AND trigger IN ({','.join('?' * len(folds))}) ORDER BY id DESC LIMIT 1", (agent["id"], chat_id, *folds))
            if waiting:
                joined = waiting["input"] + "\n\n" + text if waiting["input"] else text
                self.db.x("UPDATE runs SET input=?, sender=?, reply_to=?, mails=? WHERE id=?",
                          (joined, sender or waiting["sender"], reply_to or waiting["reply_to"],
                           mail_list(waiting, mail) if mail else waiting["mails"], waiting["id"]))
                rid = waiting["id"]
            else:
                if trigger in CHAT and parent is None and agent["max_turns_per_day"]:
                    made = self.db.val(
                        f"SELECT COUNT(*) FROM runs WHERE agent_id=? AND task_id IS NULL AND trigger IN {CHAT} "
                        "AND parent_run_id IS NULL AND created_at>=? AND status NOT IN ('skipped','cancelled')",
                        (agent["id"], self.local_day_start(now)), 0)
                    if made >= agent["max_turns_per_day"]:
                        return None
                number = self.db.val("SELECT turn_count FROM agents WHERE id=?", (agent["id"],), 0) + 1
                self.db.x("UPDATE agents SET turn_count=? WHERE id=?", (number, agent["id"]))
                rid = self.db.x(
                    "INSERT INTO runs(task_id,agent_id,number,trigger,status,scheduled_for,created_at,agent,model,effort,"
                    "mode,chat_id,input,sender,reply_to,parent_run_id,attempt,mails,resume,session_id) "
                    "VALUES(NULL,?,?,?,'queued',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (agent["id"], number, trigger, now, now, agent["agent"], agent["model"], agent["effort"], mode,
                     chat_id, text, sender[:80], reply_to, parent, attempt, jdump([mail] if mail else []), resume,
                     resume),
                ).lastrowid
            row = self.db.one("SELECT * FROM runs WHERE id=?", (rid,))
            self.db.x("UPDATE runs SET prompt=? WHERE id=?", (self._prompt(row, None), rid))
        self._pub({"type": "run.queued", "id": rid})
        self._pub({"type": "agent.changed", "id": agent["id"]})
        return self.run(rid)

    def turn_prompt(self, run: dict[str, Any], agent: dict[str, Any], workdir: str) -> str:
        prev = self.db.one(
            "SELECT * FROM runs WHERE agent_id=? AND id<? AND finished_at IS NOT NULL "
            "AND status NOT IN ('skipped','cancelled') ORDER BY id DESC LIMIT 1", (agent["id"], run["id"]))
        if prev:
            last = f"Last turn: {self.local(prev['finished_at'])}, {prev['status']}"
            last += f": {prev['summary']}" if prev["summary"] else ""
        else:
            last = "This is the first turn."
        if run["trigger"] == "undo":  # no agent reads this: the runner reverts the commit itself
            return f'[PingBuddy] Agent "{agent["name"]}" · undo of {run["input"]}\n'
        if run["trigger"] == "setup":
            body = P.setup_block(agent["role"])
        elif run["trigger"] == "mail":
            body = P.mail_block(f"{agent['slug']}@agents", self.local(run["created_at"]), run["input"])
        else:
            body = P.message_block(run["sender"], self.local(run["created_at"]), run["input"])
        return P.build(title=agent["name"], number=run["number"], local_time=self.local(self.now()),
                       tz=self.settings.tz, last=last, folder=self.agent_folder(agent, workdir), prompt=body,
                       agent_name=agent["name"], turn=True, undone=self.undone_lines(agent["id"]))

    @staticmethod
    def agent_folder(agent: dict[str, Any], workdir: str = "") -> str:
        f = agent["folder"]
        return f if f.startswith(("/", "~")) else posixpath.join(workdir or "~/Desktop/pingbuddy-tasks", f)

    def as_task(self, agent: dict[str, Any], task: dict[str, Any] | None, undo: bool = False) -> dict[str, Any]:
        """The Task the runner gets for an agent run: the agent's folder, CLI, model, effort, runner and tools.
        A turn has no task, so it gets one made from the agent (id null), which older runners can still run."""
        base = task or {
            "id": None, "title": agent["name"], "prompt": "", "fallback_agent": "", "mode": "fresh",
            "schedule": {"kind": "manual"}, "schedule_text": "Manual only", "enabled": True, "paused": False,
            "time_limit_min": UNDO_MINUTES if undo else agent["time_limit_min"], "overlap": "queue", "missed": "skip", "retries": 0,
            "retry_delay_min": 0, "max_runs_per_day": 0, "notify": "never", "mail_priority": "normal",
            "event_url": None, "next_run_at": None, "last_run": None, "run_count": agent["turn_count"],
            "created_at": iso(agent["created_at"]), "updated_at": iso(agent["updated_at"]), "deleted_at": None,
            "agent_id": agent["id"],
        }
        return base | {"agent": agent["agent"], "model": agent["model"], "effort": agent["effort"],
                       "folder": agent["folder"], "runner": agent["runner"], "tools": jload(agent["tools"]),
                       "mode": "fresh"}

    def agent_files(self, agent: dict[str, Any], skills_changed: bool) -> dict[str, Any]:
        skills = jload(agent["skills"], [])
        files: dict[str, Any] = {n: {"text": POINTER, "mode": "create"} for n in ("CLAUDE.md", "AGENTS.md", "GEMINI.md")}
        base = template(agent["name"], agent["role"], skills)
        files["AGENT.md"] = ({"mode": "skills", "skills": skills, "text": base} if skills_changed
                             else {"text": base, "mode": "create"})
        files["MEMORY.md"] = {"text": "# Memory\n", "mode": "create"}
        files[".gitignore"] = {"text": GITIGNORE, "mode": "create"}
        link = self.tasteful_target()
        if link:
            files["SKILLS.md"] = {"text": tasteful.skills_text(*link, skills), "mode": "replace"}
        return files

    # ------------------------------------------------------------------------------------------ finishing

    def agent_finished(self, r: dict[str, Any], body: dict[str, Any]) -> None:
        """Inside complete()'s transaction: keep the profile and session, and retry once when the session is gone."""
        agent = self.db.one("SELECT * FROM agents WHERE id=?", (r["agent_id"],))
        if not agent:
            return
        cols: dict[str, Any] = {}
        profile = body.get("profile")
        if profile:
            skills = [s for s in (profile.get("skills") or []) if isinstance(s, str)][:100]
            cols |= {"instructions": (profile.get("instructions") or "")[:INSTRUCTIONS_CAP],
                     "memory": (profile.get("memory") or "")[:MEMORY_CAP], "profile_skills": jdump(skills),
                     "skills": jdump(skills), "profile_commit": (body.get("commit") or "")[:80],
                     "profile_at": self.now()}
            if profile.get("history") is not None:  # older runners don't send it
                cols["history"] = jdump(clean_history(profile["history"]))
        chat_turn = r["task_id"] is None
        if chat_turn and r["session_id"] and r["session_id"] != r["resume"]:
            cols["session_id"] = r["session_id"]
        gone = (chat_turn and r["resume"] and r["status"] == "failed" and r["attempt"] == 1
                and SESSION_GONE.search(r["error"] or ""))
        if gone:
            cols["session_id"] = ""
        if cols:
            self.db.x(f"UPDATE agents SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), agent["id"]))
        if gone:
            again = self.agent_turn(dict(agent, max_turns_per_day=0), r["trigger"], r["input"], chat_id=r["chat_id"],
                                    sender=r["sender"], reply_to=r["reply_to"], parent=r["id"], attempt=2)
            if again:  # a mail turn keeps the mails it answers
                self.db.x("UPDATE runs SET mails=? WHERE id=?", (r["mails"], again["id"]))

    def clean_agent_trash(self, cutoff: float) -> int:
        with self.db.tx():
            gone = self.db.q("SELECT id, name FROM agents WHERE deleted_at IS NOT NULL AND deleted_at<?", (cutoff,))
            for a in gone:
                self.db.x("UPDATE tasks SET agent_id=NULL WHERE agent_id=?", (a["id"],))
                self.db.x("DELETE FROM agents WHERE id=?", (a["id"],))
                self.log(SYSTEM, "agent.purged", f"agent:{a['id']}", f"Deleted the agent “{a['name']}” for good",
                         kind="pingbuddy.agent.purged", title=a["name"], quiet=True)
        return len(gone)

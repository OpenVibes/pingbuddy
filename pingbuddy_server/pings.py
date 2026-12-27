"""Pings (contract 1.3): the one place that decides what a finished run says, on which channel and when.

Every finished run comes through `run_finished`. Sends go out on one worker thread. What couldn't be sent stays in
its `pings` row (`payload`, `due`, `tries`) and the clock tries again, so retries, held results and the daily digest
all survive a restart."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from . import changes
from . import prompt as P
from .db import SYSTEM, PingError, iso, jdump, jload
from .mail import MailError
from .pingrules import FAILURES, MORE, RETRY_S, inside, minutes, short, stored_agent_pings
from .pingset import LinkError
from .runs import ASKING

STATUS_WORDS = {"needs_you": "needs you", "timeout": "hit its time limit", "limited": "hit a usage limit"}


# ---------------------------------------------------------------------------------------------- the router


class Pings:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="pingbuddy-pings")
        self._queued = threading.Event()

    @property
    def db(self) -> Any:
        return self.ws.db

    def drain(self) -> None:
        """Wait until everything queued went out (tests)."""
        self.pool.submit(lambda: None).result()

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _safe(fn: Any, *args: Any) -> None:
        try:
            fn(*args)
        except Exception as e:  # a broken ping must not stop the next one
            print(f"pingbuddy pings: {type(e).__name__}: {e}", flush=True)

    # ------------------------------------------------------------------------------------------ rules

    def config(self) -> dict[str, Any]:
        return self.ws.config()["pings"]

    def route(self, event: str, agent: dict[str, Any] | None) -> dict[str, Any]:
        r = dict(self.config()["routes"][event])
        if agent:
            r.update(stored_agent_pings(agent["pings"])["routes"].get(event) or {})
        return r

    def quiet(self, agent: dict[str, Any] | None) -> bool:
        """In quiet hours, or outside the agent's active hours."""
        local = datetime.fromtimestamp(self.ws.now(), self.ws.tz)
        now_min = local.hour * 60 + local.minute
        q = self.config()["quiet"]
        if q["enabled"] and inside(now_min, q["from"], q["to"]):
            return True
        hours = stored_agent_pings(agent["pings"])["hours"] if agent else None
        return bool(hours) and not inside(now_min, hours[0], hours[1])

    def event(self, r: dict[str, Any], task: dict[str, Any] | None) -> str | None:
        s = r["status"]
        if task is None:  # an agent turn
            if s in FAILURES and self.db.val("SELECT 1 FROM runs WHERE parent_run_id=? AND attempt=2 AND task_id IS NULL",
                                             (r["id"],)):
                return None  # its session was gone; the fresh turn that was queued will answer
            return {"done": "reply", "needs_you": "needs_you"}.get(s) or ("failed" if s in FAILURES else None)
        if s == "needs_you":
            return "needs_you"
        rule = task["notify"]
        if s in FAILURES:
            fell_back = (s == "limited" and not r["agent_id"] and task["fallback_agent"]
                         and task["fallback_agent"] != r["agent"])
            return None if rule == "never" or fell_back else "failed"
        if s == "done" and r["notify"] != "quiet" and (rule == "result" or (rule == "changed" and r["notify"] == "notify")):
            return "result"
        return None

    # ------------------------------------------------------------------------------------------ a finished run

    def run_finished(self, run_id: int) -> None:
        self.ws.pingset.lines.pop(run_id, None)
        self.pool.submit(self._safe, self._finished, run_id)

    def _finished(self, run_id: int) -> None:
        try:
            r = self.ws.run_row(run_id)
        except PingError:
            return
        task = self.db.one("SELECT * FROM tasks WHERE id=?", (r["task_id"],)) if r["task_id"] else None
        agent = self.db.one("SELECT * FROM agents WHERE id=?", (r["agent_id"],)) if r["agent_id"] else None
        linked = bool(agent and self.ws.pingset.target(agent["id"]))
        if r["trigger"] == "undo":
            if linked:
                self.ws.pingset.undone(agent, r)
            return
        if r["trigger"] == "mail" and agent:  # written by mail, answered by mail; the chat only sees the status
            self._mail_answer(r, agent)
            if linked:
                self.ws.pingset.after(agent, r, "", cards=False)
            return
        chat_id = (r["chat_id"] if task is None else agent["chat_id"]) if linked else ""
        event = self.event(r, task)
        chat_on = True
        if event:
            chat_on = self._ping(event, r, task, agent, chat_id)
        if linked:
            self.ws.pingset.after(agent, r, chat_id, cards=chat_on)

    def _ping(self, event: str, r: dict[str, Any], task: dict[str, Any] | None, agent: dict[str, Any] | None,
              chat_id: str) -> bool:
        """Route one ping; returns whether its route has the chat on (the change cards follow it)."""
        cfg = self.config()
        route = self.route(event, agent)
        long = len(r["result"]) > cfg["long_reply_chars"]
        want_chat = bool(route["chat"] and chat_id)
        want_mail = bool((route["mail"] == "always" or (route["mail"] == "if_long" and long)) and self.ws.mail.target())
        if not want_chat and not want_mail:
            return bool(route["chat"])
        row = {"run_id": r["id"], "agent_id": agent["id"] if agent else None, "task_id": task["id"] if task else None,
               "event": event, "priority": task["mail_priority"] if event == "result" else route["priority"]}
        if event == "result" and self.quiet(agent):
            self._insert(row | {"chat": "held" if want_chat else "off", "mail": "held" if want_mail else "off"})
            return True
        mail = None
        if want_mail:
            mail = (self.ws.mail.compose(r, task, row["priority"]) if task
                    else self.agent_mail(r, agent, row["priority"]))
            if agent and agent["mailbox_ok"]:  # replies in its thread reach the agent's mailbox
                mail["mailbox"] = agent["slug"]
        mail_id, mail_err = self._send_mail(mail, f"run:{r['id']}") if mail else (None, "")
        if mail_id:
            self._mailed(r["id"], mail_id, mail)
        chat = []
        if want_chat:
            minutes_ = task["time_limit_min"] if task else agent["time_limit_min"]
            msg: dict[str, Any] = {"chat_id": chat_id, "body": self.chat_text(r, minutes_, bool(mail_id) and long)}
            if r["reply_to"] and not task:
                msg["reply_to_id"] = r["reply_to"]
            chat = [[agent["id"], msg]]
        left, chat_err = self._send_chat(chat)
        self._settle(row, chat, left, chat_err, mail, mail_id, mail_err)
        return True

    def _mail_answer(self, r: dict[str, Any], agent: dict[str, Any]) -> None:
        """A `mail` turn's answer: always by mail, in the thread of the newest mail it answered."""
        event = self.event(r, None)
        mails = jload(r["mails"], [])
        if not event or not mails or not self.ws.mail.target():
            return
        priority = self.route(event, agent)["priority"]
        mail = self.agent_mail(r, agent, priority)
        newest = mails[-1]
        subject = str(newest.get("subject") or "")
        mail |= {"subject": subject if subject.lower().startswith("re:") else f"Re: {subject}".strip(),
                 "reply_to": newest["id"], "mailbox": agent["slug"]}
        mail.pop("thread")  # reply_to places it in the thread
        mail_id, err = self._send_mail(mail, f"run:{r['id']}")
        if mail_id:
            self._mailed(r["id"], mail_id, mail)
        row = {"run_id": r["id"], "agent_id": agent["id"], "task_id": None, "event": event, "priority": priority}
        self._settle(row, [], [], "", mail, mail_id, err)

    def chat_text(self, r: dict[str, Any], minutes_: int, cut: bool) -> str:
        if not cut:
            return self.ws.pingset.reply_text(r, minutes_)
        text = short(r["result"].strip())
        if r["status"] == "needs_you" and r["question"]:
            text = text.removesuffix(MORE) + "\n\n" + r["question"] + MORE
        return text

    def agent_mail(self, r: dict[str, Any], agent: dict[str, Any], priority: str) -> dict[str, Any]:
        text = r["result"].strip() or self.ws.pingset.reply_text(r, agent["time_limit_min"])
        if r["status"] == "needs_you":
            subject = P.first_line(r["question"], 200) or f"{agent['name']} has a question"
            if r["question"] and r["question"] not in text:
                text = f"{text}\n\n{r['question']}"
        else:
            subject = f"{agent['name']}: {P.first_line(text, 80)}"
        mail: dict[str, Any] = {"subject": subject, "body": text, "priority": priority, "sender": agent["name"],
                                "kind": "agent", "thread": f"agent-{agent['slug']}",
                                "source": {"app": "pingbuddy", "ref": f"run-{r['id']}"}}
        base = self.ws.settings.public_url.rstrip("/")
        if base:
            link = f"{base}/app/#/run/{r['id']}"
            mail["body"] += "\n\n" + link
            mail["links"] = [{"label": "Open the turn", "url": link}]
        if r["status"] == "needs_you":
            mail["needs_reply"] = True
        return mail

    # ------------------------------------------------------------------------------------------ sending

    def _send_mail(self, mail: dict[str, Any], target: str, first: bool = True) -> tuple[int | None, str]:
        try:
            return self.ws.mail.send(mail), ""
        except MailError as e:
            if first:
                self.ws.log(SYSTEM, "mail.failed", target, f"mail not sent: {e} Trying again for 10 minutes.", kind="")
            return None, str(e)

    def _send_chat(self, items: list[list[Any]]) -> tuple[list[list[Any]], str]:
        """Post chat messages in order; returns the ones that didn't go out and why."""
        left = list(items)
        while left:
            agent_id, msg = left[0]
            try:
                self.ws.pingset.post(agent_id, "POST", "/messages", msg)
            except LinkError as e:
                self.ws.pingset.error(agent_id, f"Couldn't send to Pingset: {e}")
                return left, str(e)
            left.pop(0)
        return left, ""

    def _mailed(self, run_id: int | None, mail_id: int, mail: dict[str, Any]) -> None:
        """A run's mail went out: keep its id, and watch for the answer when it asked a question. A mail sent with
        the agent's mailbox needs no watcher: replies in its thread come in through the mailbox."""
        if not run_id:
            return
        box = mail.get("mailbox") or ""
        self.db.x("UPDATE runs SET mail_id=?, mailbox=? WHERE id=?", (mail_id, box, run_id))
        if not box and self.db.val("SELECT status FROM runs WHERE id=?", (run_id,)) == "needs_you":
            self.ws.mail.watch(run_id)

    def _ping_title(self, task_id: Any, agent_id: Any, event: str) -> str:
        if task_id:
            t = self.db.val("SELECT title FROM tasks WHERE id=?", (task_id,))
            if t:
                return str(t)
        if agent_id:
            a = self.db.val("SELECT name FROM agents WHERE id=?", (agent_id,))
            if a:
                return str(a)
        return {"digest": "Digest", "held": "Held results"}.get(event, "")

    def _insert(self, cols: dict[str, Any]) -> int:
        cols = {"at": self.ws.now(), "change_logged": 1} | cols
        kind, summary = changes.ping_change(cols["chat"], cols["mail"], cols["event"])
        with self.db.tx():
            pid = self.db.x(f"INSERT INTO pings({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                            tuple(cols.values())).lastrowid
            title = self._ping_title(cols.get("task_id"), cols.get("agent_id"), cols["event"])
            self.ws.log(SYSTEM, kind.removeprefix("pingbuddy."), f"ping:{pid}", summary,
                        kind=kind, title=title, quiet=True)
        self.ws._pub({"type": "ping.new", "id": pid})
        return pid

    def _settle(self, row: dict[str, Any], chat: list, left: list, chat_err: str, mail: dict[str, Any] | None,
                mail_id: int | None, mail_err: str, rows: list[int] | None = None) -> dict[str, Any]:
        """Log a ping after its first try; what failed is kept for the clock to try again."""
        pending = {"chat": left, "mail": None if mail_id else mail} | ({"rows": rows} if rows else {})
        retry = bool(left or pending["mail"])
        errors = " ".join(e for e in (chat_err, mail_err) if e)
        cols = row | {
            "chat": "off" if not chat else "error" if left else "sent",
            "mail": "off" if not mail else "sent" if mail_id else "error",
            "mail_id": mail_id, "error": (errors + " Trying again.") if retry else "",
            "payload": jdump(pending) if retry else None, "due": self.ws.now() + RETRY_S[0] if retry else None,
        }
        cols["id"] = self._insert(cols)
        if rows:
            self._released(rows, cols)
        return cols

    def _released(self, rows: list[int], held: dict[str, Any]) -> None:
        """Held result rows follow the delivery of the release that carried them."""
        marks = ",".join("?" * len(rows))
        for ch in ("chat", "mail"):
            if held[ch] != "off":
                self.db.x(f"UPDATE pings SET {ch}=? WHERE id IN ({marks}) AND {ch} IN ('held','error')",
                          (held[ch], *rows))

    def _retry(self, p: dict[str, Any]) -> None:
        pending = jload(p["payload"], {}) or {}
        tries = p["tries"] + 1
        cols: dict[str, Any] = {"tries": tries, "chat": p["chat"], "mail": p["mail"], "mail_id": p["mail_id"]}
        errors = []
        if pending.get("mail"):
            mail_id, err = self._send_mail(pending["mail"], f"ping:{p['id']}", first=False)
            if mail_id:
                cols |= {"mail": "sent", "mail_id": mail_id}
                self._mailed(p["run_id"], mail_id, pending["mail"])
                pending["mail"] = None
            else:
                errors.append(err)
        if pending.get("chat"):
            pending["chat"], err = self._send_chat(pending["chat"])
            if pending["chat"]:
                errors.append(err)
            else:
                cols["chat"] = "sent"
        retry = bool(pending.get("chat") or pending.get("mail")) and tries < len(RETRY_S)
        cols |= {"error": " ".join(errors) + (" Trying again." if retry else ""),
                 "payload": jdump(pending) if retry else None,
                 "due": self.ws.now() + RETRY_S[tries] if retry else None}
        with self.db.tx():
            if pending.get("mail") and not retry:
                self.ws.log(SYSTEM, "mail.failed", f"ping:{p['id']}",
                            f"mail not sent after {tries} more tries: {errors[0]}", kind="")
            self.db.x(f"UPDATE pings SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?", (*cols.values(), p["id"]))
            if pending.get("rows"):
                self._released(pending["rows"], cols)
            if not retry and cols["chat"] != "error" and cols["mail"] != "error":
                kind, summary = changes.ping_change(cols["chat"], cols["mail"], p["event"])
                title = self._ping_title(p["task_id"], p["agent_id"], p["event"])
                self.ws.log(SYSTEM, kind.removeprefix("pingbuddy."), f"ping:{p['id']}", summary,
                            kind=kind, title=title, quiet=True)
        self.ws._pub({"type": "ping.new", "id": p["id"]})

    # ------------------------------------------------------------------------------------------ the clock

    def tick(self) -> None:
        """From the clock: retries that are due, held results to release, the daily digest."""
        if not self._queued.is_set():
            self._queued.set()
            self.pool.submit(self._safe, self._tick)

    def _tick(self) -> None:
        self._queued.clear()
        for p in self.db.q("SELECT * FROM pings WHERE due IS NOT NULL AND due<=? ORDER BY id", (self.ws.now(),)):
            self._retry(p)
        self.release()
        self._digest_due()

    def release(self) -> int | None:
        """Send the held results whose quiet time is over: one chat message per agent, one mail for all of them."""
        rows = self.db.q(
            "SELECT p.*, r.summary, r.result, r.number, t.title FROM pings p LEFT JOIN runs r ON r.id=p.run_id "
            "LEFT JOIN tasks t ON t.id=p.task_id WHERE p.event='result' AND (p.chat='held' OR p.mail='held') "
            "ORDER BY p.id")
        agents = {a["id"]: a for a in self.db.q("SELECT * FROM agents")}
        ready = [x for x in rows if not self.quiet(agents.get(x["agent_id"]))]
        if not ready:
            return None
        chat, by_agent = [], {}
        for x in ready:
            if x["chat"] == "held":
                by_agent.setdefault(x["agent_id"], []).append(f"• {x['title'] or 'A task'}: {x['summary'] or 'Done.'}")
        for aid, lines in by_agent.items():
            a = agents.get(aid)
            if a and a["chat_id"] and self.ws.pingset.target(aid):
                chat.append([aid, {"chat_id": a["chat_id"], "body": "While you were away:\n" + "\n".join(lines)}])
        mailed = [x for x in ready if x["mail"] == "held"]
        mail = None
        if mailed and self.ws.mail.target():
            parts = [f"## {x['title'] or 'A task'}\n\n{(x['result'] or x['summary'] or 'Done.').strip()}" for x in mailed]
            mail = {"subject": "Held results", "body": "\n\n".join(parts), "priority": "low", "sender": "PingBuddy",
                    "kind": "app", "thread": "pingbuddy-held", "source": {"app": "pingbuddy", "ref": "held"}}
        ids = [x["id"] for x in ready]
        marks = ",".join("?" * len(ids))
        # What has no way out any more (unlinked meanwhile) is skipped, as missing channels are.
        if not chat:
            self.db.x(f"UPDATE pings SET chat='off' WHERE id IN ({marks}) AND chat='held'", ids)
        if not mail:
            self.db.x(f"UPDATE pings SET mail='off' WHERE id IN ({marks}) AND mail='held'", ids)
        if not chat and not mail:
            return None
        mail_id, mail_err = self._send_mail(mail, "pings") if mail else (None, "")
        left, chat_err = self._send_chat(chat)
        aids = {x["agent_id"] for x in ready}
        row = {"run_id": None, "agent_id": aids.pop() if len(aids) == 1 else None, "task_id": None,
               "event": "held", "priority": "low"}
        return self._settle(row, chat, left, chat_err, mail, mail_id, mail_err, rows=ids)["id"]

    # ------------------------------------------------------------------------------------------ the digest

    def digest(self) -> dict[str, Any]:
        """The digest of the last 24 h, built from the database."""
        now = self.ws.now()
        local = datetime.fromtimestamp(now, self.ws.tz)
        subject = f"PingBuddy · {local:%A}, {local.day} {local:%b}"
        runs = self.db.q(
            "SELECT r.*, t.title AS task_title, a.name AS agent_name FROM runs r LEFT JOIN tasks t ON t.id=r.task_id "
            "LEFT JOIN agents a ON a.id=r.agent_id WHERE r.finished_at>=? AND r.status NOT IN ('skipped','cancelled') "
            "ORDER BY r.finished_at, r.id", (now - 86400,))
        if not runs:
            return {"subject": subject, "body": "", "empty": True}

        def when(r: dict[str, Any]) -> str:
            return datetime.fromtimestamp(r["finished_at"], self.ws.tz).strftime("%H:%M")

        def name(r: dict[str, Any]) -> str:
            return r["task_title"] or "" if r["task_id"] else f"{r['agent_name']} turn {r['number']}"

        out: list[str] = []
        failed = [r for r in runs if r["status"] in FAILURES]
        asking = {r["id"] for r in self.db.q(f"SELECT r.id FROM runs r WHERE {ASKING}")}
        waiting = [r for r in runs if r["id"] in asking]
        if failed:
            out += ["## Failed", ""] + [
                f"- {when(r)} · {name(r)}" + ("" if r["task_id"] is None else f" run {r['number']}")
                + f" {STATUS_WORDS.get(r['status'], r['status'])}: {P.first_line(r['error'], 160) or 'no error text'}"
                for r in failed] + [""]
        if waiting:
            out += ["## Waiting for you", ""] + [f"- {when(r)} · {name(r)}: {P.first_line(r['question'], 200)}"
                                                 for r in waiting] + [""]
        by_agent: dict[str, list[str]] = {}
        for r in runs:
            if r["agent_id"] is None or r["agent_name"] is None:
                continue
            lines = by_agent.setdefault(r["agent_name"], [])
            if r["task_id"] is None:
                lines.append(f"- {when(r)} · turn {r['number']} · {STATUS_WORDS.get(r['status'], r['status'])}"
                             + (f" · {r['summary']}" if r["summary"] else ""))
            changed = jload(r["changed"], [])
            for file, word in (("MEMORY.md", "Memory updated"), ("AGENT.md", "Instructions updated")):
                if file in changed:
                    lines.append(f"- {word}: {P.commit_subject(r['number'], r['result'])}")
        if by_agent:
            out += ["## Agents", ""]
            for agent_name in sorted(by_agent, key=str.lower):
                out += [f"### {agent_name}", ""] + by_agent[agent_name] + [""]
        by_task: dict[str, list[str]] = {}
        for r in runs:
            if r["task_id"] is not None:
                by_task.setdefault(r["task_title"] or "A task", []).append(
                    f"- {when(r)} · run {r['number']} · {STATUS_WORDS.get(r['status'], r['status'])}"
                    + (f" · {r['summary'] or P.first_line(r['error'], 160)}" if r["summary"] or r["error"] else ""))
        if by_task:
            out += ["## Tasks", ""]
            for title in sorted(by_task, key=str.lower):
                out += [f"### {title}", ""] + by_task[title] + [""]
        base = self.ws.settings.public_url.rstrip("/")
        if base:
            out.append(f"Open PingBuddy: {base}/app/")
        return {"subject": subject, "body": "\n".join(out).strip() + "\n", "empty": False}

    def send_digest(self) -> dict[str, Any]:
        if not self.ws.mail.target():
            return {"ok": False, "error": "Link Ping Mail in Settings first."}
        d = self.digest()
        if d["empty"]:
            return {"ok": False, "error": "Nothing happened in the last 24 hours, so there is nothing to send."}
        mail = {"subject": d["subject"], "body": d["body"], "priority": "low", "sender": "PingBuddy", "kind": "app",
                "thread": "pingbuddy-digest", "source": {"app": "pingbuddy", "ref": "digest"}}
        mail_id, err = self._send_mail(mail, "pings")
        row = {"run_id": None, "agent_id": None, "task_id": None, "event": "digest", "priority": "low"}
        self._settle(row, [], [], "", mail, mail_id, err)
        return {"ok": bool(mail_id), "error": err + (" Trying again." if err else "")}

    def _digest_due(self) -> None:
        """Once a day at digest.at; a server that was down at that minute sends it at its first tick that day."""
        d = self.config()["digest"]
        if not d["enabled"] or not self.ws.mail.target():
            return
        local = datetime.fromtimestamp(self.ws.now(), self.ws.tz)
        day = local.date().isoformat()
        if local.hour * 60 + local.minute < minutes(d["at"]) or self.db.meta("digest_day") == day:
            return
        self.db.set_meta("digest_day", day)
        if not self.digest()["empty"]:
            self.send_digest()

    # ------------------------------------------------------------------------------------------ the log

    def list(self, limit: int = 50, agent: Any = None, task: Any = None,
             start: str | None = None, end: str | None = None, by: str | None = None) -> list[dict[str, Any]]:
        extra, eargs = changes.within(self.ws, start, end, by, "p.at", "p.at")
        where, args = list(extra), list(eargs)
        if agent not in (None, ""):
            where.append("p.agent_id=?")
            args.append(self.ws.agent_row(agent, deleted=None)["id"])
        if task not in (None, ""):
            where.append("p.task_id=?")
            args.append(self.ws.task_row(task, deleted=None)["id"])
        rows = self.db.q(
            "SELECT p.*, t.title AS task_title, a.name AS agent_name, r.summary FROM pings p "
            "LEFT JOIN tasks t ON t.id=p.task_id LEFT JOIN agents a ON a.id=p.agent_id LEFT JOIN runs r ON r.id=p.run_id"
            + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY p.id DESC LIMIT ?",
            (*args, max(1, min(200, int(limit)))))
        return [self.out(p) for p in rows]

    @staticmethod
    def out(p: dict[str, Any]) -> dict[str, Any]:
        title = p["task_title"] or p["agent_name"] or {"digest": "Digest", "held": "Held results"}.get(p["event"], "")
        return {"id": p["id"], "at": iso(p["at"]), "run_id": p["run_id"], "agent_id": p["agent_id"],
                "task_id": p["task_id"], "event": p["event"], "chat": p["chat"], "mail": p["mail"],
                "priority": p["priority"], "mail_id": p["mail_id"], "error": p["error"],
                "title": title, "summary": p["summary"] or ""}

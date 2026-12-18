"""The Pingset link: each linked agent is a Pingset bot. One long-poll thread per agent turns chat messages and
button presses into turns; one worker thread sends status lines, replies, notes and the profile in order, so a
slow or missing Pingset never holds up a run."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from . import prompt as P
from . import schedule as sched
from .agents import activity_line
from .db import Actor, Invalid, PingError, iso, jload

PINGSET = Actor("Pingset", "system")
UNDO_PREFIX = "undo:"
REPLY_CAP = 12_000
LINE_EVERY_S = 5
BACKOFF_MAX_S = 60
FAILED = {
    "timeout": "I stopped at my time limit ({minutes} min).",
    "limited": "I hit a usage limit; try again later.",
    "stopped": "Stopped.",
    "cancelled": "Stopped.",
}


class LinkError(Exception):
    pass


class PingsetLink:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="pingbuddy-pingset")
        self.polls: dict[int, tuple[tuple[str, str], threading.Event, threading.Thread]] = {}
        self.lines: dict[int, tuple[float, str]] = {}  # run id → (when sent, line)
        self.closing = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------------------------------ plumbing

    def url(self) -> str:
        return self.ws.config()["pingset"]["url"]

    def call(self, url: str, key: str, method: str, path: str, body: Any = None, params: Any = None,
             timeout: float = 20) -> dict[str, Any]:
        for attempt in range(3):
            try:
                r = httpx.request(method, f"{url}/api/v1/bot{path}", json=body, params=params, timeout=timeout,
                                  headers={"Authorization": "Bearer " + key}, follow_redirects=False)
            except httpx.HTTPError as e:
                raise LinkError(f"Can't reach Pingset: {type(e).__name__}.") from None
            if r.status_code == 429 and attempt < 2:
                self.closing.wait(min(BACKOFF_MAX_S, float(r.headers.get("retry-after") or 5)))
                continue
            if r.status_code >= 300:
                try:
                    detail = r.json().get("detail") or ""
                except ValueError:
                    detail = ""
                raise LinkError(f"Pingset answered {r.status_code}" + (f": {detail}" if detail else "") + ".")
            try:
                return r.json()
            except ValueError:
                raise LinkError("Pingset sent something that isn't JSON.") from None
        raise LinkError("Pingset is rate limiting this agent.")

    def me(self, key: str) -> dict[str, Any]:
        """Check a bot key (saving an agent); 400 with the reason when Pingset says no."""
        url = self.url()
        if not url:
            raise Invalid("Set the Pingset URL in Settings first.")
        try:
            return self.call(url, key, "GET", "/me", timeout=10).get("agent") or {}
        except LinkError as e:
            raise Invalid(f"Pingset didn't accept the key. {e}") from None

    def target(self, agent_id: int) -> tuple[dict[str, Any], str, str] | None:
        row = self.ws.db.one("SELECT * FROM agents WHERE id=?", (agent_id,))
        url = self.url()
        key = self.ws.vault.open(row["pingset_key"]) if row else ""
        return (row, url, key) if row and url and key else None

    def _error(self, agent_id: int, text: str) -> None:
        if self.ws.db.x("UPDATE agents SET pingset_error=? WHERE id=? AND pingset_error<>?",
                        (text[:300], agent_id, text[:300])).rowcount:
            self.ws.bus.publish({"type": "agent.changed", "id": agent_id})

    def drain(self) -> None:
        """Wait until everything queued went out (tests)."""
        self.pool.submit(lambda: None).result()

    # ------------------------------------------------------------------------------------------ long-polls

    def sync(self) -> None:
        """One long-poll per enabled agent with a key, while a Pingset URL is set."""
        if self.closing.is_set():
            return
        url = self.url()
        want: dict[int, tuple[str, str]] = {}
        if url:
            for row in self.ws.db.q("SELECT id, pingset_key FROM agents WHERE deleted_at IS NULL AND enabled=1 "
                                    "AND pingset_key IS NOT NULL"):
                key = self.ws.vault.open(row["pingset_key"])
                if key:
                    want[row["id"]] = (url, key)
        with self._lock:
            for aid, (sig, stop, th) in list(self.polls.items()):
                if want.get(aid) != sig or not th.is_alive():
                    stop.set()
                    del self.polls[aid]
            for aid, sig in want.items():
                if aid not in self.polls:
                    stop = threading.Event()
                    th = threading.Thread(target=self._poll, args=(aid, sig, stop), daemon=True,
                                          name=f"pingbuddy-pingset-{aid}")
                    self.polls[aid] = (sig, stop, th)
                    th.start()

    def close(self) -> None:
        self.closing.set()
        with self._lock:
            for _, stop, _ in self.polls.values():
                stop.set()
            self.polls.clear()
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _poll(self, agent_id: int, sig: tuple[str, str], stop: threading.Event) -> None:
        url, key = sig
        wait = self.ws.settings.pingset_wait
        delay = 1.0
        while not stop.is_set() and not self.closing.is_set():
            cursor = self.ws.db.val("SELECT pingset_cursor FROM agents WHERE id=?", (agent_id,))
            params: dict[str, Any] = {"wait": wait} | ({"since": cursor} if cursor else {})
            try:
                got = self.call(url, key, "GET", "/updates", params=params, timeout=wait + 15)
            except LinkError as e:
                self._error(agent_id, str(e))
                stop.wait(delay)
                delay = min(BACKOFF_MAX_S, delay * 2)
                continue
            if stop.is_set():
                return
            delay = 1.0
            self._error(agent_id, "")
            for u in got.get("updates") or []:
                try:
                    self._update(agent_id, u)
                except PingError:
                    pass
            if got.get("cursor"):
                self.ws.db.x("UPDATE agents SET pingset_cursor=? WHERE id=?", (str(got["cursor"]), agent_id))

    def _update(self, agent_id: int, u: dict[str, Any]) -> None:
        agent = self.ws.db.one("SELECT * FROM agents WHERE id=? AND deleted_at IS NULL", (agent_id,))
        if not agent:
            return
        if u.get("type") == "message":
            m = u.get("message") or {}
            if str(m.get("sender_id") or "") == agent["pingset_user_id"]:
                return
            chat_id = str(u.get("chat_id") or m.get("chat_id") or "")
            text = (m.get("body") or "").strip()
            media = m.get("media")
            if isinstance(media, dict):
                kind = m.get("kind") or media.get("category") or "file"
                note = f"[{kind} attached: {media.get('filename') or 'a file'}; attachments aren't read yet]"
                text = f"{text}\n{note}" if text else note
            trigger, sender, reply_to = "message", m.get("sender_name") or "", str(m.get("id") or "")
        elif u.get("type") == "action":
            if str(u.get("user_id") or "") != agent["pingset_user_id"]:
                self._action(agent, str(u.get("action") or ""), str(u.get("value") or ""), str(u.get("chat_id") or ""))
            return
        elif u.get("type") == "press":
            chat_id = str(u.get("chat_id") or "")
            button = str(u.get("button_id") or "")
            if button.startswith(UNDO_PREFIX):
                self._action(agent, "undo", button[len(UNDO_PREFIX):], chat_id)
                return
            text = f"[Button pressed: {self._label(agent_id, chat_id, u)}]"
            trigger, sender, reply_to = "press", "", str(u.get("message_id") or "")
        else:
            return
        if not text or not chat_id:
            return
        self.ws.db.x("UPDATE agents SET chat_id=? WHERE id=?", (chat_id, agent_id))
        run = self.ws.agent_turn(dict(agent, chat_id=chat_id), trigger, text, chat_id=chat_id, sender=sender,
                                 reply_to=reply_to)
        if run is None:
            self.send(agent_id, {"chat_id": chat_id, "body": self.ws.cap_text(agent),
                                 **({"reply_to_id": reply_to} if reply_to else {})})

    def _action(self, agent: dict[str, Any], action: str, value: str, chat_id: str) -> None:
        chat = chat_id or agent["chat_id"]
        if action == "stop":
            self.ws.stop_agent(PINGSET, agent, chat)
        elif action == "new_conversation":
            self.ws.new_session(PINGSET, agent["id"])
            if chat:
                self.send(agent["id"], {"chat_id": chat, "body": "Starting a new conversation.", "note": True})
        elif action == "undo" and value:
            self.ws.undo_change(PINGSET, agent["id"], value, chat_id=chat)

    def _label(self, agent_id: int, chat_id: str, u: dict[str, Any]) -> str:
        """The pressed button's label, read from the card in the chat; the button id when it can't be found."""
        link = self.target(agent_id)
        if link and chat_id:
            try:
                got = self.call(link[1], link[2], "GET", f"/chats/{chat_id}/messages", params={"limit": 50})
                for m in got.get("messages") or []:
                    if str(m.get("id")) == str(u.get("message_id")):
                        for b in (m.get("card") or {}).get("buttons") or []:
                            if b.get("id") == u.get("button_id"):
                                return str(b.get("label") or b["id"])
            except LinkError:
                pass
        return str(u.get("button_id") or "a button")

    # ------------------------------------------------------------------------------------------ sending

    def send(self, agent_id: int, message: dict[str, Any]) -> None:
        self.pool.submit(self._post, agent_id, "POST", "/messages", message)

    def _post(self, agent_id: int, method: str, path: str, body: dict[str, Any]) -> None:
        link = self.target(agent_id)
        if not link:
            return
        try:
            self.call(link[1], link[2], method, path, body)
        except LinkError as e:
            self._error(agent_id, f"Couldn't send to Pingset: {e}")

    def _status(self, agent_id: int, state: str, line: str = "", chat_id: str = "") -> None:
        body: dict[str, Any] = {"state": state, "line": line[:120]}
        if chat_id:
            body["chat_id"] = chat_id
        self._post(agent_id, "POST", "/status", body)

    def run_started(self, run_id: int) -> None:
        r = self.ws.db.one("SELECT agent_id, chat_id, trigger FROM runs WHERE id=?", (run_id,))
        if r and r["agent_id"] and self.target(r["agent_id"]):
            line = "Undoing a change" if r["trigger"] == "undo" else "Starting"
            self.lines[run_id] = (time.monotonic(), line)
            self.pool.submit(self._status, r["agent_id"], "working", line, r["chat_id"])

    def run_event(self, run_id: int, tool_text: str) -> None:
        """A new tool event: send its line when it changed and the last one went out 5 s ago or more."""
        line = activity_line(tool_text)
        sent, last = self.lines.get(run_id, (0.0, ""))
        if line == last or time.monotonic() - sent < LINE_EVERY_S:
            return
        r = self.ws.db.one("SELECT agent_id, chat_id FROM runs WHERE id=?", (run_id,))
        if r and self.target(r["agent_id"]):
            self.lines[run_id] = (time.monotonic(), line)
            self.pool.submit(self._status, r["agent_id"], "working", line, r["chat_id"])

    def run_finished(self, run_id: int) -> None:
        self.lines.pop(run_id, None)
        r = self.ws.db.one("SELECT agent_id FROM runs WHERE id=?", (run_id,))
        if r and r["agent_id"] and self.target(r["agent_id"]):
            self.pool.submit(self._finished, run_id)

    def reply_text(self, r: dict[str, Any], minutes: int) -> str:
        if r["status"] in ("done", "needs_you"):
            text = r["result"].strip()
            if r["status"] == "needs_you" and r["question"]:
                text = f"{text}\n\n{r['question']}" if text else r["question"]
            text = text or "Done."
        elif r["status"] == "failed":
            text = "I couldn't finish: " + (P.first_line(r["error"], 300) or "the agent stopped with an error.")
        else:
            text = FAILED.get(r["status"], "").format(minutes=minutes)
        if len(text) > REPLY_CAP:
            base = self.ws.settings.public_url.rstrip("/")
            text = text[:REPLY_CAP] + f"… (the rest is in PingBuddy: {base}/app/#/run/{r['id']})"
        return text

    def _finished(self, run_id: int) -> None:
        try:
            r = self.ws.run_row(run_id)
        except PingError:
            return
        link = self.target(r["agent_id"])
        if not link:
            return
        agent = link[0]
        if r["trigger"] == "undo":
            self._undone(agent, r)
            return
        task = self.ws.db.one("SELECT * FROM tasks WHERE id=?", (r["task_id"],)) if r["task_id"] else None
        if task:  # a task of the agent: its result goes to the home chat unless quiet or never
            chat = agent["chat_id"]
            say = task["notify"] != "never" and r["notify"] != "quiet" and r["status"] not in ("skipped", "cancelled")
            minutes = task["time_limit_min"]
        else:
            chat, say, minutes = r["chat_id"], True, agent["time_limit_min"]
        text = self.reply_text(r, minutes) if say else ""
        if chat and text:
            msg: dict[str, Any] = {"chat_id": chat, "body": text}
            if r["reply_to"] and not task:
                msg["reply_to_id"] = r["reply_to"]
            self._post(agent["id"], "POST", "/messages", msg)
        changed = jload(r["changed"], [])
        subject = P.commit_subject(r["number"], r["result"])
        for name, word in (("MEMORY.md", "Memory updated"), ("AGENT.md", "Instructions updated")):
            if name in changed and (chat or agent["chat_id"]):
                self._post(agent["id"], "POST", "/messages", self.change_message(chat or agent["chat_id"],
                                                                                  f"{word}: {subject}", r["commit_sha"]))
        self._status(agent["id"], "needs_you" if r["status"] == "needs_you" else "idle",
                     P.first_line(r["question"], 120) if r["status"] == "needs_you" else "", chat)
        self._post(agent["id"], "PUT", "/profile", {"profile": self.profile(agent["id"])})

    @staticmethod
    def change_message(chat_id: str, text: str, commit: str) -> dict[str, Any]:
        """A card with Undo; a plain note when there is no commit to undo (git missing on the runner)."""
        if not commit:
            return {"chat_id": chat_id, "body": text, "note": True}
        return {"chat_id": chat_id, "card": {"text": text, "single_use": True,
                                             "buttons": [{"id": UNDO_PREFIX + commit, "label": "Undo", "style": "plain"}]}}

    def _undone(self, agent: dict[str, Any], r: dict[str, Any]) -> None:
        """An undo run: the result as a note, a failure as one short line, then the new profile."""
        chat = r["chat_id"] or agent["chat_id"]
        if chat and r["status"] == "done":
            self._post(agent["id"], "POST", "/messages", {"chat_id": chat, "body": r["result"] or "Undone.", "note": True})
        elif chat and r["status"] not in ("skipped",):
            line = P.first_line(r["error"], 300) if r["status"] == "failed" else ""
            self._post(agent["id"], "POST", "/messages",
                       {"chat_id": chat, "body": line or self.reply_text(r, 2)})
        self._status(agent["id"], "idle", "", chat)
        self._post(agent["id"], "PUT", "/profile", {"profile": self.profile(agent["id"])})

    def profile(self, agent_id: int) -> dict[str, Any]:
        a = self.ws.db.one("SELECT * FROM agents WHERE id=?", (agent_id,))
        tasks = self.ws.db.q("SELECT * FROM tasks WHERE agent_id=? AND deleted_at IS NULL ORDER BY id", (agent_id,))
        now = self.ws.now()
        return {
            "name": a["name"], "role": a["role"], "instructions": a["instructions"], "memory": a["memory"],
            "skills": jload(a["profile_skills"], []),
            "runs_on": {"agent": a["agent"], "model": a["model"], "effort": a["effort"], "folder": a["folder"]},
            "schedules": [{"title": t["title"], "schedule_text": sched.text(jload(t["schedule"]), self.ws.tz, now),
                           "next_run_at": iso(t["next_run_at"])} for t in tasks],
            "updated_at": iso(a["profile_at"]), "history": jload(a["history"], []),
        }

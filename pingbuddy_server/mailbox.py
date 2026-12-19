"""Agent mailboxes (contract 1.4): each enabled agent reads `<slug>@agents` in Ping Mail.

One thread per agent opens the mailbox with the mail link's send key, then long-polls its inbox and turns each new
mail into a `mail` turn. Attachments are downloaded into `<data>/mailfiles/<mail id>/` and go to the runner with the
turn, which writes them into `<agent folder>/work/mail/<mail id>/`."""

from __future__ import annotations

import base64
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .db import jdump, jload

OLD = "Ping Mail 0.3.0 or newer is needed"
TAKEN = "Another key reads this mailbox in Ping Mail. Save the agent again after freeing it there."
REOPEN_S = 600
BACKOFF_MAX_S = 60
WAIT_S = 25
FILE_MAX = 10 * 1024 * 1024  # Ping Mail's default limit per attachment
FILES_DAYS = 7
UNSAFE = re.compile(r"[^\w.-]+")


class Refused(Exception):
    """Ping Mail said no in a way waiting won't fix (409, 400): park until the agent is saved again."""


def safe_name(raw: Any, taken: set[str]) -> str:
    """A file name that stays inside its folder: no path parts, no leading dots, plain characters, unique."""
    base = UNSAFE.sub("_", os.path.basename(str(raw or "").replace("\\", "/")).strip()).lstrip("._")[:100] or "file"
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    name, n = base, 2
    while name.lower() in taken:
        name, n = f"{stem}-{n}{dot}{ext}", n + 1
    taken.add(name.lower())
    return name


class MailboxLink:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.polls: dict[int, tuple[tuple, threading.Event, threading.Thread]] = {}
        self.locks: dict[int, threading.Lock] = {}
        self.closing = threading.Event()
        self._lock = threading.Lock()

    @property
    def folder(self) -> Path:
        return self.ws.settings.data / "mailfiles"

    def out(self, agent: dict[str, Any]) -> dict[str, Any]:
        if not self.ws.mail.target():
            return {"address": "", "ok": None, "error": ""}
        ok = agent["mailbox_ok"]
        return {"address": f"{agent['slug']}@agents", "ok": None if ok is None else bool(ok),
                "error": agent["mailbox_error"]}

    def _state(self, agent_id: int, ok: bool | None, error: str = "") -> None:
        if self.ws.db.x("UPDATE agents SET mailbox_ok=?, mailbox_error=? WHERE id=? AND "
                        "(mailbox_ok IS NOT ? OR mailbox_error<>?)",
                        (None if ok is None else int(ok), error[:300], agent_id, None if ok is None else int(ok),
                         error[:300])).rowcount:
            self.ws.bus.publish({"type": "agent.changed", "id": agent_id})

    # ------------------------------------------------------------------------------------------ threads

    def sync(self) -> None:
        """One thread per enabled agent while the mail link is on. Saving an agent (updated_at) restarts its thread."""
        if self.closing.is_set():
            return
        target = self.ws.mail.target()
        want: dict[int, tuple] = {}
        if target:
            for a in self.ws.db.q("SELECT id, slug, name, role, updated_at FROM agents WHERE deleted_at IS NULL "
                                  "AND enabled=1"):
                want[a["id"]] = (*target, a["slug"], a["name"], a["role"], a["updated_at"])
        with self._lock:
            for aid, (sig, stop, th) in list(self.polls.items()):
                if want.get(aid) != sig or not th.is_alive():
                    stop.set()
                    del self.polls[aid]
            for aid, sig in want.items():
                if aid not in self.polls:
                    stop = threading.Event()
                    th = threading.Thread(target=self._run, args=(aid, sig, stop), daemon=True,
                                          name=f"pingbuddy-mailbox-{aid}")
                    self.polls[aid] = (sig, stop, th)
                    th.start()

    def close(self) -> None:
        self.closing.set()
        with self._lock:
            for _, stop, _ in self.polls.values():
                stop.set()
            self.polls.clear()

    def _run(self, agent_id: int, sig: tuple, stop: threading.Event) -> None:
        url, key, slug, name, role, _ = sig
        h = {"Authorization": "Bearer " + key}
        delay = 1.0
        while not stop.is_set() and not self.closing.is_set():
            try:
                self._open(agent_id, url, h, slug, name, role)
                self._start_cursor(agent_id, url, h, slug)
                self._read(agent_id, url, h, slug, stop)
            except Refused as e:
                self._state(agent_id, False, str(e))
                stop.wait()
                return
            except LookupError:  # 404: an older Ping Mail, or the mailbox was deleted there
                self._state(agent_id, False, OLD)
                stop.wait(REOPEN_S)
            except (httpx.HTTPError, ValueError, RuntimeError) as e:
                self._state(agent_id, False, str(e) if isinstance(e, RuntimeError)
                            else f"Can't reach Ping Mail ({type(e).__name__}).")
                stop.wait(delay)
                delay = min(BACKOFF_MAX_S, delay * 2)

    @staticmethod
    def _check(r: httpx.Response) -> Any:
        if r.status_code == 404:
            raise LookupError
        if r.status_code in (400, 403, 409):
            if r.status_code == 400:
                try:
                    detail = r.json().get("detail") or ""
                except ValueError:
                    detail = ""
                raise Refused(f"Ping Mail refused the mailbox: {detail or 'bad name'}.")
            raise Refused(TAKEN)
        if r.status_code >= 300:
            raise RuntimeError(f"Ping Mail answered {r.status_code}.")
        return r.json()

    def _open(self, agent_id: int, url: str, h: dict[str, str], slug: str, name: str, role: str) -> None:
        self._check(httpx.put(f"{url}/api/v1/mailboxes/{slug}", headers=h, timeout=20,
                              json={"display": name[:60], "description": role[:300]}))
        self._state(agent_id, True)

    def _start_cursor(self, agent_id: int, url: str, h: dict[str, str], slug: str) -> None:
        """On the first start the cursor goes to the newest mail, so old mail never starts a turn."""
        if self.ws.db.val("SELECT mail_cursor FROM agents WHERE id=?", (agent_id,)) is not None:
            return
        after = 0
        while True:
            mails = self._check(httpx.get(f"{url}/api/v1/mailboxes/{slug}/inbox", headers=h, timeout=20,
                                          params={"after": after, "wait": 0})).get("mails") or []
            if not mails:
                break
            after = max(int(m["id"]) for m in mails)
        self.ws.db.x("UPDATE agents SET mail_cursor=? WHERE id=? AND mail_cursor IS NULL", (after, agent_id))

    def _read(self, agent_id: int, url: str, h: dict[str, str], slug: str, stop: threading.Event) -> None:
        wait = min(WAIT_S, self.ws.settings.mail_wait)
        while not stop.is_set() and not self.closing.is_set():
            cursor = self.ws.db.val("SELECT mail_cursor FROM agents WHERE id=?", (agent_id,), 0)
            got = self._check(httpx.get(f"{url}/api/v1/mailboxes/{slug}/inbox", headers=h, timeout=wait + 15,
                                        params={"after": cursor, "wait": wait}))
            if stop.is_set():
                return  # a newer thread reads from the same cursor
            for m in sorted(got.get("mails") or [], key=lambda m: int(m["id"])):
                self._take(agent_id, url, h, m)

    # ------------------------------------------------------------------------------------------ a new mail

    def _take(self, agent_id: int, url: str, h: dict[str, str], m: dict[str, Any]) -> None:
        """Turn one mail into a turn, once: the cursor moves under a per-agent lock."""
        with self.locks.setdefault(agent_id, threading.Lock()):
            agent = self.ws.db.one("SELECT * FROM agents WHERE id=? AND deleted_at IS NULL AND enabled=1", (agent_id,))
            if not agent or int(m["id"]) <= (agent["mail_cursor"] or 0):
                return
            lines = self._download(url, h, m)
            sender = str((m.get("from") or {}).get("name") or "you")
            subject = str(m.get("subject") or "(no subject)")
            text = f"Mail from {sender} · {subject}\n\n{(m.get('body') or '').strip()}".strip()
            if lines:
                text += "\n\n" + "\n".join(lines)
            self.ws.agent_turn(agent, "mail", text, sender=sender, mail={"id": int(m["id"]), "subject": subject})
            self.ws.db.x("UPDATE agents SET mail_cursor=? WHERE id=?", (int(m["id"]), agent_id))

    def _download(self, url: str, h: dict[str, str], m: dict[str, Any]) -> list[str]:
        """Save the mail's attachments; one line per file for the turn's input."""
        lines: list[str] = []
        taken: set[str] = set()
        folder = self.folder / str(int(m["id"]))
        for att in m.get("attachments") or []:
            name = safe_name(att.get("name"), taken)
            rel = f"work/mail/{int(m['id'])}/{name}"
            size = int(att.get("size") or 0)
            if size > FILE_MAX:
                lines.append(f"Attachment {name}: not downloaded, larger than {FILE_MAX // 1048576} MB.")
                continue
            try:
                data = self._fetch(url, h, int(att["id"]))
            except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as e:
                lines.append(f"Attachment {name}: couldn't download it ({e if isinstance(e, RuntimeError) else type(e).__name__}).")
                continue
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
            lines.append(f"Attachment: {rel}")
        return lines

    @staticmethod
    def _fetch(url: str, h: dict[str, str], att_id: int) -> bytes:
        with httpx.stream("GET", f"{url}/api/v1/attachments/{att_id}", params={"download": 1}, headers=h,
                          timeout=60) as r:
            if r.status_code >= 300:
                raise RuntimeError(f"Ping Mail answered {r.status_code}")
            data = bytearray()
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > FILE_MAX:
                    raise RuntimeError(f"larger than {FILE_MAX // 1048576} MB")
            return bytes(data)

    # ------------------------------------------------------------------------------------------ the runner side

    def files(self, run: dict[str, Any]) -> dict[str, Any]:
        """The attachments of a mail turn, for `/runner/next` `files` (base64 in `data`)."""
        out: dict[str, Any] = {}
        for m in jload(run["mails"], []):
            folder = self.folder / str(int(m["id"]))
            if folder.is_dir():
                for f in sorted(folder.iterdir()):
                    if f.is_file() and not f.is_symlink():
                        out[f"work/mail/{int(m['id'])}/{f.name}"] = {
                            "mode": "replace", "text": "", "data": base64.b64encode(f.read_bytes()).decode()}
        return out

    def clean(self) -> None:
        """Downloaded attachments older than a week are gone from the server (the agent folder keeps its copy)."""
        if not self.folder.is_dir():
            return
        cutoff = time.time() - FILES_DAYS * 86400
        for d in self.folder.iterdir():
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)


def mail_list(run: dict[str, Any], mail: dict[str, Any]) -> str:
    """A turn's `mails` with one more."""
    return jdump(jload(run["mails"], []) + [mail])

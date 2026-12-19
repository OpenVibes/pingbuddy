"""The optional Ping Mail link: mails out (pings.py decides which), replies back in.

The `send` key is sealed with a Fernet key in `<data>/secret.key`. A failed send is shown in Settings.
Each question mailed with `needs_reply` gets a thread that long-polls the mail's replies for up to 7 days.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .db import Actor, PingError
from .prompt import first_line

FAILURES = ("failed", "timeout", "limited")
POLL_DAYS = 7
BODY_CAP = 20_000
MAIL = Actor("Ping Mail", "system")


class MailError(Exception):
    pass


class Vault:
    def __init__(self, data: Path) -> None:
        p = data / "secret.key"
        if not p.exists():
            with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(Fernet.generate_key())
        self.f = Fernet(p.read_bytes().strip())

    def lock(self, value: str | None) -> str | None:
        return self.f.encrypt(value.encode()).decode() if value else None

    def open(self, value: str | None) -> str:
        if not value:
            return ""
        try:
            return self.f.decrypt(value.encode()).decode()
        except InvalidToken:
            return ""


class MailLink:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.pollers: dict[int, threading.Thread] = {}
        self.closing = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------------------------------ plumbing

    def target(self) -> tuple[str, str] | None:
        m = self.ws.config()["mail"]
        key = self.ws.vault.open(m["key"])
        return (m["url"], key) if m["enabled"] and m["url"] and key else None

    @staticmethod
    def health(url: str) -> tuple[bool, str]:
        try:
            r = httpx.get(url + "/api/v1/health", timeout=8, follow_redirects=False)
            if r.status_code != 200 or not r.json().get("ok"):
                return False, f"The mail server answered {r.status_code}."
            return True, ""
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            return False, f"Can't reach the mail server: {type(e).__name__}."

    def test(self) -> dict[str, Any]:
        cfg = self.ws.config()
        url = cfg["mail"]["url"]
        ok, error = self.health(url) if url else (False, "Set the mail server URL first.")
        cfg["mail"]["ok"], cfg["mail"]["error"] = ok, error
        self.ws.save_config(cfg)
        self.ws.bus.publish({"type": "settings.changed", "id": 0})
        return {"ok": ok, "error": error}

    def _state(self, ok: bool, error: str = "") -> None:
        cfg = self.ws.config()
        if (cfg["mail"]["ok"], cfg["mail"]["error"]) != (ok, error):
            cfg["mail"]["ok"], cfg["mail"]["error"] = ok, error
            self.ws.save_config(cfg)
            self.ws.bus.publish({"type": "settings.changed", "id": 0})

    def drain(self) -> None:
        """Wait until every queued ping went out (tests)."""
        self.ws.pings.drain()

    def close(self) -> None:
        self.closing.set()

    # ------------------------------------------------------------------------------------------ sending

    def send(self, mail: dict[str, Any]) -> int:
        """Send one mail; returns its id in Ping Mail, or raises MailError with the reason."""
        target = self.target()
        if not target:
            raise MailError("Ping Mail isn't linked.")
        url, key = target
        try:
            resp = httpx.post(url + "/api/v1/mails", json=mail, timeout=20, follow_redirects=False,
                              headers={"Authorization": "Bearer " + key})
            if resp.status_code >= 300:
                raise MailError(f"Ping Mail answered {resp.status_code}.")
            mail_id = int(resp.json()["mail"]["id"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            self._state(False, f"Last mail not sent: can't reach Ping Mail ({type(e).__name__}).")
            raise MailError(f"Can't reach Ping Mail ({type(e).__name__}).") from None
        except MailError as e:
            self._state(False, f"Last mail not sent: {e}")
            raise
        self._state(True)
        return mail_id

    def compose(self, r: dict[str, Any], t: dict[str, Any], priority: str) -> dict[str, Any]:
        """A task run's mail (the 1.0 composition: a thread per task); pings.py decides whether it goes."""
        status = r["status"]
        failure = status in FAILURES
        if status == "needs_you":
            subject = r["question"]
        elif failure:
            word = {"failed": "failed", "timeout": "hit its time limit", "limited": "hit a usage limit"}[status]
            if r["error"] == "runner lost":
                word = "lost its runner"
            subject = f"Run {r['number']} {word}"
        else:
            subject = r["summary"] or f"Run {r['number']} done"
        parts = [r["summary"] or first_line(r["error"]) or subject, r["result"][:BODY_CAP]]
        if failure and r["error"]:
            parts.append("Error: " + r["error"][:2000])
        body = "\n\n".join(p for p in parts if p)
        mail: dict[str, Any] = {
            "subject": first_line(subject, 200) or "PingBuddy run", "body": body, "priority": priority,
            "sender": f"PingBuddy · {t['title']}", "kind": "agent", "thread": f"pingbuddy-task-{t['id']}",
            "source": {"app": "pingbuddy", "ref": f"run-{r['id']}"},
        }
        if status == "needs_you":
            mail["needs_reply"] = True
        base = self.ws.settings.public_url.rstrip("/")
        if base:
            mail["links"] = [{"label": "Open the run", "url": f"{base}/app/#/run/{r['id']}"}]
        return mail

    # ------------------------------------------------------------------------------------------ replies

    def watch(self, run_id: int) -> None:
        with self._lock:
            old = self.pollers.get(run_id)
            if old and old.is_alive():
                return
            th = threading.Thread(target=self._poll, args=(run_id,), daemon=True, name=f"pingbuddy-reply-{run_id}")
            self.pollers[run_id] = th
            th.start()

    def watch_all(self) -> None:
        """Start pollers for questions still waiting (after a restart)."""
        rows = self.ws.db.q(
            "SELECT id FROM runs WHERE status='needs_you' AND reply='' AND mail_id IS NOT NULL AND mailbox='' "
            "AND finished_at>?",
            (self.ws.now() - POLL_DAYS * 86400,),
        )
        for r in rows:
            self.watch(r["id"])

    def _waiting(self, run_id: int) -> dict[str, Any] | None:
        r = self.ws.db.one("SELECT * FROM runs WHERE id=?", (run_id,))
        if (not r or r["status"] != "needs_you" or r["reply"] or not r["mail_id"] or r["mailbox"]
                or self.ws.now() - (r["finished_at"] or 0) > POLL_DAYS * 86400):
            return None
        return r

    def _poll(self, run_id: int) -> None:
        wait = self.ws.settings.mail_wait
        while not self.closing.is_set():
            r = self._waiting(run_id)
            target = self.target()
            if not r or not target:
                return
            url, key = target
            try:
                resp = httpx.get(f"{url}/api/v1/mails/{r['mail_id']}/replies", params={"wait": wait},
                                 headers={"Authorization": "Bearer " + key}, timeout=wait + 15)
                resp.raise_for_status()
                replies = resp.json().get("replies") or []
            except (httpx.HTTPError, ValueError, AttributeError):
                self.closing.wait(min(30, wait))
                continue
            for m in replies:
                text = (m.get("body") or m.get("text") or m.get("choice") or "").strip()
                if text and self._waiting(run_id):
                    try:
                        self.ws.reply(MAIL, run_id, text, turn_trigger="message")
                    except PingError:
                        pass
                    return
            if not replies:
                self.closing.wait(1)

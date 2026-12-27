"""The shared workspace and its clock: a thread that wakes every 10 s to make due runs, fail runs whose
lease lapsed, retry and release pings, and once in a while clean up old history and the trash."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import schedule as sched
from .bus import Bus
from .config import Settings
from .db import DB, TooMany, jload
from .agents import Agents
from .changes import Changes
from .mail import MailLink, Vault
from .mailbox import MailboxLink
from .pings import Pings
from .pingset import PingsetLink
from .runs import Runs
from .tasks import Tasks

TICK_S = 10
MISSED_S = 180
HOUSEKEEPING_S = 600


class RateLimit:
    """At most `limit` hits per key in `window` seconds."""

    def __init__(self, limit: int = 30, window: float = 60) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[Any, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: Any) -> None:
        with self._lock:
            now = time.monotonic()
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise TooMany("Too many events for this task. Wait a minute.")
            q.append(now)


class Workspace(Tasks, Runs, Agents):
    def __init__(self, db: DB, settings: Settings, bus: Bus, now: Callable[[], float] = time.time) -> None:
        self.db, self.settings, self.bus, self.now = db, settings, bus, now
        self.tz = ZoneInfo(settings.tz)
        self.vault = Vault(settings.data)
        self.mail = MailLink(self)
        self.pingset = PingsetLink(self)
        self.pings = Pings(self)
        self.mailbox = MailboxLink(self)
        self.changes = Changes(self)
        self.changes.backfill()
        self.hits = RateLimit()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_housekeeping = 0.0

    def _pub(self, event: dict[str, Any]) -> None:
        """Publish on the SSE/runner bus after the current transaction commits."""
        self.db.after(lambda e=event: self.bus.publish(e))

    # ------------------------------------------------------------------------------------------ the clock

    def tick(self) -> int:
        """Make the runs that are due; returns how many were made."""
        now = self.now()
        paused = self.paused_all()
        made = 0
        due = self.db.q("SELECT * FROM tasks WHERE deleted_at IS NULL AND enabled=1 AND paused=0 "
                        "AND next_run_at IS NOT NULL AND next_run_at<=? ORDER BY next_run_at", (now,))
        for t in due:
            missed = now - t["next_run_at"] > MISSED_S
            if not paused and not (missed and t["missed"] == "skip"):
                self.due_run(t, "catchup" if missed else "schedule", scheduled_for=t["next_run_at"])
                made += 1
            nxt = sched.next_after(jload(t["schedule"]), now, self.tz)
            self.db.x("UPDATE tasks SET next_run_at=? WHERE id=?", (nxt, t["id"]))
            self.bus.publish({"type": "task.changed", "id": t["id"]})
        return made

    def housekeeping(self) -> None:
        self.history_cleanup()
        self.clean_trash()
        self.db.x("DELETE FROM runners WHERE last_seen<?", (self.now() - 7 * 86400,))
        self.db.x("DELETE FROM activity WHERE at<?", (self.now() - self.settings.history_days * 86400,))
        self.db.x("DELETE FROM pings WHERE at<? AND due IS NULL AND chat<>'held' AND mail<>'held'",
                  (self.now() - self.settings.history_days * 86400,))
        self.mail.watch_all()
        self.pingset.sync()
        self.mailbox.sync()
        self.mailbox.clean()

    def step(self) -> None:
        self.watchdog()
        self.tick()
        self.pings.tick()
        if time.monotonic() - self._last_housekeeping >= HOUSEKEEPING_S:
            self._last_housekeeping = time.monotonic()
            self.housekeeping()

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.step()
                except Exception as e:  # the clock must keep going; the next tick tries again
                    print(f"pingbuddy clock: {type(e).__name__}: {e}", flush=True)
                self._stop.wait(TICK_S)

        self._thread = threading.Thread(target=loop, daemon=True, name="pingbuddy-clock")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.mail.close()
        self.pingset.close()
        self.pings.close()
        self.mailbox.close()
        if self._thread:
            self._thread.join(5)

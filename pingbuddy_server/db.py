"""SQLite storage (WAL), schema version and migrations, errors and small helpers."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 6

# The schema as 0.1.0 made it (version 1). Later versions are reached through MIGRATIONS, also for new databases.
SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  password TEXT,
  role TEXT NOT NULL DEFAULT 'member',
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                  -- session | key
  name TEXT NOT NULL DEFAULT '',
  prefix TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full',  -- full | read | runner
  created_at REAL NOT NULL, last_used_at REAL, expires_at REAL
);

CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL, prompt TEXT NOT NULL,
  agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT '',
  fallback_agent TEXT NOT NULL DEFAULT '', folder TEXT NOT NULL DEFAULT '', runner TEXT NOT NULL DEFAULT 'any',
  mode TEXT NOT NULL DEFAULT 'fresh', schedule TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  paused INTEGER NOT NULL DEFAULT 0, tools TEXT,
  time_limit_min INTEGER NOT NULL, overlap TEXT NOT NULL, missed TEXT NOT NULL, retries INTEGER NOT NULL,
  retry_delay_min INTEGER NOT NULL, max_runs_per_day INTEGER NOT NULL, notify TEXT NOT NULL,
  mail_priority TEXT NOT NULL,
  event_hash TEXT, event_sealed TEXT,    -- the event token: SHA-256 to check it, Fernet-sealed to show event_url
  next_run_at REAL, run_count INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, deleted_at REAL
);

CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, trigger TEXT NOT NULL, status TEXT NOT NULL,
  scheduled_for REAL NOT NULL, created_at REAL NOT NULL, started_at REAL, finished_at REAL,
  runner TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'fresh',
  session_id TEXT NOT NULL DEFAULT '', resume TEXT NOT NULL DEFAULT '',
  parent_run_id INTEGER, attempt INTEGER NOT NULL DEFAULT 1,
  exit_code INTEGER, duration_s REAL, tokens_in INTEGER, tokens_out INTEGER, cost_usd REAL,
  result TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', notify TEXT,
  question TEXT NOT NULL DEFAULT '', reply TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  diffstat TEXT NOT NULL DEFAULT '', payload TEXT, mail_id INTEGER,
  prompt TEXT NOT NULL DEFAULT '', prompt_extra TEXT NOT NULL DEFAULT '',
  lease_hash TEXT, lease_until REAL, stop_requested INTEGER NOT NULL DEFAULT 0,
  event_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS runs_task ON runs(task_id, id);
CREATE INDEX IF NOT EXISTS runs_status ON runs(status, scheduled_for);

CREATE TABLE IF NOT EXISTS events(
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, at REAL NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  PRIMARY KEY(run_id, seq)
);

CREATE TABLE IF NOT EXISTS runners(
  name TEXT PRIMARY KEY, agents TEXT NOT NULL, slots INTEGER NOT NULL, busy INTEGER NOT NULL,
  version TEXT NOT NULL, workdir TEXT NOT NULL DEFAULT '', last_seen REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, who TEXT NOT NULL, via TEXT NOT NULL,
  action TEXT NOT NULL, target TEXT NOT NULL, summary TEXT NOT NULL, undo TEXT, undone INTEGER NOT NULL DEFAULT 0
);
"""

RUN_COLUMNS = (
    "id, task_id, number, trigger, status, scheduled_for, created_at, started_at, finished_at, runner, agent, model, "
    "effort, mode, session_id, resume, parent_run_id, attempt, exit_code, duration_s, tokens_in, tokens_out, cost_usd, "
    "result, summary, notify, question, reply, error, diffstat, payload, mail_id, prompt, prompt_extra, lease_hash, "
    "lease_until, stop_requested, event_count"
)

# Version n → SQL that upgrades n-1 to n; each runs in one transaction.
MIGRATIONS: dict[int, str] = {
    # Agents. Turns are runs without a task, so runs is rebuilt with a nullable task_id (SQLite can't drop NOT NULL).
    2: f"""
CREATE TABLE agents(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL DEFAULT '',
  agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT '',
  folder TEXT NOT NULL, runner TEXT NOT NULL DEFAULT 'any', tools TEXT, skills TEXT NOT NULL DEFAULT '[]',
  skills_dirty INTEGER NOT NULL DEFAULT 0,
  time_limit_min INTEGER NOT NULL, max_turns_per_day INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  session_id TEXT NOT NULL DEFAULT '',
  pingset_key TEXT, pingset_user_id TEXT NOT NULL DEFAULT '', chat_id TEXT NOT NULL DEFAULT '',
  pingset_error TEXT NOT NULL DEFAULT '', pingset_cursor TEXT,
  instructions TEXT NOT NULL DEFAULT '', memory TEXT NOT NULL DEFAULT '', profile_skills TEXT NOT NULL DEFAULT '[]',
  profile_commit TEXT NOT NULL DEFAULT '', profile_at REAL,
  turn_count INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, deleted_at REAL
);

ALTER TABLE tasks ADD COLUMN agent_id INTEGER REFERENCES agents(id);

CREATE TABLE runs_new(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, trigger TEXT NOT NULL, status TEXT NOT NULL,
  scheduled_for REAL NOT NULL, created_at REAL NOT NULL, started_at REAL, finished_at REAL,
  runner TEXT NOT NULL DEFAULT '', agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'fresh',
  session_id TEXT NOT NULL DEFAULT '', resume TEXT NOT NULL DEFAULT '',
  parent_run_id INTEGER, attempt INTEGER NOT NULL DEFAULT 1,
  exit_code INTEGER, duration_s REAL, tokens_in INTEGER, tokens_out INTEGER, cost_usd REAL,
  result TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', notify TEXT,
  question TEXT NOT NULL DEFAULT '', reply TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  diffstat TEXT NOT NULL DEFAULT '', payload TEXT, mail_id INTEGER,
  prompt TEXT NOT NULL DEFAULT '', prompt_extra TEXT NOT NULL DEFAULT '',
  lease_hash TEXT, lease_until REAL, stop_requested INTEGER NOT NULL DEFAULT 0,
  event_count INTEGER NOT NULL DEFAULT 0,
  agent_id INTEGER REFERENCES agents(id) ON DELETE CASCADE,
  chat_id TEXT NOT NULL DEFAULT '', input TEXT NOT NULL DEFAULT '', commit_sha TEXT NOT NULL DEFAULT '',
  changed TEXT NOT NULL DEFAULT '[]',
  sender TEXT NOT NULL DEFAULT '', reply_to TEXT NOT NULL DEFAULT ''   -- who wrote the input; the Pingset message to answer
);
INSERT INTO runs_new({RUN_COLUMNS}) SELECT {RUN_COLUMNS} FROM runs;
DROP TABLE runs;
ALTER TABLE runs_new RENAME TO runs;
CREATE INDEX runs_task ON runs(task_id, id);
CREATE INDEX runs_status ON runs(status, scheduled_for);
CREATE INDEX runs_agent ON runs(agent_id, id);
""",
    # Contract 1.2: the last commits of an agent's folder as the runner reported them, and whether a later turn
    # was told about an undo.
    3: "ALTER TABLE agents ADD COLUMN history TEXT NOT NULL DEFAULT '[]';\n"
       "ALTER TABLE runs ADD COLUMN told INTEGER NOT NULL DEFAULT 0;",
    # Contract 1.3: the ping log, and each agent's ping overrides. `payload` keeps what still has to go out (the
    # chat messages and the mail) while `due` says when to try again; `tries` counts the retries.
    4: """
ALTER TABLE agents ADD COLUMN pings TEXT NOT NULL DEFAULT '{"hours":null,"routes":{}}';
CREATE TABLE pings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL, run_id INTEGER, agent_id INTEGER, task_id INTEGER,
  event TEXT NOT NULL, chat TEXT NOT NULL, mail TEXT NOT NULL, priority TEXT NOT NULL,
  mail_id INTEGER, error TEXT NOT NULL DEFAULT '',
  payload TEXT, due REAL, tries INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX pings_due ON pings(due);
""",
    # Contract 1.4: agent mailboxes. `mail_cursor` is the last inbox mail read (NULL: not started yet); a mail turn
    # keeps the mails it answers in `mails`, and `mailbox` marks runs whose mail went out with the agent's mailbox
    # (their replies come through the mailbox, so no reply watcher).
    5: """
ALTER TABLE agents ADD COLUMN mail_cursor INTEGER;
ALTER TABLE agents ADD COLUMN mailbox_ok INTEGER;
ALTER TABLE agents ADD COLUMN mailbox_error TEXT NOT NULL DEFAULT '';
ALTER TABLE runs ADD COLUMN mails TEXT NOT NULL DEFAULT '[]';
ALTER TABLE runs ADD COLUMN mailbox TEXT NOT NULL DEFAULT '';
""",
    6: """
ALTER TABLE tasks ADD COLUMN ping_target TEXT NOT NULL DEFAULT '';
ALTER TABLE runners ADD COLUMN sessions TEXT NOT NULL DEFAULT '[]';
""",
}

# Nullable columns added after 0.1.0: schema_version stays 6 so 0.1.0 can still open the database.
ADDED: dict[str, tuple[str, ...]] = {
    "activity": ("kind TEXT", "title TEXT", "quiet INTEGER", "actor_type TEXT"),
    "runs": ("change_logged INTEGER",),
    "pings": ("change_logged INTEGER",),
}
ADDED_INDEXES = (
    "CREATE INDEX IF NOT EXISTS activity_at ON activity(at, id)",
    "CREATE INDEX IF NOT EXISTS runs_created ON runs(created_at)",
    "CREATE INDEX IF NOT EXISTS pings_at ON pings(at)",
)


class PingError(Exception):
    status = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class Invalid(PingError):
    status = 400


class Unauthorized(PingError):
    status = 401


class Forbidden(PingError):
    status = 403


class NotFound(PingError):
    status = 404


class Conflict(PingError):
    status = 409


class TooLarge(PingError):
    status = 413


class TooMany(PingError):
    status = 429


@dataclass(frozen=True)
class Actor:
    """Who made a change and how (web, api, mcp, runner, system)."""

    who: str
    via: str


SYSTEM = Actor("PingBuddy", "system")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        row = c.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            c.execute("INSERT INTO schema_version(version) VALUES(1)")
            c.commit()
        # Foreign keys stay off on this connection, so rebuilding a table keeps the rows that point at it.
        for v in range((row[0] if row else 1) + 1, SCHEMA_VERSION + 1):
            c.executescript(f"BEGIN;\n{MIGRATIONS[v]}\nUPDATE schema_version SET version={v};\nCOMMIT;")
        for table, columns in ADDED.items():
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for column in columns:
                if column.split()[0] not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        for idx in ADDED_INDEXES:
            c.execute(idx)
        c.commit()
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c = c
        return c

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    def after(self, fn: Any) -> None:
        """Run `fn` once the current transaction commits (or right away outside one); dropped on rollback."""
        if self.conn().in_transaction:
            callbacks = getattr(self._local, "after", None)
            if callbacks is None:
                callbacks = []
                self._local.after = callbacks
            callbacks.append(fn)
        else:
            fn()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        self._local.after = []
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            self._local.after = []
            c.execute("ROLLBACK")
            raise
        callbacks = self._local.after
        self._local.after = []
        for fn in callbacks:
            fn()

    def meta(self, key: str, default: Any = None) -> Any:
        return jload(self.val("SELECT value FROM meta WHERE key=?", (key,)), default)

    def set_meta(self, key: str, value: Any) -> None:
        self.x(
            "INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, jdump(value)),
        )

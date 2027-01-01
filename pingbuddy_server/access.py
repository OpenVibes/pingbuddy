"""What can be switched on for a person in PingBuddy, and which address needs what (gate.py reads the table).

Everybody who is let in sees the same shared workspace. A task runs a coding agent on the owner's computer, so `run`
is full access. Runners, webhooks (`events`) and heartbeats have their own secrets and go on as today.
"""

from .gate import ADMIN, ANY, OPEN
from .people import Feature

FEATURES = (
    Feature("see", "See the agents", "Tasks, runs, schedules, pings, digests, activity and live updates"),
    Feature("run", "Give agents work", "Make, change, start and stop tasks and agents: agents run on the owner's computer", needs="see"),
    Feature("agents", "Agent keys", "Give agents a key to this shared workspace", needs="see"),
)
NEWCOMERS = ()
RULES = (
    ("GET", "/api/v1/health", OPEN),
    ("GET", "/api/docs/**", OPEN),
    ("GET", "/api/openapi.json", OPEN),
    ("GET", "/api/v1/auth/state", OPEN),
    ("POST", "/api/v1/auth/login", OPEN),
    ("POST", "/api/v1/auth/register", OPEN),
    ("GET", "/api/v1/auth/sso/*", OPEN),
    ("POST", "/api/v1/auth/sso/*", OPEN),
    ("*", "/api/v1/auth/**", ANY),
    ("*", "/api/v1/users/**", ADMIN),
    ("PUT", "/api/v1/signup", ADMIN),
    ("*", "/api/v1/keys/**", "agents"),
    # Own secrets: webhooks check their event token, runners check their runner key (or `run` for a session).
    ("POST", "/api/v1/events/**", OPEN),
    ("POST", "/api/v1/runner/**", OPEN),
    # Admin-only server settings and sending digests to the owner's mail.
    ("PATCH", "/api/v1/settings", ADMIN),
    ("POST", "/api/v1/settings/mail/test", ADMIN),
    ("POST", "/api/v1/pings/digest/send", ADMIN),
    # Read-only POST helpers for scheduling.
    ("POST", "/api/v1/schedule/preview", "see"),
    ("POST", "/api/v1/schedule/parse", "see"),
    # Reading the shared workspace.
    *(("GET", f"/api/v1/{p}", "see") for p in (
        "today", "tasks", "tasks/**", "runs", "runs/**", "agents", "agents/**",
        "pings", "pings/digest/preview", "settings", "runners", "activity", "changes", "stream",
    )),
    # Making, changing, starting and stopping tasks and agents (runs code on the owner's computer).
    *(("WRITE", f"/api/v1/{p}", "run") for p in (
        "tasks", "tasks/**", "runs/**", "agents", "agents/**", "activity/*/undo",
    )),
)
STREAMS = ("/api/v1/stream",)
TOOLS = (
    dict.fromkeys(("overview", "list_tasks", "get_task", "list_runs", "get_run", "next_runs", "list_agents", "get_agent", "list_pings", "changes"), "see")
    | dict.fromkeys(("create_task", "update_task", "delete_task", "run_now", "pause_task", "resume_task", "stop_run", "reply", "continue_run",
                     "create_agent", "update_agent", "message_agent", "undo_change", "new_session"), "run")
    | dict.fromkeys(("update_pings", "send_digest"), ADMIN)
)

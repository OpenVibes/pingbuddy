"""MCP over streamable HTTP at /mcp with a Bearer pbk_ key. Read keys get the read tools; full keys all of them.
Tools return the same objects as the REST API, and every write is logged with via "mcp" and the key's name."""

from __future__ import annotations

import asyncio
import contextvars
from typing import Any, Optional, Union

from mcp import types
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import schedule as sched
from .db import Actor, Forbidden, Invalid, iso

INSTRUCTIONS = """PingBuddy runs the user's coding agents on a schedule. A task says what to do, with which agent,
in which folder and when; each time it fires it makes a run with a transcript and a result.
- Start with `overview` (running now, next runs, runs that need the owner, recent results).
- `task` arguments take an id or a title (case-insensitive, a unique part is enough).
- To schedule in plain words pass `when` ("every 15 minutes", "weekdays at 9:30", "in 40 min"); check with `next_runs`.
- Agents are long-lived helpers with their own folder, memory and conversation; `agent` arguments take an id, slug
  or name. `message_agent` queues a turn; its answer is the run's result (and goes to the agent's Pingset chat).
  `undo_change` reverts one commit from the agent's `profile.history`.
- Pings say where a finished run is announced (Pingset chat, Ping Mail) and when; `list_pings` shows what went out.
- Every change is logged in the owner's activity and can be undone there.
- To see what happened, call `changes` with a time range such as `yesterday` or `last 7 days`."""

Ref = Union[int, str]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RangeIn(In):
    from_: Optional[str] = Field(None, alias="from")
    to: Optional[str] = None
    by: Optional[str] = None


class ListTasks(RangeIn):
    q: str = ""


class TaskRef(In):
    task: Ref


class ListRuns(RangeIn):
    task: Optional[Ref] = None
    status: Optional[str] = None
    limit: int = 20


class ChangesIn(In):
    from_: Optional[str] = Field(None, alias="from")
    to: Optional[str] = None
    kinds: Optional[Union[str, list[str]]] = None
    actor: Optional[str] = None
    limit: int = 50
    cursor: Optional[str] = None


class GetRun(In):
    run: int
    events: bool = False


class NextRuns(In):
    schedule: dict[str, Any]
    count: int = 5


class TaskFields(In):
    schedule: Optional[dict[str, Any]] = None
    when: Optional[str] = None
    agent: Optional[str] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    folder: Optional[str] = None
    tools: Optional[list[str]] = None
    time_limit_min: Optional[int] = None
    notify: Optional[str] = None
    overlap: Optional[str] = None
    retries: Optional[int] = None
    fallback_agent: Optional[str] = None


class CreateTask(TaskFields):
    title: str
    prompt: str


class UpdateTask(TaskFields):
    task: Ref
    title: Optional[str] = None
    prompt: Optional[str] = None


class RunNow(In):
    task: Ref
    prompt_extra: str = ""


class RunRef(In):
    run: int


class ReplyIn(In):
    run: int
    text: str


class ContinueIn(In):
    run: int
    text: str = ""


class AgentRef(In):
    agent: Ref


class AgentFields(In):
    role: Optional[str] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    skills: Optional[list[str]] = None
    tools: Optional[list[str]] = None
    time_limit_min: Optional[int] = None


class CreateAgent(AgentFields):
    name: str
    agent: Optional[str] = None


class UpdateAgent(AgentFields):
    agent: Ref
    name: Optional[str] = None
    cli: Optional[str] = None


class MessageAgent(In):
    agent: Ref
    text: str


class UndoChange(In):
    agent: Ref
    commit: str


class ListPings(RangeIn):
    limit: int = 50
    agent: Optional[Ref] = None
    task: Optional[Ref] = None


class UpdatePings(In):
    routes: Optional[dict[str, Any]] = None
    quiet: Optional[dict[str, Any]] = None
    digest: Optional[dict[str, Any]] = None
    long_reply_chars: Optional[int] = None


READ: dict[str, tuple[type[In], str]] = {
    "overview": (In, "What is running now, the next runs, runs waiting for the owner, recent results and runners."),
    "list_tasks": (ListTasks, "List tasks, optionally filtered by words in the title or prompt."),
    "get_task": (TaskRef, "One task by id or title."),
    "list_runs": (ListRuns, "Recent runs, newest first, optionally of one task and with one status."),
    "get_run": (GetRun, "One run; with events=true also the last 200 transcript events."),
    "next_runs": (NextRuns, "The next times a schedule would fire, and the schedule in plain words."),
    "list_agents": (RangeIn, "List the agents with their status, profile and last turn."),
    "get_agent": (AgentRef, "One agent by id, slug or name."),
    "list_pings": (ListPings, "The latest pings (what was sent to the chat and to Ping Mail, held or failed), "
                              "newest first, optionally of one agent or task."),
    "changes": (ChangesIn, "What was created, changed, deleted, finished or failed, newest first."),
}
WRITE: dict[str, tuple[type[In], str]] = {
    "create_task": (CreateTask, "Make a task. Give `schedule` (an object) or `when` (plain words); neither means manual."),
    "update_task": (UpdateTask, "Change a task. Only the fields you pass change."),
    "delete_task": (TaskRef, "Move a task to the trash (the owner can restore it for 30 days)."),
    "run_now": (RunNow, "Run a task once now, optionally with extra instructions for this run."),
    "pause_task": (TaskRef, "Pause a task's schedule. Run now still works."),
    "resume_task": (TaskRef, "Resume a paused task's schedule."),
    "stop_run": (RunRef, "Stop a queued or running run."),
    "reply": (ReplyIn, "Answer a run that asked a question; makes a follow-up run in the same session."),
    "continue_run": (ContinueIn, "Reopen a finished run's conversation in a tmux session on its runner (claude, codex "
                                 "or opencode), with `text` as the first message when given. Returns the new run."),
    "create_agent": (CreateAgent, "Make an agent (`agent` is the CLI: claude, codex, agy, opencode or gemini). "
                                  "Its first turn writes AGENT.md from `role`; `skills` are Tasteful keys (category/slug)."),
    "update_agent": (UpdateAgent, "Change an agent (`agent` names it; `cli` changes its CLI). Only the fields you pass change."),
    "message_agent": (MessageAgent, "Send an agent a message; returns the turn (a run) that will answer it."),
    "undo_change": (UndoChange, "Undo one of an agent's changes: the commit (from its profile history) is reverted "
                                "in its folder. Returns the undo run."),
    "new_session": (AgentRef, "Start a new conversation: the agent's next turn doesn't continue the old one."),
    "update_pings": (UpdatePings, "Change the ping settings. routes: {reply|needs_you|result|failed: {chat: bool, "
                                  "mail: off|always|if_long, priority: low|normal|high|urgent}}; quiet: {enabled, "
                                  "from, to} and digest: {enabled, at} with local HH:MM times; long_reply_chars "
                                  "300..12000. Only what you pass changes. Returns the full ping settings."),
    "send_digest": (In, "Mail the digest of the last 24 hours now (Ping Mail must be linked)."),
}

OWNER = ("update_pings", "send_digest")  # settings, as PATCH /settings: owner only

caller: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("pingbuddy_caller")


class Tools:
    def __init__(self, app: Any) -> None:
        self.app = app

    @property
    def ws(self) -> Any:
        return self.app.state.ws

    def call(self, token: dict[str, Any], name: str, arguments: dict[str, Any] | None) -> Any:
        if name in WRITE and token["scope"] != "full":
            raise Forbidden("Use a full API key to change things.")
        if name in OWNER and token.get("role") != "owner":
            raise Forbidden("Only the owner can change settings.")
        spec = READ.get(name) or WRITE.get(name)
        if not spec:
            raise Invalid("Unknown tool.")
        args = spec[0].model_validate(arguments or {}).model_dump(exclude_unset=True)
        return getattr(self, name)(Actor(token["name"] or "API key", "mcp"), **args)

    def _fields(self, kw: dict[str, Any]) -> dict[str, Any]:
        when = kw.pop("when", None)
        if when is not None:
            if kw.get("schedule") is not None:
                raise Invalid("Give schedule or when, not both.")
            s = sched.parse(when, self.ws.tz, self.ws.now())
            if s is None:
                raise Invalid(f"Couldn't read “{when}” as a schedule. Try \"every 15 minutes\" or \"weekdays at 9:30\".")
            kw["schedule"] = s
        return kw

    def overview(self, a: Actor) -> dict[str, Any]:
        return self.ws.today()

    def list_tasks(self, a: Actor, q: str = "", from_: str | None = None,
                   to: str | None = None, by: str | None = None) -> dict[str, Any]:
        return {"tasks": self.ws.tasks(q, start=from_, end=to, by=by)}

    def get_task(self, a: Actor, task: Ref) -> dict[str, Any]:
        return self.ws.task(task)

    def list_runs(self, a: Actor, task: Ref | None = None, status: str | None = None, limit: int = 20,
                  from_: str | None = None, to: str | None = None, by: str | None = None) -> dict[str, Any]:
        task_id = self.ws.task_row(task, deleted=None)["id"] if task is not None else None
        runs, more = self.ws.runs(task_id, status, None, limit, start=from_, end=to, by=by)
        return {"runs": runs, "has_more": more}

    def get_run(self, a: Actor, run: int, events: bool = False) -> dict[str, Any]:
        r = self.ws.run_row(run)
        out: dict[str, Any] = {"run": self.ws.run_out(r), "prompt": r["prompt"]}
        if events:
            out["events"] = self.ws.last_events(run)
        return out

    def next_runs(self, a: Actor, schedule: dict[str, Any], count: int = 5) -> dict[str, Any]:
        if not 1 <= count <= 20:
            raise Invalid("count must be from 1 to 20.")
        s = sched.normalize(schedule)
        return {"next": [iso(t) for t in sched.preview(s, self.ws.now(), self.ws.tz, count)],
                "text": sched.text(s, self.ws.tz, self.ws.now())}

    def create_task(self, a: Actor, **kw: Any) -> dict[str, Any]:
        return self.ws.create_task(a, self._fields(kw))

    def update_task(self, a: Actor, task: Ref, **kw: Any) -> dict[str, Any]:
        return self.ws.update_task(a, task, self._fields(kw))

    def delete_task(self, a: Actor, task: Ref) -> dict[str, Any]:
        self.ws.delete_task(a, task)
        return {"ok": True}

    def run_now(self, a: Actor, task: Ref, prompt_extra: str = "") -> dict[str, Any]:
        return self.ws.run_now(a, task, prompt_extra)

    def pause_task(self, a: Actor, task: Ref) -> dict[str, Any]:
        return self.ws.set_paused(a, task, True)

    def resume_task(self, a: Actor, task: Ref) -> dict[str, Any]:
        return self.ws.set_paused(a, task, False)

    def stop_run(self, a: Actor, run: int) -> dict[str, Any]:
        return self.ws.stop_run(a, run)

    def reply(self, a: Actor, run: int, text: str) -> dict[str, Any]:
        return self.ws.reply(a, run, text)

    def continue_run(self, a: Actor, run: int, text: str = "") -> dict[str, Any]:
        return self.ws.continue_run(a, run, text)

    def list_agents(self, a: Actor, from_: str | None = None,
                    to: str | None = None, by: str | None = None) -> dict[str, Any]:
        return {"agents": self.ws.agents(start=from_, end=to, by=by)}

    def get_agent(self, a: Actor, agent: Ref) -> dict[str, Any]:
        return self.ws.agent(agent)

    def create_agent(self, a: Actor, **kw: Any) -> dict[str, Any]:
        return self.ws.create_agent(a, kw)

    def update_agent(self, a: Actor, agent: Ref, **kw: Any) -> dict[str, Any]:
        if "cli" in kw:
            kw["agent"] = kw.pop("cli")
        return self.ws.update_agent(a, agent, kw)

    def message_agent(self, a: Actor, agent: Ref, text: str) -> dict[str, Any]:
        return self.ws.message_agent(a, agent, text)

    def undo_change(self, a: Actor, agent: Ref, commit: str) -> dict[str, Any]:
        return self.ws.undo_change(a, agent, commit)

    def new_session(self, a: Actor, agent: Ref) -> dict[str, Any]:
        return self.ws.new_session(a, agent)

    def list_pings(self, a: Actor, limit: int = 50, agent: Ref | None = None, task: Ref | None = None,
                   from_: str | None = None, to: str | None = None, by: str | None = None) -> dict[str, Any]:
        return {"pings": self.ws.pings.list(limit, agent, task, from_, to, by)}

    def changes(self, a: Actor, from_: str | None = None, to: str | None = None,
                kinds: str | list[str] | None = None, actor: str | None = None,
                limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        return self.ws.changes.list(from_, to, kinds, actor, limit, cursor)

    def update_pings(self, a: Actor, **kw: Any) -> dict[str, Any]:
        return self.ws.patch_settings(a, {"pings": kw})["pings"]

    def send_digest(self, a: Actor) -> dict[str, Any]:
        return self.ws.pings.send_digest()


def server(tools: Tools, scope: str) -> FastMCP:
    m = FastMCP(
        "PingBuddy",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        streamable_http_path="/",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    specs = READ | WRITE if scope == "full" else READ

    @m._mcp_server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [types.Tool(name=name, description=desc, inputSchema=cls.model_json_schema(by_alias=True))
                for name, (cls, desc) in specs.items()]

    @m._mcp_server.call_tool()
    async def call(name: str, arguments: dict[str, Any]) -> Any:
        return await asyncio.to_thread(tools.call, caller.get(), name, arguments)

    return m


def create_mcp(app: Any) -> tuple[dict[str, FastMCP], Any]:
    t = Tools(app)
    servers = {s: server(t, s) for s in ("full", "read")}
    targets = {s: m.streamable_http_app() for s, m in servers.items()}

    async def asgi(scope, receive, send):  # type: ignore[no-untyped-def]
        r = Request(scope)
        auth = r.headers.get("authorization", "")
        got = app.state.auth.check(auth[7:].strip()) if auth.lower().startswith("bearer pbk_") else None
        if not got or got[1]["scope"] not in targets:
            detail = "Use a full or read pbk_ key." if got else "Send a Bearer pbk_ key."
            await JSONResponse({"detail": detail}, status_code=403 if got else 401)(scope, receive, send)
            return
        reset = caller.set(got[1] | {"role": got[0]["role"]})
        try:
            await targets[got[1]["scope"]](dict(scope, path="/", raw_path=b"/", root_path=""), receive, send)
        finally:
            caller.reset(reset)

    return servers, asgi

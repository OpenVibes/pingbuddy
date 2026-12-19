"""Request bodies. Types are checked here (422); allowed values are checked by the workspace (400)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class Body(BaseModel):
    model_config = ConfigDict(extra="ignore")


class TaskInput(Body):
    title: Optional[str] = None
    prompt: Optional[str] = None
    agent: Optional[str] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    fallback_agent: Optional[str] = None
    folder: Optional[str] = None
    runner: Optional[str] = None
    mode: Optional[str] = None
    schedule: Optional[dict[str, Any]] = None
    enabled: Optional[bool] = None
    tools: Optional[list[str]] = None
    time_limit_min: Optional[int] = None
    overlap: Optional[str] = None
    missed: Optional[str] = None
    retries: Optional[int] = None
    retry_delay_min: Optional[int] = None
    max_runs_per_day: Optional[int] = None
    notify: Optional[str] = None
    mail_priority: Optional[str] = None
    agent_id: Optional[int] = None
    ping_target: Optional[str] = None


class RunNow(Body):
    prompt_extra: str = ""


class Reply(Body):
    text: str


class Preview(Body):
    schedule: dict[str, Any]
    count: int = 5


class ParseIn(Body):
    text: str


class MailPatch(Body):
    enabled: Optional[bool] = None
    url: Optional[str] = None
    key: Optional[str] = None


class PingsetPatch(Body):
    url: Optional[str] = None


class TastefulPatch(Body):
    url: Optional[str] = None
    key: Optional[str] = None


class SettingsPatch(Body):
    paused: Optional[bool] = None
    max_parallel: Optional[int] = None
    mail: Optional[MailPatch] = None
    pingset: Optional[PingsetPatch] = None
    tasteful: Optional[TastefulPatch] = None
    pings: Optional[dict[str, Any]] = None  # checked field by field in pingrules.patch


class AgentInput(Body):
    name: Optional[str] = None
    role: Optional[str] = None
    slug: Optional[str] = None
    agent: Optional[str] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    folder: Optional[str] = None
    runner: Optional[str] = None
    tools: Optional[list[str]] = None
    skills: Optional[list[str]] = None
    time_limit_min: Optional[int] = None
    max_turns_per_day: Optional[int] = None
    enabled: Optional[bool] = None
    pingset_key: Optional[str] = None
    pings: Optional[dict[str, Any]] = None  # replaces the agent's whole pings object; checked in pingrules


class MessageIn(Body):
    text: str


class UndoIn(Body):
    commit: str


class ContinueIn(Body):
    text: str = ""


class SessionIn(Body):
    target: str
    agent: str
    cwd: str = ""
    sandboxed: bool = False
    since: Optional[str] = None


class HeartbeatIn(Body):
    name: str
    sessions: list[SessionIn] = []


class NextIn(Body):
    name: str
    agents: list[str]
    slots: int = 1
    busy: int = 0
    version: str = ""
    workdir: str = ""


class EventIn(Body):
    kind: str
    text: str


class EventsIn(Body):
    events: list[EventIn]


class HistoryItem(Body):
    commit: str
    subject: str = ""
    at: Optional[str] = None
    files: list[str] = []


class Profile(Body):
    instructions: str = ""
    memory: str = ""
    skills: list[str] = []
    history: Optional[list[HistoryItem]] = None


class FinishIn(Body):
    status: str
    exit_code: Optional[int] = None
    session_id: str = ""
    result: str = ""
    error: str = ""
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    cost_usd: Optional[float] = None
    diffstat: str = ""
    retry_after_s: Optional[int] = None
    commit: str = ""
    changed: list[str] = []
    profile: Optional[Profile] = None
    question: str = ""

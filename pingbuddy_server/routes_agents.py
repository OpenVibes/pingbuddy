"""Agents: list, make, change, trash and restore, message, undo a change, and start a new conversation.
`{ref}` is an id or slug."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Query, Request

from .deps import current, need_full
from .models import AgentInput, MessageIn, UndoIn

router = APIRouter(prefix="/api/v1/agents")


def ws(request: Request):  # type: ignore[no-untyped-def]
    return request.app.state.ws


@router.get("")
def list_agents(request: Request, deleted: int = 0, from_: Optional[str] = Query(None, alias="from"),
                to: Optional[str] = None, by: Optional[str] = None) -> dict[str, Any]:
    current(request)
    return {"agents": ws(request).agents(bool(deleted), from_, to, by)}


@router.post("")
def create_agent(body: AgentInput, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).create_agent(c.actor, body.model_dump(exclude_unset=True))


@router.get("/{ref}")
def get_agent(ref: str, request: Request) -> dict[str, Any]:
    current(request)
    return ws(request).agent(ref, deleted=None)


@router.patch("/{ref}")
def patch_agent(ref: str, body: AgentInput, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).update_agent(c.actor, ref, body.model_dump(exclude_unset=True))


@router.delete("/{ref}")
def delete_agent(ref: str, request: Request) -> dict[str, Any]:
    c = need_full(request)
    ws(request).delete_agent(c.actor, ref)
    return {"ok": True}


@router.post("/{ref}/restore")
def restore_agent(ref: str, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).restore_agent(c.actor, ref)


@router.post("/{ref}/message")
def message_agent(ref: str, body: MessageIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).message_agent(c.actor, ref, body.text)


@router.post("/{ref}/new-session")
def new_session(ref: str, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).new_session(c.actor, ref)


@router.post("/{ref}/undo")
def undo_change(ref: str, body: UndoIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).undo_change(c.actor, ref, body.commit)

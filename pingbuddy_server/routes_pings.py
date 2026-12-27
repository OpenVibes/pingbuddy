"""Pings (contract 1.3): the ping log and the daily digest. The routing table itself lives in /settings."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Query, Request

from .deps import current, need_owner

router = APIRouter(prefix="/api/v1/pings")


def ws(request: Request):  # type: ignore[no-untyped-def]
    return request.app.state.ws


@router.get("")
def list_pings(request: Request, limit: int = 50, agent: str = "", task: str = "",
               from_: Optional[str] = Query(None, alias="from"),
               to: Optional[str] = None, by: Optional[str] = None) -> dict[str, Any]:
    current(request)
    return {"pings": ws(request).pings.list(limit, agent, task, from_, to, by)}


@router.get("/digest/preview")
def digest_preview(request: Request) -> dict[str, Any]:
    current(request)
    return ws(request).pings.digest()


@router.post("/digest/send")
def digest_send(request: Request) -> dict[str, Any]:
    need_owner(request)
    return ws(request).pings.send_digest()

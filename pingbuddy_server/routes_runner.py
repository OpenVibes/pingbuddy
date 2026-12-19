"""The runner protocol: long-poll for a run, renew the lease, stream events, finish."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from .deps import need_runner
from .models import EventsIn, FinishIn, HeartbeatIn, NextIn

router = APIRouter(prefix="/api/v1/runner")
LEASE_HEADER = "x-pingbuddy-lease"
NOTHING = {"run": None, "lease": None, "task": None, "prompt": None, "resume": None, "agent": None, "files": None}


@router.post("/next")
async def next_run(body: NextIn, request: Request) -> dict[str, Any]:
    await asyncio.to_thread(need_runner, request)
    w, bus = request.app.state.ws, request.app.state.bus
    name = body.name.strip()[:80] or "runner"
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.0, min(25.0, request.app.state.settings.next_wait))
    while True:
        await asyncio.to_thread(w.seen, name, body.agents, body.slots, body.busy, body.version, body.workdir)
        version = bus.version
        if body.busy < body.slots and not await request.is_disconnected():
            got = await asyncio.to_thread(w.claim, name, body.agents, body.workdir)
            if got:
                return got
        left = deadline - loop.time()
        if left <= 0 or await request.is_disconnected():
            return NOTHING
        await bus.wait(version, min(5.0, left))


@router.post("/runs/{run_id}/renew")
def renew(run_id: int, request: Request) -> dict[str, Any]:
    need_runner(request)
    return request.app.state.ws.renew(run_id, request.headers.get(LEASE_HEADER))


@router.post("/runs/{run_id}/events")
def events(run_id: int, body: EventsIn, request: Request) -> dict[str, Any]:
    need_runner(request)
    seq = request.app.state.ws.add_events(run_id, request.headers.get(LEASE_HEADER),
                                          [e.model_dump() for e in body.events])
    return {"seq": seq}


@router.post("/runs/{run_id}/finish")
def finish(run_id: int, body: FinishIn, request: Request) -> dict[str, Any]:
    need_runner(request)
    return request.app.state.ws.finish(run_id, request.headers.get(LEASE_HEADER), body.model_dump())


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, request: Request) -> dict[str, Any]:
    need_runner(request)
    request.app.state.ws.heartbeat(body.name, [x.model_dump() for x in body.sessions])
    return {"ok": True}

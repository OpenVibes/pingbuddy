"""Tasks, schedules, runs, the webhook, settings, activity, runners and the live stream."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from . import schedule as sched
from .db import Invalid, TooLarge, iso
from .deps import current, need_full, need_owner
from .models import ContinueIn, ParseIn, Preview, Reply, RunNow, SettingsPatch, TaskInput

router = APIRouter(prefix="/api/v1")
PAYLOAD_MAX = 64 * 1024


def ws(request: Request):  # type: ignore[no-untyped-def]
    return request.app.state.ws


# ---------------------------------------------------------------------------------------------- tasks


@router.get("/today")
def today(request: Request) -> dict[str, Any]:
    current(request)
    return ws(request).today()


@router.get("/tasks")
def list_tasks(request: Request, q: str = "", deleted: int = 0,
               from_: Optional[str] = Query(None, alias="from"),
               to: Optional[str] = None, by: Optional[str] = None) -> dict[str, Any]:
    current(request)
    return {"tasks": ws(request).tasks(q, bool(deleted), from_, to, by)}


@router.post("/tasks")
def create_task(body: TaskInput, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).create_task(c.actor, body.model_dump(exclude_unset=True))


@router.get("/tasks/{task_id}")
def get_task(task_id: int, request: Request) -> dict[str, Any]:
    current(request)
    return ws(request).task(task_id, deleted=None)


@router.patch("/tasks/{task_id}")
def patch_task(task_id: int, body: TaskInput, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).update_task(c.actor, task_id, body.model_dump(exclude_unset=True))


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    ws(request).delete_task(c.actor, task_id)
    return {"ok": True}


@router.post("/tasks/{task_id}/restore")
def restore_task(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).restore_task(c.actor, task_id)


@router.post("/tasks/{task_id}/run")
def run_task(task_id: int, request: Request, body: Optional[RunNow] = None) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).run_now(c.actor, task_id, (body or RunNow()).prompt_extra)


@router.post("/tasks/{task_id}/pause")
def pause_task(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).set_paused(c.actor, task_id, True)


@router.post("/tasks/{task_id}/resume")
def resume_task(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).set_paused(c.actor, task_id, False)


@router.post("/tasks/{task_id}/event-token")
def make_event_token(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).set_event_token(c.actor, task_id, True)


@router.delete("/tasks/{task_id}/event-token")
def drop_event_token(task_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).set_event_token(c.actor, task_id, False)


# ---------------------------------------------------------------------------------------------- schedules


@router.post("/schedule/preview")
def preview(body: Preview, request: Request) -> dict[str, Any]:
    current(request)
    w = ws(request)
    if not 1 <= body.count <= 20:
        raise Invalid("count must be from 1 to 20.")
    s = sched.normalize(body.schedule)
    return {"next": [iso(t) for t in sched.preview(s, w.now(), w.tz, body.count)], "text": sched.text(s, w.tz, w.now())}


@router.post("/schedule/parse")
def parse(body: ParseIn, request: Request) -> dict[str, Any]:
    current(request)
    w = ws(request)
    s = sched.parse(body.text, w.tz, w.now())
    if s is None:
        return {"schedule": None, "text": 'Couldn\'t read that. Try "every 15 minutes" or "weekdays at 9:30".'}
    s = sched.normalize(s)
    return {"schedule": s, "text": sched.text(s, w.tz, w.now())}


# ---------------------------------------------------------------------------------------------- runs


@router.get("/runs")
def list_runs(request: Request, task_id: Optional[int] = None, status: Optional[str] = None,
              before: Optional[int] = None, limit: int = 50, agent: Optional[str] = None,
              trigger: str = "", from_: Optional[str] = Query(None, alias="from"),
              to: Optional[str] = None, by: Optional[str] = None) -> dict[str, Any]:
    current(request)
    agent_id = ws(request).agent_row(agent, deleted=None)["id"] if agent else None
    runs, more = ws(request).runs(task_id, status, before, limit, agent_id, trigger, from_, to, by)
    return {"runs": runs, "has_more": more}


@router.get("/runs/{run_id}")
def get_run(run_id: int, request: Request) -> dict[str, Any]:
    current(request)
    r = ws(request).run_row(run_id)
    return {"run": ws(request).run_out(r), "prompt": r["prompt"]}


@router.get("/runs/{run_id}/events")
def run_events(run_id: int, request: Request, after: int = 0) -> dict[str, Any]:
    current(request)
    return ws(request).events(run_id, after)


@router.post("/runs/{run_id}/stop")
def stop_run(run_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).stop_run(c.actor, run_id)


@router.post("/runs/{run_id}/reply")
def reply(run_id: int, body: Reply, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).reply(c.actor, run_id, body.text)


@router.post("/runs/{run_id}/continue")
def continue_run(run_id: int, body: ContinueIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).continue_run(c.actor, run_id, body.text)


@router.post("/runs/{run_id}/retry")
def retry(run_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return ws(request).retry_run(c.actor, run_id)


# ---------------------------------------------------------------------------------------------- webhook


@router.post("/events/{task_id}/{token}", status_code=202)
async def webhook(task_id: int, token: str, request: Request) -> JSONResponse:
    raw = await request.body()
    if len(raw) > PAYLOAD_MAX:
        raise TooLarge("Event payloads can be 64 KB at most.")
    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        raise Invalid("Send a JSON object.") from None
    if not isinstance(payload, dict):
        raise Invalid("Send a JSON object.")
    run = await asyncio.to_thread(ws(request).webhook, task_id, token, payload)
    return JSONResponse(run, status_code=202)


# ---------------------------------------------------------------------------------------------- settings and more


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    current(request)
    return ws(request).settings_out()


@router.patch("/settings")
def patch_settings(body: SettingsPatch, request: Request) -> dict[str, Any]:
    c = need_owner(request)
    return ws(request).patch_settings(c.actor, body.model_dump(exclude_unset=True))


@router.post("/settings/mail/test")
def mail_test(request: Request) -> dict[str, Any]:
    need_owner(request)
    return ws(request).mail.test()


@router.get("/runners")
def runners(request: Request) -> dict[str, Any]:
    current(request)
    return {"runners": ws(request).runners()}


@router.get("/activity")
def activity(request: Request, limit: int = 50) -> dict[str, Any]:
    current(request)
    return {"activity": ws(request).activity(limit)}


@router.get("/changes")
def list_changes(request: Request, from_: Optional[str] = Query(None, alias="from"),
                 to: Optional[str] = None, kinds: Optional[str] = None,
                 actor: Optional[str] = None, limit: int = 50,
                 cursor: Optional[str] = None) -> dict[str, Any]:
    current(request)
    return ws(request).changes.list(from_, to, kinds, actor, limit, cursor)


@router.post("/activity/{activity_id}/undo")
def undo(activity_id: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    ws(request).undo(c.actor, activity_id)
    return {"ok": True}


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    current(request)
    bus = request.app.state.bus

    async def frames():  # type: ignore[no-untyped-def]
        q = bus.subscribe()
        try:
            yield ": hello\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), 20)
                    yield "data: " + json.dumps(event, separators=(",", ":")) + "\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                if await request.is_disconnected():
                    return
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(frames(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

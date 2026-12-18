"""The Pings settings and rules (contract 1.3): defaults, validation, time windows and the long-reply cut."""

from __future__ import annotations

import copy
import re
from typing import Any

from .db import Invalid, jload

EVENTS = ("reply", "needs_you", "result", "failed")
MAILS = ("off", "always", "if_long")
PRIORITIES = ("low", "normal", "high", "urgent")
DEFAULTS: dict[str, Any] = {
    "routes": {
        "reply": {"chat": True, "mail": "if_long", "priority": "normal"},
        "needs_you": {"chat": True, "mail": "always", "priority": "high"},
        "result": {"chat": True, "mail": "always", "priority": "normal"},  # results use the task's mail_priority
        "failed": {"chat": True, "mail": "always", "priority": "high"},
    },
    "quiet": {"enabled": False, "from": "23:00", "to": "08:00"},
    "digest": {"enabled": False, "at": "21:00"},
    "long_reply_chars": 1500,
}
LONG_RANGE = (300, 12_000)
FAILURES = ("failed", "timeout", "limited")
SHORT_AT = 600
MORE = "\n\n… the full reply is in Ping Mail."
RETRY_S = (60, 180, 360)  # three more tries: 1, 4 and 10 minutes after the first
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
ENDS = re.compile(r"\n[ \t]*\n|[.!?…](?=\s)")


def merged(stored: Any) -> dict[str, Any]:
    """The full Pings settings: the defaults with what was saved on top."""
    out = copy.deepcopy(DEFAULTS)
    stored = stored if isinstance(stored, dict) else {}
    for event in EVENTS:
        out["routes"][event].update((stored.get("routes") or {}).get(event) or {})
    for part in ("quiet", "digest"):
        out[part].update(stored.get(part) or {})
    if isinstance(stored.get("long_reply_chars"), int):
        out["long_reply_chars"] = stored["long_reply_chars"]
    return out


def _time(v: Any, what: str) -> str:
    if not isinstance(v, str) or not HHMM.match(v.strip()):
        raise Invalid(f"{what} must be a time like 08:00.")
    return v.strip()


def _bool(v: Any, what: str) -> bool:
    if not isinstance(v, bool):
        raise Invalid(f"{what} must be true or false.")
    return v


def _routes(body: Any, partial_of: dict[str, Any] | None) -> dict[str, Any]:
    """Checked route changes; with `partial_of` they are applied to those routes, else kept as overrides."""
    if not isinstance(body, dict):
        raise Invalid("routes must be an object with reply, needs_you, result or failed.")
    out = copy.deepcopy(partial_of) if partial_of is not None else {}
    for event, route in body.items():
        if event not in EVENTS:
            raise Invalid(f"Unknown ping event “{event}”; use {', '.join(EVENTS)}.")
        if not isinstance(route, dict):
            raise Invalid(f"The {event} route must be an object.")
        r = out.setdefault(event, {})
        for k, v in route.items():
            if k == "chat":
                r[k] = _bool(v, f"{event}.chat")
            elif k == "mail":
                if v not in MAILS:
                    raise Invalid(f"{event}.mail must be off, always or if_long.")
                r[k] = v
            elif k == "priority":
                if v not in PRIORITIES:
                    raise Invalid(f"{event}.priority must be low, normal, high or urgent.")
                r[k] = v
            else:
                raise Invalid(f"A route has chat, mail and priority, not “{k}”.")
    return out


def patch(old: dict[str, Any], body: Any) -> tuple[dict[str, Any], list[str]]:
    """Apply a PATCH /settings `pings` part; returns the new settings and what changed, in words."""
    if not isinstance(body, dict):
        raise Invalid("pings must be an object.")
    new = copy.deepcopy(old)
    for k in body:
        if k not in ("routes", "quiet", "digest", "long_reply_chars"):
            raise Invalid(f"pings has routes, quiet, digest and long_reply_chars, not “{k}”.")
    if body.get("routes") is not None:
        new["routes"] = _routes(body["routes"], old["routes"])
    for part, times in (("quiet", ("from", "to")), ("digest", ("at",))):
        given = body.get(part)
        if given is None:
            continue
        if not isinstance(given, dict):
            raise Invalid(f"{part} must be an object.")
        for k, v in given.items():
            if k == "enabled":
                new[part][k] = _bool(v, f"{part}.enabled")
            elif k in times:
                new[part][k] = _time(v, f"{part}.{k}")
            else:
                raise Invalid(f"{part} has enabled and {' and '.join(times)}, not “{k}”.")
    if new["quiet"]["from"] == new["quiet"]["to"]:
        raise Invalid("Quiet hours need different start and end times.")
    if body.get("long_reply_chars") is not None:
        n = body["long_reply_chars"]
        lo, hi = LONG_RANGE
        if not isinstance(n, int) or isinstance(n, bool) or not lo <= n <= hi:
            raise Invalid(f"long_reply_chars must be from {lo} to {hi}.")
        new["long_reply_chars"] = n
    said = [words for part, words in (("routes", "the ping routes"), ("quiet", "quiet hours"),
                                      ("digest", "the digest"), ("long_reply_chars", "the long-reply length"))
            if new[part] != old[part]]
    return new, said


def agent_pings(body: Any) -> dict[str, Any]:
    """An agent's `pings` as given (it replaces the old one): active hours and route overrides."""
    if not isinstance(body, dict):
        raise Invalid("pings must be an object with hours and routes.")
    for k in body:
        if k not in ("hours", "routes"):
            raise Invalid(f"An agent's pings have hours and routes, not “{k}”.")
    hours = body.get("hours")
    if hours is not None:
        if not isinstance(hours, list) or len(hours) != 2:
            raise Invalid("hours must be two times like [\"09:00\", \"18:00\"], or null.")
        hours = [_time(hours[0], "The start of the active hours"), _time(hours[1], "The end of the active hours")]
        if hours[0] == hours[1]:
            raise Invalid("Active hours need different start and end times.")
    return {"hours": hours, "routes": _routes(body.get("routes") or {}, None)}


def stored_agent_pings(raw: Any) -> dict[str, Any]:
    p = jload(raw, None) if isinstance(raw, str) else raw
    p = p if isinstance(p, dict) else {}
    return {"hours": p.get("hours"), "routes": p.get("routes") or {}}


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def inside(now_min: int, start: str, end: str) -> bool:
    """Is a minute of the day in [start, end)? The window may wrap midnight."""
    s, e = minutes(start), minutes(end)
    return s <= now_min < e if s < e else (now_min >= s or now_min < e) if s > e else False


def short(text: str) -> str:
    """A long result cut at the last paragraph or sentence end within 600 characters, plus the pointer to the mail."""
    head = text[: SHORT_AT + 1]
    ends = [m.end() for m in ENDS.finditer(head) if m.end() <= SHORT_AT]
    if ends:
        cut = head[: ends[-1]]
    else:  # one long sentence: cut at a space
        cut = head[:SHORT_AT].rsplit(None, 1)[0] if " " in head[:SHORT_AT] else head[:SHORT_AT]
    return cut.rstrip() + MORE

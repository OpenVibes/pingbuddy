"""Request dependencies: who is calling and what their key may do."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request

from .db import Actor, Forbidden, Unauthorized

COOKIE = "pbs"
CSRF_HEADER = "x-pingbuddy"


@dataclass(frozen=True)
class Ctx:
    user: dict[str, Any]
    token: dict[str, Any]

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def actor(self) -> Actor:
        if self.token["kind"] == "key":
            return Actor(self.token["name"] or "API key", "runner" if self.scope == "runner" else "api")
        return Actor(self.user.get("name") or self.user["email"].split("@")[0], "web")


def bearer(request: Request) -> str | None:
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.cookies.get(COOKIE)


def signed_in(request: Request) -> Ctx:
    cached = getattr(request.state, "ctx", None)
    if cached:
        return cached
    got = request.app.state.auth.check(bearer(request))
    if not got:
        raise Unauthorized("Sign in first.")
    request.state.ctx = Ctx(*got)
    return request.state.ctx


def current(request: Request) -> Ctx:
    """Any session or key except runner keys, which only reach /runner/* and /health."""
    c = signed_in(request)
    if c.scope == "runner":
        raise Forbidden("A runner key can only take and report runs.")
    return c


def need_full(request: Request) -> Ctx:
    c = current(request)
    if c.scope != "full":
        raise Forbidden("This API key is read-only.")
    return c


def need_owner(request: Request) -> Ctx:
    c = need_full(request)
    if c.user["role"] != "owner":
        raise Forbidden("Only the owner can change settings.")
    return c


def need_runner(request: Request) -> Ctx:
    c = signed_in(request)
    if c.scope not in ("runner", "full"):
        raise Forbidden("Use a runner key.")
    return c

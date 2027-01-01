"""The FastAPI app: REST under /api/v1, the web app at /app/, a landing page at /, MCP at /mcp, the runner at
/runner.py."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Mount, Route

from . import __version__, access, people_routes
from .auth import Auth
from .bus import Bus
from .config import Settings
from .db import DB, PingError
from .deps import COOKIE
from .gate import Gate
from .guard import Guard
from .mcp_tools import create_mcp
from .routes_agents import router as agents_router
from .routes_api import router as api_router
from .routes_auth import person, router as auth_router, single_sign_on
from .routes_pings import router as pings_router
from .routes_runner import router as runner_router
from .workspace import Workspace

HERE = Path(__file__).parent
WEB = HERE / "web"
HTML_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
PLACEHOLDER = """<!doctype html><meta charset="utf-8"><title>PingBuddy</title>
<body style="font:16px system-ui;margin:12vh auto;max-width:34rem;padding:0 1rem">
<h1>PingBuddy</h1><p>The web app isn't in this build. The API is at <a href="/api/docs">/api/docs</a>.</p>"""


class AsgiEndpoint:
    """Starlette treats plain functions as request handlers; an object is passed the raw ASGI call."""

    def __init__(self, app) -> None:  # type: ignore[no-untyped-def]
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        await self.app(scope, receive, send)


class Site(StaticFiles):
    def __init__(self, directory: Path, spa: bool = False) -> None:
        super().__init__(directory=directory, html=True, check_dir=False)
        self.root, self.spa = Path(directory), spa

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        if not (self.root / "index.html").is_file():
            return HTMLResponse(PLACEHOLDER)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404 and self.spa and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


def create_app(settings: Settings | None = None, now: Callable[[], float] = time.time) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per Pingset long-poll is noise
    settings.data.mkdir(parents=True, exist_ok=True)
    db = DB(settings.data / "pingbuddy.sqlite")
    bus = Bus()
    ws = Workspace(db, settings, bus, now)

    @asynccontextmanager
    async def lifespan(a: FastAPI) -> AsyncIterator[None]:
        bus.bind(asyncio.get_running_loop())
        if settings.run_background:
            ws.start()
        ws.pingset.sync()
        ws.mailbox.sync()
        demo = None
        if settings.demo:
            from .demo import FakeRunner  # noqa: PLC0415

            demo = FakeRunner(ws)
            demo.start()
        try:
            async with AsyncExitStack() as stack:
                for srv in a.state.mcp.values():
                    await stack.enter_async_context(srv.session_manager.run())
                yield
        finally:
            if demo:
                demo.stop()
            await asyncio.to_thread(ws.stop)

    app = FastAPI(
        title="PingBuddy",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings, app.state.db, app.state.bus, app.state.ws = settings, db, bus, ws
    app.state.auth = Auth(db, settings.registration, settings.session_days)
    people = app.state.people = app.state.auth.people
    app.state.sso = single_sign_on(app)

    app.include_router(auth_router)
    app.include_router(people_routes.router(people, person, app.state.auth.set_password))
    app.include_router(app.state.sso.router())
    app.include_router(api_router)
    app.include_router(agents_router)
    app.include_router(pings_router)
    app.include_router(runner_router)

    app.state.mcp, mcp_asgi = create_mcp(app)
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(Route(path, endpoint=AsgiEndpoint(mcp_asgi), methods=["GET", "POST", "DELETE"],
                                       include_in_schema=False))

    @app.exception_handler(PingError)
    async def _err(_: Request, e: PingError) -> JSONResponse:
        return JSONResponse({"detail": e.detail}, status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())[1:])
        return JSONResponse({"detail": f"{where + ': ' if where else ''}{first.get('msg', 'Invalid request.')}"},
                            status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": e.detail if isinstance(e.detail, str) else "Error."},
                            status_code=e.status_code, headers=getattr(e, "headers", None))

    app.add_middleware(Guard, fastapi_app=app)
    app.add_middleware(
        Gate,
        people=people,
        check=app.state.auth.check,
        cookie=COOKIE,
        rules=access.RULES,
        tools=access.TOOLS,
        streams=access.STREAMS,
    )

    @app.middleware("http")
    async def _headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        r = await call_next(request)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-cache")
        if (r.headers.get("content-type") or "").lower().startswith("text/html") and not request.url.path.startswith(
            "/api/docs"
        ):
            r.headers.setdefault("Content-Security-Policy", HTML_CSP)
        return r

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        return {"app": "pingbuddy", "version": __version__, "ok": True}

    @app.get("/runner.py", include_in_schema=False)
    def runner_source() -> PlainTextResponse:
        return PlainTextResponse((HERE / "runner.py").read_text(), media_type="text/x-python")

    @app.get("/app", include_in_schema=False)
    def app_redirect() -> RedirectResponse:
        return RedirectResponse("/app/", status_code=307)

    app.router.routes.append(Mount("/app", app=Site(WEB / "app", spa=True), name="web"))
    app.router.routes.append(Mount("/", app=Site(WEB / "landing"), name="landing"))
    return app

import json
import socket
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from pingbuddy_server.app import create_app
from pingbuddy_server.config import Settings

API = "/api/v1"
OWNER = {"email": "you@example.com", "password": "correct-horse-1", "name": "Owner"}
PORTS = range(8753, 8760)  # the ports this project may use while testing


def free_port() -> int:
    for port in PORTS:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port in 8753-8759")


class Clock:
    """A hand-moved clock for the scheduler, leases and history."""

    def __init__(self, at: str = "2026-12-18T03:30:00") -> None:
        self.t = datetime.fromisoformat(at).replace(tzinfo=timezone.utc).timestamp()

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def settings(tmp: Path, **kw) -> Settings:
    base = dict(data=tmp / "data", run_background=False, next_wait=0, mail_wait=1, pingset_wait=1, tz="Asia/Kolkata")
    return Settings(**(base | kw))


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app(tmp_path, clock):
    return create_app(settings(tmp_path), now=clock)


@pytest.fixture
def ws(app):
    return app.state.ws


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        assert c.post(API + "/auth/register", json=OWNER).status_code == 200
        c.headers["X-PingBuddy"] = "1"
        yield c


def make_key(client, scope: str, name: str = "") -> str:
    r = client.post(API + "/keys", json={"name": name or scope + " key", "scope": scope})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def new_task(client, **kw) -> dict:
    body = {"title": "Morning brief", "prompt": "Write the brief."} | kw
    r = client.post(API + "/tasks", json=body)
    assert r.status_code == 200, r.text
    return r.json()


class Runner:
    """Speaks the runner protocol through the test client."""

    def __init__(self, client, name: str = "pc", agents=("claude", "codex", "agy", "opencode", "gemini")):
        self.c, self.name, self.agents = client, name, list(agents)
        self.h = bearer(make_key(client, "runner", "runner " + name))

    def next(self, **kw) -> dict:
        body = {"name": self.name, "agents": self.agents, "slots": 2, "busy": 0, "version": "0.1.0"} | kw
        r = self.c.post(API + "/runner/next", json=body, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def call(self, got: dict, what: str, body: dict | None = None):
        return self.c.post(f"{API}/runner/runs/{got['run']['id']}/{what}", json=body or {},
                           headers=self.h | {"X-PingBuddy-Lease": got["lease"]})

    def finish(self, got: dict, status: str = "done", **kw) -> dict:
        r = self.call(got, "finish", {"status": status} | kw)
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def runner(client):
    return Runner(client)


class LiveServer:
    """The app served by uvicorn in a thread, for SSE, MCP and the real runner."""

    def __init__(self, tmp: Path, **kw):
        import uvicorn

        self.port = free_port()
        self.app = create_app(settings(tmp, port=self.port, **kw))
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                break
            time.sleep(0.05)
        self.url = f"http://127.0.0.1:{self.port}"
        user = self.app.state.auth.register(OWNER["email"], OWNER["password"])
        self.key, _ = self.app.state.auth.issue(user["id"], "key", "test agent", "full")
        self.read_key, _ = self.app.state.auth.issue(user["id"], "key", "reader", "read")
        self.runner_key, _ = self.app.state.auth.issue(user["id"], "key", "pc runner", "runner")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(10)


@pytest.fixture
def live(tmp_path):
    s = LiveServer(tmp_path, next_wait=2)
    yield s
    s.stop()


class FakeMail:
    """A tiny Smart Mail: health, POST /mails, and long-polled replies the test can add."""

    def __init__(self):
        self.port = free_port()
        self.mails: list[dict] = []
        self.auth: list[str] = []
        self.replies: dict[int, list[dict]] = {}
        self.down = False
        self.cond = threading.Condition()
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, status, obj):
                raw = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                u = urlsplit(self.path)
                if fake.down:
                    return self.reply(503, {"detail": "down"})
                if u.path == "/api/v1/health":
                    return self.reply(200, {"app": "smartmail", "version": "0.1.0", "ok": True})
                parts = u.path.strip("/").split("/")
                if len(parts) == 5 and parts[3].isdigit() and parts[4] == "replies":
                    mail_id = int(parts[3])
                    wait = float(parse_qs(u.query).get("wait", ["0"])[0])
                    with fake.cond:
                        fake.cond.wait_for(lambda: fake.replies.get(mail_id), timeout=wait)
                        return self.reply(200, {"replies": fake.replies.get(mail_id, [])})
                self.reply(404, {"detail": "no"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if fake.down:
                    return self.reply(503, {"detail": "down"})
                fake.auth.append(self.headers.get("Authorization", ""))
                body["id"] = 100 + len(fake.mails)
                fake.mails.append(body)
                self.reply(201, {"mail": body})

        self.srv = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

    def answer(self, mail_id: int, text: str) -> None:
        with self.cond:
            self.replies.setdefault(mail_id, []).append({"id": 900, "body": text, "from": {"kind": "user"}})
            self.cond.notify_all()

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def mailserver():
    m = FakeMail()
    yield m
    m.stop()


class FakeHTTP:
    """A ThreadingHTTPServer on a free test port; subclasses answer through route(method, path, query, body, auth)."""

    def __init__(self):
        self.port = free_port()
        self.down = False
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_one(self, method):
                u = urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else None
                if fake.down:
                    status, obj = 503, {"detail": "down"}
                else:
                    status, obj = fake.route(method, u.path, {k: v[0] for k, v in parse_qs(u.query).items()},
                                             body, self.headers.get("Authorization", ""))
                raw = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/markdown" if isinstance(obj, str) else "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self.handle_one("GET")

            def do_POST(self):
                self.handle_one("POST")

            def do_PUT(self):
                self.handle_one("PUT")

        self.srv = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class FakePingset(FakeHTTP):
    """The Pingset bot API for one bot key: /me, long-polled /updates, chat messages, /messages, /status, /profile."""

    KEY = "psb_fake_bot_key_1234"
    BOT = {"id": "u-bot", "display_name": "Trader", "kind": "agent"}

    def __init__(self):
        self.updates: list[dict] = []
        self.chat: dict[str, list[dict]] = {}
        self.sent: list[dict] = []
        self.statuses: list[dict] = []
        self.profiles: list[dict] = []
        self.polls = 0
        self.cond = threading.Condition()
        super().__init__()

    def route(self, method, path, query, body, auth):
        if auth != "Bearer " + self.KEY:
            return 401, {"detail": "Unknown bot key."}
        p = path.removeprefix("/api/v1/bot")
        if p == "/me":
            return 200, {"agent": self.BOT}
        if p == "/updates":
            since = int(query.get("since", "0"))
            with self.cond:
                self.polls += 1
                self.cond.wait_for(lambda: len(self.updates) > since, timeout=float(query.get("wait", "0")))
                return 200, {"updates": self.updates[since:], "cursor": str(len(self.updates))}
        if p.startswith("/chats/") and p.endswith("/messages"):
            return 200, {"messages": self.chat.get(p.split("/")[2], []), "has_more": False}
        if p == "/messages" and method == "POST":
            msg = body | {"id": f"m-{len(self.sent) + 1}"}
            self.sent.append(msg)
            return 200, {"message": msg}
        if p == "/status":
            self.statuses.append(body)
            return 200, {"ok": True, "status": body}
        if p == "/profile" and method == "PUT":
            self.profiles.append(body["profile"])
            return 200, {"profile": body["profile"]}
        return 404, {"detail": "no"}

    def push(self, kind: str, **fields) -> None:
        with self.cond:
            self.updates.append({"id": f"up-{len(self.updates) + 1}", "type": kind, "at": "2026-12-18T03:30:00Z"} | fields)
            self.cond.notify_all()

    def message(self, text: str, chat_id: str = "c-1", sender: str = "u-maya", **extra) -> str:
        mid = f"in-{len(self.updates) + 1}"
        self.push("message", chat_id=chat_id, message={"id": mid, "chat_id": chat_id, "sender_id": sender,
                                                       "sender_name": "Maya", "kind": "text", "body": text} | extra)
        return mid


class FakeTasteful(FakeHTTP):
    KEY = "tf_fake_key_9876"

    def __init__(self):
        self.tastes = {"writing/short-replies": "# Short replies\n\n- Keep it under three lines."}
        super().__init__()

    def route(self, method, path, query, body, auth):
        if path == "/api/v1/health":
            return 200, {"ok": True, "app": "tasteful", "version": "0.1.0"}
        if auth != "Bearer " + self.KEY:
            return 401, {"detail": "Sign in first."}
        if path == "/api/v1/me":
            return 200, {"device": "pingbuddy", "user": {"id": 1}}
        parts = path.strip("/").split("/")
        if len(parts) == 6 and parts[2] == "tastes" and parts[5] == "raw":
            key = f"{parts[3]}/{parts[4]}"
            return (200, self.tastes[key]) if key in self.tastes else (404, {"detail": "No such taste."})
        return 404, {"detail": "no"}


@pytest.fixture
def pingset():
    p = FakePingset()
    yield p
    p.stop()


@pytest.fixture
def tasteful_server():
    t = FakeTasteful()
    yield t
    t.stop()


def wait_for(fn, timeout: float = 10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError("timed out waiting")



@pytest.fixture(autouse=True)
def _fresh_requeue_counts():
    from pingbuddy_server import runs
    runs.UNACKED.clear()
    yield
    runs.UNACKED.clear()

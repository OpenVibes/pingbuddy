"""`pingbuddy` CLI: serve, demo, admin, create-key, reset-password."""

from __future__ import annotations

import argparse
import secrets
import sys

from . import people as accounts


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pingbuddy", description="PingBuddy server and tools")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    d = sub.add_parser("demo", help="a throwaway server with made-up tasks and runs")
    d.add_argument("--port", type=int, default=8751)
    d.add_argument("--host", default="127.0.0.1")
    k = sub.add_parser("create-key", help="create an API key for an account and print it once")
    k.add_argument("--email", required=True)
    k.add_argument("--name", default="CLI")
    k.add_argument("--scope", choices=("full", "read", "runner"), default="full")
    rp = sub.add_parser("reset-password", help="set a new random password for an account and print it")
    rp.add_argument("--email", required=True)
    accounts.add_command(sub)
    a = p.parse_args(argv)

    from .config import Settings

    if a.cmd == "serve":
        import uvicorn

        from .app import create_app
        from .logs import log_config

        st = Settings.from_env()
        uvicorn.run(create_app(st), host=a.host or st.bind, port=a.port or st.port, proxy_headers=False,
                    timeout_keep_alive=60, log_config=log_config())
        return 0
    if a.cmd == "demo":
        from .demo import run_demo

        return run_demo(a.host, a.port)

    from .auth import Auth
    from .db import DB

    st = Settings.from_env()
    st.data.mkdir(parents=True, exist_ok=True)
    auth = Auth(DB(st.data / "pingbuddy.sqlite"))
    if a.cmd == "admin":
        return accounts.run_command(a, auth.people, auth.set_password)
    user = auth.find_user(a.email)
    if not user:
        print(f"No account with the email {a.email}.", file=sys.stderr)
        return 2
    if a.cmd == "create-key":
        raw, _ = auth.issue(user["id"], "key", a.name, a.scope)
        print(raw)
        return 0
    new = secrets.token_urlsafe(14)
    auth.set_password(user["id"], new)
    print(f"New password for {user['email']}: {new}\nOther sessions were signed out. Change it after signing in.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

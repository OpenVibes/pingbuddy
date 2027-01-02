"""The server's log, without anything in it that would let its reader in.

Some addresses carry a secret: a task's event address (`/events/<task>/<token>`) starts an agent, and the way back from
single sign-on brings its code. Uvicorn writes whole addresses, so every finished line goes through `clean` first.
"""

from __future__ import annotations

import copy
import logging
import re
from typing import Any
from urllib.parse import unquote_plus

from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter, DefaultFormatter

from .auth import KEY_PREFIX, SESSION_PREFIX
from .tasks import EVENT_PREFIX

HIDDEN = "***"
NAMES = {"code", "state"}         # in an address, `name=secret`
_IN_PATH = re.compile(r'(?<=[\s"])(/api/v1/events/[^/\s]+/)[^/?\s"]+')         # works until the task gets a new address
_IN_QUERY = re.compile(r'([?&])([^=&\s"]+)=[^&\s"]*')
_OURS = re.compile(f"({SESSION_PREFIX}|{KEY_PREFIX}|{EVENT_PREFIX})" + r"[\w\-]{20,}")         # sessions and keys, wherever one stands


def clean(text: str) -> str:
    text = _IN_QUERY.sub(lambda m: f"{m[1]}{m[2]}={HIDDEN}" if unquote_plus(m[2]).lower() in NAMES else m[0], text)
    text = _IN_PATH.sub(lambda m: m[1] + HIDDEN, text)
    return _OURS.sub(lambda m: m[1] + HIDDEN, text)


class Clean(logging.Formatter):
    """Writes a line the way another formatter does, then cleans it."""

    def __init__(self, inner: logging.Formatter) -> None:
        super().__init__()
        self.inner = inner

    def format(self, record: logging.LogRecord) -> str:
        return clean(self.inner.format(record))


def log_config() -> dict[str, Any]:
    """Uvicorn's own log settings with clean lines. Call it after the app was made: the MCP library logs through a handler of its own."""
    for handler in logging.getLogger().handlers:
        if not isinstance(handler.formatter, Clean):
            handler.setFormatter(Clean(handler.formatter or logging.Formatter()))
    config = copy.deepcopy(LOGGING_CONFIG)
    config["formatters"]["default"]["()"] = lambda **how: Clean(DefaultFormatter(**how))
    config["formatters"]["access"]["()"] = lambda **how: Clean(AccessFormatter(**how))
    return config

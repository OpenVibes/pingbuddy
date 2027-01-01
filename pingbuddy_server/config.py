import os
from dataclasses import dataclass, field
from pathlib import Path

from .sso import SsoSettings


@dataclass
class Settings:
    data: Path = Path("/data")
    bind: str = "0.0.0.0"
    port: int = 8750
    tz: str = "UTC"
    registration: str = "open"
    public_url: str = ""
    history_days: int = 90
    session_days: int = 30
    sso: SsoSettings = field(default_factory=SsoSettings)
    # Not read from the environment: knobs for tests and the demo.
    run_background: bool = True
    next_wait: float = 25.0
    mail_wait: int = 60
    pingset_wait: int = 25
    demo: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        st = cls()
        for name in ("data", "bind", "port", "tz", "registration", "public_url", "history_days", "session_days"):
            raw = os.getenv("PINGBUDDY_" + name.upper())
            if raw is not None and raw != "":
                setattr(st, name, type(getattr(st, name))(raw))
        st.registration = st.registration.strip().lower()
        st.sso = SsoSettings.from_env("PINGBUDDY", "pingbuddy")
        return st

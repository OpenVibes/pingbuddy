"""Schedules: checking them, the next times in the server's zone, plain-words text and a small parser.

Times are computed on the local wall clock with zoneinfo and turned into UTC epoch seconds. A local time that
doesn't exist (the hour skipped when clocks go forward) moves forward with the clock; a local time that happens
twice (clocks go back) runs once, the first time.
"""

from __future__ import annotations

import math
import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import croniter
from dateutil.relativedelta import relativedelta

from .db import Invalid

KINDS = ("manual", "once", "every", "daily", "weekly", "monthly", "cron")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")
ANCHOR = datetime(2000, 1, 3)  # a Monday midnight: intervals longer than a day count from here


# ---------------------------------------------------------------------------------------------- checking


def hhmm(value: object, what: str = "time") -> str:
    m = HHMM.match(str(value or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise Invalid(f"{what} must be HH:MM, like 09:30.")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _times(s: dict) -> list[str]:
    raw = s.get("times")
    if not isinstance(raw, list) or not raw:
        raise Invalid("Give at least one time, like [\"09:00\"].")
    if len(raw) > 48:
        raise Invalid("Use at most 48 times.")
    return sorted({hhmm(t) for t in raw})


def normalize(s: object) -> dict:
    """The schedule with only the fields its kind uses, or Invalid with the reason."""
    if not isinstance(s, dict):
        raise Invalid("schedule must be an object.")
    kind = s.get("kind")
    if kind not in KINDS:
        raise Invalid("schedule.kind must be one of " + ", ".join(KINDS) + ".")
    if kind == "manual":
        return {"kind": "manual"}
    if kind == "once":
        at = str(s.get("at") or "").strip().replace("T", " ")
        try:
            when = datetime.strptime(at, "%Y-%m-%d %H:%M")
        except ValueError:
            raise Invalid("schedule.at must be a local time like 2026-12-18 14:30.") from None
        return {"kind": "once", "at": when.strftime("%Y-%m-%d %H:%M")}
    if kind == "every":
        minutes = s.get("minutes")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 5 <= minutes <= 10080:
            raise Invalid("schedule.minutes must be a whole number from 5 to 10080.")
        window = s.get("window")
        if window is not None:
            if not isinstance(window, list) or len(window) != 2:
                raise Invalid('schedule.window must be ["HH:MM","HH:MM"] or null.')
            window = [hhmm(window[0], "window start"), hhmm(window[1], "window end")]
            if window[0] == window[1]:
                raise Invalid("The window's start and end must differ.")
        return {"kind": "every", "minutes": minutes, "window": window}
    if kind == "daily":
        return {"kind": "daily", "times": _times(s)}
    if kind == "weekly":
        days = s.get("days")
        if not isinstance(days, list) or not days or any(d not in DAYS for d in days):
            raise Invalid("schedule.days must be a non-empty list of " + ",".join(DAYS) + ".")
        return {"kind": "weekly", "days": [d for d in DAYS if d in days], "times": _times(s)}
    if kind == "monthly":
        day = s.get("day")
        if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 31:
            raise Invalid("schedule.day must be from 1 to 31.")
        return {"kind": "monthly", "day": day, "times": _times(s)}
    expr = " ".join(str(s.get("cron") or "").split())
    if len(expr.split()) != 5 or not croniter.is_valid(expr):
        raise Invalid("schedule.cron must be 5 cron fields, like 0 9 * * 1-5.")
    return {"kind": "cron", "cron": expr}


# ---------------------------------------------------------------------------------------------- next times


def _utc(naive: datetime, tz: ZoneInfo) -> float:
    return naive.replace(tzinfo=tz).timestamp()


def _local(ts: float, tz: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(ts, tz).replace(tzinfo=None)


def _at(d: date, t: str) -> datetime:
    h, m = t.split(":")
    return datetime(d.year, d.month, d.day, int(h), int(m))


def _minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _every(s: dict, after: float, tz: ZoneInfo) -> float:
    n = s["minutes"]
    now = _local(after, tz)
    if s["window"] is None and n > 1440:
        k = math.floor((now - ANCHOR).total_seconds() / 60 / n) + 1
        while True:
            t = _utc(ANCHOR + timedelta(minutes=k * n), tz)
            if t > after:
                return t
            k += 1
    start, end = (0, 1440) if s["window"] is None else (_minutes(s["window"][0]), _minutes(s["window"][1]))
    if end <= start:
        end += 1440  # the window wraps midnight
    for offset in range(-1, 3):
        base = datetime.combine(now.date() + timedelta(days=offset), datetime.min.time()) + timedelta(
            minutes=start
        )
        k = max(0, math.floor((now - base).total_seconds() / 60 / n) + 1)
        while k * n < end - start:
            t = _utc(base + timedelta(minutes=k * n), tz)
            if t > after:
                return t
            k += 1
    raise AssertionError("an every-schedule always has a slot within three days")


def next_after(s: dict, after: float, tz: ZoneInfo) -> float | None:
    """The first time strictly after `after` (UTC seconds), or None when there is none."""
    kind = s["kind"]
    if kind == "manual":
        return None
    if kind == "once":
        t = _utc(datetime.strptime(s["at"], "%Y-%m-%d %H:%M"), tz)
        return t if t > after else None
    if kind == "every":
        return _every(s, after, tz)
    if kind == "cron":
        it = croniter(s["cron"], datetime.fromtimestamp(after, tz))
        while True:
            t = it.get_next(datetime).timestamp()
            if t > after:
                return t
    today = _local(after, tz).date()
    days: list[date] = []
    if kind == "daily":
        days = [today + timedelta(days=i) for i in range(-1, 3)]
    elif kind == "weekly":
        days = [today + timedelta(days=i) for i in range(-1, 9)]
        days = [d for d in days if DAYS[d.weekday()] in s["days"]]
    elif kind == "monthly":
        first = today.replace(day=1)
        for i in range(-1, 14):
            m = first + relativedelta(months=i)
            days.append(m.replace(day=min(s["day"], monthrange(m.year, m.month)[1])))
    found = [t for d in days for x in s["times"] if (t := _utc(_at(d, x), tz)) > after]
    return min(found) if found else None


def preview(s: dict, after: float, tz: ZoneInfo, count: int = 5) -> list[float]:
    out: list[float] = []
    t: float | None = after
    while len(out) < count and t is not None:
        t = next_after(s, t, tz)
        if t is not None:
            out.append(t)
    return out


# ---------------------------------------------------------------------------------------------- words


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _interval(n: int) -> str:
    if n % 1440 == 0:
        return "Every day" if n == 1440 else f"Every {n // 1440} days"
    if n % 60 == 0:
        return "Every hour" if n == 60 else f"Every {n // 60} hours"
    return f"Every {n} minutes"


def text(s: dict, tz: ZoneInfo, now: float) -> str:
    kind = s["kind"]
    if kind == "manual":
        return "Manual only"
    if kind == "once":
        at = datetime.strptime(s["at"], "%Y-%m-%d %H:%M")
        year = "" if at.year == _local(now, tz).year else f" {at.year}"
        return f"Once on {at.day} {MONTHS[at.month - 1]}{year} at {at:%H:%M}"
    if kind == "every":
        w = s["window"]
        return _interval(s["minutes"]) + (f", {w[0]}–{w[1]}" if w else "")
    if kind == "cron":
        return f"Cron {s['cron']}"
    times = " at " + _join(s["times"])
    if kind == "daily":
        return "Daily" + times
    if kind == "monthly":
        return f"Monthly on the {ordinal(s['day'])}" + times
    days = s["days"]
    if len(days) == 7:
        label = "Daily"
    elif days == ["mon", "tue", "wed", "thu", "fri"]:
        label = "Weekdays"
    elif days == ["sat", "sun"]:
        label = "Weekends"
    elif len(days) == 1:
        label = DAY_NAMES[DAYS.index(days[0])]
    else:
        label = _join([d.capitalize() for d in days])
    return label + times


# ---------------------------------------------------------------------------------------------- parsing

_TIME = r"(?:noon|midnight|\d{1,2}(?::\d{2})?\s*(?:am|pm)?)"
_UNITS = {"m": 1, "min": 1, "mins": 1, "minute": 1, "minutes": 1, "h": 60, "hr": 60, "hrs": 60, "hour": 60,
          "hours": 60, "d": 1440, "day": 1440, "days": 1440}
_DAY_WORDS = {d: d for d in DAYS} | {
    "monday": "mon", "tuesday": "tue", "tues": "tue", "wednesday": "wed", "thursday": "thu", "thur": "thu",
    "thurs": "thu", "friday": "fri", "saturday": "sat", "sunday": "sun",
}


def _clock(token: str) -> str | None:
    token = token.strip().replace(".", "")
    if token == "noon":
        return "12:00"
    if token == "midnight":
        return "00:00"
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", token)
    if not m:
        return None
    h, mins, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if half == "pm" else 0)
    if h > 23 or mins > 59:
        return None
    return f"{h:02d}:{mins:02d}"


def _clocks(part: str) -> list[str] | None:
    items = [x for x in re.split(r"\s*(?:,|\band\b|&)\s*", part.strip()) if x]
    out = [_clock(x) for x in items]
    return sorted(set(out)) if out and all(out) else None  # type: ignore[arg-type]


def _days(part: str) -> list[str] | None:
    part = re.sub(r"\b(every|each|on)\b", " ", part)
    if re.fullmatch(r"\s*(day|days|daily|everyday)?\s*", part):
        return list(DAYS)
    if re.fullmatch(r"\s*(weekdays?|mon\s*-\s*fri|monday\s*(-|to)\s*friday)\s*", part):
        return list(DAYS[:5])
    if re.fullmatch(r"\s*(weekends?)\s*", part):
        return ["sat", "sun"]
    names = [x for x in re.split(r"\s*(?:,|\band\b|&|\s)\s*", part.strip()) if x]
    out = []
    for name in names:
        name = name[:-1] if name.endswith("s") and name[:-1] in _DAY_WORDS else name
        if name not in _DAY_WORDS:
            return None
        out.append(_DAY_WORDS[name])
    return [d for d in DAYS if d in out] or None


def parse(words: str, tz: ZoneInfo, now: float) -> dict | None:
    """A schedule from plain words ("every 15 minutes", "weekdays at 9:30", "in 40 min"), or None."""
    t = " ".join(str(words or "").lower().replace("’", "'").split()).strip(" .!")
    if not t or len(t) > 200:
        return None
    if re.fullmatch(r"[\d*/,\-]+(\s+[\w*/,\-]+){4}", t) and croniter.is_valid(t):
        return {"kind": "cron", "cron": t}
    if t in ("manual", "manually", "manual only", "never", "only when i run it"):
        return {"kind": "manual"}
    m = re.fullmatch(r"in (\d+|an|a|one)\s*([a-z]+)", t)
    if m and m.group(2) in _UNITS:
        n = 1 if m.group(1) in ("a", "an", "one") else int(m.group(1))
        local = _local(now, tz) + timedelta(minutes=n * _UNITS[m.group(2)])
        if local.second or local.microsecond:
            local = local.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return {"kind": "once", "at": local.strftime("%Y-%m-%d %H:%M")}
    m = re.fullmatch(
        rf"(?:every (?:(\d+) ?([a-z]+)|(minute|hour|half hour|day))|(hourly))"
        rf"(?:,? (?:between|from) ({_TIME}) (?:and|to|until|-) ({_TIME})|,? ({_TIME}) ?(?:-|–|to) ?({_TIME}))?",
        t,
    )
    if m:
        if m.group(4):
            n = 60
        elif m.group(3):
            n = {"minute": 1, "hour": 60, "half hour": 30, "day": 1440}[m.group(3)]
        elif m.group(2) in _UNITS:
            n = int(m.group(1)) * _UNITS[m.group(2)]
        else:
            return None
        ends = [x for x in m.groups()[4:] if x]
        window = [_clock(x) for x in ends] if ends else None
        if not 5 <= n <= 10080 or (window and (None in window or window[0] == window[1])):
            return None
        return {"kind": "every", "minutes": n, "window": window}
    m = re.fullmatch(rf"(.*?)\s*\bat ({_TIME}(?:\s*(?:,|and|&)\s*{_TIME})*)", t)
    if not m:
        return None
    head, times = m.group(1).strip(), _clocks(m.group(2))
    if not times:
        return None
    once = re.fullmatch(r"(today|tomorrow|(?:on )?(\d{4}-\d{2}-\d{2}))", head)
    if once:
        if len(times) != 1:
            return None
        base = _local(now, tz).date()
        d = base if once.group(1) == "today" else base + timedelta(days=1)
        if once.group(2):
            try:
                d = date.fromisoformat(once.group(2))
            except ValueError:
                return None
        return {"kind": "once", "at": f"{d.isoformat()} {times[0]}"}
    monthly = re.fullmatch(
        r"(?:(?:every|each) month |monthly )?(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)?"
        r"(?: (?:of|day of) (?:the|each|every) month)?",
        head,
    )
    if monthly and ("the" in head or "month" in head or re.search(r"\d(st|nd|rd|th)", head)):
        day = int(monthly.group(1))
        return {"kind": "monthly", "day": day, "times": times} if 1 <= day <= 31 else None
    days = _days(head)
    if days is None:
        return None
    if len(days) == 7:
        return {"kind": "daily", "times": times}
    return {"kind": "weekly", "days": days, "times": times}

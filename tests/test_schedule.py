from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from pingbuddy_server import schedule as S
from pingbuddy_server.db import Invalid

from .conftest import API

KOLKATA = ZoneInfo("Asia/Kolkata")
BERLIN = ZoneInfo("Europe/Berlin")


def ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def utc(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M")


def nxt(s: dict, after: str, tz=KOLKATA, count=4) -> list[str]:
    return [utc(t) for t in S.preview(S.normalize(s), ts(after), tz, count)]


def test_every_kind_in_a_fixed_zone():
    # Kolkata is UTC+05:30 all year.
    assert nxt({"kind": "every", "minutes": 15}, "2026-12-18T03:31:00") == [
        "2026-12-18T03:45", "2026-12-18T04:00", "2026-12-18T04:15", "2026-12-18T04:30"]
    assert nxt({"kind": "daily", "times": ["09:00", "21:00"]}, "2026-12-18T03:30:00", count=3) == [
        "2026-12-18T15:30", "2026-12-19T03:30", "2026-12-19T15:30"]
    weekdays = {"kind": "weekly", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["09:00"]}
    assert nxt(weekdays, "2026-12-18T04:00:00", count=2) == ["2026-12-21T03:30", "2026-12-22T03:30"]  # Fri → Mon
    assert nxt({"kind": "monthly", "day": 31, "times": ["10:00"]}, "2027-01-31T05:00:00", count=3) == [
        "2027-02-28T04:30", "2027-03-31T04:30", "2027-04-30T04:30"]  # clamped to the month's last day
    assert nxt({"kind": "cron", "cron": "0 9 * * 1-5"}, "2026-12-18T04:00:00", count=1) == ["2026-12-21T03:30"]
    once = {"kind": "once", "at": "2026-12-18 14:30"}
    assert nxt(once, "2026-12-18T03:30:00") == ["2026-12-18T09:00"]
    assert nxt(once, "2026-12-18T09:00:00") == []
    assert nxt({"kind": "manual"}, "2026-12-18T03:30:00") == []


def test_every_with_windows_including_across_midnight():
    day = {"kind": "every", "minutes": 120, "window": ["09:00", "23:00"]}
    # Slots are 09:00, 11:00 … 21:00 IST (the end is not included); after 21:00 comes 09:00 the next day.
    assert nxt(day, "2026-12-18T15:00:00", count=3) == ["2026-12-18T15:30", "2026-12-19T03:30", "2026-12-19T05:30"]
    night = {"kind": "every", "minutes": 30, "window": ["22:00", "06:00"]}
    assert nxt(night, "2026-12-18T14:30:00", count=2) == ["2026-12-18T16:30", "2026-12-18T17:00"]  # 22:00, 22:30
    assert nxt(night, "2026-12-18T18:25:00", count=2) == ["2026-12-18T18:30", "2026-12-18T19:00"]  # 00:00, 00:30
    # After 05:30 IST the next slot is 22:00 the same day.
    assert nxt(night, "2026-12-19T00:05:00", count=1) == ["2026-12-19T16:30"]
    odd = {"kind": "every", "minutes": 25, "window": ["09:00", "10:00"]}
    assert nxt(odd, "2026-12-18T03:00:00", count=4) == [
        "2026-12-18T03:30", "2026-12-18T03:55", "2026-12-18T04:20", "2026-12-19T03:30"]
    weekly = {"kind": "every", "minutes": 10080}
    assert nxt(weekly, "2026-12-18T03:30:00", count=2) == ["2026-12-20T18:30", "2026-12-27T18:30"]  # Mon 00:00 IST


def test_dst_in_berlin():
    daily = {"kind": "daily", "times": ["09:00"]}
    assert nxt(daily, "2026-03-27T00:00:00", BERLIN, 3) == ["2026-03-27T08:00", "2026-03-28T08:00", "2026-03-29T07:00"]
    assert nxt(daily, "2026-10-24T00:00:00", BERLIN, 3) == ["2026-10-24T07:00", "2026-10-25T08:00", "2026-10-26T08:00"]
    # 02:30 doesn't exist on 29 March: it runs when the clock reaches 03:30 CEST.
    assert nxt({"kind": "daily", "times": ["02:30"]}, "2026-03-28T12:00:00", BERLIN, 1) == ["2026-03-29T01:30"]
    # 02:30 happens twice on 25 October: it runs once.
    assert nxt({"kind": "daily", "times": ["02:30"]}, "2026-10-24T12:00:00", BERLIN, 2) == [
        "2026-10-25T00:30", "2026-10-26T01:30"]
    hourly = {"kind": "every", "minutes": 60}
    assert nxt(hourly, "2026-03-28T23:30:00", BERLIN, 3) == ["2026-03-29T00:00", "2026-03-29T01:00", "2026-03-29T02:00"]
    assert nxt({"kind": "cron", "cron": "0 9 * * *"}, "2026-03-28T12:00:00", BERLIN, 1) == ["2026-03-29T07:00"]


def test_validation():
    for bad in ({"kind": "every", "minutes": 4}, {"kind": "every", "minutes": 10081},
                {"kind": "every", "minutes": 15, "window": ["09:00", "09:00"]},
                {"kind": "every", "minutes": 15, "window": ["9am", "10:00"]}, {"kind": "daily", "times": []},
                {"kind": "daily", "times": ["25:00"]}, {"kind": "weekly", "days": ["funday"], "times": ["09:00"]},
                {"kind": "monthly", "day": 32, "times": ["09:00"]}, {"kind": "cron", "cron": "* * *"},
                {"kind": "once", "at": "tomorrow"}, {"kind": "hourly"}, "daily"):
        with pytest.raises(Invalid):
            S.normalize(bad)
    assert S.normalize({"kind": "daily", "times": ["9:05", "08:00", "9:05"], "days": ["mon"]}) == {
        "kind": "daily", "times": ["08:00", "09:05"]}


def test_text():
    now = ts("2026-12-18T03:30:00")
    cases = {
        "Weekdays at 09:00": {"kind": "weekly", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["09:00"]},
        "Every 15 minutes, 09:00–23:00": {"kind": "every", "minutes": 15, "window": ["09:00", "23:00"]},
        "Once on 18 Dec at 14:30": {"kind": "once", "at": "2026-12-18 14:30"},
        "Once on 2 Jan 2027 at 08:00": {"kind": "once", "at": "2027-01-02 08:00"},
        "Manual only": {"kind": "manual"},
        "Every 2 hours": {"kind": "every", "minutes": 120},
        "Daily at 08:30 and 21:00": {"kind": "daily", "times": ["08:30", "21:00"]},
        "Mondays at 10:00": {"kind": "weekly", "days": ["mon"], "times": ["10:00"]},
        "Mon, Wed and Fri at 17:00": {"kind": "weekly", "days": ["mon", "wed", "fri"], "times": ["17:00"]},
        "Weekends at 12:00": {"kind": "weekly", "days": ["sat", "sun"], "times": ["12:00"]},
        "Monthly on the 1st at 09:00": {"kind": "monthly", "day": 1, "times": ["09:00"]},
        "Cron 0 9 * * 1-5": {"kind": "cron", "cron": "0 9 * * 1-5"},
    }
    for words, s in cases.items():
        assert S.text(S.normalize(s), KOLKATA, now) == words


def test_parse_endpoint(client):
    want = {
        "every 15 minutes": {"kind": "every", "minutes": 15, "window": None},
        "every weekday at 9:30": {"kind": "weekly", "days": ["mon", "tue", "wed", "thu", "fri"], "times": ["09:30"]},
        "daily at 8:30 and 21:00": {"kind": "daily", "times": ["08:30", "21:00"]},
        "in 40 min": {"kind": "once", "at": "2026-12-18 09:40"},
        "mondays at 10": {"kind": "weekly", "days": ["mon"], "times": ["10:00"]},
        "on the 1st at 9": {"kind": "monthly", "day": 1, "times": ["09:00"]},
        "every 2 hours between 9 and 23:00": {"kind": "every", "minutes": 120, "window": ["09:00", "23:00"]},
        "tomorrow at 7pm": {"kind": "once", "at": "2026-12-19 19:00"},
        "0 9 * * 1-5": {"kind": "cron", "cron": "0 9 * * 1-5"},
        "manual": {"kind": "manual"},
    }
    for words, s in want.items():
        r = client.post(API + "/schedule/parse", json={"text": words}).json()
        assert r["schedule"] == s, words
        assert r["text"]
    for words in ("whenever you like", "every 2 minutes", "at 25:00", ""):
        r = client.post(API + "/schedule/parse", json={"text": words}).json()
        assert r["schedule"] is None and r["text"], words


def test_preview_endpoint(client):
    r = client.post(API + "/schedule/preview", json={"schedule": {"kind": "daily", "times": ["09:00"]}}).json()
    assert r["text"] == "Daily at 09:00" and len(r["next"]) == 5 and r["next"][0] == "2026-12-19T03:30:00Z"
    r = client.post(API + "/schedule/preview", json={"schedule": {"kind": "every", "minutes": 30}, "count": 20})
    assert len(r.json()["next"]) == 20
    for body in ({"schedule": {"kind": "every", "minutes": 30}, "count": 21},
                 {"schedule": {"kind": "every", "minutes": 30}, "count": 0},
                 {"schedule": {"kind": "every", "minutes": 1}}):
        r = client.post(API + "/schedule/preview", json=body)
        assert r.status_code == 400 and r.json()["detail"]

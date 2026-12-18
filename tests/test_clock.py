from .conftest import API, Runner, new_task

EVERY_15 = {"kind": "every", "minutes": 15, "window": None}


def runs_of(client, task_id):
    return client.get(f"{API}/runs?task_id={task_id}").json()["runs"]


def test_due_run_then_next_after_now(client, ws, clock):
    t = new_task(client, schedule=EVERY_15)
    assert t["next_run_at"] == "2026-12-18T03:45:00Z" and t["schedule_text"] == "Every 15 minutes"
    clock.advance(15 * 60 + 5)
    assert ws.tick() == 1
    (run,) = runs_of(client, t["id"])
    assert run["trigger"] == "schedule" and run["status"] == "queued" and run["scheduled_for"] == "2026-12-18T03:45:00Z"
    assert client.get(f"{API}/tasks/{t['id']}").json()["next_run_at"] == "2026-12-18T04:00:00Z"
    assert ws.tick() == 0


def test_server_down_three_hours_gives_one_catchup(client, ws, clock):
    t = new_task(client, schedule=EVERY_15)
    skip = new_task(client, title="Skipper", schedule=EVERY_15, missed="skip")
    clock.advance(3 * 3600)
    assert ws.tick() == 1
    (run,) = runs_of(client, t["id"])
    assert run["trigger"] == "catchup" and run["scheduled_for"] == "2026-12-18T03:45:00Z"
    assert runs_of(client, skip["id"]) == []
    for tid in (t["id"], skip["id"]):
        assert client.get(f"{API}/tasks/{tid}").json()["next_run_at"] == "2026-12-18T06:45:00Z"
    assert ws.tick() == 0


def test_once_fires_then_next_is_null(client, ws, clock):
    t = new_task(client, schedule={"kind": "once", "at": "2026-12-18 09:10"})
    assert t["next_run_at"] == "2026-12-18T03:40:00Z"
    clock.advance(600)
    ws.tick()
    t = client.get(f"{API}/tasks/{t['id']}").json()
    assert t["next_run_at"] is None and t["schedule"]["kind"] == "once" and t["run_count"] == 1


def test_overlap_skip(client, runner):
    t = new_task(client)
    first = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    second = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert first["status"] == "queued" and second["status"] == "skipped" and second["number"] == 2
    assert "still going" in second["error"] and second["finished_at"]


def test_overlap_queue_keeps_one_waiting(client, runner):
    t = new_task(client, overlap="queue")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    runner.call(got, "renew")
    waiting = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert waiting["status"] == "queued"
    third = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert third["status"] == "skipped" and "already waiting" in third["error"]
    assert runner.next()["run"] is None  # the task's first run is still going
    runner.finish(got, result="ok")
    assert runner.next()["run"]["id"] == waiting["id"]


def test_overlap_stop(client, runner):
    t = new_task(client, overlap="stop")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    assert runner.call(got, "renew").json()["stop"] is False
    new = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert new["status"] == "queued"
    assert runner.call(got, "renew").json()["stop"] is True
    done = runner.finish(got, "stopped")
    assert done["status"] == "stopped"
    assert runs_of(client, t["id"])[0]["trigger"] == "manual"  # stopped runs never retry
    assert runner.next()["run"]["id"] == new["id"]


def test_daily_cap(client, ws, clock, runner):
    t = new_task(client, schedule=EVERY_15, max_runs_per_day=2, overlap="queue")
    for _ in range(3):
        clock.advance(15 * 60)
        ws.tick()
        got = runner.next()
        if got["run"]:
            runner.finish(got, result="done")
    runs = runs_of(client, t["id"])
    assert [r["status"] for r in runs] == ["skipped", "done", "done"]
    assert runs[0]["error"] == "daily cap reached"
    manual = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert manual["status"] == "queued"  # the cap is for due runs; a person can still run it


def test_pause_all(client, ws, clock, runner):
    t = new_task(client, schedule=EVERY_15)
    assert client.patch(API + "/settings", json={"paused": True}).json()["paused"] is True
    clock.advance(16 * 60)
    assert ws.tick() == 0
    assert client.get(f"{API}/tasks/{t['id']}").json()["next_run_at"] == "2026-12-18T04:00:00Z"
    run = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert run["status"] == "queued" and runner.next()["run"] is None
    assert client.get(API + "/today").json()["paused"] is True
    client.patch(API + "/settings", json={"paused": False})
    assert runner.next()["run"]["id"] == run["id"]


def test_pausing_a_task(client, ws, clock, runner):
    t = new_task(client, schedule=EVERY_15)
    p = client.post(f"{API}/tasks/{t['id']}/pause", json={}).json()
    assert p["paused"] is True and p["next_run_at"] is None
    clock.advance(3600)
    assert ws.tick() == 0
    assert client.post(f"{API}/tasks/{t['id']}/run", json={}).json()["status"] == "queued"
    r = client.post(f"{API}/tasks/{t['id']}/resume", json={}).json()
    assert r["paused"] is False and r["next_run_at"] == "2026-12-18T04:45:00Z"


def test_max_parallel(client, runner):
    client.patch(API + "/settings", json={"max_parallel": 1})
    a, b = new_task(client, title="A"), new_task(client, title="B")
    for t in (a, b):
        client.post(f"{API}/tasks/{t['id']}/run", json={})
    first = runner.next()
    assert first["run"]["task_id"] == a["id"]
    assert Runner(client, "laptop").next()["run"] is None
    runner.finish(first, result="ok")
    assert runner.next()["run"]["task_id"] == b["id"]


def test_runner_name_and_agents(client, runner):
    t = new_task(client, runner="studio", agent="codex")
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    assert runner.next()["run"] is None
    assert Runner(client, "studio", ["claude"]).next()["run"] is None
    got = Runner(client, "studio", ["codex"]).next()
    assert got["run"]["agent"] == "codex" and got["task"]["event_url"] is None and got["lease"]
    runners = {r["name"]: r for r in client.get(API + "/runners").json()["runners"]}
    assert runners["studio"]["online"] and runners["studio"]["busy"] == 1 and runners["pc"]["busy"] == 0


def test_lease_lapse_fails_and_retries(client, ws, clock, runner):
    t = new_task(client, retries=1, retry_delay_min=10)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    assert runner.call(got, "renew").status_code == 200
    clock.advance(121)
    r = runner.call(got, "renew")
    assert r.status_code == 409
    lost = client.get(f"{API}/runs/{got['run']['id']}").json()["run"]
    assert lost["status"] == "failed" and lost["error"] == "runner lost"
    retry = runs_of(client, t["id"])[0]
    assert retry["trigger"] == "retry" and retry["attempt"] == 2 and retry["parent_run_id"] == lost["id"]
    assert retry["scheduled_for"] == "2026-12-18T03:42:01Z"
    assert runner.next()["run"] is None  # not due yet
    clock.advance(600)
    again = runner.next()
    assert again["run"]["id"] == retry["id"]
    assert runner.call(again, "renew").status_code == 200  # acknowledged, so a lapse is a real loss
    clock.advance(200)
    assert ws.watchdog() == 1  # the watchdog finds it without any call from the runner
    assert client.get(f"{API}/runs/{retry['id']}").json()["run"]["error"] == "runner lost"
    assert runs_of(client, t["id"])[0]["id"] == retry["id"]  # no retries left
    assert runner.call(again, "finish", {"status": "done"}).status_code == 409


def test_failed_and_timeout_use_retries(client, clock, runner):
    t = new_task(client, retries=2, retry_delay_min=0)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    runner.finish(runner.next(), "timeout", error="stopped at the time limit (30 min)")
    runner.finish(runner.next(), "failed", error="boom")
    last = runner.next()
    assert last["run"]["attempt"] == 3
    runner.finish(last, "failed", error="boom")
    assert runner.next()["run"] is None
    assert [r["attempt"] for r in runs_of(client, t["id"])] == [3, 2, 1]


def test_limited_goes_to_the_fallback(client, runner):
    t = new_task(client, fallback_agent="codex", model="opus", retries=0)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    runner.finish(runner.next(), "limited", error="usage limit reached")
    fb = runner.next()
    assert fb["run"]["trigger"] == "fallback" and fb["run"]["agent"] == "codex" and fb["run"]["model"] == ""
    assert fb["run"]["attempt"] == 1
    runner.finish(fb, "limited", retry_after_s=600)
    retry = runs_of(client, t["id"])[0]
    assert retry["trigger"] == "retry" and retry["agent"] == "codex" and retry["scheduled_for"] == "2026-12-18T03:40:00Z"


def test_limited_without_fallback_waits(client, runner):
    t = new_task(client)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    runner.finish(runner.next(), "limited")
    retry = runs_of(client, t["id"])[0]
    assert retry["trigger"] == "retry" and retry["scheduled_for"] == "2026-12-18T04:30:00Z" and retry["attempt"] == 1


def test_stop_and_retry_endpoints(client, runner):
    t = new_task(client)
    queued = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    assert client.post(f"{API}/runs/{queued['id']}/stop", json={}).json()["status"] == "cancelled"
    assert client.post(f"{API}/runs/{queued['id']}/stop", json={}).status_code == 409
    again = client.post(f"{API}/runs/{queued['id']}/retry", json={}).json()
    assert again["trigger"] == "manual" and again["status"] == "queued"
    got = runner.next()
    runner.call(got, "renew")
    asked = client.post(f"{API}/runs/{again['id']}/stop", json={}).json()
    assert asked["status"] == "running"
    assert runner.call(got, "renew").json()["stop"] is True


def test_events_caps(client, runner):
    t = new_task(client)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    got = runner.next()
    assert runner.call(got, "events", {"events": [{"kind": "say", "text": "x"}] * 201}).status_code == 413
    assert runner.call(got, "events", {"events": [{"kind": "shout", "text": "x"}]}).status_code == 400
    r = runner.call(got, "events", {"events": [{"kind": "say", "text": "a" * 9000}, {"kind": "tool", "text": "Bash: ls"}]})
    assert r.json() == {"seq": 2}
    ev = client.get(f"{API}/runs/{got['run']['id']}/events").json()
    assert ev["done"] is False and len(ev["events"][0]["text"]) == 8192 and ev["events"][0]["text"].endswith("…")
    assert client.get(f"{API}/runs/{got['run']['id']}/events?after=1").json()["events"][0]["kind"] == "tool"
    assert client.get(f"{API}/runs/{got['run']['id']}").json()["run"]["status"] == "running"
    runner.finish(got, result="ok")
    assert client.get(f"{API}/runs/{got['run']['id']}/events").json()["done"] is True


def test_runs_listing_and_today(client, ws, clock, runner):
    t = new_task(client, schedule=EVERY_15, overlap="queue")
    for _ in range(3):
        client.post(f"{API}/tasks/{t['id']}/run", json={})
        got = runner.next()
        if got["run"]:
            runner.finish(got, result="Line one\nPINGBUDDY: notify")
    page = client.get(f"{API}/runs?limit=2").json()
    assert len(page["runs"]) == 2 and page["has_more"] is True
    rest = client.get(f"{API}/runs?limit=2&before={page['runs'][-1]['id']}").json()
    assert rest["has_more"] is False and len(rest["runs"]) == 1
    assert {r["status"] for r in client.get(f"{API}/runs?status=done").json()["runs"]} == {"done"}
    today = client.get(API + "/today").json()
    assert today["tz"] == "Asia/Kolkata" and today["now"] == "2026-12-18T03:30:00Z"
    assert today["next"][0]["task"]["id"] == t["id"] and today["next"][0]["at"] == "2026-12-18T03:45:00Z"
    assert len(today["recent"]) == 3 and today["running"] == [] and today["runners"][0]["name"] == "pc"
    task = client.get(f"{API}/tasks/{t['id']}").json()
    assert task["run_count"] == 3 and task["last_run"]["summary"] == "Line one"



def test_unacknowledged_claim_goes_back_in_the_queue(client, ws, clock, runner):
    # A run handed to a runner that never renewed or reported (e.g. a long-poll whose runner had just restarted)
    # never started anywhere: it is queued again, at most twice, then it fails as "runner lost".
    t = new_task(client)
    client.post(f"{API}/tasks/{t['id']}/run", json={})
    first = runner.next()["run"]["id"]
    for _ in range(2):
        clock.advance(121)
        assert ws.watchdog() == 1
        r = client.get(f"{API}/runs/{first}").json()["run"]
        assert r["status"] == "queued" and r["runner"] == "" and r["error"] == ""
        assert runner.next()["run"]["id"] == first
    clock.advance(121)
    assert ws.watchdog() == 1
    assert client.get(f"{API}/runs/{first}").json()["run"]["error"] == "runner lost"

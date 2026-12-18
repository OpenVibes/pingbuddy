from .conftest import API, new_task

EVERY_15 = {"kind": "every", "minutes": 15, "window": None}


def last_activity(client):
    return client.get(API + "/activity").json()["activity"][0]


def undo_last(client):
    a = last_activity(client)
    assert a["can_undo"] and not a["undone"], a
    assert client.post(f"{API}/activity/{a['id']}/undo", json={}).json() == {"ok": True}
    return a


def test_undo_create_update_delete_pause_resume(client):
    t = new_task(client, schedule=EVERY_15)
    a = undo_last(client)
    assert a["action"] == "task.create" and a["who"] == "Owner" and a["via"] == "web" and a["target"] == f"task:{t['id']}"
    assert client.get(API + "/tasks").json()["tasks"] == []
    assert client.get(API + "/tasks?deleted=1").json()["tasks"][0]["id"] == t["id"]
    client.post(f"{API}/tasks/{t['id']}/restore", json={})

    client.patch(f"{API}/tasks/{t['id']}", json={"title": "Renamed", "schedule": {"kind": "manual"}, "retries": 2})
    a = undo_last(client)
    assert a["action"] == "task.update"
    back = client.get(f"{API}/tasks/{t['id']}").json()
    assert back["title"] == "Morning brief" and back["retries"] == 0 and back["schedule"] == EVERY_15
    assert back["next_run_at"] == "2026-12-18T03:45:00Z"

    client.delete(f"{API}/tasks/{t['id']}")
    assert undo_last(client)["action"] == "task.delete"
    assert client.get(f"{API}/tasks/{t['id']}").json()["deleted_at"] is None

    client.post(f"{API}/tasks/{t['id']}/pause", json={})
    assert undo_last(client)["action"] == "task.pause"
    assert client.get(f"{API}/tasks/{t['id']}").json()["paused"] is False
    client.post(f"{API}/tasks/{t['id']}/pause", json={})
    client.post(f"{API}/tasks/{t['id']}/resume", json={})
    assert undo_last(client)["action"] == "task.resume"
    paused = client.get(f"{API}/tasks/{t['id']}").json()
    assert paused["paused"] is True and paused["next_run_at"] is None

    log = client.get(API + "/activity").json()["activity"]
    assert log[0]["action"] == "undo" and not log[0]["can_undo"]
    undone = [x for x in log if x["undone"]]
    assert len(undone) == 5 and not any(x["can_undo"] for x in undone)
    assert client.post(f"{API}/activity/{undone[0]['id']}/undo", json={}).status_code == 409
    assert client.post(f"{API}/activity/{log[0]['id']}/undo", json={}).status_code == 400
    assert client.post(f"{API}/activity/9999/undo", json={}).status_code == 404


def test_undo_settings(client):
    client.patch(API + "/settings", json={"paused": True, "max_parallel": 5})
    a = undo_last(client)
    assert a["action"] == "settings.update" and a["summary"] == "Paused all runs; set max parallel runs to 5"
    s = client.get(API + "/settings").json()
    assert s["paused"] is False and s["max_parallel"] == 2 and s["tz"] == "Asia/Kolkata"


def test_trash_restore_and_queued_runs(client, ws, clock):
    t = new_task(client)
    run = client.post(f"{API}/tasks/{t['id']}/run", json={}).json()
    client.delete(f"{API}/tasks/{t['id']}")
    assert client.get(f"{API}/runs/{run['id']}").json()["run"]["status"] == "cancelled"
    assert client.post(f"{API}/tasks/{t['id']}/run", json={}).status_code == 404
    restored = client.post(f"{API}/tasks/{t['id']}/restore", json={}).json()
    assert restored["deleted_at"] is None
    assert client.post(f"{API}/tasks/{t['id']}/restore", json={}).status_code == 404
    client.delete(f"{API}/tasks/{t['id']}")
    clock.advance(29 * 86400)
    ws.clean_trash()
    assert client.get(API + "/tasks?deleted=1").json()["tasks"]
    clock.advance(2 * 86400)
    ws.clean_trash()
    assert client.get(API + "/tasks?deleted=1").json()["tasks"] == []
    assert client.get(f"{API}/runs/{run['id']}").status_code == 404


def test_history_cleanup_keeps_the_last_20(client, ws, clock, runner):
    old = new_task(client, title="Old", overlap="queue")
    for _ in range(25):
        client.post(f"{API}/tasks/{old['id']}/run", json={})
        got = runner.next()
        runner.call(got, "events", {"events": [{"kind": "say", "text": "hi"}]})
        runner.finish(got, result="ok")
    clock.advance(91 * 86400)
    fresh = new_task(client, title="Fresh")
    client.post(f"{API}/tasks/{fresh['id']}/run", json={})
    assert ws.history_cleanup() == 5
    runs = client.get(f"{API}/runs?task_id={old['id']}&limit=100").json()["runs"]
    assert len(runs) == 20 and runs[-1]["number"] == 6
    assert ws.db.val("SELECT COUNT(*) FROM events") == 20
    assert client.get(f"{API}/runs?task_id={fresh['id']}").json()["runs"]


def test_search_tasks(client):
    new_task(client, title="Paper watch", prompt="Check arXiv")
    new_task(client, title="Server health", prompt="Ping the apps")
    assert [t["title"] for t in client.get(API + "/tasks?q=arxiv").json()["tasks"]] == ["Paper watch"]
    assert len(client.get(API + "/tasks").json()["tasks"]) == 2

"""History API on the fake store: list, forecast a real SiP task from memory, upload a CSV."""
import os
import time

os.environ["USE_FAKE_MEMORY"] = "1"
os.environ["DEV_STUB"] = "1"

import pytest
from fastapi.testclient import TestClient

from app import history, history_api, main, sip_demo


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(history_api, "UPLOADS", tmp_path / "uploads")
    monkeypatch.setattr(history_api, "loader", history.Loader())
    return TestClient(main.app)


def _wait(bank, n, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if len(history.memory_tasks(main.store, bank, fresh=True)) >= n:
            return
        time.sleep(0.05)
    raise AssertionError(f"{bank} did not reach {n} tasks")


def test_sip_is_listed_with_its_test_result(client):
    items = client.get("/api/history").json()
    sip = items[0]
    assert sip["id"] == "sip" and sip["kind"] == "real" and sip["backtest"]["tasks"] == 865
    assert sip["targets"] and sip["people"]


def test_sip_target_forecast_comes_from_memory_and_reveals_the_actual(client):
    assert client.post("/api/history/sip/load").status_code == 200
    _wait(sip_demo.BANK, len(sip_demo.selection()))
    target = sip_demo.targets()[0]
    f = client.post("/api/history/sip/forecast", json={"task_id": f"T-{target.id}"}).json()
    assert f["class"] and f["actual"] == target.actual and f["task"]["id"] == f"T-{target.id}"
    assert "memory_error" in f and "estimate_error" in f


def test_new_sip_task_typed_in_the_demo(client):
    client.post("/api/history/sip/load")
    _wait(sip_demo.BANK, len(sip_demo.selection()))
    dev = sip_demo.active_developers()[0]
    f = client.post("/api/history/sip/forecast", json={"estimate": 6, "person": dev, "title": "Add export"}).json()
    assert f["tier"] == ["person", "size"] and f["n"] == 30 and f["estimated_on"] == sip_demo.as_of().isoformat()


def test_upload_csv_then_forecast(client):
    rows = "\n".join(f"P-{i},Task {i},Story,Asha,4,{6 + i % 3},2024-01-{i:02d},2024-01-{i + 1:02d}" for i in range(1, 11))
    r = client.post("/api/history/upload", json={"name": "Payments team", "csv": "id,title,type,assignee,estimate,actual,created,resolved\n" + rows})
    assert r.status_code == 200, r.text
    hid = r.json()["id"]
    assert hid == "payments-team" and r.json()["report"]["tasks"] == 10
    # Tested on its own tasks at once: task i sees only tasks finished before day i, so tasks 1-4 lack 3 matches.
    own = r.json()["report"]["own_test"]
    assert (own["scored"], own["skipped"]) == (6, 4) and own["memory_mae_hours"] < own["estimate_mae_hours"]
    _wait("history-payments-team", 10)
    f = client.post(f"/api/history/{hid}/forecast", json={"estimate": 4, "person": "Asha"}).json()
    assert f["n"] == 10 and f["expected"] > 4
    assert any(h["id"] == hid for h in client.get("/api/history").json())


def test_bad_csv_and_bad_requests_get_clear_errors(client):
    r = client.post("/api/history/upload", json={"name": "x", "csv": "name,owner\na,b\n"})
    assert r.status_code == 422 and "estimate" in r.json()["detail"]
    assert client.post("/api/history/nope/forecast", json={"estimate": 3, "person": "a"}).status_code == 404
    assert client.post("/api/history/sip/forecast", json={"title": "no estimate"}).status_code == 422
    assert client.post("/api/history/sip/forecast", json={"task_id": "T-1"}).status_code == 404


def test_forecast_from_half_loaded_memory_is_never_saved(client, tmp_path, monkeypatch):
    from datetime import datetime
    from app import demo_cache
    monkeypatch.setattr(demo_cache, "RECORD", True)
    monkeypatch.setattr(demo_cache, "PATH", tmp_path / "cache.json")
    main.store.delete_bank(sip_demo.BANK)
    sel = sip_demo.selection()
    for t in sel[:20]:
        main.store.retain(sip_demo.BANK, history.task_text(t), context="completed task",
                          timestamp=datetime.combine(t.completed_on, datetime.min.time()), document_id=t.id, tags=history.task_tags(t))
    history.forget_cache(sip_demo.BANK)
    target = f"T-{sip_demo.targets()[0].id}"
    f = client.post("/api/history/sip/forecast", json={"task_id": target}).json()
    assert f["memory_complete"] is False and demo_cache.keys() == []
    client.post("/api/history/sip/load")
    _wait(sip_demo.BANK, len(sel))
    f = client.post("/api/history/sip/forecast", json={"task_id": target}).json()
    assert f["memory_complete"] is True and len(demo_cache.keys()) == 1


def test_half_loaded_memory_serves_the_rehearsal_answer_and_says_why(client, tmp_path, monkeypatch):
    """On stage, a demo task must show the numbers from complete memory, even if this laptop's memory is still loading."""
    from datetime import datetime
    from app import demo_cache
    monkeypatch.setattr(demo_cache, "RECORD", True)
    monkeypatch.setattr(demo_cache, "PATH", tmp_path / "cache.json")
    sel = sip_demo.selection()
    client.post("/api/history/sip/load")
    _wait(sip_demo.BANK, len(sel))
    target = f"T-{sip_demo.targets()[0].id}"
    full = client.post("/api/history/sip/forecast", json={"task_id": target}).json()
    assert full["source"] == "live" and full["memory_complete"] is True
    main.store.delete_bank(sip_demo.BANK)
    for t in sel[:20]:
        main.store.retain(sip_demo.BANK, history.task_text(t), context="completed task",
                          timestamp=datetime.combine(t.completed_on, datetime.min.time()), document_id=t.id, tags=history.task_tags(t))
    history.forget_cache(sip_demo.BANK)
    f = client.post("/api/history/sip/forecast", json={"task_id": target}).json()
    assert f["source"] == "saved" and f["expected"] == full["expected"] and f["n"] == full["n"]
    assert f["fallback_reason"].startswith("MemoryStillLoading") and f"20 of {len(sel)}" in f["fallback_reason"]
    # A new task has no rehearsal answer: it still gets the live forecast, marked as incomplete.
    new = client.post("/api/history/sip/forecast", json={"estimate": 7, "person": "58"}).json()
    assert new["source"] == "live" and new["memory_complete"] is False


def test_preflight_lists_sip_tasks_without_a_saved_forecast(client, tmp_path, monkeypatch):
    from app import demo_cache
    monkeypatch.setattr(demo_cache, "PATH", tmp_path / "empty.json")
    missing = client.get("/api/preflight").json()["missing"]
    assert [m for m in missing if m.startswith("history ")] == [f"history T-{t.id}" for t in sip_demo.targets()]
    assert len([m for m in missing if m.startswith("recall ")]) == len(history_api.EXAMPLE_QUESTIONS)


def test_example_jira_export_learns_each_persons_habit(client):
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "examples" / "jira_export_example.csv").read_text()
    r = client.post("/api/history/upload", json={"name": "Example payments team", "csv": text})
    assert r.status_code == 200 and r.json()["report"]["unit"] == "seconds"
    _wait("history-example-payments-team", 60)
    ravi = client.post("/api/history/example-payments-team/forecast", json={"estimate": 6, "person": "Ravi"}).json()
    asha = client.post("/api/history/example-payments-team/forecast", json={"estimate": 6, "person": "Asha"}).json()
    assert ravi["tier"] == ["person", "size"] and ravi["expected"] > asha["expected"]


def test_preflight_says_what_to_do_when_the_bank_is_missing(client, monkeypatch):
    def missing(*a, **k):
        raise RuntimeError("(404) Reason: Not Found HTTP response headers: <...>")
    monkeypatch.setattr(main.store, "recall", missing)
    monkeypatch.setattr(main, "OFFLINE", False)
    assert client.get("/api/preflight").json()["checks"]["hindsight"] == "FAIL company history not loaded yet: click Load company history"


def test_recorded_outcome_goes_into_memory_and_the_next_forecast_uses_it(client):
    client.post("/api/history/sip/load")
    _wait(sip_demo.BANK, len(sip_demo.selection()))
    dev = sip_demo.active_developers()[0]
    before = client.post("/api/history/sip/forecast", json={"estimate": 6, "person": dev}).json()
    r = client.post("/api/history/sip/outcome", json={"estimate": 6, "actual": 30, "person": dev, "title": "Add export"})
    assert r.status_code == 200, r.text
    assert r.json()["task"]["id"] == "R-1" and r.json()["as_of"] > before["estimated_on"]
    after = client.post("/api/history/sip/forecast", json={"estimate": 6, "person": dev}).json()
    assert after["class"][-1]["id"] == "R-1" and after["estimated_on"] == r.json()["as_of"]
    assert after["expected"] >= before["expected"]
    assert client.get("/api/history").json()[0]["as_of"] == r.json()["as_of"]


def test_ask_the_memory_directly(client):
    client.post("/api/history/sip/load")
    _wait(sip_demo.BANK, len(sip_demo.selection()))
    r = client.post("/api/history/sip/recall", json={"query": "documentation"}).json()
    assert r["memories"] and all("When:" not in m["text"] for m in r["memories"])
    assert all(t.split(":")[0] + ":" in history_api.SHOWN_TAGS for m in r["memories"] for t in m["tags"])
    dev = sip_demo.active_developers()[0]
    only = client.post("/api/history/sip/recall", json={"query": "task", "person": dev}).json()
    assert only["memories"] and all(f"person:{dev}" in m["tags"] for m in only["memories"])
    assert client.post("/api/history/sip/recall", json={"query": "x"}).status_code == 422


def test_committed_saved_answers_cover_every_real_company_click(client, monkeypatch):
    """The offline safety net for the stage: the saved answers committed in data/demo_cache.json
    hold every SiP click the demo script uses, their numbers add up, and no rehearsal test task leaked in."""
    import json
    from pathlib import Path
    from app import demo_cache
    saved = json.loads((Path(__file__).resolve().parent.parent / "data" / "demo_cache.json").read_text())
    for t in sip_demo.targets():
        key = history_api._key("sip", history_api._resolve("sip", history_api.ForecastIn(task_id=f"T-{t.id}")))
        f = saved[key]["payload"]
        assert f["memory_complete"] and f["actual"] == t.actual and f["n"] == len(f["class"])
        assert f["expected"] == pytest.approx(f["estimate"] * f["median_ratio"], abs=0.05 + f["estimate"] * 0.0005)  # the on-screen line multiplies out
        assert f["range"][0] <= f["expected"] <= f["range"][1]
        assert all(c["done"] < f["estimated_on"] for c in f["class"]), "memory may only use tasks finished before the estimate"
    # Offline, the API adds evidence strength to the saved answers too: T-14247 uses everyone's tasks, T-14349 the person's own.
    monkeypatch.setattr(demo_cache, "PATH", Path(__file__).resolve().parent.parent / "data" / "demo_cache.json")
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    got = {t.id: client.post("/api/history/sip/forecast", json={"task_id": f"T-{t.id}"}).json()["strength"] for t in sip_demo.targets()}
    assert got == {"14247": "medium", "14349": "strong"}
    for q in history_api.EXAMPLE_QUESTIONS:
        assert saved[history_api._recall_key("sip", q, None)]["payload"]["memories"]
    assert not any('"id": "R-' in json.dumps(v) for k, v in saved.items() if ":sip:" in k)


def test_offline_upload_tests_the_file_without_storing_it(client, monkeypatch):
    """Backup plan on stage: no Hindsight, yet a team's file still gets its own-history test."""
    monkeypatch.setitem(history_api._state, "offline", True)
    rows = "\n".join(f"P-{i},Task {i},Story,Asha,4,{6 + i % 3},2024-01-{i:02d},2024-01-{i + 1:02d}" for i in range(1, 11))
    r = client.post("/api/history/upload", json={"name": "Payments team", "csv": "id,title,type,assignee,estimate,actual,created,resolved\n" + rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offline"] and body["id"] is None and body["report"]["own_test"]["scored"] == 6
    assert not any(h["kind"] == "upload" for h in client.get("/api/history").json())

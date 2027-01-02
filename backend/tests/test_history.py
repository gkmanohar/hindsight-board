"""Team history: CSV import, memory format, and the forecast read back from memory.
The key test: loading the real SiP tasks into memory and forecasting from memory gives exactly the
numbers of the frozen, tested method in sip.py."""
import os
from datetime import date, datetime

os.environ["USE_FAKE_MEMORY"] = "1"
os.environ["DEV_STUB"] = "1"

import pytest

from app import history as h, sip
from app.memory import FakeStore


def _load(store, bank, tasks):
    store.ensure_bank(bank)
    for t in tasks:
        store.retain(bank, h.task_text(t), context="completed task", timestamp=datetime.combine(t.completed_on, datetime.min.time()),
                     document_id=t.id, tags=h.task_tags(t))
    h.forget_cache(bank)


def test_tags_round_trip():
    t = h.HistoryTask("T-7", "Fix login", "Bug", "Asha Rao", 5, 7.5, date(2024, 1, 2), date(2024, 1, 5))
    back = h.from_tags(t.id, h.task_tags(t))
    assert back["estimate"] == 5 and back["actual"] == 7.5 and back["done"] == date(2024, 1, 5)
    assert back["person"] == "asha-rao" and back["size"] == "<=8h" and back["id"] == "T-7"


def test_memory_forecast_reproduces_the_tested_sip_method():
    tasks = sip.load()
    store, bank = FakeStore(), "history-sip-test"
    _load(store, bank, [h.from_sip(t) for t in tasks])
    checked = 0
    for t, past in sip.walk(tasks, sip.TEST_FROM_YEAR):
        direct = sip.forecast(t, past)
        mem = h.forecast(store, bank, estimate=t.estimate, person=t.developer, estimated_on=t.estimated_on, evidence=False)
        assert mem["expected"] == pytest.approx(direct["expected"], abs=0.06), t.id  # rounding only
        assert [c["id"] for c in mem["class"]] == [f"T-{i}" for i in direct["class"]], t.id
        checked += 1
        if checked >= 150:
            break
    assert checked == 150


def test_forecast_uses_only_tasks_completed_before_the_estimate():
    store, bank = FakeStore(), "history-time"
    old = [h.HistoryTask(f"T-{i}", "old", "Bug", "p1", 4, 8, date(2024, 1, i), date(2024, 1, i + 1)) for i in range(1, 6)]
    future = [h.HistoryTask(f"T-{i}", "future", "Bug", "p1", 4, 2, date(2024, 3, 1), date(2024, 3, 9)) for i in range(10, 20)]
    _load(store, bank, old + future)
    f = h.forecast(store, bank, estimate=4, person="p1", estimated_on=date(2024, 2, 1), evidence=False)
    assert f["n"] == 5 and f["expected"] == 8.0 and f["tier"] == ["person", "size"]


def test_too_little_memory_leaves_the_estimate():
    store, bank = FakeStore(), "history-empty"
    store.ensure_bank(bank)
    f = h.forecast(store, bank, estimate=10, person="x", estimated_on=date(2024, 1, 1), evidence=False)
    assert f["expected"] == 10 and f["p_on_time"] is None and "estimate stands" in f["note"]


def test_csv_generic_columns():
    text = ("id,title,type,assignee,estimate,actual,created,resolved\n"
            "A-1,Add SSO,Story,Asha,8,12,2024-01-02,2024-01-09\n"
            "A-2,Fix bug,Bug,Ravi,2,1.5,2024-01-03,2024-01-04\n"
            "A-3,No numbers,Bug,Ravi,,,2024-01-03,2024-01-04\n")
    tasks, rep = h.parse_csv(text)
    assert [t.id for t in tasks] == ["A-1", "A-2"] and tasks[0].actual == 12 and tasks[0].person == "Asha"
    assert rep["skipped"] == {"no estimate or no actual": 1} and rep["unit"] == "hours"


def test_csv_jira_export_in_seconds_and_text_durations():
    text = ("Issue key,Summary,Issue Type,Assignee,Original Estimate,Time Spent,Created,Resolved\n"
            "PAY-10,Refund flow,Story,Asha,28800,43200,12/Jan/24 9:15 AM,19/Jan/24 5:00 PM\n")
    tasks, rep = h.parse_csv(text)
    assert rep["unit"] == "seconds" and tasks[0].estimate == 8 and tasks[0].actual == 12
    assert tasks[0].estimated_on == date(2024, 1, 12) and tasks[0].completed_on == date(2024, 1, 19)
    assert h._parse_hours("1d 4h", "hours") == 12 and h._parse_hours("30m", "hours") == 0.5


def test_csv_errors_say_what_to_fix():
    with pytest.raises(h.ImportError_, match="estimate and actual"):
        h.parse_csv("name,owner\na,b\n")
    with pytest.raises(h.ImportError_, match="No row has both"):
        h.parse_csv("estimate,actual\n0,5\n,\n")
    with pytest.raises(h.ImportError_, match="empty"):
        h.parse_csv("")


def test_csv_without_dates_uses_row_order():
    tasks, rep = h.parse_csv("estimate;actual\n4;6\n4;5\n")
    assert rep["used_row_order"] and tasks[0].estimated_on < tasks[1].estimated_on


def test_loader_skips_tasks_already_stored_or_queued():
    class Store(FakeStore):
        def queued_documents(self, bank_id):
            return {"T-2"}
    store, bank = Store(), "history-loader"
    tasks = [h.HistoryTask(f"T-{i}", "t", "Bug", "p", 2, 3, date(2024, 1, i), date(2024, 1, i + 1)) for i in range(1, 5)]
    _load(store, bank, tasks[:1])
    loader = h.Loader()
    loader.start(store, bank, tasks, "x")
    import time
    while loader.status(bank)["state"] == "running":
        time.sleep(0.01)
    job = loader.status(bank)
    assert job["queued"] == 2 and job["skipped_existing"] == 2


def test_quantile_and_likely_range():
    from app.forecast_math import quantile
    assert quantile([1, 2, 3, 4, 5], 0.5) == 3 and quantile([1, 2, 3, 4, 5], 0.1) == pytest.approx(1.4)
    assert quantile([7], 0.9) == 7
    store, bank = FakeStore(), "history-range"
    tasks = [h.HistoryTask(f"T-{i}", "t", "Bug", "p", 4, 4 * r, date(2024, 1, i), date(2024, 1, i + 1))
             for i, r in enumerate([0.5, 1, 1, 1.5, 2, 3], start=1)]
    _load(store, bank, tasks)
    f = h.forecast(store, bank, estimate=4, person="p", estimated_on=date(2024, 3, 1), evidence=False)
    assert f["range"][0] < f["expected"] < f["range"][1] and f["range"] == [3.0, 10.0]


def test_evidence_strength_levels():
    from app.forecast_math import evidence_strength
    assert evidence_strength(27, own=True) == "strong"
    assert evidence_strength(27, own=False) == "medium"
    assert evidence_strength(19, own=True) == "weak"
    assert evidence_strength(0, own=False) == "none"


def test_strong_evidence_misses_less_on_the_design_years():
    """The levels were set on 2006-2009: there, strong forecasts must miss far less than weak ones."""
    from app import sip_demo
    c = sip_demo.strength_check(2006, 2009)
    assert c["strong"]["tasks"] > 1000 and c["weak"]["tasks"] > 100
    assert c["strong"]["mae_hours"] < c["weak"]["mae_hours"] / 2
    assert c["strong"]["within_25pct"] > c["weak"]["within_25pct"]


def test_own_history_test_matches_the_frozen_method_on_real_data():
    """Uploading SiP's own file would score exactly like the frozen backtest, on the tasks that had a class."""
    tasks = sip.load()
    own = h.own_backtest([h.HistoryTask(f"T-{t.id}", t.summary, t.sub, t.developer, t.estimate, t.actual,
                                        t.estimated_on, t.completed_on) for t in tasks])
    rows = [r for r in sip.backtest(tasks, start_year=2004)["rows"] if r["class_size"] > 0]
    assert own["scored"] == len(rows) and own["tasks"] == len(tasks)
    assert own["memory_mae_hours"] == round(sum(abs(r["expected"] - r["actual"]) for r in rows) / len(rows), 2)


def test_own_history_test_never_uses_later_tasks():
    early = [h.HistoryTask(f"T-{i}", "t", "Bug", "p", 4, 8, date(2024, 1, i), date(2024, 1, i + 1)) for i in range(1, 7)]
    late = [h.HistoryTask(f"T-{i}", "t", "Bug", "p", 4, 1, date(2024, 6, 1), date(2024, 6, 2)) for i in range(10, 30)]
    only_early = h.own_backtest(early)
    with_late = h.own_backtest(early + late)
    # The late tasks all start the same day, so none can see another; they cannot change the early forecasts either.
    assert only_early["scored"] == 2 and with_late["scored"] == 2 + 20
    assert only_early["memory_mae_hours"] == 0.0  # every early task took exactly 2x, and memory said 2x


def test_own_history_test_is_fast_on_the_largest_allowed_file():
    import random
    import time
    from datetime import timedelta
    random.seed(1)
    d0 = date(2020, 1, 1)
    tasks = [h.HistoryTask(f"T-{i}", "t", "Bug", f"p{random.randint(1, 40)}", 4, 4 * random.uniform(0.5, 2),
                           d0 + timedelta(days=i // 20), d0 + timedelta(days=i // 20 + random.randint(1, 9)))
             for i in range(h.MAX_ROWS)]
    t = time.time()
    assert h.own_backtest(tasks)["scored"] > 19_000
    assert time.time() - t < 5, "an upload must not hang on a large export"


@pytest.mark.parametrize("text, words", [
    ("", "The file is empty."),
    ("   \n  ", "The file is empty."),
    ("PK\x03\x04\x14\x00\x06\x00" + "\x01\x02\x03" * 50, "Save As, CSV"),
    ("estimate,actual\n4,5\n3,3\n8,12\n", "at least 10 finished tasks"),
    ("estimate,actual\n" + "\n".join("1000000000000,2000000000000" for _ in range(20)), "over 5,000 hours"),
])
def test_odd_files_get_one_plain_sentence(monkeypatch, text, words):
    """A judge may pick the Excel file, an empty export or a file with a typo: say what to do."""
    from fastapi.testclient import TestClient
    from app import history_api, main
    monkeypatch.setitem(history_api._state, "offline", True)
    r = TestClient(main.app).post("/api/history/upload", json={"name": "", "csv": text})
    assert r.status_code == 422 and words in r.json()["detail"]


def test_a_typo_row_is_skipped_not_averaged():
    rows = "\n".join(f"{3 + i % 4},{4 + i % 5}" for i in range(20))
    tasks, report = h.parse_csv("estimate,actual\n" + rows + "\n40000,45000\n")
    assert len(tasks) == 20 and report["skipped"] == {"over 5,000 hours (a typo or the wrong unit?)": 1}

"""The stage safety net: live answers are saved, failures and timeouts serve the saved answer."""
import os
import time

os.environ["USE_FAKE_MEMORY"] = "1"
os.environ["DEV_STUB"] = "1"

import pytest
from fastapi.testclient import TestClient

from app import demo_cache, main
from app.seed_data import PROPOSALS


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_cache, "PATH", tmp_path / "demo_cache.json")
    monkeypatch.setattr(demo_cache, "RECORD", True)
    monkeypatch.setattr(demo_cache, "LIVE_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "live")
    monkeypatch.setattr(main, "taught", 0)


def boom():
    raise ConnectionError("Hindsight down")


def test_live_answer_is_saved_then_served_when_live_fails():
    k = demo_cache.key_for("advise", PROPOSALS[0])
    assert demo_cache.live_or_saved(k, lambda: {"x": 1})["source"] == "live"
    out = demo_cache.live_or_saved(k, boom)
    assert out["x"] == 1 and out["source"] == "saved" and "Hindsight down" in out["fallback_reason"]


def test_slow_live_call_falls_back_within_the_limit():
    k = demo_cache.key_for("patterns")
    demo_cache.record(k, {"content": "saved text"})
    t = time.time()
    out = demo_cache.live_or_saved(k, lambda: time.sleep(3) or {"content": "late"})
    assert out["content"] == "saved text" and time.time() - t < 2


def test_no_saved_answer_raises():
    with pytest.raises(demo_cache.NoAnswer):
        demo_cache.live_or_saved("advise:none:t0", boom)


def test_key_changes_with_text_and_taught_notes():
    p = dict(PROPOSALS[0])
    base = demo_cache.key_for("advise", p)
    assert demo_cache.key_for("advise", p, taught=1) != base
    assert demo_cache.key_for("advise", {**p, "text": p["text"] + " Rust."}) != base


def test_stub_answers_are_never_saved(monkeypatch):
    monkeypatch.setattr(demo_cache, "RECORD", False)
    demo_cache.live_or_saved("k", lambda: {"x": 1})
    assert demo_cache.lookup("k") is None


def test_api_serves_saved_advice_when_memory_breaks(monkeypatch):
    c = TestClient(main.app)
    c.post("/api/seed")
    live = c.post("/api/advise", json=PROPOSALS[0]).json()
    assert live["source"] == "live"
    monkeypatch.setattr(main.store, "recall", lambda *a, **k: boom())
    monkeypatch.setattr(main.store, "reflect", lambda *a, **k: boom())
    saved = c.post("/api/advise", json=PROPOSALS[0])
    assert saved.status_code == 200 and saved.json()["source"] == "saved"
    assert saved.json()["with_memory"] == live["with_memory"]


def test_teach_then_forget_restores_the_first_answer_key():
    c = TestClient(main.app)
    c.post("/api/seed")
    assert c.post("/api/teach", json={"text": "Dmitri is on leave in January"}).json()["retained"]
    assert main.taught == 1 and main.taught_docs
    assert c.post("/api/forget-notes").json()["forgotten"]
    assert main.taught == 0 and not main.taught_docs


def test_offline_mode_never_calls_live(monkeypatch):
    k = demo_cache.key_for("patterns")
    demo_cache.record(k, {"content": "saved"})
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    called = []
    out = demo_cache.live_or_saved(k, lambda: called.append(1) or {"content": "live"})
    assert out["content"] == "saved" and not called


def test_preflight_lists_what_is_missing():
    pf = TestClient(main.app).get("/api/preflight").json()
    assert not pf["ready"] and f"{PROPOSALS[0]['id']}.advise" in pf["missing"]


def test_offline_stage_check_is_ready_without_a_key(monkeypatch):
    """The backup plan on stage: saved answers, no key. The stage check must say Ready, not ask for a key."""
    from pathlib import Path
    monkeypatch.setattr(demo_cache, "PATH", Path(__file__).resolve().parent.parent / "data" / "demo_cache.json")
    monkeypatch.setattr(main, "OFFLINE", True)
    monkeypatch.setattr(main.config, "GROQ_API_KEY", "")
    pf = TestClient(main.app).get("/api/preflight").json()
    assert pf["checks"]["llm"].startswith("not needed") and pf["ready"], pf
    # The header on the projector must not read like an error either.
    assert "missing" not in TestClient(main.app).get("/api/health").json()["llm"]


def test_slip_ratios_ground_an_anchored_forecast():
    from app.agents import apply_slip_ratios
    from app.memory import Memory

    class NoRecall:
        def recall(self, *a, **k):
            return []

    ev = [Memory(id="1", text="Outcome of D-020: estimated 9 weeks, took 22 weeks (slip ratio 2.4x).", tags=["decision:D-020"]),
          Memory(id="2", text="Outcome of D-003 slipped, slip ratio 2.1x.", document_id="D-003-outcome")]
    f = {"expected_weeks": 8.0, "p_on_time": 60.0,
         "precedents": [{"decision_id": "D-020"}, {"decision_id": "D-003"}, {"decision_id": "D-013", "relation": "contrast"}]}
    ev.append(Memory(id="c", text="Outcome of D-013: slip ratio 1.0x", tags=["decision:D-013"]))
    apply_slip_ratios(NoRecall(), "b", {"predicted_weeks": 8}, f, ev)
    assert f["expected_weeks"] == 18.0 and f["model_weeks"] == 8.0   # 8 x median(2.1, 2.4); the contrast case is left out
    assert f["p_on_time"] == 25.0 and f["model_p_on_time"] == 60.0    # 0 of 2 on time: (0 + 1) / (2 + 2) = 25%

    on_plan = {"expected_weeks": 8.0, "precedents": [{"decision_id": "D-026"}]}
    apply_slip_ratios(NoRecall(), "b", {"predicted_weeks": 8},
                      on_plan, [Memory(id="3", text="D-026 took 7 weeks (slip ratio 1.2x)", tags=["decision:D-026"])])
    assert on_plan["expected_weeks"] == 8.0 and "model_weeks" not in on_plan


def test_on_time_launch_with_an_incident_is_not_a_plain_go():
    from app.agents import apply_incident_history
    from app.memory import Memory

    class NoRecall:
        def recall(self, *a, **k):
            return []

    ev = [Memory(id="1", text="Outcome of D-011: result partial. Shipped Nov 25. The waiver double-applied (INC-2388).",
                 tags=["decision:D-011"]),
          Memory(id="2", text="Outcome of D-027: estimated 3 weeks, took 3 weeks.", tags=["decision:D-027"])]
    f = {"verdict": "go", "precedents": [{"decision_id": "D-011"}, {"decision_id": "D-027"}], "required_changes": []}
    apply_incident_history(NoRecall(), "b", f, ev)
    assert f["verdict"] == "go_with_changes" and list(f["incident_basis"]) == ["D-011"]
    assert "D-011" in f["required_changes"][0]

    assert "slipped" in f["headline"] and "landed on time" not in f["headline"]  # no class ratios: no on-time claim

    rc = {"decisions": [{"id": "D-011", "ratio": 1.0}, {"id": "D-027", "ratio": 1.0}]}
    on = {"verdict": "go", "precedents": [], "required_changes": [], "reference_class": rc}
    apply_incident_history(NoRecall(), "b", on, ev)
    assert on["incidents_on_time"] and "landed on time" in on["headline"]

    slow = {"verdict": "go", "precedents": [], "required_changes": [],
            "reference_class": {"decisions": [{"id": "D-011", "ratio": 2.1}, {"id": "D-027", "ratio": 2.4}]}}
    apply_incident_history(NoRecall(), "b", slow, ev)
    assert slow["incidents_on_time"] is False and "landed on time" not in slow["headline"]

    clean = {"verdict": "go", "precedents": [{"decision_id": "D-027"}], "required_changes": []}
    apply_incident_history(NoRecall(), "b", clean, ev)
    assert clean["verdict"] == "go" and "incident_basis" not in clean


def test_a_taught_note_moves_the_forecast():
    from app.agents import apply_team_notes
    from app.memory import Memory

    class OneNote:
        def recall(self, *a, **k):
            return [Memory(id="n", text="Dmitri Volkov is on leave Jan 5 to Apr 1 | When: Jan 5", document_id="note-1")]

    class Model:
        def json(self, system, user, temperature=0.2):
            assert "Dmitri Volkov is on leave Jan 5 to Apr 1" in user and "| When" not in user
            return {"extra_weeks": 6, "p_on_time": 15, "reason": "The only event-bus engineer is away for 12 weeks."}

    p = {"title": "t", "team": "Platform", "kind": "migration", "date": "2026-12-15", "text": "x",
         "predicted_weeks": 8, "confidence": 85}
    f = {"expected_weeks": 18.0, "p_on_time": 30.0}
    apply_team_notes(OneNote(), Model(), "b", p, f, [])
    assert f["expected_weeks"] == 24.0 and f["note_adjustment"]["weeks"] == 6
    assert f["p_on_time"] == 22.5  # 30 × 18 ÷ 24: the formula, not the model's guess

    untouched = {"expected_weeks": 18.0, "p_on_time": 30.0}
    apply_team_notes(type("NoNotes", (), {"recall": lambda *a, **k: []})(), Model(), "b", p, untouched, [])
    assert untouched == {"expected_weeks": 18.0, "p_on_time": 30.0}


def test_incident_rank_reads_the_fact_not_metadata_or_negations():
    from app.agents import _incident_rank
    assert _incident_rank("Zero SSO incidents were reported in the 12 months after") == 0
    assert _incident_rank("Rate limits were retuned on July 2 | When: 2026-07-02 | response to incident") == 0
    assert _incident_rank("Outcome of D-011 was partial.") == 1
    assert _incident_rank("CSV export broke for 1,900 merchants") == 2
    assert _incident_rank("A batch job caused Sev-1 incident INC-2790") == 3


def test_negated_incidents_with_hyphenated_words_are_not_incidents():
    from app.agents import _incident_rank
    assert _incident_rank("two weeks late, all 38 services moved, no customer-facing incidents") == 0


def test_reconsider_keeps_the_shown_forecast_and_applies_only_the_note(monkeypatch):
    from app import agents
    from app.memory import Memory

    class OneNote:
        def recall(self, *a, **k):
            return [Memory(id="n", text="Dmitri Volkov is on leave Jan 5 to Apr 1", document_id="note-1")]

    class Model:
        def json(self, system, user, temperature=0.2):
            assert "runs from 2026-12-15" in user
            return {"overlap_weeks": 12, "extra_weeks": 12, "p_on_time": 5, "reason": "Dmitri is away Jan 5 to Apr 1."}

    monkeypatch.setattr(agents, "gather_evidence", lambda *a, **k: [])
    p = {"title": "t", "team": "Platform", "kind": "migration", "date": "2026-12-15", "text": "x",
         "predicted_weeks": 8, "confidence": 85}
    shown = {"expected_weeks": 18.0, "p_on_time": 30.0, "verdict": "stop"}
    after, _ = agents.reconsider_with_notes(OneNote(), Model(), "b", p, shown)
    assert after["expected_weeks"] == 30.0 and after["before_note"] == {"expected_weeks": 18.0, "p_on_time": 30.0}
    again, _ = agents.reconsider_with_notes(OneNote(), Model(), "b", p, after)  # asking twice does not add twice
    assert again["expected_weeks"] == 30.0 and again["before_note"]["expected_weeks"] == 18.0


def test_rewrite_retries_when_it_ships_in_the_past(monkeypatch):
    from app import agents
    calls = []

    class Model:
        def json(self, system, user, temperature=0.2):
            calls.append(user)
            if len(calls) == 1:
                return {"text": "Ship on 2026-10-15.", "predicted_weeks": 4, "changes": ["Moved to 2026-10-15"]}
            return {"text": "Ship on 2027-01-19.", "predicted_weeks": 4, "changes": ["Moved to 2027-01-19"]}

    monkeypatch.setattr(agents, "advise_with_memory", lambda *a, **k: ({"precedents": []}, []))
    p = {"id": "P-C", "title": "t", "team": "Growth", "kind": "launch", "date": "2026-12-15", "text": "x",
         "predicted_weeks": 3, "confidence": 85}
    out = agents.improve(None, Model(), "b", p, {"required_changes": ["move the date"]})
    assert len(calls) == 2 and "2026-10-15" in calls[1] and "TODAY: 2026-12-15" in calls[0]
    assert "2027-01-19" in out["proposal"]["text"]



def test_rewrite_retries_when_the_ship_date_leaves_no_room_for_the_work(monkeypatch):
    from app import agents
    calls = []

    class Model:
        def json(self, system, user, temperature=0.2):
            calls.append(user)
            if len(calls) == 1:
                return {"text": "Ship on 2027-01-10.", "predicted_weeks": 9, "changes": []}
            return {"text": "Ship on 2027-02-23.", "predicted_weeks": 9, "changes": []}

    monkeypatch.setattr(agents, "advise_with_memory", lambda *a, **k: ({"precedents": []}, []))
    p = {"id": "P-A", "title": "t", "team": "Platform", "kind": "migration", "date": "2026-12-15", "text": "x",
         "predicted_weeks": 8, "confidence": 85}
    out = agents.improve(None, Model(), "b", p, {"required_changes": []})
    assert len(calls) == 2 and "2027-02-16" in calls[1]      # 9 weeks after 2026-12-15
    assert "2027-02-23" in out["proposal"]["text"]

def test_slip_ratio_is_read_in_every_wording_hindsight_uses():
    from app.agents import _ratio_of
    from app.memory import Memory
    cases = {
        "Outcome of D-020: estimated 9 weeks, took 22 weeks (slip ratio 2.4x).": 2.4,
        "The migration was estimated to take 10 weeks but actually took 21 weeks, resulting in a slip ratio of 2.1x": 2.1,
        "Project D-004 was estimated to take 6 weeks but took 11 weeks.": 1.8,
        "D-010 was estimated at 8 weeks and took 15 weeks | When: 2024-12": 1.9,
        "It was a 1.7x slip.": 1.7,
    }
    for text, want in cases.items():
        assert _ratio_of(Memory(id="x", text=text, tags=["decision:D-001"])) == ("D-001", want), text
    assert _ratio_of(Memory(id="x", text="Lesson: custom builds slip.", tags=["decision:D-001"])) == (None, None)


def test_conditions_are_read_from_hindsight_wording():
    from app.agents import parse_conditions
    assert parse_conditions(["Platform team owns it, no spike/trial, key‑person risk noted"]) == \
        {"named_owner": False, "spike": False, "key_person_risk": True}
    assert parse_conditions(["owned by Dmitri Volkov, spike trial before committing, key-person risk not noted"]) == \
        {"named_owner": True, "spike": True, "key_person_risk": False}
    assert parse_conditions(["with Dev Patel as owner, no spike/trial or key-person risk"]) == \
        {"named_owner": True, "spike": False, "key_person_risk": False}
    assert parse_conditions(["decided by Lina Chen, owner, Growth team"])["named_owner"] is True
    assert parse_conditions(["Platform and Data are jointly the DRI"])["named_owner"] is False
    rewrite = "The Platform team will take it on. Owner: Dmitri Volkov. Backup: Dev Patel. We will add a 1‑week spike."
    assert parse_conditions([rewrite])["named_owner"] is True and parse_conditions([rewrite])["spike"] is True
    named = "The Platform team will take it on. We will add a 1-week spike. Dmitri Volkov is the named owner."
    assert parse_conditions([named])["named_owner"] is True
    assert parse_conditions(["Migrations with no named owner and one person holding key knowledge slip about 2x.",
                             "Priya asked who is the single owner of the migration; no reply"])["named_owner"] is False
    assert parse_conditions(["The Platform team will take it on. We are skipping a spike. "
                             "Dmitri Volkov is the only engineer who has touched the event bus."]) == \
        {"named_owner": False, "spike": False, "key_person_risk": True}


def test_reference_class_forecasts_from_matching_past_decisions():
    from app.agents import _PROFILES, apply_reference_class
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, "rc", d)
        retain_outcome(store, "rc", d)
    p = {"id": "new", "title": "Migrate billing", "team": "Platform", "kind": "migration", "date": "2026-12-15",
         "text": "The Platform team will take it on. We are skipping a spike. Dmitri Volkov is the only engineer.",
         "predicted_weeks": 8, "confidence": 85}
    f = {"expected_weeks": 8.0, "p_on_time": 70.0}
    assert apply_reference_class(store, "rc", p, f, [])
    rc = f["reference_class"]
    ids = [x["id"] for x in rc["decisions"]]
    assert "D-003" in ids and "D-020" in ids and rc["median"] >= 2.0       # unowned, no spike, key person
    assert f["expected_weeks"] == round(8 * rc["median"], 1) and rc["model_weeks"] == 8.0
    assert f["p_on_time"] == round(100 * (rc["on_time"] + 1) / (rc["n"] + 2), 1)


def test_reference_class_keeps_the_kind_of_work():
    from app.agents import _PROFILES, apply_reference_class
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, "rc2", d)
        retain_outcome(store, "rc2", d)
    p = {"id": "new", "title": "Build a rules engine", "team": "Payments", "kind": "build", "date": "2026-12-15",
         "text": "Build an in-house rules engine. Elena Ortiz owns it.", "predicted_weeks": 6, "confidence": 80}
    f = {"expected_weeks": 6.0, "p_on_time": 70.0}
    assert apply_reference_class(store, "rc2", p, f, [])
    rc = f["reference_class"]
    assert rc["kind"] == "build" and rc["median"] >= 1.6 and rc["on_time"] == 0
    builds = {d["id"] for d in DECISIONS if d["kind"] == "build"}
    assert {x["id"] for x in rc["decisions"]} <= builds


def test_incidents_in_the_reference_class_are_reported():
    from app.agents import _PROFILES, apply_incident_history, apply_reference_class
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, "rc3", d)
        retain_outcome(store, "rc3", d)
    p = {"id": "new", "title": "Ship a pricing change", "team": "Growth", "kind": "launch", "date": "2026-11-27",
         "text": "Ship a billing config change on Dec 18. Lina Chen owns it.", "predicted_weeks": 3, "confidence": 85}
    f = {"expected_weeks": 3.0, "p_on_time": 80.0, "verdict": "go", "headline": "Go", "required_changes": [],
         "precedents": [{"decision_id": "D-021", "relation": "similar"}]}
    assert apply_reference_class(store, "rc3", p, f, [])
    apply_incident_history(store, "rc3", f, [])
    rc = f["reference_class"]
    assert {"D-011", "D-022"} <= set(rc["incidents"])           # on-time launches that broke things
    assert f["verdict"] == "go_with_changes" and f["verdict_from_history"]
    assert "caused incidents" in f["required_changes"][0]


def test_failure_patterns_are_counted_from_memory():
    from app.agents import _PROFILES, patterns_from_recall
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, "pat", d)
        retain_outcome(store, "pat", d)
    text = patterns_from_recall(store, None, "pat")
    builds = next(l for l in text.splitlines() if l.startswith("- **Builds**"))
    assert "0 of 5 on time" in builds and "D-024" in builds
    launches = next(l for l in text.splitlines() if l.startswith("- **Launches**"))
    assert "caused incidents" in launches and "D-011" in launches
    assert "purchases" in text.split("What landed on time:")[1]


def test_precedents_are_described_from_memory():
    from app.agents import _PROFILES, apply_memory_facts
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, "facts", d)
        retain_outcome(store, "facts", d)
    rows = [{"decision_id": d, "relation": "similar", "what_happened": "landed on time", "why_it_matters": "x"}
            for d in ("D-014", "D-003", "D-026", "D-020")]
    f = {"precedents": rows, "incident_basis": {}, "reference_class": {"decisions": [{"id": "D-020"}]}}
    p = {"kind": "migration", "text": "The Platform team will take it on. We are skipping a spike."}
    apply_memory_facts(store, "facts", f, p)
    d014, d003, d026, d020 = f["precedents"]
    assert "1.9x" in d014["what_happened"] and "slipped" in d014["what_happened"]
    assert d014["model_said"] == "landed on time" and d014["relation"] == "contrast"
    assert d014["why_it_matters"].startswith("Different kind of work (build)")
    assert d003["why_it_matters"] == "Same kind of work and conditions." and d003["relation"] == "similar"
    assert "one named owner" in d026["why_it_matters"] and "a spike first" in d026["why_it_matters"]
    assert d020["why_it_matters"] == "In the reference class."
    apply_memory_facts(store, "facts", f, p)
    assert d014["model_said"] == "landed on time"  # applying twice keeps the model's original words


def test_offline_mode_explains_how_to_judge_a_new_proposal(monkeypatch):
    """A judge who types their own proposal in saved mode gets told what to do, not a bare failure."""
    from app import demo_cache
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    with pytest.raises(demo_cache.NoAnswer, match="four demo proposals"):
        demo_cache.live_or_saved("advise|never-seen-proposal", lambda: {"x": 1})


def test_second_load_click_stores_nothing_new(monkeypatch):
    """A mistaken click on Load company history during the demo must not re-read 56 memories (Groq budget)."""
    c = TestClient(main.app)
    c.post("/api/seed")
    calls = []
    monkeypatch.setattr(main.store, "retain", lambda *a, **k: calls.append(a))
    r = c.post("/api/seed").json()
    assert r["retained_documents"] == 0 and r["already_stored"] == 2 * len(main.DECISIONS) and not calls

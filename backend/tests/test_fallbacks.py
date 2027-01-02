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


def _tagged_bank(name):
    from app.agents import _PROFILES
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    _PROFILES.clear()
    store = FakeStore()
    for d in DECISIONS:
        retain_proposal(store, name, d)
        retain_outcome(store, name, d)
    return store


def test_the_four_stage_forecasts_equal_the_true_data():
    """Read from exact tags, the forecasts are the same on every load of memory."""
    from app.agents import apply_reference_class
    from app.seed_data import PROPOSALS
    store = _tagged_bank("rc-stage")
    want = {"P-A": (18.0, 25.0, ["D-003", "D-020"]), "P-B": (11.1, 16.7, ["D-004", "D-010", "D-018", "D-024"]),
            "P-C": (3.0, 87.5, ["D-005", "D-007", "D-011", "D-017", "D-022", "D-027"]),
            "P-D": (3.0, 71.4, ["D-002", "D-009", "D-013", "D-021", "D-025"])}
    for p in PROPOSALS:
        f = {"expected_weeks": p["predicted_weeks"], "p_on_time": 70.0}
        assert apply_reference_class(store, "rc-stage", p, f, [])
        got = (f["expected_weeks"], f["p_on_time"], [x["id"] for x in f["reference_class"]["decisions"]])
        assert got == want[p["id"]], p["id"]


def test_exact_tags_win_over_reworded_text(monkeypatch):
    """Hindsight rewords extracted facts on each load; a tagged decision never goes back to the text."""
    from app import agents
    store = _tagged_bank("rc-tags")
    monkeypatch.setattr(agents, "decision_profile", lambda *a: (_ for _ in ()).throw(AssertionError("text read")))
    d020 = next(x for x in agents.all_profiles(store, "rc-tags") if x["id"] == "D-020")
    assert d020 == {"id": "D-020", "kind": "migration", "ratio": 2.4, "named_owner": False, "spike": False,
                    "key_person_risk": True}


def test_the_slip_tag_is_only_on_the_outcome():
    """The live replay forecasts each decision before its outcome is stored: the plan must not carry the slip."""
    from app.memory import outcome_tags, proposal_tags
    from app.seed_data import DECISIONS
    for d in DECISIONS:
        assert not any(t.startswith("slip:") for t in proposal_tags(d))
        assert any(t.startswith("slip:") for t in outcome_tags(d))


def test_a_bank_loaded_before_the_tags_still_reads_the_text():
    from app import agents
    from app.memory import FakeStore, outcome_text, proposal_text, tags_for
    from app.seed_data import DECISIONS
    agents._PROFILES.clear()
    store, d = FakeStore(), next(x for x in DECISIONS if x["id"] == "D-003")
    from datetime import datetime
    for doc, text in ((f"{d['id']}-proposal", proposal_text(d)), (f"{d['id']}-outcome", outcome_text(d))):
        store.retain("old", text, context="x", timestamp=datetime(2024, 1, 1), document_id=doc, tags=tags_for(d))
    [p] = agents.all_profiles(store, "old")
    assert p["ratio"] == 2.1 and p["named_owner"] is False and p["key_person_risk"] is True


def test_load_adds_exact_tags_to_memory_loaded_before_them(monkeypatch):
    """A laptop that loaded memory before the tags existed gets them on the next Load, without re-reading."""
    from datetime import datetime

    from app import agents, main
    from app.memory import FakeStore, outcome_text, proposal_text, tags_for
    from app.seed_data import DECISIONS
    store = FakeStore()
    for d in DECISIONS:  # the old load: text and the three old tags only
        for doc, text in ((f"{d['id']}-proposal", proposal_text(d)), (f"{d['id']}-outcome", outcome_text(d))):
            store.retain(main.config.MAIN_BANK, text, context="x", timestamp=datetime(2024, 1, 1), document_id=doc, tags=tags_for(d))
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "OFFLINE", False)
    retains = []
    monkeypatch.setattr(store, "retain", lambda *a, **k: retains.append(a))
    r = main.seed()
    assert r["retained_documents"] == 0 and r["tags_added"] == 56 and not retains
    monkeypatch.setattr(agents, "decision_profile", lambda *a: (_ for _ in ()).throw(AssertionError("text read")))
    assert len(agents.all_profiles(store, main.config.MAIN_BANK)) == 28
    assert main.seed()["tags_added"] == 0  # the next click changes nothing


def test_a_slow_note_never_holds_the_stage_and_ask_again_uses_the_saved_answer(monkeypatch):
    """Groq rate-limited on stage: memory takes minutes to read a taught note. Teach answers within the
    time limit, and Ask again serves the saved after-teaching answer instead of a live one without the note."""
    import threading
    c = TestClient(main.app)
    c.post("/api/seed")
    main.unread_notes.clear()
    release = threading.Event()
    real = main.store.retain
    monkeypatch.setattr(main.store, "retain", lambda *a, **k: (release.wait(10), real(*a, **k)))
    p = PROPOSALS[0]
    shown = c.post("/api/advise", json=p).json()["with_memory"]
    demo_cache.record(demo_cache.key_for("reconsider", p, 1), {"proposal": p, "with_memory": {**shown, "expected_weeks": 31.0}, "evidence": []})
    t0 = time.time()
    r = c.post("/api/teach", json={"text": "Dmitri Volkov is on leave Jan 5 to Apr 1."}).json()
    assert time.time() - t0 < 3 and r["pending"] and r["source"] == "saved"
    again = c.post("/api/reconsider", json={"proposal": p, "with_memory": shown}).json()
    assert again["source"] == "saved" and again["with_memory"]["expected_weeks"] == 31.0
    assert "reading the taught note" in again["fallback_reason"]
    release.set()
    main.unread_notes[0].result(timeout=10)
    after = c.post("/api/reconsider", json={"proposal": p, "with_memory": shown}).json()
    # Read now: the note is applied live, or (when memory cannot recall it) the saved answer; never "no change".
    assert "note_adjustment" in after["with_memory"] if after["source"] == "live" else after["with_memory"]["expected_weeks"] == 31.0
    assert c.post("/api/forget-notes").json()["forgotten"] and not main.unread_notes


def test_forget_removes_notes_left_by_earlier_runs_and_the_stage_check_flags_them(monkeypatch):
    """A note that finished loading after it was forgotten (Groq slow), or one from an earlier run,
    would change every forecast. Forget removes every note in memory, and the stage check shows any left."""
    from datetime import datetime
    from app.memory import FakeStore
    store = FakeStore()
    store.retain(main.config.MAIN_BANK, "Decision D-001 ...", context="x", timestamp=datetime(2024, 1, 1), document_id="D-001-proposal", tags=[])
    store.retain(main.config.MAIN_BANK, "Dmitri Volkov is on leave", context="note", timestamp=datetime(2027, 1, 1),
                 document_id="note-20270101000000", tags=["source:user"])
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "OFFLINE", False)
    c = TestClient(main.app)
    main.taught_docs.clear()  # this run taught nothing: the note is from an earlier one
    assert c.get("/api/preflight").json()["checks"]["taught_notes"].startswith("FAIL 1 taught note")
    assert c.post("/api/forget-notes").json()["forgotten"]
    assert [d["id"] for d in store.documents(main.config.MAIN_BANK)] == ["D-001-proposal"]
    assert "taught_notes" not in c.get("/api/preflight").json()["checks"]


def test_a_note_adds_the_overlap_computed_in_code_not_the_model_guess():
    """Dmitri away Jan 5 to Apr 1 (last day off), project Dec 15 for 18 weeks (to Apr 20): 87 days = 12.4 weeks,
    so 18 -> 30.4 weeks and 25% x 18 / 30.4 = 14.8%, whatever number the model would have guessed."""
    from app.agents import absence_weeks, apply_team_notes
    from app.memory import FakeStore, Memory
    assert round(absence_weeks("2026-12-15", "2027-04-20", "2027-01-05", "2027-04-01"), 1) == 12.4
    assert absence_weeks("2026-12-15", "2027-04-20", "2027-05-01", "2027-06-01") == 0
    assert absence_weeks("2026-12-15", "2027-04-20", "soon", None) is None

    class LLM:
        def json(self, *a, **k):
            return {"affects_project": True, "person": "Dmitri Volkov", "away_from": "2027-01-05",
                    "away_to": "2027-04-01", "backup_named": False, "extra_weeks": 13, "reason": "Dmitri is away."}
    p = {**PROPOSALS[0], "date": "2026-12-15"}
    f = {"expected_weeks": 18.0, "p_on_time": 25.0}
    note = Memory(id="n", text="Dmitri Volkov is on leave Jan 5 to Apr 1.", document_id="note-1", date="2027-01-02")
    apply_team_notes(FakeStore(), LLM(), "b", p, f, [note])
    assert (f["expected_weeks"], f["p_on_time"], f["note_adjustment"]["weeks"]) == (30.4, 14.8, 12.4)
    adj = f["note_adjustment"]
    assert (adj["away_from"], adj["away_to"], adj["project_end"], adj["overlap_days"]) == ("2027-01-05", "2027-04-01", "2027-04-20", 87)


def test_teaching_twice_offline_still_shows_the_saved_after_teaching_answer(monkeypatch):
    """Offline on stage, a second click on Remember and ask again must not end in an error."""
    c = TestClient(main.app)
    p = PROPOSALS[0]
    demo_cache.record(demo_cache.key_for("reconsider", p, 1), {"proposal": p, "with_memory": {"expected_weeks": 30.4}, "evidence": []})
    monkeypatch.setattr(main, "OFFLINE", True)
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    body = {"proposal": p, "with_memory": {"expected_weeks": 18.0, "p_on_time": 25.0}}
    for _ in range(2):
        c.post("/api/teach", json={"text": "Dmitri Volkov is on leave Jan 5 to Apr 1."})
        r = c.post("/api/reconsider", json=body)
        assert r.status_code == 200 and r.json()["with_memory"]["expected_weeks"] == 30.4


def test_reusable_recalls_are_kept_until_memory_changes():
    """Three of the four evidence recalls do not depend on the proposal's words; they are reused until a
    document is stored or forgotten, so a judge's own proposal needs one new recall, not four."""
    from datetime import datetime

    from app import agents
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    from app.stub_llm import StubLLM
    store = FakeStore(StubLLM())
    for d in DECISIONS:
        retain_proposal(store, "b", d)
        retain_outcome(store, "b", d)
    calls = []
    real = store.recall
    store.recall = lambda *a, **k: calls.append(a[1]) or real(*a, **k)
    agents._RECALL_CACHE.clear()
    assert agents.warm_evidence(store, "b", PROPOSALS[:1], ["buy"]) == 4  # the conditions angle is shared
    calls.clear()
    p = {**PROPOSALS[0], "text": "A different wording of the billing move."}
    first = agents.gather_evidence(store, "b", p)
    assert len(calls) == 1  # only the proposal's own words are new
    store.retain("b", "Team note: Dmitri is on leave.", context="team note", timestamp=datetime(2027, 1, 2),
                 document_id="note-1", tags=["source:note"])
    calls.clear()
    agents.gather_evidence(store, "b", p)
    assert len(calls) == 4 and first  # memory changed, so nothing stale is reused


def test_no_note_recall_when_memory_holds_no_note():
    from app import agents
    from app.memory import FakeStore
    from app.stub_llm import StubLLM
    store = FakeStore(StubLLM())
    calls = []
    store.recall = lambda *a, **k: calls.append(a) or []
    f = {"expected_weeks": 18.0, "p_on_time": 25.0}
    agents.apply_team_notes(store, StubLLM(), "b", PROPOSALS[0], f, [])
    assert calls == [] and "note_adjustment" not in f


def test_the_rewrite_sees_how_each_kind_of_work_went_in_memory():
    """Counted in code from the exact tags: every build slipped, four of five purchases landed on time."""
    from app import agents
    from app.memory import FakeStore, retain_outcome, retain_proposal
    from app.seed_data import DECISIONS
    from app.stub_llm import StubLLM
    store = FakeStore(StubLLM())
    for d in DECISIONS:
        retain_proposal(store, "b", d)
        retain_outcome(store, "b", d)
    record = agents.history_by_kind(store, "b")
    assert "build: 5 past decisions, 0 landed on time, slip 1.7x to 1.9x" in record
    assert "buy: 5 past decisions, 4 landed on time, slip 1x to 1.2x" in record
    seen = []

    class LLM(StubLLM):
        def json(self, system, user, **k):
            seen.append(user)
            return super().json(system, user, **k)
    agents.improve(store, LLM(), "b", PROPOSALS[1], {"required_changes": ["Run a spike"]})
    assert "HISTORY BY KIND OF WORK (counted from memory): " + record in seen[0]


def test_a_rewrite_that_copies_the_brief_header_is_cleaned():
    from app import agents
    from app.memory import FakeStore
    from app.stub_llm import StubLLM

    class LLM(StubLLM):
        def json(self, system, user, **k):
            if "rewrite engineering proposals" in system:
                return {"text": "Proposal P-A: Move billing\nTeam: Platform. Type: migration.\nMove billing events. Owner: Dmitri.",
                        "predicted_weeks": 8, "changes": [], "kind": "migration"}
            return super().json(system, user, **k)
    r = agents.improve(FakeStore(StubLLM()), LLM(), "b", PROPOSALS[0], {"required_changes": []})
    assert r["proposal"]["text"] == "Move billing events. Owner: Dmitri."


@pytest.mark.parametrize("change, words", [
    ({"text": ""}, "sentence or two"),
    ({"text": "      "}, "sentence or two"),
    ({"text": "🚀🔥💯🤖"}, "sentence or two"),
    ({"text": "Move search to OpenSearch. " * 400}, "Keep it under 4,000"),
    ({"predicted_weeks": 0}, "between 0.5 and 104"),
    ({"predicted_weeks": -3}, "between 0.5 and 104"),
    ({"predicted_weeks": 1000}, "between 0.5 and 104"),
])
def test_odd_input_gets_one_plain_sentence_before_any_model_call(monkeypatch, change, words):
    """A judge typing something odd sees what to fix, at once, with no memory or model call."""
    calls = []
    monkeypatch.setattr(main, "advise_with_memory", lambda *a, **k: calls.append(a))
    body = {"title": "x", "text": "Move search to OpenSearch. Platform owns it.", "predicted_weeks": 6, **change}
    r = TestClient(main.app).post("/api/advise", json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and words in r.json()["detail"]
    assert calls == []


def test_odd_but_readable_input_is_accepted_and_cleaned():
    p = main.ProposalIn(title="x", text="  బిల్లింగ్ సేవను కొత్త వ్యవస్థకు మార్చండి  ", kind="spaceship", confidence=250, predicted_weeks=6)
    assert p.text.startswith("బిల్లింగ్") and p.kind == "unknown" and p.confidence == 100


def test_failure_messages_are_plain_words():
    from app.demo_cache import plain_reason
    assert "Hindsight" in plain_reason("ClientConnectorError: Cannot connect to host localhost:8888 ssl:default")
    assert "too long" in plain_reason("LLMError: 413 Payload Too Large")
    assert "request limit" in plain_reason("LLMError: could not get JSON: qwen rate limited for 11s")
    assert "40 seconds" in plain_reason("live call took over 40s")
    for r in ("ClientConnectorError: x 8888", "413", "rate limited", "took over"):
        assert "Error" not in plain_reason(r) and "ssl" not in plain_reason(r)


def test_text_that_is_not_a_plan_says_so_instead_of_a_confident_forecast(monkeypatch):
    from app import agents, config
    monkeypatch.setattr(config, "USE_REFLECT", False)
    from app.memory import FakeStore
    from app.stub_llm import StubLLM

    class LLM(StubLLM):
        def json(self, system, user, **k):
            if system is agents.ON_SYSTEM:
                return {"expected_weeks": 12.6, "p_on_time": 20, "verdict": "stop", "headline": "Stop.", "is_plan": False}
            return super().json(system, user, **k)
    p = {**PROPOSALS[0], "text": "I want pizza for lunch tomorrow.", "predicted_weeks": 6}
    f, _ = agents.advise_with_memory(FakeStore(StubLLM()), LLM(), "b", p)
    assert f["not_a_plan"] and f["headline"].startswith("This does not read like an engineering plan")
    assert "6-week estimate" in f["headline"]
    real, _ = agents.advise_with_memory(FakeStore(StubLLM()), StubLLM(), "b", PROPOSALS[0])
    assert "not_a_plan" not in real


def test_typed_text_is_checked_once_for_being_a_plan_and_the_demo_proposals_are_not(monkeypatch):
    from app import agents, config
    from app.memory import FakeStore
    from app.stub_llm import StubLLM
    monkeypatch.setattr(config, "USE_REFLECT", False)
    asked = []

    class LLM(StubLLM):
        def json(self, system, user, **k):
            if system is agents.PLAN_CHECK_SYSTEM:
                asked.append(user)
                return {"is_plan": "asdkjh" not in user}
            return super().json(system, user, **k)
    custom = {**PROPOSALS[0], "id": "custom", "text": "asdkjh qwpoe zzxmn lorem blorp"}
    f, _ = agents.advise_with_memory(FakeStore(StubLLM()), LLM(), "b", custom)
    assert f.get("not_a_plan") and asked == ["asdkjh qwpoe zzxmn lorem blorp"]
    f, _ = agents.advise_with_memory(FakeStore(StubLLM()), LLM(), "b", {**custom, "text": "Shard Postgres. Ana owns it. 6 weeks."})
    assert not f.get("not_a_plan")
    asked.clear()
    agents.advise_with_memory(FakeStore(StubLLM()), LLM(), "b", PROPOSALS[0])
    assert asked == []  # the demo proposals are plans: no extra request


def test_a_paused_model_is_skipped_and_a_third_model_answers(monkeypatch):
    """Live on Jan 2 two models were paused at once: the third answers, and the paused ones are not asked again."""
    import httpx
    from app import llm as llm_mod
    monkeypatch.setattr(llm_mod, "_PAUSED_UNTIL", {})
    asked = []

    class R:
        def __init__(self, code, body=None):
            self.status_code, self._body, self.headers = code, body, {"retry-after": "30"}
        def json(self):
            return self._body
        def raise_for_status(self):
            pass

    def post(url, json, headers, timeout):
        asked.append(json["model"])
        if json["model"] in ("a", "b"):
            return R(429)
        return R(200, {"choices": [{"message": {"content": '{"ok": true}'}}]})
    monkeypatch.setattr(httpx, "post", post)
    g = llm_mod.GroqLLM(api_key="k", model="a", fallback="b")
    g.models = ["a", "b", "c"]
    assert g.json("s", "u") == {"ok": True} and asked == ["a", "b", "c"]
    asked.clear()
    assert g.json("s", "u") == {"ok": True} and asked == ["c"]  # no request spent on the paused ones


def test_the_model_chain_has_three_models_by_default():
    from app.llm import GroqLLM
    assert GroqLLM(api_key="k").models == ["openai/gpt-oss-20b", "qwen/qwen3.8-27b", "openai/gpt-oss-120b"]


def test_groq_down_fails_at_once_instead_of_retrying(monkeypatch):
    """With no key or a rejected key the stage must fall back in a second, not after minutes of retries."""
    import time as _t

    import httpx
    from app import llm as llm_mod
    monkeypatch.setattr(llm_mod, "_GROQ_DOWN", {"until": 0.0, "why": ""})
    calls = []

    class R:
        status_code, headers = 401, {}
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(1) or R())
    t = _t.time()
    with pytest.raises(llm_mod.LLMError):
        llm_mod.GroqLLM(api_key="").json("s", "u")
    assert calls == []  # no key: no request at all
    g = llm_mod.GroqLLM(api_key="wrong")
    with pytest.raises(llm_mod.LLMError):
        g.json("s", "u")
    assert len(calls) == 1  # rejected once, then every model is skipped
    with pytest.raises(llm_mod.LLMError):
        g.json("s", "u")
    assert len(calls) == 1 and _t.time() - t < 1


def test_ask_again_never_shows_an_unread_note_as_no_change(monkeypatch):
    """Live on Jan 2 with no model: Ask again showed the numbers from before the note, as a live answer."""
    from app import agents
    c = TestClient(main.app)
    monkeypatch.setattr(main, "taught", 0)
    monkeypatch.setattr(main, "taught_texts", [])
    p = PROPOSALS[0]
    demo_cache.record(demo_cache.key_for("reconsider", p, 1), {"proposal": p, "with_memory": {"expected_weeks": 30.4, "p_on_time": 14.8}, "evidence": []})
    monkeypatch.setattr(agents, "apply_team_notes", lambda *a, **k: None)  # the note could not be read
    c.post("/api/teach", json={"text": "Dmitri Volkov is on leave Jan 5 to Apr 1."})
    r = c.post("/api/reconsider", json={"proposal": p, "with_memory": {"expected_weeks": 18.0, "p_on_time": 25.0}})
    assert r.status_code == 200 and r.json()["source"] == "saved" and r.json()["with_memory"]["expected_weeks"] == 30.4


def test_the_saved_ask_again_answer_is_never_shown_for_a_different_note(monkeypatch):
    c = TestClient(main.app)
    monkeypatch.setattr(main, "taught", 0)
    monkeypatch.setattr(main, "taught_texts", [])
    monkeypatch.setattr(main, "OFFLINE", True)
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    p = PROPOSALS[0]
    demo_cache.record(demo_cache.key_for("reconsider", p, 1), {"proposal": p, "with_memory": {"expected_weeks": 30.4, "p_on_time": 14.8}, "evidence": []})
    c.post("/api/teach", json={"text": "Ana Souza is out from March 1 to March 20."})
    r = c.post("/api/reconsider", json={"proposal": p, "with_memory": {"expected_weeks": 18.0, "p_on_time": 25.0}})
    assert r.status_code == 502 and "only the rehearsed note" in r.json()["detail"]


def test_rehearsed_note_is_recognised_in_the_ways_a_presenter_types_it():
    yes = ["Dmitri Volkov is on leave Jan 5 to Apr 1.", "Dmitri Volkov will be on parental leave from January 5 to April 1.",
           "dmitri volkov on leave jan. 5 - apr. 1"]
    no = ["Dmitri Volkov is on leave Jan 5 to Apr 10.", "Ana Souza is on leave Jan 5 to Apr 1.", "Dmitri is back Jan 5."]
    assert all(main.is_rehearsed_note(t) for t in yes) and not any(main.is_rehearsed_note(t) for t in no)


def test_with_no_model_a_click_skips_the_memory_work(monkeypatch):
    from app import llm as llm_mod
    monkeypatch.setattr(main, "llm", llm_mod.GroqLLM(api_key=""))
    with pytest.raises(llm_mod.LLMError, match="no GROQ_API_KEY"):
        main.need_llm()


def test_every_refusal_names_the_field_in_plain_words():
    c = TestClient(main.app)
    assert c.post("/api/advise", json={"title": "x", "text": "Move search to OpenSearch, platform team", "predicted_weeks": "six"}).json()["detail"] \
        == "The predicted weeks must be a number."
    assert c.post("/api/teach", json={}).json()["detail"] == "The text is missing."
    r = c.post("/api/teach", json={"text": "  ok  "})
    assert r.status_code == 422 and "Write the fact in a sentence" in r.json()["detail"]
    r = c.post("/api/teach", json={"text": "Dmitri is away. " * 100})
    assert r.status_code == 422 and "under 1,000 characters" in r.json()["detail"]

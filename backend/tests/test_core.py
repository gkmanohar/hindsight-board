import os
os.environ["USE_FAKE_MEMORY"] = "1"
os.environ["DEV_STUB"] = "1"

from app.agents import normalize, on_time, advise_with_memory, advise_without_memory, improve, premortem
from app.llm import extract_json
from app.memory import FakeStore, outcome_text, proposal_text, retain_outcome, retain_proposal
from app.replay import replay, summarize, timeline
from app.seed_data import DECISIONS, PROPOSALS
from app.stub_llm import StubLLM


def test_extract_json_handles_fences_and_prose():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('<think>hmm {x}</think> {"a": {"b": 2}} trailing') == {"a": {"b": 2}}


def test_normalize_clamps_and_defaults():
    out = normalize({"expected_weeks": "abc", "p_on_time": 400, "verdict": "maybe"}, PROPOSALS[0])
    assert out["expected_weeks"] == PROPOSALS[0]["predicted_weeks"]
    assert out["p_on_time"] == 100 and out["verdict"] == "go_with_changes"


def test_seed_data_consistent():
    ids = [d["id"] for d in DECISIONS]
    assert len(ids) == len(set(ids)) == 28
    for d in DECISIONS:
        assert d["outcome_at"] > d["decided_at"] and d["outcome_at"] < "2026-12-15"
    assert "slip ratio" in outcome_text(DECISIONS[2]) and "D-003" in proposal_text(DECISIONS[2])


def test_pattern_strengths_in_seed():
    ratio = lambda d: d["actual_weeks"] / d["predicted_weeks"]
    buys = [ratio(d) for d in DECISIONS if d["kind"] == "buy"]
    builds = [ratio(d) for d in DECISIONS if d["kind"] == "build"]
    no_owner = [ratio(d) for d in DECISIONS if d["owner"].startswith("none")]
    spiked = [ratio(d) for d in DECISIONS if d["spike"]]
    assert max(buys) < 1.25 and min(builds) > 1.5 and min(no_owner) > 1.8 and max(spiked) < 1.2


def test_timeline_orders_outcome_before_decision_on_same_day():
    ev = timeline(DECISIONS)
    assert [e[0] for e in ev] == sorted(e[0] for e in ev)


def test_fake_recall_finds_relevant_history():
    s = FakeStore(StubLLM())
    s.ensure_bank("b")
    for d in DECISIONS[:6]:
        retain_proposal(s, "b", d); retain_outcome(s, "b", d)
    hits = s.recall("b", "migrate search pipeline Elasticsearch OpenSearch")
    assert hits and "D-003" in hits[0].decision_ids


def test_on_time_threshold():
    assert on_time(11.5, 10) and not on_time(11.6, 10)


def test_replay_runs_and_memory_helps():
    s, llm = FakeStore(StubLLM()), StubLLM()
    events = list(replay(s, llm))
    assert events[0]["type"] == "start" and events[-1]["type"] == "done"
    outcomes = [e for e in events if e["type"] == "outcome"]
    assert len(outcomes) == 28
    sm = events[-1]["summary"]
    assert sm["mae_last"]["on"] < sm["mae_last"]["off"]


def test_advise_pair_returns_evidence():
    s, llm = FakeStore(StubLLM()), StubLLM()
    s.ensure_bank("b")
    for d in DECISIONS:
        retain_proposal(s, "b", d); retain_outcome(s, "b", d)
    on, ev = advise_with_memory(s, llm, "b", PROPOSALS[0])
    off = advise_without_memory(llm, PROPOSALS[0])
    assert ev and on["expected_weeks"] > off["expected_weeks"]


def _full_store():
    s = FakeStore(StubLLM())
    s.ensure_bank("b")
    for d in DECISIONS:
        retain_proposal(s, "b", d); retain_outcome(s, "b", d)
    return s


def test_risk_phrases_keep_only_real_substrings():
    s, llm = _full_store(), StubLLM()
    on, _ = advise_with_memory(s, llm, "b", PROPOSALS[0])
    assert [r["phrase"] for r in on["risk_phrases"]] == ["skipping a spike"]


def test_premortem_is_dated_after_forecast():
    s, llm = _full_store(), StubLLM()
    on, _ = advise_with_memory(s, llm, "b", PROPOSALS[0])
    pm = premortem(s, llm, "b", PROPOSALS[0], on)
    assert pm["dated"] > PROPOSALS[0]["date"] and "D-020" in pm["text"]


def test_improve_returns_new_proposal_and_forecast():
    s, llm = _full_store(), StubLLM()
    on, _ = advise_with_memory(s, llm, "b", PROPOSALS[0])
    out = improve(s, llm, "b", PROPOSALS[0], on)
    assert out["proposal"]["id"].endswith("-v2") and out["changes"] and "expected_weeks" in out["with_memory"]

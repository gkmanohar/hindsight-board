"""Chronological replay: the learning-curve engine.

We start from an EMPTY bank and walk company history in date order.
Before each outcome is known, both agents forecast it. Then the outcome is
retained into Hindsight, and the next forecast can use it. The score for
each decision is how far each forecast was from what really happened.
"""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Iterator

from .agents import advise_with_memory, advise_without_memory, on_time
from .llm import GroqLLM, LLMError
from .memory import MemoryStore, ensure_bank_safe, retain_outcome, retain_proposal
from .seed_data import DECISIONS

CACHE = Path(__file__).resolve().parent.parent / "data" / "replay_cache.json"


def _proposal_view(d: dict) -> dict:
    return {"id": d["id"], "title": d["title"], "team": d["team"], "kind": d["kind"], "date": d["decided_at"],
            "text": d["proposal"] + " Stated assumptions: " + "; ".join(d["assumptions"]) +
                    f" Named owner: {d['owner']}. Spike or trial first: {'yes' if d['spike'] else 'no'}."
                    f" Key-person risk: {'yes' if d['key_person_risk'] else 'no'}.",
            "predicted_weeks": d["predicted_weeks"], "confidence": d["confidence"]}


def timeline(decisions: list[dict]) -> list[tuple[str, int, str, dict]]:
    events = []
    for d in decisions:
        events.append((d["decided_at"], 1, "decide", d))
        events.append((d["outcome_at"], 0, "outcome", d))  # outcomes sort before decisions on the same day
    return sorted(events, key=lambda e: (e[0], e[1], e[3]["id"]))


def _mae(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 2) if xs else 0.0


def replay(store: MemoryStore, llm: GroqLLM, limit: int | None = None) -> Iterator[dict]:
    decisions = DECISIONS[:limit] if limit else DECISIONS
    bank = f"replay-{int(time.time())}"
    ensure_bank_safe(store, bank)
    yield {"type": "start", "bank": bank, "total": len(decisions), "store": store.name}
    pending: dict[str, dict] = {}
    scored: list[dict] = []
    try:
        for when, _, kind, d in timeline(decisions):
            if kind == "decide":
                p = _proposal_view(d)
                try:
                    off = advise_without_memory(llm, p)
                except LLMError:
                    off = {"expected_weeks": d["predicted_weeks"], "p_on_time": d["confidence"], "verdict": "go",
                           "headline": "(LLM unavailable)", "precedents": [], "likely_failed_assumptions": [], "required_changes": []}
                on, evidence = advise_with_memory(store, llm, bank, p)
                memory_size = len(evidence)
                pending[d["id"]] = {"on": on, "off": off}
                retain_proposal(store, bank, d)
                yield {"type": "forecast", "date": when, "id": d["id"], "title": d["title"],
                       "team_weeks": d["predicted_weeks"], "on_weeks": on["expected_weeks"],
                       "off_weeks": off["expected_weeks"], "on_headline": on["headline"],
                       "off_headline": off["headline"], "evidence": memory_size,
                       "cited": on.get("cited_ids", [])}
            else:
                retain_outcome(store, bank, d)
                f = pending.pop(d["id"])
                actual, pred = d["actual_weeks"], d["predicted_weeks"]
                row = {
                    "id": d["id"], "date": when, "actual_weeks": actual, "team_weeks": pred,
                    "on_weeks": f["on"]["expected_weeks"], "off_weeks": f["off"]["expected_weeks"],
                    "err_on": abs(f["on"]["expected_weeks"] - actual),
                    "err_off": abs(f["off"]["expected_weeks"] - actual),
                    "err_team": abs(pred - actual),
                    "label": on_time(actual, pred),
                    "p_on": f["on"]["p_on_time"] / 100, "p_off": f["off"]["p_on_time"] / 100,
                }
                scored.append(row)
                yield {"type": "outcome", **row, "result": d["result"], "n": len(scored),
                       "running": {"on": _mae([r["err_on"] for r in scored]),
                                   "off": _mae([r["err_off"] for r in scored]),
                                   "team": _mae([r["err_team"] for r in scored])}}
    finally:
        pass
    yield {"type": "done", "summary": summarize(scored), "bank": bank}


def brier(rows: list[dict], key: str) -> float:
    return round(sum((r[key] - (1.0 if r["label"] else 0.0)) ** 2 for r in rows) / len(rows), 3) if rows else 0.0


def summarize(scored: list[dict]) -> dict:
    k = max(1, min(8, len(scored) // 3))
    first, last = scored[:k], scored[-k:]
    return {
        "n": len(scored), "window": k,
        "mae_first": {"on": _mae([r["err_on"] for r in first]), "off": _mae([r["err_off"] for r in first]),
                      "team": _mae([r["err_team"] for r in first])},
        "mae_last": {"on": _mae([r["err_on"] for r in last]), "off": _mae([r["err_off"] for r in last]),
                     "team": _mae([r["err_team"] for r in last])},
        "brier_on": brier(scored, "p_on"), "brier_off": brier(scored, "p_off"),
    }


def save_cache(events: list[dict]) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(events))


def load_cache() -> list[dict] | None:
    return json.loads(CACHE.read_text()) if CACHE.exists() else None

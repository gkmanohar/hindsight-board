"""Advisor agents: one without memory, one with Hindsight memory."""
from __future__ import annotations

import hashlib
import re

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from typing import Any

from . import config
from .llm import GroqLLM, LLMError
from .memory import Memory, MemoryStore

# Hindsight rewrites each outcome in its own words, so read the ratio in any of the forms it uses:
# "slip ratio 2.4x", "slip ratio of 2.4x", "a 2.4x slip", or only "estimated 10 weeks ... took 21 weeks".
_RATIO = re.compile(r"slip ratio(?:\s+of)?\s*([0-9]+(?:\.[0-9]+)?)\s*[x×]|([0-9]+(?:\.[0-9]+)?)\s*[x×]\s+slip", re.I)
_EST_TOOK = re.compile(r"estimate[ds]?(?:\s+(?:to\s+take|at|of))?\s+([0-9]+(?:\.[0-9]+)?)[\s-]*weeks?\b.{0,80}?\btook\s+"
                       r"([0-9]+(?:\.[0-9]+)?)\s*weeks?", re.I | re.S)
_DID = re.compile(r"\bD-\d{3}\b")

VERDICTS = {"go", "go_with_changes", "stop"}

FORECAST_SCHEMA = {
    "type": "object",
    "properties": {
        "expected_weeks": {"type": "number", "description": "Realistic duration in weeks, not the team's estimate"},
        "p_on_time": {"type": "number", "description": "Probability 0-100 of finishing within 115% of the estimate"},
        "verdict": {"type": "string", "enum": ["go", "go_with_changes", "stop"]},
        "headline": {"type": "string", "description": "One sentence a VP can read in 5 seconds"},
        "precedents": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "decision_id": {"type": "string"},
                    "relation": {"type": "string", "enum": ["similar", "contrast"],
                                 "description": "similar: same kind of work under the same conditions. "
                                                "contrast: the opposite choice, shown to compare"},
                    "what_happened": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                },
                "required": ["decision_id", "relation", "what_happened", "why_it_matters"],
            },
        },
        "proposal_conditions": {
            "type": "object",
            "description": "What the proposal itself says. null when it does not say",
            "properties": {"named_owner": {"type": ["boolean", "null"]}, "spike": {"type": ["boolean", "null"]},
                           "key_person_risk": {"type": ["boolean", "null"]}},
        },
        "is_plan": {"type": "boolean", "description": "false when the text is not a piece of engineering work at all"},
        "likely_failed_assumptions": {"type": "array", "items": {"type": "string"}},
        "required_changes": {"type": "array", "items": {"type": "string"}},
        "risk_phrases": {
            "type": "array",
            "description": "Short phrases copied EXACTLY from the proposal text that match a past failure",
            "items": {
                "type": "object",
                "properties": {"phrase": {"type": "string"}, "decision_id": {"type": "string"}, "why": {"type": "string"}},
                "required": ["phrase", "decision_id", "why"],
            },
        },
    },
    "required": ["expected_weeks", "p_on_time", "verdict", "headline"],
}

OFF_SYSTEM = (
    "You are a senior engineering advisor. You know nothing about this company's history. "
    "Judge the proposal using general industry knowledge only. "
    "Return JSON with keys: expected_weeks (number), p_on_time (0-100), verdict (go|go_with_changes|stop), "
    "headline (one sentence), precedents (empty list), likely_failed_assumptions (list), required_changes (list)."
)

ON_SYSTEM = (
    "You are the decision board of Halcyon Pay. Use ONLY the memories provided as evidence of company history. "
    "Cite decision IDs. Compare conditions in the new proposal (owner, spike, vendor available, ship date, key people) "
    "with the precedents and their slip ratios. Do not simply repeat the team's estimate. "
    "A precedent is a success only if it landed on time AND caused no incident, rollback or partial result. "
    "An on-time launch that caused an incident is a failure: compare the ship date with past incidents near "
    "quarter end and the holiday freeze. If conditions match precedents that landed on time without incidents, say go. "
    "Return JSON with keys: expected_weeks, p_on_time (0-100), verdict (go|go_with_changes|stop), headline, "
    "precedents (list of {decision_id, relation, what_happened, why_it_matters}; relation is 'similar' for the same kind "
    "of work under the same conditions, 'contrast' for the opposite choice, for example a vendor purchase when the "
    "proposal builds in-house), likely_failed_assumptions, required_changes, "
    "proposal_conditions ({named_owner, spike, key_person_risk}: true or false from the proposal text, null if it "
    "does not say; a team without a named person is named_owner false), "
    "is_plan (false only when the text does not describe a piece of engineering work at all, such as random letters, "
    "lunch plans or a question; a real plan in any language is true), "
    "risk_phrases (list of {phrase, decision_id, why}). Each phrase must be 2-8 words copied EXACTLY from the proposal text, "
    "for example 'skipping a spike' or 'The Platform team will take it on', and must point to the past decision it repeats."
)


# Is the text a plan at all? Asked on its own, because a side question inside the long forecast prompt is
# answered unreliably (random letters: 1 of 2). On its own, on the larger model: 11 of 11 right in a test
# (random letters, "hello world test", a lunch plan flagged; "Shard Postgres", "Outsource QA", Telugu passed).
PLAN_CHECK_SYSTEM = (
    "Decide if a text describes a piece of work a company team could plan: software, infrastructure, a purchase, "
    "a launch, hiring or a process change, in any language, however short. Random letters, greetings, test words, "
    "food or personal plans, and questions are not. Return JSON {\"is_plan\": true or false}.")


def is_a_plan(llm: GroqLLM, text: str) -> bool | None:
    """False only when the model is sure the text is not a plan; None when the check could not run."""
    checker = GroqLLM(model=config.PLAN_CHECK_MODEL, fallback=config.GROQ_FALLBACK_MODEL) if isinstance(llm, GroqLLM) else llm
    try:
        v = checker.json(PLAN_CHECK_SYSTEM, text[:1500], temperature=0).get("is_plan")
    except Exception:
        return None
    return v if isinstance(v, bool) else None


def brief(p: dict) -> str:
    return (f"Proposal {p.get('id', '')}: {p['title']}\nTeam: {p['team']}. Type: {p['kind']}. Date: {p['date']}.\n"
            f"{p['text']}\nTeam estimate: {p['predicted_weeks']} weeks, {p['confidence']}% confident.")


def normalize(raw: dict[str, Any], p: dict) -> dict[str, Any]:
    def num(v, default):
        try:
            return float(v)
        except (TypeError, ValueError):
            return float(default)

    weeks = max(0.5, min(num(raw.get("expected_weeks"), p["predicted_weeks"]), 104))
    p_on = max(0.0, min(num(raw.get("p_on_time"), 50), 100))
    verdict = raw.get("verdict") if raw.get("verdict") in VERDICTS else "go_with_changes"
    def clean_list(v):
        return [str(x) for x in v] if isinstance(v, list) else []

    precedents = []
    for item in raw.get("precedents") or []:
        if isinstance(item, dict) and _DID.fullmatch(str(item.get("decision_id", "")).strip()):
            row = {k: str(item.get(k, "")) for k in ("decision_id", "what_happened", "why_it_matters")}
            row["relation"] = "contrast" if str(item.get("relation", "")).lower() == "contrast" else "similar"
            precedents.append(row)
    text = p.get("text", "")
    risk_phrases = []
    for item in raw.get("risk_phrases") or []:
        if not isinstance(item, dict):
            continue
        phrase = str(item.get("phrase", "")).strip().strip('"').strip()
        did = str(item.get("decision_id", "")).strip()
        # Keep only phrases we can highlight and that point to a real decision ID.
        if phrase and phrase.lower() in text.lower() and _DID.fullmatch(did):
            risk_phrases.append({"phrase": phrase, "decision_id": did, "why": str(item.get("why", ""))})
    pc = raw.get("proposal_conditions")
    extra = {"proposal_conditions": {k: v for k, v in pc.items() if isinstance(v, bool)}} if isinstance(pc, dict) else {}
    if raw.get("is_plan") is False:
        extra["not_a_plan"] = True
    return {
        **extra,
        "risk_phrases": risk_phrases,
        "expected_weeks": round(weeks, 1), "p_on_time": round(p_on, 1), "verdict": verdict,
        "headline": str(raw.get("headline", "")).strip(),
        "precedents": precedents,
        "likely_failed_assumptions": clean_list(raw.get("likely_failed_assumptions")),
        "required_changes": clean_list(raw.get("required_changes")),
    }


def advise_without_memory(llm: GroqLLM, p: dict) -> dict[str, Any]:
    return normalize(llm.json(OFF_SYSTEM, brief(p), temperature=0), p)


def evidence_queries(p: dict) -> list[tuple[str, list[str] | None, bool]]:
    """The four recall angles as (query, tags, reusable). Only the first one reads the proposal's own words;
    the other three depend on the kind of work and the team alone, so their answers can be reused."""
    return [
        (f"{p['title']}. {p['text']}", None, False),
        (f"{p['kind']} decisions by the {p['team']} team: how long they took, what slipped, what failed", None, True),
        ("owner, spike, key person, vendor alternative, ship date: which conditions predicted success or failure", None, True),
        (f"Outcome of past {p['kind']} decisions: estimated, took, slip ratio, what went wrong", [f"kind:{p['kind']}"], True),
    ]


# Hindsight answers recalls about one at a time: four together took 21 s, one alone 4.5 s. A reusable angle
# is kept until the bank's documents change (anything stored, tagged or forgotten changes the version).
_RECALL_CACHE: dict[tuple, list[Memory]] = {}
_check_pool = ThreadPoolExecutor(max_workers=2)


def memory_version(store: MemoryStore, bank: str) -> str | None:
    try:
        docs = store.documents(bank)
    except Exception:
        return None
    return hashlib.sha1("|".join(sorted(f"{d['id']}:{','.join(sorted(d.get('tags') or []))}" for d in docs)).encode()).hexdigest()


def cached_recall(store: MemoryStore, bank: str, query: str, tags: list[str] | None, version: str | None) -> list[Memory]:
    if version is None:
        return store.recall(bank, query, limit=8, tags=tags)
    key = (getattr(store, "name", ""), bank, version, query, tuple(tags or ()))
    if key not in _RECALL_CACHE:
        _RECALL_CACHE[key] = store.recall(bank, query, limit=8, tags=tags)
    return _RECALL_CACHE[key]


def warm_evidence(store: MemoryStore, bank: str, proposals: list[dict], kinds: list[str]) -> int:
    """Run the reusable angles ahead of the first question (stage proposals, then every kind), one at a time so
    Hindsight stays free for a click. A judge's own proposal then needs one new recall, not four."""
    version, done = memory_version(store, bank), 0
    if version is None:
        return 0
    wanted = [q for p in proposals for q in evidence_queries(p)[1:]]
    wanted += [q for k in kinds for q in evidence_queries({"title": "", "text": "", "kind": k, "team": "Platform"})[2:]]
    for query, tags in dict.fromkeys((q, tuple(t or ())) for q, t, _ in wanted):
        try:
            cached_recall(store, bank, query, list(tags) or None, version)
            done += 1
        except Exception:
            break
    return done


def gather_evidence(store: MemoryStore, bank: str, p: dict) -> list[Memory]:
    """Four recall angles, merged and de-duplicated. The last one is limited to decisions of the
    same kind (build, buy, launch, migration), so a build is compared with past builds."""
    version = memory_version(store, bank)
    queries = evidence_queries(p)
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(lambda q: cached_recall(store, bank, q[0], q[1], version if q[2] else None), queries))
    # Hindsight can return the same fact twice (a world fact and the observation built
    # from it), so de-duplicate by normalized text as well as by id.
    seen, merged = set(), []
    for batch in batches:
        for m in batch:
            key = re.sub(r"\W+", " ", m.text.lower()).strip()
            if m.id not in seen and key not in seen:
                seen.update((m.id, key))
                merged.append(m)
    return merged[:16]


def advise_with_memory(store: MemoryStore, llm: GroqLLM, bank: str, p: dict,
                       ground: bool = True) -> tuple[dict[str, Any], list[Memory]]:
    # Only text a person typed is checked (the demo proposals are plans), alongside the recalls, so no extra wait.
    plan_check = _check_pool.submit(is_a_plan, llm, p["text"]) if p.get("id") in ("custom", "band") else None
    evidence = gather_evidence(store, bank, p)
    # Give the model each recalled decision's incident history up front: an on-time launch that
    # caused an incident looks like a success if the model only sees the slip ratio.
    recalled_ids = list(dict.fromkeys(d for m in evidence for d in _ids_of(m)))[:8]
    incidents = incident_history(store, bank, recalled_ids, evidence) if recalled_ids else {}
    incident_text = ("\n\nINCIDENT HISTORY (these shipped but caused problems; they are not successes):\n" +
                     "\n".join(f"- {d}: {t}" for d, t in incidents.items())) if incidents else ""
    question = (f"Should we approve this proposal? Forecast the realistic duration and risk using our history.\n{brief(p)}")
    structured, via = None, "reflect"
    try:
        if not config.USE_REFLECT:
            raise LLMError("reflect is off (USE_REFLECT=0)")
        res = store.reflect(bank, question, context=ON_SYSTEM, schema=FORECAST_SCHEMA)
        structured = res.get("structured")
        if isinstance(structured, str):
            from .llm import extract_json
            structured = extract_json(structured)
    except Exception:
        structured = None
    if not isinstance(structured, dict) or "expected_weeks" not in structured:
        # Fallback: ask the LLM directly over the recalled memories. Memory is still the only source of history.
        via = "recall+llm"
        evidence_text = "\n".join(f"- ({m.date}) {m.text}" for m in evidence) or "(no relevant memories)"
        structured = llm.json(ON_SYSTEM, f"{brief(p)}\n\nMEMORIES:\n{evidence_text}{incident_text}", temperature=0)
    forecast = normalize(structured, p)
    forecast["via"] = via
    if ground:  # a rewritten plan changed the conditions, so the old history checks no longer apply
        if not apply_reference_class(store, bank, p, forecast, evidence):
            apply_slip_ratios(store, bank, p, forecast, evidence)
        apply_incident_history(store, bank, forecast, evidence, known=incidents)
        apply_memory_facts(store, bank, forecast, p)
        apply_team_notes(store, llm, bank, p, forecast, evidence)
    if plan_check is not None:
        try:
            if plan_check.result(timeout=20) is False:
                forecast["not_a_plan"] = True
        except Exception:
            pass
    if forecast.get("not_a_plan"):  # a judge testing the board with nonsense sees why there is still a number
        forecast["headline"] = (f"This does not read like an engineering plan, so the numbers below come only from the "
                                f"type ({p['kind']}) and the {p['predicted_weeks']:g}-week estimate you chose.")
        forecast["risk_phrases"] = []
    # Make sure every cited ID appears in the evidence list shown to the user.
    cited = {x["decision_id"] for x in forecast["precedents"]}
    forecast["cited_ids"] = sorted(cited)
    return forecast, evidence




def _ids_of(m: Memory) -> list[str]:
    ids = list(m.decision_ids) or [t.split(":", 1)[1] for t in m.tags if t.startswith("decision:")]
    return ids or _DID.findall(m.text) or _DID.findall(m.document_id or "")


# Words Hindsight keeps from an outcome that went wrong without slipping. "Assumptions that failed" is not
# on the list: slipped projects have those too, and the slip-ratio check covers them.
_INCIDENT = re.compile(r"\bINC-\d+|incident|outage|roll(?:ed)?[ -]?back|\bpartial\b|double-applied|under-applied|\bbroke\b", re.I)


def _fact(text: str) -> str:
    """The fact itself, without Hindsight's ' | When: ... | Involving: ...' metadata."""
    return re.sub(r"\s*\|.*$", "", text, flags=re.S)


def _incident_rank(text: str) -> int:
    """How specific an incident memory is: 3 names an incident ID, 2 says what broke,
    1 only says 'partial', 0 no incident. Judged on the fact, not on its metadata."""
    fact = _fact(text)
    # "Zero SSO incidents", "no incidents", "without an outage" report a success.
    fact = re.sub(r"\b(?:zero|no|without|never)\s+(?:[\w-]+\s+){0,3}(?:incidents?|outages?|rollbacks?)\b", "", fact, flags=re.I)
    if not _INCIDENT.search(fact):
        return 0
    if re.search(r"\bINC-\d+", fact):
        return 3
    if re.search(r"incident|outage|roll(?:ed)?[ -]?back|double-applied|under-applied|\bbroke\b", fact, re.I):
        return 2
    return 1


def incident_history(store: MemoryStore, bank: str, ids: list[str], evidence: list[Memory]) -> dict[str, str]:
    """For each decision ID, the most specific remembered incident, from Hindsight memories only."""
    best: dict[str, tuple[int, str]] = {}

    def consider(m: Memory, only: str | None = None) -> None:
        rank = _incident_rank(m.text)
        for did in _ids_of(m):
            if did in ids and (only is None or did == only) and rank > best.get(did, (0, ""))[0]:
                best[did] = (rank, m.text)

    for m in evidence:
        consider(m)
    for did in ids:
        if best.get(did, (0, ""))[0] == 3:
            continue
        try:
            for m in store.recall(bank, f"Outcome of {did}: what went wrong, incident, rollback, merchants affected",
                                  limit=12, tags=[f"decision:{did}"]):
                consider(m, only=did)
        except Exception:
            continue
    return {did: _fact(t)[:200] for did, (rank, t) in best.items() if rank}


def apply_incident_history(store: MemoryStore, bank: str, forecast: dict, evidence: list[Memory],
                           known: dict[str, str] | None = None) -> None:
    """On-time is not the same as safe. Checks the similar precedents the model cited and every
    decision in the reference class. A precedent that caused an incident cannot support a plain 'go'."""
    cited = [x["decision_id"] for x in forecast["precedents"] if x.get("relation") != "contrast"][:6]
    rc = forecast.get("reference_class") or {}
    in_class = [d["id"] for d in rc.get("decisions", [])]
    ids = cited + [d for d in in_class if d not in cited]
    known = known or {}
    found = {d: known[d] for d in ids if d in known}
    missing = [d for d in ids if d not in known]
    if missing:
        found.update(incident_history(store, bank, missing, evidence))
    found = {d: found[d] for d in ids if d in found}
    if rc:
        rc["incidents"] = [d for d in in_class if d in found]
    if not found:
        return
    forecast["incident_basis"] = found
    names = ", ".join(found)
    change = (f"{names} shipped and caused incidents. Pick a ship date with room for fixes, "
              "outside the holiday freeze and the last weeks of a quarter.")
    # Most of the class caused incidents: a warning the plan has to answer, whatever the verdict.
    class_risk = bool(in_class) and 2 * len(rc["incidents"]) >= len(in_class)
    # Say "landed on time" only when the class ratios show it (slip ratio 1.15 or less).
    on_time_ids = {d["id"] for d in (rc or {}).get("decisions", []) if d.get("ratio") is not None and d["ratio"] <= 1.15}
    forecast["incidents_on_time"] = all(d in on_time_ids for d in found)
    if forecast["verdict"] == "go":
        forecast["verdict"] = "go_with_changes"
        forecast["verdict_from_history"] = True
        forecast["headline"] = (f"Not a plain go: {names} also landed on time, and still caused incidents."
                                if forecast["incidents_on_time"]
                                else f"Not a plain go: {names} slipped and caused incidents after they shipped.")
        forecast["required_changes"] = [change] + forecast["required_changes"]
    elif class_risk and forecast["verdict"] == "go_with_changes":
        forecast["required_changes"] = [change] + forecast["required_changes"]


_COND_WORDS = {"named_owner": ("one named owner", "no single named owner"),
               "spike": ("a spike first", "no spike"),
               "key_person_risk": ("key-person risk", "no key-person risk")}


def _kind_word(kind: str | None) -> str:
    return {"buy": "Purchase", "process": "Process change"}.get(kind, str(kind or "decision").capitalize())


def apply_memory_facts(store: MemoryStore, bank: str, forecast: dict, p: dict | None = None) -> None:
    """The model's summary of a precedent can be wrong ("landed on time" for a decision that slipped 2x).
    Each cited precedent is described again from what Hindsight holds: its conditions, slip ratio and
    incidents, and how it compares with this proposal."""
    try:
        profiles = {x["id"]: x for x in all_profiles(store, bank)}
    except Exception:
        return
    hurt = forecast.get("incident_basis") or {}
    in_class = {d["id"] for d in (forecast.get("reference_class") or {}).get("decisions", [])}
    cond = forecast.get("conditions_read") or (parse_conditions([p.get("text", "")]) if p else {})
    kind = (p or {}).get("kind")
    for row in forecast.get("precedents", []):
        x = profiles.get(row["decision_id"])
        if not x:
            continue
        parts = [{True: "one named owner", False: "no single named owner"}.get(x["named_owner"]),
                 {True: "a spike first", False: "no spike"}.get(x["spike"]),
                 {True: "key-person risk", False: None}.get(x["key_person_risk"])]
        result = "on time" if x["ratio"] <= 1.15 else "slipped"
        conds = ", ".join(q for q in parts if q)
        text = f"{_kind_word(x.get('kind'))}{' with ' + conds if conds else ''}. Took {x['ratio']}x its estimate ({result})."
        if row["decision_id"] in hurt:
            text += " Caused an incident."
        row.setdefault("model_said", row.get("what_happened", ""))
        row["what_happened"] = text
        if row["decision_id"] in in_class:
            row["relation"], row["why_it_matters"] = "similar", "In the reference class."
        elif kind and x.get("kind") != kind:
            row["relation"] = "contrast"
            row["why_it_matters"] = f"Different kind of work ({_kind_word(x.get('kind')).lower()}), shown to compare."
        else:
            diff = [_COND_WORDS[c][0 if x[c] else 1] for c in CONDITIONS
                    if cond.get(c) is not None and x.get(c) is not None and x[c] != cond[c]]
            row["relation"] = "contrast" if diff else "similar"
            row["why_it_matters"] = (f"Same kind of work, but it had {', '.join(diff)}." if diff
                                     else "Same kind of work and conditions.")


NOTES_SYSTEM = (
    "You read notes the team recorded recently and say whether one takes away a person this project depends on "
    "(its owner, or the only engineer who knows the system). Do not compute any weeks: report only the dates. "
    "Return JSON: {\"affects_project\": true or false, \"person\": name, \"away_from\": \"YYYY-MM-DD\", "
    "\"away_to\": \"YYYY-MM-DD\" (the last day away), \"backup_named\": true if the proposal names a backup for "
    "that person, \"reason\": one plain sentence that names the person and the dates}. "
    "Notes that do not touch this project's people add nothing: affects_project false."
)


def absence_weeks(start: str, end: str, away_from: str, away_to: str) -> float | None:
    """Weeks an absence overlaps the project: days from max(start, away_from) to min(end, day after away_to),
    divided by 7. The last day away counts as a day off. None if a date cannot be read."""
    from datetime import date, timedelta
    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        a, b = date.fromisoformat(away_from), date.fromisoformat(away_to) + timedelta(days=1)
    except (TypeError, ValueError):
        return None
    return max(0, (min(e, b) - max(s, a)).days) / 7


def reconsider_with_notes(store: MemoryStore, llm: GroqLLM, bank: str, p: dict,
                          shown: dict) -> tuple[dict[str, Any], list[Memory]]:
    """After a fact is taught: keep the forecast already on screen and apply only what the new
    notes change. Re-running the whole forecast would mix the note's effect with run-to-run noise."""
    base = dict(shown)
    old = base.pop("note_adjustment", None)
    if old and old.get("weeks"):  # start again from the forecast before any earlier note
        base["expected_weeks"] = round(base["expected_weeks"] - old["weeks"], 1)
        base["p_on_time"] = base.get("before_note", {}).get("p_on_time", base["p_on_time"])
    base.pop("before_note", None)
    evidence = gather_evidence(store, bank, p)
    before = {"expected_weeks": base["expected_weeks"], "p_on_time": base["p_on_time"]}
    apply_team_notes(store, llm, bank, p, base, evidence)
    if base.get("note_adjustment"):
        base["before_note"] = before
    return base, evidence


def apply_team_notes(store: MemoryStore, llm: GroqLLM, bank: str, p: dict, forecast: dict, evidence: list[Memory]) -> None:
    """Facts taught live are notes in Hindsight (document IDs start with 'note-'). When one is
    recalled for this proposal, ask the model how much it moves the forecast."""
    notes = {m.text: m for m in evidence if (m.document_id or "").startswith("note-")}
    try:
        # No taught note in memory: skip the recall (7 s live) instead of searching for one.
        if not notes and not any(d["id"].startswith("note-") for d in store.documents(bank)):
            return
    except Exception:
        pass
    try:
        for m in store.recall(bank, f"Team note: leave, absence, availability, freeze. {p['text'][:300]}", limit=8):
            if (m.document_id or "").startswith("note-"):
                notes.setdefault(m.text, m)
    except Exception:
        pass
    if not notes:
        return
    text = "\n".join(f"- ({m.date}) " + re.sub(r"\s*\|.*$", "", m.text) for m in notes.values())
    working: dict[str, Any] = {}
    try:
        end = _add_weeks(p["date"], forecast["expected_weeks"])
        raw = llm.json(NOTES_SYSTEM, f"{brief(p)}\nThe project runs from {p['date']} to {end} "
                                     f"({forecast['expected_weeks']} weeks, {forecast['p_on_time']}% on time).\n"
                                     f"NOTES:\n{text}", temperature=0)
        if raw.get("affects_project") is False:
            extra = 0.0
        else:
            # The model reads the dates; the overlap is arithmetic, so the same note always adds the same weeks.
            # Only one person is away, so no backup stops that work: add the overlap. With a backup, a quarter of it.
            overlap = absence_weeks(p["date"], end, raw.get("away_from"), raw.get("away_to"))
            if overlap is not None:  # the working, so the screen can show where the weeks come from
                working = {"away_from": raw["away_from"], "away_to": raw["away_to"], "project_start": p["date"],
                           "project_end": end, "overlap_days": round(overlap * 7), "backup_named": bool(raw.get("backup_named"))}
            if overlap is None:
                overlap = float(raw.get("extra_weeks") or 0)  # no readable dates: the model's own estimate
            extra = max(0.0, min(overlap / 4 if raw.get("backup_named") else overlap, 26.0))
    except (LLMError, TypeError, ValueError):
        return
    forecast["note_adjustment"] = {"weeks": round(extra, 1), "reason": str(raw.get("reason", "")).strip(),
                                   "notes": [re.sub(r"\s*\|.*$", "", t) for t in notes], **working}
    if extra > 0:
        before = forecast["expected_weeks"]
        forecast["expected_weeks"] = round(before + extra, 1)
        # The same plan now needs more weeks, so its chance shrinks in proportion:
        # p after = p before × weeks before ÷ weeks after. A formula, not the model's guess,
        # so the change on screen is exactly what the note caused.
        forecast["p_on_time"] = round(forecast["p_on_time"] * before / forecast["expected_weeks"], 1)


# ---- Reference class: forecast from the past decisions that share this one's conditions ------
#
# Reference-class forecasting: instead of judging a plan on its own story, look at what happened
# to past projects under the same conditions. Hindsight holds every past decision; the board
# reads three conditions from each one's memories (a named owner, a spike or trial first, a
# key-person risk) plus its kind (build, buy, migration, launch), and keeps those that match.

def _norm(text: str) -> str:
    return re.sub(r"[\u2010-\u2015\u2212]", "-", text).lower()  # Hindsight writes key‑person with U+2011


_NO_OWNER = re.compile(r"no (?:single |named |one )?owner|without (?:a |an )?(?:named )?owner|owner:? none|named owner: no"
                       r"|jointly|\bno dri\b|team (?:owns it|will take it on|will own it|takes it on)|team owns the")
_OWNER = re.compile(r"\bowner:? (?!none)[a-z]+ [a-z]+|[a-z]+ [a-z]+, owner\b|owned by [a-z]+ [a-z]+|as (?:the )?owner|[a-z]+ [a-z]+ owns (?:it|the)"
                    r"|named owner: (?!none|no\b)[a-z]+|\bowner (?:is )?[a-z]+ [a-z]+")
# "Owner: Dmitri Volkov" names one person. It outranks a team-level phrase in the same text,
# such as "The Platform team will take it on".
_EXPLICIT_OWNER = re.compile(r"\bowner: (?!none|no\b)[a-z]+ [a-z]+"
                             r"|\b(?!the\b|who\b)[a-z]+ (?!who\b)[a-z]+ is the (?:named |single |sole )?owner\b(?!\?)")
_NO_SPIKE = re.compile(r"no spike|no trial|without (?:a )?(?:spike|trial)|skip(?:s|ped|ping)? (?:a |the )?spike"
                       r"|spike(?: or trial)?(?: before committing| first)?: no|no (?:spike|trial)/")
_SPIKE = re.compile(r"spike|\btrial\b|pilot")
_NO_KPR = re.compile(r"no key-person risk|key-person risk(?: noted)?: no|key-person risk (?:was )?not noted"
                     r"|no (?:spike/trial|spike|trial|spike or trial) (?:or|and|nor) (?:a )?key-person risk|without key-person risk"
                     r"|key-person risk is low")
_KPR = re.compile(r"key-person risk|only (?:engineer|person|one) who|single point of failure|has given notice|is leaving|left the company")


def parse_conditions(texts: list[str]) -> dict[str, bool | None]:
    """Read owner, spike and key-person risk from memory or proposal text. None when not stated."""
    t = " ".join(_norm(x) for x in texts)
    if _EXPLICIT_OWNER.search(t):
        owner = True
    else:
        owner = False if _NO_OWNER.search(t) else (True if _OWNER.search(t) else None)
    spike = False if _NO_SPIKE.search(t) else (True if _SPIKE.search(t) else None)
    kpr = False if _NO_KPR.search(t) else (True if _KPR.search(t) else None)
    return {"named_owner": owner, "spike": spike, "key_person_risk": kpr}


_PROFILES: dict[tuple[str, str], dict] = {}


def decision_profile(store: MemoryStore, bank: str, did: str, kind: str | None) -> dict | None:
    """One past decision as Hindsight remembers it: its conditions and its slip ratio."""
    if (bank, did) in _PROFILES:
        return _PROFILES[(bank, did)]
    try:
        mems = store.recall(bank, f"Decision {did}: named owner, spike or trial before committing, key-person risk, "
                                  f"estimated weeks, took weeks, slip ratio", limit=15, tags=[f"decision:{did}"])
    except Exception:
        return None
    ratio = next((r for d, r in map(_ratio_of, mems) if r), None)
    plan = [m.text for m in mems if not (m.document_id or "").endswith("-outcome")] or [m.text for m in mems]
    cond = parse_conditions([_fact(x) for x in plan])
    # Hindsight drops a "no" it finds uninformative. If no plan memory mentions a spike or a
    # key-person risk at all, there was none.
    for c in ("spike", "key_person_risk"):
        if cond[c] is None:
            cond[c] = False
    if ratio is None:
        ratio = next((1.0 for m in mems if re.search(r"\bas estimated\b|(?<!not )\bon[- ]time\b", _fact(m.text), re.I)), None)
    if ratio is None:
        return None
    prof = {"id": did, "kind": kind, "ratio": ratio, **cond}
    _PROFILES[(bank, did)] = prof
    return prof


CONDITIONS = ("named_owner", "spike", "key_person_risk")


def all_profiles(store: MemoryStore, bank: str, exclude: str | None = None) -> list[dict]:
    """Every past decision with a remembered outcome, as Hindsight remembers it."""
    kinds, tags = {}, {}
    for d in store.documents(bank):
        tags[d["id"]] = dict(t.split(":", 1) for t in d["tags"] if ":" in t)
        if d["id"].endswith("-outcome"):
            did = d["id"][: -len("-outcome")]
            kinds[did] = tags[d["id"]].get("kind")
    kinds.pop(exclude, None)
    exact = {did: p for did, kind in kinds.items() if (p := profile_from_tags(did, kind, tags))}
    with ThreadPoolExecutor(max_workers=6) as pool:
        # Banks loaded before the tags existed: read the conditions from the recalled text instead.
        found = list(pool.map(lambda kv: decision_profile(store, bank, kv[0], kv[1]),
                              [kv for kv in kinds.items() if kv[0] not in exact]))
    return sorted((x for x in [*exact.values(), *found] if x and x.get("ratio")), key=lambda x: x["id"])


def profile_from_tags(did: str, kind: str | None, tags: dict[str, dict[str, str]]) -> dict | None:
    """A past decision from the exact tags stored with it in Hindsight, or None if it has none."""
    plan, out = tags.get(f"{did}-proposal", {}), tags.get(f"{did}-outcome", {})
    if not all(c in plan for c in CONDITIONS) or "slip" not in out:
        return None
    try:
        ratio = float(out["slip"])
    except ValueError:
        return None
    return {"id": did, "kind": kind, "ratio": ratio, **{c: plan[c] == "yes" for c in CONDITIONS}}


def reference_class(store: MemoryStore, bank: str, p: dict, cond: dict) -> tuple[list[dict], list[str]]:
    """Past decisions in memory that match this proposal. Starts with the same kind and every
    known condition; drops conditions (key-person risk first) until at least 2 decisions remain."""
    try:
        profiles = all_profiles(store, bank, exclude=p.get("id"))
    except Exception:
        return [], []
    known = [c for c in CONDITIONS if cond.get(c) is not None]
    # The kind of work (build, buy, migration, launch) predicts slip best, so it stays in the class
    # longest: same kind with every known condition, then with fewer conditions, then the kind alone.
    # Only then are other kinds with the same conditions allowed.
    tiers = [(list(sub), True) for r in range(len(known), -1, -1) for sub in combinations(known, r)]
    tiers += [(known, False), ([c for c in known if c != "key_person_risk"], False)]
    for used, same_kind in tiers:
        if not used and not same_kind:
            continue
        match = [x for x in profiles
                 if all(x.get(c) == cond[c] for c in used) and (not same_kind or x["kind"] == p.get("kind"))]
        if len(match) >= 2:
            return sorted(match, key=lambda x: x["id"]), used + (["kind"] if same_kind else [])
    return [], []


def apply_reference_class(store: MemoryStore, bank: str, p: dict, forecast: dict, evidence: list[Memory]) -> bool:
    """expected weeks = estimate × median slip ratio of the matching past decisions;
    on-time chance = (k + 1) ÷ (n + 2) with k of n matches within 115% of their estimate."""
    cond = parse_conditions([p.get("text", "")])
    for c, v in (forecast.pop("proposal_conditions", None) or {}).items():
        if c in cond and cond[c] is None and isinstance(v, bool):
            cond[c] = v  # the model read the proposal; fill in what the text patterns missed
    forecast["conditions_read"] = cond
    match, used = reference_class(store, bank, p, cond)
    if not match:
        return False
    vals = sorted(x["ratio"] for x in match)
    mid = len(vals) // 2
    median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    k, n = sum(1 for r in vals if r <= 1.15), len(vals)
    forecast["reference_class"] = {
        "conditions": {c: cond[c] for c in CONDITIONS if c in used}, "kind": p.get("kind") if "kind" in used else None,
        "decisions": [{"id": x["id"], "ratio": x["ratio"]} for x in match], "median": round(median, 2),
        "on_time": k, "n": n, "model_weeks": forecast["expected_weeks"], "model_p_on_time": forecast["p_on_time"],
    }
    forecast["expected_weeks"] = round(p["predicted_weeks"] * median, 1)
    forecast["p_on_time"] = round(100 * (k + 1) / (n + 2), 1)
    return True


def _ratio_of(m: Memory) -> tuple[str | None, float | None]:
    """Read a slip ratio (actual weeks / estimated weeks) and the decision it belongs to from one memory."""
    text = _fact(m.text)
    hit = _RATIO.search(text)
    if hit:
        ratio = float(hit.group(1) or hit.group(2))
    else:
        both = _EST_TOOK.search(text)
        if not both or float(both.group(1)) <= 0:
            return None, None
        ratio = round(float(both.group(2)) / float(both.group(1)), 1)
    ids = _ids_of(m)
    return (ids[0] if ids else None), ratio


def apply_slip_ratios(store: MemoryStore, bank: str, p: dict, forecast: dict, evidence: list[Memory]) -> None:
    """Models tend to copy the team's estimate. Ground the duration in the remembered slip ratios.

    expected = team estimate x median slip ratio of the cited precedents.
    The ratios come only from Hindsight memories, so the replay never sees the future.
    """
    # Contrast cases (the opposite choice) show what to do instead; they do not predict this plan.
    cited = [x["decision_id"] for x in forecast["precedents"] if x.get("relation") != "contrast"][:5]
    ratios: dict[str, float] = {}
    for m in evidence:
        did, r = _ratio_of(m)
        if did in cited and r:
            ratios.setdefault(did, r)
    for did in cited:
        if did in ratios:
            continue
        try:
            for m in store.recall(bank, f"Outcome of {did}: estimated, took, slip ratio", limit=6,
                                  tags=[f"decision:{did}"]):
                got, r = _ratio_of(m)
                if got == did and r:
                    ratios[did] = r
                    break
        except Exception:
            continue
    if not ratios:
        return
    vals = sorted(ratios.values())
    mid = len(vals) // 2
    median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    grounded = round(p["predicted_weeks"] * median, 1)
    # On-time chance from the same precedents: k of n landed within 115% of their estimate.
    # Laplace's rule of succession, (k + 1) / (n + 2), keeps a small sample away from 0% and 100%.
    k, n = sum(1 for r in vals if r <= 1.15), len(vals)
    p_hist = round(100 * (k + 1) / (n + 2), 1)
    forecast["slip_basis"] = {"ratios": ratios, "median": round(median, 2), "grounded_weeks": grounded,
                              "on_time": k, "n": n, "p_history": p_hist}
    if n >= 2 and forecast.get("p_on_time", 0) > p_hist:
        forecast["model_p_on_time"] = forecast["p_on_time"]
        forecast["p_on_time"] = p_hist
    # Only step in when the model anchored on the plan while its own precedents say otherwise.
    anchored = forecast["expected_weeks"] <= p["predicted_weeks"] * 1.05
    if anchored and median >= 1.3:
        forecast["model_weeks"] = forecast["expected_weeks"]
        forecast["expected_weeks"] = grounded


def on_time(actual_weeks: float, predicted_weeks: float) -> bool:
    return actual_weeks <= predicted_weeks * 1.15


# ---- Pre-mortem: the post-mortem of a project that has not started yet ---------------------

def _add_weeks(iso: str, weeks: float) -> str:
    from datetime import date, timedelta
    try:
        return (date.fromisoformat(iso) + timedelta(weeks=weeks)).isoformat()
    except ValueError:
        return iso


PREMORTEM_SYSTEM = (
    "You write internal post-mortems for Halcyon Pay. Write the post-mortem of the proposed project as if it already "
    "happened and went the way our history says it will. Use ONLY failure modes that past decisions in memory show. "
    "Cite decision IDs in brackets like [D-020]. Plain language, no marketing words, under 230 words. "
    "Sections: Summary (2 sentences), Timeline (3-4 dated bullets), Root causes (cited), What we should have done. "
    "Durations are in weeks. Write a slip as a multiple of the estimate, like 2.25x, never in months. "
    "Use the FACTS FROM MEMORY exactly as given."
)


def premortem(store: MemoryStore, llm: GroqLLM, bank: str, p: dict, forecast: dict) -> dict[str, Any]:
    dated = _add_weeks(p["date"], forecast.get("expected_weeks", p["predicted_weeks"]))
    question = (f"Write the post-mortem, dated {dated}, for this project. The team planned {p['predicted_weeks']} weeks; "
                f"our forecast is {forecast.get('expected_weeks')} weeks.\n{brief(p)}")
    rc = forecast.get("reference_class")
    facts = []
    if rc:
        facts.append("Matching past decisions: " + ", ".join(f"{d['id']} took {d['ratio']}x its estimate" for d in rc["decisions"])
                     + f". Median slip {rc['median']}x.")
    for did, t in (forecast.get("incident_basis") or {}).items():
        facts.append(f"{did} incident: {t}")
    if facts:
        question += "\nFACTS FROM MEMORY:\n" + "\n".join(f"- {f}" for f in facts)
    text = ""
    try:
        if not config.USE_REFLECT:
            raise LLMError("reflect is off (USE_REFLECT=0)")
        text = store.reflect(bank, question, context=PREMORTEM_SYSTEM, schema=None).get("text") or ""
    except Exception:
        text = ""
    if len(text) < 80:
        evidence = gather_evidence(store, bank, p)
        mem = "\n".join(f"- ({m.date}) {m.text}" for m in evidence)
        text = llm.chat(PREMORTEM_SYSTEM, f"{question}\n\nMEMORIES:\n{mem}", temperature=0)
    import re as _re
    text = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S).strip()
    return {"dated": dated, "text": text}


# ---- Rewrite into a go: change the plan the way history says works ------------------------

IMPROVE_SYSTEM = (
    "You rewrite engineering proposals so they follow the conditions that made past decisions land on time. "
    "Keep the same goal and scope. Apply the required changes concretely: name one owner (a real person from the text "
    "or the company), add a spike or trial, choose buy over build when a vendor exists, move launches out of the last "
    "three weeks of a quarter and the holiday freeze, and add a backup for any single key person. "
    "HISTORY BY KIND OF WORK shows how each kind went here: when the proposal names an alternative of a kind that "
    "landed on time far more often (for example a vendor instead of a build), switch to it and cite those counts in "
    "the change. Keep the kind when the history does not favour another one. "
    "Use only people from the PEOPLE list. Never invent a name or a vendor the proposal does not mention. "
    "Keep the current owner when there is one. When there is none, the owner must work on the proposal's team. "
    "A backup for an engineer must be an engineer or engineering lead, never a PM or a VP. "
    "Dates: every date you write must come after TODAY, and a ship date must leave room for the whole estimate. "
    "The holiday freeze runs from mid-December to early January. Write dates as YYYY-MM-DD. "
    "Return JSON: {\"text\": new proposal text in the same style, \"predicted_weeks\": new honest estimate, "
    "\"changes\": list of short sentences describing each change, "
    "\"kind\": one of build, buy, migration, launch, hiring, process: the kind of work after your rewrite}."
)


def history_by_kind(store: MemoryStore, bank: str) -> str:
    """How each kind of work went, counted in code from the exact tags in memory: the rewrite can only choose
    buy over build (or keep a build) with the record in front of it, not from a fixed rule."""
    try:
        profiles = all_profiles(store, bank)
    except Exception:
        return ""
    by: dict[str, list[float]] = {}
    for x in profiles:
        if x.get("kind"):
            by.setdefault(x["kind"], []).append(x["ratio"])
    rows = []
    for kind, vals in sorted(by.items(), key=lambda kv: -len(kv[1])):
        vals.sort()
        k = sum(1 for r in vals if r <= 1.15)
        rows.append(f"{kind}: {len(vals)} past decisions, {k} landed on time, slip {vals[0]:g}x to {vals[-1]:g}x")
    return "; ".join(rows)


def improve(store: MemoryStore, llm: GroqLLM, bank: str, p: dict, forecast: dict) -> dict[str, Any]:
    req = "; ".join(forecast.get("required_changes") or []) or "follow what history says works"
    from .seed_data import PEOPLE
    people = "; ".join(f"{n} ({r})" for n, r in PEOPLE.items() if "left" not in r)
    record = history_by_kind(store, bank)
    ask = (f"TODAY: {p['date']}\n{brief(p)}\nRequired changes from the board: {req}\nPEOPLE: {people}"
           + (f"\nHISTORY BY KIND OF WORK (counted from memory): {record}" if record else ""))
    raw = llm.json(IMPROVE_SYSTEM, ask, temperature=0)
    # A rewrite that ships before today, or before the work can be done, is useless on stage.
    # Check the dates and ask once more.
    def bad_dates(r: dict) -> str:
        dates = sorted(set(re.findall(r"\b20\d\d-\d\d-\d\d\b", f"{r.get('text', '')} {r.get('changes', '')}")))
        try:
            weeks = float(r.get("predicted_weeks") or p["predicted_weeks"])
        except (TypeError, ValueError):
            weeks = float(p["predicted_weeks"])
        earliest = _add_weeks(p["date"], weeks)
        past = [d for d in dates if d < p["date"]]
        if past:
            return (f"Your last rewrite used {', '.join(past)}, which is before TODAY ({p['date']}). "
                    f"The earliest realistic ship date is {earliest}. Rewrite it.")
        if dates and dates[-1] < earliest:
            return (f"Your last rewrite ships on {dates[-1]}, but {weeks:g} "
                    f"weeks from TODAY ({p['date']}) is {earliest}. Pick a ship date on or after {earliest}, "
                    "outside the holiday freeze. Rewrite it.")
        return ""
    problem = bad_dates(raw)
    if problem:
        raw = llm.json(IMPROVE_SYSTEM, f"{ask}\n\n{problem}", temperature=0)
    new_p = dict(p)
    new_p["id"] = f"{p.get('id', 'custom')}-v2"
    # The model sometimes copies the brief's header lines ("Proposal P-A: ...", "Team: ... Type: ...") into its text.
    new_p["text"] = re.sub(r"^(?:\s*(?:Proposal [\w-]+:|Team:)[^\n]*\n)+", "", str(raw.get("text") or p["text"])).strip() or p["text"]
    try:
        new_p["predicted_weeks"] = float(raw.get("predicted_weeks") or p["predicted_weeks"])
    except (TypeError, ValueError):
        pass
    if str(raw.get("kind") or "").lower() in {"build", "buy", "migration", "launch", "hiring", "process"}:
        new_p["kind"] = str(raw["kind"]).lower()  # "buy over build" changes which past decisions it resembles
    # The rewrite gets the same checks as the original, so the two numbers can be compared.
    new_forecast, evidence = advise_with_memory(store, llm, bank, new_p)
    changes = [str(c) for c in raw.get("changes") or []]
    return {"proposal": new_p, "with_memory": new_forecast, "changes": changes, "evidence": [m.to_dict() for m in evidence]}


# ---- Failure patterns without reflect (Groq free plan) --------------------------------------

def patterns_from_recall(store: MemoryStore, llm: GroqLLM | None, bank: str) -> str:
    """Failure patterns computed from memory. Every past decision's conditions, slip ratio and
    incidents come from Hindsight recall; the board groups them and counts. No model writes the
    numbers, so each one traces back to the decisions listed next to it.
    (Hindsight mental models need its reflect agent, which is over the free plan's request size.)"""
    profiles = all_profiles(store, bank)
    if not profiles:
        raise LLMError("no outcomes in memory yet")
    incidents = incident_history(store, bank, [x["id"] for x in profiles], [])
    kinds = {"build": "Builds", "buy": "Purchases", "migration": "Migrations", "launch": "Launches",
             "hiring": "Hiring", "process": "Process changes"}
    groups = [(kinds[k], [x for x in profiles if x["kind"] == k]) for k in kinds]
    groups += [
        ("No single named owner, no spike", [x for x in profiles if x["named_owner"] is False and x["spike"] is False]),
        ("Key-person risk, no spike", [x for x in profiles if x["key_person_risk"] and x["spike"] is False]),
        ("One named owner and a spike first",
         [x for x in profiles if x["named_owner"] and x["spike"] and x["key_person_risk"] is False]),
    ]
    lines, steady = [], []
    for name, g in groups:
        if len(g) < 2:
            continue
        r = sorted(x["ratio"] for x in g)
        mid = len(r) // 2
        med = r[mid] if len(r) % 2 else (r[mid - 1] + r[mid]) / 2
        k = sum(1 for v in r if v <= 1.15)
        hurt = [x["id"] for x in g if x["id"] in incidents]
        line = f"**{name}** ({len(g)} decisions): median slip {med:.2f}x, {k} of {len(g)} on time"
        if 2 * len(hurt) >= len(g):
            line += f", but {len(hurt)} of {len(g)} caused incidents ({', '.join(hurt)})"
        lines.append((med, f"- {line}. [{', '.join(x['id'] for x in g)}]"))
        if med <= 1.15 and 2 * len(hurt) < len(g):
            steady.append(name.lower())
    lines.sort(key=lambda t: -t[0])
    out = [t[1] for t in lines]
    if steady:
        out.append(f"- **What landed on time:** {'; '.join(steady)}.")
    out.append("- *Slip ratio = actual weeks ÷ estimated weeks. On time = within 115% of the estimate. "
               "Median = the middle value of the group.*")
    return "\n".join(out)

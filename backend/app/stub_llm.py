"""Deterministic stand-in LLM for offline development and tests. NOT used in the real demo."""
import re
from typing import Any


class StubLLM:
    models = ["stub"]

    def json(self, system: str, user: str, temperature: float = 0.2) -> dict[str, Any]:
        pred = re.search(r"Team estimate: (\d+(?:\.\d+)?) weeks", user)
        predicted = float(pred.group(1)) if pred else 8.0
        if "rewrite engineering proposals" in system:
            return {"text": "Move billing events to an event-driven architecture. Dmitri Volkov is the single named owner, "
                            "with Elena Ortiz as backup. A two-week spike on one billing stream comes first.",
                    "predicted_weeks": 10, "changes": ["Named one owner", "Added a two-week spike", "Added a backup engineer"]}
        if "MEMORIES" in user:
            ratios = [float(x) for x in re.findall(r"slip ratio (\d+\.\d)x", user)]
            ids = list(dict.fromkeys(re.findall(r"\bD-\d{3}\b", user)))[:3]
            mean = sum(ratios) / len(ratios) if ratios else 1.1
            return {"expected_weeks": round(predicted * mean, 1), "p_on_time": 85 if mean < 1.2 else 25,
                    "verdict": "go" if mean < 1.2 else "go_with_changes",
                    "headline": f"Precedent suggests a {mean:.1f}x slip.",
                    "precedents": [{"decision_id": i, "what_happened": "see memory", "why_it_matters": "similar conditions"} for i in ids],
                    "likely_failed_assumptions": [], "required_changes": ["Name one owner", "Run a spike"],
                    "risk_phrases": [{"phrase": "skipping a spike", "decision_id": "D-020", "why": "No spike preceded the 2.4x slip"},
                                     {"phrase": "invented phrase not in text", "decision_id": "D-001", "why": "x"}]}
        return {"expected_weeks": round(predicted * 1.1, 1), "p_on_time": 70, "verdict": "go_with_changes",
                "headline": "Generally sound; watch scope and complexity.", "precedents": [],
                "likely_failed_assumptions": ["Scope stays small"], "required_changes": ["Add buffer"]}

    def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        return ("Summary: The project slipped. [D-020]\nTimeline:\n- Week 1 kickoff\n- Week 9 dual-write bug\n"
                "Root causes: no owner [D-003], no spike [D-020].\nWhat we should have done: name one owner and run a spike.")

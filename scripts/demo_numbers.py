"""Print every model-produced number the demo script quotes, from the last real rehearsal.

Reads backend/data/demo_cache.json (saved by rehearse.py) and, if present, backend/data/replay_cache.json.
Run after `python scripts/rehearse.py --reset --replay`, then copy the numbers into
DEMO_AND_CONTENT.md wherever it says [MODEL: ...].

    python scripts/demo_numbers.py
"""
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "backend" / "data"
sys.path.insert(0, str(DATA.parent))
from app.seed_data import PROPOSALS  # noqa: E402

try:
    cache = json.loads((DATA / "demo_cache.json").read_text())
except FileNotFoundError:
    sys.exit("No backend/data/demo_cache.json yet. Run scripts/rehearse.py with real Groq and Hindsight first.")


def saved(kind, pid, t=0):
    hits = [(k, v) for k, v in cache.items() if k.startswith(f"{kind}:{pid}:") and k.endswith(f":t{t}")]
    return max(hits, key=lambda kv: kv[1]["saved_at"])[1]["payload"] if hits else None


def line(f):
    return (f"{f['expected_weeks']} weeks, {f['p_on_time']}% on time, verdict {f['verdict']}, "
            f"cites {', '.join(p['decision_id'] for p in f.get('precedents', [])) or 'nothing'}")


for p in PROPOSALS:
    adv = saved("advise", p["id"])
    print(f"\n== {p['id']} {p['title']} (team estimate {p['predicted_weeks']} weeks)")
    if not adv:
        print("   not rehearsed")
        continue
    off, on = adv["without_memory"], adv["with_memory"]
    print(f"   Without memory: {line(off)}\n                   \"{off['headline']}\"")
    print(f"   With memory:    {line(on)}\n                   \"{on['headline']}\"")
    rc = on.get("reference_class")
    if rc:
        ds = ", ".join(f"{d['id']} {d['ratio']}x" for d in rc["decisions"])
        print(f"   Reference class: {rc['conditions']} kind={rc['kind']}: {ds}")
        print(f"                   median {rc['median']}x -> {p['predicted_weeks']} x {rc['median']} weeks; "
              f"on time {rc['on_time']} of {rc['n']}; model alone said {rc['model_weeks']} weeks, {rc['model_p_on_time']}%")
    if on.get("incident_basis"):
        print(f"   Incidents:      {on['incident_basis']} (verdict changed: {bool(on.get('verdict_from_history'))})")
    for r in on.get("risk_phrases") or []:
        print(f"   Underlined:     \"{r['phrase']}\" -> {r['decision_id']}")
    for c in on.get("required_changes") or []:
        print(f"   Change:         {c}")
    pm = saved("premortem", p["id"])
    if pm:
        print(f"   Pre-mortem dated {pm['dated']}. First line: {pm['text'].strip().splitlines()[0][:120]}")
    imp = saved("improve", p["id"])
    if imp:
        print(f"   Rewrite:        original {on['p_on_time']}% -> rewritten {imp['with_memory']['p_on_time']}% on time "
              f"({imp['proposal']['predicted_weeks']} weeks promised, {imp['with_memory']['expected_weeks']} expected)")
    rec = saved("reconsider", p["id"], t=1)
    if rec:
        rec = rec["with_memory"]
        n = rec.get("note_adjustment") or {}
        print(f"   Reconsider:     {on['expected_weeks']} -> {rec['expected_weeks']} weeks, {on['p_on_time']}% -> "
              f"{rec['p_on_time']}% on time (+{n.get('weeks')} weeks: {n.get('reason')})")


pat = [v for k, v in cache.items() if k.startswith("patterns:")]
if pat:
    print("\n== Failure patterns (first 600 characters)\n" + pat[-1]["payload"]["content"][:600])

try:
    events = json.loads((DATA / "replay_cache.json").read_text())
    s = next(e for e in events if e["type"] == "done")["summary"]
    print(f"\n== Learning curve over {s['n']} decisions (average miss in weeks, first vs last {s['window']})")
    for k, name in (("on", "With memory"), ("off", "No memory"), ("team", "Team estimate")):
        print(f"   {name:<14} {s['mae_first'][k]:>5} -> {s['mae_last'][k]}")
    print(f"   Brier (lower is better): with memory {s['brier_on']}, without {s['brier_off']}")
except (FileNotFoundError, StopIteration):
    print("\n== Learning curve: no saved replay. Run rehearse.py with --replay.")

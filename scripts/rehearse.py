"""Click through the whole demo against the running backend, so every answer is saved.

Saved answers are what the stage safety net serves if a live call fails. Run this the
night before and again at the venue, with real Hindsight and a real Groq key:

    python scripts/rehearse.py --reset --replay

--reset   delete the bank and load history again first (a clean start; the script also removes
          the note it teaches, so this is only needed if an earlier run was interrupted)
--replay  also run the full 28-decision live replay and save it (takes a few minutes)
--teach   the note to teach after the first proposal, as in the demo script
It ends with the pre-flight report. "READY" means every click on stage has a saved answer.
"""
import argparse
from pathlib import Path
import json
import sys
import time

import httpx

ap = argparse.ArgumentParser()
ap.add_argument("--api", default="http://localhost:8000")
ap.add_argument("--reset", action="store_true")
ap.add_argument("--replay", action="store_true")
ap.add_argument("--reuse", default="", help="comma list of proposal ids whose saved board answer is reused (saves Groq requests)")
ap.add_argument("--teach", default="Dmitri Volkov is on leave Jan 5 to Apr 1.")
a = ap.parse_args()
c = httpx.Client(base_url=a.api, timeout=900)  # free-plan Groq calls can wait minutes


def step(name, method, path, body=None):
    t = time.time()
    try:
        r = c.request(method, path, json=body)
        r.raise_for_status()
        out = r.json()
        src = out.get("source", "") if isinstance(out, dict) else ""
        flag = "  <- live call failed, served a saved answer" if src == "saved" else ""
        print(f"ok    {name:<34} {time.time() - t:5.1f}s {src}{flag}")
        return out
    except Exception as exc:  # noqa: BLE001
        detail = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        print(f"FAIL  {name:<34} {detail[:200]}")
        return None


health = step("health", "GET", "/api/health")
if not health:
    sys.exit(f"Backend not reachable at {a.api}. Start it first.")
if "stub" in str(health.get("llm")) or health.get("demo_mode") == "saved":
    print("NOTE  stub LLM or offline mode: nothing will be saved. Rehearse with real Groq and Hindsight.")
step("reset bank + load history" if a.reset else "load history", "POST", "/api/reset" if a.reset else "/api/seed")

proposals = c.get("/api/proposals").json()
first = first_advice = None
for p in proposals:
    adv = None
    if p["id"] in a.reuse.split(","):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app import demo_cache
        hit = demo_cache.lookup(demo_cache.key_for("advise", p))
        adv = hit and hit["payload"]
        print(f"{'ok' if adv else 'FAIL':<5} {p['id'] + ' ask the board':<34}  reused saved answer" if adv else "")
    adv = adv or step(f"{p['id']} ask the board", "POST", "/api/advise", p)
    if not adv:
        continue
    follow = {"proposal": adv["proposal"], "with_memory": adv["with_memory"]}
    step(f"{p['id']} pre-mortem", "POST", "/api/premortem", follow)
    step(f"{p['id']} rewrite", "POST", "/api/improve", follow)
    if first is None:
        first, first_advice = p, adv
step("failure patterns", "GET", "/api/patterns?refresh=true")

if first and a.teach:
    step("teach a note", "POST", "/api/teach", {"text": a.teach})
    if first_advice:
        step(f"{first['id']} reconsider after teaching", "POST", "/api/reconsider",
             {"proposal": first_advice["proposal"], "with_memory": first_advice["with_memory"]})
    step("forget the taught note", "POST", "/api/forget-notes")

if a.replay:
    t = time.time()
    n = 0
    with c.stream("GET", "/api/replay", timeout=None) as r:
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                if ev["type"] == "outcome":
                    n += 1
                    print(f"\r      replay {n}/28", end="", flush=True)
                if ev["type"] == "error":
                    print(f"\nFAIL  replay: {ev['message']}")
                if ev["type"] == "done":
                    print(f"\rok    {'full replay saved':<34} {time.time() - t:5.1f}s")

pf = c.get("/api/preflight").json()
print("\nPre-flight:", json.dumps(pf["checks"]))
print("READY: every stage click has a saved answer." if pf["ready"] else f"NOT READY. Missing: {', '.join(pf['missing']) or 'see checks'}")
print("The taught note was removed again, so the bank is clean for the stage demo.")

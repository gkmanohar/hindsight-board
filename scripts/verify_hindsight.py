"""Check every Hindsight call Hindsight Board makes, against your real server.

Run before the demo:  python scripts/verify_hindsight.py
Each line prints PASS or FAIL with the error, so you know exactly what to fix.
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import config  # noqa: E402
from app.agents import FORECAST_SCHEMA  # noqa: E402
from app.memory import HindsightStore, ensure_bank_safe, retain_outcome, retain_proposal  # noqa: E402
from app.seed_data import DECISIONS  # noqa: E402

bank = f"verify-{int(time.time())}"
s = HindsightStore()
ok = True


def check(name, fn):
    global ok
    t = time.time()
    try:
        out = fn()
        print(f"PASS {name} ({time.time() - t:.1f}s) {str(out)[:160]}")
        return out
    except Exception as exc:
        ok = False
        print(f"FAIL {name}: {exc.__class__.__name__}: {str(exc)[:300]}")


print(f"Hindsight at {config.HINDSIGHT_URL}, temp bank {bank}")
check("create_bank + directives", lambda: ensure_bank_safe(s, bank))
check("retain (proposal and outcome x3)", lambda: [f(s, bank, d) for d in DECISIONS[2:5] for f in (retain_proposal, retain_outcome)])
check("retain + recall from 4 threads (as /api/seed and /api/advise do)", lambda: [j.result() for j in [
    ThreadPoolExecutor(4).submit(f, s, bank, d) for d in DECISIONS[5:9] for f in (retain_proposal, retain_outcome)]
    + [ThreadPoolExecutor(2).submit(s.recall, bank, "vendor") for _ in range(2)]] and "ok")
check("recall", lambda: [m.text[:60] for m in s.recall(bank, "search migration with no owner")])
res = check("reflect with response_schema", lambda: s.reflect(bank, "Forecast a Platform migration with no owner, 8 weeks.",
                                                              context="Cite decision IDs.", schema=FORECAST_SCHEMA))
if res is not None and not isinstance(res.get("structured"), (dict, str)):
    print("NOTE structured output missing; the app will use its recall+LLM fallback. Check the reflect text:", (res.get("text") or "")[:200])
check("reflect free text", lambda: s.reflect(bank, "What went wrong with D-003?", context="", schema=None)["text"][:120])
check("mental model create + read", lambda: s.patterns(bank, refresh=True)[:200])
s.delete_bank(bank)
print("ALL PASS" if ok else "SOME CHECKS FAILED: fix these before the demo")
sys.exit(0 if ok else 1)

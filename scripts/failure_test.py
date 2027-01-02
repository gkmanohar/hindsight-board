"""Click the whole stage flow against a running backend and check every answer against the saved stage numbers.

    python scripts/failure_test.py http://localhost:8000

Run it three ways before a demo: everything working, Hindsight stopped, and Groq unavailable. Every line must say
PASS: the right numbers, within 45 seconds, live or from the saved answers. A rewrite's weeks depend on the new
estimate the model picks, so a rewrite is checked on its on-time chance, which code computes from memory.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

API = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
SAVED = json.loads((Path(__file__).resolve().parents[1] / "backend" / "data" / "demo_cache.json").read_text())
LIMIT = 45
client = httpx.Client(timeout=120)
fails = 0


def saved(prefix: str) -> dict:
    key = next(k for k in SAVED if k.startswith(prefix) and k.endswith(":t0" if "reconsider" not in prefix else ":t1"))
    return SAVED[key]["payload"]["with_memory"]


def check(name: str, r: httpx.Response, secs: float, expect: dict | None = None, fields=("expected_weeks", "p_on_time")):
    global fails
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    got = body.get("with_memory") or {}
    ok = r.status_code == 200 and secs < LIMIT
    if expect is not None:
        ok = ok and all(got.get(f) == expect.get(f) for f in fields)
    fails += not ok
    shown = ", ".join(f"{got.get(f)}" for f in fields) if got else ""
    print(f"{'PASS' if ok else 'FAIL'}  {name:<20} {r.status_code} {secs:5.1f}s {body.get('source', ''):<5} {shown}"
          + ("" if ok else f"  expected {', '.join(str((expect or {}).get(f)) for f in fields)} {str(body.get('detail', ''))[:80]}"),
          flush=True)
    return body


def call(name: str, method: str, path: str, body=None, expect=None, fields=("expected_weeks", "p_on_time")):
    t = time.time()
    r = client.request(method, f"{API}{path}", json=body)
    return check(name, r, time.time() - t, expect, fields)


def main() -> int:
    proposals = {p["id"]: p for p in client.get(f"{API}/api/proposals").json()}
    for pid in ("P-A", "P-B", "P-C", "P-D"):
        a = call(f"ask {pid}", "POST", "/api/advise", proposals[pid], saved(f"advise:{pid}:"))
        if a.get("with_memory"):
            follow = {"proposal": a["proposal"], "with_memory": a["with_memory"]}
            call(f"rewrite {pid}", "POST", "/api/improve", follow, saved(f"improve:{pid}:"), fields=("p_on_time",))
            call(f"post-mortem {pid}", "POST", "/api/premortem", follow)
    call("failure patterns", "GET", "/api/patterns")
    call("teach the note", "POST", "/api/teach", {"text": "Dmitri Volkov is on leave Jan 5 to Apr 1."})
    pa = next(v["payload"] for k, v in SAVED.items() if k.startswith("advise:P-A:") and k.endswith(":t0"))
    call("ask again", "POST", "/api/reconsider", {"proposal": pa["proposal"], "with_memory": pa["with_memory"]},
         saved("reconsider:P-A:"))
    client.post(f"{API}/api/forget-notes")  # leave memory as it was
    print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

"""Stage safety net.

Every successful live answer is saved to data/demo_cache.json, keyed by what was asked.
When a live call fails or takes too long, the API serves the saved answer for the same
question and marks it source="saved", so the screen never shows an error on stage.

DEMO_MODE=live   (default) try live first, fall back to saved answers.
DEMO_MODE=saved  never call Hindsight or the LLM. For a venue with no working network.
"""
from __future__ import annotations

import hashlib
import json
import re
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

PATH = Path(os.getenv("DEMO_CACHE_PATH") or Path(__file__).resolve().parent.parent / "data" / "demo_cache.json")
DEMO_MODE = os.getenv("DEMO_MODE", "live").lower()
LIVE_TIMEOUT_SECONDS = float(os.getenv("LIVE_TIMEOUT_SECONDS", "40"))
# Answers from the stub LLM or the fake store are not real, so they are never saved.
# DEMO_RECORD=1 forces saving (only for testing the safety net itself, with DEMO_CACHE_PATH).
RECORD = os.getenv("DEMO_RECORD") == "1" or (os.getenv("DEV_STUB", "0") != "1" and os.getenv("USE_FAKE_MEMORY", "0") != "1")

_lock = threading.Lock()
# Live calls that time out keep running in the background, so this pool is generous.
_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="live")


def key_for(kind: str, proposal: dict | None = None, taught: int = 0) -> str:
    """Same proposal text and estimate -> same key. A taught fact changes the answer,
    so the key also includes how many notes were taught before the call (t0, t1, ...)."""
    if proposal is None:
        return f"{kind}:t{taught}"
    basis = f"{proposal.get('id')}|{proposal.get('text', '').strip()}|{float(proposal.get('predicted_weeks') or 0)}"
    return f"{kind}:{proposal.get('id')}:{hashlib.sha1(basis.encode()).hexdigest()[:10]}:t{taught}"


def _read() -> dict[str, Any]:
    try:
        return json.loads(PATH.read_text())
    except (OSError, ValueError):
        return {}


def record(key: str, payload: Any) -> None:
    if not RECORD:
        return
    with _lock:
        data = _read()
        data[key] = {"saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "payload": payload}
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(PATH)  # atomic, so a crash mid-write never corrupts the file


def lookup(key: str) -> dict | None:
    with _lock:
        return _read().get(key)


def keys() -> list[str]:
    with _lock:
        return sorted(_read())


class NoAnswer(Exception):
    """Live failed and nothing was saved for this question."""


def live_or_saved(key: str, fn: Callable[[], dict], *, fallback_key: str | None = None,
                  save_if: Callable[[dict], bool] | None = None) -> dict:
    """Run fn live with a time limit. On success save and return it with source="live".
    On failure or timeout return the saved answer with source="saved"."""
    reason = "offline mode"
    if DEMO_MODE != "saved":
        fut = _pool.submit(fn)
        try:
            out = fut.result(timeout=LIVE_TIMEOUT_SECONDS)
            if save_if is None or save_if(out):  # e.g. not while memory is still loading
                record(key, out)
            return {**out, "source": "live"}
        except FutureTimeout:
            reason = f"live call took over {LIVE_TIMEOUT_SECONDS:.0f}s"
        except Exception as exc:  # noqa: BLE001 - any live failure falls back
            reason = f"{exc.__class__.__name__}: {str(exc)[:160]}"
            logging.getLogger("demo_cache").warning("live call for %s failed, trying a saved answer: %s", key, reason)
    for k in (key, fallback_key):
        hit = lookup(k) if k else None
        if hit:
            return {**hit["payload"], "source": "saved", "saved_at": hit["saved_at"], "fallback_reason": reason}
    if DEMO_MODE == "saved":
        raise NoAnswer("Offline mode has saved answers only for the four demo proposals and their follow-ups. "
                       "To judge your own proposal, start the board live: python scripts/start_demo.py")
    raise NoAnswer(f"{plain_reason(reason)} This question has no saved answer, so it needs a live one. "
                   "The four demo proposals always answer.")


def plain_reason(reason: str) -> str:
    """One sentence a judge can read, instead of the exception text (which stays in the log)."""
    r = reason.lower()
    if "took over" in r:
        secs = re.search(r"took over (\d+)", r)
        return f"The live answer took over {secs.group(1) if secs else round(LIVE_TIMEOUT_SECONDS)} seconds."
    if any(w in r for w in ("8888", "connect", "hindsight", "memory store")):
        return "The memory (Hindsight) is not reachable: check that Docker is running, then run python scripts/start_demo.py."
    if "413" in r or "too large" in r:
        return "The proposal is too long for the language model: shorten it."
    if "rate limit" in r or "429" in r:
        return "The language model (Groq) is over its request limit right now: wait a minute and try again."
    if "groq_api_key" in r or "401" in r or "no key" in r:
        return "No Groq key is set, so there is no live answer: run python scripts/start_demo.py, which asks for one."
    return "The live answer failed."

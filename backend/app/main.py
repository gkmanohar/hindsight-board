"""FastAPI app for Hindsight Board."""
from __future__ import annotations

import json
import re
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import config, demo_cache, history_api
from .demo_cache import NoAnswer, key_for, live_or_saved
from .agents import (_PROFILES, advise_with_memory, advise_without_memory, improve, patterns_from_recall, premortem,
                     reconsider_with_notes, warm_evidence)
from .llm import GroqLLM, LLMError
from .memory import (ensure_bank_safe, make_store, outcome_tags, proposal_tags, retain_outcome, retain_proposal)
from .replay import load_cache, replay, save_cache
from .seed_data import DECISIONS, PEOPLE, PROPOSALS

DEV_STUB = os.getenv("DEV_STUB", "0") == "1"

MAX_PROPOSAL_CHARS = 4000
MAX_NOTE_CHARS = 1000  # the model rejects much longer requests (413 Payload Too Large)
KINDS = {"build", "buy", "migration", "launch", "hiring", "process"}

app = FastAPI(title="Hindsight Board")


@app.exception_handler(RequestValidationError)
async def plain_validation_error(_request, exc: RequestValidationError):
    """FastAPI lists validation errors as objects; the page shows one readable sentence instead."""
    msgs = []
    for e in exc.errors():
        msg = str(e.get("msg", ""))
        if msg.startswith("Value error, "):  # our own sentences already say what to fix
            msgs.append(msg.removeprefix("Value error, "))
            continue
        field = str((e.get("loc") or ["", "input"])[-1]).replace("_", " ")
        msg = msg.replace("Input should be", "must be").replace("String should have", "must have")
        msg = msg.replace("Field required", "is missing").replace("a valid number, unable to parse string as a number", "a number")
        msgs.append(f"The {field} {msg}.".replace("..", "."))
    return JSONResponse(status_code=422, content={"detail": " ".join(dict.fromkeys(m for m in msgs if m)) or "Check the proposal."})
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

if DEV_STUB:
    from .stub_llm import StubLLM
    llm = StubLLM()
else:
    llm = GroqLLM()
store = make_store(llm)
OFFLINE = demo_cache.DEMO_MODE == "saved"
history_api.init(store, OFFLINE)
app.include_router(history_api.router)
taught = 0  # notes taught since the last reset; part of the saved-answer key
taught_texts: list[str] = []  # what was taught, so the saved answer is only used for the rehearsed note
taught_docs: list[str] = []  # their document ids, so rehearsal can remove them again
unread_notes: list = []  # teach jobs that had not finished within the time limit (or failed)



def warm_in_background() -> None:
    """Live only: run the recalls that do not depend on a proposal's words, so the first question is faster."""
    if OFFLINE or store.name != "hindsight":
        return
    kinds = sorted({d["kind"] for d in DECISIONS})
    threading.Thread(target=warm_evidence, args=(store, config.MAIN_BANK, PROPOSALS, kinds), daemon=True).start()


warm_in_background()


def need_llm() -> None:
    """Fail at once when no model can answer, so the saved answer shows in a second, not after the memory work."""
    why = getattr(llm, "unavailable", lambda: "")()
    if why:
        raise LLMError(why)


def is_rehearsed_note(text: str) -> bool:
    """The saved "ask again" answer is for one note: Dmitri Volkov on leave Jan 5 to Apr 1. Any other note
    (another person, other dates) must never be shown that answer."""
    t = text.lower()
    return ("dmitri" in t and "leave" in t and re.search(r"\bjan(uary)?\.?\s*5\b", t) is not None
            and re.search(r"\bapr(il)?\.?\s*1\b", t) is not None)


def _utc_now() -> datetime:
    """Current UTC time without tzinfo, the same form as the seeded decision dates."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ProposalIn(BaseModel):
    id: str = "custom"
    title: str
    team: str = "Platform"
    kind: str = "migration"
    # default_factory: today's date per request, not the date the server started
    date: str = Field(default_factory=lambda: datetime.now(timezone.utc).date().isoformat())
    text: str
    predicted_weeks: float = 8
    confidence: float = 80

    # Checked before any memory or model call, so odd input gets one plain sentence at once.
    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if len(re.findall(r"\w", v)) < 10:
            raise ValueError("Write the proposal in a sentence or two: what you will do, who owns it, and how many weeks.")
        if len(v) > MAX_PROPOSAL_CHARS:
            raise ValueError(f"The proposal is {len(v):,} characters. Keep it under {MAX_PROPOSAL_CHARS:,}: "
                             "the plan in a few sentences, not the whole design doc.")
        return v

    @field_validator("predicted_weeks")
    @classmethod
    def _weeks(cls, v: float) -> float:
        if not 0.5 <= v <= 104:
            raise ValueError("The estimate must be between 0.5 and 104 weeks (two years).")
        return v

    @field_validator("confidence")
    @classmethod
    def _confidence(cls, v: float) -> float:
        return min(max(v, 0.0), 100.0)

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        return v if v in KINDS else "unknown"


class FollowIn(BaseModel):
    proposal: ProposalIn
    with_memory: dict


class TeachIn(BaseModel):
    text: str
    context: str = "user note"

    # Memory reads every note with the model, so an empty or pasted-document note costs requests and teaches nothing.
    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if len(re.findall(r"\w", v)) < 10:
            raise ValueError("Write the fact in a sentence, for example: Dmitri Volkov is on leave Jan 5 to Apr 1.")
        if len(v) > MAX_NOTE_CHARS:
            raise ValueError(f"Keep the note under {MAX_NOTE_CHARS:,} characters: one fact, not a document.")
        return v


@app.get("/api/health")
def health():
    return {"memory_store": "saved answers (offline)" if OFFLINE else store.name,
            "llm": "saved answers" if OFFLINE else "stub (dev only)" if DEV_STUB
            else ("groq" if config.GROQ_API_KEY else "missing GROQ_API_KEY"),
            "bank": config.MAIN_BANK, "decisions": len(DECISIONS), "demo_mode": demo_cache.DEMO_MODE}


@app.get("/api/preflight")
def preflight():
    """Run before going on stage: is each live dependency up, and is every demo click covered by a saved answer?"""
    checks = {}
    if OFFLINE:
        checks["hindsight"] = "skipped (DEMO_MODE=saved)"
    else:
        try:
            store.recall(config.MAIN_BANK, "migration owner", limit=1)
            checks["hindsight"] = "ok"
        except Exception as exc:
            text = str(exc)
            if "404" in text or "Not Found" in text:
                checks["hindsight"] = "FAIL company history not loaded yet: click Load company history"
            elif "Connect" in exc.__class__.__name__ or "refused" in text.lower():
                checks["hindsight"] = f"FAIL Hindsight not reachable at {config.HINDSIGHT_URL}"
            else:
                checks["hindsight"] = f"FAIL {exc.__class__.__name__}: {text.splitlines()[0][:100]}"
    if not OFFLINE and checks.get("hindsight") == "ok":
        try:
            notes = [d for d in store.documents(config.MAIN_BANK) if d["id"].startswith("note-")]
        except Exception:
            notes = []
        if notes:
            checks["taught_notes"] = (f"FAIL {len(notes)} taught note(s) still in memory change every forecast: "
                                      "run python scripts/start_demo.py again (it removes them)")
    pending = 0 if OFFLINE else _pending()
    if pending is None:
        checks["memory_loading"] = "FAIL could not read Hindsight's queue; check again"
    elif pending:
        checks["memory_loading"] = f"FAIL {pending} retains still processing; wait and check again"
    if OFFLINE:
        checks["llm"] = "not needed (DEMO_MODE=saved)"
    else:
        checks["llm"] = "stub (dev only)" if DEV_STUB else ("key set" if config.GROQ_API_KEY else "FAIL missing GROQ_API_KEY")
    saved = demo_cache.keys()
    coverage = {}
    for p in PROPOSALS:
        coverage[p["id"]] = {k: any(x.startswith(f"{k}:{p['id']}:") and x.endswith(":t0") for x in saved)
                             for k in ("advise", "premortem", "improve")}
    replay_saved = load_cache() is not None
    missing = [f"{pid}.{k}" for pid, c in coverage.items() for k, v in c.items() if not v]
    if not any(x.startswith("patterns:") for x in saved):
        missing.append("patterns")
    if PROPOSALS and not any(x.startswith(f"reconsider:{PROPOSALS[0]['id']}:") for x in saved):
        missing.append(f"{PROPOSALS[0]['id']}.reconsider (teach step)")
    missing += history_api.missing_saved()
    return {"checks": checks, "saved_answers": coverage, "replay_saved": replay_saved,
            "missing": missing, "ready": not missing and all(not str(v).startswith("FAIL") for v in checks.values())}


@app.post("/api/reset")
def reset():
    """Rehearsal only: delete the bank (and any taught notes), then load history again."""
    global taught
    if OFFLINE:
        raise HTTPException(400, "reset needs live Hindsight")
    store.delete_bank(config.MAIN_BANK)
    taught = 0
    taught_docs.clear()
    unread_notes.clear()
    taught_texts.clear()
    return seed()


@app.get("/api/decisions")
def decisions():
    keys = ("id", "title", "team", "kind", "decided_at", "outcome_at", "predicted_weeks", "actual_weeks", "result", "owner", "lesson")
    return [{k: d[k] for k in keys} for d in DECISIONS]


@app.get("/api/proposals")
def proposals():
    return PROPOSALS


@app.get("/api/people")
def people():
    return PEOPLE


@app.post("/api/seed")
def seed():
    """Load all 28 decisions and their outcomes into the main Hindsight bank."""
    if OFFLINE:
        return {"retained_documents": 0, "bank": config.MAIN_BANK, "store": "saved answers (offline)"}
    try:
        ensure_bank_safe(store, config.MAIN_BANK)
        # Skip what memory already holds or is reading, so a second click (say, by mistake on stage)
        # costs no Groq requests and leaves memory as it is.
        stored = {x["id"]: set(x["tags"]) for x in store.documents(config.MAIN_BANK)}
        queued = store.queued_documents(config.MAIN_BANK)
        jobs, skipped, tagged = [], 0, 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            for d in DECISIONS:
                # Queue only: Hindsight's worker extracts facts in the background and waits
                # out Groq rate limits. GET /api/preflight shows how many are still pending.
                for doc, fn, want in ((f"{d['id']}-proposal", retain_proposal, proposal_tags(d)),
                                      (f"{d['id']}-outcome", retain_outcome, outcome_tags(d))):
                    if doc in stored:
                        skipped += 1
                        # Memory loaded before the exact tags existed: add them in place, no re-reading.
                        if missing := [t for t in want if t not in stored[doc]]:
                            store.add_tags(config.MAIN_BANK, doc, missing)
                            tagged += 1
                    elif doc in queued:
                        skipped += 1
                    else:
                        jobs.append(pool.submit(fn, store, config.MAIN_BANK, d, wait=False))
            for j in jobs:
                j.result()
        if tagged:
            _PROFILES.clear()
    except Exception as exc:
        raise HTTPException(502, f"memory store error: {exc}") from exc
    if not jobs:  # memory is complete: get the reusable recalls ready before the first click
        warm_in_background()
    return {"retained_documents": len(jobs), "already_stored": skipped, "tags_added": tagged, "bank": config.MAIN_BANK, "store": store.name,
            "pending": _pending()}


def _pending() -> int | None:
    try:
        return store.pending(config.MAIN_BANK)
    except Exception:
        return None


@app.post("/api/advise")
def advise(p: ProposalIn):
    prop = p.model_dump()

    def live():
        need_llm()
        with ThreadPoolExecutor(max_workers=2) as pool:
            off_f = pool.submit(advise_without_memory, llm, prop)
            on_f = pool.submit(advise_with_memory, store, llm, config.MAIN_BANK, prop)
            off = off_f.result()
            on, evidence = on_f.result()
        return {"proposal": prop, "without_memory": off, "with_memory": on, "evidence": [m.to_dict() for m in evidence]}
    try:
        return live_or_saved(key_for("advise", prop, taught), live, fallback_key=key_for("advise", prop))
    except NoAnswer as exc:
        raise HTTPException(502, f"Could not judge this proposal. {exc}") from exc


@app.post("/api/reconsider")
def reconsider(body: FollowIn):
    """After teaching: the same forecast, changed only by what the taught notes say."""
    prop = body.proposal.model_dump()

    def live():
        # A note memory has not read yet cannot be recalled: a live answer would ignore it and show no change.
        if unread := [j for j in unread_notes if not j.done() or j.exception()]:
            raise RuntimeError("memory has not finished reading the taught note" if not unread[0].done()
                               else f"the taught note did not reach memory: {unread[0].exception()}")
        need_llm()
        on, evidence = reconsider_with_notes(store, llm, config.MAIN_BANK, prop, body.with_memory)
        if taught and "note_adjustment" not in on:  # never show "no change" as if the note had been read
            raise RuntimeError("the taught note could not be read")
        return {"proposal": prop, "with_memory": on, "evidence": [m.to_dict() for m in evidence]}
    if taught_texts and not all(is_rehearsed_note(t) for t in taught_texts):
        if OFFLINE:
            raise HTTPException(502, "Offline, the board can apply only the rehearsed note (Dmitri Volkov is on leave "
                                     "Jan 5 to Apr 1). To teach your own, start the board live: python scripts/start_demo.py")
        try:
            return {**live(), "source": "live"}
        except Exception as exc:
            raise HTTPException(502, "Could not read your note right now. "
                                     f"{demo_cache.plain_reason(f'{exc.__class__.__name__}: {exc}')} "
                                     "The saved answer is for the rehearsed note about Dmitri, so it is not shown for yours.") from exc
    try:
        # A second note (or the same one taught twice) has no rehearsal answer of its own: the one-note answer is
        # the closest saved one, so a repeated click on stage still shows a forecast.
        return live_or_saved(key_for("reconsider", prop, taught), live, fallback_key=key_for("reconsider", prop, 1))
    except NoAnswer as exc:
        raise HTTPException(502, f"Could not ask again. {exc}") from exc


@app.post("/api/premortem")
def premortem_ep(body: FollowIn):
    """Write the post-mortem of a project before it starts, from precedent."""
    prop = body.proposal.model_dump()
    try:
        return live_or_saved(key_for("premortem", prop, taught),
                             lambda: need_llm() or premortem(store, llm, config.MAIN_BANK, prop, body.with_memory),
                             fallback_key=key_for("premortem", prop))
    except NoAnswer as exc:
        raise HTTPException(502, f"Could not write the post-mortem. {exc}") from exc


@app.post("/api/improve")
def improve_ep(body: FollowIn):
    """Rewrite the proposal the way history says works, then judge it again."""
    prop = body.proposal.model_dump()
    try:
        return live_or_saved(key_for("improve", prop, taught),
                             lambda: need_llm() or improve(store, llm, config.MAIN_BANK, prop, body.with_memory),
                             fallback_key=key_for("improve", prop))
    except NoAnswer as exc:
        raise HTTPException(502, f"Could not rewrite the plan. {exc}") from exc


@app.post("/api/teach")
def teach(t: TeachIn):
    """Live learning: add one new fact to memory so the next advice changes."""
    global taught
    taught += 1
    taught_texts.append(t.text)
    if OFFLINE:
        return {"retained": True, "source": "saved"}
    doc = f"note-{_utc_now().strftime('%Y%m%d%H%M%S%f')}"
    # Hindsight reads the note before it can be recalled. When Groq is rate-limited that can take minutes,
    # so wait no longer than any other click; the note keeps loading in the background.
    job = demo_cache._pool.submit(store.retain, config.MAIN_BANK, t.text, context=t.context, timestamp=_utc_now(),
                                  document_id=doc, tags=["source:user"])
    taught_docs.append(doc)  # so forget-notes removes it even if it finishes later
    try:
        job.result(timeout=demo_cache.LIVE_TIMEOUT_SECONDS)
    except FutureTimeout:
        unread_notes.append(job)
        return {"retained": True, "source": "saved", "pending": True,
                "fallback_reason": f"memory is still reading the note after {demo_cache.LIVE_TIMEOUT_SECONDS:.0f}s"}
    except Exception as exc:
        # The note could not reach Hindsight. Keep the count, so the next answer comes
        # from the saved "after teaching" rehearsal answer.
        taught_docs.remove(doc)
        unread_notes.append(job)
        return {"retained": False, "source": "saved", "fallback_reason": str(exc)[:160]}
    return {"retained": True, "source": "live"}


@app.post("/api/forget-notes")
def forget_notes():
    """Remove every note taught since the backend started, so the stage demo starts clean."""
    global taught
    failed = []
    # Every note in memory, not only this run's: a note taught while Groq was slow can finish loading
    # after it was forgotten, or in an earlier run, and it would change every later forecast.
    try:
        store.cancel_queued(config.MAIN_BANK, "note-")
        docs = set(taught_docs) | {d["id"] for d in store.documents(config.MAIN_BANK) if d["id"].startswith("note-")}
    except Exception as exc:
        docs = set(taught_docs)
        failed.append(f"listing notes: {exc}")
    for doc in sorted(docs):
        try:
            store.forget(config.MAIN_BANK, doc)
            if doc in taught_docs:
                taught_docs.remove(doc)
        except Exception as exc:
            failed.append(f"{doc}: {exc}")
    taught = 0
    unread_notes.clear()
    taught_texts.clear()
    if failed:
        raise HTTPException(502, "Could not remove the taught notes. " + demo_cache.plain_reason("; ".join(failed)))
    return {"forgotten": True}


@app.get("/api/patterns")
def patterns(refresh: bool = False):
    def live():
        if not config.USE_REFLECT:  # free plan: mental models need reflect, which is too large
            return {"content": patterns_from_recall(store, llm, config.MAIN_BANK)}
        content = store.patterns(config.MAIN_BANK, refresh=refresh)
        if content.startswith("Hindsight is still building"):
            raise TimeoutError("mental model not ready")
        return {"content": content}
    try:
        return live_or_saved(key_for("patterns"), live)
    except NoAnswer as exc:
        raise HTTPException(502, f"Could not count the failure patterns. {exc}") from exc


@app.get("/api/replay/cached")
def replay_cached():
    cached = load_cache()
    if cached is None:
        raise HTTPException(404, "No saved run yet. A real 28-decision replay takes about 25 minutes and a fresh free-plan Groq key; start it with Run live.")
    return cached


@app.get("/api/replay")
def replay_stream(limit: int | None = Query(default=None, ge=3, le=len(DECISIONS))):
    """Server-sent events. Runs the chronological replay on a fresh bank and saves it for reuse."""
    def gen():
        events = []
        if OFFLINE:
            yield f"data: {json.dumps({'type': 'error', 'message': 'offline mode: playing the saved run'})}\n\n"
            return
        try:
            for ev in replay(store, llm, limit):
                events.append(ev)
                yield f"data: {json.dumps(ev)}\n\n"
            if not limit and not DEV_STUB and not config.USE_FAKE_MEMORY:
                save_cache(events)  # stub runs never overwrite the real saved run
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")

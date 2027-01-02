"""API for team history: the real SiP company, CSV uploads, and forecasts read from Hindsight memory."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import demo_cache, history, sip_demo
from .demo_cache import NoAnswer, live_or_saved
from .forecast_math import evidence_strength

router = APIRouter(prefix="/api/history")
UPLOADS = Path(__file__).resolve().parent.parent / "data" / "uploads"  # git-ignored: a team's own data
MAX_UPLOADS = 20
_state: dict[str, Any] = {"store": None, "offline": False}
loader = history.Loader()


def init(store, offline: bool) -> None:
    _state["store"], _state["offline"] = store, offline
    # The real-company result takes a few seconds to compute from the original files: do it once, off the request path.
    threading.Thread(target=_sip_curve, daemon=True, name="sip-curve").start()


def _store():
    return _state["store"]


# ---- Histories --------------------------------------------------------------------------------

def _uploads() -> dict[str, dict]:
    out = {}
    for f in sorted(UPLOADS.glob("*.json")) if UPLOADS.exists() else []:
        try:
            meta = json.loads(f.read_text())
            out[meta["id"]] = meta
        except (OSError, ValueError, KeyError):
            continue
    return out


def _upload_tasks(meta: dict) -> list[history.HistoryTask]:
    return [history.HistoryTask(t["id"], t["title"], t["work_type"], t["person"], t["estimate"], t["actual"],
                                date.fromisoformat(t["estimated_on"]), date.fromisoformat(t["completed_on"]))
            for t in meta["tasks"]]


def _recorded_path(hid: str) -> Path:
    return UPLOADS / "recorded" / f"{hid}.json"


def _recorded(hid: str) -> list[dict]:
    """Outcomes recorded in the app ("Record what happened"), kept on this machine only."""
    try:
        return json.loads(_recorded_path(hid).read_text())
    except (OSError, ValueError):
        return []


def _as_of(hid: str) -> date:
    """The day a new task is estimated on: after the history's last task and after any outcome recorded in the app."""
    base = sip_demo.as_of() if hid == "sip" else date.fromisoformat(_uploads()[hid]["as_of"])
    rec = _recorded(hid)
    return max([base] + [date.fromisoformat(r["completed_on"]) + timedelta(days=1) for r in rec])


def _bank(hid: str) -> str:
    if hid == "sip":
        return sip_demo.BANK
    if hid not in _uploads():
        raise HTTPException(404, f"No history named {hid!r}.")
    return f"history-{hid}"


def _stored(bank: str) -> int | None:
    """How many tasks memory holds, or None if Hindsight cannot be reached (or the app is offline)."""
    if _state["offline"]:
        return None
    try:
        return len(history.memory_tasks(_store(), bank))
    except Exception:  # noqa: BLE001
        return None


@lru_cache(maxsize=1)
def _sip_curve() -> dict:
    return sip_demo.curve()


@router.get("")
def list_histories():
    sip_people = sip_demo.active_developers()
    items = [{
        "id": "sip", "name": sip_demo.NAME, "kind": "real", "bank": sip_demo.BANK,
        "tasks_in_source": len(sip_demo.tasks()), "selected_for_memory": len(sip_demo.selection()),
        "stored": _stored(sip_demo.BANK), "as_of": _as_of("sip").isoformat(), "people": sip_people,
        "targets": [sip_demo.target_view(t) for t in sip_demo.targets()],
        "backtest": _sip_curve()["summary"], "attribution": sip_demo.sip.ATTRIBUTION,
        "examples": list(EXAMPLE_QUESTIONS),
    }]
    for hid, meta in _uploads().items():
        if "own_test" not in meta["report"]:  # uploaded before the own-history test existed
            meta["report"]["own_test"] = history.own_backtest(_upload_tasks(meta))
        items.append({"id": hid, "name": meta["name"], "kind": "upload", "bank": f"history-{hid}",
                      "tasks_in_source": len(meta["tasks"]), "selected_for_memory": len(meta["tasks"]),
                      "stored": _stored(f"history-{hid}"), "as_of": _as_of(hid).isoformat(), "people": meta["people"][:12],
                      "targets": [], "report": meta["report"]})
    return items


@router.get("/sip/curve")
def sip_curve():
    return _sip_curve()


@router.get("/{hid}/status")
def status(hid: str):
    bank = _bank(hid)
    out = {"job": loader.status(bank), "stored": _stored(bank), "pending": None}
    if not _state["offline"]:
        try:
            out["pending"] = _store().pending(bank)
        except Exception:  # noqa: BLE001
            pass
    return out


# ---- Forecast ---------------------------------------------------------------------------------

class ForecastIn(BaseModel):
    task_id: str | None = None          # a SiP target: forecast it as of its estimate date, then reveal
    estimate: float | None = Field(default=None, gt=0, le=10_000)
    person: str | None = None
    title: str = ""
    estimated_on: str | None = None     # ISO date; default: the history's "as of" day


def _resolve(hid: str, body: ForecastIn) -> dict:
    if hid == "sip" and body.task_id:
        t = next((t for t in sip_demo.targets() if f"T-{t.id}" == body.task_id), None)
        if t is None:
            raise HTTPException(404, f"{body.task_id} is not one of the demo tasks.")
        return {"estimate": t.estimate, "person": t.developer, "title": t.summary, "estimated_on": t.estimated_on,
                "actual": t.actual, "task": sip_demo.target_view(t)}
    if body.estimate is None or not (body.person or "").strip():
        raise HTTPException(422, "Give an estimate in hours and a person, or a task_id.")
    as_of = _as_of(hid)
    try:
        when = date.fromisoformat(body.estimated_on) if body.estimated_on else as_of
    except ValueError:
        raise HTTPException(422, "estimated_on must be a date like 2014-12-05.") from None
    return {"estimate": body.estimate, "person": body.person.strip(), "title": body.title.strip()[:200],
            "estimated_on": when, "actual": None, "task": None}


def _key(hid: str, r: dict) -> str:
    basis = json.dumps([hid, r["estimate"], r["person"], r["estimated_on"].isoformat(), r["title"]])
    return f"history:{hid}:{hashlib.sha1(basis.encode()).hexdigest()[:12]}"


def missing_saved() -> list[str]:
    """SiP demo tasks with no saved forecast yet (for the pre-flight check)."""
    saved = set(demo_cache.keys())
    out = [f"history {b.task_id}" for b in (ForecastIn(task_id=f"T-{x.id}") for x in sip_demo.targets())
           if _key("sip", _resolve("sip", b)) not in saved]
    return out + [f"recall '{q}'" for q in EXAMPLE_QUESTIONS if _recall_key("sip", q, None) not in saved]


class MemoryStillLoading(RuntimeError):
    """Hindsight has not read the whole demo history yet, and a rehearsal answer from complete memory exists."""


@router.post("/{hid}/forecast")
def forecast(hid: str, body: ForecastIn):
    bank = _bank(hid)
    r = _resolve(hid, body)
    key = _key(hid, r)

    def live():
        f = history.forecast(_store(), bank, estimate=r["estimate"], person=r["person"], title=r["title"],
                             estimated_on=r["estimated_on"], actual=r["actual"])
        if not f["class"] and f["memory_tasks_before"] == 0:
            raise RuntimeError("memory for this history is empty or still loading")
        complete = hid != "sip" or f["memory_tasks_total"] >= len(sip_demo.selection())
        if not complete and demo_cache.lookup(key):
            # On stage, the numbers in the demo script come from complete memory: show that answer, and say why.
            raise MemoryStillLoading(f"Hindsight has read {f['memory_tasks_total']} of {len(sip_demo.selection())} tasks so far")
        return {**f, "task": r["task"], "history": hid, "memory_complete": complete}

    try:
        # A forecast from half-loaded memory is shown only when no rehearsal answer exists, and is never saved.
        out = live_or_saved(key, live, save_if=lambda out: out.get("memory_complete", False))
        # Added on the way out, so live and saved answers both carry it (it follows from n and the tier).
        return {**out, "strength": evidence_strength(out.get("n") or 0, list(out.get("tier") or []) == ["person", "size"])}
    except NoAnswer as exc:
        reason = str(exc)
        if _state["offline"]:
            reason = ("offline mode has saved forecasts only for the demo tasks and the examples from rehearsal. "
                      "Run the backend live with Hindsight to forecast a new task")
        raise HTTPException(502, f"forecast failed: {reason}") from exc


# ---- Ask the memory directly -----------------------------------------------------------------

class RecallIn(BaseModel):
    query: str = Field(min_length=3, max_length=200)
    person: str | None = None


SHOWN_TAGS = ("person:", "size:", "work:", "est:", "act:", "done:")


def _recall_key(hid: str, query: str, tags: list[str] | None) -> str:
    return f"recall:{hid}:{hashlib.sha1(json.dumps([query.lower(), tags]).encode()).hexdigest()[:12]}"


@router.post("/{hid}/recall")
def recall(hid: str, body: RecallIn):
    """Any question, answered by Hindsight's recall over this history (no LLM call), with each memory's date and tags."""
    bank = _bank(hid)
    query = " ".join(body.query.split())
    tags = [f"person:{history._slug(body.person)}"] if body.person else None
    key = _recall_key(hid, query, tags)

    def live():
        mems = _store().recall(bank, query, limit=8, tags=tags)
        out, seen = [], set()
        for m in mems:
            text = history._META.split(m.text)[0].strip()
            if text in seen:
                continue
            seen.add(text)
            out.append({"text": text, "date": m.date, "document_id": m.document_id,
                        "tags": [t for t in m.tags if t.startswith(SHOWN_TAGS)]})
        return {"query": query, "person": body.person, "memories": out}

    try:
        return live_or_saved(key, live)
    except NoAnswer as exc:
        reason = ("offline mode has saved answers only for the example questions" if _state["offline"] else str(exc))
        raise HTTPException(502, f"recall failed: {reason}") from exc


EXAMPLE_QUESTIONS = ("tasks that took much longer than estimated", "server installs and upgrades", "documentation and specifications")


# ---- Record what happened ---------------------------------------------------------------------

class OutcomeIn(BaseModel):
    estimate: float = Field(gt=0, le=10_000)
    actual: float = Field(gt=0, le=10_000)
    person: str = Field(min_length=1, max_length=60)
    title: str = Field(default="", max_length=200)


@router.post("/{hid}/outcome")
def record_outcome(hid: str, body: OutcomeIn):
    """A task estimated today has finished: its real hours go into Hindsight memory, so the next forecast learns from it."""
    bank = _bank(hid)
    if _state["offline"]:
        raise HTTPException(400, "Recording an outcome needs live Hindsight. Offline mode only replays saved answers.")
    when = _as_of(hid)
    rec = _recorded(hid)
    task = history.HistoryTask(f"R-{len(rec) + 1}", body.title.strip() or "Recorded in the app", "Recorded",
                               body.person.strip(), body.estimate, body.actual, when, when)
    _store().retain(bank, history.task_text(task), context="completed task, recorded in the app",
                    timestamp=datetime.combine(when, datetime.min.time()), document_id=task.id,
                    tags=history.task_tags(task), wait=False)
    history.forget_cache(bank)
    rec.append(task.to_dict())
    _recorded_path(hid).parent.mkdir(parents=True, exist_ok=True)
    _recorded_path(hid).write_text(json.dumps(rec))
    return {"task": task.to_dict(), "as_of": _as_of(hid).isoformat(),
            "note": "Hindsight is reading it now. The next forecast includes it once it is stored."}


# ---- Upload -----------------------------------------------------------------------------------

class UploadIn(BaseModel):
    name: str = Field(default="My team", max_length=60)
    csv: str = ""  # an empty file gets "The file is empty." from the parser, not a validation error
    unit: str | None = None  # hours, days or seconds; default: detected


@router.post("/upload")
def upload(body: UploadIn):
    try:
        tasks, report = history.parse_csv(body.csv, body.unit)
    except history.ImportError_ as exc:
        raise HTTPException(422, str(exc)) from None
    if len(tasks) < history.MIN_TASKS:  # the first tasks have no history before them, so nothing could be tested
        n = len(tasks)
        raise HTTPException(422, f"Only {n} row{'s have' if n != 1 else ' has'} both an estimate and an actual. The board "
                                 f"needs at least {history.MIN_TASKS} finished tasks to test your estimates against.")
    if _state["offline"]:
        # No Hindsight offline, so nothing is stored. The own-history test is arithmetic on the rows, so it still runs.
        return {"id": None, "offline": True, "report": {**report, "own_test": history.own_backtest(tasks)}}
    body.name = body.name.strip() or "My team"
    existing = _uploads()
    hid = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:30] or "team"
    if hid == "sip":
        hid = "sip-upload"
    if hid not in existing and len(existing) >= MAX_UPLOADS:
        raise HTTPException(400, f"At most {MAX_UPLOADS} uploaded histories. Delete one in backend/data/uploads.")
    people = [p for p, _ in sorted(_count(t.person for t in tasks).items(), key=lambda kv: -kv[1])]
    report = {**report, "own_test": history.own_backtest(tasks)}
    meta = {"id": hid, "name": body.name.strip(), "report": report, "people": people,
            "as_of": (max(t.completed_on for t in tasks) + timedelta(days=1)).isoformat(),
            "tasks": [t.to_dict() for t in tasks]}
    UPLOADS.mkdir(parents=True, exist_ok=True)
    (UPLOADS / f"{hid}.json").write_text(json.dumps(meta))
    job = loader.start(_store(), f"history-{hid}", tasks, body.name.strip())
    return {"id": hid, "report": report, "job": job}


@router.post("/sip/load")
def load_sip():
    """Queue the SiP demo tasks into memory (skips ones already stored)."""
    if _state["offline"]:
        raise HTTPException(400, "Loading memory needs live Hindsight.")
    return loader.start(_store(), sip_demo.BANK, sip_demo.selection(), sip_demo.NAME)


def _count(xs) -> dict:
    out: dict = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out

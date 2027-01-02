"""Team history: past tasks with an estimate and an actual, loaded into Hindsight and used to forecast new work.

Sources: the real SiP company (backend/data/sip, see sip.py) or a CSV export (Jira, Linear, a spreadsheet).
Each past task becomes one Hindsight document. Its text says what happened; its tags carry the exact
numbers (est:, act:, done:), so the forecast never depends on how the model words a fact:

  task:T-3706  person:26  size:<=8h  est:5  act:2  done:2005-09-09  work:enhancement

Forecast (the method frozen and tested on SiP, see sip.py):
  class = the 30 most recent tasks in memory by the same person in the same size band, completed before
          the new task was estimated; fewer than 3: the 30 most recent in that size band; fewer than 3: none.
  expected = estimate × median(actual ÷ estimate); on-time chance = (k + 1) ÷ (n + 2).
Class membership comes from Hindsight's document list (complete and exact). The evidence lines shown
with a forecast come from a tag-filtered Hindsight recall of the class's tasks.
"""
from __future__ import annotations

import csv
import io
import re
import threading
import time
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .forecast_math import ON_TIME_LIMIT, RANGE, median, on_time_chance, pick_class, quantile
from .memory import Memory, MemoryStore

TIERS = (("person", "size"), ("size",))
LAST = 30
MIN_N = 3
MAX_ROWS = 20_000
MAX_CSV_BYTES = 5_000_000
HISTORY_MISSION = ("You are the delivery memory of a software team. You remember every past task: who did it, "
                   "how long it was estimated to take, how long it really took, and when. Cite task IDs.")


def size_band(hours: float) -> str:
    return "<=2h" if hours <= 2 else "<=8h" if hours <= 8 else "<=24h" if hours <= 24 else ">24h"


def _natural(task_id: str) -> tuple[int, str]:
    """T-12 before T-100: same-day tasks are ordered by their number, as in the SiP backtest."""
    m = re.search(r"(\d+)$", task_id or "")
    return (int(m.group(1)) if m else 0, task_id or "")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").strip().lower()).strip("-")[:40] or "unknown"


@dataclass(frozen=True)
class HistoryTask:
    id: str               # e.g. T-3706
    title: str
    work_type: str
    person: str
    estimate: float       # hours
    actual: float         # hours
    estimated_on: date
    completed_on: date

    @property
    def size(self) -> str:
        return size_band(self.estimate)

    @property
    def ratio(self) -> float:
        return self.actual / self.estimate

    def field(self, name: str):
        return getattr(self, name)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.update(estimated_on=self.estimated_on.isoformat(), completed_on=self.completed_on.isoformat(),
                 size=self.size, ratio=round(self.ratio, 3))
        return d


# ---- Memory format ---------------------------------------------------------------------------

def task_text(t: HistoryTask) -> str:
    return (f"Task {t.id} ({t.work_type}), done by person {t.person}: {t.title}. "
            f"Estimated on {t.estimated_on.isoformat()} at {t.estimate:g} hours ({t.size} size band). "
            f"Completed on {t.completed_on.isoformat()} after {t.actual:g} hours (slip ratio {t.ratio:.2f}x).")


def task_tags(t: HistoryTask) -> list[str]:
    return [f"task:{t.id}", f"person:{_slug(t.person)}", f"size:{t.size}", f"work:{_slug(t.work_type)}",
            f"est:{t.estimate:g}", f"act:{t.actual:g}", f"done:{t.completed_on.isoformat()}",
            f"estimated:{t.estimated_on.isoformat()}"]


def from_tags(doc_id: str, tags: list[str]) -> dict | None:
    """One past task as memory holds it, read back from its document's tags. None if a number is missing."""
    kv: dict[str, str] = {}
    for tag in tags or []:
        k, _, v = tag.partition(":")
        if v and k not in kv:
            kv[k] = v
    try:
        est, act = float(kv["est"]), float(kv["act"])
        done = date.fromisoformat(kv["done"])
    except (KeyError, ValueError):
        return None
    if est <= 0 or act <= 0:
        return None
    return {"id": kv.get("task", doc_id), "person": kv.get("person", "unknown"), "size": kv.get("size", size_band(est)),
            "work": kv.get("work", "unknown"), "estimate": est, "actual": act, "ratio": act / est, "done": done}


# ---- CSV import ------------------------------------------------------------------------------

ALIASES = {
    "id": ("id", "key", "issuekey", "issueid", "tasknumber", "taskid", "ticket", "number"),
    "title": ("title", "summary", "name", "task", "description"),
    "work_type": ("worktype", "type", "issuetype", "subcategory", "kind", "category", "label", "labels"),
    "person": ("person", "assignee", "developer", "developerid", "owner", "assignedto"),
    "estimate": ("estimate", "estimatehours", "hoursestimate", "estimatedhours", "originalestimate",
                 "timeoriginalestimate", "originalestimatehours", "plannedhours"),
    "actual": ("actual", "actualhours", "hoursactual", "timespent", "loggedhours", "actualeffort", "spenthours",
               "hoursspent", "workedhours"),
    "estimated_on": ("estimatedon", "estimateon", "estimatedate", "created", "createdat", "createddate", "planned",
                     "startdate", "start", "startedon"),
    "completed_on": ("completedon", "completed", "resolved", "resolutiondate", "resolvedat", "done", "doneat",
                     "enddate", "closed", "closedat", "completedat", "finished"),
}
_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%b-%y", "%d-%b-%Y",
                 "%d/%b/%y %I:%M %p", "%d/%b/%Y %I:%M %p", "%d/%b/%y", "%d/%m/%Y", "%d %b %Y", "%b %d, %Y",
                 "%Y/%m/%d", "%d.%m.%Y")


class ImportError_(ValueError):
    """A CSV that cannot be used, with a message a person can act on."""


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower().replace("σ", ""))


def _parse_date(text: str) -> date | None:
    text = (text or "").strip()
    if not text:
        return None
    if re.match(r"\d{4}-\d{2}-\d{2}T", text):
        text = text[:19]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_hours(text: str, unit: str) -> float | None:
    """Hours from a cell. unit: hours, days (8 hours) or seconds (Jira exports time fields in seconds).
    Also reads Jira-style text such as '1d 4h' or '30m'."""
    text = (text or "").strip().lower()
    if not text:
        return None
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([wdhm])\b", text)
    if parts:
        per = {"w": 40.0, "d": 8.0, "h": 1.0, "m": 1 / 60}
        return sum(float(n) * per[u] for n, u in parts)
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        return None
    return value / 3600 if unit == "seconds" else value * 8 if unit == "days" else value


def map_columns(headers: list[str]) -> dict[str, int]:
    """Which column holds each field. Exact alias match first, then a header that starts with an alias."""
    normed = [_norm(h) for h in headers]
    found: dict[str, int] = {}
    for field_, names in ALIASES.items():
        for name in names:
            if name in normed and normed.index(name) not in found.values():
                found[field_] = normed.index(name)
                break
        if field_ not in found:
            for i, h in enumerate(normed):
                if i not in found.values() and any(h.startswith(n) for n in names if len(n) > 4):
                    found[field_] = i
                    break
    return found


MAX_TASK_HOURS = 5000  # about two and a half working years for one task
MIN_TASKS = 10  # fewer finished tasks cannot test anything: the first ones have no history before them


def parse_csv(text: str, unit: str | None = None, id_prefix: str = "T-") -> tuple[list[HistoryTask], dict]:
    """Rows with an estimate and an actual become tasks. Returns (tasks in estimate order, report)."""
    if len(text.encode("utf-8", "ignore")) > MAX_CSV_BYTES:
        raise ImportError_(f"The file is over {MAX_CSV_BYTES // 1_000_000} MB. Export fewer rows, for example one year.")
    if not text.strip():
        raise ImportError_("The file is empty.")
    head = text[:2000]
    # An Excel file (.xlsx is a zip: "PK") or any binary file read as text: say what to do, not "no columns found".
    if head.startswith("PK") or "\x00" in head or sum(ord(ch) < 32 and ch not in "\r\n\t" for ch in head) > len(head) / 20:
        raise ImportError_("This looks like an Excel or other binary file, not a CSV. In Excel: File, Save As, "
                           "CSV (comma delimited), then upload that file.")
    sample = text[:5000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        headers = next(reader)
    except StopIteration:
        raise ImportError_("The file is empty.") from None
    cols = map_columns(headers)
    missing = [f for f in ("estimate", "actual") if f not in cols]
    if missing:
        raise ImportError_(
            "Could not find a column for " + " and ".join(missing) + ". Name them, for example, 'estimate' and 'actual' "
            "(hours), or use a Jira export with 'Original Estimate' and 'Time Spent'. Columns found: "
            + ", ".join(h for h in headers[:20] if h.strip()))
    if unit is None:
        jira_secs = any(_norm(headers[cols[f]]) in ("originalestimate", "timeoriginalestimate", "timespent")
                        for f in ("estimate", "actual"))
        unit = "seconds" if jira_secs else "hours"
    if unit not in ("hours", "days", "seconds"):
        raise ImportError_("unit must be hours, days or seconds")

    def cell(row: list[str], f: str) -> str:
        i = cols.get(f)
        return row[i] if i is not None and i < len(row) else ""

    tasks: list[HistoryTask] = []
    skipped: dict[str, int] = {}
    seen: set[str] = set()
    used_row_order = False
    for n, row in enumerate(reader, start=1):
        if n > MAX_ROWS:
            skipped["over the row limit"] = skipped.get("over the row limit", 0) + 1
            continue
        if not any(c.strip() for c in row):
            continue
        est, act = _parse_hours(cell(row, "estimate"), unit), _parse_hours(cell(row, "actual"), unit)
        if not est or not act or est <= 0 or act <= 0:
            skipped["no estimate or no actual"] = skipped.get("no estimate or no actual", 0) + 1
            continue
        if est > MAX_TASK_HOURS or act > MAX_TASK_HOURS:  # a typo or the wrong unit; one such row ruins every average
            skipped[f"over {MAX_TASK_HOURS:,} hours (a typo or the wrong unit?)"] = \
                skipped.get(f"over {MAX_TASK_HOURS:,} hours (a typo or the wrong unit?)", 0) + 1
            continue
        raw_id = re.sub(r"\s+", "", cell(row, "id")) or str(n)
        tid = raw_id if re.match(r"^[A-Za-z]+-\d+$", raw_id) else f"{id_prefix}{_slug(raw_id)}"
        if tid in seen:
            skipped["repeated id"] = skipped.get("repeated id", 0) + 1
            continue
        seen.add(tid)
        est_on, done_on = _parse_date(cell(row, "estimated_on")), _parse_date(cell(row, "completed_on"))
        if est_on is None and done_on is None:
            used_row_order = True
            est_on = date(2000, 1, 1) + timedelta(days=n)
        est_on = est_on or done_on
        done_on = done_on or est_on
        if done_on < est_on:
            skipped["completed before estimated"] = skipped.get("completed before estimated", 0) + 1
            continue
        tasks.append(HistoryTask(tid, " ".join(cell(row, "title").split())[:200] or tid,
                                 cell(row, "work_type").strip() or "unknown", cell(row, "person").strip() or "unknown",
                                 round(est, 3), round(act, 3), est_on, done_on))
    if not tasks:
        raise ImportError_("No row has both an estimate and an actual above zero. " +
                           "; ".join(f"{v} rows: {k}" for k, v in skipped.items()))
    tasks.sort(key=lambda t: (t.estimated_on, t.id))
    report = {"tasks": len(tasks), "skipped": skipped, "unit": unit, "used_row_order": used_row_order,
              "columns": {f: headers[i] for f, i in cols.items()},
              "first": tasks[0].estimated_on.isoformat(), "last": tasks[-1].completed_on.isoformat()}
    return tasks, report


def from_sip(t) -> HistoryTask:
    """A SiP task (sip.Task) as a history task."""
    return HistoryTask(f"T-{t.id}", t.summary, t.sub, t.developer, t.estimate, t.actual, t.estimated_on, t.completed_on)


# ---- Memory: load and forecast ---------------------------------------------------------------

_docs_cache: dict[str, tuple[float, list[dict]]] = {}
_DOCS_TTL = 20.0


def memory_tasks(store: MemoryStore, bank: str, fresh: bool = False) -> list[dict]:
    """Every past task in the bank, read from Hindsight's document list, oldest completion first."""
    hit = _docs_cache.get(bank)
    if hit and not fresh and time.time() - hit[0] < _DOCS_TTL:
        return hit[1]
    out = [x for d in store.documents(bank) if (x := from_tags(d["id"], d.get("tags") or []))]
    out.sort(key=lambda x: (x["done"], _natural(x["id"])))
    _docs_cache[bank] = (time.time(), out)
    return out


def forget_cache(bank: str) -> None:
    _docs_cache.pop(bank, None)


def forecast(store: MemoryStore, bank: str, *, estimate: float, person: str, estimated_on: date,
             title: str = "", actual: float | None = None, evidence: bool = True) -> dict:
    """Forecast one task from memory. `actual`, when known (a past task replayed), is returned for the reveal."""
    if estimate <= 0:
        raise ValueError("estimate must be above zero")
    target = {"person": _slug(person), "size": size_band(estimate)}
    in_memory = memory_tasks(store, bank)
    past = [x for x in in_memory if x["done"] < estimated_on]
    cls, used = pick_class(past, target, TIERS, MIN_N, LAST)
    out: dict[str, Any] = {"estimate": estimate, "person": person, "size": target["size"],
                           "estimated_on": estimated_on.isoformat(), "memory_tasks_before": len(past),
                           "memory_tasks_total": len(in_memory),
                           "tier": list(used), "class": [], "evidence": []}
    if not cls:
        out.update(expected=estimate, p_on_time=None, median_ratio=None,
                   note="Not enough past tasks in memory for this size of work yet. The estimate stands.")
    else:
        ratios = [x["ratio"] for x in cls]
        m = median(ratios)
        k = sum(1 for r in ratios if r <= ON_TIME_LIMIT)
        out["range"] = [round(estimate * quantile(ratios, RANGE[0]), 1), round(estimate * quantile(ratios, RANGE[1]), 1)]
        out.update(expected=round(estimate * m, 1), p_on_time=round(100 * on_time_chance(ratios), 1),
                   median_ratio=round(m, 3), on_time=k, n=len(cls),
                   note=("Same person, same size of work." if used == ("person", "size")
                         else "Not enough of this person's tasks of this size; using everyone's tasks of this size."))
        out["class"] = [{"id": x["id"], "estimate": x["estimate"], "actual": x["actual"], "ratio": round(x["ratio"], 2),
                         "done": x["done"].isoformat(), "person": x["person"]} for x in cls]
        if evidence:
            out["evidence"] = recall_evidence(store, bank, title or f"{target['size']} task", [x["id"] for x in cls])
    if actual is not None:
        out["actual"] = actual
        out["memory_error"] = round(abs(out["expected"] - actual), 2)
        out["estimate_error"] = round(abs(estimate - actual), 2)
    return out


def own_backtest(tasks: list[HistoryTask]) -> dict:
    """Would memory have helped this team? The same method as forecast(), replayed over the team's own tasks in
    estimate order. Each task is forecast only from the tasks completed strictly before its estimate date, so
    nothing leaks from the future. Pure arithmetic on the uploaded rows, so it is ready before Hindsight has read them.
    Tasks with fewer than MIN_N earlier matches are skipped (their estimate would stand) and counted."""
    # Same classes as pick_class(done, target, TIERS, MIN_N, LAST), kept as the last LAST ratios per key, so a
    # 20,000-row file takes seconds, not a minute (each task looks only at its own two short lists).
    by_done = sorted(tasks, key=lambda t: (t.completed_on, _natural(t.id)))
    own: dict[tuple[str, str], deque] = defaultdict(lambda: deque(maxlen=LAST))
    size: dict[str, deque] = defaultdict(lambda: deque(maxlen=LAST))
    i = 0
    rows = []
    for t in sorted(tasks, key=lambda t: (t.estimated_on, _natural(t.id))):
        while i < len(by_done) and by_done[i].completed_on < t.estimated_on:
            d = by_done[i]
            own[(d.person, d.size)].append(d.ratio)
            size[d.size].append(d.ratio)
            i += 1
        mine, everyone = own.get((t.person, t.size), ()), size.get(t.size, ())
        cls, is_own = (mine, True) if len(mine) >= MIN_N else (everyone, False)
        if len(cls) >= MIN_N:
            rows.append((t.estimate, t.actual, t.estimate * median(cls), is_own))
    n = len(rows)
    out: dict[str, Any] = {"tasks": len(tasks), "scored": n, "skipped": len(tasks) - n}
    if n:
        est = sum(abs(e - a) for e, a, _, _ in rows) / n
        mem = sum(abs(f - a) for _, a, f, _ in rows) / n
        out.update(
            estimate_mae_hours=round(est, 2), memory_mae_hours=round(mem, 2),
            change_pct=round(100 * (mem - est) / est, 1) if est else None,
            memory_closer=sum(1 for e, a, f, _ in rows if abs(f - a) < abs(e - a)),
            estimate_closer=sum(1 for e, a, f, _ in rows if abs(f - a) > abs(e - a)),
            within_25pct={"estimate": sum(1 for e, a, _, _ in rows if abs(e - a) <= 0.25 * a),
                          "memory": sum(1 for _, a, f, _ in rows if abs(f - a) <= 0.25 * a)},
            own_person_class=sum(1 for *_, own in rows if own))
    return out


_META = re.compile(r"\s*\|\s*(?:When|Involving):")


def recall_evidence(store: MemoryStore, bank: str, query: str, ids: list[str], limit: int = 6) -> list[dict]:
    """What Hindsight recalls about the class's tasks, newest first. Empty if recall fails: the numbers stand."""
    try:
        mems: list[Memory] = store.recall(bank, query, limit=limit * 2, tags=[f"task:{i}" for i in ids[-limit * 3:]])
    except Exception:  # noqa: BLE001 - evidence is shown when available; the forecast does not need it
        return []
    seen, out = set(), []
    for m in sorted(mems, key=lambda m: m.date or "", reverse=True):
        if m.text in seen:
            continue
        seen.add(m.text)
        out.append({"text": _META.split(m.text)[0].strip(), "date": m.date, "document_id": m.document_id})
        if len(out) >= limit:
            break
    return out


class Loader:
    """Queues tasks into a Hindsight bank in the background, oldest first, skipping ones already stored."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def status(self, bank: str) -> dict:
        return dict(self.jobs.get(bank, {"state": "idle"}))

    def start(self, store: MemoryStore, bank: str, tasks: list[HistoryTask], name: str) -> dict:
        with self._lock:
            job = self.jobs.get(bank)
            if job and job.get("state") == "running":
                return dict(job)
            self.jobs[bank] = {"state": "running", "total": len(tasks), "queued": 0, "skipped_existing": 0,
                               "error": None, "started": time.time()}
        threading.Thread(target=self._run, args=(store, bank, tasks, name), daemon=True).start()
        return self.status(bank)

    def _run(self, store: MemoryStore, bank: str, tasks: list[HistoryTask], name: str) -> None:
        job = self.jobs[bank]
        try:
            ensure_history_bank(store, bank, name)
            have = {d["id"] for d in store.documents(bank)} | store.queued_documents(bank)
            for t in sorted(tasks, key=lambda t: (t.completed_on, t.id)):
                if t.id in have:
                    job["skipped_existing"] += 1
                    continue
                store.retain(bank, task_text(t), context="completed task",
                             timestamp=datetime.combine(t.completed_on, datetime.min.time()),
                             document_id=t.id, tags=task_tags(t), wait=False)
                job["queued"] += 1
            job["state"] = "queued"
        except Exception as exc:  # noqa: BLE001
            job["state"], job["error"] = "failed", f"{exc.__class__.__name__}: {str(exc)[:200]}"
        finally:
            forget_cache(bank)


def ensure_history_bank(store: MemoryStore, bank: str, name: str) -> None:
    try:
        store.ensure_bank(bank, name=name, mission=HISTORY_MISSION, directives=False)
    except Exception as exc:  # noqa: BLE001
        if "exist" not in str(exc).lower() and "409" not in str(exc):
            raise

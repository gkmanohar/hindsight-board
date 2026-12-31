"""Real-data backtest on the SiP dataset: 10 years of real task estimates and actual hours.

Data: "SiP Task Effort Estimation", 2019, Dr Stephen Cullum / Software in Partnership Limited.
Licensed CC BY-NC-ND 4.0. https://github.com/Derek-Jones/SiP_dataset
backend/data/sip/ holds the original files, unchanged. This module reads them at run time.

The method below was chosen on tasks estimated in 2004-2009 (the design period) and frozen,
in git, before the first run on 2010-2014 (the test period). The test period is never used to
choose anything.

FROZEN METHOD (chosen on 2006-2009 tasks only; frozen before any run on 2010-2014)
  Memory holds every task completed before the new task was estimated, in time order.
  Class: the 30 most recent past tasks by the same developer in the same size band of estimate
         (<=2h, <=8h, <=24h, >24h). Fewer than 3: the 30 most recent tasks in that size band.
         Fewer than 3 again: the estimate stands.
  Expected hours = estimate × median(actual ÷ estimate) of the class.
  On-time chance = (k + 1) ÷ (n + 2), k of n class tasks at or under 115% of estimate.
Primary measure, fixed before the test: mean absolute error in hours against the developer's estimate.
Secondary: Brier score of the on-time chance, against the company rate.
Design-period result (2006-2009, 1,972 tasks): hours error 6.25 -> 5.43; Brier 0.219 -> 0.214;
tasks within 25% of actual 890 -> 849 (the estimate is often exactly right, and a correction moves it).
Baselines
  Estimate: the developer's own estimate. Its implied on-time chance is 100%.
  Company rate: on-time chance from the last 300 completed tasks, any type.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from .forecast_math import ON_TIME_LIMIT, median, on_time_chance, pick_class

DATA = Path(__file__).resolve().parent.parent / "data" / "sip"
ATTRIBUTION = ("SiP Task Effort Estimation, 2019, Dr Stephen Cullum / Software in Partnership Limited. "
               "CC BY-NC-ND 4.0. https://github.com/Derek-Jones/SiP_dataset")

TEST_FROM_YEAR = 2010
TIERS = (("developer", "size"), ("size",))
LAST = 30
MIN_N = 3
COMPANY_WINDOW = 300


def size_band(hours: float) -> str:
    return "<=2h" if hours <= 2 else "<=8h" if hours <= 8 else "<=24h" if hours <= 24 else ">24h"


@dataclass(frozen=True)
class Task:
    id: str
    summary: str
    project: str
    category: str
    sub: str
    developer: str
    estimate: float
    actual: float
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


def _day(text: str) -> date:
    return datetime.strptime(text, "%d-%b-%y").date()


def load(data_dir: Path = DATA) -> list[Task]:
    """Finished tasks with a positive estimate, a positive actual and all dates, in estimate order."""
    info = {}
    with open(data_dir / "Sip-task-info.csv", encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            info[r["TaskNumber"]] = r
    tasks, seen = [], set()
    with open(data_dir / "est-act-dates.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            # A task has one row per developer who worked on it; the task's hours repeat on each row.
            if r["TaskNumber"] in seen:
                continue
            seen.add(r["TaskNumber"])
            t = info.get(r["TaskNumber"])
            if not t or t["StatusCode"] != "FINISHED":
                continue
            try:
                est, act = float(t["HoursEstimate"]), float(t["HoursActual"])
                estimated_on, completed_on = _day(r["EstimateOn"]), _day(r["CompletedOn"])
            except (ValueError, KeyError):
                continue
            if est <= 0 or act <= 0 or completed_on < estimated_on:
                continue
            tasks.append(Task(t["TaskNumber"], " ".join(t["Summary"].split()), t["ProjectCode"], t["Category"],
                              t["SubCategory"], t["DeveloperID"], est, act, estimated_on, completed_on))
    tasks.sort(key=lambda x: (x.estimated_on, int(x.id)))
    return tasks


def forecast(task: Task, past: list[Task]) -> dict:
    """The frozen method for one task, from the tasks completed before it was estimated (time order)."""
    cls, used = pick_class(past, task, TIERS, MIN_N, LAST, key=lambda t, f: t.field(f))
    if not cls:
        return {"expected": task.estimate, "p_on_time": None, "class": [], "tier": ()}
    ratios = [t.ratio for t in cls]
    return {"expected": round(task.estimate * median(ratios), 2), "p_on_time": on_time_chance(ratios),
            "class": [t.id for t in cls], "tier": used, "median_ratio": round(median(ratios), 3)}


def company_rate(past: list[Task]) -> float:
    recent = past[-COMPANY_WINDOW:]
    return on_time_chance([t.ratio for t in recent])


def walk(tasks: list[Task], start_year: int = TEST_FROM_YEAR) -> Iterator[tuple[Task, list[Task]]]:
    """Each task estimated in or after start_year, with the tasks completed strictly before its estimate date.
    Strictly before: a task completed the same day is not yet known, so nothing leaks from the future."""
    by_completion = sorted(tasks, key=lambda t: (t.completed_on, int(t.id)))
    done: list[Task] = []
    i = 0
    for task in tasks:
        if task.estimated_on.year < start_year:
            continue
        while i < len(by_completion) and by_completion[i].completed_on < task.estimated_on:
            done.append(by_completion[i])
            i += 1
        yield task, done


def score(rows: list[dict]) -> dict:
    """rows: estimate, actual, expected, p_mem, p_company. Errors in hours and in percent of the actual."""
    def pct(f, a):
        return abs(f - a) / a
    n = len(rows)
    out = {"tasks": n}
    for name, k in (("estimate", "estimate"), ("memory", "expected")):
        out[name] = {
            "mae_hours": round(sum(abs(r[k] - r["actual"]) for r in rows) / n, 2),
            "median_pct_error": round(100 * median(pct(r[k], r["actual"]) for r in rows), 1),
            "within_25pct": sum(1 for r in rows if pct(r[k], r["actual"]) <= 0.25),
            "mean_abs_log_error": round(sum(abs(math.log(r["actual"] / r[k])) for r in rows) / n, 3),
        }
    on = [1.0 if r["actual"] <= ON_TIME_LIMIT * r["estimate"] else 0.0 for r in rows]
    out["brier"] = {
        "estimate_says_on_time": round(sum((1 - o) ** 2 for o in on) / n, 3),
        "company_rate": round(sum((r["p_company"] - o) ** 2 for r, o in zip(rows, on)) / n, 3),
        "memory": round(sum((r["p_mem"] - o) ** 2 for r, o in zip(rows, on)) / n, 3),
    }
    out["memory_better_tasks"] = sum(1 for r in rows if abs(r["expected"] - r["actual"]) < abs(r["estimate"] - r["actual"]))
    out["memory_worse_tasks"] = sum(1 for r in rows if abs(r["expected"] - r["actual"]) > abs(r["estimate"] - r["actual"]))
    return out


def backtest(tasks: list[Task] | None = None, start_year: int = TEST_FROM_YEAR, end_year: int | None = None) -> dict:
    tasks = tasks if tasks is not None else load()
    rows = []
    for task, past in walk(tasks, start_year):
        if end_year is not None and task.estimated_on.year > end_year:
            break
        f = forecast(task, past)
        p_company = company_rate(past) if past else 0.5
        rows.append({"id": task.id, "estimated_on": task.estimated_on.isoformat(), "sub": task.sub, "size": task.size,
                     "estimate": task.estimate, "actual": task.actual, "expected": f["expected"],
                     "p_mem": f["p_on_time"] if f["p_on_time"] is not None else p_company, "p_company": p_company,
                     "class_size": len(f["class"]), "tier": "+".join(f["tier"]) or "none"})
    return {"period": f"{start_year}-{end_year or 'end'}", "summary": score(rows), "rows": rows,
            "method": {"tiers": TIERS, "last": LAST, "min_n": MIN_N, "on_time_limit": ON_TIME_LIMIT},
            "attribution": ATTRIBUTION}


# ---- Memory text: how one SiP task is written into Hindsight ----------------------------------

def task_text(t: Task) -> str:
    return (f"Task T-{t.id} ({t.sub}, {t.category}, project {t.project}): {t.summary}. "
            f"Estimated on {t.estimated_on.isoformat()} at {t.estimate:g} hours ({t.size} size band). "
            f"Completed on {t.completed_on.isoformat()} after {t.actual:g} hours "
            f"(slip ratio {t.ratio:.2f}x).")


def task_tags(t: Task) -> list[str]:
    return [f"task:T-{t.id}", f"work:{t.sub.lower().replace(' ', '-')}", f"size:{t.size}", f"project:{t.project.lower()}"]

"""What of the real SiP company goes into Hindsight for the demo, chosen by fixed rules that never look at outcomes.

Targets: the most recent 2014 tasks over 8 hours, one per developer (at most 4). The board forecasts them
from memory as if on their estimate date, then reveals what really happened.
Memory: each target's class, plus what a new task typed in the demo needs: the 30 most recent tasks of the
most active developer (2013 on) in each size band, and the 30 most recent tasks of each size band.
That is 125 tasks: one free-plan Groq day. (The 4 most active developers would need 312, two days, and the
most active developer did 302 of the 323 tasks estimated from 2013 on.)
"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from functools import lru_cache

from . import sip
from .forecast_math import RANGE, evidence_strength, quantile
from .history import HistoryTask, from_sip

BANK = "history-sip"
NAME = "SiP (real company, 2004-2014)"
BANDS = ("<=2h", "<=8h", "<=24h", ">24h")
DEMO_PEOPLE = 1  # developers offered for a new task typed in the demo


@lru_cache(maxsize=1)
def tasks() -> tuple[sip.Task, ...]:
    return tuple(sip.load())


def targets() -> list[sip.Task]:
    picked, devs = [], set()
    for t, _past in reversed(list(sip.walk(list(tasks()), 2014))):
        if t.estimate > 8 and t.developer not in devs:
            picked.append(t)
            devs.add(t.developer)
        if len(picked) == 4:
            break
    return sorted(picked, key=lambda t: t.estimated_on)


def as_of() -> date:
    """The day after the last task completed: a new task typed in the demo is estimated on this day."""
    return max(t.completed_on for t in tasks()) + timedelta(days=1)


def active_developers(n: int = DEMO_PEOPLE) -> list[str]:
    return [d for d, _ in Counter(t.developer for t in tasks() if t.estimated_on.year >= 2013).most_common(n)]


def selection() -> list[HistoryTask]:
    all_tasks = list(tasks())
    need: set[str] = set()
    walk = {t.id: past for t, past in sip.walk(all_tasks, 2014)}
    for t in targets():
        need |= set(sip.forecast(t, walk[t.id])["class"])
    done = sorted(all_tasks, key=lambda x: (x.completed_on, int(x.id)))
    for dev in active_developers():
        for band in BANDS:
            need |= {x.id for x in [x for x in done if x.developer == dev and x.size == band][-30:]}
    for band in BANDS:
        need |= {x.id for x in [x for x in done if x.size == band][-30:]}
    return [from_sip(t) for t in done if t.id in need]


def target_view(t: sip.Task) -> dict:
    return {"id": f"T-{t.id}", "title": t.summary, "work_type": t.sub, "person": t.developer, "estimate": t.estimate,
            "estimated_on": t.estimated_on.isoformat()}


def range_coverage(start_year: int, end_year: int) -> dict:
    """How often the likely range (10th to 90th percentile of the class's ratios) contained the real hours.
    Added after the method was frozen, so it is reported for the design years and the test years side by side."""
    n = inside = 0
    for t, past in sip.walk(list(tasks()), start_year):
        if t.estimated_on.year > end_year:
            break
        ids = set(sip.forecast(t, past)["class"])
        ratios = [x.ratio for x in past if x.id in ids]
        if len(ratios) < sip.MIN_N:
            continue
        n += 1
        inside += t.estimate * quantile(ratios, RANGE[0]) <= t.actual <= t.estimate * quantile(ratios, RANGE[1])
    return {"tasks": n, "inside": inside, "pct": round(100 * inside / n, 1) if n else None}


def strength_check(start_year: int, end_year: int) -> dict:
    """How far off the frozen forecast was at each evidence-strength level. Levels were fixed on 2006-2009,
    so the 2010-2014 figures are a check on tasks the rule never saw."""
    acc: dict[str, list[tuple[float, float, float]]] = {}
    for t, past in sip.walk(list(tasks()), start_year):
        if t.estimated_on.year > end_year:
            break
        f = sip.forecast(t, past)
        level = evidence_strength(len(f["class"]), tuple(f["tier"]) == ("developer", "size"))
        acc.setdefault(level, []).append((f["expected"], t.actual, t.estimate))
    out = {}
    for level in ("strong", "medium", "weak", "none"):
        rows = acc.get(level, [])
        if rows:
            out[level] = {"tasks": len(rows), "mae_hours": round(sum(abs(f - a) for f, a, _ in rows) / len(rows), 1),
                          "within_25pct": round(100 * sum(abs(f - a) <= 0.25 * a for f, a, _ in rows) / len(rows), 1)}
    return out


def curve(bucket: int = 50) -> dict:
    """The frozen method over all 865 test tasks, in date order: running mean hours error, estimate against memory.
    Computed at run time from the original data files (their license allows no modified copy in the repo)."""
    result = sip.backtest(list(tasks()))
    rows, points, e_sum, m_sum = result["rows"], [], 0.0, 0.0
    for i, r in enumerate(rows, 1):
        e_sum += abs(r["estimate"] - r["actual"])
        m_sum += abs(r["expected"] - r["actual"])
        if i % bucket == 0 or i == len(rows):
            points.append({"n": i, "date": r["estimated_on"], "estimate": round(e_sum / i, 2), "memory": round(m_sum / i, 2)})
    return {"summary": result["summary"], "points": points, "attribution": sip.ATTRIBUTION, "frozen_in_commit": "887e0f5",
            "range_coverage": {"design": range_coverage(2006, 2009), "test": range_coverage(sip.TEST_FROM_YEAR, 2014)},
            "strength_check": {"design": strength_check(2006, 2009), "test": strength_check(sip.TEST_FROM_YEAR, 2014)}}

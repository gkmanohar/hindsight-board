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
    return {"summary": result["summary"], "points": points, "attribution": sip.ATTRIBUTION, "frozen_in_commit": "887e0f5"}

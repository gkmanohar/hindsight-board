"""Forecast diary and evidence strength, tested on the real SiP data before anything goes on screen.

Forecast diary: the agent keeps each forecast it made and, once the task is done, its error.
Before a new forecast it reads its own recent entries for the same kind of work and corrects by

    correction = median(actual / forecast)      over the last DIARY_LAST entries (at least DIARY_MIN)

An entry is readable only once its task finished strictly before the new task was estimated: no leakage.

Evidence strength: with equal weights, n_eff = (sum w)^2 / sum w^2 = n, the number of matching tasks.
This script measures how the error changes with n and with the class tier, to set the strength levels.

Protocol: choose on 2006-2009 (design) only, then run the chosen rule once on 2010-2014 (test).

    python scripts/diary_backtest.py            # design period only
    python scripts/diary_backtest.py --test     # also the test period, for the rule chosen on design
"""
import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import sip  # noqa: E402
from app.forecast_math import median  # noqa: E402

DIARY_LAST = 10
DIARY_MIN = 5
SCOPES = {
    "size": lambda t: t.size,                       # same size band
    "person+size": lambda t: (t.developer, t.size),  # same person and size band
    "all": lambda t: "all",                          # every earlier forecast
}


def run(tasks, start_year=2004):
    """Frozen forecast for every task from start_year, with the diary entries each forecast could read."""
    rows = []
    for task, past in sip.walk(tasks, start_year):
        f = sip.forecast(task, past)
        rows.append({"t": task, "f": f["expected"], "n": len(f["class"]), "tier": "+".join(f["tier"]) or "none"})
    return rows


def with_diary(rows, scope, last=None, min_n=None, lean=False):
    """Add the corrected forecast. Diary = earlier rows whose task completed before this task's estimate date.
    lean=True corrects only when at least 8 of the last 10 entries erred the same way (a steady lean)."""
    last, min_n = last or DIARY_LAST, min_n or DIARY_MIN
    key = SCOPES[scope]
    by_done = sorted(rows, key=lambda r: (r["t"].completed_on, int(r["t"].id)))
    diary: dict = {}
    i = 0
    out = []
    for r in rows:  # estimate order
        while i < len(by_done) and by_done[i]["t"].completed_on < r["t"].estimated_on:
            d = by_done[i]
            diary.setdefault(key(d["t"]), []).append(d["t"].actual / d["f"])
            i += 1
        entries = diary.get(key(r["t"]), [])[-last:]
        c = median(entries) if len(entries) >= min_n else 1.0
        if lean and not (len(entries) >= 10 and max(sum(v > 1 for v in entries[-10:]), sum(v < 1 for v in entries[-10:])) >= 8):
            c = 1.0
        out.append({**r, "c": c, "fc": r["f"] * c, "entries": len(entries)})
    return out


def scores(rows, fkey):
    n = len(rows)
    err = [abs(r[fkey] - r["t"].actual) for r in rows]
    pct = [abs(r[fkey] - r["t"].actual) / r["t"].actual for r in rows]
    return {"tasks": n, "mae": round(sum(err) / n, 3), "median_abs_err": round(median(err), 2),
            "within25": sum(1 for p in pct if p <= 0.25), "median_pct": round(100 * median(pct), 1)}


def period(rows, a, b):
    return [r for r in rows if a <= r["t"].estimated_on.year <= b]


def strength_table(rows):
    """Error by class size and tier: how much to trust a forecast with n matches."""
    buckets = [(0, 0), (1, 2), (3, 5), (6, 9), (10, 14), (15, 19), (20, 30)]
    print(f"\n{'matches':<10}{'tier':<18}{'tasks':>6}{'median |log err|':>18}{'within 25%':>12}")
    for tier in ("developer+size", "size", "none"):
        for lo, hi in buckets:
            sel = [r for r in rows if r["tier"] == tier and lo <= r["n"] <= hi]
            if len(sel) < 20:
                continue
            le = median(abs(math.log(r["t"].actual / r["f"])) for r in sel)
            w = sum(1 for r in sel if abs(r["f"] - r["t"].actual) <= 0.25 * r["t"].actual) / len(sel)
            print(f"{f'{lo}-{hi}':<10}{tier:<18}{len(sel):>6}{le:>18.3f}{100 * w:>11.1f}%")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="also report 2010-2014 for the rule chosen on design")
    a = ap.parse_args()
    tasks = sip.load()
    rows = run(tasks)
    design = (2006, 2009)
    print(f"Design period {design[0]}-{design[1]}: frozen method vs frozen method + diary correction")
    print(f"(diary: last {DIARY_LAST} entries of the same scope, at least {DIARY_MIN}, entries known before the estimate)\n")
    base = scores(period(rows, *design), "f")
    print(f"{'frozen method':<22}{base}")
    best = None
    variants = [(f"last {DIARY_LAST}, min {DIARY_MIN}", {}), ("last 30, min 10", {"last": 30, "min_n": 10}),
                ("steady lean only", {"lean": True})]
    for label, kw in variants:
        for scope in SCOPES:
            d = period(with_diary(rows, scope, **kw), *design)
            s = scores(d, "fc")
            changed = sum(1 for r in d if r["c"] != 1.0)
            print(f"+ diary, {label}, {scope:<12}{s}  changed {changed}, median correction {median(r['c'] for r in d):.3f}")
            if best is None or s["mae"] < best[2]["mae"]:
                best = (scope, kw, s)
    print(f"\nBest on design: {best[0]} {best[1]} (MAE {best[2]['mae']} vs {base['mae']} without the diary)")
    strength_table(period(rows, *design))
    if a.test and best[2]["mae"] >= base["mae"]:
        print("\nThe diary was worse than the plain method on the design years, so it is not run on the test years.")
    elif a.test:
        t = (2010, 2014)
        print(f"\nTest period {t[0]}-{t[1]}, run once with the rule chosen on design ({best[0]}):")
        print(f"{'frozen method':<22}{scores(period(rows, *t), 'f')}")
        print(f"{'+ diary, ' + best[0]:<22}{scores(period(with_diary(rows, best[0], **best[1]), *t), 'fc')}")


if __name__ == "__main__":
    main()

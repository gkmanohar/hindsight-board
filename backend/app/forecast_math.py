"""The reference-class arithmetic, shared by the board (agents.py) and the real-data backtest (sip.py).

expected = estimate × median slip ratio of the matching past items
on-time chance = (k + 1) ÷ (n + 2), with k of the n matches within ON_TIME_LIMIT of their estimate
"""
from __future__ import annotations

from typing import Callable, Iterable, Sequence

ON_TIME_LIMIT = 1.15  # actual ÷ estimate at or below this counts as on time

# Evidence strength. With equal weights, n_eff = (Σw)² ÷ Σw² = n, the number of matching past items.
# Levels fixed on the SiP design years (2006-2009), then checked once on 2010-2014 (scripts/diary_backtest.py):
# strong = at least STRONG_N of the same person's items of this size; medium = at least STRONG_N from everyone.
STRONG_N = 20


def evidence_strength(n: int, own: bool) -> str:
    """"strong", "medium", "weak" or "none" for a class of n matches; own = the matches are the same person's."""
    if n <= 0:
        return "none"
    if n >= STRONG_N:
        return "strong" if own else "medium"
    return "weak"


def median(values: Iterable[float]) -> float:
    """The middle value (mean of the two middle values for an even count). One wild outlier cannot move it."""
    vals = sorted(values)
    if not vals:
        raise ValueError("median of no values")
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


RANGE = (0.1, 0.9)  # likely range: 10th to 90th percentile of past actual ÷ estimate


def quantile(values: Sequence[float], p: float) -> float:
    """Linear interpolation between order statistics (the usual 'type 7' quantile). quantile(xs, 0.5) is the median."""
    xs = sorted(values)
    if not xs:
        raise ValueError("quantile of no values")
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def on_time_chance(ratios: Sequence[float], limit: float = ON_TIME_LIMIT) -> float:
    """Laplace's rule of succession: (k + 1) ÷ (n + 2). Keeps a small sample away from 0 and 1."""
    k = sum(1 for r in ratios if r <= limit)
    return (k + 1) / (len(ratios) + 2)


def pick_class(past: Sequence[dict], target: dict, tiers: Sequence[Sequence[str]],
               min_n: int, last: int | None = None,
               key: Callable[[dict, str], object] = lambda d, f: d.get(f)) -> tuple[list[dict], tuple[str, ...]]:
    """The first tier whose matches number at least min_n. A tier is a list of fields that must equal
    the target's. `past` is in time order; with `last`, only the most recent matches count.
    Returns ([], ()) when no tier has enough matches."""
    for fields in tiers:
        match = [p for p in past if all(key(p, f) == key(target, f) for f in fields)]
        if last:
            match = match[-last:]
        if len(match) >= min_n:
            return match, tuple(fields)
    return [], ()

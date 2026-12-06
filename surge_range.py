"""
surge_range.py — SUB-LAYER 11.6, RANGE POSITIONING (owner's order of 6 Dec 16:17 IST, gap 2). Pure functions of one symbol's bars; context fields only, no gate and no score.

The same breakout means different things at 20% and at 95% of the 52-week range. Fields: range_position_52w / _20d / _60d (0-100: where the close sits between the low and the high of that window),
distance_from_52w_low_pct (how far above the low), distance_from_52w_high_pct (how far below the high), range_label (the card text) and setup_archetype:
  fresh_reversal            52w position < 30 and the close has reclaimed the 200-day average (it was below it within the last 20 sessions)
  mid_range_breakout        30-70
  late_stage_continuation   above 90 up to 95
  at_range_high             above 95 (exhaustion risk: read it with the exhaustion gate)
  None                      70-90, and below 30 without a 200-day reclaim: the order names no archetype for these and none is invented.
spring_reclaim belongs to the reversal sub-layer (11.4), not built yet. The 52-week low and high are the bars' own rolling extremes (252 sessions, min 100).
"""
from __future__ import annotations

import numpy as np

RECLAIM_LOOK = 20
LABEL = {"fresh_reversal": "fresh reversal — attractive", "mid_range_breakout": "mid-range breakout", "late_stage_continuation": "late-stage continuation", "at_range_high": "at the range high, exhaustion risk"}


def _r(x, nd=1):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _pos(b, j: int, n: int):
    lo = j - n + 1
    if lo < 0:
        return None
    hi, lw = float(np.max(b.h[lo:j + 1])), float(np.min(b.l[lo:j + 1]))
    return 100.0 * (float(b.c[j]) - lw) / (hi - lw) if hi > lw else None


def archetype(pos52, reclaiming: bool):
    if pos52 is None:
        return None
    if pos52 > 95:
        return "at_range_high"
    if pos52 > 90:
        return "late_stage_continuation"
    if 30 <= pos52 <= 70:
        return "mid_range_breakout"
    if pos52 < 30 and reclaiming:
        return "fresh_reversal"
    return None


def assess(b, j: int) -> dict:
    c = float(b.c[j])
    hi, lo = float(b.high52[j]) if not np.isnan(b.high52[j]) else None, float(b.low52[j]) if not np.isnan(b.low52[j]) else None
    p52 = 100.0 * (c - lo) / (hi - lo) if hi is not None and lo is not None and hi > lo else None
    reclaiming = bool(j >= 200 + RECLAIM_LOOK and not np.isnan(b.sma200[j]) and c > b.sma200[j] and np.any(b.c[j - RECLAIM_LOOK:j] < b.sma200[j - RECLAIM_LOOK:j]))
    arch = archetype(p52, reclaiming)
    out = {"range_position_52w": _r(p52), "range_position_20d": _r(_pos(b, j, 20)), "range_position_60d": _r(_pos(b, j, 60)),
           "distance_from_52w_low_pct": _r(100.0 * (c / lo - 1.0)) if lo else None, "distance_from_52w_high_pct": _r(100.0 * (1.0 - c / hi)) if hi else None, "setup_archetype": arch}
    out["range_label"] = (f"Range: {p52:.0f}% of the 52-week range" + (f" ({LABEL[arch]})" if arch else "")) if p52 is not None else None
    return out

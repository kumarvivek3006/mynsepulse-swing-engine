"""
surge_pivot_detector.py — R-142 N-N PIVOTS, NON-REPAINTING (owner's order of 23 Dec 2026, Section 0.5). Research module.
A pivot high at bar B: high[B] > every high of B-N..B-1 and of B+1..B+N. It is confirmed at the close of B+N and usable at bar T only if B+N <= T.
"""
from __future__ import annotations

import numpy as np


def pivots(x: np.ndarray, n: int, kind: str) -> np.ndarray:
    """Bars B that are N-N pivots (highs: kind 'high' on the highs; lows: 'low' on the lows). Strict inequalities, as the order says."""
    x = np.asarray(x, float)
    out = []
    for b in range(n, len(x) - n):
        w = np.r_[x[b - n:b], x[b + 1:b + n + 1]]
        if (kind == "high" and x[b] > w.max()) or (kind == "low" and x[b] < w.min()):
            out.append(b)
    return np.array(out, dtype=int)


class Pivots:
    """Confirmed pivots of one symbol: swing (5-5) and internal (3-3) highs and lows."""

    def __init__(self, b):
        self.n = {"swing": 5, "internal": 3}
        self.p = {(lvl, k): pivots(b.h if k == "high" else b.l, self.n[lvl], k) for lvl in self.n for k in ("high", "low")}

    def usable(self, lvl: str, kind: str, t: int) -> np.ndarray:
        """Pivot bars usable at bar t (B + N <= t), oldest first."""
        p = self.p[(lvl, kind)]
        return p[p + self.n[lvl] <= t]

    def last(self, lvl: str, kind: str, t: int, before: int | None = None):
        """The most recent usable pivot bar at t (and with B < before, if given), or None."""
        p = self.usable(lvl, kind, t)
        if before is not None:
            p = p[p < before]
        return int(p[-1]) if len(p) else None

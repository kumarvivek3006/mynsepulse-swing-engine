"""N-N pivots, non-repainting: a pivot at bar B is confirmed at the close of B + N and usable at evaluation bar T only when B + N <= T."""
from __future__ import annotations
import numpy as np
from .definitions import SWING_N, INTERNAL_N


def pivots(x: np.ndarray, n: int, kind: str) -> np.ndarray:
    """Bars B with x[B] strictly above (high) / below (low) every bar in B-n..B+n."""
    out = []
    for B in range(n, len(x) - n):
        w = np.r_[x[B - n:B], x[B + 1:B + n + 1]]
        if (kind == "high" and np.all(x[B] > w)) or (kind == "low" and np.all(x[B] < w)):
            out.append(B)
    return np.array(out, dtype=int)


class Pivots:
    """Swing (5-5) and internal (3-3) pivot highs and lows of one symbol's bars."""

    def __init__(self, b):
        self.n = {"swing": SWING_N, "internal": INTERNAL_N}
        self.p = {(lvl, k): pivots(b.h if k == "high" else b.l, n, k) for lvl, n in self.n.items() for k in ("high", "low")}

    def usable(self, lvl: str, kind: str, t: int) -> np.ndarray:
        a = self.p[(lvl, kind)]
        return a[a + self.n[lvl] <= t]

    def last(self, lvl: str, kind: str, t: int, before: int | None = None) -> int | None:
        a = self.usable(lvl, kind, t)
        if before is not None:
            a = a[a < before]
        return int(a[-1]) if len(a) else None

    def confirmed_at(self, lvl: str, B: int) -> int:
        return B + self.n[lvl]

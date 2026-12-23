"""N-N pivots, non-repainting: a pivot at bar B is confirmed at the close of B + N and usable at evaluation bar T only when B + N <= T."""
from __future__ import annotations
import numpy as np
from .definitions import SWING_N, INTERNAL_N


def pivots(x: np.ndarray, n: int, kind: str, plateau: bool = False) -> np.ndarray:
    """Bars B with x[B] strictly above (high) / below (low) every bar in B-n..B+n.
    plateau=True (R-163, SURGE_UNIFIED): equal highs / lows count. B is a pivot when it is strictly above every bar of B-n..B-1 and at or above every bar of B+1..B+n,
    so a flat top or a double top inside the window gives ONE pivot (its first bar), as `e2_core.swing_points` already does on the Swing Desk."""
    out = []
    for B in range(n, len(x) - n):
        left, right = x[B - n:B], x[B + 1:B + n + 1]
        if plateau:
            if (kind == "high" and np.all(x[B] > left) and np.all(x[B] >= right)) or (kind == "low" and np.all(x[B] < left) and np.all(x[B] <= right)):
                out.append(B)
            continue
        w = np.r_[left, right]
        if (kind == "high" and np.all(x[B] > w)) or (kind == "low" and np.all(x[B] < w)):
            out.append(B)
    return np.array(out, dtype=int)


class Pivots:
    """Swing (5-5) and internal (3-3) pivot highs and lows of one symbol's bars."""

    def __init__(self, b, plateau: bool | None = None):
        if plateau is None:
            from .unified import on as _unified_on
            plateau = _unified_on()
        self.plateau = bool(plateau)
        self.n = {"swing": SWING_N, "internal": INTERNAL_N}
        self.p = {(lvl, k): pivots(b.h if k == "high" else b.l, n, k, self.plateau) for lvl, n in self.n.items() for k in ("high", "low")}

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

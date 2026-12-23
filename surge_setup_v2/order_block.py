"""SETUP 2 ORDER_BLOCK: the last down-close bar before a displacement impulse; price returns into it and reacts."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio, avg_body20, candle, armed, forming

NAME = "ORDER_BLOCK"


def find_ob(b, t: int):
    """Most recent strict order block whose impulse ended before t, within 20 bars: (B, impulse_end, impulse_high) or None."""
    for B in range(t - 2, max(21, t - 20) - 1, -1):
        if not b.c[B] < b.o[B]:
            continue
        atr = b.atr14[B]
        if not fin(atr) or atr <= 0:
            continue
        for e in range(B + 1, min(B + 3, t - 1) + 1):
            ih = float(np.max(b.h[B + 1:e + 1]))
            if ih - b.l[B] >= 2.0 * atr and any(b.h[j] - b.l[j] >= 1.2 * atr for j in range(B + 1, e + 1)) and all(b.c[j] > b.o[j] for j in range(B + 1, e + 1)):
                return B, e, ih
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    f = find_ob(b, t)
    if f is None:
        return None
    B, e, ih = f
    from . import unified as U
    if U.on():                                                                           # R-163 (audit R5): the impulse must break the last swing high before the block (displacement + BOS)
        prev = [int(k) for k in P.usable("swing", "high", B) if k < B]
        if not prev or not ih > float(b.h[prev[-1]]):
            return None
    lo, hi = float(b.l[B]), float(b.h[B])
    inv = lo - 0.5 * float(atr)                                                         # the stop uses the setup-bar ATR, like every other setup
    if any(b.c[j] < inv for j in range(e + 1, t)):
        return None
    ab = avg_body20(b, B); vr = vol_ratio(b, B)
    ob_ok = bool(ab and abs(b.c[B] - b.o[B]) >= 0.5 * ab and vr is not None and vr >= 1.2)
    earlier = [j for j in range(e + 1, t) if b.l[j] <= hi]
    if earlier:
        return None                                                                    # the first return already happened: one reaction per block
    if not b.l[t] <= hi:
        return forming(NAME, t, f"return into the order block {lo:.2f}-{hi:.2f}", zone=(lo, hi), ob_bar=B)
    prior = [float(b.h[k]) for k in P.usable("swing", "high", t) if k < B and b.h[k] > ih]
    t1 = min(prior) if prior else ih + (ih - lo)
    checks = {"trigger": True, "volume": ob_ok, "close_quality": close_top(b, t, 0.30), "candle": candle(b, t, atr) is not None, "hold": bool(b.c[t] > inv), "ob_volume_ratio": vr}
    return armed(NAME, b, t, inv, t1, "prior swing high above the impulse" if prior else "measured move", (lo, ih), inv, checks, (lo + hi) / 2.0, zone=(lo, hi), ob_bar=B)

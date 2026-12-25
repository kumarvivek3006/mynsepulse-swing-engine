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


def blocks(b, t: int, lookback: int):
    """Strict order blocks whose impulse ended before t, most recent first, within `lookback` bars: (B, impulse_end, impulse_high). Same block rule as find_ob."""
    for B in range(t - 2, max(21, t - lookback) - 1, -1):
        if not b.c[B] < b.o[B]:
            continue
        atr = b.atr14[B]
        if not fin(atr) or atr <= 0:
            continue
        for e in range(B + 1, min(B + 3, t - 1) + 1):
            ih = float(np.max(b.h[B + 1:e + 1]))
            if ih - b.l[B] >= 2.0 * atr and any(b.h[j] - b.l[j] >= 1.2 * atr for j in range(B + 1, e + 1)) and all(b.c[j] > b.o[j] for j in range(B + 1, e + 1)):
                yield B, e, ih
                break


def evaluate_v2(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has ORDER_BLOCK; review R-189): the same block (displacement + break of the prior swing high), first return within 20 bars of the
    block, then a reversal bar inside / at the block within 5 sessions of the return, closing at or above the block low (shared pullback-and-turn step,
    zone top = the block high). Stop: under the lower of the block low and the pullback low - 0.5 ATR. Volume: the displacement bars (>= 1.5x), where the
    order-flow theory puts it, instead of the block candle."""
    from . import retest as RT
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for B, e, ih in blocks(b, t, 40):
        prev = [int(k) for k in P.usable("swing", "high", B) if k < B]
        if not prev or not ih > float(b.h[prev[-1]]):
            continue
        lo, hi = float(b.l[B]), float(b.h[B]); aB = float(b.atr14[B])
        r = RT.run(b, t, e, lo, aB, top=hi, min_pull_atr=0.0, hold_atr=0.0, start=e + 1, touch_by=B + 20)
        if r["state"] in ("dead", "new_structure", "stale", "expired"):
            continue
        if r["state"] == "done":
            return None
        if r["state"] == "wait_zone" and t > B + 20:
            continue
        inv = lo - 0.5 * aB
        if r["state"] in ("wait_zone", "wait_rev"):
            what = "return into" if r["state"] == "wait_zone" else "a reversal candle in"
            return forming(NAME, t, f"{what} the order block {lo:.2f}-{hi:.2f}", zone=(lo, hi), ob_bar=B, rt_floor=round(inv, 4), **RT.forming_fields(r))
        disp = max((vol_ratio(b, j) or 0.0) for j in range(B + 1, e + 1))
        prior = [float(b.h[k]) for k in P.usable("swing", "high", t) if k < B and b.h[k] > ih]
        t1 = min(prior) if prior else ih + (ih - lo)
        stop = min(r["stop"], inv)
        checks = {"trigger": True, "volume": bool(disp >= 1.5), "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True,
                  "displacement_volume_ratio": round(disp, 3), "reversal": r["rev"]}
        return armed(NAME, b, t, stop, t1, "prior swing high above the impulse" if prior else "measured move", (lo, ih), inv, checks, (lo + hi) / 2.0, zone=(lo, hi), ob_bar=B,
                     reversal=r["rev"], stop_basis="the lower of the block low and the pullback low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    from . import unified as _U
    if _U.fix_on(NAME):
        return evaluate_v2(b, t, P, x)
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

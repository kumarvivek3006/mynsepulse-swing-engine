"""SETUP 3 LIQUIDITY_SWEEP: a confirmed 5-5 swing low is swept (at most 1.5 ATR deep) and reclaimed by a close within 0-3 bars."""
from __future__ import annotations
from .definitions import fin, close_top, vol_ratio, candle, armed, forming, nearest_pivot_high_above

NAME = "LIQUIDITY_SWEEP"


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    B = P.last("swing", "low", t)
    if B is None or P.confirmed_at("swing", B) < t - 20:
        return None
    sl = float(b.l[B])
    sweeps = [k for k in range(max(P.confirmed_at("swing", B) + 1, t - 3), t + 1) if b.l[k] < sl]
    if not sweeps:
        return None
    s = sweeps[0]
    if any(b.l[k] < sl for k in range(P.confirmed_at("swing", B) + 1, s)):
        return None                                                                    # an older sweep of the same low: not fresh
    low = float(min(b.l[s:t + 1]))
    if sl - low > 1.5 * float(b.atr14[s]):
        return None
    if any(b.c[k] > sl for k in range(s, t)):
        return None                                                                    # already reclaimed earlier
    if not b.c[t] > sl:
        return forming(NAME, t, f"a close back above the swept low {sl:.2f} within 3 bars of the sweep", level=sl, sweep_bar=s)
    vr = max([v for v in (vol_ratio(b, s), vol_ratio(b, t)) if v is not None] or [0.0])
    hp = P.last("swing", "high", t, before=s)
    H = float(b.h[hp]) if hp is not None else float(max(b.h[max(0, s - 20):s]))
    checks = {"trigger": True, "volume": bool(vr >= 1.2), "close_quality": close_top(b, t, 0.30), "candle": candle(b, t, atr) is not None, "hold": bool(b.c[t] > sl), "volume_ratio": vr}
    t1 = nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025)
    return armed(NAME, b, t, low - 0.5 * atr, t1, "prior 5-5 pivot high", (low, H), low - 0.5 * atr, checks, low, level=sl, sweep_bar=s)

"""SETUP 5 PULLBACK (in a strong trend): after an advance of at least 8 % or 3 ATR, price pulls back to the 20 EMA on drying volume with an RSI reset, and a reversal candle prints there."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio50, armed, forming, engulfing, hammer, strong_close, nearest_pivot_high_above

NAME = "PULLBACK"


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr, b.ema20[t]) or atr <= 0 or t < 240:
        return None
    hb = int(t - 20 + np.argmax(b.h[t - 20:t + 1]))                                        # the recent swing high, last 20 sessions
    if hb >= t:
        return None
    k = hb
    stack = all(fin(b.ema20[q], b.sma50[q], b.sma200[q]) and b.ema20[q] > b.sma50[q] > b.sma200[q] for q in range(k - 19, k + 1)) and b.sma50[k] > b.sma50[k - 20] and b.sma200[k] > b.sma200[k - 20]
    if not stack:
        return None
    lo = P.last("swing", "low", t, before=hb)
    if lo is None:
        return None
    L, H = float(b.l[lo]), float(b.h[hb])
    if not (H / L - 1.0 >= 0.08 or H - L >= 3.0 * atr):
        return None
    touched = [q for q in range(hb + 1, t + 1) if b.l[q] <= b.ema20[q] or b.c[q] < b.ema20[q]]
    if not touched:
        return forming(NAME, t, f"a pullback to the 20 EMA ({b.ema20[t]:.2f})", swing_high=H)
    if not (b.l[t] <= b.ema20[t] * 1.005):
        return None
    depth = (H - b.l[t]) / (H - L) if H > L else 0.0
    depth_atr = (H - b.l[t]) / atr
    pb = range(hb + 1, t + 1)
    rmin = float(np.nanmin(b.rsi14[hb + 1:t + 1]))
    dry = sum(1 for q in pb if (vr := vol_ratio50(b, q)) is not None and vr < 0.8)
    c3 = bool(hammer(b, t) or engulfing(b, t) or strong_close(b, t, atr))
    checks = {"trigger": bool((0.38 <= depth <= 0.62 or 1.5 <= depth_atr <= 3.0) and 40.0 <= rmin <= 55.0), "volume": bool(dry >= 2), "close_quality": close_top(b, t, 0.30),
              "candle": c3, "hold": bool(b.c[t] >= b.ema20[t] - 0.5 * atr), "depth": round(float(depth), 3), "depth_atr": round(float(depth_atr), 2), "rsi_reset_min": round(rmin, 1), "dry_days": dry}
    return armed(NAME, b, t, b.l[t] - 0.5 * atr, nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025) or (H if H > b.h[t] * 1.0025 else None), "prior 5-5 pivot high", (L, H),
                 b.l[t] - 0.5 * atr, checks, float(b.l[t]), swing_high=H)

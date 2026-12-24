"""SETUP 6 BO_PULLBACK: a tight base (>= 15 sessions, <= 20 % deep, <= 3 ATR range, volume dry-up) breaks out on volume; price retests the pivot on low volume and holds."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio, vol_ratio50, candle, armed, forming

NAME = "BO_PULLBACK"


def base_before(b, k: int):
    """A base ending at bar k-1: (pivot = base high, base low, length) for the longest 15..40-bar window meeting the rule, else None."""
    atr = b.atr14[k - 1]
    if not fin(atr) or atr <= 0 or k < 60:
        return None
    best = None
    for n in range(15, 41):
        w_h, w_l = b.h[k - n:k], b.l[k - n:k]
        hi, lo = float(np.max(w_h)), float(np.min(w_l))
        dry = np.mean(b.v[k - 10:k]) / np.mean(b.v[k - 60:k - 10]) if np.mean(b.v[k - 60:k - 10]) > 0 else 9.0
        if (hi - lo) / hi <= 0.20 and (hi - lo) <= 3.0 * atr and dry < 0.8:
            best = (hi, lo, n)
    return best


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    from .unified import bo_pullback_oldest_first                                       # R-187: the switch is read in unified (this module stays pure)
    ks = range(max(60, t - 15), t + 1) if bo_pullback_oldest_first() else range(t, max(60, t - 15) - 1, -1)
    for k in ks:                                                                       # the breakout bar, within the last 15 sessions (R-187 v2: oldest first)
        base = base_before(b, k)
        if base is None:
            continue
        pivot, blo, n = base
        if not (b.c[k] > pivot and b.c[k - 1] <= pivot):                              # k = the first close above the base high
            continue
        vr = vol_ratio(b, k)
        bo_ok = bool(vr is not None and vr >= 1.5 and close_top(b, k, 0.25) and b.c[k] <= pivot * 1.03)
        if not bo_ok:
            continue
        if k == t:
            return forming(NAME, t, f"a retest of the breakout pivot {pivot:.2f} on low volume", pivot=pivot, breakout_bar=k)
        if any(b.l[q] <= pivot * 1.01 for q in range(k + 1, t)):
            return None                                                                # the first retest already happened
        if any(b.c[q] < pivot - 0.5 * atr for q in range(k + 1, t)):
            return None
        if not b.l[t] <= pivot * 1.01:
            return forming(NAME, t, f"a retest of the pivot {pivot:.2f} (low within 1 %)", pivot=pivot, breakout_bar=k)
        rv = vol_ratio(b, t)
        checks = {"trigger": True, "volume": bool(rv is not None and rv < 0.8), "close_quality": close_top(b, t, 0.30), "candle": candle(b, t, atr) is not None,
                  "hold": bool(b.c[t] > pivot - 0.5 * atr), "breakout_volume_ratio": vr, "retest_volume_ratio": rv, "base_len": n}
        H = float(max(b.h[k:t + 1]))
        return armed(NAME, b, t, pivot - 0.5 * atr, pivot + (pivot - blo), "measured move (pivot + base height)", (blo, H), pivot - 0.5 * atr, checks, pivot,
                     pivot=pivot, breakout_bar=k)
    return None

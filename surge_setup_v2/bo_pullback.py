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


def breakouts(b, t: int, lookback: int):
    """Volume breakouts of a tight base, oldest first, within the last `lookback` sessions before t: (k, pivot, base low, base length, volume ratio).
    R-190: no cap on how far the breakout bar closed above the pivot (the entry is on the pullback, so the breakout bar's extension does not matter)."""
    for k in range(max(61, t - lookback), t):
        if not (b.c[k] > float(np.max(b.h[k - 15:k])) and close_top(b, k, 0.25)):
            continue                                                                   # cheap screen: a base high is the high of at least 15 sessions
        vr = vol_ratio(b, k)
        if vr is None or vr < 1.5:
            continue
        base = base_before(b, k)
        if base is None:
            continue
        pivot, blo, n = base
        if not (b.c[k] > pivot and b.c[k - 1] <= pivot):
            continue
        yield k, pivot, blo, n, vr


def evaluate_v3(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has BO_PULLBACK; review R-188): the volume breakout of a tight base, read oldest first, then the shared pullback-and-turn step
    (retest.run): zone = pivot - 0.5 ATR to the higher of the pivot and the rising 20 EMA + 0.25 ATR, a pullback of at least 1 ATR off the high, a reversal
    bar within 5 sessions of the touch; stop under the pullback low - 0.5 ATR; a close under pivot - 0.5 ATR or a new high after a dip that missed the zone
    ends the structure."""
    from . import retest as RT
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for k, pivot, blo, n, vr in breakouts(b, t, RT.HORIZON):
        ak = float(b.atr14[k])
        r = RT.run(b, t, k, pivot, ak, min_pull_atr=1.0)
        if r["state"] in ("dead", "new_structure", "expired", "stale"):
            continue
        if r["state"] == "done":
            return None
        common = dict(pivot=pivot, breakout_bar=k, base_low=blo, rt_t1=pivot + (pivot - blo), **RT.forming_fields(r))
        if r["state"] == "wait_zone":
            return forming(NAME, t, f"a pullback of at least 1 ATR into the support zone {r['inv']:.2f}-{r['zone_top']:.2f} (breakout pivot {pivot:.2f} / rising 20 EMA)", **common)
        if r["state"] == "wait_rev":
            return forming(NAME, t, f"a reversal candle in the support zone {r['inv']:.2f}-{r['zone_top']:.2f} (pullback low {r['pull_low']:.2f})", **common)
        checks = {"trigger": True, "volume": r["dry"], "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True, "breakout_volume_ratio": vr,
                  "pullback_volume_ratio": r["pull_vol"], "reversal": r["rev"], "base_len": n}
        return armed(NAME, b, t, r["stop"], pivot + (pivot - blo), "measured move (pivot + base height)", (blo, r["H"]), r["inv"], checks, pivot,
                     pivot=pivot, breakout_bar=k, base_low=blo, reversal=r["rev"], rt_zone=(round(r["inv"], 4), round(float(r["zone_top"]), 4)),
                     stop_basis="the pullback low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    from .unified import fix_on
    if fix_on(NAME):
        return evaluate_v3(b, t, P, x)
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

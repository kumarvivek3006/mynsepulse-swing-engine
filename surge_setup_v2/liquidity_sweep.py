"""SETUP 3 LIQUIDITY_SWEEP: a confirmed 5-5 swing low is swept (at most 1.5 ATR deep) and reclaimed by a close within 0-3 bars."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio, candle, armed, forming, nearest_pivot_high_above

NAME = "LIQUIDITY_SWEEP"


LOW_LOOKBACK = 40       # R-190: a significant low is the lowest low of the 40 sessions before the sweep ...
EQUAL_LOOKBACK = 60     # ... or an equal low: another confirmed swing low within 0.25 ATR in the 60 sessions before it
MSS_WAIT = 5            # sessions after the reclaim for the structure shift


def evaluate_v2(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has LIQUIDITY_SWEEP; review R-189): a raid on an obvious pool of stops, then displacement and a market-structure shift.
    Swept low: a confirmed 5-5 swing low that is the lowest low of the 40 sessions before the sweep, or an equal low. Sweep: at most 1.5 ATR under it;
    reclaim: a close back above it within 3 bars. Context: a long-term uptrend (close above a rising 200-day average) on the shift bar. Entry: the structure
    shift - the first close above the last internal (3-3) swing high before the sweep, within 5 sessions of the reclaim - is the setup bar (buy-stop above
    its high). Stop: the sweep low - 0.5 ATR."""
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for B in reversed([int(q) for q in P.usable("swing", "low", t) if P.confirmed_at("swing", q) >= t - 30]):
        sl = float(b.l[B]); c_at = P.confirmed_at("swing", B)
        s = next((q for q in range(c_at + 1, t + 1) if b.l[q] < sl), None)
        if s is None:
            continue
        if t - s > 3 + MSS_WAIT + 1:
            return None
        aS = float(b.atr14[s])
        if not fin(aS) or aS <= 0:
            return None
        low40 = bool(s >= LOW_LOOKBACK and sl <= float(np.min(b.l[s - LOW_LOOKBACK:s])) + 1e-9)
        equal = any(abs(float(b.l[j]) - sl) <= 0.25 * aS for j in P.usable("swing", "low", s) if j != B and s - EQUAL_LOOKBACK <= j < B)
        if not (low40 or equal):
            return None
        low = float(min(b.l[s:t + 1]))
        if sl - low > 1.5 * aS:
            return None
        rec = next((q for q in range(s, min(s + 4, t + 1)) if b.c[q] > sl), None)
        if rec is None:
            if t <= s + 3:
                return forming(NAME, t, f"a close back above the swept low {sl:.2f} within 3 bars of the sweep", level=sl, sweep_bar=s)
            return None
        ih = P.last("internal", "high", rec, before=s)
        mss = float(b.h[ih]) if ih is not None else float(np.max(b.h[max(0, s - 10):s]))
        m = next((q for q in range(rec, min(rec + MSS_WAIT + 1, t + 1)) if b.c[q] > mss), None)
        if m is None:
            if t <= rec + MSS_WAIT:
                return forming(NAME, t, f"a structure shift: a close above {mss:.2f} (the last minor swing high before the sweep) within {rec + MSS_WAIT - t + 1} session(s)",
                               level=sl, sweep_bar=s, mss_level=mss, rt_zone=(round(low - 0.5 * aS, 4), round(mss, 4)), rt_level=round(sl, 4), rt_low=round(low, 4), rt_state="wait_mss")
            return None
        if m < t:
            return None
        low = float(min(b.l[s:t + 1]))
        up = bool(fin(b.sma200[t], b.sma200[t - 20]) and b.sma200[t] > b.sma200[t - 20] and b.c[t] > b.sma200[t])
        if not up:
            return None                                                                  # no long-term uptrend: a sweep there is a breakdown risk, not a raid
        vr = max([v for v in (vol_ratio(b, s), vol_ratio(b, rec), vol_ratio(b, t)) if v is not None] or [0.0])
        hp = P.last("swing", "high", t, before=s)
        H = float(b.h[hp]) if hp is not None else float(max(b.h[max(0, s - 20):s]))
        checks = {"trigger": True, "volume": bool(vr >= 1.2), "close_quality": close_top(b, t, 0.30), "candle": candle(b, t, atr) is not None, "hold": True,
                  "volume_ratio": vr, "significant_low": "40-day low" if low40 else "equal lows", "uptrend_200": up}
        return armed(NAME, b, t, low - 0.5 * atr, nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025), "prior 5-5 pivot high", (low, H), low - 0.5 * atr, checks, low,
                     level=sl, sweep_bar=s, mss_level=mss, stop_basis="the sweep low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    from . import unified as _U
    if _U.fix_on(NAME):
        return evaluate_v2(b, t, P, x)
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

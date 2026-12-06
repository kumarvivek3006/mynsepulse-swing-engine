"""
surge_arming.py — the arming sub-layer of the Surge funnel (owner's order of 6 Dec 14:57 IST: "pre-breakout arming").

PURE: bars + the Phase 1 trigger in, a classification out. It reads no database, scores nothing and changes no layer, weight, tier or level of layers 1-9 or 13. It sorts every candidate the funnel already
surfaced into one setup state, so the Trade Desk can say what to DO with it:

  armed      not broken out, within PROX_PCT below the 52-week high, and ALL eight coil criteria true -> place a buy-stop at pivot + 0.25% before the open ("do not enter at market")
  watching   not broken out, within WATCH_PROX_PCT below the pivot and >= WATCHING_MIN criteria true (or a failed breakout) -> needs more coiling
  watchlist  not broken out, anything else
  fresh      broke out FRESH_SESSIONS sessions ago or less and the close is still <= FRESH_EXT_PCT above the pivot -> acceptable entry
  late       broke out earlier, or the close is already more than FRESH_EXT_PCT above the pivot -> chasing; wait for the retest zone or skip

The pivot is the 52-week high: the same level surge_report.classify() calls a breakout. An armed setup that fires is therefore a READY the same session by construction.

The eight criteria (owner's list) and how each is measured here:
  pivot_proximity  close below the 52-week high by at most PROX_PCT
  atr_contraction  ATR14 as % of price today is in the bottom ATR_PCTL_MAX percent of the last ATR_LOOK sessions
  volume_dryup     mean volume of the last VOL_FAST sessions < VOL_DRY x the mean of the last VOL_SLOW
  higher_lows      the last LOWS_N confirmed swing lows (k = SWING_K, within LOWS_LOOK sessions) each higher than the one before
  ma_alignment     close > 50-day average > 200-day average, both averages rising (the position engine's own flags)
  rs_leading       the relative-strength PERCENTILE is at its RS_WINDOW-session high (a percentile rank, not an RS line: the panels carry no index series for a true line)
  tight_closes     the last CLOSES_N closes sit within TIGHT_PCT of each other
  sector_regime    the sector is in the top SECTOR_TOP; with SURGE_ARM_REGIME_BLOCKS=1 the market regime must also not be risk_off. Default 0: regime sizes, it never blocks (the platform's own
                   principle, "never block a signal on regime"), so it is recorded in `values` and not counted against ARMED.

Every threshold is a hand-set design value, not fitted and not backtested; each is an env switch (SURGE_ARM_*). Whether ARMED setups beat READY ones is a question for the backtest, not an assumption.
"""
from __future__ import annotations

import math
import os

import numpy as np


def _f(name: str, default: str) -> float:
    return float(os.environ.get(name, default))


PROX_PCT = _f("SURGE_ARM_PROX_PCT", "3.0")
WATCH_PROX_PCT = _f("SURGE_ARM_WATCH_PROX_PCT", "8.0")
WATCHING_MIN = int(_f("SURGE_ARM_WATCHING_MIN", "4"))
ATR_LOOK = int(_f("SURGE_ARM_ATR_LOOK", "60"))
ATR_PCTL_MAX = _f("SURGE_ARM_ATR_PCTL_MAX", "30")
VOL_FAST = int(_f("SURGE_ARM_VOL_FAST", "10"))
VOL_SLOW = int(_f("SURGE_ARM_VOL_SLOW", "50"))
VOL_DRY = _f("SURGE_ARM_VOL_DRY", "0.7")
LOWS_N = int(_f("SURGE_ARM_LOWS_N", "3"))
SWING_K = int(_f("SURGE_ARM_SWING_K", "3"))
LOWS_LOOK = int(_f("SURGE_ARM_LOWS_LOOK", "60"))
CLOSES_N = int(_f("SURGE_ARM_CLOSES_N", "5"))
TIGHT_PCT = _f("SURGE_ARM_TIGHT_PCT", "2.0")
SECTOR_TOP = int(_f("SURGE_ARM_SECTOR_TOP", "5"))
REGIME_BLOCKS = os.environ.get("SURGE_ARM_REGIME_BLOCKS", "0").strip() == "1"
RS_WINDOW = int(_f("SURGE_ARM_RS_WINDOW", "126"))
ARM_BUFFER = _f("SURGE_ARM_BUFFER", "0.0025")                      # the old engine's ENTRY_BUFFER
ARM_EXPIRY_SESSIONS = int(_f("SURGE_ARM_EXPIRY_SESSIONS", "5"))    # the old engine's backtest EXPIRY_SESSIONS: a resting order does not live forever
FRESH_SESSIONS = int(_f("SURGE_ARM_FRESH_SESSIONS", "1"))
FRESH_EXT_PCT = _f("SURGE_ARM_FRESH_EXT_PCT", "1.0")
RETEST_PCT = _f("SURGE_ARM_RETEST_PCT", "1.5")
CRITERIA = ["pivot_proximity", "atr_contraction", "volume_dryup", "higher_lows", "ma_alignment", "rs_leading", "tight_closes", "sector_regime"]
STATES = ["armed", "watching", "watchlist", "fresh", "late"]


def _tick_up(x: float) -> float:
    return round(math.ceil(round(x / 0.05, 6)) * 0.05, 2)


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _r(x, nd=2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), nd)


def criteria(b, j: int, rs_hist=None, sector_rank=None, regime_state=None) -> tuple[dict, dict]:
    """(bools, values). A criterion whose inputs do not exist is False and listed in values['unknown'], never silently true."""
    ok = {k: False for k in CRITERIA}
    val: dict = {"unknown": []}
    c = float(b.c[j])
    h52 = float(b.high52[j]) if not np.isnan(b.high52[j]) else float("nan")
    # 1. proximity
    if math.isfinite(h52) and h52 > 0:
        dist = (h52 / c - 1.0) * 100.0
        val["distance_to_pivot_pct"] = _r(dist)
        ok["pivot_proximity"] = bool(0.0 < dist <= PROX_PCT)
    else:
        val["unknown"].append("pivot_proximity")
    # 2. ATR contraction
    lo = j - ATR_LOOK + 1
    if lo >= 0 and not np.isnan(b.atr_pct[lo:j + 1]).any():
        w = b.atr_pct[lo:j + 1]
        pctl = 100.0 * float((w <= w[-1]).sum()) / len(w)
        val["atr_pct_rank"] = _r(pctl, 0)
        ok["atr_contraction"] = bool(pctl <= ATR_PCTL_MAX)
        if j >= 15 and b.atr14[j - 15] > 0:
            val["atr_contraction_pct_15d"] = _r(100.0 * (1.0 - float(b.atr14[j]) / float(b.atr14[j - 15])), 0)
    else:
        val["unknown"].append("atr_contraction")
    # 3. volume dry-up
    if j >= VOL_SLOW - 1:
        slow = float(np.mean(b.v[j - VOL_SLOW + 1:j + 1]))
        if slow > 0:
            ratio = float(np.mean(b.v[j - VOL_FAST + 1:j + 1])) / slow
            val["volume_ratio"] = _r(ratio)
            ok["volume_dryup"] = bool(ratio < VOL_DRY)
        else:
            val["unknown"].append("volume_dryup")
    else:
        val["unknown"].append("volume_dryup")
    # 4. higher lows
    idx = b.pivots_before("low", SWING_K, j, max(0, j - LOWS_LOOK))
    if len(idx) >= LOWS_N:
        lows = [float(b.l[i]) for i in idx[-LOWS_N:]]
        val["swing_lows"] = [_r(x) for x in lows]
        ok["higher_lows"] = bool(all(lows[k] > lows[k - 1] for k in range(1, len(lows))))
    else:
        val["swing_lows"] = [_r(float(b.l[i])) for i in idx]
    # 5. moving averages
    if j >= 200 and not any(np.isnan(x) for x in (b.sma50[j], b.sma200[j])):
        ok["ma_alignment"] = bool(c > b.sma50[j] > b.sma200[j] and b.sma50_up[j] and b.sma200_up[j])
    else:
        val["unknown"].append("ma_alignment")
    # 6. relative strength at its window high (percentile rank)
    if rs_hist is not None:
        x = np.asarray(rs_hist, float)[-(RS_WINDOW + 1):]
        if np.isfinite(x).sum() >= RS_WINDOW // 2 and np.isfinite(x[-1]):
            val["rs_percentile"] = _r(float(x[-1]), 0)
            ok["rs_leading"] = bool(x[-1] >= np.nanmax(x))
        else:
            val["unknown"].append("rs_leading")
    else:
        val["unknown"].append("rs_leading")
    # 7. tight closes
    if j >= CLOSES_N - 1:
        w = b.c[j - CLOSES_N + 1:j + 1]
        rng = 100.0 * (float(w.max()) / float(w.min()) - 1.0)
        val["close_range_pct"] = _r(rng)
        ok["tight_closes"] = bool(rng <= TIGHT_PCT)
    # 8. sector (and, if switched on, regime)
    val["sector_rank"] = sector_rank
    val["regime_state"] = regime_state
    if sector_rank is None:
        val["unknown"].append("sector_regime")
    else:
        sector_ok = int(sector_rank) <= SECTOR_TOP
        regime_ok = not (REGIME_BLOCKS and regime_state == "risk_off")
        ok["sector_regime"] = bool(sector_ok and regime_ok)
    return ok, val


def assess(b, j: int, trig: dict, rs_hist=None, sector_rank=None, regime_state=None) -> dict:
    """Setup state of one candidate on bar j. `trig` is surge_report.classify()'s answer (status ready / watchlist). Not-actionable names never reach here."""
    c = float(b.c[j])
    ok, val = criteria(b, j, rs_hist, sector_rank, regime_state)
    met = sum(ok.values())
    out = {"setup_state": None, "arming_criteria_met": met, "arming_criteria_total": len(CRITERIA), "arming_criteria_detail": ok, "arming_values": val,
           "arm_order_price": None, "arm_expiry_sessions": None, "pullback_retest_zone": None, "distance_to_pivot_pct": val.get("distance_to_pivot_pct")}
    if trig.get("status") == "ready":
        pivot = float(trig["pivot"])
        ext = (c / pivot - 1.0) * 100.0
        age = int(trig["sessions_ago"])
        out.update(setup_state="fresh" if (age <= FRESH_SESSIONS and ext <= FRESH_EXT_PCT) else "late", distance_to_pivot_pct=None)
        if out["setup_state"] == "late":
            out["pullback_retest_zone"] = [_tick(pivot * (1.0 - RETEST_PCT / 100.0)), _tick(pivot)]
        return out
    pivot = float(b.high52[j]) if not np.isnan(b.high52[j]) else None
    dist = val.get("distance_to_pivot_pct")
    core = ok["pivot_proximity"] and not trig.get("failed_breakout")
    if core and met == len(CRITERIA):
        out.update(setup_state="armed", arm_order_price=_tick_up(pivot * (1.0 + ARM_BUFFER)), arm_expiry_sessions=ARM_EXPIRY_SESSIONS)
    elif dist is not None and dist <= WATCH_PROX_PCT and (met >= WATCHING_MIN or trig.get("failed_breakout")):
        out["setup_state"] = "watching"
    else:
        out["setup_state"] = "watchlist"
    return out

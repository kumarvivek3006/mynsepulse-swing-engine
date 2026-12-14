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
# Calibration knobs added 15 Dec 2026 (owner's order after the MINDACORP gap). DEFAULTS ARE THE OLD BEHAVIOUR: nothing changes until a variable is set.
#   SURGE_ARM_RS_MODE   how `rs_leading` is read: high (default; RS percentile at its 126-session high TODAY) | high63 (at its 63-session high) | pct80 | pct85 (percentile only)
#                       | interim (percentile >= 85 AND (at its 63-session high OR up 2+ points over 20 sessions)) | pct85_or_high
#   SURGE_ARM_ARMED_MIN how many of the 8 criteria ARMED needs (default 8 = all; pivot_proximity is always required). 6 = "6 of 8"
RS_MODE = os.environ.get("SURGE_ARM_RS_MODE", "high").strip().lower()
ARMED_MIN = int(_f("SURGE_ARM_ARMED_MIN", "8"))
RS_MODES = ("high", "high63", "pct80", "pct85", "interim", "pct85_or_high")
CRITERIA = ["pivot_proximity", "atr_contraction", "volume_dryup", "higher_lows", "ma_alignment", "rs_leading", "tight_closes", "sector_regime"]
STATES = ["armed", "watching", "watchlist", "fresh", "late"]


def _tick_up(x: float) -> float:
    return round(math.ceil(round(x / 0.05, 6)) * 0.05, 2)


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _r(x, nd=2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), nd)


def measure(b, j: int, rs_hist=None, sector_rank=None, regime_state=None) -> dict:
    """The raw quantities behind the eight criteria, before any threshold. None where an input does not exist (named in `unknown`). The forward-returns study measures once with this and then
    applies different thresholds to the same numbers (criteria_from), so the study and the live report cannot drift apart."""
    m = {"distance_to_pivot_pct": None, "atr_pct_rank": None, "atr_contraction_pct_15d": None, "volume_ratio": None, "swing_lows": [], "lows_rising": None, "ma_alignment": None,
         "rs_percentile": None, "rs_at_high": None, "close_range_pct": None, "sector_rank": sector_rank, "regime_state": regime_state, "unknown": [],
         "rs_at_high_63": None, "rs_rising_20": None, "lows_rising_n2": None, "lows_rising_40": None, "close_range_10_pct": None}
    c = float(b.c[j])
    h52 = float(b.high52[j]) if not np.isnan(b.high52[j]) else float("nan")
    if math.isfinite(h52) and h52 > 0:
        m["distance_to_pivot_pct"] = _r((h52 / c - 1.0) * 100.0)
    else:
        m["unknown"].append("pivot_proximity")
    lo = j - ATR_LOOK + 1
    if lo >= 0 and not np.isnan(b.atr_pct[lo:j + 1]).any():
        w = b.atr_pct[lo:j + 1]
        m["atr_pct_rank"] = _r(100.0 * float((w <= w[-1]).sum()) / len(w), 0)
        if j >= 15 and b.atr14[j - 15] > 0:
            m["atr_contraction_pct_15d"] = _r(100.0 * (1.0 - float(b.atr14[j]) / float(b.atr14[j - 15])), 0)
    else:
        m["unknown"].append("atr_contraction")
    if j >= VOL_SLOW - 1:
        slow = float(np.mean(b.v[j - VOL_SLOW + 1:j + 1]))
        if slow > 0:
            m["volume_ratio"] = _r(float(np.mean(b.v[j - VOL_FAST + 1:j + 1])) / slow)
        else:
            m["unknown"].append("volume_dryup")
    else:
        m["unknown"].append("volume_dryup")
    idx = b.pivots_before("low", SWING_K, j, max(0, j - LOWS_LOOK))
    m["swing_lows"] = [_r(float(b.l[i])) for i in idx[-LOWS_N:]] if len(idx) >= LOWS_N else [_r(float(b.l[i])) for i in idx]
    if len(idx) >= LOWS_N:
        lows = [float(b.l[i]) for i in idx[-LOWS_N:]]
        m["lows_rising"] = bool(all(lows[k] > lows[k - 1] for k in range(1, len(lows))))
    if len(idx) >= 2:                                                                # study variants (the live criterion is `lows_rising` above)
        m["lows_rising_n2"] = bool(float(b.l[idx[-1]]) > float(b.l[idx[-2]]))
    idx40 = b.pivots_before("low", SWING_K, j, max(0, j - 40))
    if len(idx40) >= LOWS_N:
        l40 = [float(b.l[i]) for i in idx40[-LOWS_N:]]
        m["lows_rising_40"] = bool(all(l40[k] > l40[k - 1] for k in range(1, len(l40))))
    if j >= 200 and not any(np.isnan(x) for x in (b.sma50[j], b.sma200[j])):
        m["ma_alignment"] = bool(c > b.sma50[j] > b.sma200[j] and b.sma50_up[j] and b.sma200_up[j])
    else:
        m["unknown"].append("ma_alignment")
    if rs_hist is not None:
        x = np.asarray(rs_hist, float)[-(RS_WINDOW + 1):]
        if np.isfinite(x).sum() >= RS_WINDOW // 2 and np.isfinite(x[-1]):
            m["rs_percentile"] = _r(float(x[-1]), 0)
            m["rs_at_high"] = bool(x[-1] >= np.nanmax(x))
            m["rs_at_high_63"] = bool(x[-1] >= np.nanmax(x[-64:]))
            if len(x) > 20 and np.isfinite(x[-21]):
                m["rs_rising_20"] = bool(x[-1] >= x[-21] + 2.0)
        else:
            m["unknown"].append("rs_leading")
    else:
        m["unknown"].append("rs_leading")
    if j >= CLOSES_N - 1:
        w = b.c[j - CLOSES_N + 1:j + 1]
        m["close_range_pct"] = _r(100.0 * (float(w.max()) / float(w.min()) - 1.0))
    if j >= 9:
        w10 = b.c[j - 9:j + 1]
        m["close_range_10_pct"] = _r(100.0 * (float(w10.max()) / float(w10.min()) - 1.0))
    if sector_rank is None:
        m["unknown"].append("sector_regime")
    return m


def rs_leading_from(m: dict, mode: str | None = None) -> bool:
    """`rs_leading` under an RS mode (see RS_MODE). Missing inputs are False."""
    mode = RS_MODE if mode is None else mode
    pct = m.get("rs_percentile")
    hi, hi63, rise = m.get("rs_at_high"), m.get("rs_at_high_63"), m.get("rs_rising_20")
    if mode == "high63":
        return bool(hi63)
    if mode == "pct80":
        return bool(pct is not None and pct >= 80)
    if mode == "pct85":
        return bool(pct is not None and pct >= 85)
    if mode == "interim":
        return bool(pct is not None and pct >= 85 and (hi63 or rise))
    if mode == "pct85_or_high":
        return bool((pct is not None and pct >= 85) or hi)
    return bool(hi)


def criteria_from(m: dict, prox=None, atr_max=None, vol_dry=None, tight=None, sector_top=None, regime_blocks=None, rs_mode=None) -> dict:
    """The eight booleans from a measurement. Thresholds default to the module's (the live ones); the study passes others. A missing quantity is False, never silently True."""
    prox = PROX_PCT if prox is None else prox
    atr_max = ATR_PCTL_MAX if atr_max is None else atr_max
    vol_dry = VOL_DRY if vol_dry is None else vol_dry
    tight = TIGHT_PCT if tight is None else tight
    sector_top = SECTOR_TOP if sector_top is None else sector_top
    regime_blocks = REGIME_BLOCKS if regime_blocks is None else regime_blocks
    d, a, v, t = m["distance_to_pivot_pct"], m["atr_pct_rank"], m["volume_ratio"], m["close_range_pct"]
    sec = m["sector_rank"]
    return {"pivot_proximity": bool(d is not None and 0.0 < d <= prox),
            "atr_contraction": bool(a is not None and a <= atr_max),
            "volume_dryup": bool(v is not None and v < vol_dry),
            "higher_lows": bool(m["lows_rising"]),
            "ma_alignment": bool(m["ma_alignment"]),
            "rs_leading": rs_leading_from(m, rs_mode),
            "tight_closes": bool(t is not None and t <= tight),
            "sector_regime": bool(sec is not None and int(sec) <= sector_top and not (regime_blocks and m["regime_state"] == "risk_off"))}


def criteria(b, j: int, rs_hist=None, sector_rank=None, regime_state=None) -> tuple[dict, dict]:
    """(bools, values). A criterion whose inputs do not exist is False and listed in values['unknown'], never silently true."""
    m = measure(b, j, rs_hist, sector_rank, regime_state)
    ok = criteria_from(m)
    val = {k: m[k] for k in ("distance_to_pivot_pct", "atr_pct_rank", "atr_contraction_pct_15d", "volume_ratio", "rs_percentile", "close_range_pct") if m[k] is not None}
    val.update(swing_lows=m["swing_lows"], sector_rank=m["sector_rank"], regime_state=m["regime_state"], unknown=m["unknown"])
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
    if core and met >= min(ARMED_MIN, len(CRITERIA)):
        out.update(setup_state="armed", arm_order_price=_tick_up(pivot * (1.0 + ARM_BUFFER)), arm_expiry_sessions=ARM_EXPIRY_SESSIONS)
    elif dist is not None and dist <= WATCH_PROX_PCT and (met >= WATCHING_MIN or trig.get("failed_breakout")):
        out["setup_state"] = "watching"
    else:
        out["setup_state"] = "watchlist"
    return out

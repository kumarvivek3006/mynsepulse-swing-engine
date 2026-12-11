"""
surge_horizons.py: THE THREE DESKS, WEIGHTED INSTITUTIONAL build (owner's order of 11 Dec 2026 17:02 IST, on the 11:37 sequences; it replaces the 13:50 hard-gate Research Engine). "We manage risk through POSITION SIZING,
not by blocking trades." Pure functions of one symbol's daily bars (e2_features.Bars) plus a few optional series. No I/O, no score, no change to layers 1-13, the funnel, arming, the live UI states (LATE, WATCHING,
dynamic exhaustion) or the live exhaustion gate: a SECOND, separate set of rules, off in the live report (nothing live reads it) and measured by surge_horizon_study.py.

SIZING     Size = 1.0R x Quality x Sector x Regime (x 0.5 for a Core base wider than 15%).  QUALITY 1.0 when the stock passes all fundamentals (the 14-layer quality layer: promoter holding, pledge, ASM / GSM, median turnover,
           3-year cash flow for Core; debt / equity at or under 1, not banks / finance; 8 quarters of fundamentals on file; for Core also growth above 20% and a promoter holding not falling); 0.5 when it fails quality OR the
           data is missing (fewer than 8 quarters): the trade is still taken at half size. A check whose own data does not exist (pledge, debt / equity) is named in `missing` and does not lower it. SECTOR top 3 1.0,
           bottom 3 0.5 unless RS > 80 (then 1.0). REGIME risk-off 0.5. The smart-money delivery tier is reported, no longer multiplied (SURGE_HZ_SMART_SIZE=1 restores it).
HARD BLOCKS only: LIQUIDITY (50-session turnover under Rs 5 crore: size 0.0, untradeable), TREND (close under the 200-day average: Trend and Core Desks, not the Event Desk), the desk's own technical steps, results
           within 3 days (Trend / Core, where a calendar exists), and the EXHAUSTION GATE: a true VSA UPTHRUST only (a new 20-session high that closes in the bottom 25% of the day's range on more than 2x the 50-day
           average volume, in the last 3 sessions). No RSI, no volume-climax block. The live UI warnings (LATE, WATCHING) are untouched.
SEQUENCE   branched, never a flat funnel.  EVENT: catalyst -> volume -> structure.  TREND: macro -> sector (both size only) -> weekly trend -> daily setup -> volume.  CORE: weekly trend -> daily accumulation (fundamentals
           and promoter holding size it). The router records each step and the first failure (`sequence`, `blocked_at`).
CONFLUENCE the daily setup must not contradict the weekly trend: close above the 30-week average (the 150-session average stands in). A breakout breaks a pivot on more than 1.5x the 50-day volume (Event: a close
           above the prior 20-session high on > 5x; Core: the 200-day reclaim on > 1.5x). The Trend pullback must touch the 50EMA AND land in the 38.2-61.8% Fibonacci retracement of the prior swing.
STOPS      never at a swing low. Event / B / C / E: swing low - 0.5 ATR. Trend A: base low - 1.5 ATR (structural breathing room), the risk capped at 15% of the price paid (flagged when it binds; the 8% cap is gone).
           Core: a base wider than 15% halves the size (not a cap).
TARGETS    T1 = the nearest structural resistance (confirmed swing high, 52-week high) or the volume POC; with none above, the first Fibonacci extension, said so. T2 = the Fibonacci extension (1.272, else 1.618) above T1.
           No R-multiples.
EVENT DESK (1-8 weeks, 20 sessions)  D gap above 4% on above 5x volume. Entry: a buy-stop at the 15-minute high of the gap day, no chasing (nothing more than 5% over the gap-day close). Daily bars cannot show the
           15-minute high: the proxy is a buy-stop one tick over the gap day's HIGH, live 2 sessions, cancelled if the stop level trades first. Stop = gap-day low - 0.5 ATR. Exit: 50% at T1, the other 50% on the 10EMA trail.
TREND DESK (3-12 months, 120 sessions)  A the base breakout (next open), B the 50EMA pullback on a reversal candle with RS > 80 (buy-stop at the candle's high, stop = 50EMA - 0.5 ATR), E the pocket pivot (next open,
           stop = its low - 0.5 ATR: MY ASSIGNMENT, the order says only that E stays and routes into the three desks). Exit: trail on the 20-week (100-session) average only.
CORE DESK  (1-3+ years, 500 sessions)  C: the 200-day average reclaimed from Stage 1 (or an early Stage 2) on > 1.5x volume with OBV rising while price is flat. Stop: the multi-year base - 0.5 ATR. Exit: trail on the
           150-session (30-week) average only.
All five archetypes route: D -> Event, A / B / E -> Trend, C -> Core; one archetype per stock-day (precedence D, C, A, B, E). Every number is a hand-set design value from the order or chosen where the order is silent;
none is fitted. Each is an env switch (SURGE_HZ_*).
"""
from __future__ import annotations

import os
import re

import numpy as np

from e2_core import ema


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


MODE = os.environ.get("SURGE_HZ_MODE", "off").strip().lower()          # off | shadow: the live report adds the fields beside the existing ones (not wired yet)
ARCHETYPES = ("A", "B", "C", "D", "E")
PRECEDENCE = ("D", "C", "A", "B", "E")
NAMES = {"A": "Breakout", "B": "Pullback", "C": "Wyckoff accumulation", "D": "Episodic pivot", "E": "Pocket pivot"}
HLABEL = {"near": "Near", "medium": "Med", "long": "Long"}
BUF_ATR = {"A": _f("SURGE_HZ_BUF_A", "1.5"), "B": _f("SURGE_HZ_BUF_B", "0.5"), "C": _f("SURGE_HZ_BUF_C", "0.5"), "D": _f("SURGE_HZ_BUF_D", "0.5"), "E": _f("SURGE_HZ_BUF_E", "0.5")}      # owner, 11 Dec 11:37 IST: never a stop AT a swing low: (swing low - 0.5 ATR) on every desk
TRAIL = {"near": "ema10", "medium": "ema50", "long": "sma150"}
TRAIL_TEXT = {"near": "exit at the next open after a close below the 10EMA", "medium": "exit at the next open after a close below the 50EMA (about the 10-week average)",
              "long": "exit at the next open after a close below the 30-week average (150 sessions); ignore daily noise"}
DESKS_ON = os.environ.get("SURGE_HZ_DESKS", "1") == "1"                     # owner, 11 Dec 11:11 IST: three desks (Event / Trend / Core) with their own holding periods
DESK_OF = {"D": "event", "A": "trend", "B": "trend", "E": "trend", "C": "core"}   # owner, 11 Dec 17:02 IST: all five archetypes route into the three desks; E (pocket pivot) rides the Trend Desk (my assignment: the order does not say which)
DESK = {"event": {"label": "Event Desk", "weeks": "1-8 weeks", "max_hold": int(_f("SURGE_HZ_EVENT_HOLD", "20")), "trail": "ema10", "horizon": "near",
                  "trail_text": "exit 50% at T1 (the first structural resistance), trail the other 50% on the 10EMA (exit at the next open after a close below it)"},
        "trend": {"label": "Trend Desk", "weeks": "3-12 months", "max_hold": int(_f("SURGE_HZ_TREND_HOLD", "120")), "trail": "sma100", "horizon": "medium",
                  "trail_text": "trail: exit at the next open after a close below the 20-week (100-session) average"},
        "core": {"label": "Core Desk", "weeks": "1-3+ years", "max_hold": int(_f("SURGE_HZ_CORE_HOLD", "500")), "trail": "sma150", "horizon": "long",
                 "trail_text": "trail: only a close below the 30-week (150-session) average; no ATR stop"}}
A_BASE_MIN = int(_f("SURGE_HZ_A_BASE_MIN", "10"))
A_BASE_MAX = int(_f("SURGE_HZ_A_BASE_MAX", "60"))
A_MAX_STOP_PCT = _f("SURGE_HZ_A_MAX_STOP_PCT", "15")                              # owner, 11 Dec 17:02 IST: the 8% cap is gone; a Trend Desk stop (base low - 1.5 ATR for A) is at most 15% below the price paid
REGIME_SIZE = os.environ.get("SURGE_HZ_REGIME_SIZE", "1") == "1"                   # owner, 11 Dec 11:37 IST: a risk-off regime is 0.5R sizing (back on)
TURNAROUND = os.environ.get("SURGE_HZ_TURNAROUND", "1") == "1"                     # owner, 11 Dec 17:02 IST: a bottom-3 sector is 0.5 unless RS > 80, then 1.0
CORE_GROWTH_PCT = _f("SURGE_HZ_CORE_GROWTH_PCT", "20")                             # Core Desk gate: revenue and profit growth (trailing four quarters over the four before) above this
MIN_TURNOVER = _f("SURGE_HZ_MIN_TURNOVER", "50000000")                             # owner, 11 Dec 11:37 IST: average daily turnover (50 sessions, close x volume) above Rs 5 crore
EARN_BLOCK_DAYS = int(_f("SURGE_HZ_EARN_BLOCK_DAYS", "3"))                          # Trend / Core entries are blocked when a results date falls within this many calendar days of the signal
FIB_LO, FIB_HI = _f("SURGE_HZ_FIB_LO", "0.382"), _f("SURGE_HZ_FIB_HI", "0.618")   # Trend pullback: the retracement of the prior swing must land inside this zone
FIB_LEG_MIN_PCT = _f("SURGE_HZ_FIB_LEG_MIN_PCT", "10")                              # the prior swing (swing low to swing high) must be at least this big to count
FIB_SWING_LOOK = int(_f("SURGE_HZ_FIB_SWING_LOOK", "60"))
D_PIVOT_LOOK = int(_f("SURGE_HZ_D_PIVOT_LOOK", "20"))                               # Event: the gap day must close above the highest high of the prior N sessions (the pivot) ...
D_REQUIRE_PIVOT = os.environ.get("SURGE_HZ_D_REQUIRE_PIVOT", "1") == "1"            # ... the order says every breakout breaks a pivot; the study also reports D without it
NOCHASE_PCT = _f("SURGE_HZ_NOCHASE_PCT", "5")                                        # Event: no entry if the fill is more than this % above the gap-day close ("do NOT buy if it gaps up another 5%")
D_EXPIRY = int(_f("SURGE_HZ_D_EXPIRY", "2"))                                         # sessions the Event buy-stop (daily proxy for the 15-minute high) stays live
B_EXPIRY = int(_f("SURGE_HZ_B_EXPIRY", "5"))                                         # sessions the Trend pullback buy-stop (the reversal candle's high) stays live
RS_MIN_PCT = _f("SURGE_HZ_RS_MIN", "80")                                             # owner, 11 Dec 13:50 IST: the Trend pullback needs relative strength above this percentile
MAX_DEBT_EQUITY = _f("SURGE_HZ_MAX_DE", "1.0")                                       # Research Engine quality gate: "low debt" = debt / equity at or under this (the order gives no number)
DE_EXEMPT = os.environ.get("SURGE_HZ_DE_EXEMPT", "bank|financ|nbfc|insurance|lending")   # sectors whose debt / equity is structurally high (a bank's deposits): the debt test is not applied there; "" = apply to all
QUALITY_HALF = _f("SURGE_HZ_QUALITY_HALF", "0.5")                                    # owner, 11 Dec 17:02 IST: a stock that fails quality or lacks 8 quarters of data is taken at half size
CORE_MAX_RISK_PCT = _f("SURGE_HZ_CORE_MAX_RISK_PCT", "15")                           # Core: a base wider than this halves the position (it is not a cap)
CORE_RECLAIM_VOL = _f("SURGE_HZ_CORE_RECLAIM_VOL", "1.5")                            # Core: the 200-day reclaim is a breakout of a pivot, so it needs the VSA volume expansion too (0 = off)
TREND_TRAIL_ONLY = True                                                           # Trend and Core exit on the trail alone (no target exit)
RUNWAY = {"near": int(_f("SURGE_HZ_RUNWAY_NEAR", "63")), "medium": int(_f("SURGE_HZ_RUNWAY_MEDIUM", "126")), "long": int(_f("SURGE_HZ_RUNWAY_LONG", "252"))}   # sessions after the entry for a signal to count as mature
READY_VOL = _f("SURGE_READY_VOL", "1.5")
READY_LOOK = int(_f("SURGE_READY_LOOK", "5"))
NEAR_HIGH_PCT = _f("SURGE_WATCH_NEAR_HIGH_PCT", "3.0")
PIVOT_OFFSET_PCT = _f("SURGE_HZ_PIVOT_OFFSET_PCT", "0.25")
EXPIRY = int(_f("SURGE_HZ_EXPIRY", "5"))
BASE_LOOK = int(_f("SURGE_HZ_BASE_LOOK", "40"))
MEDIUM_BASE_BARS = int(_f("SURGE_HZ_MEDIUM_BASE_BARS", "40"))
LONG_BASE_LOOK = int(_f("SURGE_HZ_LONG_BASE_LOOK", "504"))
LONG_BASE_MIN = int(_f("SURGE_HZ_LONG_BASE_MIN", "252"))
GAP_PCT = _f("SURGE_HZ_GAP_PCT", "4")
GAP_VOL_X = _f("SURGE_HZ_GAP_VOL_X", "5")
POCKET_LOOK = int(_f("SURGE_HZ_POCKET_LOOK", "10"))
PULL_LEG = int(_f("SURGE_HZ_PULL_LEG", "30"))
PULL_DEPTH_PCT = _f("SURGE_HZ_PULL_DEPTH_PCT", "5")
PULL_VOL_X = _f("SURGE_HZ_PULL_VOL_X", "0.9")
EMA_TOUCH_ATR = _f("SURGE_HZ_EMA_TOUCH_ATR", "0.25")
SPRING_FRESH = int(_f("SURGE_HZ_SPRING_FRESH", "5"))
SPRING_EVIDENCE = int(_f("SURGE_HZ_SPRING_EVIDENCE", "40"))
RECLAIM_FRESH = int(_f("SURGE_HZ_RECLAIM_FRESH", "3"))
SC_VOL_X = _f("SURGE_HZ_SC_VOL_X", "2.5")
SC_RANGE_ATR = _f("SURGE_HZ_SC_RANGE_ATR", "1.5")
SC_LOOK = int(_f("SURGE_HZ_SC_LOOK", "120"))
AR_ATR = _f("SURGE_HZ_AR_ATR", "3")
ST_VOL_X = _f("SURGE_HZ_ST_VOL_X", "0.8")
ST_FRESH = int(_f("SURGE_HZ_ST_FRESH", "25"))
DELIV_X = _f("SURGE_HZ_DELIV_X", "1.5")
DELIV_LOOK = int(_f("SURGE_HZ_DELIV_LOOK", "5"))
OBV_HIGH_WIN = int(_f("SURGE_HZ_OBV_HIGH_WIN", "60"))
CLIMAX_X = _f("SURGE_HZ_CLIMAX_X", "5")
CLIMAX_RANGE_ATR = _f("SURGE_HZ_CLIMAX_RANGE_ATR", "1.5")
UPTHRUST_WIN = int(_f("SURGE_HZ_UPTHRUST_WIN", "50"))
UPTHRUST_CLOSE_POS = _f("SURGE_HZ_UPTHRUST_CLOSE_POS", "0.25")
EXH_LOOK = int(_f("SURGE_HZ_EXH_LOOK", "3"))
UP_WIN = int(_f("SURGE_HZ_UP_WIN", "20"))                                          # the upthrust must make a new high over this many sessions
UP_VOL_X = _f("SURGE_HZ_UP_VOL_X", "2")                                            # ... on more than this multiple of the 50-day volume
SMART_SIZE = os.environ.get("SURGE_HZ_SMART_SIZE", "0") == "1"                     # the 17:02 sizing formula has no smart-money term: off (the tier is still reported)
MIN_GAP_ATR = _f("SURGE_HZ_MIN_GAP_ATR", "0.25")
POC_LOOK = int(_f("SURGE_HZ_POC_LOOK", "120"))
POC_BINS = int(_f("SURGE_HZ_POC_BINS", "30"))
PROMOTER_UP_PP = _f("SURGE_HZ_PROMOTER_UP_PP", "0.1")
PROMOTER_TOL_PP = _f("SURGE_HZ_PROMOTER_TOL_PP", "0.25")
INST_EXIT_PP = _f("SURGE_HZ_INST_EXIT_PP", "1.0")
TIER_STEALTH_R = _f("SURGE_HZ_TIER_STEALTH_R", "0.5")
NOCONV_RELVOL = _f("SURGE_HZ_NOCONV_RELVOL", "1.0")
STEALTH_BAND_PCT = _f("SURGE_HZ_STEALTH_BAND_PCT", "15")
STEALTH_FLAT_PCT = _f("SURGE_HZ_STEALTH_FLAT_PCT", "10")
STEALTH_DRY_X = _f("SURGE_HZ_STEALTH_DRY_X", "0.85")
STEALTH_BONUS = _f("SURGE_HZ_STEALTH_BONUS", "15")
HIDDEN_BONUS = _f("SURGE_HZ_HIDDEN_BONUS", "15")
HIDDEN_WITHIN_PCT = _f("SURGE_HZ_HIDDEN_WITHIN_PCT", "10")
BOTTOM_RS = _f("SURGE_HZ_TURNAROUND_RS", "80")
RISK_OFF_MULT = _f("SURGE_HZ_RISK_OFF_MULT", "0.5")
BOTTOM_MULT = _f("SURGE_HZ_BOTTOM_SECTOR_MULT", "0.5")


# ---------------------------------------------------------------------------------------------- small helpers
def _r(x, nd=2):
    try:
        return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def ma(b, name: str) -> np.ndarray:
    """A moving-average array of the bars, built once and kept on the object. ema<N> or sma150."""
    k = f"_hz_{name}"
    if not hasattr(b, k):
        if name == "sma150":
            arr = b.sma150
        elif name.startswith("sma"):
            n_ = int(name[3:])
            c_ = np.asarray(b.c, float)
            cs_ = np.concatenate([[0.0], np.cumsum(np.nan_to_num(c_))])
            arr = np.full(len(c_), np.nan)
            if len(c_) >= n_:
                arr[n_ - 1:] = (cs_[n_:] - cs_[:-n_]) / n_
        else:
            arr = ema(np.asarray(b.c, float), int(name[3:]))
        setattr(b, k, np.asarray(arr, float))
    return getattr(b, k)


def _ok(*xs) -> bool:
    return all(x is not None and np.isfinite(x) for x in xs)


def turnover(b, j: int, win: int = 50) -> float:
    """Average daily turnover in rupees over the last `win` sessions up to and including j (close x volume)."""
    a = max(0, j - win + 1)
    x = np.asarray(b.c[a:j + 1], float) * np.asarray(b.v[a:j + 1], float)
    x = x[np.isfinite(x)]
    return float(x.mean()) if len(x) else float("nan")


def weekly_ok(b, j: int) -> bool:
    """The weekly-trend check (order of 11 Dec 11:37 IST): the close is above the 30-week average. The daily bars' 150-session average stands in for the 30-week average of weekly closes (30 weeks x 5 sessions)."""
    s150 = b.sma150[j]
    return bool(_ok(s150) and b.c[j] > s150)


def earnings_within(events, b, j: int, days: int = EARN_BLOCK_DAYS) -> bool | None:
    """True when the symbol has a results date from the signal date to `days` calendar days after it (the order blocks Trend / Core entries then). None when there is no results calendar for the symbol (cannot be
    evaluated: not a block). events = the sorted np.datetime64[D] results dates of the symbol."""
    if events is None or len(events) == 0:
        return None
    d0 = np.datetime64(b.date[j], "D")
    k = int(np.searchsorted(events, d0, side="left"))
    return bool(k < len(events) and events[k] <= d0 + np.timedelta64(days, "D"))


def stage(b, j: int):
    """(stage 1-4 or None, early Stage 2 flag): the engine's own Weinstein stage from the 30-week average."""
    import surge_layers_a as LA
    st, _ = LA.stage_of(b, j)
    early = False
    if st == 2:
        early, _v = LA._early_stage2(b, j)
    return st, early


# ---------------------------------------------------------------------------------------------- archetype detectors
def breakout(b, j: int) -> dict | None:
    """A. CONFIRMED: the latest close above the prior 52-week high on more than READY_VOL x the 50-day volume within READY_LOOK sessions, still at or above that pivot. PENDING: not broken out and the
    close within NEAR_HIGH_PCT below the 52-week high: a buy-stop at the 52-week high + PIVOT_OFFSET_PCT. None otherwise. base_len = sessions between the bar that set the pivot and the breakout / today."""
    hit = None
    for k in (range(j, j + 1) if DESKS_ON else range(max(1, j - READY_LOOK + 1), j + 1)):             # Trend Desk: the breakout is today's bar, entry at the next open
        ph, rv = b.high52[k - 1], b.relvol[k]
        if np.isnan(ph) or np.isnan(rv):
            continue
        if b.c[k] > ph and rv > READY_VOL:
            hit = {"bar": k, "pivot": float(ph), "relvol": float(rv)}
    if hit is not None and b.c[j] >= hit["pivot"]:
        k = hit["bar"]
        prev = np.flatnonzero(b.h[max(0, k - 252):k] >= hit["pivot"] * 0.999)
        base_len = int(k - (max(0, k - 252) + prev[-1])) if len(prev) else int(min(252, k))
        return {"mode": "confirmed", "pivot": hit["pivot"], "trigger": None, "base_len": base_len, "sessions_ago": j - k, "relvol": hit["relvol"]}
    h52 = b.high52[j]
    if not DESKS_ON and not np.isnan(h52) and h52 > 0 and b.c[j] >= (1.0 - NEAR_HIGH_PCT / 100.0) * h52:
        a = max(0, j - 251)
        base_len = int(j - (a + int(np.argmax(b.h[a:j + 1]))))
        return {"mode": "pending", "pivot": float(h52), "trigger": float(h52) * (1.0 + PIVOT_OFFSET_PCT / 100.0), "base_len": base_len, "sessions_ago": None, "relvol": None}
    return None


def bullish_engulfing(b, j: int) -> bool:
    return bool(j >= 1 and b.c[j] > b.o[j] and b.c[j - 1] < b.o[j - 1] and b.o[j] <= b.c[j - 1] and b.c[j] >= b.o[j - 1])


def hammer(b, j: int) -> bool:
    rng = float(b.h[j] - b.l[j])
    if rng <= 0:
        return False
    body = abs(float(b.c[j] - b.o[j]))
    lower = float(min(b.o[j], b.c[j]) - b.l[j])
    return bool(lower >= max(2.0 * body, 0.5 * rng) and (b.c[j] - b.l[j]) / rng >= 0.6)


def pullback(b, j: int) -> dict | None:
    """B, the Trend Desk's 50EMA pullback (order of 11 Dec 11:37 IST), valid only with CONFLUENCE: (1) the last three lows reached the 50EMA (within EMA_TOUCH_ATR x ATR) and the close is back above it; (2) the
    pullback low sits inside the FIB_LO-FIB_HI (38.2-61.8%) retracement of the prior swing (the swing low in the FIB_SWING_LOOK sessions before the swing high, up to the swing high of the last PULL_LEG sessions; the
    swing must be at least FIB_LEG_MIN_PCT); (3) a bullish reversal candle (engulfing or hammer) on today's bar; the pullback itself was shallow (at least PULL_DEPTH_PCT) on light volume. The entry is a buy-stop at the
    break of the reversal candle's high (`trigger`, one tick above it)."""
    if j < 60 or not _ok(b.atr14[j]):
        return None
    atr = float(b.atr14[j])
    a = j - PULL_LEG + 1
    pk = a + int(np.argmax(b.h[a:j + 1]))
    if pk > j - 3:
        return None
    depth = 100.0 * (float(b.h[pk]) - float(np.min(b.l[pk + 1:j + 1]))) / float(b.h[pk])
    if depth < PULL_DEPTH_PCT:
        return None
    leg = b.relvol[pk + 1:j]
    leg = leg[np.isfinite(leg)]
    if not len(leg) or float(leg.mean()) > PULL_VOL_X:
        return None
    lo3 = float(np.min(b.l[j - 2:j + 1]))
    e = float(ma(b, "ema50")[j])
    if not (lo3 <= e + EMA_TOUCH_ATR * atr and b.c[j] >= e):
        return None
    if not (bullish_engulfing(b, j) or hammer(b, j)):
        return None
    top = float(b.h[pk])
    swing_low = float(np.min(b.l[max(0, pk - FIB_SWING_LOOK):pk + 1]))
    if not top > swing_low or 100.0 * (top - swing_low) / swing_low < FIB_LEG_MIN_PCT:
        return None
    retr = (top - lo3) / (top - swing_low)
    if not (FIB_LO <= retr <= FIB_HI):
        return None
    return {"ema": 50, "ema_value": e, "support": e, "depth_pct": depth, "leg_relvol": float(leg.mean()), "candle": "engulfing" if bullish_engulfing(b, j) else "hammer",
            "retracement_pct": 100.0 * retr, "swing_high": top, "swing_low": swing_low, "trigger": _tick(float(b.h[j]) + 0.05), "candle_high": float(b.h[j]), "expiry": B_EXPIRY}


def gap_day(b, j: int) -> dict | None:
    """D, the Event Desk: today gapped up by more than GAP_PCT on more than GAP_VOL_X x the 50-day volume (catalyst, then volume, then structure). Structure: the day closed above the highest high of the prior
    D_PIVOT_LOOK sessions (a pivot break; `pivot_break`). The order's entry is a buy-stop at the 15-minute high of the gap day, which daily bars cannot show: the daily proxy is a buy-stop (`trigger`) one tick over the
    gap day's HIGH (never lower than the 15-minute high, so this entry is later and dearer), live for D_EXPIRY sessions and cancelled when the fill would be more than NOCHASE_PCT over the gap-day close."""
    g, rv = b.gap_pct[j], b.relvol[j]
    if _ok(g, rv) and g > GAP_PCT and rv > GAP_VOL_X:
        prior = float(np.max(b.h[max(0, j - D_PIVOT_LOOK):j])) if j >= 1 else float("nan")
        return {"gap_pct": float(g), "relvol": float(rv), "gap_low": float(b.l[j]), "gap_high": float(b.h[j]), "gap_close": float(b.c[j]), "pivot_break": bool(np.isfinite(prior) and b.c[j] > prior),
                "trigger": _tick(float(b.h[j]) + 0.05), "expiry": D_EXPIRY}
    return None


def pocket_pivot(b, j: int) -> dict | None:
    """E. An up-day whose volume is above the highest down-day volume of the prior POCKET_LOOK sessions (at least one down-day in them)."""
    if j < POCKET_LOOK + 1 or not b.c[j] > b.c[j - 1]:
        return None
    ks = np.arange(j - POCKET_LOOK, j)
    down = ks[b.c[ks] < b.c[ks - 1]]
    if not len(down):
        return None
    mx = float(np.max(b.v[down]))
    if b.v[j] > mx:
        return {"vol_over_down_max": float(b.v[j] / mx) if mx > 0 else None, "down_days": int(len(down))}
    return None


def spring_age(b, j: int, look: int = 40, support_win: int = 60, recover: int = 3):
    """Sessions since the latest Spring: a low below the lowest low of the prior 60 sessions, a close back above that old low within 3 sessions, and still above it today. None when there is none."""
    best = None
    for k in range(max(support_win, j - look), j + 1):
        sup = float(np.min(b.l[k - support_win:k]))
        if b.l[k] < sup:
            back = next((m for m in range(k, min(k + recover, j) + 1) if b.c[m] > sup), None)
            if back is not None and b.c[j] > sup:
                best = j - k
    return best


def climax_sequence(b, j: int) -> dict | None:
    """Selling Climax -> Automatic Rally -> Secondary Test on low volume (Volume Spread Analysis; no RSI).
    SC: a wide-range bar (>= SC_RANGE_ATR x ATR) on >= SC_VOL_X x the 50-day volume that sets a 60-session low with the close below the 50-day average.
    AR: within 10 sessions a high at least AR_ATR x ATR above the SC close.  ST: after the AR (3+ sessions on), a bar whose low is within 1 ATR of the SC low (above or below it) on <= ST_VOL_X x
    the 50-day volume, closing in the upper half; within ST_FRESH sessions of today, with today's close above the ST low."""
    lo = max(70, j - SC_LOOK)
    for k in range(j - 12, lo, -1):
        rv, ra, at, s50 = b.relvol[k], b.range_atr[k], b.atr14[k], b.sma50[k]
        if not _ok(rv, ra, at, s50):
            continue
        if rv < SC_VOL_X or ra < SC_RANGE_ATR or b.c[k] >= s50:
            continue
        if b.l[k] > np.min(b.l[k - 60:k]):
            continue
        atr = float(at)
        seg = b.h[k + 1:k + 11]
        if not len(seg) or float(seg.max()) - float(b.c[k]) < AR_ATR * atr:
            continue
        ar = k + 1 + int(np.argmax(seg))
        for m in range(max(ar + 3, j - ST_FRESH), j + 1):
            lm, rvm = float(b.l[m]), b.relvol[m]
            if np.isfinite(rvm) and rvm <= ST_VOL_X and abs(lm - float(b.l[k])) <= atr and b.close_pos[m] >= 0.5 and b.c[j] > lm:
                return {"sc": int(k), "ar": int(ar), "st": int(m), "sc_low": float(b.l[k])}
    return None


def wyckoff(b, j: int, stg: int | None, early: bool) -> dict | None:
    """C. Stage 1 (or Stage 2 for under 40 sessions) with a fresh Spring, or a fresh reclaim of the 200-day average backed by Wyckoff evidence. Reclaim = the close is above the 200-day average today and
    was at or below it on one of the previous RECLAIM_FRESH sessions."""
    if j < max(LONG_BASE_MIN, 260) or stg is None or not (stg == 1 or (stg == 2 and early)):
        return None
    sa = spring_age(b, j, look=SPRING_EVIDENCE)
    s200 = b.sma200
    reclaim = bool(_ok(s200[j]) and b.c[j] > s200[j] and np.any(b.c[j - RECLAIM_FRESH:j] <= s200[j - RECLAIM_FRESH:j]))
    seq = climax_sequence(b, j) if reclaim else None
    spring_fresh = sa is not None and sa <= SPRING_FRESH
    evidence = sa is not None or seq is not None
    if spring_fresh or (reclaim and evidence):
        return {"spring_age": sa, "spring_fresh": bool(spring_fresh), "reclaim_200": reclaim, "sc_ar_st": seq, "trigger": "spring" if spring_fresh else "reclaim of the 200-day average"}
    return None


# ---------------------------------------------------------------------------------------------- gates and modifiers
def smart_money(b, j: int, dv=None) -> dict:
    """The hard filter: delivery % above DELIV_X x its prior-20-session mean on any of the last DELIV_LOOK sessions known at j (dv = delivery % aligned to the bars, already lagged: bar j carries what was known at
    the close of j-1), OR OBV at a new OBV_HIGH_WIN-session high. passed is None only when neither source exists."""
    deliv_ok = None
    if dv is not None:
        deliv_ok = False
        for k in range(max(21, j - DELIV_LOOK + 1), j + 1):
            x, hist = dv[k], dv[k - 20:k]
            hist = hist[np.isfinite(hist)]
            if np.isfinite(x) and len(hist) >= 10 and hist.mean() > 0 and x > DELIV_X * hist.mean():
                deliv_ok = True
                break
    obv_ok = bool(j >= OBV_HIGH_WIN and b.obv[j] >= np.max(b.obv[j - OBV_HIGH_WIN:j + 1]) and b.obv[j] > b.obv[j - OBV_HIGH_WIN])
    passed = bool(deliv_ok) or obv_ok
    why = [n for n, v in (("delivery above 1.5x its 20-session mean", deliv_ok), (f"OBV at a {OBV_HIGH_WIN}-session high", obv_ok)) if v]
    return {"passed": passed, "delivery": deliv_ok, "obv_high": obv_ok, "reasons": why or ["no institutional footprint (delivery spike or OBV high)"], "delivery_known": dv is not None}


def exhaustion_v2(b, j: int) -> dict:
    """The only two blocks: a volume climax (relvol >= CLIMAX_X, range >= CLIMAX_RANGE_ATR x ATR, close in the bottom half) or a VSA upthrust (a new UPTHRUST_WIN-session high that closes in the bottom
    quarter of its range), on any of the last EXH_LOOK sessions. RSI, extension and divergence are not used."""
    reasons = []
    for k in range(max(UPTHRUST_WIN, j - EXH_LOOK + 1), j + 1):
        rv, ra = b.relvol[k], b.range_atr[k]
        if _ok(rv, ra) and rv >= CLIMAX_X and ra >= CLIMAX_RANGE_ATR and b.close_pos[k] < 0.5:
            reasons.append(f"volume climax {rv:.1f}x on a {ra:.1f} ATR candle closing in the bottom half, {j - k} session(s) ago")
        if b.h[k] > np.max(b.h[k - UPTHRUST_WIN:k]) and b.close_pos[k] <= UPTHRUST_CLOSE_POS:
            reasons.append(f"upthrust: a new {UPTHRUST_WIN}-session high that closed in the bottom quarter of its range, {j - k} session(s) ago")
    return {"blocked": bool(reasons), "reasons": reasons}


def vsa_upthrust(b, j: int) -> dict:
    """THE exhaustion gate (owner, 11 Dec 17:02 IST): a true VSA upthrust is the only block: a new UP_WIN-session high (20) that closes in the bottom 25% of the day's range on more than UP_VOL_X (2x) the 50-day average
    volume, on any of the last EXH_LOOK sessions. RSI, extension, divergence and the volume climax are not used: institutional momentum stocks stay overbought."""
    reasons = []
    for k in range(max(UP_WIN, j - EXH_LOOK + 1), j + 1):
        if b.h[k] > np.max(b.h[k - UP_WIN:k]) and _ok(b.close_pos[k], b.relvol[k]) and b.close_pos[k] <= UPTHRUST_CLOSE_POS and b.relvol[k] > UP_VOL_X:
            reasons.append(f"VSA upthrust: a new {UP_WIN}-session high that closed in the bottom quarter of its range on {b.relvol[k]:.1f}x volume, {j - k} session(s) ago")
    return {"blocked": bool(reasons), "reasons": reasons}


def hidden_strength(b, j: int, index_close) -> bool:
    """Price consolidating (not at a new 252-session closing high, within HIDDEN_WITHIN_PCT of it) while close / index is at a 252-session high."""
    if index_close is None or j < 252:
        return False
    px = np.asarray(b.c[j - 251:j + 1], float)
    ix = np.asarray(index_close[j - 251:j + 1], float)
    if not (np.isfinite(ix).all() and (ix > 0).all()):
        return False
    line = px / ix
    top = float(px.max())
    return bool(b.c[j] < top and b.c[j] >= top * (1.0 - HIDDEN_WITHIN_PCT / 100.0) and line[-1] >= line.max())


def _asof_date(b, j):
    return b.date[j].astype("datetime64[D]").astype(object)


def promoter_state(share, sym, b, j) -> dict:
    """Promoter holding from the as-of shareholding table (publishable on the signal date): `up` = latest quarter above the one before by PROMOTER_UP_PP; `stable_or_rising` = no fall of more than PROMOTER_TOL_PP
    over one quarter and PROMOTER_TOL_PP x 2 over two; `inst_exiting` = FII + DII holding down by INST_EXIT_PP or more over one quarter. All None when the table has no usable rows."""
    out = {"known": False, "up": None, "stable_or_rising": None, "inst_exiting": None, "promoter_change_pp": None}
    sh = share.get(sym) if share else None
    if sh is None:
        return out
    rows = sh.last_n(_asof_date(b, j), 3)
    prom = [r.get("promoter_pct") for r in rows if r.get("promoter_pct") is not None and np.isfinite(r.get("promoter_pct"))]
    if len(prom) >= 2:
        d1 = prom[-1] - prom[-2]
        d2 = prom[-1] - prom[0] if len(prom) >= 3 else d1
        out.update(known=True, up=bool(d1 >= PROMOTER_UP_PP), stable_or_rising=bool(d1 >= -PROMOTER_TOL_PP and d2 >= -2 * PROMOTER_TOL_PP), promoter_change_pp=round(float(d1), 2))
    inst = [(r.get("fii_pct"), r.get("dii_pct")) for r in rows]
    inst = [a + c for a, c in inst if a is not None and c is not None and np.isfinite(a) and np.isfinite(c)]
    if len(inst) >= 2:
        out["inst_exiting"] = bool(inst[-1] - inst[-2] <= -INST_EXIT_PP)
    return out


def fundamentals_intact(fund, sym, b, j) -> dict:
    """Revenue and profit growth intact: the trailing four quarters against the four before them, both revenue and PAT up, and trailing PAT above zero. Needs eight published quarters, else known = False (never assumed intact)."""
    out = {"known": False, "intact": None, "rev_growth_pct": None, "pat_growth_pct": None}
    fa = fund.get(sym) if fund else None
    if fa is None:
        return out
    rows = fa.last_n(_asof_date(b, j), 8)
    if len(rows) < 8:
        return out
    try:
        rev = [float(r["revenue"]) for r in rows]
        pat = [float(r["pat"]) for r in rows]
    except (TypeError, ValueError, KeyError):
        return out
    if not (np.isfinite(rev).all() and np.isfinite(pat).all()):
        return out
    r1, r0, p1, p0 = sum(rev[4:]), sum(rev[:4]), sum(pat[4:]), sum(pat[:4])
    if r0 <= 0:
        return out
    out.update(known=True, rev_growth_pct=round(100 * (r1 / r0 - 1), 1), pat_growth_pct=None if p0 <= 0 else round(100 * (p1 / p0 - 1), 1), intact=bool(r1 > r0 and p1 > 0 and (p0 <= 0 or p1 > p0)))
    return out


def stealth_accumulation(b, j: int, index_close) -> dict:
    """Stealth accumulation before a breakout (the order of 11 Dec 04:47 IST): price flat or sideways (30-session range within STEALTH_BAND_PCT of the price and the 40-session change within STEALTH_FLAT_PCT) AND at
    least two of: the RS line (close / index) at a 252-session high; OBV trending up while price is flat (above its 20-day average and above its level 30 sessions ago); volume drying up on down days (the average
    down-day volume of the last 30 sessions at most STEALTH_DRY_X x the 50-day average, with at least 3 down-days)."""
    out = {"stealth": False, "flat": False, "rs_high": False, "obv_up": False, "dry_down": False}
    if j < 252 or not _ok(b.vavg50[j], b.obv_sma20[j]) or b.vavg50[j] <= 0:
        return out
    seg = slice(j - 29, j + 1)
    band = 100.0 * (float(np.max(b.h[seg])) - float(np.min(b.l[seg]))) / float(np.mean(b.c[seg]))
    chg = 100.0 * abs(float(b.c[j]) / float(b.c[j - 40]) - 1.0)
    out["flat"] = bool(band <= STEALTH_BAND_PCT and chg <= STEALTH_FLAT_PCT)
    if index_close is not None:
        ix = np.asarray(index_close[j - 251:j + 1], float)
        px = np.asarray(b.c[j - 251:j + 1], float)
        if np.isfinite(ix).all() and (ix > 0).all():
            line = px / ix
            out["rs_high"] = bool(line[-1] >= line.max())
    out["obv_up"] = bool(b.obv[j] > b.obv_sma20[j] and b.obv[j] > b.obv[j - 30])
    ks = np.arange(j - 29, j + 1)
    dn = ks[b.c[ks] < b.c[ks - 1]]
    out["dry_down"] = bool(len(dn) >= 3 and float(np.mean(b.v[dn])) <= STEALTH_DRY_X * float(b.vavg50[j]))
    out["stealth"] = bool(out["flat"] and (out["rs_high"] + out["obv_up"] + out["dry_down"]) >= 2)
    return out


def core_setup(b, j: int, stg: int | None, early: bool) -> dict | None:
    """C, the Core Desk's trigger (order of 11 Dec 11:15 IST): the 200-day average reclaimed (today's close above it, at least one of the previous RECLAIM_FRESH closes at or below it) in a Stage 1 stock or one in
    Stage 2 for under 40 sessions (gate 1: Stage 1 to Stage 2 transition, above the 200-day average)."""
    if j < max(LONG_BASE_MIN, 260) or stg is None or not (stg == 1 or (stg == 2 and early)):
        return None
    s200 = b.sma200
    if not (_ok(s200[j]) and b.c[j] > s200[j] and np.any(b.c[j - RECLAIM_FRESH:j] <= s200[j - RECLAIM_FRESH:j])):
        return None
    if CORE_RECLAIM_VOL > 0 and not (_ok(b.relvol[j]) and b.relvol[j] > CORE_RECLAIM_VOL):                  # a breakout of a pivot needs the VSA volume expansion (order of 11:37: every desk)
        return None
    return {"trigger": "reclaim of the 200-day average", "sma200": float(s200[j]), "stage": stg, "early_stage2": bool(early), "relvol": float(b.relvol[j])}


def fundamentals_growth(fund, sym, b, j) -> dict:
    """Gate 2, fundamentals: revenue and profit growth (the trailing four published quarters over the four before) both above CORE_GROWTH_PCT. Needs eight published quarters: otherwise known = False, a DATA GAP (never
    a pass, never a fail). The growth over one year is the CAGR the order asks for."""
    out = {"known": False, "ok": None, "rev_growth_pct": None, "pat_growth_pct": None}
    fa = fund.get(sym) if fund else None
    if fa is None:
        return out
    rows = fa.last_n(_asof_date(b, j), 8)
    if len(rows) < 8:
        return out
    try:
        rev = [float(r["revenue"]) for r in rows]
        pat = [float(r["pat"]) for r in rows]
    except (TypeError, ValueError, KeyError):
        return out
    if not (np.isfinite(rev).all() and np.isfinite(pat).all()):
        return out
    r1, r0, p1, p0 = sum(rev[4:]), sum(rev[:4]), sum(pat[4:]), sum(pat[:4])
    if r0 <= 0 or p0 <= 0:
        out["known"] = True
        out["ok"] = False                                                        # a base of zero or a loss has no meaningful growth rate: not above 20%
        return out
    g_r, g_p = 100.0 * (r1 / r0 - 1.0), 100.0 * (p1 / p0 - 1.0)
    out.update(known=True, rev_growth_pct=round(g_r, 1), pat_growth_pct=round(g_p, 1), ok=bool(g_r > CORE_GROWTH_PCT and g_p > CORE_GROWTH_PCT))
    return out


def core_gates(b, j: int, sym, share, fund, index_close=None) -> dict:
    """The Core Desk's sequence (order of 11 Dec 11:37 IST): FUNDAMENTALS (8 quarters: revenue and profit growth above CORE_GROWTH_PCT) -> PROMOTER HOLDING (stable or rising) -> MONTHLY / WEEKLY TREND (the close above
    the 30-week average) -> DAILY ACCUMULATION (OBV rising while price is flat). Missing data in either of the first two steps is a DATA GAP (not evaluated), never a pass or a fail. `blocked_at` = the first step not passed."""
    fu = fundamentals_growth(fund, sym, b, j)
    pr = promoter_state(share, sym, b, j)
    st = stealth_accumulation(b, j, index_close)
    steps = []
    steps.append(("fundamentals (8 quarters)", "gap" if not fu["known"] else ("pass" if fu["ok"] else "fail")))
    steps.append(("promoter holding", "gap" if not pr["known"] else ("pass" if pr["stable_or_rising"] else "fail")))
    wk = weekly_ok(b, j)
    steps.append(("weekly trend (above the 30-week average)", "pass" if wk else "fail"))
    footprint = bool(st["flat"] and st["obv_up"])
    steps.append(("daily accumulation (OBV rising while price is flat)", "pass" if footprint else "fail"))
    gap, fails = [], []
    if not fu["known"]:
        gap.append("fewer than 8 quarters of fundamentals")
    elif not fu["ok"]:
        fails.append(f"revenue / profit growth not above {CORE_GROWTH_PCT:g}%")
    if not pr["known"]:
        gap.append("no promoter holding history")
    elif not pr["stable_or_rising"]:
        fails.append("promoter holding falling")
    if not wk:
        fails.append("below the 30-week average")
    if not footprint:
        fails.append("no accumulation footprint (OBV rising while price flat)")
    status = "DATA_GAP" if gap else ("WATCHLIST" if fails else "READY")
    first = next((n for n, v in steps if v != "pass"), None)
    return {"status": status, "data_gap": gap, "fails": fails, "promoter": pr, "growth": fu, "footprint": footprint, "stealth": st, "steps": steps, "blocked_at": first}


def size_tier(b, j: int, dv=None, index_close=None) -> dict:
    """Smart-money sizing (orders of 11 Dec 11:15 / 11:37 IST), a size and never a block: HIGH = delivery above 1.5x its 20-session mean on a recent session OR OBV at a 60-session high: 1.0R. Otherwise 0.5R;
    flagged STEALTH when the relative-strength line (close / the market index) is at a 252-session high while price is flat (low delivery but the RS line says it is being accumulated), else LOW."""
    sm = smart_money(b, j, dv)
    high = bool(sm["delivery"]) or bool(sm["obv_high"])
    if high:
        return {"tier": "HIGH", "tier_r": 1.0, "reasons": sm["reasons"], "delivery_known": sm["delivery_known"]}
    sa = stealth_accumulation(b, j, index_close)
    if sa["flat"] and sa["rs_high"]:
        return {"tier": "STEALTH", "tier_r": TIER_STEALTH_R, "reasons": ["RS line at a 252-session high while price is flat"], "delivery_known": sm["delivery_known"]}
    return {"tier": "LOW", "tier_r": TIER_STEALTH_R, "reasons": ["low delivery, no OBV high"], "delivery_known": sm["delivery_known"]}


def size_multiplier(sector_rank, n_sectors, rs_pct, regime_label) -> dict:
    """The sector modifier (order of 11 Dec 11:15 IST): top 3 sectors 1.0, bottom 3 BOTTOM_MULT (0.5), the rest 1.0. Two earlier modifiers are off unless switched on (SURGE_HZ_TURNAROUND, SURGE_HZ_REGIME_SIZE): the
    RS-above-80 exception for a bottom-3 sector, and halving everything in a risk-off regime. A missing rank never blocks."""
    m, notes = 1.0, []
    if sector_rank is not None and np.isfinite(sector_rank) and n_sectors is not None and n_sectors >= 6:
        if sector_rank > n_sectors - 3:
            if TURNAROUND and rs_pct is not None and np.isfinite(rs_pct) and rs_pct > BOTTOM_RS:
                notes.append("Turnaround Leader: RS above 80 in a bottom-3 sector")
            else:
                m *= BOTTOM_MULT
                notes.append("bottom-3 sector")
        elif sector_rank <= 3:
            notes.append("top-3 sector")
    if REGIME_SIZE and regime_label == "risk_off":
        m *= RISK_OFF_MULT
        notes.append("risk-off regime")
    return {"size_r": m, "notes": notes}


# ---------------------------------------------------------------------------------------------- levels
def poc(b, j: int) -> float | None:
    """Volume point of control: the centre of the price bin (POC_BINS bins over the last POC_LOOK sessions' range) holding the most volume, volume placed at each bar's typical price (a daily-bar approximation)."""
    a = max(0, j - POC_LOOK + 1)
    lo, hi = float(np.min(b.l[a:j + 1])), float(np.max(b.h[a:j + 1]))
    if hi <= lo:
        return None
    tp = (b.h[a:j + 1] + b.l[a:j + 1] + b.c[a:j + 1]) / 3.0
    idx = np.minimum(((tp - lo) / (hi - lo) * POC_BINS).astype(int), POC_BINS - 1)
    vol = np.bincount(idx, weights=np.nan_to_num(b.v[a:j + 1]), minlength=POC_BINS)
    return float(lo + (int(np.argmax(vol)) + 0.5) * (hi - lo) / POC_BINS) if vol.max() > 0 else None


def resistances(b, j: int, ref: float, atr: float) -> list[tuple[float, str]]:
    """Structural levels above ref + MIN_GAP_ATR x ATR, ascending: confirmed swing highs (5 each side, 252 sessions), the 52-week high, the volume point of control."""
    gap, out = MIN_GAP_ATR * atr, []
    for i in b.pivots_before("high", 5, j, lo=max(0, j - 252)):
        p = float(b.h[int(i)])
        if p > ref + gap:
            out.append((p, "prior swing high"))
    h52 = b.high52[j]
    if _ok(h52) and h52 > ref + gap:
        out.append((float(h52), "52-week high"))
    pc = poc(b, j)
    if pc is not None and pc > ref + gap:
        out.append((pc, "volume point of control"))
    return sorted(out)


def plan(b, j: int, arch: str, ref: float, info: dict | None = None) -> dict | None:
    """The structural levels for one stock-day under one archetype's rules (the router passes the detector's `info`; the study's control rows pass None and get the same construction from the bars alone).
    ref = the price the entry is estimated at (the close for a next-open entry, the buy-stop for a pending breakout). None when no valid stop below ref or no ATR exists."""
    info = info or {}
    if not _ok(b.atr14[j]) or b.atr14[j] <= 0 or ref <= 0:
        return None
    atr = float(b.atr14[j])
    gap = MIN_GAP_ATR * atr
    horizon, pivot, base_low, support, note = "near", None, None, None, ""
    stop_capped = False
    if arch == "A":
        h52 = b.high52[j]
        bl = info.get("base_len")
        if bl is None:
            w = max(0, j - 251)
            bl = j - (w + int(np.argmax(b.h[w:j + 1])))
        bl_c = int(min(max(bl, A_BASE_MIN), A_BASE_MAX))
        ago = int(info.get("sessions_ago") or 0)
        a = max(0, j - ago - bl_c)                                                   # the base proper: from the bar that set the pivot to today (at least A_BASE_MIN, at most A_BASE_MAX sessions)
        base_low = float(np.min(b.l[a:j + 1]))
        support = base_low
        pivot = float(info.get("pivot") if info.get("pivot") is not None else (h52 if _ok(h52) else np.max(b.h[a:j + 1])))
        horizon = "medium" if (DESKS_ON or bl >= MEDIUM_BASE_BARS) else "near"
        note = f"base low {base_low:,.2f} ({bl_c}-session base)"
    elif arch == "B":
        e50 = float(ma(b, "ema50")[j])
        lo3 = float(np.min(b.l[j - 2:j + 1]))
        sup = info.get("support")
        support = float(sup) if sup is not None else min(e50, lo3)
        a = max(0, j - 59)
        pivot, base_low = float(np.max(b.h[a:j + 1])), float(np.min(b.l[a:j + 1]))
        horizon = "medium"
        note = f"below the {info.get('ema', 50)}EMA"
    elif arch == "C":
        a = max(0, j - LONG_BASE_LOOK + 1)
        if j + 1 - a < LONG_BASE_MIN:
            return None
        base_low = float(np.min(b.l[a:j + 1]))
        support = base_low
        pivot = float(np.max(b.h[max(0, j - 251):j + 1]))
        horizon = "long"
        note = f"multi-year base bottom {base_low:,.2f}"
    elif arch == "D":
        support = float(b.l[j])
        pivot = float(b.h[j])
        a = max(0, j - 59)
        base_low = float(np.min(b.l[a:j + 1]))
        horizon = "near"
        note = "low of the gap day"
    elif arch == "E":
        support = float(b.l[j])
        e50 = float(ma(b, "ema50")[j])
        a = max(0, j - 59)
        pivot, base_low = float(np.max(b.h[a:j + 1])), float(np.min(b.l[a:j + 1]))
        horizon = "medium" if b.l[j] <= e50 + atr else "near"
        note = "low of the pocket-pivot day"
    else:
        return None
    stop = _tick(support - BUF_ATR[arch] * atr)
    if DESKS_ON and DESK_OF.get(arch) == "trend" and ref > 0 and 100.0 * (ref - stop) / ref > A_MAX_STOP_PCT:
        stop, stop_capped = _tick(ref * (1.0 - A_MAX_STOP_PCT / 100.0)), True       # the structural stop is wider than the cap: the cap is used, flagged on the card
    if not stop < ref:
        return None
    pool = resistances(b, j, ref, atr)
    near_res = pool[0] if pool else None
    mm = pivot + (pivot - base_low) if (pivot is not None and base_low is not None and pivot > base_low) else None
    leg_lo = float(np.min(b.l[max(0, j - (LONG_BASE_LOOK if arch == "C" else 120)):j + 1]))
    leg_hi = float(np.max(b.h[max(0, j - 251):j + 1]))
    fib = [(leg_lo + k * (leg_hi - leg_lo), f"{k} Fibonacci extension") for k in (1.272, 1.618)] if leg_hi > leg_lo else []
    desk = DESK_OF.get(arch) if DESKS_ON else None
    if desk:
        horizon = DESK[desk]["horizon"]
    # T1 = the nearest structural resistance (a confirmed swing high, the 52-week high) or the volume point of control: no R-multiples (order of 11 Dec 11:37 IST). With no structure above (a stock at its highs) the
    # first Fibonacci extension above is used and said so. T2 = the Fibonacci extension (1.272, else 1.618) above T1. The measured move is information only.
    t1 = near_res
    if t1 is None:
        t1 = next((f for f in fib if f[0] > ref + gap), None)
        if t1 is not None:
            t1 = (t1[0], t1[1] + " (no structural resistance above)")
    t2 = next((f for f in fib if t1 is not None and f[0] > t1[0] + gap), None)
    if t1 is None and desk not in ("trend", "core"):
        return None
    t1p, t1b = (_tick(t1[0]), t1[1]) if t1 is not None else (None, "none: this desk exits on the trail alone")
    wide = bool(arch == "C" and 100.0 * (ref - stop) / ref > CORE_MAX_RISK_PCT)
    return {"arch": arch, "horizon": horizon, "ref": float(ref), "stop": stop, "stop_basis": (f"{note} minus {BUF_ATR[arch]:g} ATR" if BUF_ATR[arch] else note) + (f"; capped at {A_MAX_STOP_PCT:g}% below the entry (the structural stop was wider)" if stop_capped else ""), "t1": t1p, "t1_basis": t1b,
            "t2": None if t2 is None else _tick(t2[0]), "t2_basis": None if t2 is None else t2[1],
            "next_resistance": None if near_res is None else _tick(near_res[0]), "next_resistance_basis": None if near_res is None else near_res[1],
            "measured_move": None if mm is None else _tick(mm), "trail": DESK[desk]["trail"] if desk else TRAIL[horizon], "trail_text": DESK[desk]["trail_text"] if desk else TRAIL_TEXT[horizon],
            "desk": desk, "desk_label": DESK[desk]["label"] if desk else None, "max_hold": DESK[desk]["max_hold"] if desk else None, "stop_capped": stop_capped, "wide_base": wide, "atr": atr, "pivot": pivot, "base_low": base_low,
            "risk_pct": 100.0 * (ref - stop) / ref, "rr_t1": (t1p - ref) / (ref - stop) if t1p is not None else None}


# ---------------------------------------------------------------------------------------------- the trade (both exit models in one pass)
def _first(mask) -> int:
    nz = np.flatnonzero(mask)
    return int(nz[0]) if len(nz) else len(mask)


def buy_stop_fill(b, j: int, trigger: float, expiry: int = EXPIRY, cancel_below: float | None = None, no_chase_above: float | None = None):
    """(session, price) of a buy-stop at `trigger` placed after the close of j: the first of the next `expiry` sessions whose high reaches it, filled at max(trigger, open). The order is cancelled (None, None) when a
    session trades down to `cancel_below` (the stop level) before the trigger is reached, or when the fill would be above `no_chase_above` (the no-chasing rule). (None, None) otherwise."""
    for k in range(j + 1, min(j + 1 + expiry, b.n)):
        if b.h[k] >= trigger:
            fill = max(float(trigger), float(b.o[k]))
            if no_chase_above is not None and fill > no_chase_above:
                return None, None
            return k, fill
        if cancel_below is not None and b.l[k] <= cancel_below:
            return None, None
    return None, None


def simulate_trade(b, k0: int, fill: float, stop: float, t1: float, trail: str | None, unconfirmed_close: bool = False, max_hold: int | None = None) -> dict | None:
    """Both exit models on the daily bars from the entry session k0 (fill = the entry price).
    Stop: the first session whose low touches it (exit at min(open, stop) when it gaps; the stop wins a same-session conflict with T1). T1: the first session whose high reaches it (exit at max(open, T1)).
    Trail: armed by the first close above the horizon's average on or after the entry session (an entry below the average, such as a Wyckoff Spring under the 30-week average, is not exited by it before it
    has reclaimed it); then the first close below it exits at the next open (the last close when there is no next session, counted open).
    Model 1 = the whole position at the first of stop / T1 / trail. Model 2 = as Model 1 until T1; at T1 half is sold and the other half continues with the same stop and the trail, from the T1 session on.
    A position still held at the last bar is marked at the last close (`open`). unconfirmed_close (a buy-stop breakout whose session volume was under 1.5x): out at that session's close unless the stop was hit.
    R = (exit - fill) / (fill - stop). None when the stop is not below the fill or there is no bar."""
    INF = 10 ** 9
    n = b.n
    risk = fill - stop
    if k0 >= n or not risk > 0:
        return None
    end = n if max_hold is None else min(n, k0 + int(max_hold))
    o, h, l, c = b.o[k0:end], b.h[k0:end], b.l[k0:end], b.c[k0:end]
    m = len(c)
    op_end = 0 if (max_hold is not None and k0 + int(max_hold) <= n) else 1       # a position still held at the end of the holding window exits at that session's close (a real exit); at the end of the data it is only marked
    kind_end = "time" if op_end == 0 else "open"
    mav = ma(b, trail)[k0:end] if trail else np.full(m, np.nan)
    below = np.isfinite(mav) & (c < mav)
    sh = l <= stop
    th = (h >= t1) if t1 is not None else np.zeros(m, bool)
    s_stop, s_t1 = _first(sh), _first(th)
    ok_above = np.isfinite(mav) & (c > mav)
    armed = _first(ok_above)                                                     # the trail is armed by the first close above its average on or after entry: an entry under the average (a Spring) is not exited by it
    bt = below & (np.arange(m) > armed)
    s_tr = _first(bt)
    e_tr = s_tr + 1
    out = {"risk_pct": 100 * risk / fill, "rr_t1": (t1 - fill) / risk if t1 else np.nan, "t1hit": 0, "open1": 0, "open2": 0}

    def px_stop(s):
        return min(float(o[s]), stop) if s > 0 else stop

    if unconfirmed_close and not sh[0]:
        r = (float(c[0]) - fill) / risk
        out.update(R1=r, R2=r, kind1="unconf", kind2="unconf", hold1=1, hold2=1)
        return out
    ks = 2 * s_stop + 1 if s_stop < m else INF
    kt = 2 * s_t1 + 1 if s_t1 < m else INF
    kr = 2 * e_tr if s_tr < m else INF
    best = min(ks, kt, kr)
    if best == INF:
        r = (float(c[-1]) - fill) / risk
        out.update(R1=r, R2=r, kind1=kind_end, kind2=kind_end, hold1=m, hold2=m, open1=op_end, open2=op_end)
        return out
    if ks == best:                                                                # a stop beats a same-session T1
        r = (px_stop(s_stop) - fill) / risk
        out.update(R1=r, R2=r, kind1="stop", kind2="stop", hold1=s_stop + 1, hold2=s_stop + 1)
        return out
    if kr == best:
        if e_tr < m:
            r, op = (float(o[e_tr]) - fill) / risk, 0
        else:
            r, op = (float(c[-1]) - fill) / risk, op_end
        out.update(R1=r, R2=r, kind1="trail", kind2="trail", hold1=min(e_tr, m - 1) + 1, hold2=min(e_tr, m - 1) + 1, open1=op, open2=op)
        return out
    r1 = (max(float(o[s_t1]), t1) - fill) / risk                                  # T1 first
    out.update(R1=r1, kind1="t1", t1hit=1, hold1=s_t1 + 1)
    rs = _first(sh[s_t1 + 1:]) + s_t1 + 1
    rt = _first(bt[s_t1:]) + s_t1
    k_s = 2 * rs + 1 if rs < m else INF
    k_t = 2 * (rt + 1) if rt < m else INF
    if k_s == INF and k_t == INF:
        rr, k2, hd, op = (float(c[-1]) - fill) / risk, kind_end, m, op_end
    elif k_s < k_t:
        rr, k2, hd, op = (px_stop(rs) - fill) / risk, "stop", rs + 1, 0
    elif rt + 1 < m:
        rr, k2, hd, op = (float(o[rt + 1]) - fill) / risk, "trail", rt + 2, 0
    else:
        rr, k2, hd, op = (float(c[-1]) - fill) / risk, kind_end, m, op_end
    out.update(R2=0.5 * r1 + 0.5 * rr, kind2="t1+" + k2, hold2=hd, open2=op)
    return out


# ---------------------------------------------------------------------------------------------- the router
def hard_gates(b, j: int, desk: str | None = None) -> dict:
    """The only hard blocks left (owner's weighted-institutional order of 11 Dec 17:02 IST): LIQUIDITY (average 50-session turnover above Rs 5 crore: below it the quantity is 0.0, untradeable) and TREND (the close
    above the 200-day average, for the Trend and Core Desks; the Event Desk is exempt: owner's call of 13:58). Quality, sector and fundamentals are SIZES now (quality_state, size_multiplier), never blocks."""
    steps: list[tuple[str, str]] = []
    reasons: list[str] = []
    to = turnover(b, j)
    liq = bool(np.isfinite(to) and to > MIN_TURNOVER)
    steps.append(("HARD GATE liquidity: turnover above Rs 5 crore (below it the size is 0.0)", "pass" if liq else "fail"))
    if not liq:
        reasons.append("liquidity: turnover below Rs 5 crore")
    s200 = b.sma200[j]
    if desk == "event":
        steps.append(("HARD GATE trend: not applied to the Event Desk (a beaten-down stock can gap up on a turnaround)", "pass"))
    else:
        t_ok = bool(_ok(s200) and b.c[j] > s200)
        steps.append(("HARD GATE trend: above the 200-day average", "pass" if t_ok else "fail"))
        if not t_ok:
            reasons.append("trend: not above the 200-day average")
    return {"passed": not reasons, "steps": steps, "fails": reasons, "turnover_cr": None if not np.isfinite(to) else round(to / 1e7, 2)}


def quality_state(b, j: int, ctx=None, sym: str | None = None, i: int | None = None, desk: str | None = None) -> dict:
    """The QUALITY MODIFIER (owner, 11 Dec 17:02 IST): 1.0 when the stock passes all fundamentals; 0.5 when it fails quality OR its data is missing (fewer than 8 quarters of fundamentals): the trade is still taken, at half size.
    Passing means: the 14-layer funnel's quality gate (surge_layers_a.layer_quality: promoter holding, pledge, ASM / GSM, median turnover, 3-year cash flow for the Core Desk), debt / equity at or under MAX_DEBT_EQUITY
    (not for banks and finance companies), 8 quarters of fundamentals on file and, for the Core Desk only, revenue and profit growth above 20% and a promoter holding that is not falling. A check whose own data does not
    exist (pledge, debt / equity) does not lower the modifier by itself (it is named in `missing`); fewer than 8 quarters does. Without a context (no symbol / day) nothing can be checked: 0.5."""
    reasons: list[str] = []
    missing: list[str] = []
    de = float("nan")
    layer_ok = None
    if ctx is None or sym is None or i is None:
        return {"mod": QUALITY_HALF, "full": False, "reasons": ["not evaluated: no data context"], "missing": ["context"], "debt_equity": de, "layer_passed": None, "quarters_known": None}
    import surge_layers_a as LA
    q = LA.layer_quality(ctx, sym, i, "long" if desk == "core" else "near")
    layer_ok = bool(q.passed)
    missing += list(q.missing)
    if not q.passed:
        reasons.append(f"quality: {q.reason}")
    fa = ctx.fund.get(sym) if getattr(ctx, "fund", None) else None
    row = fa.latest(ctx.day(i)) if fa is not None else None
    v = row.get("debt_equity") if row is not None else None
    de = float(v) if (v is not None and np.isfinite(float(v))) else float("nan")
    sec = str(getattr(ctx.panels, "sector_of", {}).get(sym, "") or "")
    exempt = bool(DE_EXEMPT) and re.search(DE_EXEMPT, sec, re.I) is not None
    if not np.isfinite(de):
        missing.append("debt_equity")
    elif not exempt and de > MAX_DEBT_EQUITY:
        reasons.append(f"debt / equity {de:.2f} above {MAX_DEBT_EQUITY:g}")
    fu = fundamentals_growth(getattr(ctx, "fund", None), sym, b, j)
    if not fu["known"]:
        reasons.append("fewer than 8 quarters of fundamentals")
    elif desk == "core" and not fu["ok"]:
        reasons.append(f"revenue / profit growth not above {CORE_GROWTH_PCT:g}%")
    if desk == "core":
        pr = promoter_state(getattr(ctx, "share", None), sym, b, j)
        if pr["known"] and not pr["stable_or_rising"]:
            reasons.append("promoter holding falling")
    return {"mod": 1.0 if not reasons else QUALITY_HALF, "full": not reasons, "reasons": reasons, "missing": missing, "debt_equity": de, "layer_passed": layer_ok, "quarters_known": bool(fu["known"])}


def route(b, j: int, ctx=None, sym: str | None = None, i: int | None = None, rs_pct=None, sector_rank=None, n_sectors=None, regime=None, index_close=None, stage_info=None, events=None) -> dict | None:
    """The router (owner's weighted-institutional architecture of 11 Dec 17:02 IST, on the 11:37 sequences). One archetype per stock-day (precedence D, C, A, B, E); the others that held are in `also`. All five
    archetypes route into the three desks: D -> Event; A, B, E -> Trend; C -> Core. Hard blocks: liquidity (0.0), the 200-day trend (Trend / Core), the desk's own technical steps, results within 3 days (where a
    calendar exists) and the VSA upthrust. Everything else is SIZE: Size = 1.0R x Quality x Sector x Regime (x 0.5 for a Core base wider than 15%).
    EVENT (D)  gap > 4% on > 5x volume closing above the prior 20-session high; buy-stop over the gap day's high, no chase; stop = gap low - 0.5 ATR; 50% at T1, 50% trailed on the 10EMA. 20 sessions.
    TREND (A, B, E)  A: a pivot break on > 1.5x volume, bought at the next open, stop = base low - 1.5 ATR (at most 15% below the price). B: the 50EMA pullback inside the 38.2-61.8% Fibonacci zone with a reversal
               candle and RS above 80, buy-stop at the candle high, stop = 50EMA - 0.5 ATR. E: a pocket pivot, next open, stop = its low - 0.5 ATR. Exit: trail on the 20-week (100-session) average. 120 sessions.
    CORE (C)   the 200-day reclaim on > 1.5x volume from Stage 1 / early Stage 2, above the 30-week average, with OBV rising while price is flat; fundamentals and promoter holding size it (0.5 when they fail or are
               missing); stop = the multi-year base - 0.5 ATR; trail the 150-session average. 500 sessions.
    SIZE       quality (1.0 / 0.5) x sector (top 3 1.0, bottom 3 0.5 unless RS > 80) x regime (risk-off 0.5). No score; the smart-money tier is reported, not multiplied (SURGE_HZ_SMART_SIZE switches it on)."""
    stg, early = stage_info if stage_info is not None else stage(b, j)
    if stg is None:
        return None
    found: dict[str, dict] = {}
    d = gap_day(b, j) if stg in (1, 2) else None
    if d:
        found["D"] = d
    c_ = core_setup(b, j, stg, early) if DESKS_ON else wyckoff(b, j, stg, early)
    if c_:
        found["C"] = c_
    if stg == 2:
        a_ = breakout(b, j)
        if a_:
            found["A"] = a_
        b_ = pullback(b, j)
        if b_:
            found["B"] = b_
        e_ = pocket_pivot(b, j)
        if e_ and (DESKS_ON or True):
            found["E"] = e_
    if not found:
        return None
    arch = next(a for a in PRECEDENCE if a in found)
    info = found[arch]
    desk = DESK_OF.get(arch) if DESKS_ON else None
    entry_mode = "buy_stop" if arch in ("D", "B") else "next_open"
    ref = float(info["trigger"]) if entry_mode == "buy_stop" else float(b.c[j])
    pl = plan(b, j, arch, ref, info)
    dv = ctx.deliv(sym) if (ctx is not None and sym is not None) else None
    ex = vsa_upthrust(b, j)
    hs = hidden_strength(b, j, index_close)
    st = stealth_accumulation(b, j, index_close)
    sz = size_multiplier(sector_rank, n_sectors, rs_pct, regime)
    tier = size_tier(b, j, dv, index_close)
    wk = weekly_ok(b, j)
    hg = hard_gates(b, j, desk)
    gctx = ctx if (ctx is not None and hasattr(ctx, "panels") and sym is not None and i is not None) else None
    qs = quality_state(b, j, gctx, sym, i, desk)
    earn = earnings_within(events, b, j) if desk in ("trend", "core") else None
    rs_ok = bool(rs_pct is not None and np.isfinite(rs_pct) and rs_pct > RS_MIN_PCT)
    core = None
    acc_step = "daily accumulation (OBV rising while price is flat)"
    pivot_step = "structure: a pivot break (close above the prior 20-session high)"
    exh_step = f"exhaustion gate: no VSA upthrust ({UP_WIN}-session high, closes in the bottom quarter, > {UP_VOL_X:g}x volume)"
    steps: list[tuple[str, str]] = []
    if desk == "event":
        steps = [("catalyst: gap above 4% (news / earnings cannot be tested on daily bars)", "pass"), ("volume above 5x the 50-day average", "pass"), ("structure: above the 30-week average", "pass" if wk else "fail"),
                 (pivot_step, "pass" if (info["pivot_break"] or not D_REQUIRE_PIVOT) else "fail")]
        if pl is None:
            steps.append(("structure: a target above the entry", "fail"))
    elif desk == "trend":
        steps = [("macro: regime (sizes only)", "size"), ("sector (sizes only)", "size"), ("weekly trend: above the 30-week average", "pass" if wk else "fail"),
                 ("daily setup: " + {"A": "pivot break", "B": "50EMA touch inside the 38.2-61.8% Fibonacci zone + reversal candle", "E": "pocket pivot"}[arch], "pass"),
                 ("volume: " + {"A": "above 1.5x", "B": "light pullback", "E": "up-day volume above the highest down-day volume"}[arch], "pass")]
        if arch == "B":
            steps.append((f"relative strength above the {RS_MIN_PCT:g}th percentile", "pass" if rs_ok else "fail"))
        steps.append(("earnings not within 3 days", "unknown" if earn is None else ("fail" if earn else "pass")))
        if pl is None:
            steps.append(("a valid stop below the entry", "fail"))
    elif desk == "core":
        core = core_gates(b, j, sym, getattr(ctx, "share", None), getattr(ctx, "fund", None), index_close)
        steps = [("weekly trend: above the 30-week average", "pass" if wk else "fail"), (acc_step, "pass" if core["footprint"] else "fail"),
                 ("fundamentals (8 quarters) and promoter holding: sizes only", "size"), ("earnings not within 3 days", "unknown" if earn is None else ("fail" if earn else "pass"))]
        if pl is None:
            steps.append(("a multi-year base to stop under", "fail"))
    steps.append((exh_step, "fail" if ex["blocked"] else "pass"))
    fail = [n for n, v in steps if v == "fail"]
    gate_fail = not hg["passed"]
    if gate_fail:
        status, why = "GATED", hg["fails"]
    elif fail:
        status, why = "BLOCKED", fail
    else:
        status, why = "READY", []
    nopiv = bool(desk == "event" and not info["pivot_break"] and wk and pl is not None and not gate_fail and fail == [pivot_step])
    exh_only = bool(not gate_fail and pl is not None and fail == [exh_step])
    nofoot = bool(desk == "core" and not gate_fail and pl is not None and fail == [acc_step])
    wide = bool(pl and pl.get("wide_base"))
    final = 1.0 * qs["mod"] * sz["size_r"] * (tier["tier_r"] if SMART_SIZE else 1.0) * (0.5 if wide else 1.0) if status == "READY" else 0.0
    steps = list(hg["steps"]) + steps
    hz = pl["horizon"] if pl else None
    label = None
    if pl is not None and status == "READY":
        extra = ", ".join((["quality 0.5: " + "; ".join(qs["reasons"])] if not qs["full"] else []) + sz["notes"] + (["base wider than 15%: half size"] if wide else []))
        name = DESK[desk]["label"] if desk else HLABEL[hz]
        label = f"[{name} - {final:g}R" + (f" ({extra})]" if extra else "]")
    ent = {"mode": entry_mode, "trigger": info.get("trigger") if entry_mode == "buy_stop" else None, "expiry": info.get("expiry") if entry_mode == "buy_stop" else None,
           "cancel_below": pl["stop"] if (pl and entry_mode == "buy_stop") else None, "no_chase_above": (info["gap_close"] * (1.0 + NOCHASE_PCT / 100.0)) if arch == "D" else None}
    return {"archetype": arch, "archetype_name": NAMES[arch], "also": [a for a in ARCHETYPES if a in found and a != arch], "info": info, "plan": pl, "stage": stg, "early_stage2": early,
            "horizon": hz, "horizon_label": HLABEL[hz] if hz else None, "entry_mode": entry_mode, "entry": ent,
            "desk": desk, "desk_label": DESK[desk]["label"] if desk else None, "core": core, "sizing": tier, "quality": qs, "exhaustion": ex, "status": status, "status_reason": why, "sequence": steps,
            "gates": hg, "rs_ok": rs_ok, "blocked_at": next((n for n, v in steps if v == "fail"), None), "d_nopivot": nopiv, "exh_only": exh_only, "core_nofoot": nofoot,
            "weekly_ok": wk, "turnover_cr": hg["turnover_cr"], "earnings_within_3d": earn, "hidden_strength": hs, "stealth": st, "sector_regime": sz,
            "size": {"size_r": final, "quality_r": qs["mod"], "sector_regime_r": sz["size_r"], "tier_r": tier["tier_r"], "wide_base_half": wide, "notes": sz["notes"]}, "sizing_label": label}

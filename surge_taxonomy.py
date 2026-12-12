"""
surge_taxonomy.py — SETUP TAXONOMY WITH ITS OWN STOP AND TARGET VARIANTS (Phase 1 item 5; owner's order of 12 Dec 2026). SURGE_V3_TAXONOMY off | shadow | on (default: follows SURGE_V3_PHASE1).

Today every Surge row, whatever its setup, takes Layer 13's one structural stop and resistance targets. The taxonomy tags a candidate with the setup it actually is and computes the stop and targets THAT setup
calls for, beside Layer 13's (never replacing them: shadow logs both; `on` adds the variant as additive row fields, not a replacement).
  breakout              A. close above the prior 52-week high on > 1.5x volume; stop = base low - 1.5 ATR (risk capped at 15% of the price)
  pullback              B. a 50EMA pullback on a reversal candle inside the 38.2-61.8% retracement; buy-stop over the candle's high; stop = 50EMA / 3-day low - 0.5 ATR
  reversal_stage1_to_2  C. the 200-day average reclaimed from Stage 1 (or early Stage 2) on > 1.5x volume; stop = the multi-year base - 0.5 ATR
  wyckoff_spring        a fresh Spring (a low under the prior 60-session low, recovered within 3 sessions); stop = the spring's low - 0.5 ATR
  pocket_pivot          E. an up-day whose volume tops the biggest down-day volume of the last 10 sessions; stop = that day's low - 0.5 ATR
  event_gap             D. gap > 4% on > 5x volume closing over the 20-session high; buy-stop one tick over the gap day's high; stop = the gap day's low - 0.5 ATR
T1 = the nearest structural resistance (swing high, 52-week high, volume POC) or, with none above, the first Fibonacci extension (said so); T2 = the Fibonacci extension above T1. No R-multiples.
The detectors and `plan` below are PORTED VERBATIM from the archived `surge_horizons.py` (tag archive/11dec-measurement-2f9e48f; its tests passed, 137 + 42) and re-tested in test_surge_taxonomy.py;
every number is a hand-set design value from the owner's 11 Dec orders (env SURGE_HZ_*), none fitted. Desk routing and sizing from the archive are NOT used here (sizing v2 is out of Phase 1).
"""
from __future__ import annotations

import os

import numpy as np

from e2_core import ema
from surge_l11 import bullish_engulfing, hammer, poc, resistances


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


# (archive MODE switch dropped: the master switch SURGE_V3_PHASE1 / SURGE_V3_TAXONOMY decides)          # off | shadow: the live report adds the fields beside the existing ones (not wired yet)
ARCHETYPES = ("A", "B", "C", "D", "E")
PRECEDENCE = ("D", "C", "A", "B", "E")
NAMES = {"A": "Breakout", "B": "Pullback", "C": "Wyckoff accumulation", "D": "Episodic pivot", "E": "Pocket pivot"}
HLABEL = {"near": "Near", "medium": "Med", "long": "Long"}
BUF_ATR = {"A": _f("SURGE_HZ_BUF_A", "1.5"), "B": _f("SURGE_HZ_BUF_B", "0.5"), "C": _f("SURGE_HZ_BUF_C", "0.5"), "D": _f("SURGE_HZ_BUF_D", "0.5"), "E": _f("SURGE_HZ_BUF_E", "0.5")}      # owner, 11 Dec 11:37 IST: never a stop AT a swing low: (swing low - 0.5 ATR) on every desk
TRAIL = {"near": "ema10", "medium": "ema50", "long": "sma150"}
TRAIL_TEXT = {"near": "exit at the next open after a close below the 10EMA", "medium": "exit at the next open after a close below the 50EMA (about the 10-week average)",
              "long": "exit at the next open after a close below the 30-week average (150 sessions); ignore daily noise"}
DESKS_ON = os.environ.get("SURGE_HZ_DESKS", "1") == "1"                     # owner, 11 Dec 11:11 IST: three desks (Event / Trend / Core) with their own holding periods


class T1Policy:
    """How T1 is chosen from the structural resistances (owner's ruling of 12 Dec 03:51 IST). Constructor args, so the real-data mini-backtest can run each variant:
      floor_r      T1 = the nearest structural resistance paying at least this many R from the entry; a nearer one is walked past to the next resistance above it. 0 = NO FLOOR (the 11 Dec rule: the nearest, whatever it pays)
      ceiling_r    no structural resistance at or under this many R = the setup is NOT ACTIONABLE, reason "no_structural_target" (setup validity, not a hard block)
      fib_fallback False = the literal ruling (only structure counts; a stock with no resistance above is not actionable); True = a Fibonacci extension inside [floor, ceiling] R may stand in, said so
      measured_move True = variant 4 (owner, 12 Dec 12:09 IST): for the breakout archetype (A) T1 = the HIGHER of the structural pick and the measured move = pivot + mm_mult x base height (mm_mult 1.0: the
                   classical target; held to NEITHER the floor nor the ceiling, it is the target the rule measures; with a base-low stop it pays about 1R by construction, which rr_t1 shows); other archetypes have no measured move and fall back to the structural walk alone
    """

    def __init__(self, floor_r: float = 1.5, ceiling_r: float = 3.0, fib_fallback: bool = False, measured_move: bool = False, mm_mult: float = 1.0):
        if floor_r < 0 or (floor_r > 0 and ceiling_r <= floor_r):
            raise ValueError("T1Policy needs 0 <= floor_r < ceiling_r")
        if fib_fallback and measured_move:
            raise ValueError("the Fibonacci stand-in (variant 3) and the measured move (variant 4) are separate variants")
        self.floor_r, self.ceiling_r, self.fib_fallback = float(floor_r), float(ceiling_r), bool(fib_fallback)
        self.measured_move, self.mm_mult = bool(measured_move), float(mm_mult)

    def label(self) -> str:
        return "no_floor" if self.floor_r <= 0 else f"floor{self.floor_r:g}_ceil{self.ceiling_r:g}" + ("_fib" if self.fib_fallback else "") + ("_mm" if self.measured_move else "")


NO_FLOOR = T1Policy(0.0, 0.0)


def _policy_from_env() -> T1Policy:
    raw = os.environ.get("SURGE_V3_T1_FLOOR", "1.5:3.0").strip().lower()          # "off" | "<floor>:<ceiling>" | "<floor>:<ceiling>:fib" | "<floor>:<ceiling>:mm"
    if raw in ("off", "0", ""):
        return NO_FLOOR
    try:
        p = raw.split(":")
        return T1Policy(float(p[0]), float(p[1]) if len(p) > 1 else 3.0, len(p) > 2 and p[2] == "fib", len(p) > 2 and p[2] == "mm")
    except (ValueError, IndexError):
        return T1Policy()                                                          # an unreadable value falls back to the ruling, never to silence


T1_POLICY = _policy_from_env()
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


def stage(b, j: int):
    """(stage 1-4 or None, early Stage 2 flag): the engine's own Weinstein stage from the 30-week average."""
    import surge_layers_a as LA
    st, _ = LA.stage_of(b, j)
    early = False
    if st == 2:
        early, _v = LA._early_stage2(b, j)
    return st, early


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



def pick_t1(ref: float, stop: float, pool: list, fib: list, gap: float, pol: T1Policy, mm: float | None = None) -> tuple[tuple | None, str | None]:
    """(t1 as (price, basis) or None, rejection reason or None). `pool` = structural resistances ascending, `fib` = Fibonacci extensions (price, label), `mm` = the measured-move price (variant 4 only; None when the archetype has none). Pure, so the walk is testable on a hand-built ladder."""
    if pol.floor_r <= 0:                                                    # NO FLOOR: the 11 Dec rule, unchanged
        t1 = pool[0] if pool else None
        if t1 is None:
            t1 = next((f for f in fib if f[0] > ref + gap), None)
            if t1 is not None:
                t1 = (t1[0], t1[1] + " (no structural resistance above)")
        return t1, None
    d = ref - stop                                                          # FLOOR: nearest structural resistance paying >= floor_r; none within ceiling_r = not actionable
    lo, hi = ref + pol.floor_r * d, ref + pol.ceiling_r * d
    t1 = next((r for r in pool if r[0] >= lo), None)
    if t1 is not None and t1[0] > hi:
        t1 = None
    if t1 is None and pol.fib_fallback:
        t1 = next(((f[0], f[1] + f" (no structural resistance within {pol.floor_r:g}-{pol.ceiling_r:g}R)") for f in fib if lo <= f[0] <= hi), None)
    if pol.measured_move and mm is not None and mm > ref + gap and (t1 is None or mm > t1[0]):            # the measured move is a defined target: it is not held to the floor or the ceiling (it pays about 1R by construction under a base-low stop; logged as rr_t1)
        t1 = (mm, f"measured move (pivot + {pol.mm_mult:g} x base height)" + (" (no structural resistance in range)" if t1 is None else f" (above the structural {t1[0]:,.2f})"))
    return (t1, None) if t1 is not None else (None, "no_structural_target")


def plan(b, j: int, arch: str, ref: float, info: dict | None = None, t1_policy: T1Policy | None = None) -> dict | None:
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
    pol = T1_POLICY if t1_policy is None else t1_policy
    raw_t1 = None if near_res is None else _tick(near_res[0])
    mm_p = (pivot + pol.mm_mult * (pivot - base_low)) if (pol.measured_move and arch == "A" and pivot is not None and base_low is not None and pivot > base_low) else None
    t1, reject = pick_t1(ref, stop, pool, fib, gap, pol, mm_p)
    floored_t1 = _tick(t1[0]) if (t1 is not None and pol.floor_r > 0 and not t1[1].startswith("measured move")) else None       # the structural / stand-in pick only
    t2 = next((f for f in fib if t1 is not None and f[0] > t1[0] + gap), None)
    if t1 is None and reject is None and desk not in ("trend", "core"):
        return None
    t1p, t1b = (_tick(t1[0]), t1[1]) if t1 is not None else (None, "none: this desk exits on the trail alone")
    wide = bool(arch == "C" and 100.0 * (ref - stop) / ref > CORE_MAX_RISK_PCT)
    return {"arch": arch, "horizon": horizon, "ref": float(ref), "stop": stop, "stop_basis": (f"{note} minus {BUF_ATR[arch]:g} ATR" if BUF_ATR[arch] else note) + (f"; capped at {A_MAX_STOP_PCT:g}% below the entry (the structural stop was wider)" if stop_capped else ""), "t1": t1p, "t1_basis": t1b,
            "t2": None if t2 is None else _tick(t2[0]), "t2_basis": None if t2 is None else t2[1],
            "next_resistance": None if near_res is None else _tick(near_res[0]), "next_resistance_basis": None if near_res is None else near_res[1],
            "measured_move": None if mm is None else _tick(mm), "trail": DESK[desk]["trail"] if desk else TRAIL[horizon], "trail_text": DESK[desk]["trail_text"] if desk else TRAIL_TEXT[horizon],
            "desk": desk, "desk_label": DESK[desk]["label"] if desk else None, "max_hold": DESK[desk]["max_hold"] if desk else None, "stop_capped": stop_capped, "wide_base": wide, "atr": atr, "pivot": pivot, "base_low": base_low,
            "risk_pct": 100.0 * (ref - stop) / ref, "rr_t1": (t1p - ref) / (ref - stop) if t1p is not None else None,
            "actionable": reject is None, "t1_structural_raw": raw_t1, "t1_structural_floored": floored_t1, "t1_rejection_reason": reject, "t1_policy": pol.label()}


# ---------------------------------------------------------------------------------------------- Phase 1 taxonomy layer (new)
TAGS = ("event_gap", "reversal_stage1_to_2", "wyckoff_spring", "breakout", "pullback", "pocket_pivot")      # precedence, first match is the primary tag
ARCH_OF = {"event_gap": "D", "reversal_stage1_to_2": "C", "wyckoff_spring": "C", "breakout": "A", "pullback": "B", "pocket_pivot": "E"}


def _detections(b, j: int, stg=None, early: bool = False, rs_pct=None) -> dict:
    """tag -> (info dict, entry reference price) for every setup present on bar j."""
    out = {}
    c = float(b.c[j])
    g = gap_day(b, j)
    if g is not None and (not D_REQUIRE_PIVOT or g["pivot_break"]):
        out["event_gap"] = (g, float(g["trigger"]))
    cs = core_setup(b, j, stg, early)
    if cs is not None:
        out["reversal_stage1_to_2"] = (cs, c)
    wy = wyckoff(b, j, stg, early)
    if wy is not None and wy["spring_fresh"]:
        out["wyckoff_spring"] = (wy, c)
    a = breakout(b, j)
    if a is not None and a["mode"] == "confirmed":
        out["breakout"] = (a, c)
    p = pullback(b, j)
    if p is not None and (rs_pct is None or rs_pct > RS_MIN_PCT):                       # the Trend pullback needs RS above the percentile (the archived router applied it; None = not supplied)
        out["pullback"] = (p, float(p["trigger"]))
    e = pocket_pivot(b, j)
    if e is not None:
        out["pocket_pivot"] = (e, c)
    return out


def variant_levels(b, j: int, tag: str, ref: float, info: dict | None = None, t1_policy: T1Policy | None = None) -> dict | None:
    """The tag's own stop / T1 / T2 for entry reference `ref`: archived `plan` for the archetype; a Spring's stop is its own low - BUF_ATR[C] x ATR. None when no valid stop or no T1."""
    pl = plan(b, j, ARCH_OF[tag], ref, info, t1_policy)
    if pl is None:
        return None
    if tag == "wyckoff_spring":
        atr = float(b.atr14[j])
        low = float(np.min(b.l[max(0, j - SPRING_EVIDENCE):j + 1]))
        stop = _tick(low - BUF_ATR["C"] * atr)
        if not stop < ref:
            return None
        pl = {**pl, "stop": stop, "stop_basis": f"spring low {low:,.2f} minus {BUF_ATR['C']:g} ATR", "risk_pct": 100.0 * (ref - stop) / ref,
              "rr_t1": None if pl.get("t1") is None else (pl["t1"] - ref) / (ref - stop)}
    return pl


def assess(b, j: int, horizon: str, risk_cap: dict | None = None, stg=None, early: bool = False, rs_pct=None, t1_policy: T1Policy | None = None) -> dict:
    """{primary, tags[{tag, arch, ref, levels, risk_ok}], n_tags}: every setup tag present on bar j with its own levels, the primary by precedence. `risk_cap` {horizon: max risk %}: a variant
    over the horizon's cap is flagged (risk_ok False), not dropped. Detector or level errors are the caller's to guard; a tag whose levels do not exist is kept with levels None."""
    if b is None or j is None or j < 60 or not _ok(b.atr14[j]):
        return {"primary": None, "tags": [], "n_tags": 0}
    if stg is None:
        stg, early = stage(b, j)
    det = _detections(b, j, stg, early, rs_pct)
    tags = []
    for t in TAGS:
        if t not in det:
            continue
        info, ref = det[t]
        lv = variant_levels(b, j, t, ref, info, t1_policy)
        slim = None if lv is None else {k: lv[k] for k in ("stop", "t1", "t2", "stop_basis", "t1_basis", "t2_basis", "risk_pct", "rr_t1", "stop_capped", "desk", "max_hold", "actionable", "t1_structural_raw", "t1_structural_floored", "t1_rejection_reason", "t1_policy") if k in lv}
        cap = None if risk_cap is None else risk_cap.get(horizon)
        tags.append({"tag": t, "arch": ARCH_OF[t], "ref": round(float(ref), 2), "levels": slim, "actionable": None if slim is None else bool(slim.get("actionable", True)), "risk_ok": None if slim is None or cap is None else bool(slim["risk_pct"] <= cap)})
    return {"primary": tags[0]["tag"] if tags else None, "tags": tags, "n_tags": len(tags)}


def compare_with_l13(variant: dict | None, row: dict) -> dict | None:
    """The variant's levels beside Layer 13's on the same row: stop and T1 as % of the entry, risk %, and the T1 reward-to-risk of each."""
    if variant is None or row.get("stop_price") is None or row.get("entry_price") in (None, 0):
        return None
    e = float(row["entry_price"])
    return {"l13_stop": row["stop_price"], "l13_t1": row.get("t1_price"), "l13_risk_pct": row.get("risk_pct"), "l13_rr_t1": row.get("rr_to_t1"),
            "var_stop": variant["stop"], "var_t1": variant.get("t1"), "var_risk_pct": round(variant["risk_pct"], 2), "var_rr_t1": None if variant.get("rr_t1") is None else round(variant["rr_t1"], 2),
            "stop_diff_pct_of_entry": round(100.0 * (variant["stop"] - float(row["stop_price"])) / e, 2), "t1_diff_pct_of_entry": None if variant.get("t1") is None or row.get("t1_price") is None else round(100.0 * (variant["t1"] - float(row["t1_price"])) / e, 2)}

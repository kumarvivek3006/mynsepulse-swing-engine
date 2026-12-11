"""
surge_horizons.py — THE THREE DESKS (owner's final architecture of 11 Dec 2026 11:15 IST, replacing every earlier order: the 5-archetype / 3-horizon spec, the conviction tiers and the 0-100 score).
Pure functions of one symbol's daily bars (e2_features.Bars) plus a few optional series. No I/O, no score, no change to layers 1-13, the funnel, arming or the live exhaustion gate: a SECOND, separate set of rules,
off in the live report (nothing live reads it) and measured by surge_horizon_study.py. Institutions use HARD GATES, then Risk/Reward ranking, then SIZE.

EVENT DESK  (1-8 weeks, measured over 20 sessions)   D episodic pivot: a gap above 4% on more than 5x the 50-day volume, in a Stage 1 or 2 stock. Hard filters only. Buy the next open. Stop = the low of the gap
            day, no ATR buffer. Exit: the whole position at T1 (the first structural resistance above the entry: a confirmed swing high, the 52-week high, the volume point of control). No trailing.
TREND DESK  (3-12 months, measured over 120 sessions)  A base breakout: today's close above the prior 52-week high on more than 1.5x the 50-day volume, Stage 2 (the breakout bar is the signal; buy the next open).
            B pullback to the 50EMA: Stage 2, a pullback of at least 5% from the 30-session high on light volume, the last three lows within 0.25 ATR of the 50EMA, a close back above it and a bullish engulfing / hammer
            candle. Buy the next open. Stop: A below the base low (the base proper, 10-60 sessions, from the bar that set the pivot) minus 0.5 ATR and never more than 8% below the price paid; B 0.5 ATR below the 50EMA.
            Exit: a close below the 50EMA (about the 10-week average) exits at the next open; no target.
CORE DESK   (1-3+ years, measured over 500 sessions)  C Wyckoff accumulation, three hard gates: (1) the 200-day average reclaimed in a Stage 1 stock or one in Stage 2 for under 40 sessions; (2) promoter holding
            stable or rising AND revenue and profit growth (trailing four quarters over the four before) both above 20%; (3) OBV rising while price is flat. Buy the 200-day reclaim at the next open. Stop = the lowest
            low of the last 504 sessions (at least 252), no ATR. Exit: a close below the 30-week (150-session) average, only. Fewer than 8 quarters of fundamentals, or no promoter history, is a DATA GAP: not evaluated.
SIZE        smart money: HIGH delivery (above 1.5x its 20-session mean on a recent session) or OBV at a 60-session high = 1.0R; low delivery / stealth = 0.5R. Sector: top 3 sectors 1.0, bottom 3 0.5, the rest 1.0.
            The earlier regime halving and the RS > 80 turnaround exception are off (SURGE_HZ_REGIME_SIZE, SURGE_HZ_TURNAROUND switch them on). Final size = smart money x sector.
FLAGS ONLY  exhaustion v2 (a VSA upthrust or a volume climax in the last 3 sessions), hidden strength, stealth accumulation: reported, gate nothing.
Archetype E (pocket pivot) is on no desk and is not routed. Every number is a hand-set design value from the order or chosen where the order is silent; none is fitted. Each is an env switch (SURGE_HZ_*).
"""
from __future__ import annotations

import os

import numpy as np

from e2_core import ema


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


MODE = os.environ.get("SURGE_HZ_MODE", "off").strip().lower()          # off | shadow: the live report adds the fields beside the existing ones (not wired yet)
ARCHETYPES = ("A", "B", "C", "D", "E")
PRECEDENCE = ("D", "C", "A", "B", "E")
NAMES = {"A": "Breakout", "B": "Pullback", "C": "Wyckoff accumulation", "D": "Episodic pivot", "E": "Pocket pivot"}
HLABEL = {"near": "Near", "medium": "Med", "long": "Long"}
BUF_ATR = {"A": _f("SURGE_HZ_BUF_A", "0.5"), "B": _f("SURGE_HZ_BUF_B", "0.5"), "C": _f("SURGE_HZ_BUF_C", "0"), "D": _f("SURGE_HZ_BUF_D", "0"), "E": _f("SURGE_HZ_BUF_E", "0")}
TRAIL = {"near": "ema10", "medium": "ema50", "long": "sma150"}
TRAIL_TEXT = {"near": "exit at the next open after a close below the 10EMA", "medium": "exit at the next open after a close below the 50EMA (about the 10-week average)",
              "long": "exit at the next open after a close below the 30-week average (150 sessions); ignore daily noise"}
DESKS_ON = os.environ.get("SURGE_HZ_DESKS", "1") == "1"                     # owner, 11 Dec 11:11 IST: three desks (Event / Trend / Core) with their own holding periods
DESK_OF = {"D": "event", "A": "trend", "B": "trend", "C": "core"}           # E (pocket pivot) is not assigned to a desk by the order
DESK = {"event": {"label": "Event Desk", "weeks": "1-8 weeks", "max_hold": int(_f("SURGE_HZ_EVENT_HOLD", "20")), "trail": None, "horizon": "near",
                  "trail_text": "no trail: the whole position exits at T1 (they pop and fade); the stop or the 8-week time exit otherwise"},
        "trend": {"label": "Trend Desk", "weeks": "3-12 months", "max_hold": int(_f("SURGE_HZ_TREND_HOLD", "120")), "trail": "ema50", "horizon": "medium",
                  "trail_text": "trail: exit at the next open after a close below the 50EMA (about the 10-week average)"},
        "core": {"label": "Core Desk", "weeks": "1-3+ years", "max_hold": int(_f("SURGE_HZ_CORE_HOLD", "500")), "trail": "sma150", "horizon": "long",
                 "trail_text": "trail: only a close below the 30-week (150-session) average; no ATR stop"}}
A_BASE_MIN = int(_f("SURGE_HZ_A_BASE_MIN", "10"))
A_BASE_MAX = int(_f("SURGE_HZ_A_BASE_MAX", "60"))
A_MAX_STOP_PCT = _f("SURGE_HZ_A_MAX_STOP_PCT", "8")                               # owner, 11 Dec 11:15 IST: a breakout stop is below the base low and at most 8% away
REGIME_SIZE = os.environ.get("SURGE_HZ_REGIME_SIZE", "0") == "1"                   # the 11:15 order lists only the sector modifier: the risk-off halving is off unless switched on
TURNAROUND = os.environ.get("SURGE_HZ_TURNAROUND", "0") == "1"                     # ... and so is the RS > 80 exception for a bottom-3 sector
CORE_GROWTH_PCT = _f("SURGE_HZ_CORE_GROWTH_PCT", "20")                             # Core Desk gate: revenue and profit growth (trailing four quarters over the four before) above this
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
        arr = b.sma150 if name == "sma150" else ema(np.asarray(b.c, float), int(name[3:]))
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
    """B. See the module docstring. The EMA is the 50 when the last three lows reached it (within EMA_TOUCH_ATR x ATR) and the close is back above it, else the 20 on the same terms."""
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
    for span in ((50,) if DESKS_ON else (50, 20)):
        e = float(ma(b, f"ema{span}")[j])
        if lo3 <= e + EMA_TOUCH_ATR * atr and b.c[j] >= e:
            if not (bullish_engulfing(b, j) or hammer(b, j)):
                return None
            return {"ema": span, "ema_value": e, "support": e if DESKS_ON else min(e, lo3), "depth_pct": depth, "leg_relvol": float(leg.mean()), "candle": "engulfing" if bullish_engulfing(b, j) else "hammer"}
    return None


def gap_day(b, j: int) -> dict | None:
    """D. Today gapped up by more than GAP_PCT on more than GAP_VOL_X x the 50-day volume."""
    g, rv = b.gap_pct[j], b.relvol[j]
    if _ok(g, rv) and g > GAP_PCT and rv > GAP_VOL_X:
        return {"gap_pct": float(g), "relvol": float(rv), "gap_low": float(b.l[j])}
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
    return {"trigger": "reclaim of the 200-day average", "sma200": float(s200[j]), "stage": stg, "early_stage2": bool(early)}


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
    """The Core Desk's gates 2 and 3. Gate 2: promoter holding stable or rising AND revenue / profit growth above CORE_GROWTH_PCT (missing data: DATA GAP). Gate 3: accumulation footprint: OBV rising while price is flat."""
    pr = promoter_state(share, sym, b, j)
    fu = fundamentals_growth(fund, sym, b, j)
    st = stealth_accumulation(b, j, index_close)
    gap = []
    if not pr["known"]:
        gap.append("no promoter holding history")
    if not fu["known"]:
        gap.append("fewer than 8 quarters of fundamentals")
    fails = []
    if pr["known"] and not pr["stable_or_rising"]:
        fails.append("promoter holding falling")
    if fu["known"] and not fu["ok"]:
        fails.append(f"revenue / profit growth not above {CORE_GROWTH_PCT:g}%")
    footprint = bool(st["flat"] and st["obv_up"])
    if not footprint:
        fails.append("no accumulation footprint (OBV rising while price flat)")
    status = "DATA_GAP" if gap else ("WATCHLIST" if fails else "READY")
    return {"status": status, "data_gap": gap, "fails": fails, "promoter": pr, "growth": fu, "footprint": footprint, "stealth": st}


def size_tier(b, j: int, dv=None) -> dict:
    """Sizing by smart money, not a score and not a block (order of 11 Dec 11:15 IST): HIGH delivery or OBV (delivery above 1.5x its 20-session mean on a recent session, or OBV at a 60-session high) = 1.0R;
    low delivery / stealth = 0.5R."""
    sm = smart_money(b, j, dv)
    high = bool(sm["delivery"]) or bool(sm["obv_high"])
    return {"tier": "HIGH" if high else "STEALTH", "tier_r": 1.0 if high else TIER_STEALTH_R, "reasons": sm["reasons"] if high else ["low delivery / stealth"], "delivery_known": sm["delivery_known"]}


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
    if arch == "A" and ref > 0 and 100.0 * (ref - stop) / ref > A_MAX_STOP_PCT:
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
    order = {"near": ("res", "mm", "fib"), "medium": ("mm", "res", "fib"), "long": ("fib", "res", "mm")}[horizon]
    cand = {"res": [near_res] if near_res else [], "mm": [(mm, "measured move (base height added to the pivot)")] if (mm is not None and mm > ref + gap) else [],
            "fib": [f for f in fib if f[0] > ref + gap][:1]}
    t1 = next((cand[k][0] for k in order if cand[k]), None)
    if t1 is None and desk not in ("trend", "core"):
        return None
    t1p, t1b = (_tick(t1[0]), t1[1]) if t1 is not None else (None, "none: this desk exits on the trail alone")
    return {"arch": arch, "horizon": horizon, "ref": float(ref), "stop": stop, "stop_basis": (f"{note} minus {BUF_ATR[arch]:g} ATR" if BUF_ATR[arch] else note) + (f"; capped at {A_MAX_STOP_PCT:g}% below the entry" if stop_capped else ""), "t1": t1p, "t1_basis": t1b,
            "next_resistance": None if near_res is None else _tick(near_res[0]), "next_resistance_basis": None if near_res is None else near_res[1],
            "measured_move": None if mm is None else _tick(mm), "trail": DESK[desk]["trail"] if desk else TRAIL[horizon], "trail_text": DESK[desk]["trail_text"] if desk else TRAIL_TEXT[horizon],
            "desk": desk, "desk_label": DESK[desk]["label"] if desk else None, "max_hold": DESK[desk]["max_hold"] if desk else None, "stop_capped": stop_capped, "atr": atr, "pivot": pivot, "base_low": base_low,
            "risk_pct": 100.0 * (ref - stop) / ref, "rr_t1": (t1p - ref) / (ref - stop) if t1p is not None else None}


# ---------------------------------------------------------------------------------------------- the trade (both exit models in one pass)
def _first(mask) -> int:
    nz = np.flatnonzero(mask)
    return int(nz[0]) if len(nz) else len(mask)


def buy_stop_fill(b, j: int, trigger: float, expiry: int = EXPIRY):
    """(session, price) of a buy-stop at `trigger` placed after the close of j: the first of the next `expiry` sessions whose high reaches it, filled at max(trigger, open). (None, None) otherwise."""
    for k in range(j + 1, min(j + 1 + expiry, b.n)):
        if b.h[k] >= trigger:
            return k, max(float(trigger), float(b.o[k]))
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
def route(b, j: int, ctx=None, sym: str | None = None, i: int | None = None, rs_pct=None, sector_rank=None, n_sectors=None, regime=None, index_close=None, stage_info=None) -> dict | None:
    """The router (owner's architecture of 11 Dec 11:15 IST). Archetypes: D -> Event Desk, A and B -> Trend Desk, C -> Core Desk (E is on no desk and is not routed). One archetype per stock-day (precedence D, C, A, B);
    the others that held are listed under `also`.
    EVENT   D: hard filters only (the gap and the volume, Stage 1 or 2): READY.   TREND  A, B: Stage 2 and the trigger: READY.
    CORE    C: gate 1 (the 200-day average reclaimed, Stage 1 to 2), gate 2 (promoter stable or rising AND revenue / profit growth above 20%), gate 3 (OBV rising while price is flat): READY only when all hold;
            fewer than 8 quarters of fundamentals (or no promoter history) is DATA_GAP, not evaluated.
    SIZE    smart money (HIGH delivery / OBV 1.0R, else 0.5R) x the sector modifier. No score. Exhaustion v2, hidden strength and stealth accumulation are reported as flags and gate nothing."""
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
        if not DESKS_ON:
            e_ = pocket_pivot(b, j)
            if e_:
                found["E"] = e_
    if not found:
        return None
    arch = next(a for a in PRECEDENCE if a in found)
    info = found[arch]
    ref = info["trigger"] if arch == "A" and info.get("mode") == "pending" else float(b.c[j])
    pl = plan(b, j, arch, ref, info)
    dv = ctx.deliv(sym) if (ctx is not None and sym is not None) else None
    desk = DESK_OF.get(arch) if DESKS_ON else None
    ex = exhaustion_v2(b, j)
    hs = hidden_strength(b, j, index_close)
    st = stealth_accumulation(b, j, index_close)
    sz = size_multiplier(sector_rank, n_sectors, rs_pct, regime)
    tier = size_tier(b, j, dv)
    status, why, core = "READY", [], None
    if desk == "core":
        core = core_gates(b, j, sym, getattr(ctx, "share", None), getattr(ctx, "fund", None), index_close)
        status, why = core["status"], core["data_gap"] or core["fails"]
    final = tier["tier_r"] * sz["size_r"] if status == "READY" else 0.0
    hz = pl["horizon"] if pl else None
    label = None
    if pl is not None and status == "READY":
        tag = ["Stealth"] if tier["tier"] == "STEALTH" else []
        extra = ", ".join(tag + sz["notes"])
        name = DESK[desk]["label"] if desk else HLABEL[hz]
        label = f"[{name} - {final:g}R" + (f" ({extra})]" if extra else "]")
    return {"archetype": arch, "archetype_name": NAMES[arch], "also": [a for a in ARCHETYPES if a in found and a != arch], "info": info, "plan": pl, "stage": stg, "early_stage2": early,
            "horizon": hz, "horizon_label": HLABEL[hz] if hz else None, "entry_mode": "buy_stop" if (arch == "A" and info.get("mode") == "pending") else "next_open",
            "desk": desk, "desk_label": DESK[desk]["label"] if desk else None, "core": core, "sizing": tier, "exhaustion": ex, "status": status, "status_reason": why, "hidden_strength": hs, "stealth": st,
            "sector_regime": sz, "size": {"size_r": final, "tier_r": tier["tier_r"], "sector_regime_r": sz["size_r"], "notes": sz["notes"]}, "sizing_label": label}

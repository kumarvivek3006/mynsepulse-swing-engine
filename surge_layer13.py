"""
surge_layer13.py — SURGE OPPORTUNITIES layer 13, RISK AND AUTO-TRAIL (owner's order of 6 Dec 14:28 IST, pulled forward from the Week 2 block).

A pure function of one symbol's daily bars. It replaces the Phase 1 mechanical levels (stop = closer of the 5-bar low and N x ATR; T1/T2 = 2R/3R) with structural ones:

  stop      below the structure that invalidates the setup, with a buffer: ready = below the breakout pivot AND the 5-bar low (the lower of the two); watchlist = below the last
            confirmed swing low AND the 5-bar low. Still capped at the horizon's ATR width (the closer of structure and cap wins, as in Phase 1) and never tighter than a floor.
  targets   measured to resistance: the candidate pool is confirmed swing highs, the 52-week high, a measured move (base height added to the pivot) and the 1.272 / 1.618 Fibonacci
            extensions of the last leg. T1 = the first level that pays at least T1_MIN_R (default 2R, so every card stays at least 2:1); T2 = the next level beyond T1 that pays at least
            T2_MIN_R (default 3R). A level further than the MAX multiple is not used (a 2-8 week trade is not planned to a 10R target); the fallback is the mechanical multiple, labelled.
  trail     the R ladder 2R / 3R / 5R / 10R / 20R, a target-extension rule and a per-horizon time stop, as data and as one line of text.

What this is NOT. No scoring: it changes no conviction, tier, coverage or eligibility. It does not touch layers 1-9, the funnel gate, a detector or the whitelist. The buffer (0.25 ATR), the
floor (0.75 ATR), the minimum / maximum R of each target, the ladder rungs and the time stops are design choices, NOT fitted and NOT backtested: the first backtest of these levels is the
Gate 1 run. Every one is an env switch (SURGE_L13_*). The mode switch lives in surge_report (SURGE_L13_MODE: off | shadow | on).
"""
from __future__ import annotations

import os

import numpy as np


def _f(name: str, default: str) -> float:
    return float(os.environ.get(name, default))


STOP_BUFFER_ATR = _f("SURGE_L13_STOP_BUFFER_ATR", "0.25")      # distance under the structural low
MIN_STOP_ATR = _f("SURGE_L13_MIN_STOP_ATR", "0.75")            # a stop tighter than this is noise
SWING_LOOK = int(_f("SURGE_STOP_SWING_BARS", "5"))             # same bars as Phase 1
PIVOT_K = int(_f("SURGE_L13_PIVOT_K", "3"))                    # bars each side that confirm a swing low
PIVOT_LOOK = int(_f("SURGE_L13_PIVOT_LOOK", "30"))
RES_K = int(_f("SURGE_L13_RES_K", "5"))                        # bars each side that confirm a swing high
RES_LOOK = int(_f("SURGE_L13_RES_LOOK", "252"))
MIN_GAP_ATR = _f("SURGE_L13_MIN_GAP_ATR", "0.25")              # a level closer than this above the entry is not a target
BASE_LOOK = int(_f("SURGE_L13_BASE_LOOK", "60"))               # bars before the breakout that make the base
LEG_LOOK = int(_f("SURGE_L13_LEG_LOOK", "120"))                # bars that make the last leg for the Fibonacci extensions
T1_MIN_R = _f("SURGE_L13_T1_MIN_R", "2")
T1_MAX_R = _f("SURGE_L13_T1_MAX_R", "4")
T2_MIN_R = _f("SURGE_L13_T2_MIN_R", "3")
T2_MIN_GAP_R = _f("SURGE_L13_T2_MIN_GAP_R", "0.75")            # T2 sits at least this many R above T1: a second target 0.3R past the first is not a second target (seen on the first live run)
T2_MAX_R = _f("SURGE_L13_T2_MAX_R", "6")
TIME_STOP = {"near": int(_f("SURGE_L13_TIME_STOP_NEAR", "40")), "medium": int(_f("SURGE_L13_TIME_STOP_MEDIUM", "130")), "long": int(_f("SURGE_L13_TIME_STOP_LONG", "250"))}
LADDER = [(2.0, "stop to breakeven + 0.5R", None), (3.0, "trail the 20-day EMA, never below the +2R stop", "ema20"), (5.0, "trail the 10-day EMA, never below the +3R stage", "ema10"),
          (10.0, "trail the 8-day EMA", "ema8"), (20.0, "lock at least +15R and trail the 8-day EMA", "ema8")]


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _r(x, nd=2):
    try:
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _dm(d64) -> str:
    d = np.datetime64(d64, "D").astype("datetime64[D]").item()
    return f"{d.day} {d:%b}"


def _ema_last(c: np.ndarray, j: int, n: int) -> float | None:
    if j + 1 < n:
        return None
    a = 2.0 / (n + 1)
    e = float(c[max(0, j - 3 * n)])
    for x in c[max(0, j - 3 * n) + 1:j + 1]:
        e = a * float(x) + (1 - a) * e
    return e


# ---------------------------------------------------------------------------------------------- stop
def structural_stop(b, j: int, entry: float, atr: float, mult: float, status: str, pivot: float | None) -> dict | None:
    """Stop under the structure that invalidates the setup. mult = the horizon's ATR cap. None when no stop below the entry exists."""
    swing5 = float(np.min(b.l[max(0, j - SWING_LOOK + 1):j + 1]))
    if status == "ready" and pivot is not None:
        base, basis = (pivot, "below breakout pivot") if pivot <= swing5 else (swing5, f"below {SWING_LOOK}-bar low")
    else:
        idx = [int(i) for i in b.pivots_before("low", PIVOT_K, j, lo=max(0, j - PIVOT_LOOK)) if b.l[int(i)] < entry]
        if idx and float(b.l[idx[-1]]) <= swing5:
            base, basis = float(b.l[idx[-1]]), f"below swing low {_dm(b.date[idx[-1]])}"
        else:
            base, basis = swing5, f"below {SWING_LOOK}-bar low"
    stop = base - STOP_BUFFER_ATR * atr
    cap = entry - mult * atr
    if stop < cap:
        stop, basis = cap, f"{mult:g} x ATR cap"
    if entry - stop < MIN_STOP_ATR * atr:
        stop, basis = entry - MIN_STOP_ATR * atr, f"{MIN_STOP_ATR:g} x ATR floor"
    if stop >= entry:
        return None
    return {"stop": stop, "basis": basis, "structure": base}


# ---------------------------------------------------------------------------------------------- targets
def resistance_pool(b, j: int, entry: float, atr: float, status: str, pivot: float | None, breakout_bar: int | None) -> list[dict]:
    """Every level above the entry that price could meet, ascending and de-duplicated to the tick. Each: price, kind, label."""
    gap = MIN_GAP_ATR * atr
    pool: list[dict] = []
    for i in b.pivots_before("high", RES_K, j, lo=max(0, j - RES_LOOK)):
        p = float(b.h[int(i)])
        if p > entry + gap:
            pool.append({"price": p, "kind": "swing_high", "label": f"swing high {_dm(b.date[int(i)])}"})
    h52 = float(b.high52[j]) if not np.isnan(b.high52[j]) else None
    if h52 is not None and h52 > entry + gap:
        pool.append({"price": h52, "kind": "52w_high", "label": "52-week high"})
    # measured move: the height of the base added to the pivot (watchlist: to the 52-week high the entry sits on)
    piv = pivot if (status == "ready" and pivot is not None) else entry
    end = breakout_bar if (status == "ready" and breakout_bar is not None) else j
    lo = max(0, end - BASE_LOOK)
    if end > lo:
        height = piv - float(np.min(b.l[lo:end]))
        if height > 0 and piv + height > entry + gap:
            pool.append({"price": piv + height, "kind": "measured_move", "label": "measured move (base height)"})
    # Fibonacci extensions of the last leg
    leg_low = float(np.min(b.l[max(0, j - LEG_LOOK):j + 1]))
    leg_high = float(np.max(b.h[max(0, j - RES_LOOK):j + 1]))
    if leg_high > leg_low:
        for k, lbl in ((1.272, "1.272 extension"), (1.618, "1.618 extension")):
            p = leg_low + k * (leg_high - leg_low)
            if p > entry + gap:
                pool.append({"price": p, "kind": "fib_extension", "label": lbl})
    pool.sort(key=lambda x: x["price"])
    out: list[dict] = []
    for x in pool:
        x["price"] = _tick(x["price"])
        if not out or x["price"] > out[-1]["price"]:
            out.append(x)
    return out


def pick_targets(pool: list[dict], entry: float, d: float) -> dict:
    """T1 = the first level paying >= T1_MIN_R (and <= T1_MAX_R); T2 = the next level at least T2_MIN_GAP_R above T1 paying >= T2_MIN_R (and <= T2_MAX_R). Mechanical multiples, labelled, when no level fits."""
    t1 = next((x for x in pool if (x["price"] - entry) / d >= T1_MIN_R), None)
    if t1 is not None and (t1["price"] - entry) / d > T1_MAX_R:
        t1 = None
    if t1 is not None:
        t1p, t1b = t1["price"], t1["label"]
    else:
        t1p, t1b = _tick(entry + T1_MIN_R * d), f"{T1_MIN_R:g}R (no resistance between {T1_MIN_R:g}R and {T1_MAX_R:g}R)"
    t2 = next((x for x in pool if (x["price"] - t1p) / d >= T2_MIN_GAP_R and (x["price"] - entry) / d >= T2_MIN_R), None)
    if t2 is not None and (t2["price"] - entry) / d > T2_MAX_R:
        t2 = None
    if t2 is not None:
        t2p, t2b = t2["price"], t2["label"]
    else:
        r2 = max(T2_MIN_R, (t1p - entry) / d + 1.0)
        t2p, t2b = _tick(entry + r2 * d), f"{r2:.1f}R (no resistance between {T2_MIN_R:g}R and {T2_MAX_R:g}R)"
    between = [{"price": x["price"], "label": x["label"]} for x in pool if entry < x["price"] < t1p][:4]
    return {"t1": t1p, "t1_basis": t1b, "t2": t2p, "t2_basis": t2b, "resistance_below_t1": between}


# ---------------------------------------------------------------------------------------------- trail
def trail_ladder(b, j: int, entry: float, d: float, horizon: str) -> dict:
    refs = {"ema8": _ema_last(b.c, j, 8), "ema10": _ema_last(b.c, j, 10), "ema20": _ema_last(b.c, j, 20)}
    steps = [{"at_r": r, "trigger_price": _tick(entry + r * d), "action": act, "ref": ref} for r, act, ref in LADDER]
    ts = TIME_STOP[horizon]
    text = ("At +2R (" + f"{steps[0]['trigger_price']:,.2f}" + ") stop to breakeven + 0.5R; +3R trail the 20-day EMA; +5R the 10-day EMA; +10R the 8-day EMA; +20R lock +15R. "
            f"At T2 sell half and extend the target to the next resistance while the trend holds. Time stop: out after {ts} sessions if below +1R; stay while above +2R.")
    return {"steps": steps, "refs": {k: _r(v) for k, v in refs.items()}, "time_stop_sessions": ts, "text": text}


# ---------------------------------------------------------------------------------------------- the layer
def risk_and_trail(b, j: int, entry: float, horizon: str, trig: dict, stop_atr_mult: float) -> dict | None:
    """Structural levels for one candidate, with the same keys as surge_report.levels() plus the layer's own. None when the bar has no usable ATR / stop (the report then falls back to Phase 1, loudly)."""
    atr = float(b.atr14[j]) if not np.isnan(b.atr14[j]) else None
    if atr is None or atr <= 0 or entry <= 0:
        return None
    status = trig.get("status")
    pivot = trig.get("pivot")
    st = structural_stop(b, j, entry, atr, stop_atr_mult, status, pivot)
    if st is None:
        return None
    entry, stop = _tick(entry), _tick(st["stop"])
    d = _tick(entry - stop)
    if d <= 0:
        return None
    pool = resistance_pool(b, j, entry, atr, status, pivot, trig.get("bar"))
    tg = pick_targets(pool, entry, d)
    t1, t2 = tg["t1"], tg["t2"]
    ladder = trail_ladder(b, j, entry, d, horizon)
    return {"entry_price": entry, "stop_price": stop, "t1_price": t1, "t2_price": t2, "risk_pct": _r(100.0 * d / entry), "rr_to_t1": _r((t1 - entry) / d), "rr_to_t2": _r((t2 - entry) / d),
            "stop_distance": _r(d), "stop_atr": _r(d / atr), "t1_pct": _r(100.0 * (t1 - entry) / entry), "t2_pct": _r(100.0 * (t2 - entry) / entry), "atr14": _r(atr), "stop_basis": st["basis"],
            "t1_basis": tg["t1_basis"], "t2_basis": tg["t2_basis"], "resistance_below_t1": tg["resistance_below_t1"], "trail_ladder": ladder["steps"], "trail_refs": ladder["refs"],
            "time_stop_sessions": ladder["time_stop_sessions"], "trail_plan_text": ladder["text"], "levels_method": "structural"}

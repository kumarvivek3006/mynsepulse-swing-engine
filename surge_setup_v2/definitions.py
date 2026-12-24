"""Strict definitions shared by the seven setups (owner's file of 23 Dec 2026, Section D). Pure: numpy only."""
from __future__ import annotations
import numpy as np

SWING_N, INTERNAL_N = 5, 3
ENTRY_BUFFER = 1.0025                     # entry = setup bar high + 0.25 %
CHASE_MAX = 1.03                          # entry above close x 1.03 -> reject
MAX_RISK_FRAC = 0.40                      # stop more than 40 % below entry -> reject
RETR = (0.382, 0.5, 0.618, 0.786)
EXT = (1.272, 1.618, 2.0)
FIB_TOL_ATR = 0.5
STAGE_SLOPE = 0.005                       # same default as surge_layers_a.STAGE_SLOPE (copied, not imported)

# per setup: time stop (sessions), base size (R), cooldown (sessions), ARMED validity (sessions), minimum R:R
SPEC = {
    "BOS_RETEST":      {"h": 60,  "base": 0.5, "cool": 10, "valid": 3, "min_rr": 1.5},
    "ORDER_BLOCK":     {"h": 120, "base": 1.0, "cool": 15, "valid": 3, "min_rr": 1.5},
    "LIQUIDITY_SWEEP": {"h": 40,  "base": 0.5, "cool": 10, "valid": 3, "min_rr": 1.0},
    "FVG_FILL":        {"h": 60,  "base": 0.5, "cool": 10, "valid": 3, "min_rr": 1.0},
    "PULLBACK":        {"h": 60,  "base": 1.0, "cool": 15, "valid": 3, "min_rr": 1.5},
    "BO_PULLBACK":     {"h": 120, "base": 1.0, "cool": 15, "valid": 3, "min_rr": 1.5},
    "WYCKOFF_ACC":     {"h": 250, "base": 0.5, "cool": 30, "valid": 5, "min_rr": 1.5},
    "BO_FVG":          {"h": 120, "base": 1.0, "cool": 15, "valid": 3, "min_rr": 1.5},        # R-184: breakout pullback + FVG (the R-183 replay's horizon / R:R)
    "SW_BASE_BREAKOUT": {"h": 40,  "base": 1.0, "cool": 10, "valid": 5, "min_rr": 1.5},       # R-163: Swing-family base breakout (SURGE_UNIFIED=on only; horizon per row: near 40 / medium 130)
}


def fin(*xs) -> bool:
    return all(x is not None and np.isfinite(x) for x in xs)


def retracement(L: float, H: float, r: float) -> float:
    """Retracement r of the leg L -> H, measured down from H: L + (1 - r) x (H - L)."""
    return L + (1.0 - r) * (H - L)


def extension(L: float, H: float, e: float) -> float:
    return L + e * (H - L)


def fib_confluence(level: float, L: float, H: float, atr: float) -> str | None:
    """Name of the first retracement level within 0.5 ATR of `level`, else None."""
    if not fin(level, L, H, atr) or H <= L or atr <= 0:
        return None
    for r in RETR:
        if abs(level - retracement(L, H, r)) <= FIB_TOL_ATR * atr:
            return f"{r:.3f}"
    return None


def avg_body20(b, t: int) -> float | None:
    """Mean absolute body of the 20 bars before t (t excluded)."""
    if t < 20:
        return None
    return float(np.mean(np.abs(b.c[t - 20:t] - b.o[t - 20:t])))


def close_top(b, t: int, frac: float = 0.30) -> bool:
    rng = b.h[t] - b.l[t]
    return bool(rng > 0 and (b.c[t] - b.l[t]) / rng >= 1.0 - frac)


def vol_ratio(b, t: int) -> float | None:
    """Volume of bar t over the 20-bar average of bars t-20..t-1 (the current bar excluded)."""
    if t < 20:
        return None
    a = float(np.mean(b.v[t - 20:t]))
    return float(b.v[t] / a) if a > 0 else None


def vol_ratio50(b, t: int) -> float | None:
    if t < 50:
        return None
    a = float(np.mean(b.v[t - 50:t]))
    return float(b.v[t] / a) if a > 0 else None


# ------------------------------------------------------------------ candle patterns (bar t, the setup bar)
def engulfing(b, t: int) -> bool:
    if t < 21:
        return False
    ab = avg_body20(b, t)
    green, red_prev = b.c[t] > b.o[t], b.c[t - 1] < b.o[t - 1]
    return bool(ab and green and red_prev and b.o[t] <= b.c[t - 1] and b.c[t] >= b.o[t - 1]
                and abs(b.c[t] - b.o[t]) >= 0.5 * ab and abs(b.c[t - 1] - b.o[t - 1]) >= 0.5 * ab)


def hammer(b, t: int) -> bool:
    body = abs(b.c[t] - b.o[t]); lo, hi = min(b.o[t], b.c[t]), max(b.o[t], b.c[t])
    lower, upper = lo - b.l[t], b.h[t] - hi
    return bool(body > 0 and lower >= 2.0 * body and upper <= 0.5 * body and close_top(b, t, 0.30))


def morning_star(b, t: int, atr: float) -> bool:
    if t < 2 or not fin(atr):
        return False
    b2 = b.o[t - 2] - b.c[t - 2]                                   # red body of T-2
    return bool(b2 >= 1.0 * atr and abs(b.c[t - 1] - b.o[t - 1]) <= 0.3 * b2 and b.c[t] > b.o[t] and b.c[t] > (b.o[t - 2] + b.c[t - 2]) / 2.0)


def piercing(b, t: int) -> bool:
    if t < 1:
        return False
    return bool(b.c[t] > b.o[t] and b.c[t - 1] < b.o[t - 1] and b.o[t] < b.c[t - 1] and b.c[t] > (b.o[t - 1] + b.c[t - 1]) / 2.0)


def strong_close(b, t: int, atr: float) -> bool:
    return bool(fin(atr) and (b.c[t] - b.o[t]) >= 1.0 * atr and close_top(b, t, 0.30))


def candle(b, t: int, atr: float) -> str | None:
    for name, ok in (("bullish_engulfing", engulfing(b, t)), ("hammer", hammer(b, t)), ("morning_star", morning_star(b, t, atr)),
                     ("piercing_line", piercing(b, t)), ("strong_bullish_close", strong_close(b, t, atr))):
        if ok:
            return name
    return None


# ------------------------------------------------------------------ trend and stage
def stage(b, t: int) -> int | None:
    """Weinstein stage from the 150-day average (same rule as the engine's stage): 2 = above a rising average; 4 = falling average; 3 / 1 = flat after a rise / not."""
    m = b.sma150
    if t < 250 or not fin(m[t], m[t - 20], m[t - 100]) or m[t - 20] <= 0 or m[t - 100] <= 0:
        return None
    slope = m[t] / m[t - 20] - 1.0
    if slope > STAGE_SLOPE and b.c[t] > m[t]:
        return 2
    if slope < -STAGE_SLOPE:
        return 4
    return 3 if m[t] / m[t - 100] - 1.0 > 0.03 else 1


def strong_uptrend(b, t: int) -> bool:
    """close > 20EMA > 50SMA > 200SMA, the stack held for 20 sessions and the 50 / 200 rising."""
    if t < 220:
        return False
    for k in range(t - 19, t + 1):
        if not (fin(b.ema20[k], b.sma50[k], b.sma200[k]) and b.ema20[k] > b.sma50[k] > b.sma200[k]):
            return False
    return bool(b.c[t] > b.ema20[t] and b.sma50[t] > b.sma50[t - 20] and b.sma200[t] > b.sma200[t - 20])


def weekly_up(b, t: int, index_close=None) -> bool | None:
    """Weekly HTF trend from weeks ending on or before bar t: close > rising 20-week MA, 10-week EMA > 20-week MA, 13-week return above the index (when given)."""
    d = b.date[:t + 1]
    if len(d) < 160:
        return None
    wk = (d.astype("datetime64[W]")).astype(np.int64)
    last = np.r_[np.nonzero(np.diff(wk))[0], len(d) - 1]
    if b.date[t].astype("datetime64[D]").astype(object).weekday() != 4:            # the running week is incomplete: use completed weeks only
        last = last[:-1]
    wc = b.c[:t + 1][last]
    if len(wc) < 25:
        return None
    m20 = np.convolve(wc, np.ones(20) / 20, mode="valid")
    e10 = wc[0]; es = []
    for x in wc:
        e10 = e10 + (x - e10) * (2 / 11); es.append(e10)
    ok = wc[-1] > m20[-1] and m20[-1] > m20[-5] and es[-1] > m20[-1]
    if index_close is not None and len(index_close) == len(b.c):
        ic = index_close[:t + 1][last]
        if len(ic) > 13 and ic[-14] > 0 and wc[-14] > 0:
            ok = ok and (wc[-1] / wc[-14]) > (ic[-1] / ic[-14])
    return bool(ok)


# ------------------------------------------------------------------ setup outputs
def forming(setup: str, t: int, waiting: str, **extra) -> dict:
    return {"setup": setup, "stage": "FORMING", "t": t, "waiting": waiting, "checks": {}, **extra}


def armed(setup: str, b, t: int, stop: float, t1_struct: float | None, t1_name: str, leg: tuple, inval: float, checks: dict, fib_anchor: float | None, **extra) -> dict:
    """The setup bar is bar t: entry = its high + 0.25 %. `checks` holds the per-setup gate inputs: trigger, volume, close_quality, candle, hold (bools) plus extras."""
    atr = float(b.atr14[t])
    return {"setup": setup, "stage": "ARMED", "t": t, "setup_bar": t, "entry": round(float(b.h[t]) * ENTRY_BUFFER, 4), "stop": float(stop),
            "t1_struct": None if t1_struct is None else float(t1_struct), "t1_name": t1_name, "leg": (None if leg[0] is None else float(leg[0]), None if leg[1] is None else float(leg[1])),
            "inval": float(inval), "atr": atr, "close": float(b.c[t]), "candle": candle(b, t, atr), "fib": None if fib_anchor is None or leg[0] is None or leg[1] is None else fib_confluence(fib_anchor, leg[0], leg[1], atr),
            "checks": checks, **extra}


def nearest_pivot_high_above(b, P, t: int, level: float) -> float | None:
    """Lowest usable 5-5 pivot high strictly above `level` (resistance)."""
    hs = [float(b.h[k]) for k in P.usable("swing", "high", t) if b.h[k] > level]
    return min(hs) if hs else None


def resistances_above(b, P, t: int, level: float) -> list[float]:
    return sorted(float(b.h[k]) for k in P.usable("swing", "high", t) if b.h[k] > level)

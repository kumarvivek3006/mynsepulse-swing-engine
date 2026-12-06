"""
surge_exhaustion.py — SUB-LAYER 10.5, THE EXHAUSTION GATE (owner's order of 6 Dec 16:17 IST, gap 1, priority 1). Pure functions of one symbol's bars; no I/O.

A breakout is a buy only if the stock is not already stretched. A stock breaking out today with RSI 82 used to be READY-FRESH; this gate says it is not. It runs after layer 10 and before the trade plan (11-13),
on every candidate the report surfaces, and answers one question per horizon: is the move already exhausted? Hard block if ANY of:
  rsi            RSI(14) > 75 (near, medium) or > 80 (long)
  extension      close > 15% above the 50-day EMA (near, medium) or > 25% above the 200-day EMA (long)
  up_streak      3 or more consecutive up days, each more than 1.5%
  parabolic      more than 20% gain over the last 10 sessions
  climax         volume at 5x or more the 50-day average on any of the last 3 sessions with the close in the lower half of that day's range
  divergence     bearish RSI divergence: the highest high of the last 20 sessions is above the highest high of the 20 sessions before it, while RSI at that high is lower (by at least DIV_MARGIN points)
                 (a window comparison over 40 bars, not a swing-pivot rule: it includes today, which a confirmed pivot cannot)
Every threshold is a hand-set value from the order, switchable by env (SURGE_EXH_*), and NOT calibrated: the forward-returns study is to calibrate them. Divergence in particular is common in
ordinary uptrends and its margin (2 RSI points) is my choice, not the order's.

Output (every candidate): exhaustion_pass, exhaustion_reasons, exhaustion_score (0-100, 100 = clean: 1 minus the worst of the six pressures, each ramping from a comfort level to its limit; descriptive,
never used in conviction), rsi_14, extension_50ema_pct, extension_200ema_pct, consecutive_up_days, gain_10sessions_pct, volume_climax_detected, divergence_detected, exhaustion_unknown (inputs that did not exist:
those tests could not fire, they are listed and never counted as a pass of that test).
Layer 9 (technical): rsi, extension and divergence are the order's three triggers for technical score = 0 (`layer9_triggers`).
"""
from __future__ import annotations

import os

import numpy as np

from e2_core import ema


def _f(k, d):
    return float(os.environ.get(k, d))


RSI_MAX = {"near": _f("SURGE_EXH_RSI_NEAR", "75"), "medium": _f("SURGE_EXH_RSI_MEDIUM", "75"), "long": _f("SURGE_EXH_RSI_LONG", "80")}
EXT_MAX = {"near": _f("SURGE_EXH_EXT_NEAR", "15"), "medium": _f("SURGE_EXH_EXT_MEDIUM", "15"), "long": _f("SURGE_EXH_EXT_LONG", "25")}
EXT_BASIS = {"near": 50, "medium": 50, "long": 200}
UP_DAY_PCT = _f("SURGE_EXH_UP_DAY_PCT", "1.5")
UP_DAYS = int(_f("SURGE_EXH_UP_DAYS", "3"))
PARA_PCT = _f("SURGE_EXH_PARABOLIC_PCT", "20")
PARA_SESSIONS = int(_f("SURGE_EXH_PARABOLIC_SESSIONS", "10"))
CLIMAX_X = _f("SURGE_EXH_CLIMAX_X", "5")
CLIMAX_LOOK = int(_f("SURGE_EXH_CLIMAX_LOOK", "3"))
DIV_HALF = int(_f("SURGE_EXH_DIV_HALF", "20"))
DIV_MARGIN = _f("SURGE_EXH_DIV_MARGIN", "2")
# comfort levels for the descriptive score only (pressure 0 at or below, 1 at the limit)
COMFORT = {"rsi": 60.0, "ext": 5.0, "para": 8.0}
COMPONENTS = ("rsi", "extension", "up_streak", "parabolic", "climax", "divergence")
LAYER9 = ("rsi", "extension", "divergence")


def _ema_cached(b, span: int) -> np.ndarray:
    k = f"_ema{span}"
    if not hasattr(b, k):
        setattr(b, k, ema(np.asarray(b.c, float), span))
    return getattr(b, k)


def _r(x, nd=1):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def measure(b, j: int) -> dict:
    """The raw quantities, before any horizon threshold. None where an input does not exist (named in `unknown`)."""
    m = {"rsi": None, "ext50": None, "ext200": None, "up_streak": 0, "gain10": None, "climax": False, "climax_detail": None, "divergence": False, "div_detail": None, "unknown": []}
    c = float(b.c[j])
    rsi = float(b.rsi14[j]) if not np.isnan(b.rsi14[j]) else None
    if rsi is None:
        m["unknown"].append("rsi")
    m["rsi"] = rsi
    if j >= 50:
        e50 = float(_ema_cached(b, 50)[j])
        m["ext50"] = 100.0 * (c / e50 - 1.0) if e50 > 0 else None
    if j >= 200:
        e200 = float(_ema_cached(b, 200)[j])
        m["ext200"] = 100.0 * (c / e200 - 1.0) if e200 > 0 else None
    for k, key in (("extension", "ext50"), ("extension_200", "ext200")):
        if m[key] is None:
            m["unknown"].append(k)
    n = 0
    k = j
    while k >= 1 and b.c[k - 1] > 0 and 100.0 * (b.c[k] / b.c[k - 1] - 1.0) > UP_DAY_PCT:
        n += 1
        k -= 1
    m["up_streak"] = n
    if j >= PARA_SESSIONS and b.c[j - PARA_SESSIONS] > 0:
        m["gain10"] = 100.0 * (c / float(b.c[j - PARA_SESSIONS]) - 1.0)
    else:
        m["unknown"].append("parabolic")
    for k in range(max(0, j - CLIMAX_LOOK + 1), j + 1):
        rv = b.relvol[k]
        if not np.isnan(rv) and rv >= CLIMAX_X and b.close_pos[k] < 0.5:
            m["climax"], m["climax_detail"] = True, {"relvol": float(rv), "sessions_ago": j - k, "close_pos": float(b.close_pos[k])}
            break
    if np.isnan(b.relvol[max(0, j - CLIMAX_LOOK + 1):j + 1]).all():
        m["unknown"].append("climax")
    lo = j - 2 * DIV_HALF + 1
    if lo >= 0 and not np.isnan(b.rsi14[lo:j + 1]).any():
        old = lo + int(np.argmax(b.h[lo:lo + DIV_HALF]))
        new = lo + DIV_HALF + int(np.argmax(b.h[lo + DIV_HALF:j + 1]))
        r_old, r_new = float(b.rsi14[old]), float(b.rsi14[new])
        if b.h[new] > b.h[old] and r_new < r_old - DIV_MARGIN:
            m["divergence"] = True
            m["div_detail"] = {"price_old": float(b.h[old]), "price_new": float(b.h[new]), "rsi_old": r_old, "rsi_new": r_new, "bars_between": new - old}
    else:
        m["unknown"].append("divergence")
    return m


def _ramp(x, lo, hi):
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0)) if x is not None else 0.0


def assess(b, j: int, horizon: str) -> dict:
    """The gate for one bar and one horizon."""
    m = measure(b, j)
    hz = horizon if horizon in RSI_MAX else "near"
    basis = EXT_BASIS[hz]
    ext = m["ext50"] if basis == 50 else m["ext200"]
    tr, reasons = {}, []
    tr["rsi"] = m["rsi"] is not None and m["rsi"] > RSI_MAX[hz]
    if tr["rsi"]:
        reasons.append(f"RSI {m['rsi']:.0f} is above {RSI_MAX[hz]:.0f}")
    tr["extension"] = ext is not None and ext > EXT_MAX[hz]
    if tr["extension"]:
        reasons.append(f"price is {ext:.0f}% above the {basis}-day EMA (limit {EXT_MAX[hz]:.0f}%)")
    tr["up_streak"] = m["up_streak"] >= UP_DAYS
    if tr["up_streak"]:
        reasons.append(f"{m['up_streak']} consecutive up days of more than {UP_DAY_PCT:g}%")
    tr["parabolic"] = m["gain10"] is not None and m["gain10"] > PARA_PCT
    if tr["parabolic"]:
        reasons.append(f"parabolic: {m['gain10']:+.0f}% in {PARA_SESSIONS} sessions (limit {PARA_PCT:.0f}%)")
    tr["climax"] = bool(m["climax"])
    if tr["climax"]:
        d = m["climax_detail"]
        reasons.append(f"volume climax: {d['relvol']:.1f}x the 50-day average with the close in the lower half of the range, {d['sessions_ago']} session(s) ago")
    tr["divergence"] = bool(m["divergence"])
    if tr["divergence"]:
        d = m["div_detail"]
        reasons.append(f"bearish RSI divergence: price high {d['price_new']:.2f} above {d['price_old']:.2f} while RSI {d['rsi_new']:.0f} is below {d['rsi_old']:.0f}")
    pressures = [1.0 if tr[k] else 0.0 for k in ("up_streak", "climax", "divergence")]
    pressures += [_ramp(m["rsi"], COMFORT["rsi"], RSI_MAX[hz]), _ramp(ext, COMFORT["ext"], EXT_MAX[hz]), _ramp(m["gain10"], COMFORT["para"], PARA_PCT)]
    return {"exhaustion_pass": not any(tr.values()), "exhaustion_reasons": reasons, "exhaustion_score": _r(100.0 * (1.0 - max(pressures)), 0),
            "rsi_14": _r(m["rsi"]), "extension_50ema_pct": _r(m["ext50"]), "extension_200ema_pct": _r(m["ext200"]), "consecutive_up_days": int(m["up_streak"]),
            "gain_10sessions_pct": _r(m["gain10"]), "volume_climax_detected": bool(m["climax"]), "divergence_detected": bool(m["divergence"]),
            "exhaustion_unknown": sorted(set(m["unknown"])), "exhaustion_triggers": [k for k in COMPONENTS if tr[k]],
            "layer9_triggers": [k for k in LAYER9 if tr[k]]}

"""
surge_smartmoney.py — R-119 item 9a (owner's order of 22 Dec 2026): DELIVERY VALUE z-score WITH PRICE CONTEXT for Layer 6 (smart money). SURGE_SM_DELVAL = off | shadow | on, DEFAULT OFF (own variable).

The COILING context (surge_coil.delivery_context) reads delivery PERCENT. A stock whose delivery share is steady but whose turnover doubled shows no change there, while the rupees actually taken home (delivery quantity x price)
did. Here:
  value[j]  = delivery % / 100 x volume x close of the SAME session (the bhavcopy lag is applied by the caller: `dv` is already the lagged series, so volume and close are read `lag` sessions back)
  z         = (mean of ln value over the last 10 sessions - mean over the 60 before) / std of those 60 (needs >= 6 of 10 and >= 35 of 60 valid)
  price context (all from bars <= j): loc = close's position in the 60-session range (0 low, 1 high); near_high = within 3% of the 52-week high; clv = 20-session volume-weighted close location
  accumulation  z >= 0.75, loc <= 0.6 and clv >= 0  (money taken home while the stock is cheap in its range and closes well)
  distribution  z >= 1.0, near the 52-week high and clv < 0 (heavy delivery into strength with weak closes)
  participation z >= 0.75 otherwise (a trend being bought: mildly positive)
score 0-100 with 50 neutral: accumulation 50 + ramp(z, .75 -> 3)/2; distribution 50 - ramp(z, 1 -> 3)/2; participation 55 + ramp(z, .75 -> 2)/4; else 50 + clip(z, -1, 1) x 15. Never zero for "no signal".
shadow: Layer 6's detail carries `delivery_value`; the score is unchanged. on: part `deliv_val` joins Layer 6's parts at weight SM_DELVAL_W (default 25) beside the existing parts (the coverage denominator follows).
Every number is a hand-set design value tested in the Step 3 ablation (R-120), not fitted.
"""
from __future__ import annotations

import logging
import os

import numpy as np

log = logging.getLogger("surge.smartmoney")
REC, PRI = 10, 60
Z_ACC, Z_DIST, LOC_ACC = 0.75, 1.0, 0.6


def mode() -> str:
    v = (os.environ.get("SURGE_SM_DELVAL", "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("SURGE_SM_DELVAL=%r is not off|shadow|on; using off", v)
        return "off"
    return v


def weight() -> float:
    try:
        w = float(os.environ.get("SM_DELVAL_W", "25"))
        if w != w or w < 0:
            raise ValueError(w)
        return w
    except ValueError:
        log.error("SM_DELVAL_W is not a non-negative number; using 25")
        return 25.0


def _ramp(x, lo, hi):
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0)) * 100.0


def delivery_value_context(dv, b, j: int, lag: int = 1):
    """dict(z, loc, clv, near_high, state) or None without enough data. dv = delivery % aligned to bars (already lagged by `lag`)."""
    if dv is None or b is None or j < PRI + REC + lag + 1:
        return None
    k0 = j - (REC + PRI) + 1
    idx = np.arange(k0, j + 1)
    src = idx - lag
    val = dv[idx] / 100.0 * b.v[src] * b.c[src]
    with np.errstate(invalid="ignore", divide="ignore"):
        lv = np.where(val > 0, np.log(val), np.nan)
    pri, rec = lv[:PRI], lv[PRI:]
    if np.isfinite(rec).sum() < 6 or np.isfinite(pri).sum() < 35:
        return None
    sd = float(np.nanstd(pri))
    if not sd > 0:
        return None
    z = float((np.nanmean(rec) - np.nanmean(pri)) / sd)
    lo, hi = float(b.l[j - 59:j + 1].min()), float(b.h[j - 59:j + 1].max())
    loc = (float(b.c[j]) - lo) / (hi - lo) if hi > lo else 0.5
    h52 = float(b.high52[j]) if np.isfinite(b.high52[j]) else None
    near_high = bool(h52 and b.c[j] >= 0.97 * h52)
    from surge_coil import clv_mean
    clv = clv_mean(b, j, 20)
    if clv is None:
        return None
    if z >= Z_DIST and near_high and clv < 0:
        state = "distribution"
    elif z >= Z_ACC and loc <= LOC_ACC and clv >= 0:
        state = "accumulation"
    elif z >= Z_ACC:
        state = "participation"
    else:
        state = "none"
    return {"z": round(z, 2), "loc": round(loc, 2), "clv": round(float(clv), 3), "near_high": near_high, "state": state}


def score(ctxd) -> float | None:
    if ctxd is None:
        return None
    z, st = ctxd["z"], ctxd["state"]
    if st == "accumulation":
        return 50.0 + _ramp(z, Z_ACC, 3.0) / 2.0
    if st == "distribution":
        return 50.0 - _ramp(z, Z_DIST, 3.0) / 2.0
    if st == "participation":
        return 55.0 + _ramp(z, Z_ACC, 2.0) / 4.0
    return 50.0 + float(np.clip(z, -1.0, 1.0)) * 15.0

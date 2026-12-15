"""
surge_coil.py — the COILING (pre-breakout accumulation) state and the richer accumulation ingredients (owner's order of 15 Dec 2026, 02:00 IST, after the MINDACORP gap).

WHY. A stock that sits 5 to 9% under its 52-week high in an orderly Stage 2 base never reached the Trade Desk before it broke out: `classify()` called it `not_actionable` (the WATCHLIST door is
"within 3.0% of the high, or RS at a 126-session high"), the conviction tier cut could drop it, a Stage 1 base failed the near / medium stage rule, and accumulation / smart money were only
score components. COILING is a separate, additive way onto the WATCHLIST: a stock that is un-broken, within COIL_MAX_DIST of its pivot, in a Stage 1 base or Stage 2, and scores at least
COIL_MIN of the eight criteria below. It is a DISPLAY and SIZING state (provisional 0.25R, 0.5R at 7 or more): never a gate, never a trigger, never a deletion. Every row it admits carries the
reasons it would otherwise have been dropped.

SWITCH. SURGE_V3_COILING = off | shadow | on (`surge_v3.resolve_shadow_default`): unset = shadow when the Phase 1 master is shadow or on, off when the master is off. SHADOW computes everything and
LOGS it (`SURGE|V3|COIL|...`), the report is byte-identical. ON admits the rows, adds the `v3_coil*` fields, sorts COILING rows with the armed rows, and feeds the new ingredients into Layers 6 and 7.

THE EIGHT CRITERIA (hand-set interim values, NOT backtested; each an env switch SURGE_COIL_*; the extended-history study `surge_coil_study.py` calibrates them):
  base         Stage 1, or Stage 2 reached within the last 40 sessions (early Stage 2)
  distance     price 0 to COIL_MAX_DIST (5.0)% under the 52-week high (the pivot): the precondition, always true on an assessed row
  atr          ATR% in the lowest COIL_ATR_PCTL (40) percent of its last 60 sessions
  flow         the last 40 sessions' up-day volume is at least the down-day volume (ratio >= 1.0) AND OBV is higher than 20 sessions ago (or a delivery accumulation reading)
  lows         the last two swing lows are flat or rising (within 1.5%), else the 20-session low holds above the prior 20-session low
  tight        the closes of the last three weeks (j, j-5, j-10) sit within 3.5% of each other
  rs           RS percentile >= 80, or rising over 20 sessions from at least 50
  value        close inside the 60-session value area (70% of the volume-at-price) or within 3% of its point of control, and not below the value area
Interim: COILING = the distance precondition and at least COIL_MIN (6) of the 8. (5 admitted about 50 rows per horizon on the 8-11 Dec replay, 6 about 30: 6 is the starting point, not a finding.)

THE INGREDIENTS (all from daily OHLCV and delivery %; no intraday data; the volume profile spreads each bar's volume evenly across its high-low range):
  udvol       up-day volume / down-day volume over 40 sessions
  clv         volume-weighted close location value over 20 sessions (-1 closes on the low, +1 on the high)
  poc         point of control, value area (70%) and where the close sits against them
  absorption  sessions with volume >= 1.5x the 50-day average, a range of at most 0.9 ATR, a close in the upper half, near the bottom of the 60-session range
  shakeout    a low under the prior 20-session low that closes back above it within 2 bars on volume >= 1.2x, and a low-volume TEST (<= 0.7x) that holds above the shakeout low
  obv         slope over 40 sessions as a share of volume, and bullish divergence (price lower low, OBV higher low)
  delivery    z-score of the last 10 sessions' delivery % against the prior 60, read WITH the price location: rising at the base low is accumulation; high at the range high with weak closes
              is a distribution warning (not a zero)
Layers 6 and 7 use these when the switch is on (weights below, hand-set). The 0-100 scores stay non-gating.
"""
from __future__ import annotations

import json
import logging
import os

import numpy as np

import surge_v3 as V3

log = logging.getLogger("surge.coil")
LOG_PREFIX = "SURGE|V3|COIL|"


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


COIL_MAX_DIST = _f("SURGE_COIL_MAX_DIST", "5.0")                      # was 8.0; R-79 (owner, 15 Dec, after the calibration study: proximity beyond 8% hurts, 3-5% moderate)
COIL_ATR20_PCTL = _f("SURGE_COIL_ATR20_PCTL", "20")                   # R-79: the one ingredient worth testing next (study: ATR percentile <= 20, +0.59 pts, the only one positive in both halves); a SEPARATE shadow flag, never in the score
COIL_ATR_PCTL = _f("SURGE_COIL_ATR_PCTL", "40")
COIL_MIN = int(_f("SURGE_COIL_MIN", "6"))
COIL_UDV_MIN = _f("SURGE_COIL_UDV_MIN", "1.0")
COIL_LOWS_TOL = _f("SURGE_COIL_LOWS_TOL", "0.015")
COIL_TIGHT_PCT = _f("SURGE_COIL_TIGHT_PCT", "3.5")
COIL_RS_MIN = _f("SURGE_COIL_RS_MIN", "80")
COIL_RS_RISE_FLOOR = _f("SURGE_COIL_RS_RISE_FLOOR", "50")
COIL_POC_NEAR = _f("SURGE_COIL_POC_NEAR_PCT", "3.0")
COIL_SIZE_BASE = _f("SURGE_COIL_SIZE", "0.25")
COIL_SIZE_HIGH = _f("SURGE_COIL_SIZE_HIGH", "0.5")
COIL_HIGH_SCORE = int(_f("SURGE_COIL_HIGH_SCORE", "7"))
CRITERIA = ("base", "distance", "atr", "flow", "lows", "tight", "rs", "value")
PROFILE_LOOK, PROFILE_BINS, VALUE_AREA = 60, 40, 0.70

# Layer weights when the ingredients are on (hand-set, unvalidated; the 7 Dec study found the old Layer 6 / 7 about zero predictive, so these are NOT a claim of strength)
ACC2_W = {"obv": 15, "dryup": 10, "spring": 10, "higher_lows": 10, "delivery": 10, "udvol": 15, "clv": 10, "poc": 10, "absorption": 5, "shakeout": 5}
SM2_W = {"deliv_ctx": 40, "promoter": 30, "dii": 30}


def mode(env=None) -> str:
    return V3.resolve_shadow_default("coiling", env)


def on(env=None) -> bool:
    return mode(env) == "on"


def active(env=None) -> bool:
    return mode(env) in ("shadow", "on")


def _ramp(x, lo, hi) -> float:
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0) * 100.0)


def _fin(x) -> bool:
    return x is not None and np.isfinite(x)


# ---------------------------------------------------------------------------------------------- ingredients (pure; b = Bars, j = bar index)
def up_down_volume(b, j: int, n: int = 40):
    """Up-day volume / down-day volume over the last n sessions (up = close above the previous close). None under n+1 bars or with no down-day volume."""
    if j < n:
        return None
    c, v = b.c[j - n:j + 1], b.v[j - n + 1:j + 1]
    d = np.diff(c)
    up, dn = float(v[d > 0].sum()), float(v[d < 0].sum())
    if dn <= 0:
        return None if up <= 0 else 9.99
    return round(up / dn, 3)


def clv_mean(b, j: int, n: int = 20):
    """Volume-weighted close location value, -1 (close on the low) to +1 (close on the high), over the last n sessions."""
    if j < n:
        return None
    h, l, c, v = b.h[j - n + 1:j + 1], b.l[j - n + 1:j + 1], b.c[j - n + 1:j + 1], b.v[j - n + 1:j + 1]
    r = h - l
    clv = np.where(r > 0, ((c - l) - (h - c)) / np.where(r > 0, r, 1.0), 0.0)
    tv = float(v.sum())
    return None if tv <= 0 else round(float((clv * v).sum() / tv), 3)


def volume_profile(b, j: int, look: int = PROFILE_LOOK, bins: int = PROFILE_BINS):
    """(poc, val, vah, centers, hist) over the last `look` sessions: each bar's volume is spread evenly over the price bins its high-low range touches. None without enough bars."""
    if j < look:
        return None
    h, l, v = b.h[j - look + 1:j + 1], b.l[j - look + 1:j + 1], b.v[j - look + 1:j + 1]
    lo, hi = float(l.min()), float(h.max())
    if hi <= lo or not np.isfinite(lo) or not np.isfinite(hi):
        return None
    edges = np.linspace(lo, hi, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    touch = (centers[None, :] >= l[:, None]) & (centers[None, :] <= h[:, None])
    cnt = touch.sum(1)
    near = np.abs(centers[None, :] - ((h + l) / 2.0)[:, None]).argmin(1)
    for k in np.where(cnt == 0)[0]:                                       # a bar narrower than a bin: its volume goes to the bin nearest its middle
        touch[k, near[k]] = True
    cnt = touch.sum(1)
    hist = (touch * (v / cnt)[:, None]).sum(0)
    if hist.sum() <= 0:
        return None
    p = int(hist.argmax())
    lo_i = hi_i = p
    tot, acc = float(hist.sum()), float(hist[p])
    while acc < VALUE_AREA * tot and (lo_i > 0 or hi_i < bins - 1):
        down = hist[lo_i - 1] if lo_i > 0 else -1.0
        up = hist[hi_i + 1] if hi_i < bins - 1 else -1.0
        if up >= down:
            hi_i += 1
            acc += float(hist[hi_i])
        else:
            lo_i -= 1
            acc += float(hist[lo_i])
    return float(centers[p]), float(edges[lo_i]), float(edges[hi_i + 1]), centers, hist


def poc_reading(b, j: int):
    """{poc, val, vah, close_vs_poc_pct, in_value, above_value, below_value} or None."""
    vp = volume_profile(b, j)
    if vp is None:
        return None
    poc, val, vah = vp[0], vp[1], vp[2]
    c = float(b.c[j])
    return {"poc": round(poc, 2), "val": round(val, 2), "vah": round(vah, 2), "close_vs_poc_pct": round((c / poc - 1.0) * 100.0, 2), "in_value": bool(val <= c <= vah),
            "above_value": bool(c > vah), "below_value": bool(c < val)}


def absorption_count(b, j: int, look: int = 30) -> int | None:
    """Sessions in the last `look` with volume >= 1.5x the 50-day average, a range <= 0.9 ATR, a close in the upper half, in the lower 40% of the 60-session range."""
    if j < 60 + look:
        return None
    n = 0
    for k in range(j - look + 1, j + 1):
        lo, hi = float(b.l[k - 59:k + 1].min()), float(b.h[k - 59:k + 1].max())
        if hi <= lo or not np.isfinite(b.relvol[k]) or not np.isfinite(b.range_atr[k]):
            continue
        pos = (float(b.c[k]) - lo) / (hi - lo)
        if b.relvol[k] >= 1.5 and b.range_atr[k] <= 0.9 and b.close_pos[k] >= 0.5 and pos <= 0.4:
            n += 1
    return n


def shakeout_test(b, j: int, look: int = 30):
    """(age of the latest shakeout, test_held) or (None, False). Shakeout: a low under the prior 20-session low that closes back above that low within 2 bars on volume >= 1.2x the 50-day
    average, with the market still above it today. Test: a later session on volume <= 0.7x whose low holds above the shakeout low."""
    best = None
    for k in range(j - look, j + 1):
        if k < 21:
            continue
        sup = float(b.l[k - 20:k].min())
        if b.l[k] < sup and np.isfinite(b.relvol[k]) and b.relvol[k] >= 1.2:
            back = next((m for m in range(k, min(k + 2, j) + 1) if b.c[m] > sup), None)
            if back is not None and b.c[j] > sup:
                best = (k, float(b.l[k]))
    if best is None:
        return None, False
    k, low = best
    held = any(np.isfinite(b.relvol[m]) and b.relvol[m] <= 0.7 and b.l[m] >= low for m in range(k + 1, j + 1))
    return j - k, bool(held)


def obv_reading(b, j: int, n: int = 40):
    """{slope, divergence}: OBV change over n sessions as a share of the window's volume; bullish divergence = price made a lower low in the last 20 sessions than in the 20 before while
    OBV made a higher low."""
    if j < n + 1:
        return None
    vol = float(b.v[j - n + 1:j + 1].sum())
    if vol <= 0:
        return None
    slope = float(b.obv[j] - b.obv[j - n]) / vol
    a, p = slice(j - 19, j + 1), slice(j - 39, j - 19)
    div = bool(b.l[a].min() < b.l[p].min() and b.obv[a].min() > b.obv[p].min())
    return {"slope": round(slope, 4), "divergence": div}


def delivery_context(dv, b, j: int):
    """Delivery % read with the price location. z = (mean of the last 10 sessions - mean of the 60 before) / std of those 60. loc = position of the close in the 60-session range (0 low, 1 high).
    accumulation = rising delivery (z >= 0.5) in the lower half of the range; distribution = high delivery (z >= 1.0) within 3% of the 52-week high with a negative CLV. Returns None without data."""
    if dv is None or j < 70:
        return None
    rec, pri = dv[j - 9:j + 1], dv[j - 69:j - 9]
    if np.isnan(rec).sum() > 4 or np.isnan(pri).sum() > 25 or np.isnan(rec).all() or np.isnan(pri).all():
        return None
    sd = float(np.nanstd(pri))
    if sd <= 0:
        return None
    z = float((np.nanmean(rec) - np.nanmean(pri)) / sd)
    lo, hi = float(b.l[j - 59:j + 1].min()), float(b.h[j - 59:j + 1].max())
    loc = (float(b.c[j]) - lo) / (hi - lo) if hi > lo else 0.5
    h52 = float(b.high52[j]) if np.isfinite(b.high52[j]) else None
    near_high = bool(h52 and b.c[j] >= 0.97 * h52)
    clv = clv_mean(b, j, 20)
    acc = bool(z >= 0.5 and loc <= 0.5)
    dist = bool(z >= 1.0 and near_high and clv is not None and clv < 0)
    acc = acc and not dist                                                            # the two readings are exclusive: a warning at the range high is not accumulation
    return {"z": round(z, 2), "loc": round(loc, 2), "accumulation": acc, "distribution_warning": dist}


def deliv_ctx_score(ctxd) -> float | None:
    """0-100 with 50 neutral: accumulation lifts it, a distribution warning lowers it, nothing is a zero."""
    if ctxd is None:
        return None
    z = ctxd["z"]
    if ctxd["accumulation"]:
        return 50.0 + _ramp(z, 0.5, 2.5) / 2.0
    if ctxd["distribution_warning"]:
        return 50.0 - _ramp(z, 1.0, 3.0) / 2.0
    return 50.0 + float(np.clip(z, -1.0, 1.0)) * 15.0


def ingredient_parts(b, j: int, dv=None) -> tuple[dict, dict]:
    """(parts 0-100, readings) for the new Layer 6 parts."""
    parts, rd = {}, {}
    u = up_down_volume(b, j)
    if u is not None:
        rd["udvol"] = u
        parts["udvol"] = _ramp(u, 0.8, 1.6)
    c = clv_mean(b, j)
    if c is not None:
        rd["clv"] = c
        parts["clv"] = _ramp(c, -0.3, 0.3)
    p = poc_reading(b, j)
    if p is not None:
        rd["poc"] = p
        parts["poc"] = 100.0 if (p["in_value"] and p["close_vs_poc_pct"] >= 0) else 60.0 if p["in_value"] else 70.0 if p["above_value"] else 20.0
    a = absorption_count(b, j)
    if a is not None:
        rd["absorption"] = a
        parts["absorption"] = min(a, 3) / 3.0 * 100.0
    age, held = shakeout_test(b, j)
    rd["shakeout"] = {"age": age, "test_held": held}
    parts["shakeout"] = 0.0 if age is None else (100.0 if held else 70.0) * (1.0 - age / 30.0)
    o = obv_reading(b, j)
    if o is not None:
        rd["obv"] = o
    return parts, rd


# ---------------------------------------------------------------------------------------------- the COILING assessment
def _weekly_range_pct(b, j: int):
    if j < 10:
        return None
    w = np.array([b.c[j], b.c[j - 5], b.c[j - 10]], float)
    return round(100.0 * (float(w.max()) / float(w.min()) - 1.0), 2) if w.min() > 0 else None


def _lows_flat_or_rising(b, j: int, swing_lows) -> bool | None:
    s = [x for x in (swing_lows or []) if x is not None]
    if len(s) >= 2:
        return bool(s[-1] >= s[-2] * (1.0 - COIL_LOWS_TOL))
    if j < 40:
        return None
    return bool(float(b.l[j - 19:j + 1].min()) >= float(b.l[j - 39:j - 19].min()) * (1.0 - COIL_LOWS_TOL))


def assess(b, j: int, stage, early_stage2: bool, measure: dict, rs_hist=None, dv=None) -> dict:
    """The COILING assessment of one un-broken candidate. `measure` is surge_arming.measure() of the same bar. Returns {ok, score, total, criteria, values, size, ...}. `ok` needs the distance
    precondition and COIL_MIN criteria; it says nothing about HOW the row got here (the caller records the conversion reasons)."""
    dist = measure.get("distance_to_pivot_pct")
    crit = {k: False for k in CRITERIA}
    val = {"distance_to_pivot_pct": dist, "stage": stage, "early_stage2": bool(early_stage2)}
    crit["base"] = bool(stage == 1 or (stage == 2 and early_stage2))
    crit["distance"] = bool(dist is not None and 0.0 < dist <= COIL_MAX_DIST)
    a = measure.get("atr_pct_rank")
    crit["atr"] = bool(a is not None and a <= COIL_ATR_PCTL)
    val["atr_pct_rank"] = a
    u = up_down_volume(b, j)
    obv_up = bool(j >= 20 and b.obv[j] > b.obv[j - 20])
    dc = delivery_context(dv, b, j)
    crit["flow"] = bool((u is not None and u >= COIL_UDV_MIN and obv_up) or (dc is not None and dc["accumulation"] and obv_up))
    val.update(up_down_volume=u, obv_up_20=obv_up, delivery=dc)
    lows = _lows_flat_or_rising(b, j, measure.get("swing_lows"))
    crit["lows"] = bool(lows)
    wr = _weekly_range_pct(b, j)
    crit["tight"] = bool(wr is not None and wr <= COIL_TIGHT_PCT)
    val["weekly_close_range_pct"] = wr
    rs_now = measure.get("rs_percentile")
    rs_rise = None
    if rs_hist is not None:
        x = np.asarray(rs_hist, float)
        if len(x) > 20 and np.isfinite(x[-1]) and np.isfinite(x[-21]):
            rs_rise = bool(x[-1] >= x[-21] + 2.0 and x[-1] >= COIL_RS_RISE_FLOOR)
    crit["rs"] = bool((rs_now is not None and rs_now >= COIL_RS_MIN) or rs_rise)
    val.update(rs_percentile=rs_now, rs_rising_20=rs_rise)
    p = poc_reading(b, j)
    crit["value"] = bool(p is not None and not p["below_value"] and (p["in_value"] or abs(p["close_vs_poc_pct"]) <= COIL_POC_NEAR))
    val["poc"] = p
    score = sum(crit.values())
    ok = bool(crit["distance"] and score >= COIL_MIN and stage in (1, 2))
    size = COIL_SIZE_HIGH if score >= COIL_HIGH_SCORE else COIL_SIZE_BASE
    atr20 = bool(a is not None and a <= COIL_ATR20_PCTL)                       # shadow flag only: not a criterion, not in the score, not on a row; logged in the SURGE|V3|COIL| line
    return {"ok": ok, "score": score, "total": len(CRITERIA), "criteria": crit, "values": val, "size": size, "atr20": atr20}


def row_fields(a: dict, admitted_via: list | None) -> dict:
    """The additive v3_* fields of a row (the comparator allows v3_* keys to differ from the old report)."""
    return {"v3_coiling": bool(a["ok"]), "v3_coil_score": a["score"], "v3_coil_total": a["total"], "v3_coil_criteria": a["criteria"], "v3_coil_values": a["values"], "v3_coil_size_r": a["size"],
            "v3_coil_admitted_via": list(admitted_via or []), "v3_coil_note": "Provisional: COILING is a display and sizing state from hand-set interim criteria, not yet calibrated; never a trigger."}


def log_shadow(hn: str, assessed: int, rows: list) -> None:
    """One summary line per horizon (the rows are the best-scoring COILING candidates that the live funnel dropped or ranked outside the first 100)."""
    payload = {"h": hn, "assessed": assessed, "coiling": len(rows),
               "rows": [{"s": r["symbol"], "score": r["score"], "dist": r["dist"], "via": r["via"], "stage": r["stage"], "atr20": r.get("atr20")} for r in sorted(rows, key=lambda r: -r["score"])[:60]]}
    log.info("%s%s", LOG_PREFIX, json.dumps(payload, default=str, separators=(",", ":"), sort_keys=True))

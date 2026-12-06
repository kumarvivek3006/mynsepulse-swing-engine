"""
surge_layers_a.py — SURGE OPPORTUNITIES layers 1-9 (owner's order of 6 Dec 2026). Each layer is fn(ctx, sym, i, horizon) -> surge_core.LayerResult, where i is the row of the
day in ctx.panels.cal and the layer may use data up to and including that row only. A layer that cannot be computed returns score None and says what it lacked; a layer
that is computed on part of its inputs renormalises over what it has and reports its coverage in detail["coverage"] (never a silent neutral fill).

Layers here: 1 regime, 2 sector, 3 fundamental momentum. (4-9 follow.) All hand-set parameters are env-switchable and are tested by the backtest, not assumed right.
"""
from __future__ import annotations

import math
import os
from datetime import timedelta

import numpy as np

from surge_core import LayerResult

# ---------------------------------------------------------------- shared
def _ramp(x, lo, hi):
    """0-100, linear between lo and hi, clipped."""
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0) * 100.0)


def _isnum(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


# ---------------------------------------------------------------- layer 1: regime (never blocks; sizes and tilts)
REGIME_TILT = {"near": float(os.environ.get("SURGE_REGIME_TILT_NEAR", "1.0")),
               "medium": float(os.environ.get("SURGE_REGIME_TILT_MEDIUM", "0.8")),
               "long": float(os.environ.get("SURGE_REGIME_TILT_LONG", "0.5"))}     # hand-set: the longer the horizon, the less today's regime decides (shrinks the score toward 50)
REGIME_MIN_COVERAGE = float(os.environ.get("SURGE_REGIME_MIN_COVERAGE", "0.5"))


def _regime_coverage(row, W, vix_known: bool) -> tuple[float, list[str]]:
    have, miss = 0.0, []
    for k, w in W.items():
        v = row.get(k)
        ok = _isnum(v) and not (k == "vix" and not vix_known)
        if k == "sector" and not _isnum(row.get("dispersion")):
            ok = False                                   # the sector composite did not exist: regime_frame filled the component with 50
        if ok:
            have += w
        else:
            miss.append(k)
    return have / sum(W.values()), miss


def layer_regime(ctx, sym, i, horizon) -> LayerResult:
    """The market state from the position engine's own regime frame (e2_regime: index trend, breadth, VIX, sector participation, A/D), re-expressed for a horizon.
    Never blocks (passed is always True): the state sets the size multiplier and tilts the score by horizon."""
    import e2_regime as RG
    rg = ctx.panels.regime
    if i < 0 or i >= len(rg):
        return LayerResult("regime", reason="day outside the regime frame", missing=["regime_frame"], passed=True)
    row = rg.iloc[i]
    cov, miss = _regime_coverage(row, RG.W, bool(row.get("vix_known", False)))
    raw = float(row["score"])
    state, mult, mx = RG.label(raw)
    tilt = {h: float(50.0 + REGIME_TILT[h] * (raw - 50.0)) for h in REGIME_TILT}
    detail = {"raw": round(raw, 1), "state": state, "max_positions": mx, "coverage": round(cov, 3), "components_missing": miss,
              "warm": bool(row.get("warm", False)), "tilted": {h: round(v, 1) for h, v in tilt.items()}}
    if cov < REGIME_MIN_COVERAGE or np.isnan(raw):
        return LayerResult("regime", score=None, passed=True, reason=f"regime coverage {cov:.0%} below {REGIME_MIN_COVERAGE:.0%}", missing=["regime_" + m for m in miss],
                           detail=detail, size_mult=mult, horizon_tilt=tilt)
    return LayerResult("regime", score=tilt[horizon], passed=True, reason=f"{state} (raw {raw:.0f})", missing=["regime_" + m for m in miss], detail=detail, size_mult=mult,
                       horizon_tilt=tilt)


# ---------------------------------------------------------------- layer 2: sector rotation
SECTOR_MODE = os.environ.get("SURGE_SECTOR_MODE", "tier")         # tier = the order's +15 / 0 / -15 around 50; rank = continuous 0-100 (both are recorded every time)
SECTOR_TIER_PTS = float(os.environ.get("SURGE_SECTOR_TIER_PTS", "15"))


def layer_sector(ctx, sym, i, horizon) -> LayerResult:
    """Top 3 / middle / bottom 3 of the sectors by 3-month relative strength (e2_sector's equal-weight composites): +15 / 0 / -15 around a neutral 50."""
    sec = ctx.panels.sector_of.get(sym)
    if sec is None:
        return LayerResult("sector", reason="symbol not mapped to a sector", missing=["sector_map"])
    rk = ctx.panels.sector_rank
    if i < 0 or i >= len(rk) or sec not in rk.columns:
        return LayerResult("sector", reason=f"no composite for {sec}", missing=["sector_composite"])
    row = rk.iloc[i]
    n = int(row.notna().sum())
    r = row.get(sec)
    if n < 3 or not _isnum(r):
        return LayerResult("sector", reason="sector rank needs 63 sessions of composite history and 3+ sectors", missing=["sector_rank"], detail={"n_sectors": n})
    k = min(3, n // 3)
    tier = "top" if r <= k else ("bottom" if r > n - k else "mid")
    pts = {"top": SECTOR_TIER_PTS, "mid": 0.0, "bottom": -SECTOR_TIER_PTS}[tier]
    rank_score = 100.0 * (n - r) / (n - 1)
    score = 50.0 + pts if SECTOR_MODE == "tier" else rank_score
    return LayerResult("sector", score=float(score), reason=f"{sec} rank {int(r)}/{n} ({tier})",
                       detail={"sector": sec, "rank": int(r), "n_sectors": n, "tier": tier, "tier_points": pts, "rank_score": round(rank_score, 1), "mode": SECTOR_MODE,
                               "source": "equal_weight_composite"})


# ---------------------------------------------------------------- layer 3: fundamental momentum
# sub-score weights (sum 100); a sub-score without data is left out and the rest renormalised, the layer reports the share present as coverage
F_WEIGHTS = {"rev_yoy": 18, "pat_yoy": 18, "rev_qoq": 8, "pat_qoq": 8, "margin_yoy": 14, "margin_qoq": 6, "rev_accel": 14, "pat_accel": 14}
F_MIN_COVERAGE = float(os.environ.get("SURGE_FUND_MIN_COVERAGE", "0.35"))
F_DECLINE_PENALTY = float(os.environ.get("SURGE_FUND_DECLINE_PENALTY", "20"))
_Q_DAYS, _Y_DAYS = 91, 365


def _find(rows, target, tol):
    """The row whose period_end is nearest `target` within `tol` days, else None (quarters can be missing; we never pair a quarter with the wrong one)."""
    best, bd = None, tol + 1
    for r in rows:
        d = abs((r["period_end"] - target).days)
        if d <= tol and d < bd:
            best, bd = r, d
    return best


def _growth(a, b):
    """Relative change a vs b, bounded to [-1, +2]; a turnaround from a loss reads as strong growth, a base of 0 is not defined."""
    if not (_isnum(a) and _isnum(b)) or abs(b) < 1e-9:
        return None
    return float(np.clip((a - b) / abs(b), -1.0, 2.0))


def _margin(r):
    if _isnum(r.get("opm_pct")):
        return r["opm_pct"]
    if _isnum(r.get("ebitda")) and _isnum(r.get("revenue")) and abs(r["revenue"]) > 1e-9:
        return 100.0 * r["ebitda"] / r["revenue"]
    return None


def _yoy(rows, r, key):
    base = _find(rows, r["period_end"] - timedelta(days=_Y_DAYS), 20)
    return _growth(r.get(key), base.get(key)) if base else None


def fundamental_metrics(rows) -> dict:
    """Growth, margin and acceleration of the newest published quarter vs the quarter before and a year before. `rows` are published quarters, oldest first.
    Acceleration is the second difference of the YoY growth (needs the latest quarter, the two before it and their year-ago bases = 7 quarters of history)."""
    L = rows[-1]
    q1 = _find(rows, L["period_end"] - timedelta(days=_Q_DAYS), 15)
    y1 = _find(rows, L["period_end"] - timedelta(days=_Y_DAYS), 20)
    m = {"rev_qoq": _growth(L.get("revenue"), q1.get("revenue")) if q1 else None,
         "pat_qoq": _growth(L.get("pat"), q1.get("pat")) if q1 else None,
         "rev_yoy": _growth(L.get("revenue"), y1.get("revenue")) if y1 else None,
         "pat_yoy": _growth(L.get("pat"), y1.get("pat")) if y1 else None}
    ml, mq, my = _margin(L), (_margin(q1) if q1 else None), (_margin(y1) if y1 else None)
    m["margin_qoq"] = (ml - mq) if _isnum(ml) and _isnum(mq) else None          # percentage points
    m["margin_yoy"] = (ml - my) if _isnum(ml) and _isnum(my) else None
    r1 = _find(rows, L["period_end"] - timedelta(days=_Q_DAYS), 15)
    r2 = _find(rows, L["period_end"] - timedelta(days=2 * _Q_DAYS), 20)
    for key, nm in (("revenue", "rev_accel"), ("pat", "pat_accel")):
        g0, g1, g2 = _yoy(rows, L, key), (_yoy(rows, r1, key) if r1 else None), (_yoy(rows, r2, key) if r2 else None)
        m[nm] = (g0 - 2.0 * g1 + g2) if None not in (g0, g1, g2) else None
    m["quarters"] = len(rows)
    m["margin"] = ml
    return m


def _fund_scores(m) -> dict:
    return {"rev_yoy": None if m["rev_yoy"] is None else _ramp(m["rev_yoy"], 0.0, 0.30),
            "pat_yoy": None if m["pat_yoy"] is None else _ramp(m["pat_yoy"], -0.10, 0.50),
            "rev_qoq": None if m["rev_qoq"] is None else _ramp(m["rev_qoq"], -0.05, 0.15),
            "pat_qoq": None if m["pat_qoq"] is None else _ramp(m["pat_qoq"], -0.15, 0.30),
            "margin_yoy": None if m["margin_yoy"] is None else _ramp(m["margin_yoy"], -2.0, 3.0),
            "margin_qoq": None if m["margin_qoq"] is None else _ramp(m["margin_qoq"], -1.5, 1.5),
            "rev_accel": None if m["rev_accel"] is None else _ramp(m["rev_accel"], -0.15, 0.15),
            "pat_accel": None if m["pat_accel"] is None else _ramp(m["pat_accel"], -0.30, 0.30)}


def _declining(rows) -> bool:
    """gate2's old veto, kept as a penalty: revenue AND profit down for two quarters running (three falling points)."""
    if len(rows) < 3:
        return False
    r = [x.get("revenue") for x in rows[-3:]]
    p = [x.get("pat") for x in rows[-3:]]
    if not all(_isnum(v) for v in r + p):
        return False
    return r[2] < r[1] < r[0] and p[2] < p[1] < p[0]


def layer_fundamental(ctx, sym, i, horizon) -> LayerResult:
    """Fundamental momentum from quarters that had been filed by day i: growth (QoQ, YoY), margin change and the acceleration of growth. The old gate2 rule
    (revenue and profit both falling two quarters running) is a penalty here, not a veto. Short history leaves the acceleration out, and the coverage says so."""
    a = ctx.fund.get(sym)
    if a is None:
        return LayerResult("fundamental", reason="no quarterly results for the symbol", missing=["fundamentals_quarterly"])
    rows = a.upto(ctx.day(i))
    if len(rows) < 2:
        return LayerResult("fundamental", reason=f"{len(rows)} published quarter(s) as of {ctx.day(i)}", missing=["fundamentals_history"], detail={"quarters": len(rows)})
    m = fundamental_metrics(rows)
    sc = _fund_scores(m)
    have = {k: v for k, v in sc.items() if v is not None}
    cov = sum(F_WEIGHTS[k] for k in have) / sum(F_WEIGHTS.values())
    miss = [k for k in F_WEIGHTS if k not in have]
    detail = {"metrics": {k: (None if v is None else round(float(v), 4)) for k, v in m.items()}, "sub": {k: round(v, 1) for k, v in have.items()},
              "coverage": round(cov, 3), "quarters": m["quarters"], "published_through": str(rows[-1]["period_end"])}
    if cov < F_MIN_COVERAGE:
        return LayerResult("fundamental", reason=f"fundamental coverage {cov:.0%} below {F_MIN_COVERAGE:.0%}", missing=["fund_" + k for k in miss], detail=detail)
    score = sum(F_WEIGHTS[k] * v for k, v in have.items()) / sum(F_WEIGHTS[k] for k in have)
    dec = _declining(rows)
    if dec:
        score = max(0.0, score - F_DECLINE_PENALTY)
    detail["declining_penalty"] = bool(dec)
    return LayerResult("fundamental", score=float(score), reason=("revenue and profit falling two quarters running; " if dec else "") + f"coverage {cov:.0%}",
                       missing=["fund_" + k for k in miss], detail=detail)


# ---------------------------------------------------------------- layer 4: quality gate (the only gate in the funnel)
PROMOTER_DROP_PP = float(os.environ.get("SURGE_PROMOTER_DROP_PP", "2.0"))      # promoter holding down this much over two quarters = a deliberate exit
PLEDGE_MAX_PCT = float(os.environ.get("SURGE_PLEDGE_MAX_PCT", "25.0"))
MIN_TURNOVER_CR = float(os.environ.get("SURGE_MIN_TURNOVER_CR", "5"))          # median 20-day rupee turnover, crores (same floor as the position engine)
SURV_DAYS = int(os.environ.get("SURGE_SURV_DAYS", "7"))
CFO_MIN_VALUES = int(os.environ.get("SURGE_CFO_MIN_VALUES", "4"))               # operating cash flow values needed before the 3-year test means anything


def layer_quality(ctx, sym, i, horizon) -> LayerResult:
    """Pass/fail, with the reason. Fails on: promoter holding falling 2+ points over two quarters, pledge above 25%, an ASM/GSM listing in the last 7 days, turnover below the
    liquidity floor, and (long horizon only) a negative 3-year operating cash flow. A check whose data does not exist passes and is named in `missing` (a data gap, not a
    verdict), so a thin database cannot fail everything and cannot pass silently either."""
    d = ctx.day(i)
    fails, missing, detail = [], [], {}

    sh = ctx.share.get(sym)
    rows = sh.upto(d) if sh is not None else []
    prom = [r["promoter_pct"] for r in rows if _isnum(r.get("promoter_pct"))]
    if len(prom) >= 3:
        drop = prom[-3] - prom[-1]
        detail["promoter_drop_pp"] = round(drop, 2)
        if drop >= PROMOTER_DROP_PP:
            fails.append(f"promoter holding down {drop:.1f} pp over two quarters")
    else:
        missing.append("promoter_history")
    pl = [r["promoter_pledge_pct"] for r in rows if _isnum(r.get("promoter_pledge_pct"))]
    if pl:
        detail["pledge_pct"] = pl[-1]
        if pl[-1] > PLEDGE_MAX_PCT:
            fails.append(f"promoter pledge {pl[-1]:.0f}% above {PLEDGE_MAX_PCT:.0f}%")
    else:
        missing.append("pledge")

    surv = (ctx.data.surveillance.get(sym) if ctx.data is not None else None)
    snap_days = (ctx.data.coverage.get("surveillance", {}) or {}).get("snapshot_days", 0) if ctx.data is not None else 0
    if not snap_days:
        missing.append("surveillance_feed")
    elif surv is not None and len(surv):
        dd = np.datetime64(d, "D")
        k = int(np.searchsorted(surv, dd, side="right")) - 1
        if k >= 0 and int((dd - surv[k]).astype(int)) <= SURV_DAYS:
            fails.append("on the ASM/GSM surveillance list in the last 7 days")

    j = ctx.bi(sym, i)
    b = ctx.bars(sym)
    if b is None or j is None or np.isnan(b.turnover20_cr[j]):
        missing.append("turnover")
    else:
        t = float(b.turnover20_cr[j])
        detail["turnover20_cr"] = round(t, 1)
        if t < MIN_TURNOVER_CR:
            fails.append(f"median turnover {t:.1f} cr below {MIN_TURNOVER_CR:.0f} cr")

    if horizon == "long":
        fa = ctx.fund.get(sym)
        cf = [r["operating_cashflow"] for r in (fa.last_n(d, 12) if fa is not None else []) if _isnum(r.get("operating_cashflow"))]
        if len(cf) >= CFO_MIN_VALUES:
            detail["cfo_sum"] = round(float(sum(cf)), 1)
            detail["cfo_n"] = len(cf)
            if sum(cf) < 0:
                fails.append("negative operating cash flow over the last three years")
        else:
            missing.append("cfo_3y")

    detail["checked"] = {"promoter": "promoter_history" not in missing, "pledge": "pledge" not in missing, "surveillance": "surveillance_feed" not in missing,
                         "turnover": "turnover" not in missing, "cfo_3y": horizon == "long" and "cfo_3y" not in missing}
    if fails:
        return LayerResult("quality", passed=False, reason="; ".join(fails), missing=missing, detail=detail)
    return LayerResult("quality", passed=True, reason="passed" + (f" (not checkable: {', '.join(missing)})" if missing else ""), missing=missing, detail=detail)


# ---------------------------------------------------------------- layer 5: relative strength
RS_W = {"universe": 40, "sector": 30, "high52": 30}       # hand-set; the backtest tests it
RS_MIN_SECTOR_N = int(os.environ.get("SURGE_RS_MIN_SECTOR_N", "4"))


def _cross(ctx, i):
    """Per-day cross-sectional percentiles, computed once per day and kept: within-sector rank of the universe RS percentile, and rank of close / 52-week high."""
    key = ("rs_cross", i)
    if key in ctx.cache:
        return ctx.cache[key]
    import pandas as pd
    P = ctx.panels
    hi = ctx.cache.get("hi252")
    if hi is None:
        hi = P.close.rolling(252, min_periods=120).max()
        ctx.cache["hi252"] = hi
    near = (P.close.iloc[i] / hi.iloc[i]).where(hi.iloc[i] > 0)
    near_pct = near.rank(pct=True) * 100.0
    rs = P.rs_pct.iloc[i]
    sec = pd.Series({s: P.sector_of.get(s) for s in rs.index})
    sec_pct = rs.groupby(sec).rank(pct=True) * 100.0
    sec_n = rs.groupby(sec).transform("count")
    out = (near_pct, sec_pct, sec_n, near)
    ctx.cache[key] = out
    return out


def layer_rs(ctx, sym, i, horizon) -> LayerResult:
    """Relative strength: the symbol's 3/6/12-month return rank in the universe (the position engine's rs_pct), its rank among its own sector's stocks, and how close it
    sits to its 52-week high relative to everyone else. Percentiles, so the score is 'where it stands today', not a return forecast."""
    P = ctx.panels
    if sym not in P.rs_pct.columns or i < 0 or i >= len(P.rs_pct):
        return LayerResult("rs", reason="symbol not in the price panel", missing=["rs_panel"])
    near_pct, sec_pct, sec_n, near = _cross(ctx, i)
    parts, miss = {}, []
    u = P.rs_pct.iloc[i].get(sym)
    if _isnum(u):
        parts["universe"] = float(u)
    else:
        miss.append("rs_universe")
    s = sec_pct.get(sym)
    if _isnum(s) and P.sector_of.get(sym) is not None and sec_n.get(sym, 0) >= RS_MIN_SECTOR_N:
        parts["sector"] = float(s)
    else:
        miss.append("rs_sector")
    h = near_pct.get(sym)
    if _isnum(h):
        parts["high52"] = float(h)
    else:
        miss.append("rs_high52")
    if not parts:
        return LayerResult("rs", reason="no relative-strength input for the symbol on this day", missing=miss)
    w = sum(RS_W[k] for k in parts)
    score = sum(RS_W[k] * v for k, v in parts.items()) / w
    return LayerResult("rs", score=float(score), reason=f"universe {parts.get('universe', float('nan')):.0f}, sector {parts.get('sector', float('nan')):.0f}, 52w {parts.get('high52', float('nan')):.0f}",
                       missing=miss, detail={"parts": {k: round(v, 1) for k, v in parts.items()}, "coverage": round(w / sum(RS_W.values()), 3),
                                              "pct_of_52w_high": None if not _isnum(near.get(sym)) else round(float(near.get(sym)), 4)})


# ---------------------------------------------------------------- layer 6: accumulation / Wyckoff
ACC_W = {"obv": 25, "dryup": 20, "spring": 20, "higher_lows": 20, "delivery": 15}        # hand-set; the delivery weight is refitted per layer on the train half (zero if its sign is unstable)
ACC_DELIV_SIGN = int(os.environ.get("SURGE_ACC_DELIV_SIGN", "1"))                       # +1 = rising delivery counts as accumulation (the order); the study fits the sign
ACC_FLAT_PCT = float(os.environ.get("SURGE_ACC_FLAT_PCT", "0.10"))                      # "price flat": |move| over the window within 10%
ACC_WIN = int(os.environ.get("SURGE_ACC_WIN", "60"))
ACC_MIN_BARS = int(os.environ.get("SURGE_ACC_MIN_BARS", "130"))


def _obv_flat(b, j):
    """OBV drift over the window as a share of the window's volume (-1..1), and whether price was flat over it."""
    a = j - ACC_WIN
    vol = float(b.v[a + 1:j + 1].sum())
    if vol <= 0:
        return None, False
    drift = float(b.obv[j] - b.obv[a]) / vol
    ret = float(b.c[j] / b.c[a] - 1.0) if b.c[a] > 0 else np.nan
    return drift, bool(abs(ret) <= ACC_FLAT_PCT)


def _dryup(b, j):
    """Volume of the last 10 sessions against the 50 before them, only meaningful inside a base (40-bar range within 25% of its mean)."""
    recent = float(b.v[j - 9:j + 1].mean())
    prior = float(b.v[j - 59:j - 9].mean())
    if prior <= 0:
        return None
    ratio = recent / prior
    lo, hi = float(b.l[j - 39:j + 1].min()), float(b.h[j - 39:j + 1].max())
    mean = float(b.c[j - 39:j + 1].mean())
    in_base = mean > 0 and (hi - lo) / mean <= 0.25
    return ratio, in_base


def _spring(b, j, look=30, support_win=60, recover=3):
    """Undercut and recovery: a low below the lowest low of the prior 60 bars, with a close back above that old low within 3 bars, still above it today.
    Returns the age in bars of the most recent such spring, or None."""
    best = None
    for k in range(j - look, j + 1):
        sup = float(b.l[k - support_win:k].min())
        if b.l[k] < sup:
            back = next((m for m in range(k, min(k + recover, j) + 1) if b.c[m] > sup), None)
            if back is not None and b.c[j] > sup:
                best = j - k
    return best


def _higher_lows(b, j):
    """Share of the last three confirmed swing lows (k=5, last 120 bars) that step up. None when fewer than two pivots exist."""
    piv = b.pivots_before("low", 5, j, lo=max(0, j - 120))
    if len(piv) < 2:
        return None
    lows = b.l[piv[-3:]]
    steps = np.diff(lows)
    return float((steps > 0).mean())


def layer_accumulation(ctx, sym, i, horizon) -> LayerResult:
    """Wyckoff-style accumulation: OBV rising while price is flat, volume drying up inside a base, a spring (undercut of support that recovers), higher swing lows, and
    delivery % rising while price is flat. Each part is 0-100; a part without data is left out and the coverage says so. The delivery part carries the sign the study fits."""
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    if b is None or j is None or j < ACC_MIN_BARS:
        return LayerResult("accumulation", reason="not enough price history", missing=["history"])
    parts, miss = {}, []
    drift, flat = _obv_flat(b, j)
    if drift is None:
        miss.append("acc_obv")
    else:
        s = _ramp(drift, 0.0, 0.25)
        parts["obv"] = s if flat else 0.5 * s
    d = _dryup(b, j)
    if d is None:
        miss.append("acc_dryup")
    else:
        ratio, in_base = d
        s = _ramp(1.0 - ratio, 0.0, 0.5)
        parts["dryup"] = s if in_base else 0.5 * s
    age = _spring(b, j)
    parts["spring"] = 0.0 if age is None else float(100.0 * (1.0 - age / 30.0))
    hl = _higher_lows(b, j)
    if hl is None:
        miss.append("acc_higher_lows")
    else:
        parts["higher_lows"] = 100.0 * hl
    dv = ctx.deliv(sym)
    if dv is not None and not np.isnan(dv[max(0, j - 59):j + 1]).all():
        rec, pri = dv[j - 19:j + 1], dv[j - 59:j - 19]
        if np.isnan(rec).sum() <= 10 and np.isnan(pri).sum() <= 20 and not np.isnan(rec).all() and not np.isnan(pri).all():
            delta = float(np.nanmean(rec) - np.nanmean(pri))
            s = _ramp(delta, 0.0, 8.0)
            s = s if flat else 0.5 * s
            parts["delivery"] = s if ACC_DELIV_SIGN >= 0 else 100.0 - s
            ddelta = round(delta, 2)
        else:
            miss.append("acc_delivery")
    else:
        miss.append("acc_delivery")
    w = {k: ACC_W[k] for k in parts if ACC_W[k] > 0}
    if not w:
        return LayerResult("accumulation", reason="no accumulation input", missing=miss)
    cov = sum(w.values()) / sum(ACC_W.values())
    score = sum(w[k] * parts[k] for k in w) / sum(w.values())
    return LayerResult("accumulation", score=float(score), reason=f"obv drift {drift if drift is None else round(drift, 3)}, price {'flat' if flat else 'moving'}, coverage {cov:.0%}", missing=miss,
                       detail={"parts": {k: round(v, 1) for k, v in parts.items()}, "coverage": round(cov, 3), "price_flat": flat, "obv_drift": None if drift is None else round(drift, 4),
                               "volume_ratio": None if d is None else round(d[0], 3), "spring_age": age, "higher_lows": hl, "delivery_sign": ACC_DELIV_SIGN})

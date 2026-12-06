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

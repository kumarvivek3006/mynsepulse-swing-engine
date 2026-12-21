"""
fundamentals_pit.py — R-119 item 2: VALUE / QUALITY / GROWTH FACTORS FROM POINT-IN-TIME FILINGS (owner's order of 22 Dec 2026), wired into conviction as the Layer 3 replacement behind SURGE_V3_FUNDPIT (own-only, default off).

Source: `results_fin` (results_fin.py: one wide row per filing with its SEBI FILING DATE). A figure is visible on report day d only if its filing_date <= d (no lag guess), the consolidated filing of a quarter is preferred, the
earliest filing of it wins (a restated figure filed later is invisible until its own filing date).
FACTORS (all computed from what was filed; none is filled):
  growth   rev_yoy, pat_yoy (sign-aware: (now - then) / |then|), rev_accel and pat_accel (this quarter's YoY minus the previous quarter's YoY)
  quality  roe (TTM profit / equity), roce (TTM EBIT / (equity + borrowings)), op_margin ((PBT + finance cost - other income) / revenue), de (borrowings / equity, lower is better), accruals ((TTM profit - cash flow
           from operations of the latest half-year / annual filing, annualised) / total assets, lower is better; only when a cash flow was filed)
  value    pe (price / TTM EPS, positive only), pb (market cap / equity), ev_ebitda ((market cap + borrowings - cash) / TTM EBITDA); market cap = price x implied shares (latest quarter profit / basic EPS)
SCORING: each factor becomes a 0-100 percentile among the symbols that have it on that day (value and 'lower is better' factors inverted); a pillar is the mean of its available factor percentiles; the layer is the horizon-weighted
blend of the pillars it has (PILLAR_W, hand-set candidates: near growth-led, long quality / value-led). Fewer than MIN_FACTORS factors -> no score (missing, as the existing layer). Research data: `FinPanel.from_rows / from_csv / from_db`.
"""
from __future__ import annotations

import bisect
import os
from datetime import date, timedelta

import numpy as np

import surge_core as S

MIN_FACTORS = int(os.environ.get("SURGE_FUNDPIT_MIN_FACTORS", "3"))
PILLAR_W = {"near": {"growth": 0.5, "quality": 0.3, "value": 0.2}, "medium": {"growth": 0.4, "quality": 0.3, "value": 0.3}, "long": {"growth": 0.3, "quality": 0.4, "value": 0.3}}
INVERT = {"de", "accruals", "pe", "pb", "ev_ebitda"}
PILLARS = {"growth": ("rev_yoy", "pat_yoy", "rev_accel", "pat_accel"), "quality": ("roe", "roce", "op_margin", "de", "accruals"), "value": ("pe", "pb", "ev_ebitda")}
ROW_FIELDS = ("revenue", "other_income", "finance_cost", "depreciation", "pbt", "pat", "pat_owners", "eps_basic", "equity", "total_assets", "borrowings", "cash", "cfo", "cf_days")


class FinPanel:
    """symbol -> list of quarter rows sorted by period_to, each with filing_date; asof() applies the point-in-time rule."""

    def __init__(self, by_symbol: dict):
        self.by = by_symbol
        self._fd = {s: [r["filing_date"] for r in v] for s, v in by_symbol.items()}

    @classmethod
    def from_rows(cls, rows):
        """rows: dicts with symbol, period_to, filing_date, consolidated, seq_number (optional) and the money columns. One row per (symbol, period_to): consolidated first, then the earliest filing."""
        best = {}
        for r in rows:
            if r.get("filing_date") is None or r.get("period_to") is None:
                continue
            k = (r["symbol"], r["period_to"])
            cur = best.get(k)
            if cur is None or (bool(r.get("consolidated")), -r["filing_date"].toordinal()) > (bool(cur.get("consolidated")), -cur["filing_date"].toordinal()):
                best[k] = r
        by: dict = {}
        for (s, _pt), r in best.items():
            by.setdefault(s, []).append(r)
        for s in by:
            by[s].sort(key=lambda r: r["period_to"])
        return cls(by)

    @classmethod
    def from_db(cls, conn):
        cols = ("symbol", "period_to", "filing_date", "consolidated", "seq_number") + ROW_FIELDS
        with conn.cursor() as cur:
            cur.execute(f"select {', '.join(cols)} from results_fin where filing_date is not null")
            return cls.from_rows([dict(zip(cols, t)) for t in cur.fetchall()])

    @classmethod
    def from_csv(cls, path):
        import pandas as pd
        df = pd.read_csv(path, parse_dates=["period_to", "filing_date"])
        rows = []
        for r in df.to_dict("records"):
            for k in ("period_to", "filing_date"):
                r[k] = r[k].date() if hasattr(r[k], "date") and r[k] == r[k] else None
            rows.append({k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()})
        return cls.from_rows(rows)

    def asof(self, sym: str, d: date) -> list:
        rows = self.by.get(sym)
        if not rows:
            return []
        # rows are ordered by period_to; a later quarter can be filed before an earlier restated one only in odd cases, so filter by filing date rather than slicing
        return [r for r in rows if r["filing_date"] <= d]


def _g(a, b):
    if a is None or b is None:
        return None
    return (a - b) / abs(b) if b not in (0, 0.0) else None


def _num(r, k):
    v = r.get(k) if r else None
    return None if v is None or v != v else float(v)


def _quarter_back(rows: list, ref: date, days: int):
    """the row whose period_to is `days` (+-20) before ref"""
    for r in reversed(rows):
        if abs((ref - r["period_to"]).days - days) <= 20:
            return r
    return None


def raw_factors(rows: list, price: float | None) -> dict:
    """The factors for one symbol from the rows visible on the report day (sorted by period_to); None where the filings do not support one."""
    out = {k: None for p in PILLARS.values() for k in p}
    if not rows:
        return out
    q0 = rows[-1]
    pt = q0["period_to"]
    q1, q4, q5 = _quarter_back(rows, pt, 91), _quarter_back(rows, pt, 365), _quarter_back(rows, pt, 456)
    out["rev_yoy"] = _g(_num(q0, "revenue"), _num(q4, "revenue"))
    out["pat_yoy"] = _g(_num(q0, "pat"), _num(q4, "pat"))
    y1 = (_g(_num(q1, "revenue"), _num(q5, "revenue")), _g(_num(q1, "pat"), _num(q5, "pat"))) if q1 and q5 else (None, None)
    out["rev_accel"] = None if out["rev_yoy"] is None or y1[0] is None else out["rev_yoy"] - y1[0]
    out["pat_accel"] = None if out["pat_yoy"] is None or y1[1] is None else out["pat_yoy"] - y1[1]
    last4 = [r for r in rows if 0 <= (pt - r["period_to"]).days <= 280][-4:]
    full4 = len(last4) == 4 and all(75 <= (last4[i + 1]["period_to"] - last4[i]["period_to"]).days <= 110 for i in range(3))
    ttm = lambda k: (sum(_num(r, k) for r in last4) if full4 and all(_num(r, k) is not None for r in last4) else None)   # noqa: E731
    bs = next((r for r in reversed(rows) if _num(r, "equity") is not None and (pt - r["period_to"]).days <= 200), None)
    eq = _num(bs, "equity")
    debt = _num(bs, "borrowings") if bs else None
    pat_t = ttm("pat_owners") if ttm("pat_owners") is not None else ttm("pat")
    rev0 = _num(q0, "revenue")
    if None not in (_num(q0, "pbt"), _num(q0, "finance_cost"), rev0) and rev0 > 0:
        out["op_margin"] = (_num(q0, "pbt") + _num(q0, "finance_cost") - (_num(q0, "other_income") or 0.0)) / rev0
    if pat_t is not None and eq and eq > 0:
        out["roe"] = pat_t / eq
    pbt_t, fin_t = ttm("pbt"), ttm("finance_cost")
    if pbt_t is not None and fin_t is not None and eq is not None and (eq + (debt or 0.0)) > 0:
        out["roce"] = (pbt_t + fin_t) / (eq + (debt or 0.0))
    if eq and eq > 0 and debt is not None:
        out["de"] = debt / eq
    cf = next((r for r in reversed(rows) if _num(r, "cfo") is not None and (pt - r["period_to"]).days <= 380), None)
    if cf and pat_t is not None and _num(bs, "total_assets"):
        ann = 365.0 / float(cf.get("cf_days") or 365)
        out["accruals"] = (pat_t - _num(cf, "cfo") * ann) / _num(bs, "total_assets")
    eps_t = ttm("eps_basic")
    pat_q, eps_q = (_num(q0, "pat_owners") if _num(q0, "pat_owners") is not None else _num(q0, "pat")), _num(q0, "eps_basic")
    if price and eps_t and eps_t > 0:
        out["pe"] = price / eps_t
    if price and pat_q and eps_q and eps_q > 0 and pat_q > 0:
        mcap = price * (pat_q / eps_q)
        if eq and eq > 0:
            out["pb"] = mcap / eq
        ebitda = None
        if None not in (pbt_t, fin_t, ttm("depreciation")):
            ebitda = pbt_t + fin_t + ttm("depreciation") - (ttm("other_income") or 0.0)
        if ebitda and ebitda > 0 and debt is not None:
            out["ev_ebitda"] = (mcap + debt - (_num(bs, "cash") or 0.0)) / ebitda
    return out


def _percentiles(vals: dict) -> dict:
    keys = list(vals)
    a = np.array([vals[k] for k in keys], float)
    order = a.argsort(kind="stable")
    ranks = np.empty(len(a))
    ranks[order] = np.arange(len(a))
    pct = 100.0 * ranks / max(len(a) - 1, 1)
    return dict(zip(keys, pct))


def cross_section(ctx, i: int) -> dict:
    """symbol -> {'factors': raw, 'pct': per-factor percentile (0-100, 'higher is better' after inversion), 'pillars': {...}} for the report day i; memoised in ctx.cache."""
    key = ("fundpit", i)
    if key in ctx.cache:
        return ctx.cache[key]
    d = ctx.day(i)
    panel = getattr(ctx, "fin", None)
    raw = {}
    if panel is not None:
        for sym in panel.by:
            rows = panel.asof(sym, d)
            if not rows:
                continue
            b = ctx.bars(sym)
            j = ctx.bi(sym, i) if b is not None else None
            price = float(b.c[j]) if (b is not None and j is not None) else None
            raw[sym] = raw_factors(rows, price)
    pct = {s: {} for s in raw}
    for f in {k for p in PILLARS.values() for k in p}:
        vals = {s: v[f] for s, v in raw.items() if v.get(f) is not None and np.isfinite(v[f])}
        if f in ("pe", "pb", "ev_ebitda"):
            vals = {s: v for s, v in vals.items() if v > 0}
        if len(vals) < 10:
            continue
        for s, p in _percentiles(vals).items():
            pct[s][f] = 100.0 - p if f in INVERT else p
    out = {}
    for s in raw:
        pil = {}
        for name, fs in PILLARS.items():
            got = [pct[s][f] for f in fs if f in pct[s]]
            if got:
                pil[name] = float(np.mean(got))
        out[s] = {"factors": raw[s], "pct": pct[s], "pillars": pil}
    ctx.cache[key] = out
    return out


def layer_fundamental_pit(ctx, sym: str, i, horizon: str) -> S.LayerResult:
    if getattr(ctx, "fin", None) is None:
        return S.LayerResult("fundamental", reason="no point-in-time financials loaded", missing=["fin_panel"])
    cs = cross_section(ctx, i).get(sym)
    if cs is None:
        return S.LayerResult("fundamental", reason="no filing visible on this day", missing=["fin_rows"])
    n_f = len(cs["pct"])
    if n_f < MIN_FACTORS or not cs["pillars"]:
        return S.LayerResult("fundamental", reason=f"{n_f} factors available (< {MIN_FACTORS})", missing=["fin_factors"], detail={"pct": {k: round(v, 1) for k, v in cs["pct"].items()}})
    w = PILLAR_W[horizon]
    num = sum(w[p] * v for p, v in cs["pillars"].items())
    den = sum(w[p] for p in cs["pillars"])
    detail = {"pillars": {k: round(v, 1) for k, v in cs["pillars"].items()}, "pct": {k: round(v, 1) for k, v in cs["pct"].items()}, "factors": {k: (None if v is None else round(float(v), 4)) for k, v in cs["factors"].items()}}
    return S.LayerResult("fundamental", score=float(num / den), reason=f"PIT {n_f} factors: " + ", ".join(f"{k} {v:.0f}" for k, v in cs["pillars"].items()), detail=detail,
                         missing=[f"fin_{p}" for p in PILLARS if p not in cs["pillars"]])

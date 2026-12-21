"""
surge_core.py — SURGE OPPORTUNITIES: funnel skeleton (owner's order of 6 Dec 2026). Additive: nothing here is imported by the position engine, the swing shadow
or the live scan, and nothing publishes to the existing whitelist. Output goes to its own stream (to be added: table surge_signals, /jobs/surge-scan).

One funnel, 14 sequential layers, pattern detection LAST. A layer is either a GATE (pass / fail, with a reason) or a SCORER (0-100). A layer that cannot be computed
(data gap) returns score None and names what is missing: it is NEVER filled with a neutral value silently. The conviction score is renormalised over the layers
that did score and reports `coverage` (share of the horizon's weight actually present), so a thin row cannot look as strong as a complete one.

This file holds only the contract: layer order, the horizon weight table (verbatim from the order), the layer result type, the as-of rule for slow data, the
conviction composite and the tiers. Layers 1-9 live in surge_layers_a.py, layers 10-14 in surge_layers_b.py (not written yet).
"""
from __future__ import annotations

import os
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

LOG_PREFIX = "SURGE|"
HORIZONS = ("near", "medium", "long")
HORIZON_SPAN = {"near": "2-8 weeks", "medium": "3-12 months", "long": "1-3 years"}

LAYERS = ["regime", "sector", "fundamental", "quality", "rs", "accumulation", "smart_money", "stage", "technical", "price_action", "entry_refinement",
          "entry_timing", "risk_trail", "conviction"]
GATES = {"quality"}                      # layer 4 is a gate; layer 1 never blocks (it sizes and tilts); layers 12-13 produce the trade plan, 14 the score

# Horizon weights, verbatim from the order of 6 Dec (each column sums to 100; quality is a gate and carries none).
WEIGHTS: dict[str, dict[str, float]] = {
    "regime":           {"near": 20, "medium": 12, "long": 8},
    "sector":           {"near": 20, "medium": 15, "long": 8},
    "fundamental":      {"near": 5,  "medium": 25, "long": 35},
    "rs":               {"near": 15, "medium": 12, "long": 10},
    "accumulation":     {"near": 10, "medium": 12, "long": 15},
    "smart_money":      {"near": 10, "medium": 8,  "long": 7},
    "stage":            {"near": 5,  "medium": 5,  "long": 5},
    "technical":        {"near": 8,  "medium": 5,  "long": 5},
    "price_action":     {"near": 5,  "medium": 4,  "long": 4},
    "entry_refinement": {"near": 2,  "medium": 2,  "long": 3},
}
# R-119 (22 Dec 2026): OPTIONAL layers. They exist in a run only when their own switch registers them (SURGE_V3_PATTERNS / SURGE_V3_VOLFEAT = on); a row for which an optional layer has no score is NOT penalised (the layer is
# absent from that row's weight sum). Candidate weights, hand-set, to be tested (shadow first); with the switches off nothing here is read and conviction is byte-identical.
OPT_LAYERS = ("pattern", "volfeat")
OPT_WEIGHTS: dict[str, dict[str, float]] = {"pattern": {"near": 6, "medium": 5, "long": 4}, "volfeat": {"near": 5, "medium": 4, "long": 4}}
MIN_COVERAGE = float(os.environ.get("SURGE_MIN_COVERAGE", "0.6"))     # a row below this share of the weight is not surfaced; it is logged with what is missing

# Tiers by percentile of conviction within the scan's candidates: A top 10% (full size), B 10-30% (half), C 30-50% (watchlist), below 50%: not surfaced.
TIER_CUTS = (("A", 0.10, 1.0), ("B", 0.30, 0.5), ("C", 0.50, 0.0))

# Filing lag for slow data: a quarter's numbers are usable only after the filing deadline (SEBI: 45 days after a quarter end, 60 after the March quarter,
# which also carries the year). fundamentals_quarterly and shareholding hold period_end only, so this lag is the as-of rule until real announcement dates exist.
FILING_LAG_DAYS = int(os.environ.get("SURGE_FILING_LAG_DAYS", "45"))
FILING_LAG_Q4_DAYS = int(os.environ.get("SURGE_FILING_LAG_Q4_DAYS", "60"))


@dataclass
class LayerResult:
    layer: str
    score: float | None = None            # 0-100 for a scorer; None = could not be computed
    passed: bool | None = None            # gates only
    reason: str = ""                      # why a gate failed, or what a scorer could not use
    missing: list[str] = field(default_factory=list)       # data this layer needed and did not have (the data-gap flag)
    detail: dict = field(default_factory=dict)             # sub-scores, for the report and for the backtest to learn from
    size_mult: float | None = None        # regime only
    horizon_tilt: dict | None = None      # regime only: multiplier per horizon applied to that horizon's regime score


def available_from(period_end: date) -> date:
    """First date a quarter's figures may be used (as-of rule; conservative)."""
    lag = FILING_LAG_Q4_DAYS if period_end.month == 3 else FILING_LAG_DAYS
    return period_end + timedelta(days=lag)


class AsOf:
    """Slow, period-stamped data (fundamentals, shareholding). value(d) returns the latest row whose figures were publishable on d, or None. Nothing past d."""

    def __init__(self, rows: list[tuple[date, dict]]):
        rows = sorted(rows, key=lambda r: r[0])
        self.period_end = [r[0] for r in rows]
        self.avail = [available_from(r[0]) for r in rows]
        self.rows = [r[1] for r in rows]

    def upto(self, d: date) -> list[dict]:
        k = bisect_right(self.avail, d)                       # avail is increasing because period_end is
        return self.rows[:k]

    def latest(self, d: date) -> dict | None:
        r = self.upto(d)
        return r[-1] if r else None

    def last_n(self, d: date, n: int) -> list[dict]:
        return self.upto(d)[-n:]


def conviction(results: dict[str, LayerResult], horizon: str, mode: str = "additive", zero_weight: frozenset = frozenset()) -> tuple[float | None, float, list[str]]:
    """(score 0-100 or None, coverage 0-1, missing layers). additive = weighted mean over the layers that scored (the order's weight table);
    geometric = weighted geometric mean (the order says 'multiplicative'; both are computed in the backtest and the data decides). Gates carry no weight.
    `zero_weight` = layers carried at weight 0 for this call (a non-discriminating layer, owner 12 Dec): still computed and logged by the caller, they neither lift the score nor count in coverage. Empty = unchanged."""
    wsum = sum(w[horizon] for n, w in WEIGHTS.items() if n not in zero_weight)
    have, missing = [], []
    for name, w in OPT_WEIGHTS.items():                       # optional layers: counted only when present AND scored
        r = results.get(name)
        if r is not None and r.score is not None and name not in zero_weight:
            wsum += w[horizon]
            have.append((w[horizon], float(np.clip(r.score, 0.0, 100.0))))
    for name, w in WEIGHTS.items():
        if name in zero_weight:
            continue
        r = results.get(name)
        if r is None or r.score is None:
            missing.append(name)
        else:
            have.append((w[horizon], float(np.clip(r.score, 0.0, 100.0))))
    if not have:
        return None, 0.0, missing
    wh = sum(w for w, _ in have)
    cov = wh / wsum
    if mode == "geometric":
        s = float(np.exp(sum(w * np.log(max(sc, 1.0)) for w, sc in have) / wh))
    else:
        s = float(sum(w * sc for w, sc in have) / wh)
    return s, cov, missing


def assign_tiers(scores: dict[str, float]) -> dict[str, tuple[str | None, float]]:
    """symbol -> (tier, size multiple). Percentile rank within the scan's candidates: top 10% A, next 20% B, next 20% C, the rest not surfaced (None)."""
    if not scores:
        return {}
    order = sorted(scores, key=lambda s: -scores[s])
    n = len(order)
    out: dict[str, tuple[str | None, float]] = {}
    for rank, sym in enumerate(order):
        frac = (rank + 1) / n
        tier = next(((t, m) for t, cut, m in TIER_CUTS if frac <= cut + 1e-12), (None, 0.0))
        out[sym] = tier
    return out


def run_funnel(layer_fns: dict[str, callable], ctx, sym: str, i, horizon: str) -> tuple[dict[str, LayerResult], str | None]:
    """Layers in order. A failed gate stops the funnel for that symbol and says why; a layer without an implementation is a data-gap flag, not a skip."""
    res: dict[str, LayerResult] = {}
    for name in LAYERS:
        fn = layer_fns.get(name)
        if fn is None:
            res[name] = LayerResult(name, reason="not implemented", missing=["layer_not_built"])
            continue
        r = fn(ctx, sym, i, horizon)
        res[name] = r
        if name in GATES and r.passed is False:
            return res, f"{name}: {r.reason}"
    for name in OPT_LAYERS:                                   # optional layers (R-119): only those registered in layer_fns, after the gate has passed
        fn = layer_fns.get(name)
        if fn is not None:
            res[name] = fn(ctx, sym, i, horizon)
    return res, None

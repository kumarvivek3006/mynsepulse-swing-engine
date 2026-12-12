"""
surge_coverage.py — coverage as "do we have data to act" (owner's ruling of 12 Dec 2026, 12:09 IST). A D1 addition: shadow only (logs; the live gate in surge_report is unchanged).

WHICH LAYERS COUNT. The nine live layers are regime, sector, fundamental, QUALITY (a gate: it carries no weight and no score), rs, accumulation, smart_money, stage, technical. Coverage is over the EIGHT weighted
ones (weights 93 / 94 / 93 on near / medium / long). Layers 10 and 11 do NOT count, numerator or denominator, whatever their score: they add no data the nine do not have.

THE DISCRIMINATION CHECK. For each counted layer, the std of its score over the scan's SURFACED rows (0-100 scale). Std < STD_MIN (5.0) = the layer does not count toward coverage, whatever its mean: a near-constant
score is a check that always passes, not data (the Quality_conf = 0.5 pathology of D2). A layer that does not count leaves BOTH the numerator and the denominator (it is as if it were not part of the stack that day).
  Exemption (flagged for the owner): a MARKET-WIDE layer (regime) has one value for every stock in a scan, so its cross-sectional std is 0 by construction and the rule would remove it every day. The default
  exempts it (SURGE_COVERAGE_STD_EXEMPT="regime"); set it empty for the literal rule. Its std is logged either way.

THE MULTIPLIER (replaces the thin_coverage elimination, per the no-elimination principle): coverage < 0.4 -> 0.25, 0.4-0.6 -> 0.5, >= 0.6 -> 1.0. Logged per row as `coverage_mult`. Never blocks.
"""
from __future__ import annotations

import os

import numpy as np

import surge_core as S
from surge_layers_a import REGIME_TILT

STD_MIN = float(os.environ.get("SURGE_COVERAGE_STD_MIN", "5.0"))
EXEMPT = tuple(x for x in os.environ.get("SURGE_COVERAGE_STD_EXEMPT", "regime").replace(" ", "").split(",") if x)
PHASE1_LAYERS = ("price_action", "entry_refinement")
MULT_BANDS = ((0.4, 0.25), (0.6, 0.5))                       # coverage under the first = 0.25, under the second = 0.5, else 1.0


def counted_layers() -> list[str]:
    """The weighted live layers: every weighted layer except Layers 10 and 11."""
    return [n for n in S.WEIGHTS if n not in PHASE1_LAYERS]


def layer_stats(results: list[dict], horizon: str | None = None, layers: list[str] | None = None) -> dict:
    """{layer: {n, mean, std, discriminating}} over a list of per-row {layer: LayerResult-or-score} dicts (the surfaced rows). A layer with fewer than 2 scores has std None and is NOT
    marked non-discriminating (no evidence either way); an exempt (market-wide) layer is always marked discriminating, with its real std still shown."""
    out = {}
    for name in (layers or list(S.WEIGHTS)):
        vals = []
        for r in results:
            x = r.get(name)
            x = getattr(x, "score", x)
            if isinstance(x, dict):
                x = x.get("score")
            if x is not None:
                vals.append(float(x))
        if len(vals) < 2:
            out[name] = {"n": len(vals), "mean": None if not vals else round(float(np.mean(vals)), 2), "std": None, "discriminating": True}
            continue
        sd = float(np.std(vals))
        out[name] = {"n": len(vals), "mean": round(float(np.mean(vals)), 2), "std": round(sd, 2), "discriminating": bool(name in EXEMPT or sd >= STD_MIN)}
    return out


def non_discriminating(stats: dict, layers: list[str] | None = None) -> set[str]:
    return {n for n in (layers or counted_layers()) if n in stats and stats[n]["discriminating"] is False}


def coverage_v2(res: dict, horizon: str, excluded: set[str] | frozenset = frozenset()) -> tuple[float | None, list[str]]:
    """(coverage over the counted layers minus `excluded`, the counted layers that did not score). Layers 10 / 11 never count."""
    layers = [n for n in counted_layers() if n not in excluded]
    den = sum(S.WEIGHTS[n][horizon] for n in layers)
    if den <= 0:
        return None, []
    have, missing = 0.0, []
    for n in layers:
        r = res.get(n)
        sc = getattr(r, "score", r) if r is not None else None
        if sc is None:
            missing.append(n)
        else:
            have += S.WEIGHTS[n][horizon]
    return have / den, missing


def coverage_mult(cov: float | None) -> float | None:
    """0.25 under 0.4, 0.5 from 0.4 to under 0.6, 1.0 from 0.6. None when coverage is unknown."""
    if cov is None:
        return None
    for cut, m in MULT_BANDS:
        if cov < cut:
            return m
    return 1.0


def describe(res: dict, horizon: str, excluded: set[str] | frozenset = frozenset()) -> dict:
    """The per-row log fields: coverage_v2, coverage_mult, the layers excluded as non-discriminating, the counted layers that did not score."""
    cov, missing = coverage_v2(res, horizon, excluded)
    return {"coverage_v2": None if cov is None else round(100.0 * cov, 1), "coverage_mult": coverage_mult(cov), "cov_excluded": sorted(excluded), "cov_missing": missing}


REGIME_TS_DAYS = int(os.environ.get("SURGE_REGIME_TS_DAYS", "250"))
REGIME_TS_MIN_DAYS = int(os.environ.get("SURGE_REGIME_TS_MIN_DAYS", "60"))


def regime_series(rg, i: int, horizon: str, days: int | None = None) -> dict:
    """The regime layer's variance over TIME (owner, 12 Dec 13:10 IST): std of its score over the last `days` (250) scan days ending at day i, on the 0-100 scale. The score conviction uses is the
    HORIZON-TILTED one (50 + tilt x (raw - 50); tilt near 1.0, medium 0.8, long 0.5), so the rule is read on that, with the raw std reported beside it. std < 5 = non-discriminating over time = zero-weighted in
    conviction (still logged). Fewer than REGIME_TS_MIN_DAYS days of history = no verdict (not flagged). `rg` = the regime frame (panels.regime, a 'score' column per day)."""
    days = REGIME_TS_DAYS if days is None else days
    lo = max(0, i - days + 1)
    raw = np.asarray(rg["score"].iloc[lo:i + 1], dtype=float)
    raw = raw[np.isfinite(raw)]
    if len(raw) < REGIME_TS_MIN_DAYS:
        return {"n": int(len(raw)), "raw_std": None, "std": None, "non_discriminating": False, "verdict": "insufficient_history"}
    til = 50.0 + REGIME_TILT[horizon] * (raw - 50.0)
    sd = float(np.std(til))
    return {"n": int(len(raw)), "raw_std": round(float(np.std(raw)), 2), "std": round(sd, 2), "mean": round(float(np.mean(til)), 2), "non_discriminating": bool(sd < STD_MIN),
            "verdict": "non-discriminating over time: zero-weighted in conviction, still logged" if sd < STD_MIN else "discriminates over time"}

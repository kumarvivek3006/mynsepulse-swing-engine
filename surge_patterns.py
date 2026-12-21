"""
surge_patterns.py — R-119 item 1 and 3 (owner's order of 22 Dec 2026 00:17 IST): THE CHART-PATTERN LIBRARY AND THE VOLUME / STRUCTURE FEATURES, WIRED INTO CONVICTION AS OPTIONAL LAYERS.

Until now the swing funnel imported none of the 20 detectors in `e2_det_bases.py` / `e2_det_momentum.py` (they belong to the position engine), and the item-j features (up/down volume, closing strength, volume point of
control, VCP, delivery value z, multi-timeframe agreement) were diagnostics. This module scores both per row so the designed sequence (context -> pattern -> volume -> entry) can be tested as one stack.

  layer_pattern(ctx, sym, i, horizon)   0-100: the best detector confirmation inside the last PAT_LOOK sessions, quality x freshness x extension x volume signature, +3 per additional distinct detector (cap +10).
                                        None (no penalty: the layer is optional) when no detector is confirmed. detail: every confirmed detector with base length, depth, pivot distance, dry-up, breakout volume.
  layer_volfeat(ctx, sym, i, horizon)   0-100: the mean of the available feature scores (each mapped by a fixed, hand-set transform); None when fewer than 3 are available.

SWITCHES (own variable only, NEVER follows SURGE_V3_PHASE1; default off): SURGE_V3_PATTERNS / SURGE_V3_VOLFEAT = off | shadow | on.
  off     nothing here runs, conviction and every row are byte-identical.
  shadow  the layer is computed beside the live conviction; the row gains `v3_opt_shadow` (the layer scores, the details, the conviction with and without); no live field changes.
  on      the layer is registered in the funnel and carries its candidate weight (surge_core.OPT_WEIGHTS: pattern 6 / 5 / 4, volfeat 5 / 4 / 4 for near / medium / long). Research use; NOT to be set live without the owner's order.
Weights, transforms and the freshness / extension factors are hand-set candidates, not calibrated; the replay measures them.
"""
from __future__ import annotations

import numpy as np

import surge_core as S

PAT_LOOK = 5                                                    # a detector confirmed on any of the last 5 sessions counts
FRESH_STEP = 0.12                                               # freshness: 1.0 on the report day, minus 0.12 per session since the confirmation
EXT_FREE_PCT, EXT_SPAN_PCT, EXT_FLOOR = 3.0, 15.0, 0.4          # a close more than 3% over the pivot is extended: factor falls to 0.4 at 18% over
EXTRA_BONUS, EXTRA_CAP = 3.0, 10.0
BASE_LEN_KEYS = ("base_len", "cup_len", "span", "flag_len", "sep", "bars_to_apex")
DEPTH_KEYS = ("depth_pct", "cup_depth", "handle_depth", "pole_gain", "undercut_pct")

_CACHE_KEY = "r119_pat"


def _meta_num(meta: dict, keys) -> dict:
    return {k: (round(float(meta[k]), 2) if isinstance(meta[k], (int, float, np.floating, np.integer)) else None) for k in keys if k in meta}


def _candidates(b, j: int) -> list:
    import e2_detectors as D
    from e2_det_common import WARMUP
    lo = max(WARMUP, j - PAT_LOOK + 1)
    if j < WARMUP:
        return []
    cands, _errs = D.detect_all(b, lo, j + 1)
    return cands


def pattern_detail(b, j: int) -> dict | None:
    """Every detector confirmed in the last PAT_LOOK sessions with its structure fields and the per-candidate score; None when there is none."""
    items = []
    close = float(b.c[j])
    for c in _candidates(b, j):
        age = j - int(c.idx)
        if age < 0 or age >= PAT_LOOK:
            continue
        pivot = float(c.pivot) if c.pivot else float("nan")
        ext = 100.0 * (close / pivot - 1.0) if np.isfinite(pivot) and pivot > 0 else 0.0
        ext_f = 1.0 if ext <= EXT_FREE_PCT else max(EXT_FLOOR, 1.0 - (ext - EXT_FREE_PCT) / EXT_SPAN_PCT * (1.0 - EXT_FLOOR))
        fresh = max(0.4, 1.0 - FRESH_STEP * age)
        k = int(c.idx)
        base50 = float(np.mean(b.v[max(0, k - 50):k])) if k > 10 else 0.0
        relvol = float(b.v[k] / base50) if base50 > 0 else None
        dry = float(np.mean(b.v[max(0, k - 10):k]) / base50) if base50 > 0 and k > 10 else None
        vol_f = 1.0 if (relvol is not None and relvol >= 1.4) else 0.9
        score = float(c.quality) * fresh * ext_f * vol_f
        meta = c.meta or {}
        items.append({"detector": c.detector, "family": c.family, "quality": round(float(c.quality), 1), "age": age, "pivot": round(pivot, 2) if np.isfinite(pivot) else None, "pivot_dist_pct": round(ext, 2),
                      "stop": round(float(c.stop), 2), "base": _meta_num(meta, BASE_LEN_KEYS), "depth": _meta_num(meta, DEPTH_KEYS), "dry_up": round(dry, 2) if dry is not None else None,
                      "breakout_relvol": round(relvol, 2) if relvol is not None else None, "score": round(score, 1)})
    if not items:
        return None
    items.sort(key=lambda x: -x["score"])
    return {"items": items, "best": items[0]["detector"], "n_detectors": len({x["detector"] for x in items})}


def pattern_score(det: dict | None) -> float | None:
    if det is None:
        return None
    best = det["items"][0]["score"]
    extra = min(EXTRA_CAP, EXTRA_BONUS * (det["n_detectors"] - 1))
    return float(min(100.0, best + extra))


def layer_pattern(ctx, sym: str, i, horizon: str) -> S.LayerResult:
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    if b is None or j is None:
        return S.LayerResult("pattern", reason="no price history", missing=["history"])
    k = (_CACHE_KEY, sym, j)
    if k not in ctx.cache:
        ctx.cache[k] = pattern_detail(b, j)
    det = ctx.cache[k]
    sc = pattern_score(det)
    if sc is None:
        return S.LayerResult("pattern", score=None, reason="no pattern confirmed in the last %d sessions" % PAT_LOOK, missing=["pattern"])
    top = det["items"][0]
    return S.LayerResult("pattern", score=sc, reason=f"{top['detector']} (q {top['quality']:.0f}, {top['age']}d ago)", detail=det)


# ---------------------------------------------------------------------------------------------- volume / structure features
def feature_scores(f: dict) -> dict:
    """Each item-j feature mapped to 0-100 by a fixed transform. Missing features are omitted."""
    out = {}
    u = f.get("updown_vol")
    if u is not None and np.isfinite(u):
        out["updown_vol"] = float(np.clip(50.0 + 50.0 * (float(u) - 1.0), 0.0, 100.0))                  # 1.0 -> 50, 2.0 -> 100, 0.5 -> 25
    c = f.get("clv20")
    if c is not None and np.isfinite(c):
        out["clv20"] = float(np.clip(50.0 + 100.0 * float(c), 0.0, 100.0))                              # +-0.5 spans the range
    p = f.get("poc")
    if p and p.get("close_vs_poc_pct") is not None:
        out["poc"] = float(np.clip(50.0 + 4.0 * float(p["close_vs_poc_pct"]), 10.0, 90.0))
    v = f.get("vcp")
    if v:
        out["vcp"] = 80.0 if (v["contracting"] and v["vol_dry"]) else (65.0 if v["contracting"] else (60.0 if v["vol_dry"] else 40.0))
    d = f.get("delivery_value")
    if d:
        if d.get("accumulating"):
            out["delivery"] = 75.0
        elif d.get("distributing"):
            out["delivery"] = 25.0
        else:
            out["delivery"] = float(np.clip(50.0 + 10.0 * float(d["z"]), 25.0, 75.0))
    m = f.get("mtf")
    if m and m.get("agreement") is not None:
        out["mtf"] = float(np.clip(m["agreement"], 0.0, 100.0))
    return out


def layer_volfeat(ctx, sym: str, i, horizon: str) -> S.LayerResult:
    import surge_v3c as V3C
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    if b is None or j is None:
        return S.LayerResult("volfeat", reason="no price history", missing=["history"])
    k = ("r119_vf", sym, j)
    if k not in ctx.cache:
        try:
            dv = ctx.deliv(sym)
        except Exception:                                                           # noqa: BLE001
            dv = None
        feats = V3C.features(b, j, dv, getattr(getattr(ctx, "data", None), "index_close", None))
        ctx.cache[k] = (feats, feature_scores(feats))
    feats, sc = ctx.cache[k]
    if len(sc) < 3:
        return S.LayerResult("volfeat", score=None, reason=f"only {len(sc)} features available", missing=["volfeat"], detail={"scores": sc})
    return S.LayerResult("volfeat", score=float(np.mean(list(sc.values()))), reason=f"{len(sc)} features: " + ", ".join(f"{n} {v:.0f}" for n, v in sc.items()), detail={"scores": {n: round(v, 1) for n, v in sc.items()}})

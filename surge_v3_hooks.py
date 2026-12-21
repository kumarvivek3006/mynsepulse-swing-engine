"""
surge_v3_hooks.py — the Phase 1 hooks inside surge_report.compute (item 8). One place for the per-row annotation so surge_report.py gains three small calls and nothing else.

  modes()                    the effective mode of every component right now (surge_v3.resolve), cheap, read once per compute()
  shadow_conviction(...)     Layers 10 / 11 in SHADOW: what conviction and tier each candidate WOULD have with the new layers scored (log only): per-horizon summary line `SURGE|V3|L1011|`
  annotate(row, ...)         per surfaced row: Layer 10 / 11 detail with the ACTUAL entry, the taxonomy tags with their own levels beside Layer 13's, the confluence score. shadow: one log line per
                             row (`SURGE|V3|ROW|`), the row untouched. on (per component): the component's fields are ADDED to the row under v3_* keys (additive: no existing key, level or tier changes).
Every call is isolated: an error inside a component is logged (`SURGE|V3|ERROR|`) and never reaches the report. Nothing here runs when every component is off.
"""
from __future__ import annotations

import logging
from collections import Counter

import numpy as np

import surge_core as S
import surge_v3 as V3

log = logging.getLogger("surge.v3.hooks")
PHASE1 = ("l10", "l11", "taxonomy", "confluence", "weighting")


def modes(env=None) -> dict:
    return {c: V3.resolve(c, env) for c in PHASE1}


def any_active(m: dict) -> bool:
    return any(v != "off" for v in m.values())


def _err(where: str, sym, hn, exc) -> None:
    log.error("SURGE|V3|ERROR|%s %s/%s %s: %s", where, sym, hn, type(exc).__name__, str(exc)[:160])


def shadow_conviction(cand: dict, ctx, i: int, hn: str, tiers: dict, m: dict) -> dict | None:
    """Layers 10 / 11 in shadow: for each candidate, the conviction and tier with the shadowed layer(s) scored; counts of how many would change tier, enter or leave the surfaced set. Log only.
    `cand` = {sym: (res, score, cov, st, b, j)}, `tiers` = the live tiers. Returns the summary (also logged) or None when neither layer is in shadow."""
    want = [n for n, k in (("price_action", "l10"), ("entry_refinement", "l11")) if m.get(k) == "shadow"]
    if not want:
        return None
    import surge_l10 as L10
    import surge_l11 as L11
    fns = {"price_action": L10.layer_price_action, "entry_refinement": L11.layer_entry_refinement}
    new_scores, errs, scored = {}, 0, Counter()
    for s, (res, score, cov, st, b, j) in cand.items():
        try:
            r2 = dict(res)
            for n in want:
                r2[n] = fns[n](ctx, s, i, hn)
                scored[n] += 1 if r2[n].score is not None else 0
            sc, _cov, _miss = S.conviction(r2, hn, "additive")
            new_scores[s] = sc if sc is not None else score
        except Exception as exc:                                                    # noqa: BLE001
            errs += 1
            _err("shadow_conviction", s, hn, exc)
            new_scores[s] = score
    nt = S.assign_tiers(new_scores)
    changed = [s for s in cand if nt[s][0] != tiers[s][0]]
    entered = [s for s in cand if tiers[s][0] is None and nt[s][0] is not None]
    left = [s for s in cand if tiers[s][0] is not None and nt[s][0] is None]
    delta = [new_scores[s] - cand[s][1] for s in cand]
    out = {"horizon": hn, "layers": want, "candidates": len(cand), "scored": dict(scored), "errors": errs, "tier_changed": len(changed), "would_enter": len(entered), "would_leave": len(left),
           "mean_score_delta": round(float(np.mean(delta)), 3) if delta else None, "max_abs_score_delta": round(float(np.max(np.abs(delta))), 3) if delta else None,
           "entered": sorted(entered)[:25], "left": sorted(left)[:25]}
    V3.emit("L1011", out)
    return out



def shadow_weighting(ctx, hn: str, i: int, cand: dict, rows: list, tiers: dict, m: dict) -> dict | None:
    """Non-discriminating layers at weight 0 in a SHADOW conviction (owner, 12 Dec; governing: improvisation not elimination - they stay computed and logged, never deleted). Layers 10 / 11 are scored here
    with their normal weights so the score is the one `on` would produce. A layer is non-discriminating when its std on the SURFACED rows is under 5 (regime: its std over the last 250 scan days is, instead).
    Returns the summary (also logged as SURGE|V3|WEIGHTING|) or None when off. Log only: neither `on` nor `shadow` changes a row, a tier or the report."""
    if m.get("weighting", "off") == "off":
        return None
    import surge_coverage as CV
    import surge_l10 as L10
    import surge_l11 as L11
    fns = {"price_action": L10.layer_price_action, "entry_refinement": L11.layer_entry_refinement}
    full, errs = {}, 0
    for s, (res, score, cov, st, b, j) in cand.items():
        r2 = dict(res)
        for n, fn in fns.items():
            try:
                r2[n] = fn(ctx, s, i, hn)
            except Exception as exc:                                                # noqa: BLE001
                errs += 1
                _err("weighting", s, hn, exc)
        full[s] = r2
    surf = [full[r["symbol"]] for r in rows if r["symbol"] in full]
    stats = CV.layer_stats(surf, hn)
    flagged = {n for n, v in stats.items() if v["discriminating"] is False}
    ts = CV.regime_series(ctx.panels.regime, i, hn)
    if ts["non_discriminating"]:
        flagged.add("regime")
    zero = frozenset(flagged)
    base, new = {}, {}
    for s, (res, score, cov, st, b, j) in cand.items():
        sc0, _c, _m = S.conviction(full[s], hn, "additive")
        sc1, _c, _m = S.conviction(full[s], hn, "additive", zero)
        base[s] = sc0 if sc0 is not None else score
        new[s] = sc1 if sc1 is not None else base[s]
    t0, t1 = S.assign_tiers(base), S.assign_tiers(new)
    delta = [new[s] - base[s] for s in cand]
    out = {"d": str(ctx.day(i)), "h": hn, "n_surfaced": len(surf), "layer_stats": stats, "regime_time_series": ts, "zero_weighted": sorted(zero), "candidates": len(cand), "errors": errs,
           "weight_sum": sum(w[hn] for w in S.WEIGHTS.values()), "weight_sum_after_zeroing": sum(w[hn] for n_, w in S.WEIGHTS.items() if n_ not in zero),
           "tier_changed_vs_l1011": sum(1 for s in cand if t0[s][0] != t1[s][0]), "would_enter": sum(1 for s in cand if t0[s][0] is None and t1[s][0] is not None),
           "would_leave": sum(1 for s in cand if t0[s][0] is not None and t1[s][0] is None), "tier_changed_vs_live": sum(1 for s in cand if tiers[s][0] != t1[s][0]),
           "mean_score_delta": round(float(np.mean(delta)), 3) if delta else None}
    V3.emit("WEIGHTING", out)
    return out


def annotate(row: dict, res: dict, ctx, i: int, hn: str, b, j: int, entry: float, stg, early: bool, rs_pct, m: dict) -> dict | None:
    """Phase 1 fields for one surfaced row. Returns the dict (also logged in shadow); under `on` the matching v3_* fields are added to `row`."""
    sym = row["symbol"]
    out: dict = {"symbol": sym, "horizon": hn, "tier": row.get("tier"), "entry": row.get("entry_price")}
    l10 = l11 = tax = None
    ix = getattr(getattr(ctx, "data", None), "index_close", None)
    try:
        if m.get("l10") != "off":
            import surge_l10 as L10
            l10 = L10.assess(b, j, ix)
            out["l10"] = {"score": None if l10["score"] is None else round(l10["score"], 1), "parts": {k: round(v, 1) for k, v in l10["parts"].items()}, **l10["detail"]}
        if m.get("l11") != "off":
            import surge_l11 as L11
            l11 = L11.assess(b, j, entry)
            out["l11"] = {"score": None if l11["score"] is None else round(l11["score"], 1), "parts": {k: round(v, 1) for k, v in l11["parts"].items()}, **l11["detail"]}
    except Exception as exc:                                                        # noqa: BLE001
        _err("l10_l11", sym, hn, exc)
    try:
        if m.get("taxonomy") != "off" or m.get("confluence") != "off":
            import surge_report as R
            import surge_taxonomy as TX
            tax = TX.assess(b, j, hn, R.RISK_CAP, stg, early, rs_pct)
            for t in tax["tags"]:
                t["vs_l13"] = TX.compare_with_l13(t["levels"], row)
            out["taxonomy"] = tax
    except Exception as exc:                                                        # noqa: BLE001
        _err("taxonomy", sym, hn, exc)
    try:
        if m.get("confluence") != "off":
            import surge_confluence as C
            vr = None
            if b.relvol20 is not None and np.isfinite(b.relvol20[j]):
                vr = float(b.relvol20[j])
            con = C.assess(C.readings(res, row, out.get("l10"), out.get("l11"), tax, vr))
            out["confluence"] = con
            out["confluence_weight"] = C.weight()
            out["confluence_adjusted"] = C.adjusted(row.get("score"), con.get("score"), out["confluence_weight"])
            sh = C.shadow(row.get("score"), con.get("score"))                    # R-119 item 6: CONFLUENCE_SHADOW_WEIGHTS (default off); a field only
            if sh is not None:
                out["confluence_shadow"] = sh
    except Exception as exc:                                                        # noqa: BLE001
        _err("confluence", sym, hn, exc)
    if any(m.get(c) == "shadow" for c in PHASE1):
        V3.emit("ROW", {k: v for k, v in out.items() if k in ("symbol", "horizon", "tier", "entry") or m.get({"l10": "l10", "l11": "l11", "taxonomy": "taxonomy", "confluence": "confluence"}.get(k, "x")) == "shadow"})
    for k, comp in (("l10", "l10"), ("l11", "l11"), ("taxonomy", "taxonomy"), ("confluence", "confluence")):
        if m.get(comp) == "on" and k in out:
            row[f"v3_{k}"] = out[k]
    if m.get("confluence") == "on" and "confluence_adjusted" in out:
        row["confluence_weight"], row["confluence_adjusted"] = out["confluence_weight"], out["confluence_adjusted"]
        if "confluence_shadow" in out:
            row["confluence_shadow"] = out["confluence_shadow"]
    return out

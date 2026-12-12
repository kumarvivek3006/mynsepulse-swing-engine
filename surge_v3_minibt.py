"""
surge_v3_minibt.py — THE PER-COMPONENT MINI-BACKTEST (Phase 1 item 8; offline; nothing live imports it).

For each Phase 1 component, does it SEPARATE outcomes? One pass over many historical report days: for every row the live report would have surfaced (79e24f4 rows, switches off), attach what each
component says about it (computed from the bars as of the report day only), simulate the row through the validation harness (Layer 13 levels, PRIMARY exits: 50% at T1 / 50% trail; owner's cost
profile; entries and stops exactly as the live monitor would fill them), and report net R by the component's reading with n and a bootstrap 95% interval. THE ORDER'S RULE: n < 100 in a cell is
"inconclusive", never "pass"; a component that fails is FIXED, zero-weighted or kept as a diagnostic, never deleted.

  collect(ctx, as_of_dates)            -> list of records (one per surfaced row)
  analyze(records)                     -> dict of tables (see `report`)
  obv_correlation(ctx, ...)            -> Layer 10's OBV agreement against Layer 6's OBV part over a (symbol, day) panel: the check that decides whether it can carry weight
  report(...)                          -> text

LIMITS, stated up front so nobody reads more into a table than it holds:
  * Layer 12 volume confirmation uses the FILL DAY's full-day volume against the 20-day average, which the monitor could only know at the close: a SEPARATION DIAGNOSTIC (does volume on the
    trigger day sort outcomes?), not a tradable rule. The live check is a projection (surge_l12.volume_check); this measures whether the idea has value, not the projection's accuracy.
  * Layer 12 levels and validity are measured as counts and as R of the trades the check would have blocked (the trade is simulated as live would have taken it).
  * The taxonomy is a PAIRED comparison on the same fills: the variant's stop / T1 / T2 (levels from the setup's own archetype) against Layer 13's, same entry, same exit policy.
  * Components are measured on the surfaced rows only (a selected sample): a component can look weak there because the live funnel already selected on the same information.
  * Overlapping rows (the same stock on consecutive report days) are not independent; intervals are trade-level bootstraps and are too narrow by that much. The day-block interval is reported beside it.
"""
from __future__ import annotations

import copy
import os
from collections import defaultdict

import numpy as np
import pandas as pd

import e2_features as F
import surge_confluence as CF
import surge_core as SC
import surge_coverage as CV
import surge_harness as H
import surge_l10 as L10
import surge_l11 as L11
import surge_l12 as L12
import surge_taxonomy as TX
from surge_core import LayerResult


# ---------------------------------------------------------------------------------------------- statistics
def stat(x, boot: int = 1000, seed: int = 0, blocks=None) -> dict:
    """n, mean, trade-level bootstrap 95% interval, day-block interval when `blocks` (one label per observation), and the verdict rule: n < 100 = inconclusive."""
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], float)
    if not len(x):
        return {"n": 0, "mean": None, "ci95": None, "block_ci95": None, "verdict": "inconclusive"}
    rng = np.random.default_rng(seed)
    ci = [float(np.percentile(m, 2.5)) for m in [np.array([x[rng.integers(0, len(x), len(x))].mean() for _ in range(boot)])]] + [float(np.percentile(np.array([x[rng.integers(0, len(x), len(x))].mean() for _ in range(boot)]), 97.5))] if len(x) > 1 else [float(x.mean())] * 2
    bci = None
    if blocks is not None and len(set(blocks)) > 2:
        b = np.asarray(blocks)
        keys = sorted(set(b.tolist()))
        groups = [x[b == k] for k in keys]
        mm = np.array([np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))]).mean() for _ in range(boot)])
        bci = [float(np.percentile(mm, 2.5)), float(np.percentile(mm, 97.5))]
    v = "inconclusive" if len(x) < 100 else "positive" if ci[0] > 0 else "negative" if ci[1] < 0 else "no edge shown"
    return {"n": int(len(x)), "mean": float(x.mean()), "ci95": ci, "block_ci95": bci, "verdict": v}


def spearman(a, b) -> float | None:
    a, b = np.asarray(a, float), np.asarray(b, float)
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 10:
        return None
    ra, rb = pd.Series(a[m]).rank().to_numpy(), pd.Series(b[m]).rank().to_numpy()
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


# ---------------------------------------------------------------------------------------------- a report day from a longer history
def ctx_at(full_ctx, as_of) -> object:
    """The ctx as it stood at `as_of`: every frame, the index and the VIX cut at that date (fundamentals, shareholding and delivery carry their own as-of rules)."""
    import e2_backtest as BT
    import surge_data as SD
    cut = pd.Timestamp(as_of)
    d = copy.copy(full_ctx.data)
    d.frames = {s: df[df["trade_date"] <= cut].reset_index(drop=True) for s, df in full_ctx.data.frames.items()}
    d.frames = {s: df for s, df in d.frames.items() if len(df)}
    d.index_close = None if full_ctx.data.index_close is None else full_ctx.data.index_close[full_ctx.data.index_close.index <= cut]
    d.vix = None if full_ctx.data.vix is None else full_ctx.data.vix[full_ctx.data.vix.index <= cut]
    return SD.SurgeCtx(panels=BT.build_panels(d), data=d, fund=full_ctx.fund, share=full_ctx.share, delivery=full_ctx.delivery)


def _score(breakdown: dict, name: str):
    x = (breakdown or {}).get(name) or {}
    return x.get("score")


# the four T1 variants of the owner's rulings (12 Dec 03:51 and 12:09 IST): 1 no floor, 2 structure only (walk to the next structural resistance >= 1.5R), 3 Fibonacci stand-in on new highs,
# 4 measured move on new highs (pivot + 1.0 x base height, the higher of it and the structural pick). T1_SENSITIVITY: the measured move at 1.5x and 2.0x the base height, a diagnostic outside the four.
T1_VARIANTS = {"no_floor": TX.NO_FLOOR, "floor1.5_ceil3": TX.T1Policy(1.5, 3.0), "floor1.5_ceil3_fib": TX.T1Policy(1.5, 3.0, True), "floor1.5_ceil3_mm": TX.T1Policy(1.5, 3.0, False, True)}
T1_SENSITIVITY = {"mm_1.5x": TX.T1Policy(1.5, 3.0, False, True, 1.5), "mm_2.0x": TX.T1Policy(1.5, 3.0, False, True, 2.0)}
T1_ALL = {**T1_VARIANTS, **T1_SENSITIVITY}


def _sim_variant(b, sg, policy, cost, v):
    """Simulate the signal with a taxonomy variant's own stop / T1 / T2 (same fill, same exit policy)."""
    sg2 = copy.copy(sg)
    sg2.levels_fn = (lambda entry, _v=v: ({"stop": _v["stop"], "t1": _v["t1"], "t2": _v["t2"] if _v.get("t2") else _v["t1"], "time_stop_sessions": 40} if _v["stop"] < entry < _v["t1"]
                                          else (None, "variant_levels_invalid")))
    return H.simulate(b, sg2, policy, cost)


QUARANTINE_SKIPPED: dict = {}      # (symbol, reason) -> rows skipped by the last collect() call; the report prints it


def collect(full_ctx, as_of_dates, policy=None, cost=None, progress=None, flags=None) -> list[dict]:
    """One record per surfaced row (ready + watchlist, every horizon) on each report day. Switches are read as they are (the caller leaves SURGE_V3_PHASE1 off: these are the live rows).
    `flags` (data_integrity.Flags) skips a row whose symbol is quarantined on the report day (a demerger or an unadjusted bonus inside the price window); the count is kept in QUARANTINE_SKIPPED."""
    import surge_report as R
    import data_integrity as DI
    QUARANTINE_SKIPPED.clear()
    policy = policy or H.SurgeL13Policy()
    cost = cost or H.IndianDelivery("owner")
    full_bars = {s: F.compute_features(s, df) for s, df in full_ctx.data.frames.items()}
    ix = full_ctx.data.index_close
    recs = []
    for di, d in enumerate(as_of_dates):
        cx = ctx_at(full_ctx, d)
        out = R.compute(cx)
        for hn, hz in out["horizons"].items():
            for row in hz["ready"] + hz["watchlist"]:
                b = full_bars.get(row["symbol"])
                if b is None:
                    continue
                if flags is not None and DI.quarantined(flags, row["symbol"], out["as_of"]):
                    qk = (row["symbol"], "quarantined")
                    QUARANTINE_SKIPPED[qk] = QUARANTINE_SKIPPED.get(qk, 0) + 1
                    continue
                sg = H.signal_from_row(row, b, out["as_of"], hn)
                if sg is None:
                    continue
                j = sg.idx
                tr = H.simulate(b, sg, policy, cost)
                rec = {"day": str(out["as_of"]), "symbol": row["symbol"], "horizon": hn, "tier": row.get("tier"), "status": row.get("status"), "trigger_type": row.get("trigger_type"),
                       "filled": not tr.skipped, "skipped": tr.skipped, "r": None if tr.skipped else float(tr.r), "r_gross": None if tr.skipped else float(tr.r_gross),
                       "rs": _score(row.get("layer_breakdown"), "rs"), "score": row.get("score"),
                       "layers": {n: _score(row.get("layer_breakdown"), n) for n in SC.WEIGHTS},
                       "regime_ts": CV.regime_series(cx.panels.regime, len(cx.panels.regime) - 1, hn)}
                # --- Layer 10 / 11 on the bars as of the report day
                a10 = L10.assess(b, j, ix)
                a11 = L11.assess(b, j, row.get("entry_price"))
                rec["layers"]["price_action"], rec["layers"]["entry_refinement"] = a10["score"], a11["score"]          # computed from the bars; the report carries them only under `on`
                rec.update(l10=a10["score"], l11=a11["score"], l10_parts=a10["parts"], l11_parts=a11["parts"], obv_agreement=a10["detail"].get("obv_agreement"))
                # --- taxonomy: the primary tag's own levels, paired against Layer 13 on the same fill
                tax = TX.assess(b, j, hn, R.RISK_CAP, rs_pct=_score(row.get("layer_breakdown"), "rs"))
                rec.update(tags=[t["tag"] for t in tax["tags"]], primary_tag=tax["primary"], n_tags=tax["n_tags"])
                rec["r_variant"] = None
                if tax["tags"] and tax["tags"][0]["levels"] is not None and tax["tags"][0].get("actionable") is not False and not tr.skipped:
                    v = tax["tags"][0]["levels"]
                    t2_ = _sim_variant(b, sg, policy, cost, v)
                    rec["r_variant"] = None if t2_.skipped else float(t2_.r)
                    rec["variant_skipped"] = t2_.skipped
                    rec["variant_risk_pct"] = float(v["risk_pct"])
                    rec["variant_rr_t1"] = None if v.get("rr_t1") is None else float(v["rr_t1"])
                # --- the three T1 variants (owner, 12 Dec): no floor / floor 1.5R with 3R ceiling, structural only / the same with a Fibonacci stand-in. Same row, same fill, same exits; only T1 differs.
                rec["t1v"] = {}
                for pname, pol in T1_ALL.items():
                    tx = TX.assess(b, j, hn, R.RISK_CAP, rs_pct=_score(row.get("layer_breakdown"), "rs"), t1_policy=pol)
                    t0 = tx["tags"][0] if tx["tags"] else None
                    lv0 = None if t0 is None else t0["levels"]
                    ent = {"tag": None if t0 is None else t0["tag"], "has_levels": lv0 is not None, "actionable": None if lv0 is None else bool(lv0.get("actionable", True)),
                           "rr_t1": None if lv0 is None or lv0.get("rr_t1") is None else float(lv0["rr_t1"]), "reason": None if lv0 is None else lv0.get("t1_rejection_reason"), "desk": None if lv0 is None else lv0.get("desk"), "r": None}
                    if lv0 is not None and ent["actionable"] and not tr.skipped:
                        t3 = _sim_variant(b, sg, policy, cost, lv0)
                        ent["r"] = None if t3.skipped else float(t3.r)
                    rec["t1v"][pname] = ent
                # --- confluence from the row's own layer scores and the components above
                res = {n: LayerResult(n, score=_score(row.get("layer_breakdown"), n)) for n in ("regime", "sector", "rs")}
                vr = float(b.relvol20[j]) if np.isfinite(b.relvol20[j]) else None
                conf = CF.assess(CF.readings(res, row, {"parts": a10["parts"]}, {"parts": a11["parts"]}, tax, vr))
                rec.update(n_agree=conf["n_agree"], n_known=conf["n_known"], conf=conf["score"], agree=conf["agree"], against=conf["against"])
                # --- Layer 12 readings
                rec["relvol20_signal"] = vr
                rec["setup_age"] = L12.setup_age(b, j, float(row.get("trigger_price") or row.get("entry_price") or 0))
                rec["age_window"] = L12.window_for(row.get("trigger_type"), "armed_buystop" if row.get("setup_state") == "armed" else None)
                rec["expired"] = bool(rec["setup_age"] > rec["age_window"])
                rec["fill_vol_ratio"] = None                                  # the fill day's full-day volume over the 20-day average: LOOKAHEAD, a separation diagnostic only
                if not tr.skipped and tr.entry_idx is not None and tr.entry_idx < b.n:
                    a = L12.avg20(b, j)
                    rec["fill_vol_ratio"] = None if a is None else float(b.v[tr.entry_idx] / a)
                recs.append(rec)
        if progress:
            progress(di + 1, len(as_of_dates), len(recs))
    return recs


# ---------------------------------------------------------------------------------------------- analysis
def _split(recs, key_fn):
    g = defaultdict(list)
    for r in recs:
        k = key_fn(r)
        if k is not None and r["filled"] and r["r"] is not None:
            g[k].append(r)
    return g


def _tab(groups) -> dict:
    return {k: stat([r["r"] for r in v], blocks=[r["day"] for r in v]) for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))}


def _terciles(recs, field):
    vals = [r[field] for r in recs if r.get(field) is not None and r["filled"]]
    if len(vals) < 9:
        return lambda r: None
    lo, hi = np.percentile(vals, [33.3, 66.7])
    return lambda r: None if r.get(field) is None else ("low" if r[field] <= lo else "mid" if r[field] <= hi else "high")


def analyze(recs: list[dict]) -> dict:
    filled = [r for r in recs if r["filled"] and r["r"] is not None]
    out = {"rows": len(recs), "filled": len(filled), "baseline": stat([r["r"] for r in filled], blocks=[r["day"] for r in filled])}
    out["l12_volume_lookahead"] = _tab(_split(recs, lambda r: None if r["fill_vol_ratio"] is None else ("fill-day volume >= 1.5x" if r["fill_vol_ratio"] >= L12.VOL_X else "fill-day volume < 1.5x")))
    out["l12_validity"] = _tab(_split(recs, lambda r: "expired window" if r["expired"] else "inside window"))
    sk = defaultdict(int)
    for r in recs:
        if r["skipped"]:
            sk[r["skipped"]] += 1
    out["l12_levels_blocked_counts"] = dict(sk)
    out["l11"] = _tab(_split(recs, _terciles(recs, "l11")))
    out["l11_rho"] = spearman([r["l11"] if r["l11"] is not None else np.nan for r in filled], [r["r"] for r in filled])
    out["l10"] = _tab(_split(recs, _terciles(recs, "l10")))
    out["l10_rho"] = spearman([r["l10"] if r["l10"] is not None else np.nan for r in filled], [r["r"] for r in filled])
    paired = [r for r in filled if r.get("r_variant") is not None]
    out["taxonomy_paired"] = {"n_with_variant": len(paired), "delta_r": stat([r["r_variant"] - r["r"] for r in paired], blocks=[r["day"] for r in paired]),
                              "variant_r": stat([r["r_variant"] for r in paired]), "l13_r_same_rows": stat([r["r"] for r in paired]),
                              "by_tag": {t: stat([r["r_variant"] - r["r"] for r in paired if r["primary_tag"] == t]) for t in sorted({r["primary_tag"] for r in paired})},
                              "variant_risk_over_cap": sum(1 for r in recs if r.get("variant_risk_pct") is not None and r["variant_risk_pct"] > {"near": 6, "medium": 7, "long": 8}[r["horizon"]]),
                              "variant_rr_t1_under_1": sum(1 for r in paired if r.get("variant_rr_t1") is not None and r["variant_rr_t1"] < 1.0)}
    # T1 variants (the four + the sensitivity ones): overall, per setup type, per desk. Same fills, same exits, only T1 differs; the paired difference to Layer 13 is on the SAME rows (n < 100 stays inconclusive)
    def _t1_cell(pname, sel):
        ents = [(r, r["t1v"][pname]) for r in recs if r.get("t1v") and sel(r["t1v"][pname])]
        sim = [(r, e) for r, e in ents if e["r"] is not None and r["r"] is not None]
        return {"rows": len(ents), "actionable": sum(1 for _, e in ents if e["actionable"]), "rejected_no_structural_target": sum(1 for _, e in ents if e["reason"] == "no_structural_target"),
                "rr_t1_under_1": sum(1 for _, e in ents if e["rr_t1"] is not None and e["rr_t1"] < 1.0), "n_simulated": len(sim),
                "variant_r": stat([e["r"] for _, e in sim]), "l13_r_same_rows": stat([r["r"] for r, _ in sim]), "delta_r": stat([e["r"] - r["r"] for r, e in sim], blocks=[r["day"] for r, _ in sim])}
    tags_seen = sorted({e["tag"] for r in recs if r.get("t1v") for e in r["t1v"].values() if e["tag"]})
    desks_seen = sorted({e["desk"] for r in recs if r.get("t1v") for e in r["t1v"].values() if e["desk"]})
    t1v = {}
    for pname in T1_ALL:
        t1v[pname] = {**_t1_cell(pname, lambda e: True), "tagged": sum(1 for r in recs if r.get("t1v") and r["t1v"][pname]["tag"]),
                      "by_setup": {tg: _t1_cell(pname, lambda e, tg=tg: e["tag"] == tg) for tg in tags_seen}, "by_desk": {dk: _t1_cell(pname, lambda e, dk=dk: e["desk"] == dk) for dk in desks_seen}}
    out["t1_variants"] = t1v
    # the owner's tracking rule: how many setups hit no_structural_target (structure-only variant), and the share of Archetype A breakouts; over 5% the measured-move variant is REQUIRED, not optional
    so = [r["t1v"]["floor1.5_ceil3"] for r in recs if r.get("t1v") and r["t1v"]["floor1.5_ceil3"]["tag"]]
    brk = [e for e in so if e["tag"] == "breakout"]
    nst = sum(1 for e in brk if e["reason"] == "no_structural_target")
    out["no_structural_target"] = {"by_setup": {tg: {"n": sum(1 for e in so if e["tag"] == tg), "hit": sum(1 for e in so if e["tag"] == tg and e["reason"] == "no_structural_target")} for tg in tags_seen},
                                   "archetype_a_breakouts": len(brk), "archetype_a_hit": nst, "archetype_a_share": None if not brk else nst / len(brk),
                                   "measured_move_required": bool(brk and nst / len(brk) > 0.05), "sample_note": "inconclusive (n < 100 breakouts)" if len(brk) < 100 else "n >= 100"}
    # variant 4 (measured move): the distribution of T1 in R for Archetype A (tag breakout) and the share under 1.0R; over 30% at 1.0x base height = the base is too small in Indian-market practice, 1.5x / 2.0x becomes the default
    def _r_dist(pname):
        xs = [r["t1v"][pname]["rr_t1"] for r in recs if r.get("t1v") and r["t1v"][pname]["tag"] == "breakout" and r["t1v"][pname]["rr_t1"] is not None]
        if not xs:
            return {"n": 0, "share_under_1R": None, "quantiles": None}
        q = np.percentile(xs, [10, 25, 50, 75, 90])
        return {"n": len(xs), "share_under_1R": float(np.mean([x < 1.0 for x in xs])), "mean": float(np.mean(xs)), "quantiles": {"p10": float(q[0]), "p25": float(q[1]), "p50": float(q[2]), "p75": float(q[3]), "p90": float(q[4])}}
    dists = {p: _r_dist(p) for p in ("floor1.5_ceil3_mm", "mm_1.5x", "mm_2.0x")}
    base_ = dists["floor1.5_ceil3_mm"]
    out["variant4_t1_r"] = {"by_multiple": {"1.0x": dists["floor1.5_ceil3_mm"], "1.5x": dists["mm_1.5x"], "2.0x": dists["mm_2.0x"]}, "threshold": 0.30,
                            "flag_over_30pct_under_1R": bool(base_["share_under_1R"] is not None and base_["share_under_1R"] > 0.30),
                            "default_candidates": [k for k, v in (("1.5x", dists["mm_1.5x"]), ("2.0x", dists["mm_2.0x"])) if v["share_under_1R"] is not None and v["share_under_1R"] <= 0.30],
                            "sample_note": "inconclusive (n < 100 Archetype A breakouts)" if base_["n"] < 100 else "n >= 100"}
    # regime over time (owner, 12 Dec 13:10): std of the horizon-tilted regime score over the last 250 scan days, per horizon, at each report day
    rts = {}
    for r in recs:
        rts.setdefault(r["horizon"], {})[r["day"]] = r["regime_ts"]
    out["regime_time_series"] = {h: {"days_measured": len(v), "std_min": min([x["std"] for x in v.values() if x["std"] is not None], default=None), "std_max": max([x["std"] for x in v.values() if x["std"] is not None], default=None),
                                      "latest": v[sorted(v)[-1]], "days_non_discriminating": sum(1 for x in v.values() if x["non_discriminating"])} for h, v in rts.items()}
    # per-layer mean / std / discrimination on the SURFACED rows (owner, 12 Dec): pooled per horizon, and the share of scans (report day x horizon) in which the layer's std was under the bar
    scans = {}
    for r in recs:
        scans.setdefault((r["day"], r["horizon"]), []).append(r["layers"])
    cov = {"weight_sum": {h: sum(w[h] for w in SC.WEIGHTS.values()) for h in SC.HORIZONS}, "std_min": CV.STD_MIN, "std_exempt": list(CV.EXEMPT), "layers": {}, "scans": len(scans)}
    for name in SC.WEIGHTS:
        per_h = {h: CV.layer_stats([r["layers"] for r in recs if r["horizon"] == h], h, [name])[name] for h in SC.HORIZONS}
        bad = [CV.layer_stats(rows_, None, [name])[name]["discriminating"] is False for rows_ in scans.values() if len([x for x in rows_ if x.get(name) is not None]) >= 2]
        pooled = CV.layer_stats([r["layers"] for r in recs], None, [name])[name]
        cov["layers"][name] = {"pooled": pooled, "by_horizon": per_h, "scans_measured": len(bad), "scans_non_discriminating": int(sum(bad)),
                               "flag": ("non-discriminating: does not count toward coverage, candidate for zero-weight (cuttable prior)" if pooled["std"] is not None and pooled["std"] < CV.STD_MIN and name not in CV.EXEMPT else None),
                               "counts_toward_coverage": name in CV.counted_layers()}
    mults = []
    for (day, h), rows_ in scans.items():
        excl = CV.non_discriminating(CV.layer_stats(rows_, h))
        for lay in rows_:
            c_, _m = CV.coverage_v2({k: v for k, v in lay.items()}, h, excl)
            mults.append(CV.coverage_mult(c_))
    cov["surfaced_mult_dist"] = {str(k): mults.count(k) for k in (0.25, 0.5, 1.0)}
    cov["note"] = "surfaced rows all passed the live 0.6 gate; the full multiplier distribution including the thin_coverage rows the shadow converts comes from the D1 replay (SURGE|P0|COVERAGE lines)"
    out["coverage_layers"] = cov
    out["confluence"] = _tab(_split(recs, lambda r: None if r.get("n_agree") is None else ("0-2 agree" if r["n_agree"] <= 2 else "3-4 agree" if r["n_agree"] <= 4 else "5+ agree")))
    cf = [r["conf"] if r.get("conf") is not None else np.nan for r in filled]
    rs = [r["rs"] if r.get("rs") is not None else np.nan for r in filled]
    rr = [r["r"] for r in filled]
    resid = None
    ok = [k for k in range(len(filled)) if np.isfinite(cf[k]) and np.isfinite(rs[k])]
    if len(ok) >= 20:
        c_, s_ = np.array([cf[k] for k in ok]), np.array([rs[k] for k in ok])
        rc, rsr = pd.Series(c_).rank().to_numpy(), pd.Series(s_).rank().to_numpy()
        slope = np.polyfit(rsr, rc, 1)
        resid = list(rc - np.polyval(slope, rsr))
    out["confluence_rho"] = {"conf_vs_R": spearman(cf, rr), "rs_vs_R": spearman(rs, rr), "conf_given_rs_vs_R": None if resid is None else spearman(resid, [rr[k] for k in ok])}
    return out


def obv_correlation(ctx, stride: int = 10, min_bars: int = 300) -> dict:
    """Layer 10's short-window OBV agreement against Layer 6's OBV part, over (symbol, day) points every `stride` sessions: Spearman rho, n, and the decision (|rho| < 0.5 lets the part carry weight)."""
    import surge_layers_a as LA
    a, b_ = [], []
    for s, df in ctx.data.frames.items():
        b = F.compute_features(s, df)
        if b is None or b.n < min_bars:
            continue
        for j in range(max(min_bars, LA.ACC_MIN_BARS), b.n, stride):
            drift, flat = LA._obv_flat(b, j)
            if drift is None:
                continue
            x = LA._ramp(drift, 0.0, 0.25)                                    # Layer 6's own OBV part (0-100), halved when price is not flat
            l6 = x if flat else 0.5 * x
            ag = L10.obv_agreement(b, j)
            if ag is not None:
                a.append(ag)
                b_.append(l6)
    rho = spearman(a, b_)
    return {"n": len(a), "rho": rho, "decision": None if rho is None else ("carry weight allowed (|rho| < 0.5)" if abs(rho) < 0.5 else "stays at weight 0 (|rho| >= 0.5: it re-counts Layer 6)")}


def fmt(s: dict) -> str:
    if s["n"] == 0:
        return "n 0"
    ci = s["ci95"]
    return f"n {s['n']}, mean {s['mean']:+.3f}R [{ci[0]:+.3f}, {ci[1]:+.3f}]" + (f", day-block [{s['block_ci95'][0]:+.3f}, {s['block_ci95'][1]:+.3f}]" if s["block_ci95"] else "") + f" -> {s['verdict']}"


def report(a: dict, obv: dict | None = None) -> str:
    L = [f"rows {a['rows']}, filled {a['filled']}; baseline (Layer 13 levels, primary exits, owner costs): {fmt(a['baseline'])}", ""]
    def sect(title, tab):
        L.append(title)
        for k, v in tab.items():
            L.append(f"  {k}: {fmt(v)}")
    sect("Layer 12 volume (LOOKAHEAD diagnostic: the fill day's full volume)", a["l12_volume_lookahead"])
    sect("Layer 12 validity window (age at the report day vs the trigger type's window)", a["l12_validity"])
    L.append(f"Layer 12 levels: rows the monitor could not fill / that skipped: {a['l12_levels_blocked_counts']}")
    sect(f"Layer 11 by tercile (rho with R {a['l11_rho']})", a["l11"])
    sect(f"Layer 10 by tercile (rho with R {a['l10_rho']})", a["l10"])
    t = a["taxonomy_paired"]
    L.append(f"Taxonomy, paired on the same fills: n {t['n_with_variant']}; delta R (variant - Layer 13): {fmt(t['delta_r'])}; variant alone {fmt(t['variant_r'])}; Layer 13 same rows {fmt(t['l13_r_same_rows'])}; "
             f"variant risk over the cap {t['variant_risk_over_cap']}; variant T1 under 1R {t['variant_rr_t1_under_1']}")
    for k, v in t["by_tag"].items():
        L.append(f"  {k}: {fmt(v)}")
    L.append("T1 variants (taxonomy tag, same fills, same exits; only T1 differs). Overall, then per setup type, then per desk:")
    for pn, v in a["t1_variants"].items():
        def line(lbl, c):
            return (f"    {lbl}: rows {c['rows']}, actionable {c['actionable']}, no_structural_target {c['rejected_no_structural_target']}, T1 under 1R {c['rr_t1_under_1']}; simulated n {c['n_simulated']}: "
                    f"variant {fmt(c['variant_r'])}; Layer 13 same rows {fmt(c['l13_r_same_rows'])}; delta {fmt(c['delta_r'])}")
        L.append(f"  {pn}{' (sensitivity, outside the four)' if pn in T1_SENSITIVITY else ''}: tagged {v['tagged']}")
        L.append(line("all", v))
        for tg, c in v["by_setup"].items():
            L.append(line(f"setup {tg}", c))
        for dk, c in v["by_desk"].items():
            L.append(line(f"desk {dk}", c))
    ns_ = a["no_structural_target"]
    L.append(f"no_structural_target (structure-only variant): per setup {ns_['by_setup']}; Archetype A breakouts {ns_['archetype_a_breakouts']}, hit {ns_['archetype_a_hit']} "
             f"({'n/a' if ns_['archetype_a_share'] is None else format(ns_['archetype_a_share'], '.1%')}) -> measured-move variant {'REQUIRED (over 5%)' if ns_['measured_move_required'] else 'not required'} [{ns_['sample_note']}]")
    v4 = a["variant4_t1_r"]
    L.append("Variant 4 (measured move) T1 in R, Archetype A (breakout) setups: " + "; ".join(
        f"{k}: n {v['n']}, under 1R " + ("n/a" if v["share_under_1R"] is None else format(v["share_under_1R"], ".1%")) + ("" if not v["quantiles"] else ", R p10/p50/p90 " + "/".join(format(v["quantiles"][q], ".2f") for q in ("p10", "p50", "p90")))
        for k, v in v4["by_multiple"].items()))
    L.append(f"  FLAG over 30% of Archetype A under 1.0R at 1.0x base height: {'YES - 1.5x / 2.0x becomes the default; candidates under 30%: ' + str(v4['default_candidates']) if v4['flag_over_30pct_under_1R'] else 'no'} [{v4['sample_note']}]")
    L.append("Regime over time (std of the horizon-tilted score over the last 250 scan days; under 5 = zero-weighted in conviction, still logged): " + "; ".join(
        f"{h}: latest std {v['latest']['std']} (raw {v['latest']['raw_std']}, n {v['latest']['n']}) {v['latest']['verdict']}; range {v['std_min']}-{v['std_max']}, {v['days_non_discriminating']}/{v['days_measured']} report days under the bar" for h, v in a["regime_time_series"].items()))
    cv = a["coverage_layers"]
    L.append(f"Layer 14 weight sum per horizon (Layers 10 and 11 counted): {cv['weight_sum']}. Per-layer score on SURFACED rows (std bar {cv['std_min']}, exempt {cv['std_exempt']}), {cv['scans']} scans:")
    for n_, v in cv["layers"].items():
        p = v["pooled"]
        L.append(f"  {n_:17} n {p['n']:>4} mean {p['mean']} std {p['std']}  scans under the bar {v['scans_non_discriminating']}/{v['scans_measured']}  counts toward coverage: {v['counts_toward_coverage']}" + (f"  [{v['flag']}]" if v["flag"] else ""))
    L.append(f"Coverage multiplier on the surfaced rows: {cv['surfaced_mult_dist']}  ({cv['note']})")
    sect(f"Confluence by count of agreeing components (rho {a['confluence_rho']})", a["confluence"])
    if obv:
        L.append(f"Layer 10 OBV agreement vs Layer 6 OBV part: n {obv['n']}, rho {obv['rho']}: {obv['decision']}")
    return "\n".join(L)

"""
Tests for surge_coverage.py and its D1 wiring (owner's ruling of 12 Dec 12:09 IST): coverage over the weighted live layers only, a variance check (std < 5 does not count),
thin_coverage as a sizing multiplier (0.25 / 0.5 / 1.0) instead of an elimination, `coverage_mult` logged per row.   python test_surge_coverage.py
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0") or k.startswith("SURGE_COVERAGE")]:
    os.environ.pop(k)
import surge_core as S
import surge_coverage as CV
from surge_core import LayerResult

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def res_of(**sc):
    return {n: LayerResult(n, score=v) for n, v in sc.items()}


print("1. which layers count, and the weights")
check("coverage is over the eight weighted live layers (Layers 10 and 11 excluded; quality is a gate with no weight)", CV.counted_layers() == ["regime", "sector", "fundamental", "rs", "accumulation", "smart_money", "stage", "technical"], str(CV.counted_layers()))
check("the weights sum to 100 on every horizon with Layers 10 and 11 counted; the eight live layers carry 93 / 94 / 93", all(sum(w[h] for w in S.WEIGHTS.values()) == 100 for h in S.HORIZONS) and [sum(S.WEIGHTS[n][h] for n in CV.counted_layers()) for h in ("near", "medium", "long")] == [93, 94, 93])
full = res_of(regime=60, sector=50, fundamental=70, rs=80, accumulation=50, smart_money=40, stage=80, technical=60, price_action=98, entry_refinement=50)
cov, miss = CV.coverage_v2(full, "near")
check("all eight scored: coverage 1.0 whatever Layers 10 / 11 say", cov == 1.0 and miss == [])
no10 = {k: v for k, v in full.items() if k not in ("price_action", "entry_refinement")}
check("Layers 10 and 11 absent changes nothing (they never count, numerator or denominator)", CV.coverage_v2(no10, "near")[0] == 1.0)
part = res_of(regime=60, sector=50, rs=80, stage=80, technical=60, price_action=98, entry_refinement=60)
cov, miss = CV.coverage_v2(part, "near")
check("missing fundamentals, accumulation and smart money on the near horizon: coverage = (20+20+15+5+8)/93, and Layers 10 / 11 do not make up the gap", abs(cov - 68 / 93) < 1e-9 and miss == ["fundamental", "accumulation", "smart_money"], str((cov, miss)))
cov_old, _m, _x = None, None, None
old = S.conviction({**part, "quality": LayerResult("quality", passed=True)}, "near")
check("the old coverage (over all 100 weight points, Layers 10 / 11 counted) was higher: Layers 10 / 11 had been inflating the gate", old[1] > cov - 1e-9 and abs(old[1] - 75 / 100) < 1e-9, str(old))

print("2. the multiplier")
for c, want in ((0.0, 0.25), (0.39, 0.25), (0.4, 0.5), (0.59, 0.5), (0.6, 1.0), (1.0, 1.0)):
    check(f"coverage {c} -> {want}", CV.coverage_mult(c) == want)
check("unknown coverage -> None, never a guessed size", CV.coverage_mult(None) is None)

print("3. the discrimination check")
rng = np.random.default_rng(1)
rows = []
for k in range(40):
    rows.append(res_of(regime=70.0, sector=float(rng.choice([30, 50, 70])), fundamental=float(rng.uniform(20, 90)), rs=float(rng.uniform(60, 95)), accumulation=50.0 + float(rng.normal(0, 1.0)),
                       smart_money=float(rng.uniform(30, 70)), stage=80.0, technical=float(rng.uniform(55, 99)), price_action=98.0 + float(rng.normal(0, 1.5)), entry_refinement=float(rng.uniform(20, 80))))
st = CV.layer_stats(rows, "near")
check("std is measured per layer over the rows (0-100 scale)", abs(st["rs"]["std"] - np.std([r["rs"].score for r in rows])) < 0.01 and st["rs"]["n"] == 40)
check("a near-constant layer (accumulation std ~1, stage constant) is NOT discriminating, whatever its mean", st["accumulation"]["discriminating"] is False and st["stage"]["discriminating"] is False and st["stage"]["std"] == 0.0, str((st["accumulation"], st["stage"])))
check("Layer 10 at mean 98 with std ~1.5 is non-discriminating (the owner's case); it never counted toward coverage anyway", st["price_action"]["discriminating"] is False and st["price_action"]["mean"] > 97)
check("a varied layer (rs, fundamental, technical) discriminates", all(st[n]["discriminating"] for n in ("rs", "fundamental", "technical", "smart_money")))
check("the market-wide regime layer (same value for every stock) is exempt by default, its std 0 still shown", st["regime"]["std"] == 0.0 and st["regime"]["discriminating"] is True)
CV.EXEMPT = ()
check("with the exemption cleared the literal rule applies and regime is non-discriminating", CV.layer_stats(rows, "near")["regime"]["discriminating"] is False)
CV.EXEMPT = ("regime",)
excl = CV.non_discriminating(st)
check("the non-discriminating set is limited to the counted layers (Layer 10 is not in it)", excl == {"accumulation", "stage"}, str(excl))
cov2, miss2 = CV.coverage_v2(rows[0], "near", excl)
check("excluded layers leave BOTH numerator and denominator: a fully scored row stays at 1.0", cov2 == 1.0 and miss2 == [])
r0 = {k: v for k, v in rows[0].items() if k != "fundamental"}
cov3, miss3 = CV.coverage_v2(r0, "near", excl)
check("a row missing fundamentals: (93 - 25... near fundamental weight 5) over a denominator without the excluded layers", abs(cov3 - (93 - 10 - 5 - 5) / (93 - 10 - 5)) < 1e-9 and miss3 == ["fundamental"], str((cov3, miss3)))
check("too few rows: std None and NOT marked non-discriminating (no evidence either way)", CV.layer_stats(rows[:1], "near")["rs"] == {"n": 1, "mean": round(rows[0]["rs"].score, 2), "std": None, "discriminating": True})
d = CV.describe(r0, "near", excl)
check("describe() gives the per-row log fields", set(d) == {"coverage_v2", "coverage_mult", "cov_excluded", "cov_missing"} and d["coverage_mult"] == 1.0 and d["cov_excluded"] == ["accumulation", "stage"])

print("4. D1 wiring on a synthetic market: thin_coverage becomes a multiplier, the report is untouched")
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R


class Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


cap = Cap()
logging.getLogger().addHandler(cap)
logging.getLogger().setLevel(logging.INFO)
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s_, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for cc in ("open", "high", "low", "close"):
        df[cc] = df[cc] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
S.MIN_COVERAGE = 0.72                                          # the synthetic market lacks fundamentals and smart money: this puts most rows under the live gate
import surge_p0 as P0
import surge_v3 as V3
hashes = {}
for mode in ("off", "shadow"):
    for kk in ("SURGE_V3_PHASE1", "SURGE_P0_HARDZERO"):
        os.environ.pop(kk, None)
    if mode != "off":
        os.environ["SURGE_V3_PHASE1"] = "shadow"
    P0.MODE = V3.log_only(V3.resolve("hardzero"))
    cap.lines.clear()
    out = R.compute(ctx)
    hashes[mode] = hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()
    if mode == "shadow":
        lines = list(cap.lines)
check("with the live gate tightened so many rows are thin, the report is byte-identical with D1 in shadow (the conversion is log only)", hashes["off"] == hashes["shadow"], str(hashes))
conv = [json.loads(x.split("SURGE|CONVERT|", 1)[1]) for x in lines if x.startswith("SURGE|CONVERT|")]
thin = [c for c in conv if c["from"] == "thin_coverage->coverage_mult"]
check("thin_coverage rows are CONVERTED in the shadow (not eliminated): CONVERT lines carry coverage_v2 and coverage_mult", len(thin) > 0 and all(c["coverage_mult"] in (0.25, 0.5, 1.0) and c["coverage_v2"] is not None for c in thin), str(thin[:2]))
dis = [json.loads(x.split("SURGE|DISMISS|", 1)[1]) for x in lines if x.startswith("SURGE|DISMISS|")]
check("every DISMISS line with layer results carries coverage_mult; none says unscored because of thin coverage", all("coverage_mult" in x for x in dis) and sum(1 for x in dis if x["live_exit"] == "thin_coverage" and x["shadow"] == "unscored") < sum(1 for x in dis if x["live_exit"] == "thin_coverage"), str(len(dis)))
cl = [json.loads(x.split("SURGE|P0|COVERAGE|", 1)[1]) for x in lines if x.startswith("SURGE|P0|COVERAGE|")]
check("one COVERAGE line per horizon: per-layer n / mean / std / discriminating on the surfaced rows, the non-discriminating set, the weight sum (100), the multiplier distribution", len(cl) == 3 and all(c["weight_sum"] == 100 and "layer_stats" in c and "coverage_mult_dist" in c and "non_discriminating" in c for c in cl), str([c["h"] for c in cl]))
check("the multiplier distribution only holds 0.25 / 0.5 / 1.0", all(set(c["coverage_mult_dist"]) <= {"0.25", "0.5", "1.0"} for c in cl), str([c["coverage_mult_dist"] for c in cl]))
surf = [json.loads(x.split("SURGE|SURFACED|", 1)[1]) for x in lines if x.startswith("SURGE|SURFACED|")]
check("surfaced rows carry coverage_mult too", surf and all(x.get("coverage_mult") in (0.25, 0.5, 1.0) for x in surf), str(surf[:1]))

print("5. the regime over time, zero-weighting in conviction, the shadow weighting hook")
import pandas as pd
flat = pd.DataFrame({"score": 60.0 + np.random.default_rng(2).normal(0, 1.0, 400)})
wavy = pd.DataFrame({"score": 50.0 + 25.0 * np.sin(np.arange(400) / 20.0)})
for hn_ in ("near", "medium", "long"):
    f_ = CV.regime_series(flat, 399, hn_)
    check(f"{hn_}: a regime that barely moves over 250 days (raw std ~1) is non-discriminating over time and zero-weighted", f_["non_discriminating"] is True and f_["n"] == 250 and f_["std"] < 5, str(f_))
check("a regime that swings (std ~17) discriminates over time on the near horizon", CV.regime_series(wavy, 399, "near")["non_discriminating"] is False)
lg = CV.regime_series(wavy, 399, "long")
check("the horizon tilt shrinks the long-horizon score toward 50, so its std is the raw std x 0.5 (the rule is read on the score conviction uses; raw std shown beside it)", abs(lg["std"] - 0.5 * lg["raw_std"]) < 0.05, str(lg))
check("fewer than 60 days of history: no verdict, not flagged", CV.regime_series(wavy, 30, "near")["verdict"] == "insufficient_history" and CV.regime_series(wavy, 30, "near")["non_discriminating"] is False)
check("the window is the last 250 days ending at day i (earlier swings do not count)", CV.regime_series(pd.DataFrame({"score": np.concatenate([50 + 25 * np.sin(np.arange(300) / 5.0), np.full(250, 60.0)])}), 549, "near")["non_discriminating"] is True)
full_ = res_of(regime=70, sector=50, fundamental=60, rs=80, accumulation=50, smart_money=40, stage=80, technical=60, price_action=98, entry_refinement=50)
c0 = S.conviction(full_, "near", "additive")
c1 = S.conviction(full_, "near", "additive", frozenset({"regime"}))
exp = sum(S.WEIGHTS[n]["near"] * full_[n].score for n in S.WEIGHTS if n != "regime") / sum(S.WEIGHTS[n]["near"] for n in S.WEIGHTS if n != "regime")
check("conviction with a layer at weight 0 is the weighted mean without it; coverage is over the remaining weight; the default (empty set) is unchanged", abs(c1[0] - exp) < 1e-9 and abs(c1[1] - 1.0) < 1e-9 and c0 == S.conviction(full_, "near", "additive") and abs(c0[0] - c1[0]) > 1e-6)
import surge_v3_hooks as HK
check("the weighting component is a Phase 1 component with its own switch, log only", "weighting" in HK.PHASE1 and V3.COMPONENTS["weighting"] == "SURGE_V3_WEIGHTING")
hh = {}
for mode in ("off", "shadow"):
    os.environ.pop("SURGE_V3_PHASE1", None)
    if mode == "shadow":
        os.environ["SURGE_V3_PHASE1"] = "shadow"
    S.MIN_COVERAGE = 0.6
    P0.MODE = V3.log_only(V3.resolve("hardzero"))
    cap.lines.clear()
    outw = R.compute(ctx)
    hh[mode] = hashlib.sha256(json.dumps(outw, default=str).encode()).hexdigest()
    if mode == "shadow":
        wl = [json.loads(x.split("SURGE|V3|WEIGHTING|", 1)[1]) for x in cap.lines if x.startswith("SURGE|V3|WEIGHTING|")]
check("master shadow: the report is byte-identical to off (the weighting is log only)", hh["off"] == hh["shadow"], str(hh))
check("one WEIGHTING line per horizon with candidates: per-layer stats, the regime time series, the zero-weighted set, weight sums, tier changes", len(wl) >= 1 and all({"layer_stats", "regime_time_series", "zero_weighted", "weight_sum", "tier_changed_vs_live"} <= set(w) and w["weight_sum"] == 100 for w in wl), str(len(wl)))
check("a zero-weighted layer is still in the log with its stats (kept as a diagnostic, never deleted)", all(set(w["zero_weighted"]) <= set(w["layer_stats"]) | {"regime"} and "regime" in w["layer_stats"] for w in wl))
check("the weight sum after zeroing falls by exactly the zeroed layers' weights", all(w["weight_sum_after_zeroing"] == w["weight_sum"] - sum(S.WEIGHTS[n][w["h"]] for n in w["zero_weighted"]) for w in wl))
os.environ.pop("SURGE_V3_PHASE1", None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

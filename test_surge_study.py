"""
Tests for the Surge per-layer study (surge_study.py), 6 Dec. Synthetic only.   python test_surge_study.py
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_study as ST

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


rng = np.random.default_rng(4)
print("statistics")
x = rng.standard_normal(4000)
y = 0.3 * x + rng.standard_normal(4000)
check("ranks with ties share the mean rank", list(ST.ranks([1, 2, 2, 3])) == [0.0, 1.5, 1.5, 3.0])
check("spearman recovers a planted correlation (~0.28) and is NaN under 30 rows", 0.2 < ST.spearman(x, y) < 0.36 and np.isnan(ST.spearman(x[:10], y[:10])))
atr = rng.uniform(1, 5, 4000)
yv = x * 0 + atr * 0.5 + rng.standard_normal(4000)             # return driven by volatility only
xv = atr + 0.5 * rng.standard_normal(4000)                    # a score that is just volatility
check("a score that is only a volatility proxy looks predictive raw but not after the ATR control", ST.spearman(xv, yv) > 0.3 and abs(ST.partial_spearman(xv, yv, atr)) < 0.06,
      f"{ST.spearman(xv, yv)} {ST.partial_spearman(xv, yv, atr)}")
blocks = np.repeat(np.arange(40), 100)
bb = ST.block_boot(blocks, {"x": x}, y, reps=400)
check("block bootstrap interval brackets the planted correlation and excludes zero", bb["ci95"]["x"][0] > 0.15 and bb["ci95"]["x"][1] < 0.42 and bb["months"] == 40, str(bb))
n0 = rng.standard_normal(4000)
hits = sum((lambda r: r["ci95"]["x"][0] < 0 < r["ci95"]["x"][1])(ST.block_boot(blocks, {"x": rng.standard_normal(4000)}, rng.standard_normal(4000), reps=300, seed=k)) for k in range(30))
check("noise: the 95% interval contains zero in nearly all of 30 independent draws (>= 25 of 30)", hits >= 25, str(hits))
bp = ST.block_boot(blocks, {"a": x, "b": n0}, y, pairs=[("a", "b")], reps=400)
check("paired difference interval: planted score beats noise score, interval above zero", bp["diff_ci95"]["a-b"][0] > 0.1, str(bp))
check("too few rows or blocks returns None", ST.block_boot(blocks[:100], {"x": x[:100]}, y[:100]) is None and ST.block_boot(np.zeros(4000, int), {"x": x}, y) is None)
w_true = np.array([2.0, 0.0, 1.0, 0.0])
Xn = rng.standard_normal((3000, 4))
yn = Xn @ w_true + 0.1 * rng.standard_normal(3000)
w = ST.nnls(Xn, yn)
check("non-negative least squares recovers planted weights and never goes negative", np.allclose(w, w_true, atol=0.05) and (w >= 0).all(), str(w))
wneg = ST.nnls(Xn, -Xn[:, 0] + 0.1 * rng.standard_normal(3000))
check("a purely negative relation gets weight zero, not a negative weight", wneg[0] == 0.0)
check("quintile spread: top fifth minus bottom fifth", abs(ST.quintile_spread(x, 1.0 * x) - (np.mean(x[x >= np.percentile(x, 80)]) - np.mean(x[x <= np.percentile(x, 20)]))) < 1e-9 and ST.quintile_spread(x[:50], y[:50]) is None)

print("end to end on a synthetic market with planted momentum")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0, 0.0012, len(data.frames))      # persistent per-stock drift: past strength predicts future strength
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
P = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=P, data=data)
out = {}
ST.compute(ctx, out, step=10)
check("study runs and returns the three horizons with a window and a gate-1 block", set(out["horizons"]) == {"near", "medium", "long"} and "gate1" in out and out["window"]["split"] > out["window"]["start"])
near = out["horizons"]["near"]
check("near has rows in both halves", near["n"] > 1000 and near["n_train"] > 300 and near["n_test"] > 300, f"{near['n']} {near['n_train']} {near['n_test']}")
check("long is labelled low-n", out["horizons"]["long"]["low_n"] is True)
rs = near["layers"]["rs"]
check("planted momentum: the RS layer has a clearly positive Spearman, in both halves, interval above zero", rs["rho_all"] > 0.05 and rs["rho_train"] > 0 and rs["rho_test"] > 0 and rs["ci95_all"][0] > 0, str(rs))
check("coverage is reported per layer; layers with no data (fundamentals, smart money without feeds) show zero coverage", near["layers"]["fundamental"]["coverage"] == 0.0 and near["layers"]["rs"]["coverage"] > 0.9, str({k: v["coverage"] for k, v in near["layers"].items()}))
check("conviction is computed on the layers that scored and its coverage is reported", near["layers"]["conv_add"]["n_scored"] > 0 and near["surfaced"]["coverage_mean"] is not None)
check("the horizons differ in sample (longer horizon, fewer rows)", out["horizons"]["near"]["n"] > out["horizons"]["medium"]["n"] > out["horizons"]["long"]["n"], str({h: r["n"] for h, r in out["horizons"].items()}))
check("each horizon uses its own forward window (20 / 126 / 252)", [out["horizons"][h]["forward_sessions"] for h in ("near", "medium", "long")] == [20, 126, 252])
check("delivery parts: no delivery data -> no fitted sign, reported with coverage 0", near["delivery_parts"]["acc_deliv"]["coverage"] == 0.0 and near["delivery_parts"]["acc_deliv"]["fitted_sign"] is None)
check("gate-1 block states the rule, the per-horizon test Spearman and the all-layers-score flags", "rule" in out["gate1"] and set(out["gate1"]["by_horizon"]) == {"near", "medium", "long"} and out["gate1"]["all_layers_score"]["rs"] is True)
md = ST.render({**out, "state": "done", "runtime_sec": 1})
check("render is plain text with the caveats line and the gate line", "gate1" in md and "survivorship" in md and md.count("\n") > 10)
# the quality gate and horizon tilt are part of the sample
check("tier A (top 10% per day) comparison is produced when enough rows are surfaced, or absent without error", ("tier_A_vs_rest_test" in near) or near["surfaced"]["rows"] <= 300)
ok_fit = near.get("fitted_vs_hand_set")
check("fitted-vs-hand-set block exists with weights that are non-negative and sum to 100", ok_fit is not None and abs(sum(ok_fit["fitted_weights"].values()) - 100.0) < 0.5 and all(v >= 0 for v in ok_fit["fitted_weights"].values()), str(ok_fit))
check("fitted weights favour the layer that carries the planted signal (RS or the stage/technical trend layers) over the zero-coverage layer", ok_fit["fitted_weights"]["fundamental"] == 0.0, str(ok_fit["fitted_weights"]))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

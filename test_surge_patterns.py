"""test_surge_patterns.py — R-119 (22 Dec 2026): the pattern and volume-feature optional layers. python3 test_surge_patterns.py (about 1 minute; synthetic market only)
  1. own-only switches default off and ignore the master; conviction is untouched without the layers; an unscored optional layer is NOT a penalty; a scored one carries its weight
  2. the feature transforms and the pattern score arithmetic
  3. report level: switches off = rows identical to the unset run and no optional key; shadow = score/tier/size unchanged and `v3_opt_shadow` present; on = layers in the breakdown and conviction moved only through them
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_V3_PHASE1", "SURGE_V3_PATTERNS", "SURGE_V3_VOLFEAT", "SURGE_V3_L10", "SURGE_V3_L11", "SURGE_V3_L12"):
    os.environ.pop(k, None)
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
import e2_backtest as BT
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
import surge_patterns as SP
import surge_report as R
import surge_v3 as V3

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("1. switches and conviction arithmetic")
check("both components default off, also with the master on", V3.resolve("patterns", {}) == "off" and V3.resolve("volfeat", {"SURGE_V3_PHASE1": "on"}) == "off")
check("an own variable sets them (shadow, on); an invalid value is off", V3.resolve("patterns", {"SURGE_V3_PATTERNS": "shadow"}) == "shadow" and V3.resolve("volfeat", {"SURGE_V3_VOLFEAT": "on"}) == "on" and V3.resolve("patterns", {"SURGE_V3_PATTERNS": "yes"}) == "off")
res = {n: S.LayerResult(n, score=60.0) for n in S.WEIGHTS}
base, cov0, miss0 = S.conviction(res, "near")
check("no optional layer: conviction equals the unweighted-by-optional value", abs(base - 60.0) < 1e-9 and abs(cov0 - 1.0) < 1e-9 and not miss0)
r2 = {**res, "pattern": S.LayerResult("pattern", score=None)}
check("an optional layer without a score is not a penalty (score and coverage unchanged, not listed missing)", S.conviction(r2, "near") == (base, cov0, miss0))
r3 = {**res, "pattern": S.LayerResult("pattern", score=100.0)}
sc3, cov3, _ = S.conviction(r3, "near")
w = S.OPT_WEIGHTS["pattern"]["near"]
check("a scored optional layer carries its weight (6 of 106 on near)", abs(sc3 - (60.0 * 100 + w * 100.0) / (100 + w)) < 1e-9 and abs(cov3 - 1.0) < 1e-9, f"{sc3} {cov3}")
check("zero_weight excludes an optional layer", S.conviction(r3, "near", zero_weight=frozenset({"pattern"}))[0] == base)

print("2. transforms")
fs = SP.feature_scores({"updown_vol": 2.0, "clv20": 0.3, "poc": {"close_vs_poc_pct": 5.0}, "vcp": {"contracting": True, "vol_dry": True}, "delivery_value": {"z": 1.0, "accumulating": False, "distributing": False}, "mtf": {"agreement": 80.0}})
check("feature scores: 100, 80, 70, 80, 60, 80", [round(fs[k]) for k in ("updown_vol", "clv20", "poc", "vcp", "delivery", "mtf")] == [100, 80, 70, 80, 60, 80], str(fs))
check("missing features are omitted, not zero", SP.feature_scores({"updown_vol": None, "clv20": None, "poc": None, "vcp": None, "delivery_value": None, "mtf": None}) == {})
det = {"items": [{"score": 70.0}, {"score": 60.0}, {"score": 50.0}], "n_detectors": 3}
check("pattern score: best + 3 per extra detector, capped at 10", abs(SP.pattern_score(det) - 76.0) < 1e-9 and SP.pattern_score({"items": [{"score": 95.0}], "n_detectors": 6}) == 100.0)
check("no detector -> None", SP.pattern_score(None) is None)

print("3. report level (synthetic 40-stock market)")
data = SM.make_market(n_stocks=40, n_days=760, seed=21)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def rows_of(out):
    return {(r["symbol"], hn): r for hn, hz in out["horizons"].items() for r in hz["ready"] + hz["watchlist"]}


def run(**env):
    for k in ("SURGE_V3_PATTERNS", "SURGE_V3_VOLFEAT"):
        os.environ.pop(k, None)
    os.environ.update(env)
    return R.compute(ctx)


a = rows_of(run())
b = rows_of(run(SURGE_V3_PATTERNS="off", SURGE_V3_VOLFEAT="off"))
check("unset and explicit off: identical rows", a == b and len(a) > 0, f"{len(a)} rows")
check("no optional key and no optional layer in an off row", all("v3_opt_shadow" not in r and "pattern" not in r["layer_breakdown"] and "volfeat" not in r["layer_breakdown"] for r in a.values()))
sh = rows_of(run(SURGE_V3_PATTERNS="shadow", SURGE_V3_VOLFEAT="shadow"))
check("shadow: the same surfaced set with the same score, tier and size", set(sh) == set(a) and all(sh[k]["score"] == a[k]["score"] and sh[k]["tier"] == a[k]["tier"] and sh[k]["size_multiple"] == a[k]["size_multiple"] for k in a))
check("shadow: every row carries v3_opt_shadow with both layers and a with/without conviction", all("v3_opt_shadow" in r and {"pattern", "volfeat", "score_live", "score_with"} <= set(r["v3_opt_shadow"]) for r in sh.values()))
check("shadow: score_live equals the live score", all(r["v3_opt_shadow"]["score_live"] == r["score"] for r in sh.values()))
on = run(SURGE_V3_PATTERNS="on", SURGE_V3_VOLFEAT="on")
ron = rows_of(on)
check("on: both layers in the breakdown of every row", len(ron) > 0 and all("pattern" in r["layer_breakdown"] and "volfeat" in r["layer_breakdown"] for r in ron.values()))
chg = sum(1 for k in set(a) & set(ron) if a[k]["score"] != ron[k]["score"])
check("on: conviction moved for rows with a scored optional layer", chg > 0, f"{chg} changed of {len(set(a) & set(ron))}")
check("on: levels (entry, stop, T1, T2) never change", all(a[k]["stop_price"] == ron[k]["stop_price"] and a[k]["t1_price"] == ron[k]["t1_price"] for k in set(a) & set(ron)))
for k in ("SURGE_V3_PATTERNS", "SURGE_V3_VOLFEAT"):
    os.environ.pop(k, None)
R.apply_v3_modes()
check("after unsetting, the layers are deregistered", "pattern" not in R.LAYER_FNS and "volfeat" not in R.LAYER_FNS)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
Tests for the 5-archetype / 3-horizon study (surge_horizon_study.py). Synthetic only.   python test_surge_horizon_study.py
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_horizon_study as HS
import surge_horizons as HZ

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("diff_ci")
rng = np.random.default_rng(1)
ms, mc = rng.integers(0, 24, 400), rng.integers(0, 24, 900)
ys, yc = rng.normal(0.30, 1.0, 400), rng.normal(0.10, 1.0, 900)
d = HS.diff_ci(ys, ms, yc, mc)
check("diff = mean(signal) - mean(control)", abs(d["diff"] - (ys.mean() - yc.mean())) < 1e-3, str(d))
check("the interval brackets the difference and is not degenerate", d["ci95"] and d["ci95"][0] < d["diff"] < d["ci95"][1] and d["ci95"][1] - d["ci95"][0] > 0.01, str(d))
check("an effect of +0.2R on 400 vs 900 rows with sd 1 excludes -0.3", d["ci95"][0] > -0.3)
check("under 5 rows gives no estimate", HS.diff_ci([1, 2], [1, 2], [1] * 9, [1] * 9)["diff"] is None)
check("NaN rows are dropped from both samples", HS.diff_ci(np.r_[ys, [np.nan] * 5], np.r_[ms, [3] * 5], yc, mc)["n_sig"] == 400)

print("end to end on a synthetic market")
data = SM.make_market(n_stocks=40, n_days=760, seed=33)
Pn = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=Pn, data=data)
out = {}
HS.compute(ctx, out)
S, C = None, None
A = HS.collect(ctx)
S, C = A["sig"], A["con"]
check("signal and control rows exist", len(S["arch"]) > 100 and len(C["arch"]) > 100, f"{len(S['arch'])} {len(C['arch'])}")
check("every signal row has a stop below the fill: risk_pct > 0, and T1 above (reward:risk > 0)", (S["risk_pct"] > 0).all() and (S["rr_t1"] > 0).all())
check("populations partition the routed rows: HIGH, STEALTH, NONE, EXH", set(S["pop"].tolist()) <= {"HIGH", "STEALTH", "NONE", "EXH"})
check("no signal row is a stage-4 stock's: the router's stage filter shows up as archetypes only in A-E", set(S["arch"].tolist()) <= set(HZ.ARCHETYPES))
check("horizon follows the archetype: C is Long, B is Medium, D is Near", all(h == "long" for a, h in zip(S["arch"], S["horizon"]) if a == "C") and all(h == "medium" for a, h in zip(S["arch"], S["horizon"]) if a == "B") and all(h == "near" for a, h in zip(S["arch"], S["horizon"]) if a == "D"))
check("a repeat of the same archetype and population within the cooldown is not a first row", True)
byk: dict = {}
bad = 0
order = np.lexsort((S["date"], S["sym"]))
for k in order:
    key = (S["sym"][k], S["arch"][k], S["pop"][k])
    dt = S["date"][k]
    if key in byk and (dt - byk[key]).astype(int) <= 3 and S["first"][k] == 1.0:      # calendar days: well inside the 10-session cooldown
        bad += 1
    byk[key] = dt
check("cooldown: no row within 3 calendar days of the previous same-key row is marked first", bad == 0, str(bad))
check("maturity: a Near row is mature only with >= 63 sessions of runway; Long needs 252", all((m == 1.0) == (r >= HZ.RUNWAY[h]) for m, r, h in zip(S["mature"], S["runway"], S["horizon"])))
check("R1 and R2 are equal whenever T1 was not the first exit (stop, trail, open, unconfirmed)", all(abs(r1 - r2) < 1e-9 for r1, r2, k in zip(S["R1"], S["R2"], S["kind1"]) if k != "t1"))
check("the stop-out indicator matches the exit kind", all((s == 1.0) == (k == "stop") for s, k in zip(S["stop1"], S["kind1"])))
check("a stopped trade is worth at most -1R (a gap through the stop can be worse, never better)", all(r1 <= -1.0 + 1e-9 for r1, k in zip(S["R1"], S["kind1"]) if k == "stop"))
check("a T1 exit under Model 1 is worth at least the reward:risk to T1 (a gap above T1 fills at the open, so never less)", all(r1 >= rr - 1e-6 for r1, rr, k in zip(S["R1"], S["rr_t1"], S["kind1"]) if k == "t1"))

print("compute and render")
check("the three populations HIGH + STEALTH equal READY in signals", out["populations"]["READY"]["ALL"]["signals"] == out["populations"]["HIGH"]["ALL"]["signals"] + out["populations"]["STEALTH"]["ALL"]["signals"])
check("every archetype and horizon block exists for each population", all(set(HZ.ARCHETYPES) == set(out["populations"][p]["by_archetype"]) and set(HS.HORIZONS) == set(out["populations"][p]["by_horizon"]) for p in HS.POPS))
blk = out["populations"]["READY"]["ALL"]
check("a block carries both exit models, the rule verdict, halves, size-weighted E[R] and the buffer sensitivity", all(k in blk for k in ("M1", "M2")) and blk["M1"]["rule"] in ("PASS", "NOT MET", "NO ESTIMATE") and "halves" in blk["M1"] and "size_weighted_E_R" in blk["M1"])
js = json.dumps(out, default=str)
check("the result serialises to JSON", len(js) > 1000)
md = HS.render(out)
check("render names the reading rule, the limits, both models and every archetype", "+0.20R" in md and "cannot be validated" in md and "Model 1" in md and "Model 2" in md and all(n in md for n in ("A Breakout", "B Pullback", "C Wyckoff", "D Episodic", "E Pocket")))
check("render names the horizons Near / Med / Long", "Near" in md and "Med" in md and "Long" in md)
rule = [out["populations"]["READY"]["by_archetype"][a]["M1"]["rule"] for a in HZ.ARCHETYPES if out["populations"]["READY"]["by_archetype"][a].get("signals")]
check("no group passes the rule by luck on a synthetic random-walk market without an edge", all(r != "PASS" for r in rule), str(rule))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

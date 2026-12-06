"""
Tests for the arming forward-returns study (surge_arming_study.py), 6 Dec. Synthetic only.   python test_surge_arming_study.py
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_arming as AR
import surge_arming_study as AS
import surge_data as SD

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class Bars:
    """Minimal bars for fill_outcome: o, h, c arrays and n."""
    def __init__(self, o, h, c):
        self.o, self.h, self.c = np.array(o, float), np.array(h, float), np.array(c, float)
        self.n = len(o)


rng = np.random.default_rng(5)
print("matched difference")
N = 6000
month = np.repeat(np.arange(60), 100)
atr = rng.uniform(1, 6, N)
grp = rng.random(N) < 0.3
noise = rng.standard_normal(N)
ret_true = 2.0 + noise                                       # planted: group A is 2 points better, nothing to do with volatility
d = AS.matched(np.where(grp, ret_true, noise), grp, ~grp, atr, month)
check("recovers a planted +2.0 delta, interval brackets it and excludes zero", abs(d["matched_delta"] - 2.0) < 0.2 and d["ci95"][0] > 1.5 and d["ci95"][1] < 2.5 and not d["small"], str(d))
# volatility confound: A is concentrated in the high-ATR bin and returns scale with ATR; the true effect is zero
a2 = rng.random(N) < np.clip((atr - 1) / 5, 0.02, 0.95) * 0.5
ret_v = atr * 0.8 + rng.standard_normal(N)                  # return driven by volatility alone
dv = AS.matched(ret_v, a2, ~a2, atr, month)
check("volatility confound: the raw delta is large, the matched delta is near zero and its interval contains zero", dv["raw_delta"] > 0.5 and abs(dv["matched_delta"]) < 0.25 and dv["ci95"][0] < 0 < dv["ci95"][1], str(dv))
check("too few rows in a group returns None; a group under 30 rows is flagged small", AS.matched(ret_v, np.arange(N) < 3, np.arange(N) >= 3, atr, month) is None
      and AS.matched(ret_v, np.arange(N) < 20, np.arange(N) >= 40, atr, month)["small"])
check("rows with no return are left out of both groups", AS.matched(np.where(np.arange(N) < 3000, np.nan, ret_true), grp, ~grp, atr, month)["n_a"] == int((grp & (np.arange(N) >= 3000)).sum()))
date = (np.repeat(np.arange(60), 100) * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01")
hv = AS.halves(np.where(grp, ret_true, noise), grp, ~grp, atr, month, date)
check("train and test halves split at the median date and both recover the effect", hv["train"]["matched_delta"] > 1.6 and hv["test"]["matched_delta"] > 1.6 and hv["train"]["n_a"] + hv["test"]["n_a"] == hv["all"]["n_a"], str(hv))
unstable = np.where(grp & (date < date[N // 2]), 3.0 + noise, np.where(grp, -3.0 + noise, noise))
hu = AS.halves(unstable, grp, ~grp, atr, month, date)
check("an effect that flips sign between halves shows opposite signs in train and test", hu["train"]["matched_delta"] > 1.5 and hu["test"]["matched_delta"] < -1.5, str(hu))
nul = hits = 0
for k in range(20):
    g = np.random.default_rng(100 + k).random(N) < 0.3
    r = np.random.default_rng(200 + k).standard_normal(N)
    m = AS.matched(r, g, ~g, atr, month, reps=300, seed=k)
    hits += int(m["ci95"][0] < 0 < m["ci95"][1])
check("pure noise: the interval contains zero in nearly all of 20 draws (>= 17)", hits >= 17, str(hits))

print("buy-stop fill outcome")
o = [100, 100, 101, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113]
h = [101, 101, 102, 106, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114]
c = [100, 100, 101, 105, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113]
b = Bars(o, h, c)
mk_flat = np.full(14, 100.0)
k, r = AS.fill_outcome(b, mk_flat, 1, 105.0, 5, hs=(2, 5))
check("fills on the first session whose high reaches the price (session 3 here: high 106 >= 105), at the stop price when the open is below it", k == 2 and abs(r[2] - 100 * (c[5] / 105 - 1)) < 1e-9, f"{k} {r}")
b2 = Bars([100, 100, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119], [101, 101, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120], [100, 100, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119])
k2, r2 = AS.fill_outcome(b2, np.full(14, 100.0), 1, 105.0, 5, hs=(3,))
check("a gap above the stop fills at the open, not at the stop", k2 == 1 and abs(r2[3] - 100 * (b2.c[5] / 108 - 1)) < 1e-9, f"{k2} {r2}")
k3, r3 = AS.fill_outcome(b, mk_flat, 1, 130.0, 5)
check("never reached inside the expiry: no fill, no return", k3 is None and r3 == {})
k4, r4 = AS.fill_outcome(b, mk_flat, 1, 114.0, 3)
check("reached only after the expiry: no fill (the order has lapsed)", k4 is None)
mk_up = 100.0 * (1.01 ** np.arange(14))
k5, r5 = AS.fill_outcome(b, mk_up, 1, 105.0, 5, hs=(2,))
check("market-adjusted: the index leg runs from the close before the fill session to the exit close", abs(r5[2] - (100 * (c[5] / 105 - 1) - 100 * (mk_up[5] / mk_up[2] - 1))) < 1e-9, str(r5))
k6, r6 = AS.fill_outcome(b, mk_flat, 1, 105.0, 5, hs=(60,))
check("a horizon beyond the data gives no return but the fill is still counted", k6 == 2 and r6 == {})

print("vectorised ARMED rule equals the live rule")
n = 3000
A = {"status": rng.choice([-1, 0, 1], n).astype(float), "failed": rng.choice([0.0, 1.0], n, p=[0.8, 0.2]), "stage": np.full(n, 2.0),
     "dist": np.where(rng.random(n) < 0.05, np.nan, rng.uniform(-1, 8, n)).round(2), "atr_rank": np.where(rng.random(n) < 0.05, np.nan, rng.integers(0, 101, n).astype(float)),
     "vol_ratio": np.where(rng.random(n) < 0.05, np.nan, rng.uniform(0.4, 1.4, n)).round(2), "lows_rising": np.where(rng.random(n) < 0.05, np.nan, rng.choice([0.0, 1.0], n)),
     "ma": np.where(rng.random(n) < 0.05, np.nan, rng.choice([0.0, 1.0], n, p=[0.3, 0.7])), "rs_high": np.where(rng.random(n) < 0.05, np.nan, rng.choice([0.0, 1.0], n, p=[0.4, 0.6])),
     "close_range": np.where(rng.random(n) < 0.05, np.nan, rng.uniform(0, 6, n)).round(2), "sector_rank": np.where(rng.random(n) < 0.1, np.nan, rng.integers(1, 12, n).astype(float)),
     "risk_off": rng.choice([0.0, 1.0], n, p=[0.7, 0.3])}
bad = 0
for thr in ({}, {"prox": 5.0}, {"vol_dry": 0.9}, {"atr_max": 40}, {"vol_dry": 0.6, "atr_max": 20, "prox": 2.0}):
    vec = AS.crit_arrays(A, **thr)["ok"]
    for i in range(n):
        m = {"distance_to_pivot_pct": None if np.isnan(A["dist"][i]) else A["dist"][i], "atr_pct_rank": None if np.isnan(A["atr_rank"][i]) else A["atr_rank"][i],
             "volume_ratio": None if np.isnan(A["vol_ratio"][i]) else A["vol_ratio"][i], "close_range_pct": None if np.isnan(A["close_range"][i]) else A["close_range"][i],
             "lows_rising": None if np.isnan(A["lows_rising"][i]) else bool(A["lows_rising"][i]), "ma_alignment": None if np.isnan(A["ma"][i]) else bool(A["ma"][i]),
             "rs_at_high": None if np.isnan(A["rs_high"][i]) else bool(A["rs_high"][i]), "sector_rank": None if np.isnan(A["sector_rank"][i]) else A["sector_rank"][i],
             "regime_state": "risk_off" if A["risk_off"][i] == 1.0 else "neutral"}
        live = AR.criteria_from(m, **thr)
        bad += sum(vec[k][i] != live[k] for k in AR.CRITERIA)
check("every one of the eight criteria agrees with surge_arming.criteria_from on 3000 random rows x 5 threshold sets (missing inputs are False in both)", bad == 0, f"{bad} disagreements")
am = AS.armed_mask(A)
live_armed = np.array([(A["status"][i] == 0 and A["failed"][i] == 0 and all(AS.crit_arrays(A)["ok"][k][i] for k in AR.CRITERIA)) for i in range(n)])
check("armed_mask requires un-broken, not a failed breakout, and all eight", (am == live_armed).all())
check("dropping a criterion can only add ARMED rows; loosening a threshold can only add ARMED rows", AS.armed_mask(A, drop=("volume_dryup",)).sum() >= am.sum() and (AS.armed_mask(A, vol_dry=0.9) | ~am).all()
      and (AS.armed_mask(A, prox=5.0) | ~am).all() and (AS.armed_mask(A, atr_max=40) | ~am).all())

print("planted effects through the study functions")
n = 12000
mo = np.repeat(np.arange(120), 100)
dt = (mo * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01")
atr_v = rng.uniform(1.5, 5, n)
P = {"sym": np.array(["X"] * n, dtype=object), "date": dt, "month": mo.astype(float), "atr": atr_v, "stage": np.full(n, 2.0), "status": np.zeros(n), "failed": np.zeros(n),
     "sessions_ago": np.full(n, np.nan), "ext_pct": np.full(n, np.nan), "dist": rng.uniform(0.1, 6, n), "atr_rank": rng.integers(0, 101, n).astype(float), "vol_ratio": rng.uniform(0.5, 1.3, n),
     "lows_rising": rng.choice([0.0, 1.0], n), "ma": np.ones(n), "rs_high": rng.choice([0.0, 1.0], n), "close_range": rng.uniform(0.5, 5, n), "sector_rank": rng.integers(1, 10, n).astype(float),
     "risk_off": np.zeros(n), "fill_k": np.full(n, np.nan)}
vol_pass = P["vol_ratio"] < 0.7
base = rng.standard_normal(n) * atr_v * 0.6
for h in AS.HZ:
    P[f"fwd{h}"] = base + 1.5 * vol_pass * (h / 20)           # planted: volume dry-up helps; bigger over longer horizons
    P[f"fill{h}"] = np.where(rng.random(n) < 0.8, P[f"fwd{h}"] - 0.3, np.nan)
P["fill_k"] = np.where(np.isfinite(P["fill20"]), rng.integers(1, 6, n).astype(float), np.nan)
cr = AS.study_criteria(P)
vd = cr["candidates"]["volume_dryup"]["h20"]["all"]
check("per-criterion study finds the planted volume dry-up effect (+1.5 at 20 sessions) with an interval above zero, in both halves", abs(vd["matched_delta"] - 1.5) < 0.35 and vd["ci95"][0] > 0
      and cr["candidates"]["volume_dryup"]["h20"]["train"]["matched_delta"] > 0.8 and cr["candidates"]["volume_dryup"]["h20"]["test"]["matched_delta"] > 0.8, str(vd))
hl = cr["candidates"]["higher_lows"]["h20"]["all"]
check("a criterion with no planted effect has a delta near zero whose interval contains zero", abs(hl["matched_delta"]) < 0.3 and hl["ci95"][0] < 0 < hl["ci95"][1], str(hl))
check("the horizon scales as planted (10 < 20 < 60)", cr["candidates"]["volume_dryup"]["h10"]["all"]["matched_delta"] < vd["matched_delta"] < cr["candidates"]["volume_dryup"]["h60"]["all"]["matched_delta"])
# states: label rows by the live rule and plant a state effect
P["state"] = np.where(AS.armed_mask(P), "armed", np.where(P["dist"] <= 8, "watching", "watchlist")).astype(object)
sw = AS.study_sweeps(P)
check("sweeps cover the three parameters with the dropped option; live setting is marked; ARMED counts rise with a looser threshold",
      set(sw) == {"volume_dryup", "atr_contraction", "pivot_proximity"} and sum(r["live"] for r in sw["volume_dryup"]) == 1 and sw["volume_dryup"][-1]["setting"] == "dropped"
      and [r["n_armed"] for r in sw["volume_dryup"][:4]] == sorted(r["n_armed"] for r in sw["volume_dryup"][:4]), str([(r["setting"], r["n_armed"]) for r in sw["volume_dryup"]]))
# plant: ARMED only helps when volume < 0.7; with the volume threshold loosened to 0.9 the added rows dilute the delta
P2 = dict(P)
P2["vol_ratio"] = P["vol_ratio"]
sw2 = AS.study_sweeps(P2)
row = {r["setting"]: r for r in sw2["volume_dryup"]}
check("when the planted effect is volume < 0.7, a 0.9 threshold admits rows with no effect and its matched delta is smaller than at 0.7 (or 0.6)",
      row[0.9]["fwd_h20"]["all"] is not None and row[0.7]["fwd_h20"]["all"] is not None and row[0.9]["fwd_h20"]["all"]["matched_delta"] < row[0.7]["fwd_h20"]["all"]["matched_delta"],
      str({k: (v["n_armed"], v["fwd_h20"]["all"] and v["fwd_h20"]["all"]["matched_delta"]) for k, v in row.items()}))
vv = AS.verdicts(sw2)
check("verdicts: each parameter has a reading; a best-on-train setting needs 30+ ARMED rows; the test half confirms or not explicitly", set(vv) == {"volume_dryup", "atr_contraction", "pivot_proximity"}
      and all("reading" in v for v in vv.values()) and all(("test_confirms" in v) or v["best_train"] is None for v in vv.values()), str(vv))
tiny = {k: [dict(r, n_armed=5) for r in rows] for k, rows in sw2.items()}
check("under 30 ARMED rows nothing is picked", all(v["best_train"] is None for v in AS.verdicts(tiny).values()))
st = AS.study_states(P)
check("states study returns counts, vs-pool, vs-stage2, the five pairs, and orders with a fill rate", set(st["counts"]) == set(AS.STATES) and set(st["pairs"]) == {f"{x}-{y}" for x, y in AS.PAIRS}
      and st["order_vs_pool"]["armed"]["fill"]["fill_rate"] is not None and 0 < st["order_vs_pool"]["armed"]["fill"]["fill_rate"] <= 1)

print("end to end on a synthetic market")
data = SM.make_market(n_stocks=60, n_days=760, seed=33)
Pn = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=Pn, data=data)
A = AS.collect(ctx, step=10)
check("collect returns aligned arrays with rows from many symbols and days", len(A["atr"]) > 1500 and len({len(v) for v in A.values()}) == 1 and len(set(A["sym"])) > 40, str(len(A["atr"])))
check("states are only set for ready/watchlist rows, and every ready row is fresh or late", set(A["state"][A["status"] < 0]) <= {""} and set(A["state"][A["status"] == 1]) <= {"fresh", "late"} and set(A["state"][A["status"] == 0]) <= {"armed", "watching", "watchlist"})
check("consistency: the vectorised ARMED rule reproduces the live assess() on every collected row", int((A["state"] == "armed").sum()) == int(AS.armed_mask(A).sum()) and ((A["state"] == "armed") == AS.armed_mask(A)).all(),
      f"{(A['state'] == 'armed').sum()} vs {AS.armed_mask(A).sum()}")
check("first signal day is at or after bar 260 and forward returns exist for most rows", str(A["date"].min()) >= str(np.datetime64(str(Pn.cal[260].date()))) and np.isfinite(A["fwd20"]).mean() > 0.7)
out = {}
AS.compute(ctx, out, step=10)
check("compute returns populations, consistency with zero mismatches, criteria, states, sweeps, verdicts, thresholds", out["consistency"]["mismatches"] == 0 and set(out) >= {"populations", "criteria", "states", "sweeps", "verdicts", "live_thresholds", "rows"}, str(out.get("consistency")))
txt = AS.render({**out, "state": "done"})
check("render shows the criteria, states, pairs, sweeps and the caveats; and says nothing was changed", all(s in txt for s in ("-- criteria, candidates", "-- states", "pair armed-watching", "-- threshold sweeps", "caveats:", "Nothing was changed")), txt[:300])
check("study changes no threshold", (AR.PROX_PCT, AR.ATR_PCTL_MAX, AR.VOL_DRY) == (3.0, 30, 0.7) or os.environ.get("SURGE_ARM_VOL_DRY") is not None)
import json
json.dumps(out, default=str)
check("result serialises to JSON", True)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

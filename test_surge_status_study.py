"""
Tests for the status forward-returns study (surge_status_study.py). Synthetic only.   python test_surge_status_study.py
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_arming as AR
import surge_data as SD
import surge_status_study as ST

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
    def __init__(self, o, h, l, c):
        self.o, self.h, self.l, self.c = (np.array(x, float) for x in (o, h, l, c))
        self.n = len(o)


rng = np.random.default_rng(5)


def flat(n, px=100.0):
    return Bars([px] * n, [px + 0.5] * n, [px - 0.5] * n, [px] * n)


print("simulate: hand-built trades (fill 100, stop 95, so R = 5)")
b = flat(30)
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("nothing happens: held to the time exit, R = (close - fill) / 5 = 0, no target touched, not stopped", r["R"] == 0.0 and r["r1"] == r["r2"] == r["r3"] == 0.0 and r["stopped"] == 0.0, str(r))
check("MAE is the lowest low (99.5) against the fill: -0.5%, -0.1R; stop distance 5%", abs(r["mae_pct"] + 0.5) < 1e-9 and abs(r["mae_R"] + 0.1) < 1e-9 and abs(r["unit_pct"] - 5.0) < 1e-9, str(r))
b = flat(30)
b.h[4], b.h[6], b.h[9] = 106.0, 111.0, 116.0
b.c[21] = 112.0                                              # last session of a trade entered in session 2 with h = 20 is 21
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("highs of 106 / 111 / 116 touch +1R, +2R, +3R in order; exit at the close 112 = +2.4R", r["r1"] == r["r2"] == r["r3"] == 1.0 and abs(r["R"] - 2.4) < 1e-9, str(r))
b = flat(30)
b.l[5] = 94.0
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("a low of 94 on session 5 stops the trade at the stop price: R = -1, stopped", r["stopped"] == 1.0 and abs(r["R"] + 1.0) < 1e-9, str(r))
check("MAE of a stopped trade runs to the stop bar: -6% and -1.2R", abs(r["mae_pct"] + 6.0) < 1e-9 and abs(r["mae_R"] + 1.2) < 1e-9, str(r))
b = flat(30)
b.h[4], b.l[4] = 106.0, 94.0
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("a bar that touches both the stop and +1R: the STOP wins (r1 = 0, stopped)", r["stopped"] == 1.0 and r["r1"] == 0.0, str(r))
b = flat(30)
b.h[3], b.l[5] = 106.0, 94.0
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("+1R touched on an earlier bar than the stop: r1 = 1 and the trade still ends at the stop", r["r1"] == 1.0 and r["stopped"] == 1.0 and abs(r["R"] + 1.0) < 1e-9, str(r))
b = flat(30)
b.o[6], b.h[6], b.l[6], b.c[6] = 90.0, 91.0, 89.0, 90.0
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("a gap down through the stop exits at the open (90): R = -2", abs(r["R"] + 2.0) < 1e-9 and r["stopped"] == 1.0, str(r))
b = flat(30)
b.l[2] = 94.0
r = ST.simulate(b, 2, 100.0, 95.0, 20)
check("a stop touched on the entry session itself counts (conservative): R = -1", r["stopped"] == 1.0 and abs(r["R"] + 1.0) < 1e-9, str(r))
check("window past the data: None; stop not below the fill: None; NaN stop: None", ST.simulate(flat(15), 2, 100.0, 95.0, 20) is None and ST.simulate(flat(30), 2, 100.0, 100.0, 20) is None
      and ST.simulate(flat(30), 2, 100.0, float("nan"), 20) is None)

print("simulate against an independent bar-by-bar reference, 400 random trades")
def ref(b, k0, fill, stop, h):
    unit, last = fill - stop, k0 + h - 1
    touched = {1: None, 2: None, 3: None}
    mae, exit_px, stopped, end = fill, None, 0.0, last
    for k in range(k0, last + 1):
        mae = min(mae, b.l[k])
        hit_stop = b.l[k] <= stop
        for n in (1, 2, 3):
            if touched[n] is None and b.h[k] >= fill + n * unit and not hit_stop:
                touched[n] = k
        if hit_stop:
            exit_px, stopped, end = (stop if k == k0 else min(b.o[k], stop)), 1.0, k
            break
    if exit_px is None:
        exit_px = b.c[last]
    return {"R": (exit_px - fill) / unit, "stopped": stopped, "r1": float(touched[1] is not None), "r2": float(touched[2] is not None), "r3": float(touched[3] is not None), "mae_R": (mae - fill) / unit}
bad = 0
for _ in range(400):
    n = 60
    c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
    o = np.concatenate([[100.0], c[:-1]]) * (1 + rng.normal(0, 0.004, n))
    hh = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n)))
    ll = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n)))
    bb = Bars(o, hh, ll, c)
    k0 = int(rng.integers(5, 30))
    fill = float(o[k0])
    stop = fill * (1 - rng.uniform(0.02, 0.1))
    a, rf = ST.simulate(bb, k0, fill, stop, 20), ref(bb, k0, fill, stop, 20)
    if a is None or any(abs(a[k] - rf[k]) > 1e-9 for k in rf):
        bad += 1
check("vectorised simulation equals the bar-by-bar reference on every trial (R, stopped, +1/2/3R, MAE)", bad == 0, f"{bad} mismatches")

print("fill_order and forward_signal")
b = Bars([100, 100, 100, 100, 100, 100], [101, 101, 103, 101, 101, 101], [99] * 6, [100] * 6)
check("buy-stop 102 fills on the first session whose high reaches it, at the stop price", ST.fill_order(b, 0, 102.0, 5) == (2, 102.0))
b2 = Bars([100, 100, 105, 100], [101, 101, 106, 101], [99, 99, 104, 99], [100, 100, 105, 100])
check("a gap above the stop fills at the open", ST.fill_order(b2, 0, 102.0, 5) == (2, 105.0))
check("never reached inside the expiry: (None, None); expiry limits the search; NaN or zero price: (None, None)", ST.fill_order(b, 0, 102.0, 1) == (None, None) and ST.fill_order(b, 0, 150.0, 5) == (None, None)
      and ST.fill_order(b, 0, float("nan")) == (None, None) and ST.fill_order(b, 0, 0.0) == (None, None))
n = 40
c = np.linspace(100, 140, n)
b = Bars(c - 0.2, c + 1, c - 1, c)
mk = np.linspace(1000, 1100, n)
fw, mae = ST.forward_signal(b, mk, 5, 20)
exp_fw = 100 * (b.c[25] / b.o[6] - 1) - 100 * (mk[25] / mk[5] - 1)
check("forward return = next open -> close of j+20 minus the index from the close of j to j+20", abs(fw - exp_fw) < 1e-9, f"{fw} {exp_fw}")
check("MAE = lowest low of j+1..j+20 against the next open", abs(mae - 100 * (b.l[6:26].min() / b.o[6] - 1)) < 1e-9)
check("incomplete window: NaN", np.isnan(ST.forward_signal(b, mk, 30, 20)[0]))

print("statistics")
N = 6000
month = np.repeat(np.arange(60), 100)
date = (month * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01")
y = rng.normal(0.5, 1.0, N)
m = ST.mean_ci(y, month)
check("mean_ci: mean near 0.5, interval brackets it and is narrow", abs(m["mean"] - 0.5) < 0.05 and m["ci95"][0] < 0.5 < m["ci95"][1] and m["ci95"][1] - m["ci95"][0] < 0.2, str(m))
check("mean_ci: under 5 finite rows gives no estimate; NaNs are skipped", ST.mean_ci([1, 2, np.nan], [1, 1, 1])["mean"] is None and ST.mean_ci(np.where(np.arange(N) < 3000, np.nan, y), month)["n"] == 3000)
A = {"month": month, "date": date, "atr": np.full(N, 2.0)}
win = rng.random(N) < 0.40
R = np.where(win, 2.5, -1.0)
for p in ("m", "c", "l"):
    A[f"{p}_R"] = R.copy()
    A[f"{p}_r1"], A[f"{p}_r2"], A[f"{p}_r3"] = np.where(win, 1.0, 0.0), np.where(win, 1.0, 0.0), np.where(win & (rng.random(N) < 0.5), 1.0, 0.0)
    A[f"{p}_stopped"] = np.where(win, 0.0, 1.0)
    A[f"{p}_mae_R"], A[f"{p}_mae_pct"], A[f"{p}_unit_pct"] = np.where(win, -0.3, -1.0), np.where(win, -1.0, -4.0), np.full(N, 4.0)
    A[f"{p}_ret_pct"], A[f"{p}_hold"] = np.where(win, 10.0, -4.0), np.where(win, 20.0, 8.0)
mid = np.sort(date)[N // 2]
rb = ST.r_block(A, "m", np.ones(N, bool), mid)
check("40% winners at +2.5R and 60% losers at -1R: payoff 2.5, expectancy +0.4R (the owner's point: a 40% hit rate pays when winners are 2.5R)", abs(rb["payoff"] - 2.5) < 1e-9 and abs(rb["expectancy_R"]["mean"] - 0.4) < 0.04, str(rb["payoff"]) + str(rb["expectancy_R"]))
check("win rate about 40%; break-even win rate = 1 / (1 + payoff) = 0.286; +2R rate about the win rate; stopped about 60%", abs(rb["win_rate"]["p"] - 0.4) < 0.03 and abs(rb["breakeven_win_rate"] - 0.286) < 0.001
      and abs(rb["reach_2R"]["p"] - rb["win_rate"]["p"]) < 1e-9 and abs(rb["stopped"]["p"] - 0.6) < 0.03, str(rb["breakeven_win_rate"]))
check("+3R share is about half of the +2R share; MAE means as planted", 0.4 < rb["reach_3R"]["p"] / rb["reach_2R"]["p"] < 0.6 and abs(rb["mae_R"]["median"] + 1.0) < 1e-9)
check("mean % return per trade and mean hold are reported (0.4 x 10% - 0.6 x 4% = 1.6%; 0.4 x 20 + 0.6 x 8 = 12.8 sessions)", abs(rb["ret_pct_mean"] - 1.6) < 0.2 and abs(rb["hold_mean"] - 12.8) < 0.5, str((rb["ret_pct_mean"], rb["hold_mean"])))
check("fewer than 5 trades: no payoff, no expectancy", ST.r_block(A, "m", np.arange(N) < 3, mid)["payoff"] is None)
grp = rng.random(N) < 0.3
A["m_R"] = np.where(grp, rng.normal(0.5, 1.0, N), rng.normal(0.0, 1.0, N))
A["c_R"] = np.where(grp, rng.normal(0.0, 1.0, N), rng.normal(0.0, 1.0, N))
d = ST.delta_R(A, "m", grp, "c", ~grp)
check("delta_R recovers a planted +0.5R and its interval excludes zero, both halves positive", abs(d["all"]["delta"] - 0.5) < 0.1 and d["all"]["ci95"][0] > 0 and d["train"]["delta"] > 0 and d["test"]["delta"] > 0, str(d["all"]))
hm = ST.half_means(y, np.ones(N, bool), month, date, mid)
check("half_means: train and test means both near 0.5", abs(hm["train"]["mean"] - 0.5) < 0.1 and abs(hm["test"]["mean"] - 0.5) < 0.1)

print("verdict: the owner's three cases")
def fake(delta, ci, tr, te, payoff, exp):
    return {"all": {"matched_delta": delta, "ci95": ci}, "train": {"matched_delta": tr}, "test": {"matched_delta": te}}, {"as_traded": {"payoff": payoff, "expectancy_R": {"mean": exp}}}
ks = ("READY", "LATE", "WATCHING", "WATCHLIST", "FUNNEL", "BROKEN_OUT", "UNBROKEN")
cases = {"READY": fake(1.8, [0.6, 3.0], 1.5, 2.0, 2.4, 0.3), "LATE": fake(0.1, [-0.9, 1.1], 0.3, -0.1, 1.1, 0.0), "WATCHING": fake(-1.5, [-2.5, -0.5], -1.0, -2.0, 1.0, -0.2),
         "WATCHLIST": fake(0.8, [0.2, 1.4], 0.5, 1.1, 2.5, 0.1), "FUNNEL": fake(1.4, [-0.2, 3.0], 1.0, 1.8, 2.3, 0.2), "BROKEN_OUT": fake(None, None, None, None, None, None), "UNBROKEN": fake(0.2, [-1, 1], 0.1, 0.3, 1.0, 0.0)}
fwd = {"buckets": {k: {"vs_universe": cases[k][0]} for k in ks}}
trd = {"buckets": {k: cases[k][1] for k in ks}}
v = ST.verdict(fwd, trd)
check("delta above 1 pp and payoff above 2: meets the owner's edge rule", v["READY"]["meets_owner_rule"] is True and "meets" in v["READY"]["reading"])
check("interval includes zero: indistinguishable from the control (the 'noise' case)", v["LATE"]["meets_owner_rule"] is False and "indistinguishable" in v["LATE"]["reading"])
check("interval below zero: below the control", "below the control" in v["WATCHING"]["reading"])
check("positive with the interval excluding zero but under 1 pp: above the control, below the rule", "above the control" in v["WATCHLIST"]["reading"] and v["WATCHLIST"]["meets_owner_rule"] is False and v["WATCHLIST"]["interval_excludes_zero"])
check("delta above 1 pp with payoff 2.3 but an interval including zero is NOT labelled edge by interval, only by the literal rule", v["FUNNEL"]["meets_owner_rule"] is True and v["FUNNEL"]["interval_excludes_zero"] is False)
check("no estimate is reported as such", v["BROKEN_OUT"]["reading"] == "no estimate")
check("both-halves flag follows the train / test sign", v["READY"]["both_halves_positive"] is True and v["LATE"]["both_halves_positive"] is False)

print("simulate with the trailing 20EMA exit")
def flatE(n, px=100.0):
    bb = flat(n, px)
    return bb, np.full(n, px - 3.0)                              # an EMA at 97: closes at 100 stay above it
bb, em = flatE(60)
r = ST.simulate(bb, 2, 100.0, 90.0, 40, em)
check("closes stay above the EMA and nothing touches the stop: held to the end of the window (40 sessions), exit at the last close", r["hold"] == 40.0 and r["stopped"] == 0.0 and abs(r["R"]) < 1e-9, str(r))
bb, em = flatE(60)
bb.c[10] = 95.0                                                  # a close below the EMA (97) on session 10 -> exit at the OPEN of session 11
bb.o[11] = 98.0
r = ST.simulate(bb, 2, 100.0, 90.0, 40, em)
check("the first close below the EMA after the entry session exits at the next open: R = (98 - 100) / 10 = -0.2, not stopped, held 9 sessions (2..10)", abs(r["R"] + 0.2) < 1e-9 and r["stopped"] == 0.0 and r["hold"] == 9.0, str(r))
bb, em = flatE(60)
bb.c[2] = 95.0                                                   # below the EMA on the ENTRY session itself: not a trail trigger
r = ST.simulate(bb, 2, 100.0, 90.0, 40, em)
check("a close below the EMA on the entry session does not trigger the trail", r["hold"] == 40.0, str(r))
bb, em = flatE(60)
bb.c[10] = 95.0
bb.l[10] = 89.0                                                  # the same session also touches the stop: the stop wins
r = ST.simulate(bb, 2, 100.0, 90.0, 40, em)
check("stop and trail on the same session: the stop wins (R = -1, stopped)", r["stopped"] == 1.0 and abs(r["R"] + 1.0) < 1e-9, str(r))
bb, em = flatE(60)
bb.c[41] = 95.0                                                  # window is sessions 2..41; a trigger on the last session exits at that close
r = ST.simulate(bb, 2, 100.0, 90.0, 40, em)
check("a trail trigger on the last session of the window exits at that session's close (95)", abs(r["R"] + 0.5) < 1e-9 and r["hold"] == 40.0, str(r))
check("without an EMA the function is unchanged (a 20-session time exit)", ST.simulate(flat(30), 2, 100.0, 95.0, 20)["hold"] == 20.0)
def ref_trail(b, em, k0, fill, stop, h):
    unit, last = fill - stop, k0 + h - 1
    touched, mae, end, exit_px, kind = {1: None, 2: None, 3: None}, fill, last, None, "time"
    for k in range(k0, last + 1):
        mae = min(mae, b.l[k])
        hs = b.l[k] <= stop
        for n in (1, 2, 3):
            if touched[n] is None and b.h[k] >= fill + n * unit and not hs:
                touched[n] = k
        if hs:
            exit_px, end, kind = (stop if k == k0 else min(b.o[k], stop)), k, "stop"
            break
        if k > k0 and b.c[k] < em[k]:
            end, kind = k, "trail"
            exit_px = b.o[k + 1] if k + 1 <= last else b.c[k]
            break
    if exit_px is None:
        exit_px = b.c[last]
    return {"R": (exit_px - fill) / unit, "stopped": 1.0 if kind == "stop" else 0.0, "r1": float(touched[1] is not None), "r2": float(touched[2] is not None), "r3": float(touched[3] is not None),
            "mae_R": (mae - fill) / unit, "hold": float(end - k0 + 1)}
bad = 0
for _ in range(400):
    n = 90
    c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    o = np.concatenate([[100.0], c[:-1]]) * (1 + rng.normal(0, 0.004, n))
    hh = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.008, n)))
    ll = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.008, n)))
    bb = Bars(o, hh, ll, c)
    emv = np.array([c[max(0, k - 19):k + 1].mean() for k in range(n)])       # a moving average stands in for the EMA
    k0 = int(rng.integers(25, 40))
    fill = float(o[k0])
    stop = fill * (1 - rng.uniform(0.03, 0.12))
    a_, rf = ST.simulate(bb, k0, fill, stop, 40, emv), ref_trail(bb, emv, k0, fill, stop, 40)
    if a_ is None or any(abs(a_[k] - rf[k]) > 1e-9 for k in rf):
        bad += 1
check("trailing-exit simulation equals the bar-by-bar reference on 400 random trades (R, stopped, +1/2/3R, MAE, hold)", bad == 0, f"{bad} mismatches")

print("tiers: the report's assignment, day by day")
nrow = 400
dts = np.repeat(np.array(["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"], dtype="datetime64[D]"), 100)
conv = rng.uniform(20, 90, nrow)
poolm = rng.random(nrow) < 0.85
At = {"atr": np.ones(nrow), "pool": np.where(poolm, 1.0, 0.0), "conv": np.where(poolm, conv, np.nan), "date": dts}
tier = ST.assign_row_tiers(At)
ok_all = True
for d0 in np.unique(dts):
    ix = np.flatnonzero((dts == d0) & poolm)
    ref_t = S_tiers = ST.S.assign_tiers({int(k): float(conv[k]) for k in ix})
    ok_all &= all((tier[k] or "") == (ref_t[int(k)][0] or "") for k in ix)
check("assign_row_tiers equals surge_core.assign_tiers on every day's pool", bool(ok_all))
check("rows outside the pool have no tier; tiers A/B/C are about 10 / 20 / 20% of each day's pool; the rest are not surfaced", (tier[~poolm] == "").all()
      and all(abs(int((tier[(dts == d0)] == "A").sum()) - 0.10 * int(poolm[dts == d0].sum())) <= 1 for d0 in np.unique(dts)))
check("an empty pool gives no tiers", (ST.assign_row_tiers({"atr": np.ones(5), "pool": np.zeros(5), "conv": np.full(5, np.nan), "date": dts[:5]}) == "").all())

print("end to end on a synthetic market (funnel on)")
data = SM.make_market(n_stocks=60, n_days=760, seed=33)
Pn = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=Pn, data=data)
out = {}
ST.compute(ctx, out, step=3)
check("compute returns counts, populations, the funnel diagnostics and the tier counts", set(out) >= {"rows", "counts", "populations", "funnel_diag", "split_date", "span", "extra_controls_forward"} and out["rows"] > 2000 and out["counts"]["pool"] > 0
      and out["counts"]["tier_A"] > 0, str(out["counts"]))
check("the stage layer agrees with the stage the study uses on every funnel row", out["funnel_diag"]["stage_layer_disagrees"] == 0, str(out["funnel_diag"]))
check("the populations are ALL, TOP50 and TIER_A, each with forward, trades, gate and verdict; variants for ALL and TOP50", set(out["populations"]) == {"ALL", "TOP50", "TIER_A"}
      and all(set(p) >= {"forward", "trades", "gate", "verdict", "counts", "rows"} for p in out["populations"].values()) and "variants" in out["populations"]["ALL"] and "variants" in out["populations"]["TOP50"])
cn = out["counts"]
check("bucket counts add up to the surfaced Stage 2 rows (every one is exactly one bucket)", sum(cn[k] for k in ST.BUCKETS) == cn["surfaced_stage2"], str(cn))
pa, p5, pa_ = out["populations"]["ALL"], out["populations"]["TOP50"], out["populations"]["TIER_A"]
check("TOP50 holds fewer rows than ALL, TIER_A fewer than TOP50; the ALL population equals the whole universe", pa["rows"] == out["rows"] and p5["rows"] < pa["rows"] and pa_["rows"] < p5["rows"])
check("TOP50 status counts never exceed the ALL counts, bucket by bucket", all(p5["counts"][k] <= pa["counts"][k] for k in pa["counts"]))
check("TOP50 rows = tiers A + B + C of the pool", p5["rows"] == cn["tier_A"] + cn["tier_B"] + cn["tier_C"] and pa_["rows"] == cn["tier_A"])
check("each variant block has A, B and C for every bucket, the control on the same variant, and the two extra controls", all(set(pa["variants"]["buckets"][k]) == {"A", "B", "C"} for k in ST.BUCKETS)
      and set(pa["variants"]["control"]) == {"A", "B", "C"} and set(pa["variants"]["extra_controls"]) == {"POOL", "POOL_TOP50", "POOL_TIER_A"})
check("a wider stop stops out less: variant B's control is stopped less often than A's", pa["variants"]["control"]["B"]["stopped"]["p"] < pa["variants"]["control"]["A"]["stopped"]["p"], str((pa["variants"]["control"]["A"]["stopped"], pa["variants"]["control"]["B"]["stopped"])))
check("variant C's average hold exceeds A's 20 only if the trail lets trades run; it never exceeds the 40-session cap", pa["variants"]["control"]["C"]["hold_mean"] <= ST.TRAIL_MAX_HOLD)
check("the verdict carries the +0.20R rule fields for every state", all("meets_R_rule" in v and "R_reading" in v for v in pa["verdict"].values()))
A = ST.collect(ctx, step=3)
check("tiers exist only on pool rows; the pool lies inside Stage 2", (A["tier"][A["pool"] != 1.0] == "").all() and (A["stage"][A["pool"] == 1.0] == 2).all())
rd = (A["bucket"] == "READY") & np.isfinite(A["m_R"])
check("READY trades are next-open trades under every variant: as-traded equals next-open on each READY row", rd.sum() == 0 or all(np.allclose(A[f"m{s}_R"][rd], A[f"c{s}_R"][rd], equal_nan=True) for s in ("", "B", "C")))
ub = np.isin(A["bucket"], ["WATCHING", "WATCHLIST", "ARMED"])
fl = np.asarray(A["filled"], float)
check("an un-broken name has a trade only when its order filled, under every variant", all(np.all(~np.isfinite(A[f"m{s}_R"][ub & (fl == 0.0)])) for s in ("", "B", "C")))
check("rows outside Stage 2 or not surfaced have no bucket and no as-traded or live trade", np.all(A["bucket"][(A["stage"] != 2) | (A["surf"] == 0.0)] == "") and not np.isfinite(A["m_R"][A["bucket"] == ""]).any()
      and not np.isfinite(A["l_R"][A["bucket"] == ""]).any())
check("every simulated trade has a stop distance above zero; B's stop distance is 2.5/1.5 of A's on the same row", np.all(A["c_unit_pct"][np.isfinite(A["c_R"])] > 0)
      and np.allclose((A["cB_unit_pct"] / A["c_unit_pct"])[np.isfinite(A["c_R"]) & np.isfinite(A["cB_R"])], 2.5 / 1.5, atol=1e-6))
check("live-card rows over the risk cap or without levels have no live trade", np.all(~np.isfinite(A["l_R"][np.isin(A["l_status"], ["risk_cap", "no_levels"])])))
A0 = ST.collect(ctx, step=6, funnel=False)
check("with the funnel off no row is pooled or tiered (the switch used by the fast tests)", (A0["pool"] == 0.0).all() and (A0["tier"] == "").all())
txt = ST.render({**out, "state": "done", "generated_at": "x", "runtime_sec": 1})
check("render prints the owner's table, the +0.20R rule, the tier controls, both studies, the stop variants, the gate and the caveats", all(s in txt for s in (
    "STUDY 1: TOP 50%", "TIER A ONLY", "ATR-delta", "Ctrl E[R]", "+0.20R rule", "DOES THE STATUS ADD ANYTHING", "STUDY 2: STOP-WIDTH", "STUDY 2 on the TOP 50%", "R-MULTIPLES", "LIVE CARD LEVELS", "THE EXHAUSTION GATE", "CAVEATS", "Nothing is changed")), txt[:300])

print("test 1 (entry mechanic) and test 2 (simple filter)")
check("collect stores the RS percentile, the order's premium over the next open and the fill session", all(k in A for k in ("rs", "fprem", "fday")))
rdy = (A["bucket"] == "READY")
check("READY rows are market entries: premium 0, filled on session 1", rdy.sum() == 0 or (np.allclose(A["fprem"][rdy], 0.0) and (A["fday"][rdy] == 1.0).all()))
od = (np.asarray(A["ordered"], float) == 1.0) & np.isfinite(A["fday"])
check("a filled buy-stop order fills between session 1 and the expiry, and never below the next open (fill = max(trigger, open of the fill bar) can be under the NEXT open only if the trigger is under it)", od.sum() == 0 or ((A["fday"][od] >= 1).all() and (A["fday"][od] <= ST.EXPIRY).all()))
check("RS percentile is the panel's own rs_pct on the same symbol and day", all(abs(float(A["rs"][k]) - float(Pn.rs_pct[A["sym"][k]].iloc[list(Pn.cal.values.astype("datetime64[D]")).index(A["date"][k])])) < 1e-9 for k in np.flatnonzero(np.isfinite(A["rs"]))[:200]))
t1, t2 = out["test1_entry"], out["test2_simple"]
check("test 1 is computed for ALL and TOP50, for every state and combination", set(t1) == {"ALL", "TOP50"} and all(set(t1[p]) == set(ST.BUCKETS + ST.COMBOS) for p in t1))
w = t1["ALL"]["WATCHING"]
check("test 1 next-open rows equal the earlier study's next-open block on the same rows", w["next_open_all"]["n_trades"] == pa["trades"]["buckets"]["WATCHING"]["next_open"]["n_trades"]
      and w["next_open_all"]["expectancy_R"]["mean"] == pa["trades"]["buckets"]["WATCHING"]["next_open"]["expectancy_R"]["mean"])
mW = ST.bucket_masks(A)["WATCHING"]
ftw = mW & (np.asarray(A["ordered"], float) == 1.0) & np.isfinite(A["m_R"])
ufw = mW & (np.asarray(A["ordered"], float) == 1.0) & (np.asarray(A["filled"], float) == 0.0)
check("filled and unfilled rows are disjoint and lie inside the state's ordered rows", not (ftw & ufw).any() and (ftw | ufw).sum() <= (mW & (np.asarray(A["ordered"], float) == 1.0)).sum())
pr = ST._paired(A, ftw, A["date"][len(A["date"]) // 2])
manual = float(np.mean((A["m_R"] - A["c_R"])[ftw & np.isfinite(A["m_R"]) & np.isfinite(A["c_R"])])) if ftw.any() else None
check("paired buy-stop minus next-open R equals the mean of the per-row differences", manual is None or abs(pr["R"]["mean"] - manual) < 1e-3, f"{pr['R']['mean']} {manual}")
check("the paired difference equals the difference of the two means on the same rows", manual is None or abs(manual - (np.nanmean(A["m_R"][ftw]) - np.nanmean(A["c_R"][ftw]))) < 1e-9)
smp = (A["stage"] == 2) & np.isfinite(A["rs"]) & (A["rs"] > ST.RS_MIN)
check("the simple filter is Stage 2 and RS above the cut, counted from the raw columns", t2["rows"] == int(smp.sum()) and t2["rows"] > 0, f"{t2['rows']} {int(smp.sum())}")
check("the simple filter's next-open trades equal the control's simulation on the same rows", t2["variants"]["A"]["simple"]["n_trades"] == int((smp & np.isfinite(A["c_R"])).sum()))
check("test 2 has variants A, B, C, each against the control and six references with the direct simple-minus-reference difference", set(t2["variants"]) == {"A", "B", "C"}
      and all(set(t2["variants"][v]["refs"]) == {"STAGE2", "STAGE2_RS_AT_OR_BELOW", "POOL", "POOL_TOP50", "FUNNEL", "FUNNEL_TOP50"} for v in t2["variants"]))
check("Stage 2 with RS at or below the cut and the simple filter partition Stage 2", t2["refs_rows"]["STAGE2_RS_AT_OR_BELOW"] + t2["rows"] == t2["refs_rows"]["STAGE2"])
check("the rule reading is conservative: an interval that includes zero is never called an edge unless above +0.20R in both halves", ST.rule_reading({"all": {"delta": 0.05, "ci95": [-0.1, 0.2]}, "train": {"delta": 0.1}, "test": {"delta": -0.02}})["meets_rule"] is False
      and ST.rule_reading({"all": {"delta": 0.30, "ci95": [0.1, 0.5]}, "train": {"delta": 0.2}, "test": {"delta": 0.4}})["meets_rule"] is True
      and "indistinguishable" in ST.rule_reading({"all": {"delta": 0.05, "ci95": [-0.1, 0.2]}, "train": {"delta": 0.1}, "test": {"delta": -0.02}})["reading"]
      and ST.rule_reading({})["reading"] == "no estimate")
txt2 = ST.render({**out, "state": "done", "generated_at": "x", "runtime_sec": 1})
check("render prints test 1 (next open, same rows that filled, paired) and test 2 (simple filter, references, the decision wording)", all(s in txt2 for s in (
    "TEST 1: THE ENTRY MECHANIC", "NEXT OPEN, every row", "AS TRADED (buy-stop", "SAME ROWS THAT FILLED", "TEST 2: THE 1-LAYER FILTER", "SIMPLE (S2 + RS)", "SIMPLE minus FUNNEL", "Decision wording fixed before the run", "no edge in either")), txt2[:400])
json.dumps(out, default=str)
check("result serialises to JSON", True)
check("study changed no arming threshold", (AR.PROX_PCT, AR.ATR_PCTL_MAX, AR.VOL_DRY) == (3.0, 30.0, 0.7) or os.environ.get("SURGE_ARM_VOL_DRY") is not None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
Tests for the follow-up study (surge_followup_study.py): APPROACHING vs WATCHING and pivot fires. Synthetic only.   python test_surge_followup_study.py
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
import surge_arming_study as AS
import surge_data as SD
import surge_followup_study as FU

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
    def __init__(self, o, h, c, v=None):
        self.o, self.h, self.c = np.array(o, float), np.array(h, float), np.array(c, float)
        self.v = np.array(v if v is not None else np.full(len(o), 1000.0), float)
        self.n = len(o)


rng = np.random.default_rng(9)

print("wilson")
w = FU.wilson(50, 100)
check("50/100: p 0.5, interval about [0.40, 0.60]", w["p"] == 0.5 and 0.39 < w["lo"] < 0.41 and 0.59 < w["hi"] < 0.61, str(w))
check("0/10 and 10/10 stay inside [0, 1]; n = 0 gives no estimate", FU.wilson(0, 10)["lo"] == 0.0 and FU.wilson(10, 10)["hi"] <= 1.0 and FU.wilson(0, 0)["p"] is None)

print("proportion difference with month-block bootstrap")
N = 8000
month = np.repeat(np.arange(80), 100)
date = (month * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01")
grp = rng.random(N) < 0.4
y = (rng.random(N) < np.where(grp, 0.65, 0.5)).astype(float)
d = FU.prop_diff(y, grp, ~grp, month)
check("recovers a planted +0.15 difference in hold rate; the interval excludes zero", abs(d["delta"] - 0.15) < 0.03 and d["ci95"][0] > 0.08 and not d["small"], str(d))
y0 = (rng.random(N) < 0.5).astype(float)
d0 = FU.prop_diff(y0, grp, ~grp, month)
check("no planted effect: the interval contains zero", d0["ci95"][0] < 0 < d0["ci95"][1], str(d0))
check("a group under 5 rows gives None; under 30 is flagged small; NaN outcomes are left out", FU.prop_diff(y, np.arange(N) < 3, np.arange(N) >= 3, month) is None
      and FU.prop_diff(y, np.arange(N) < 20, np.arange(N) >= 40, month)["small"]
      and FU.prop_diff(np.where(np.arange(N) < 4000, np.nan, y), grp, ~grp, month)["n_a"] == int((grp & (np.arange(N) >= 4000)).sum()))
h = FU.prop_diff_halves(y, grp, ~grp, month, date)
check("halves: train and test both positive and they sum to the whole", h["train"]["delta"] > 0.07 and h["test"]["delta"] > 0.07 and h["train"]["n_a"] + h["test"]["n_a"] == h["all"]["n_a"], str(h))

print("fire_row on hand-built bars")
#          bar0  bar1(fire day)
o = [100, 100.0, 103.0, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126]
hh = [101, 104.0, 104.0, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127]
cc = [100, 102.0, 103.5, 104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127]
b = Bars(o, hh, cc)
mk = np.full(len(o), 100.0)
r = FU.fire_row(b, mk, 0, 102.0)
check("fires: next-session high 104 > 102; open 100 <= 102 so intraday not gap", r["fired"] and not r["gap"])
check("entry = max(open, trigger) = 102; close 102.0 is not above the trigger (a failure), and is at or above the report-day close 100 so it is 'between'", r["fill"] == 102.0 and not r["held0"] and r["failed_between"] and not r["failed_below_prior"], str(r))
r2 = FU.fire_row(b, mk, 0, 101.0)
check("close 102 above trigger 101: held; above the +0.25% entry 101.26 too", r2["held0"] and r2["above_entry0"] and not r2["failed_between"], str(r2))
r2b = FU.fire_row(b, mk, 0, 101.9)
check("close 102 above trigger 101.9 but below the +0.25% entry: held without cushion", r2b["held0"] and not r2b["above_entry0"], str(r2b))
r3 = FU.fire_row(b, mk, 0, 110.0)
check("not reached: no fire and no outcome fields", r3 == {"fired": False, "gap": False})
o_gap = list(o)
o_gap[1] = 103.0
r4 = FU.fire_row(Bars(o_gap, hh, cc), mk, 0, 102.0)
check("a session that opens above the trigger is a gap-up fire and fills at the open", r4["gap"] and r4["fill"] == 103.0, str(r4))
c_fall = list(cc)
c_fall[1] = 99.0
r5 = FU.fire_row(Bars(o, hh, c_fall), mk, 0, 102.0)
check("a fire that closes below the report-day close is 'below prior', not 'between'", r5["failed_below_prior"] and not r5["failed_between"] and not r5["held0"], str(r5))
check("hold at +5 and +20 use the close of session 1+5 and 1+20 against the trigger", r["held5"] == 1.0 and r["held20"] == 1.0 and FU.fire_row(b, mk, 0, 106.5)["fired"] is False)
rr = FU.fire_row(b, mk, 0, 101.0)
check("market-adjusted return runs from the fill to the close h sessions later; a flat index leaves it unchanged", abs(rr["ret5"] - 100 * (cc[6] / 101.0 - 1)) < 1e-9 and abs(rr["ret0"] - 100 * (cc[1] / 101.0 - 1)) < 1e-9, str(rr))
mk_up = 100.0 * (1.01 ** np.arange(len(o)))
ru = FU.fire_row(b, mk_up, 0, 101.0)
check("index leg runs from the close before the fire session to the exit close", abs(ru["ret5"] - (100 * (cc[6] / 101.0 - 1) - 100 * (mk_up[6] / mk_up[0] - 1))) < 1e-9, str(ru))
rc = FU.fire_row(b, mk, 0, 101.0)
check("confirmation entry: next session's open (103) to the close 5 sessions after it (cc[7]=108), flat index", abs(rc["conf_ret5"] - 100 * (cc[7] / o[2] - 1)) < 1e-9 and abs(rc["conf_open_vs_pivot_pct"] - 100 * (o[2] / 101.0 - 1)) < 1e-9, str(rc))
ruc = FU.fire_row(b, mk_up, 0, 101.0)
check("confirmation entry index leg runs from the fire session's close to the exit close", abs(ruc["conf_ret5"] - (100 * (cc[7] / o[2] - 1) - 100 * (mk_up[7] / mk_up[1] - 1))) < 1e-9, str(ruc))
check("no next session: None; non-positive trigger: None", FU.fire_row(Bars([100], [101], [100]), np.array([100.0]), 0, 101.0) is None and FU.fire_row(b, mk, 0, 0.0) is None)
short = FU.fire_row(Bars(o[:4], hh[:4], cc[:4]), mk[:4], 0, 101.0)
check("a horizon beyond the data has no +20 outcome (NaN), the fire itself is still counted", short["fired"] and np.isnan(short["held20"]) and np.isnan(short["ret20"]))
vb = Bars(o, hh, cc, v=[1000] * 60 if False else [1000] * len(o))
vb.v[1] = 3000.0
check("fire-day volume ratio needs 50 prior sessions; with fewer it is NaN, not a guess", np.isnan(FU.fire_row(vb, mk, 0, 101.0)["vol_day_ratio"]))
n2 = 80
b60 = Bars(np.full(n2, 100.0), np.full(n2, 101.0), np.full(n2, 100.0), v=np.full(n2, 1000.0))
b60.v[60] = 2500.0
b60.h[60] = 103.0
b60.c[60] = 102.5
rv = FU.fire_row(b60, np.full(n2, 100.0), 59, 102.0)
check("fire-day volume 2500 over the 50-day mean 1000 is 2.5x", rv["fired"] and abs(rv["vol_day_ratio"] - 2.5) < 1e-9, str(rv))

print("R equivalent")
check("to_r = pp / (1.5 x ATR%): 3 pp at ATR 2% is 1.0R", abs(FU.to_r(3.0, 2.0) - 1.0) < 1e-9 and abs(FU.to_r(np.array([0.0, -3.0]), np.array([2.0, 2.0]))[1] + 1.0) < 1e-9)

print("APPROACHING masks")
n = 4000
A = {"status": np.zeros(n), "failed": np.zeros(n), "stage": np.full(n, 2.0), "state": np.array(["watchlist"] * n, dtype=object), "sym": np.array(["S"] * n, dtype=object),
     "dist": rng.uniform(0.1, 9, n).round(2), "atr_rank": rng.integers(0, 101, n).astype(float), "vol_ratio": rng.uniform(0.4, 1.4, n).round(2), "lows_rising": rng.choice([0.0, 1.0], n),
     "ma": rng.choice([0.0, 1.0], n, p=[0.3, 0.7]), "rs_high": rng.choice([0.0, 1.0], n, p=[0.4, 0.6]), "close_range": rng.uniform(0, 6, n).round(2),
     "sector_rank": rng.integers(1, 12, n).astype(float), "risk_off": np.zeros(n), "atr": rng.uniform(1.5, 5, n), "month": np.repeat(np.arange(40), 100).astype(float),
     "date": ((np.repeat(np.arange(40), 100) * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01"))}
# live state labels the way assess() does at the live thresholds
live_c = AS.crit_arrays(A)["ok"]
met_live = sum(live_c[k].astype(int) for k in AS.CRIT)
armed_l = AS.armed_mask(A)
A["state"] = np.where(armed_l, "armed", np.where((A["dist"] <= AR.WATCH_PROX_PCT) & (met_live >= AR.WATCHING_MIN), "watching", "watchlist")).astype(object)
M = FU.approaching_masks(A)
met5 = np.zeros(n, int)
c5 = AS.crit_arrays(A, prox=5.0)["ok"]
for k in AS.CRIT:
    met5 += c5[k].astype(int)
by_hand = (A["dist"] > 0) & (A["dist"] <= 5.0) & (met5 >= 6) & (met5 <= 7)
check("APPROACHING = within 5% of the pivot and 6 or 7 of 8 criteria (proximity measured at 5%), nothing else", (M["appr"] == by_hand).all() and M["appr"].sum() > 50, str(M["appr"].sum()))
check("APPROACHING never overlaps live ARMED (8 of 8 within 3%); ARMED is exactly the unchanged rule", not (M["appr"] & M["armed"]).any() and (M["armed"] == armed_l).all())
check("WATCHING-rest and APPROACHING are disjoint; watchlist-only is disjoint from both", not (M["watching_rest"] & M["appr"]).any() and not (M["watchlist"] & M["appr"]).any() and not (M["watchlist"] & M["watching_rest"]).any())
check("every APPROACHING row has dist <= 5 and a count of 6 or 7; none has 8", (A["dist"][M["appr"]] <= 5.0).all() and set(M["met5"][M["appr"]].tolist()) <= {6, 7})
check("rows with all 8 at the 5% proximity but outside 3% belong to neither state and are counted separately", (M["all8_outside3"] & ~M["armed"] & ~M["appr"]).sum() == M["all8_outside3"].sum())
A2 = dict(A)
A2["failed"] = np.ones(n)
check("a failed breakout is never APPROACHING; neither is a Stage 3 row or a broken-out row", FU.approaching_masks(A2)["appr"].sum() == 0
      and FU.approaching_masks({**A, "stage": np.full(n, 3.0)})["appr"].sum() == 0 and FU.approaching_masks({**A, "status": np.ones(n)})["appr"].sum() == 0)
check("the study did not touch the arming thresholds", (AR.PROX_PCT, AR.ATR_PCTL_MAX, AR.VOL_DRY, AR.WATCHING_MIN, AR.WATCH_PROX_PCT) == (3.0, 30.0, 0.7, 4, 8.0) or os.environ.get("SURGE_ARM_VOL_DRY") is not None)

print("owner's bar on planted effects")
A["fill_k"] = np.full(n, np.nan)
base = rng.standard_normal(n) * A["atr"] * 0.6
appr = M["appr"]
for hz in AS.HZ:
    A[f"fwd{hz}"] = base + appr * (A["atr"] * 1.5 * 0.9)            # planted: +0.9R for APPROACHING at every horizon (R = pp / (1.5 x ATR%))
    A[f"fill{hz}"] = np.where(rng.random(n) < 0.8, A[f"fwd{hz}"] - 0.2, np.nan)
A["fill_k"] = np.where(np.isfinite(A["fill20"]), rng.integers(1, 6, n).astype(float), np.nan)
sa = FU.study_approaching(A)
fr = sa["vs_watching_rest"]["forward_h20_R"]
check("planted +0.9R: recovered within 0.2R, both halves positive, interval above zero", abs(fr["all"]["matched_delta"] - 0.9) < 0.2 and fr["train"]["matched_delta"] > 0.5 and fr["test"]["matched_delta"] > 0.5 and fr["all"]["ci95"][0] > 0, str(fr["all"]))
check("the owner's bar is met on the planted +0.9R", sa["owner_bar"]["forward_h20_vs_watching_rest"]["meets"] and sa["owner_bar"]["forward_h20_vs_other_unbroken"]["meets"])
check("pp and R comparisons are both present for 10 / 20 / 60 sessions and for the order measure", all(f"forward_h{hz}_{u}" in sa["vs_watching_rest"] for hz in AS.HZ for u in ("pp", "R")) and "order_h20_R" in sa["vs_watching_rest"])
for hz in AS.HZ:
    A[f"fwd{hz}"] = base + appr * (A["atr"] * 1.5 * 0.3)             # planted +0.3R: positive but under the owner's 0.5R
sa2 = FU.study_approaching(A)
check("planted +0.3R: the point estimate is positive but the owner's bar (0.5R) is NOT met", 0.15 < sa2["vs_watching_rest"]["forward_h20_R"]["all"]["matched_delta"] < 0.45 and not sa2["owner_bar"]["forward_h20_vs_watching_rest"]["meets"]
      and "does" not in sa2["owner_bar"]["forward_h20_vs_watching_rest"]["reason"])
unstable = np.where(A["date"] < A["date"][n // 2], base + appr * A["atr"] * 1.5 * 2.0, base - appr * A["atr"] * 1.5 * 0.2)
A["fwd20"] = unstable
sa3 = FU.study_approaching(A)
check("an effect that is large in train but negative in test does NOT meet the bar even though the pooled delta is above 0.5R", not sa3["owner_bar"]["forward_h20_vs_watching_rest"]["meets"], str(sa3["owner_bar"]["forward_h20_vs_watching_rest"]))
mb = FU.meets_bar(None)
check("meets_bar handles a missing estimate", not mb["meets"])
check("counts add up: approaching = 6-criteria rows + 7-criteria rows; counts list the live ARMED and the all-8-outside-3% rows", sa["counts"]["approaching"] == sa["counts"]["approaching_6"] + sa["counts"]["approaching_7"]
      and "armed_live" in sa["counts"] and "all8_outside_3pct" in sa["counts"] and sum(sa["criterion_missing_among_approaching"].values()) >= sa["counts"]["approaching"])

print("study B on planted fire rows")
m = 9000
mo2 = np.repeat(np.arange(90), 100)
dt2 = (mo2 * 30).astype("timedelta64[D]") + np.datetime64("2023-01-01")
gap = rng.random(m) < 0.3
fired = rng.random(m) < 0.6
volr = rng.uniform(0.5, 3.0, m)
p_hold = np.where(gap, 0.7, 0.45) + np.where(volr >= 1.5, 0.15, 0.0)
held0 = (rng.random(m) < p_hold).astype(float)
sector = np.where(rng.random(m) < 0.2, "Banks", "Tech").astype(object)
held0 = np.where(sector == "Banks", (rng.random(m) < p_hold - 0.15).astype(float), held0)
atrp = rng.uniform(1.5, 5, m)
F = {"sym": np.array(["X"] * m, dtype=object), "date": dt2, "month": mo2.astype(float), "atr": atrp, "ttype": np.where(rng.random(m) < 0.8, "pullback_20ema", "break_base_high").astype(object),
     "band": np.array(["70-90"] * m, dtype=object), "rng": rng.uniform(30, 100, m), "pivot_dist_pct": rng.uniform(0.5, 6, m), "pivot_dist_atr": rng.uniform(0.2, 3, m), "exh_pass": np.ones(m),
     "sector": sector, "pre_vol_ratio": rng.uniform(0.4, 1.3, m), "fired": fired.astype(float), "gap": np.where(fired, gap.astype(float), 0.0)}
fl = fired
for k in ("held0", "above_entry0", "failed_between", "failed_below_prior", "close_pct_vs_pivot", "vol_day_ratio", "ret0", "held5", "held20", "ret5", "ret20", "conf_ret5", "conf_ret20", "conf_open_vs_pivot_pct"):
    F[k] = np.full(m, np.nan)
F["industry"] = np.where(sector == "Banks", "Private Sector Bank", np.where(rng.random(m) < 0.5, "Software", "Hardware")).astype(object)
F["sector"] = np.where(sector == "Banks", "Financials", sector).astype(object)
F["held0"] = np.where(fl, held0, np.nan)
F["above_entry0"] = np.where(fl, held0 * (rng.random(m) < 0.8), np.nan)
F["failed_between"] = np.where(fl & (held0 == 0), (rng.random(m) < 0.6).astype(float), np.nan)
F["failed_below_prior"] = np.where(fl & (held0 == 0), 1.0 - np.nan_to_num(F["failed_between"]), np.nan)
F["vol_day_ratio"] = np.where(fl, volr, np.nan)
F["held5"] = np.where(fl, np.where(held0 == 1, (rng.random(m) < 0.8).astype(float), (rng.random(m) < 0.3).astype(float)), np.nan)
F["held20"] = np.where(fl, np.where(held0 == 1, (rng.random(m) < 0.7).astype(float), (rng.random(m) < 0.3).astype(float)), np.nan)
F["ret20"] = np.where(fl, rng.standard_normal(m) + 1.0 * held0, np.nan)
F["ret0"], F["ret5"] = F["ret20"] * 0.3, F["ret20"] * 0.6
F["conf_ret20"] = np.where(fl, rng.standard_normal(m) + 1.2 * held0 + 0.5 * (volr >= 1.5), np.nan)       # planted: waiting for a held close pays; so does a volume-confirmed one
F["conf_ret5"] = F["conf_ret20"] * 0.5
F["conf_open_vs_pivot_pct"] = np.where(fl, rng.uniform(-0.5, 1.5, m), np.nan)
F["_skipped"], F["_candidate_rows"] = {"no_trigger_price": 0, "no_bar": 0}, m
sf = FU.study_fires(F)
hb = sf["headline"]
exp_base = float(np.nanmean(F["held0"][fl]))
check("headline base rate equals the planted hold rate and its Wilson interval contains it", hb["held_close_day0"]["lo"] <= exp_base <= hb["held_close_day0"]["hi"] and abs(hb["held_close_day0"]["p"] - exp_base) < 1e-3)
check("fires counted from rows with fired = 1 only", sf["counts"]["fires_headline"] == int(fl.sum()), str(sf["counts"]))
gv = sf["gap_vs_intraday"]["hold_day0_diff_gap_minus_intraday"]
check("gap-up vs intraday recovers the planted +0.25 hold-rate difference with an interval above zero, both halves positive", abs(gv["all"]["delta"] - 0.25) < 0.06 and gv["all"]["ci95"][0] > 0.1 and gv["train"]["delta"] > 0 and gv["test"]["delta"] > 0, str(gv["all"]))
vs = sf["volume"]["fire_day_ratio"]["verdict"]
check("volume scan picks a threshold near 1.5 on train and the test half confirms it", vs["best_train_threshold"] in (1.2, 1.5, 2.0) and vs["test_confirms"], str(vs))
pre = sf["volume"]["pre_fire_dryup"]["verdict"]
check("pre-fire dry-up has no planted effect: the test half does not confirm any threshold", not pre.get("test_confirms"), str(pre))
bk = sf["sector"]["banks_vs_rest"]
check("banks are found by INDUSTRY label (the sector label is 'Financials') and their hold rate is lower than the rest by about 0.15, interval below zero", bk["bank_sector_labels"] == ["Private Sector Bank"] and bk["diff_hold_day0"]["all"]["delta"] < -0.08 and bk["diff_hold_day0"]["all"]["ci95"][1] < 0, str(bk["diff_hold_day0"]["all"]))
check("ATR has no planted effect: the low-minus-high tercile interval contains zero", sf["atr"]["low_vs_high_tercile"]["hold_day0_diff_low_minus_high"]["all"]["ci95"][0] < 0 < sf["atr"]["low_vs_high_tercile"]["hold_day0_diff_low_minus_high"]["all"]["ci95"][1])
tw = sf["three_way"]
check("three-way split: the three shares add to 100% and match the headline counts", abs(tw["fully_reversed"]["p"] + tw["partially_reversed"]["p"] + tw["held"]["p"] - 1.0) < 2e-3 and tw["n"] == hb["n_fires"], str(tw))
check("owner's rules: fully reversed > 30% and held < 40% flags the confirmation filter; < 10% and > 60% flags the 50% figure as misleading", FU.three_way({**F, "held0": np.where(fl, (rng.random(m) < 0.3).astype(float), np.nan), "above_entry0": np.where(fl, 0.0, np.nan)}, fl)["rule_1_confirmation_filter_needed"] is True
      and FU.three_way({**F, "held0": np.where(fl, 1.0, np.nan), "above_entry0": np.where(fl, 1.0, np.nan)}, fl)["rule_2_fifty_percent_was_misleading"] is True and FU.three_way({**F, "held0": np.where(fl, 1.0, np.nan), "above_entry0": np.where(fl, 1.0, np.nan)}, fl)["rule_1_confirmation_filter_needed"] is False)
cfm = sf["confirmation"]
check("confirmation: a held close passes about half the fires and beats the not-passed group by the planted +1.2 pp at 20 sessions, both halves positive",
      0.3 < cfm["rules"]["close_above_trigger"]["share_of_fires"] < 0.7 and abs(cfm["rules"]["close_above_trigger"]["vs_not_passed_pp"]["all"]["matched_delta"] - 1.2) < 0.35
      and cfm["rules"]["close_above_trigger"]["vs_not_passed_pp"]["train"]["matched_delta"] > 0.5 and cfm["rules"]["close_above_trigger"]["vs_not_passed_pp"]["test"]["matched_delta"] > 0.5, str(cfm["rules"]["close_above_trigger"]["vs_not_passed_pp"]["all"]))
check("confirmation: all three rules present, with the immediate-entry mean beside them", set(cfm["rules"]) == {"close_above_trigger", "close_above_entry_0.25pct", "close_above_entry_and_day_volume_1.5x"} and cfm["immediate_entry"]["ret20_pp"]["n"] > 0)
check("five ATR quintiles with counts that add up to the headline fires", sum(v["n"] for v in sf["atr"]["by_quintile"].values()) == hb["n_fires"] and len(sf["atr"]["by_quintile"]) == 5)
check("failed fires split into between / below the report-day close and the split sums to 100%", abs(hb["failed_close_day0"]["between_prior_close_and_trigger"]["p"] + hb["failed_close_day0"]["below_prior_close"]["p"] - 1.0) < 1e-3)
F2 = dict(F)
F2["exh_pass"] = np.where(rng.random(m) < 0.1, 0.0, 1.0)
F2["ttype"] = np.where(rng.random(m) < 0.1, "reclaim_200ma", F["ttype"]).astype(object)
s2 = FU.study_fires(F2)
check("exhaustion-failed and reclaim_200ma fires are kept out of the headline and counted on their own", s2["counts"]["fires_headline"] + s2["counts"]["fires_exhaustion_failed"] + s2["counts"]["fires_reclaim_200ma"] >= s2["counts"]["fires_all"]
      and s2["counts"]["fires_headline"] < s2["counts"]["fires_all"], str(s2["counts"]))

print("end to end on a synthetic market")
data = SM.make_market(n_stocks=60, n_days=760, seed=33)
Pn = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=Pn, data=data)
out = {}
FU.compute(ctx, out, step=4)
check("compute returns populations, approaching and fires", set(out) >= {"populations", "approaching", "fires", "rows", "step"} and out["rows"] > 1500, str({k: out[k] for k in ("rows", "step")}))
check("fires study has the headline block and every question block", all(k in out["fires"] for k in ("headline", "gap_vs_intraday", "volume", "sector", "atr", "counts")))
txt = FU.render({**out, "state": "done"})
check("render shows both studies, the owner's bar, the six questions, the caveats and says nothing was changed", all(s in txt for s in ("STUDY A", "OWNER'S BAR", "STUDY B", "Q3 gap-up", "Q4 volume", "Q5 sector", "Q6 ATR", "CAVEATS", "is changed by this study")), txt[:400])
json.dumps(out, default=str)
check("result serialises to JSON", True)
check("study changed no arming threshold", (AR.PROX_PCT, AR.ATR_PCTL_MAX, AR.VOL_DRY) == (3.0, 30.0, 0.7) or os.environ.get("SURGE_ARM_VOL_DRY") is not None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

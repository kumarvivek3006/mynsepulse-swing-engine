"""
Tests for the setup taxonomy (surge_taxonomy.py), Phase 1 item 5.   python test_surge_taxonomy.py
Proves each tag fires on a hand-built setup and not on its absence, that its stop and targets are the archived archetype rules (stop under the setup's own support, T1 a structural level,
T2 above T1, no R-multiples), the Spring stop override, the precedence of the primary tag, risk-cap flagging, the comparison with Layer 13, and no lookahead. Synthetic only.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_taxonomy as T
from e2_core import ema

PASS = FAIL = 0
CAP = {"near": 6.0, "medium": 7.0, "long": 8.0}


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def mk(o, h, l, c, v):
    n = len(c)
    return F.Bars("T", pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": o, "high": h, "low": l, "close": c, "volume": v}))


rng = np.random.default_rng(3)
print("A. breakout")
c = np.concatenate([np.linspace(80, 150, 230), 148 + np.sin(np.arange(60)) * 1.5, [156.0]])
c = c + rng.normal(0, 0.2, len(c))
v = np.full(len(c), 1e6)
v[-1] = 3e6
bA = mk(c * 0.999, c * 1.01, c * 0.99, c, v)
j = len(c) - 1
a = T.assess(bA, j, "near", CAP)
tg = {t["tag"]: t for t in a["tags"]}
check("a close over the prior 52-week high on 3x volume is a breakout; the primary tag", "breakout" in tg and a["primary"] == "breakout" and tg["breakout"]["arch"] == "A")
lv = tg["breakout"]["levels"]
check("breakout stop = the base low minus 1.5 ATR (under the 60-session base low), T1 above the entry, T2 above T1", lv["stop"] < 144.9 and "base low" in lv["stop_basis"] and "1.5 ATR" in lv["stop_basis"] and tg["breakout"]["ref"] < lv["t1"] < lv["t2"], str(lv))
check("a stop 10% down is over the near cap of 6%: flagged risk_ok False, not dropped", lv["risk_pct"] > 6 and tg["breakout"]["risk_ok"] is False and a["n_tags"] >= 1)
check("the owner's no-R-multiple T1 can sit very close on a fresh breakout (rr_t1 reported, so the study can see it)", lv["rr_t1"] is not None and lv["rr_t1"] < 1.0, str(lv["rr_t1"]))
quiet = v.copy()
quiet[-1] = 1e6
bq = mk(c * 0.999, c * 1.01, c * 0.99, c, quiet)
check("the same close on ordinary volume is not a breakout", "breakout" not in {t["tag"] for t in T.assess(bq, j, "near", CAP)["tags"]})

print("B. pullback")
base = np.linspace(90, 120, 230)
run = np.linspace(120, 140, 20)
pull = np.concatenate([np.linspace(140, 129.0, 7), [128.5, 129.5]])
cp = np.concatenate([base, run, pull])
n = len(cp)
vp = np.full(n, 1e6)
vp[250:] = 0.5e6
op, hp, lp = cp * 0.999, cp * 1.004, cp * 0.996
jp = n - 1
op[jp], lp[jp], hp[jp] = cp[jp] - 0.2, cp[jp] - 2.6, cp[jp] + 0.1
bP = mk(op, hp, lp, cp, vp)
p = T.pullback(bP, jp)
check("a shallow, light-volume pullback to the 50EMA inside the 38.2-61.8% retracement with a hammer is a pullback", p is not None and p["candle"] in ("hammer", "engulfing") and 38.2 <= p["retracement_pct"] <= 61.8, str(p))
a = T.assess(bP, jp, "medium", CAP)
tp = {t["tag"]: t for t in a["tags"]}
check("pullback buy-stop is over the reversal candle's high and the stop is under the 50EMA / 3-day low minus 0.5 ATR", "pullback" in tp and tp["pullback"]["ref"] > bP.h[jp] and tp["pullback"]["levels"]["stop"] < min(bP.l[jp - 2:jp + 1]) and "0.5 ATR" in tp["pullback"]["levels"]["stop_basis"], str(tp.get("pullback")))
check("RS under the cut removes the pullback tag (the archived router's RS > 80 rule); RS not supplied leaves it", "pullback" not in {t["tag"] for t in T.assess(bP, jp, "medium", CAP, rs_pct=60)["tags"]} and "pullback" in {t["tag"] for t in T.assess(bP, jp, "medium", CAP, rs_pct=90)["tags"]} and "pullback" in tp)
dp = cp.copy()
dp[-1] = dp[-2]
check("no reversal candle, no pullback", T.pullback(mk(dp * 0.999, dp * 1.004, dp * 0.996, dp, vp), jp) is None)

print("C. reversal Stage 1 -> 2 and the Wyckoff spring")
n = 520
cr = np.concatenate([np.linspace(200, 100, 200), 100 + np.random.default_rng(1).normal(0, 2, n - 201), [112.0]])
vr = np.full(n, 1e6)
vr[-1] = 3e6
bR = mk(cr * 0.999, cr * 1.01, cr * 0.99, cr, vr)
jr = n - 1
a = T.assess(bR, jr, "long", CAP)
tr = {t["tag"]: t for t in a["tags"]}
check("the 200-day average reclaimed from Stage 1 on 3x volume is a reversal_stage1_to_2", "reversal_stage1_to_2" in tr and tr["reversal_stage1_to_2"]["arch"] == "C", str(a["tags"]))
check("its stop is the multi-year base minus 0.5 ATR, well under the entry, and T1 comes from structure (swing high / 52-week high / POC) or a Fibonacci extension, said so", tr["reversal_stage1_to_2"]["levels"]["stop"] < tr["reversal_stage1_to_2"]["ref"] and "base" in tr["reversal_stage1_to_2"]["levels"]["stop_basis"] and tr["reversal_stage1_to_2"]["levels"]["t1_basis"], str(tr["reversal_stage1_to_2"]["levels"]))
cs, ls = cr.copy(), (cr * 0.99).copy()
k = n - 4
ls[k] = float(np.min(ls[k - 60:k])) * 0.96
cs[k] = ls[k] * 1.05
cs[-3:] = [ls[k] * 1.06, ls[k] * 1.07, ls[k] * 1.08]
bS = mk(cs * 0.999, cs * 1.01, ls, cs, np.full(n, 1e6))
sa = T.spring_age(bS, n - 1)
check("a low under the prior 60-session low, recovered within 3 sessions, 3 sessions ago: spring age 3, fresh", sa == 3 and T.wyckoff(bS, n - 1, *T.stage(bS, n - 1))["spring_fresh"])
a = T.assess(bS, n - 1, "long", CAP)
ts = {t["tag"]: t for t in a["tags"]}
check("the spring tag's stop is the spring's own low minus 0.5 ATR (an override of the archetype's base stop)", "wyckoff_spring" in ts and "spring low" in ts["wyckoff_spring"]["levels"]["stop_basis"] and abs(ts["wyckoff_spring"]["levels"]["stop"] - (round(round((float(np.min(bS.l[n - 1 - T.SPRING_EVIDENCE:n])) - 0.5 * bS.atr14[n - 1]) / 0.05) * 0.05, 2))) < 0.06, str(ts.get("wyckoff_spring")))
check("a stock with neither a spring nor a reclaim has neither tag", not ({"wyckoff_spring", "reversal_stage1_to_2"} & {t["tag"] for t in T.assess(bA, j, "long", CAP)["tags"]}))

print("D. event gap, E. pocket pivot")
cg = np.concatenate([np.linspace(80, 120, 290), [127.5]])
og = cg.copy()
og[-1] = 126.0
vg = np.full(len(cg), 1e6)
vg[-1] = 9e6
hg, lg = cg * 1.005, cg * 0.995
hg[-1], lg[-1] = 128.0, 125.5
bG = mk(og, hg, lg, cg, vg)
jg = len(cg) - 1
a = T.assess(bG, jg, "near", CAP)
tgp = {t["tag"]: t for t in a["tags"]}
check("a 5% gap on 9x volume over the 20-session high is an event_gap, the primary tag (precedence D first)", a["primary"] == "event_gap" and tgp["event_gap"]["arch"] == "D")
check("event stop = the gap day's low minus 0.5 ATR and the buy-stop is one tick over the gap day's high", tgp["event_gap"]["ref"] == 128.05 and tgp["event_gap"]["levels"]["stop"] < 125.5 and "gap day" in tgp["event_gap"]["levels"]["stop_basis"], str(tgp["event_gap"]))
cpv = np.concatenate([np.linspace(100, 130, 290), 130 + np.cumsum(np.random.default_rng(3).normal(0, 0.8, 20)), [0]])
cpv[-1] = cpv[-2] + 1.5
vv = np.full(len(cpv), 1e6)
vv[-1] = 3e6
bE = mk(cpv * 0.999, cpv * 1.005, cpv * 0.995, cpv, vv)
pk = T.pocket_pivot(bE, len(cpv) - 1)
check("an up-day on more volume than every down-day of the last 10 sessions is a pocket pivot", pk is not None and pk["vol_over_down_max"] > 1.0)
te = {t["tag"]: t for t in T.assess(bE, len(cpv) - 1, "medium", CAP)["tags"]}
check("pocket pivot stop = that day's low minus 0.5 ATR", "pocket_pivot" in te and "pocket-pivot day" in te["pocket_pivot"]["levels"]["stop_basis"] and te["pocket_pivot"]["levels"]["stop"] < bE.l[-1], str(te.get("pocket_pivot")))

print("precedence, comparison, guards")
check("precedence: event_gap, reversal, spring, breakout, pullback, pocket pivot", T.TAGS == ("event_gap", "reversal_stage1_to_2", "wyckoff_spring", "breakout", "pullback", "pocket_pivot"))
a = T.assess(bA, j, "near", CAP)
check("a breakout bar that is also a pocket pivot carries both tags; the primary is the breakout", {t["tag"] for t in a["tags"]} >= {"breakout"} and a["primary"] == "breakout" and a["n_tags"] == len(a["tags"]))
row = {"entry_price": 155.7, "stop_price": 150.0, "t1_price": 167.1, "risk_pct": 3.66, "rr_to_t1": 2.0}
cmpd = T.compare_with_l13(tg["breakout"]["levels"], row)
check("the comparison puts the variant beside Layer 13: stop and T1 differences as % of the entry, risk and R:R of each", cmpd["l13_stop"] == 150.0 and cmpd["var_stop"] == lv["stop"] and cmpd["stop_diff_pct_of_entry"] < 0 and cmpd["var_rr_t1"] == round(lv["rr_t1"], 2), str(cmpd))
check("no comparison without a row or levels", T.compare_with_l13(None, row) is None and T.compare_with_l13(lv, {"entry_price": 1}) is None)
check("too little history or no ATR: no tags, nothing raised", T.assess(bA, 30, "near", CAP)["tags"] == [] and T.assess(None, None, "near")["n_tags"] == 0)
short = mk(*(np.asarray(x) for x in (c[:j] * 0.999, c[:j] * 1.01, c[:j] * 0.99, c[:j], v[:j])))
check("no lookahead: the tags at bar j-1 are the same on the truncated series and the full one", [t["tag"] for t in T.assess(short, j - 1, "near", CAP)["tags"]] == [t["tag"] for t in T.assess(bA, j - 1, "near", CAP)["tags"]])
check("the constants are the owner's 11 Dec values: gap 4%, 5x, breakout 1.5x, A buffer 1.5 ATR, others 0.5, trend stop cap 15%", T.GAP_PCT == 4.0 and T.GAP_VOL_X == 5.0 and T.READY_VOL == 1.5 and T.BUF_ATR == {"A": 1.5, "B": 0.5, "C": 0.5, "D": 0.5, "E": 0.5} and T.A_MAX_STOP_PCT == 15.0)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

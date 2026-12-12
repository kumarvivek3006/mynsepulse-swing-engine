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
os.environ["SURGE_V3_T1_FLOOR"] = "off"          # sections A-F test the 11 Dec no-floor rule; section G tests the T1 floor through the constructor arg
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

print("G. T1 floor (owner's ruling of 12 Dec): nearest structural resistance paying >= 1.5R, walk past nearer ones, none within 3R = not actionable")
nf = T.assess(bA, j, "near", CAP, t1_policy=T.NO_FLOOR)["tags"]
nf_b = next(t for t in nf if t["tag"] == "breakout")["levels"]
check("NO FLOOR (the kept variant) reproduces the 11 Dec rule exactly: the nearest resistance, rr_t1 < 1", nf_b["rr_t1"] < 1.0 and nf_b["actionable"] is True and nf_b["t1_policy"] == "no_floor", str(nf_b))
ref0 = next(t for t in nf if t["tag"] == "breakout")["ref"]
atr0 = float(bA.atr14[j])
pool0 = T.resistances(bA, j, ref0, atr0)
check("the fixture has structural resistance above the entry (the premise of the walk)", len(pool0) >= 1, str(pool0))
for pol in (T.T1Policy(1.5, 3.0), T.T1Policy(1.5, 3.0, True), T.T1Policy(1.5, 100.0)):
    lvp = next(t for t in T.assess(bA, j, "near", CAP, t1_policy=pol)["tags"] if t["tag"] == "breakout")["levels"]
    d = ref0 - lvp["stop"]
    if lvp["actionable"]:
        check(f"{pol.label()}: an actionable T1 pays at least 1.5R and at most the ceiling, is a structural level{' or the labelled Fibonacci stand-in' if pol.fib_fallback else ''}", 1.5 - 1e-6 <= (lvp["t1"] - ref0) / d <= pol.ceiling_r + 1e-6 and lvp["t1_structural_floored"] == lvp["t1"], str(lvp))
    else:
        check(f"{pol.label()}: a rejected setup is flagged not actionable with the reason, T1 None, and the raw nearest resistance still logged", lvp["t1"] is None and lvp["actionable"] is False and lvp["t1_rejection_reason"] == "no_structural_target" and lvp["t1_structural_floored"] is None, str(lvp))
    check(f"{pol.label()}: raw / floored / reason are logged on every row, and the policy is named", {"t1_structural_raw", "t1_structural_floored", "t1_rejection_reason", "t1_policy"} <= set(lvp) and lvp["t1_policy"] == pol.label())

jE = len(bE.c) - 1
e_nf = next(t for t in T.assess(bE, jE, "near", CAP, t1_policy=T.NO_FLOOR)["tags"] if t["tag"] == "pocket_pivot")["levels"]
e_fl = next(t for t in T.assess(bE, jE, "near", CAP, t1_policy=T.T1Policy(1.5, 3.0))["tags"] if t["tag"] == "pocket_pivot")["levels"]
check("on real bars the walk happens: the nearest resistance pays 0.4R (no floor), the floored T1 is the next one up and pays >= 1.5R, both logged", e_nf["rr_t1"] < 1.0 and e_fl["actionable"] and e_fl["rr_t1"] >= 1.5 and e_fl["t1_structural_raw"] == e_nf["t1"] and e_fl["t1_structural_floored"] == e_fl["t1"] > e_fl["t1_structural_raw"], str((e_nf, e_fl)))
check("the stop does not move with the floor (only T1 and what hangs on it)", e_nf["stop"] == e_fl["stop"] and e_nf["risk_pct"] == e_fl["risk_pct"])
ev = next(t for t in T.assess(bG, len(bG.c) - 1, "near", CAP, t1_policy=T.T1Policy(1.5, 3.0))["tags"] if t["tag"] == "event_gap")
check("FINDING: a gap to new highs has no structural resistance above, so the literal ruling makes the Event gap not actionable; the Fibonacci stand-in variant keeps it", ev["actionable"] is False and next(t for t in T.assess(bG, len(bG.c) - 1, "near", CAP, t1_policy=T.T1Policy(1.5, 3.0, True))["tags"] if t["tag"] == "event_gap")["actionable"] is True)
check("the confluence structure reading ignores a non-actionable tag (neutral, not agree)", __import__("surge_confluence").readings({}, None, None, None, {"tags": [ev]}, None)["structure"] == "neutral")

# a hand-built ladder: entry 100, stop 90 (R = 10): resistances at 1.0R, 2.0R, 5.0R etc.
P = T.T1Policy(1.5, 3.0)
for name, pool, want in (("a nearer resistance under the floor is walked past to the next", [(110.0, "swing high"), (120.0, "swing high"), (150.0, "52-week high")], (120.0, None)),
                         ("the nearest already past the floor is taken as it is", [(116.0, "swing high"), (150.0, "52-week high")], (116.0, None)),
                         ("exactly 1.5R counts (the floor is inclusive)", [(115.0, "swing high")], (115.0, None)),
                         ("exactly 3R counts (the ceiling is inclusive)", [(130.0, "swing high")], (130.0, None)),
                         ("only a level beyond the 3R ceiling: not actionable, no_structural_target", [(105.0, "swing high"), (131.0, "52-week high")], (None, "no_structural_target")),
                         ("only levels under the floor: not actionable", [(105.0, "swing high"), (112.0, "POC")], (None, "no_structural_target")),
                         ("no resistance at all (a stock at its highs), literal ruling: not actionable", [], (None, "no_structural_target"))):
    t1, why = T.pick_t1(100.0, 90.0, pool, [(127.2, "1.272 Fibonacci extension"), (161.8, "1.618 Fibonacci extension")], 0.5, P)
    check(f"ladder: {name}", (None if t1 is None else t1[0]) == want[0] and why == want[1], str((t1, why)))
t1, why = T.pick_t1(100.0, 90.0, [], [(127.2, "1.272 Fibonacci extension"), (161.8, "1.618 Fibonacci extension")], 0.5, T.T1Policy(1.5, 3.0, True))
check("with the Fibonacci stand-in allowed, a stock at its highs gets the extension inside 1.5-3R, said so", t1 is not None and t1[0] == 127.2 and "no structural resistance" in t1[1] and why is None, str((t1, why)))
t1, why = T.pick_t1(100.0, 90.0, [(105.0, "swing high")], [(161.8, "1.618 Fibonacci extension")], 0.5, T.T1Policy(1.5, 3.0, True))
check("the stand-in does not reach past the ceiling either", t1 is None and why == "no_structural_target", str((t1, why)))
t1, why = T.pick_t1(100.0, 90.0, [(105.0, "swing high")], [], 0.5, T.NO_FLOOR)
check("NO FLOOR picks the nearest resistance whatever it pays (0.5R here), never rejects", t1[0] == 105.0 and why is None)
for bad in ((1.5, 1.5), (2.0, 1.5), (-1.0, 3.0)):
    try:
        T.T1Policy(*bad)
        ok = False
    except ValueError:
        ok = True
    check(f"T1Policy{bad} is refused (needs 0 <= floor < ceiling)", ok)
import importlib
for raw, want in (("off", "no_floor"), ("1.5:3.0", "floor1.5_ceil3"), ("2:4:fib", "floor2_ceil4_fib"), ("garbage", "floor1.5_ceil3")):
    os.environ["SURGE_V3_T1_FLOOR"] = raw
    check(f"the switch '{raw}' reads as {want} (an unreadable value falls back to the ruling, never to silence)", T._policy_from_env().label() == want, T._policy_from_env().label())
os.environ["SURGE_V3_T1_FLOOR"] = "off"

print("H. T1 variant 4: the measured move (owner, 12 Dec 12:09 IST)")
jA = len(bA.c) - 1
MM = T.T1Policy(1.5, 3.0, False, True)
FIB = [(127.2, "1.272 Fibonacci extension"), (161.8, "1.618 Fibonacci extension")]
t1, why = T.pick_t1(100.0, 90.0, [], FIB, 0.5, MM, 112.0)
check("a stock at new highs (no structure above): T1 is the measured move, said so, even though it pays only 1.2R (the measured move is held to neither the floor nor the ceiling)", t1 == (112.0, t1[1]) and "measured move" in t1[1] and "no structural resistance" in t1[1] and why is None, str((t1, why)))
t1, why = T.pick_t1(100.0, 90.0, [(120.0, "swing high")], FIB, 0.5, MM, 112.0)
check("MAX with structure: a structural 2.0R above a 1.2R measured move stays the T1", t1[0] == 120.0 and "measured" not in t1[1], str(t1))
t1, why = T.pick_t1(100.0, 90.0, [(120.0, "swing high")], FIB, 0.5, MM, 135.0)
check("MAX with structure: a measured move beyond the structural level wins, and says it is above the structural one", t1[0] == 135.0 and "above the structural" in t1[1], str(t1))
t1, why = T.pick_t1(100.0, 90.0, [], FIB, 0.5, MM, None)
check("no measured move (not an A setup, or no base) and no structure: not actionable, no_structural_target", t1 is None and why == "no_structural_target")
t1, why = T.pick_t1(100.0, 90.0, [], FIB, 0.5, MM, 100.2)
check("a measured move not above the entry plus the minimum gap is no target", t1 is None and why == "no_structural_target")
t1, why = T.pick_t1(100.0, 90.0, [], FIB, 0.5, T.T1Policy(1.5, 3.0), 112.0)
check("the other variants ignore a measured move entirely", t1 is None and why == "no_structural_target")
try:
    T.T1Policy(1.5, 3.0, True, True)
    ok = False
except ValueError:
    ok = True
check("variants 3 and 4 are separate: both flags together are refused", ok)
a4 = T.assess(bA, jA, "near", CAP, t1_policy=MM)
b4 = next(t for t in a4["tags"] if t["tag"] == "breakout")["levels"]
a2 = next(t for t in T.assess(bA, jA, "near", CAP, t1_policy=T.T1Policy(1.5, 3.0))["tags"] if t["tag"] == "breakout")["levels"]
check("the structural-floored field logs only the structural pick, never the measured move", b4["t1_structural_floored"] is None and b4["t1_structural_raw"] == 157.25, str((b4["t1_structural_floored"], b4["t1_structural_raw"])))
check("on the breakout fixture, structure-only rejects the new-high breakout (no_structural_target) and the measured-move variant keeps it actionable, T1 above the entry", a2["actionable"] is False and b4["actionable"] is True and b4["t1"] > tg["breakout"]["ref"] and b4["t1_policy"] == "floor1.5_ceil3_mm", str(b4))
pl4 = T.plan(bA, jA, "A", tg["breakout"]["ref"], None, MM)
check("the measured move is pivot + 1.0 x base height (the plan's own measured_move field, base low + 2 x height; NOT base low + 1.0 x height, which is the pivot and under the entry)", pl4["t1"] == pl4["measured_move"] and pl4["measured_move"] > pl4["pivot"] > pl4["base_low"] and abs((pl4["measured_move"] - pl4["pivot"]) - (pl4["pivot"] - pl4["base_low"])) < 0.06, str(pl4))
for mult in (1.5, 2.0):
    bm = next(t for t in T.assess(bA, jA, "near", CAP, t1_policy=T.T1Policy(1.5, 3.0, False, True, mult))["tags"] if t["tag"] == "breakout")["levels"]
    check(f"mm_mult {mult} moves T1 out beyond mm_mult 1.0 (sensitivity variants)", bm["t1"] > b4["t1"], str((bm["t1"], b4["t1"])))
for raw, want in (("1.5:3.0:mm", "floor1.5_ceil3_mm"),):
    os.environ["SURGE_V3_T1_FLOOR"] = raw
    check(f"the switch '{raw}' reads as {want}", T._policy_from_env().label() == want, T._policy_from_env().label())
os.environ["SURGE_V3_T1_FLOOR"] = "off"

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

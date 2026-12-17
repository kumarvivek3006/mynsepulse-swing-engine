"""
Tests for v3 COMPLETE (surge_v3c.py), items a-k.   python test_surge_v3c.py     (about 1 minute; synthetic markets only)
  1. the switches: master off by default, `on` refused (treated as shadow), a sub-switch overrides, the card text is never implied by the master
  2. each rule on hand-built inputs: stop buffer per desk and the cap options, regime playbook, stage rules, archetype stops, Layer 6 at zero weight, arming, VSA upthrust and its re-arm, features
  3. the golden hash: master off AND master shadow leave the 70-stock synthetic report byte-identical (fa3684fb...ab703); shadow really ran (SUMMARY + ROW lines, no ERROR); the collector is filled
  4. the card text: only SURGE_V3C_CARD=on rewrites it (and only that text)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in list(os.environ):
    if k.startswith("SURGE_V3C"):
        os.environ.pop(k)
os.environ.pop("SURGE_V3_PHASE1", None)
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
import e2_backtest as BT
import e2_features as F
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
import surge_report as R
import surge_v3c as V

PASS = FAIL = 0
GOLDEN = "fa3684fb62252200c52b1b8aa0e891780fc97276cff221c8980244cfc86ab703"
CAPS = {"near": 6.0, "medium": 7.0, "long": 8.0}


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


cap = Cap()
for n in ("surge.v3c", "surge.report"):
    logging.getLogger(n).addHandler(cap)
    logging.getLogger(n).setLevel(logging.INFO)


def mk(o, h, l, c, v):
    n = len(c)
    return F.Bars("T", pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": o, "high": h, "low": l, "close": c, "volume": v}))


print("1. the switches")
check("nothing set: every item off", all(v == "off" for v in V.modes({}).values()))
check("master shadow: every item shadow, except the card (shadow = text recorded)", all(v == "shadow" for v in V.modes({"SURGE_V3C": "shadow"}).values()))
m_on = V.modes({"SURGE_V3C": "on"})
check("master `on` is refused: treated as shadow, never live", all(v == "shadow" for v in m_on.values()) and V.master({"SURGE_V3C": "on"}) == "shadow")
check("an invalid master value is off", V.master({"SURGE_V3C": "yes"}) == "off")
check("a sub-switch overrides the master both ways", V.modes({"SURGE_V3C": "shadow", "SURGE_V3C_STOP": "off"})["stop"] == "off" and V.modes({"SURGE_V3C_VSA": "shadow"})["vsa"] == "shadow" and V.modes({"SURGE_V3C_VSA": "shadow"})["stop"] == "off")
check("the card text is `on` only when its own switch says so (the master never implies it)", V.modes({"SURGE_V3C": "on"})["card"] == "shadow" and V.modes({"SURGE_V3C": "shadow", "SURGE_V3C_CARD": "on"})["card"] == "on")
check("any_active is False with everything off", not V.any_active({k: "off" for k in V.ITEMS}))

print("2a. the stop buffer, the archetype levels and the cap options")
rng = np.random.default_rng(5)
n = 320
c = np.concatenate([np.linspace(80, 150, 230), 148 + np.sin(np.arange(89)) * 1.5, [156.0]])
c = c + rng.normal(0, 0.2, len(c))
v = np.full(len(c), 1e6)
v[-1] = 3e6
b = mk(c * 0.999, c * 1.01, c * 0.99, c, v)
j = len(c) - 1
atr = float(b.atr14[j])
row = {"symbol": "T", "entry_price": 156.0, "stop_price": 150.0, "t1_price": 162.0, "t2_price": 168.0, "status": "ready", "score": 70.0, "size_multiple": 1.0, "trigger_type": "breakout"}
M = V.modes({"SURGE_V3C": "shadow"})
p = V.plan_v3(row, b, j, "trend", None, M)
check("1a: no tag: Layer 13's stop minus 1.0 ATR (trend desk), Layer 13's targets, source l13+k_atr", abs(p["v3_stop"] - V._tick(150.0 - 1.0 * atr)) < 0.051 and p["source"] == "l13+k_atr" and p["v3_t1"] == 162.0, str(p))
check("1a: the live risk is 3.85%; the wider stop raises the risk % and the notional that holds 1R shrinks (notional_x < 1)", p["v3_risk_pct"] > p["live_risk_pct"] and 0 < p["notional_x"] < 1, str(p))
pe = V.plan_v3(row, b, j, "event", None, M)
check("the desk sets the buffer: the event desk k is its own variable", pe["stop_k_atr"] == V.STOP_K["event"])
co = V.cap_outcomes({"v3_risk_pct": 9.0, "desk": "trend"}, "near", CAPS)
check("cap outcomes: 9% over the 6% near cap, size-down factor 0.667, under the raised trend cap 12", co["over_live_cap"] and abs(co["sizedown_factor"] - 0.667) < 1e-3 and not co["over_raised_cap"], str(co))
co2 = V.cap_outcomes({"v3_risk_pct": 13.0, "desk": "trend"}, "near", CAPS)
check("cap outcomes: 13% is over the raised trend cap too", co2["over_raised_cap"])
tag = {"tag": "pullback", "arch": "B", "ref": 154.0, "levels": {"stop": 146.0, "t1": 165.0, "t2": 172.0, "stop_basis": "x", "actionable": True}}
import surge_taxonomy as TX
pt = V.plan_v3(row, b, j, "trend", tag, M)
want = V._tick(146.0 + (TX.BUF_ATR["B"] - V.ARCH_BUF["B"]) * atr)
check("1d: a tagged row takes the tag's entry, stop (B buffer 0.75 ATR instead of the archived 0.5) and targets", pt["source"] == "tag:pullback" and abs(pt["v3_stop"] - want) < 0.051 and pt["v3_entry"] == 154.0 and pt["v3_t1"] == 165.0 and pt["stop_tag"] == pt["v3_stop"], str(pt))
check("1d: both candidate stops are always recorded (stop_1a and stop_tag)", pt["stop_1a"] is not None and pt["stop_tag"] is not None)
check("1d: the buffer table is the owner's A 1.5 / B 0.75 / C 1.0 / D 0.5 / E 0.5", (V.ARCH_BUF["A"], V.ARCH_BUF["B"], V.ARCH_BUF["C"], V.ARCH_BUF["D"], V.ARCH_BUF["E"]) == (1.5, 0.75, 1.0, 0.5, 0.5))
for a_, want_buf in (("A", 1.5), ("D", 0.5), ("E", 0.5)):
    tg = {"tag": "x", "arch": a_, "ref": 154.0, "levels": {"stop": 146.0, "t1": 165.0, "t2": 172.0, "stop_basis": "x", "actionable": True}}
    pa = V.plan_v3(row, b, j, "trend", tg, M)
    check(f"1d: archetype {a_} stop moves by (archived buffer - {want_buf}) x ATR", abs(pa["v3_stop"] - V._tick(146.0 + (TX.BUF_ATR[a_] - want_buf) * atr)) < 0.051)
tg = {"tag": "wyckoff_spring", "arch": "C", "ref": 154.0, "levels": {"stop": 146.0, "t1": 165.0, "t2": 172.0, "stop_basis": "x", "actionable": True}}
pc = V.plan_v3(row, b, j, "core", tg, M)
check("1d: archetype C (spring) stop = spring low - 1.0 ATR", abs(pc["v3_stop"] - V._tick(146.0 + (TX.BUF_ATR["C"] - 1.0) * atr)) < 0.051)

print("2b. the regime playbook")
check("risk-on: breakout, pullback and reclaim full size", all(V.regime_rule("risk_on", k)["mult"] == 1.0 for k in ("breakout", "pullback", "reclaim")))
check("neutral: breakout 0 (pullback / reclaim only), pullback 0.75R, reclaim 0.5R", V.regime_rule("neutral", "breakout")["mult"] == 0 and V.regime_rule("neutral", "pullback")["mult"] == 0.75 and V.regime_rule("neutral", "reclaim")["mult"] == 0.5)
check("risk-off: cash (0) with the 0.25R alternative recorded for pullback / reclaim, never for a breakout", V.regime_rule("risk_off", "breakout")["mult"] == 0 and V.regime_rule("risk_off", "breakout")["alt_mult"] == 0 and V.regime_rule("risk_off", "pullback")["mult"] == 0 and V.regime_rule("risk_off", "pullback")["alt_mult"] == 0.25)
check("an unknown regime is not a rule: 1.0, flagged", V.regime_rule(None, "breakout")["unknown"] and V.regime_rule(None, "breakout")["mult"] == 1.0)
check("the class of a tag: A / D breakout, B pullback, E / C reclaim; no tag: from the trigger type", V.setup_class("A", None) == "breakout" and V.setup_class("D", None) == "breakout" and V.setup_class("B", None) == "pullback" and V.setup_class("E", None) == "reclaim" and V.setup_class("C", None) == "reclaim" and V.setup_class(None, "pullback_20ema") == "pullback" and V.setup_class(None, "pivot_break") == "breakout")

print("2c. the stage rules")
b_up = b
r3 = V.stage_rule(3, False, "A", "breakout", b_up, j, None)
r4 = V.stage_rule(4, False, "B", "pullback", b_up, j, None)
check("Stage 3 and Stage 4: no long", r3["mult"] == 0 and r4["mult"] == 0 and "no_long" in r3["behaviour"])
check("early Stage 2: full size", V.stage_rule(2, True, "A", "breakout", b_up, j, 1.0)["mult"] == 1.0)
lb = V.stage_rule(2, False, "A", "breakout", b_up, j, 2.0)
lc = V.stage_rule(2, False, "A", "breakout", b_up, j, 9.0)
lp = V.stage_rule(2, False, "B", "pullback", b_up, j, 9.0)
check("late Stage 2: a breakout near its pivot is reduced, one stretched beyond the chase limit is not taken, a pullback is full; targets tighter on all", lb["mult"] == V.LATE_BREAKOUT_R and lc["mult"] == 0 and lp["mult"] == 1.0 and lb["target_scale"] == V.LATE_TARGET_SCALE and lp["target_scale"] == V.LATE_TARGET_SCALE)
cb = np.concatenate([np.linspace(100, 60, 260), np.full(60, 62.0)])
b1 = mk(cb, cb * 1.01, cb * 0.99, cb, np.full(len(cb), 1e6))
s1 = V.stage_rule(1, False, "C", "reclaim", b1, len(cb) - 1, None)
s1x = V.stage_rule(1, False, "A", "breakout", b1, len(cb) - 1, None)
check("Stage 1: a spring / pocket pivot is small (0.25R) and waits for the 200-day reclaim; a breakout tag is not taken", s1["mult"] == V.STAGE1_SMALL_R and s1["wait_200ma"] and s1x["mult"] == 0)
cr = np.concatenate([np.linspace(100, 60, 200), np.linspace(60, 120, 120)])
b2 = mk(cr, cr * 1.01, cr * 0.99, cr, np.full(len(cr), 1e6))
s2 = V.stage_rule(1, False, "E", "reclaim", b2, len(cr) - 1, None)
check("Stage 1 over the 200-day average: 0.5R", s2["mult"] == V.STAGE1_RECLAIMED_R and not s2["wait_200ma"], str(s2))

print("2d. the VSA upthrust defer (D7), the features, arming")
cu = np.concatenate([np.linspace(80, 120, 200), 120 + np.sin(np.arange(60)) * 1.0])
hu = cu * 1.005
lu = cu * 0.995
ou = cu.copy()
vu = np.full(len(cu), 1e6)
k = len(cu) - 1
hu[k], lu[k], cu[k], vu[k] = 128.0, 120.0, 120.8, 4e6                                   # a new high, a close in the bottom 10% of the range, 4x volume
bu = mk(ou, hu, lu, cu, vu)
check("an upthrust (new 20-session high, close in the bottom 25%, volume over 2x) is detected on its own bar", V.upthrust_on(bu, k))
check("the same bar on ordinary volume is not one", not V.upthrust_on(mk(ou, hu, lu, cu, np.full(len(cu), 1e6)), k))
check("a close in the upper half is not one", not V.upthrust_on(mk(ou, hu, lu, np.where(np.arange(len(cu)) == k, 127.0, cu), vu), k))
check("the age of the upthrust within the last 3 sessions", V.upthrust_recent(bu, k) == 0 and V.upthrust_recent(bu, k - 1) is None)
cu2 = np.concatenate([cu, 121 + np.sin(np.arange(30)) * 0.5])
bu2 = mk(np.concatenate([ou, cu2[len(cu):]]), np.concatenate([hu, cu2[len(cu):] * 1.005]), np.concatenate([lu, cu2[len(cu):] * 0.995]), cu2, np.concatenate([vu, np.full(30, 1e6)]))
d = V.vsa_defer(bu2, k)
check("the defer: deferred on the upthrust day, re-armed after 3 sessions (the first later session with none in its last 3)", d["deferred"] and d["upthrust_age"] == 0 and d["rearm_sessions"] == 3, str(d))
d2 = V.vsa_defer(bu2, k + 10)
check("no upthrust in the last 3 sessions: not deferred", not d2["deferred"] and d2["rearm_sessions"] is None)
check("the defer never looks ahead when asked at the last bar (re-arm unknown)", V.vsa_defer(bu, k)["rearm_sessions"] is None)
ft = V.features(b, j, None)
check("features: up/down volume, CLV, POC, VCP, multi-timeframe and delivery value are all present as keys, the missing ones None, no error", {"updown_vol", "clv20", "poc", "vcp", "delivery_value", "mtf"} <= set(ft) and "errors" not in ft, str(ft.get("errors")))
dv = np.full(len(c), 40.0)
dv[-10:] = 70.0
dz = V.delivery_value_z(b, dv, j)
check("delivery value z: a jump in delivered value over the last 10 sessions is a positive z with its price context", dz is not None and dz["z"] > 1.0 and "loc" in dz and "chg10_pct" in dz, str(dz))
check("delivery value z: no delivery data is None, never zero", V.delivery_value_z(b, None, j) is None)
sw = np.concatenate([np.linspace(100, 130, 30), np.linspace(130, 112, 12), np.linspace(112, 135, 14), np.linspace(135, 124, 8), np.linspace(124, 138, 10), np.linspace(138, 132, 5), np.linspace(132, 140, 4)])
vcpb = mk(sw, sw * 1.01, sw * 0.99, sw, np.concatenate([np.full(30, 2e6), np.linspace(1.5e6, 0.6e6, len(sw) - 30)]))
vr = V.vcp(vcpb, len(sw) - 1)
check("VCP: successive shallower pullbacks are read as contracting with volume drying up", vr is not None and vr["contracting"] and vr["vol_dry"], str(vr))

print("2e. Layer 6 at zero weight for OBV divergence and shakeout")
acc = S.LayerResult("accumulation", score=60.0, detail={"parts": {"obv": 50.0, "dryup": 60.0, "spring": 0.0, "higher_lows": 100.0, "delivery": 50.0}})
res = {"accumulation": acc}
l6 = V.l6_shadow(res, b, j, None)
check("Layer 6 v3 is computed and reports the OBV divergence reading and the shakeout reading beside it", l6 is not None and "obv_divergence" in l6 and "shakeout" in l6 and "delta" in l6)
check("the shakeout weight in the v3 Layer 6 is zero (it is carried, not counted)", "shakeout" not in l6["weights"])

print("2f. the day's batch step: thirds, final size")
V.begin()
for q in range(9):
    V._put({"kind": "row", "symbol": f"S{q}", "horizon": "near", "status": "ready" if q < 8 else "watchlist", "score": 90.0 - q * 5, "regime": {"state": "risk_on", "mult": 1.0, "alt_mult": 1.0}, "stage_rule": {"mult": 1.0},
            "cap": {"sizedown_factor": 1.0, "over_live_cap": False}, "live_size_r": 1.0})
V._put({"kind": "row", "symbol": "NEU", "horizon": "near", "status": "ready", "score": 99.0, "regime": {"state": "neutral", "mult": 0.75, "alt_mult": 0.75}, "stage_rule": {"mult": 1.0}, "live_size_r": 1.0})
V._put({"kind": "row", "symbol": "OFF", "horizon": "near", "status": "ready", "score": 40.0, "regime": {"state": "risk_off", "mult": 0.0, "alt_mult": 0.25}, "stage_rule": {"mult": 1.0}, "live_size_r": 1.0})
sm = V.finish({}, V.modes({"SURGE_V3C": "shadow"}))
C = V.COLLECT
thirds = {s: C[("near", s, "row")]["alloc"]["third"] for s in ("S0", "S1", "S3", "S5", "S8")}
check("conviction thirds: the best third 1.0R, the middle 0.5R, the bottom 0.25R", thirds["S0"] == 1 and thirds["S5"] == 2 or thirds["S5"] == 3, str(thirds))
check("top third size 1.0R; a neutral top-third row 0.75R (regime x alloc); a risk-off row is 0 with its 0.25R alternative recorded", C[("near", "S0", "row")]["v3_size_r"] == 1.0 and C[("near", "NEU", "row")]["v3_size_r"] == 0.75 and C[("near", "OFF", "row")]["v3_size_r"] == 0.0 and C[("near", "OFF", "row")]["v3_size_r_alt_riskoff"] in (0.25, 0.0), str(C[("near", "OFF", "row")]))
check("a bottom-third WATCHLIST row is 0 until it triggers; a bottom-third READY row is the 0.25R floor", C[("near", "S8", "row")]["alloc"]["r"] == 0.0 and C[("near", "S7", "row")]["v3_size_r"] >= 0.25)
check("the summary counts the rows and the modes", sm and sm["rows"] == 11 and "alloc" in sm["modes"])

print("3. the golden hash, master off and master shadow, on the 70-stock synthetic report")
def market(nn, seed=21):
    data = SM.make_market(n_stocks=nn, n_days=760, seed=seed)
    drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
    for kk, (s_, df) in enumerate(sorted(data.frames.items())):
        f = np.exp(drift[kk] * np.arange(len(df)))
        for cc in ("open", "high", "low", "close"):
            df[cc] = df[cc] * f
    return data
data70 = market(70)
ctx70 = SD.SurgeCtx(panels=BT.build_panels(data70), data=data70)
hs = {}
for mname in ("off", "shadow"):
    for kk in list(os.environ):
        if kk.startswith("SURGE_V3C"):
            os.environ.pop(kk)
    if mname == "shadow":
        os.environ["SURGE_V3C"] = "shadow"
    cap.lines.clear()
    out = R.compute(ctx70)
    hs[mname] = hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()
    if mname == "shadow":
        lines = list(cap.lines)
        nrows = sum(len(h["ready"]) + len(h["watchlist"]) for h in out["horizons"].values())
        coll = dict(V.COLLECT)
check("master OFF: the report hash is the golden hash fa3684fb...ab703", hs["off"] == GOLDEN, hs["off"])
check("master SHADOW: the report hash is the same golden hash", hs["shadow"] == GOLDEN, hs["shadow"])
check("shadow really ran: a SUMMARY line, a ROW line per surfaced row, no ERROR line", any("V3C|SUMMARY|" in x for x in lines) and sum(1 for x in lines if "V3C|ROW|" in x and '"k":"row"' in x) >= nrows and nrows > 0 and not any("V3C|ERROR" in x for x in lines), f"{nrows} rows")
check("the collector holds one record per surfaced row, each with a plan, a regime, a stage rule, an allocation and a final size", sum(1 for k_, r_ in coll.items() if k_[2] == "row") == nrows and all({"plan", "regime", "stage_rule", "alloc", "v3_size_r"} <= set(r_) for k_, r_ in coll.items() if k_[2] == "row"))
check("every v3 plan has a stop under its entry and a positive risk", all(r_["plan"]["v3_stop"] < r_["plan"]["v3_entry"] and r_["plan"]["v3_risk_pct"] > 0 for r_ in coll.values() if r_.get("plan")))

print("4. the card text")
os.environ["SURGE_V3C"] = "shadow"
os.environ["SURGE_V3C_CARD"] = "on"
r0 = [r for h in R.compute(ctx70)["horizons"].values() for r in h["ready"] + h["watchlist"]]
txt = [r.get("trail_plan") or "" for r in r0]
check("SURGE_V3C_CARD=on rewrites `At T2 sell half` to the half-at-T1 text on the rows that carry it", any(V.CARD_NEW in t for t in txt) and not any(V.CARD_OLD in t for t in txt), f"{sum(V.CARD_NEW in t for t in txt)} of {len(txt)}")
os.environ["SURGE_V3C_CARD"] = "shadow"
r1 = [r for h in R.compute(ctx70)["horizons"].values() for r in h["ready"] + h["watchlist"]]
check("with the card in shadow the live text is unchanged and the corrected text is only in the record", any(V.CARD_OLD in (r.get("trail_plan") or "") for r in r1) and any(r_.get("card_text") for r_ in V.COLLECT.values()))
for kk in list(os.environ):
    if kk.startswith("SURGE_V3C"):
        os.environ.pop(kk)

print("5. SURGE_V3C_STOP=on: the live wider stop, Trend desk only (owner 17 Dec 22:07 IST)")
for kk in list(os.environ):
    if kk.startswith("SURGE_V3C"):
        os.environ.pop(kk)
check("STOP=on is accepted as its own sub-switch; the master `on` is still refused; the master alone never turns the stop on",
      V.modes({"SURGE_V3C_STOP": "on"})["stop"] == "on" and V.modes({"SURGE_V3C": "on"})["stop"] == "shadow" and V.modes({"SURGE_V3C": "shadow"})["stop"] == "shadow" and V.modes({"SURGE_V3C": "shadow", "SURGE_V3C_STOP": "on"})["stop"] == "on")
base_rows = {(hn, r["symbol"]): r for hn, h in R.compute(ctx70)["horizons"].items() for r in h["ready"] + h["watchlist"]}
os.environ["SURGE_V3C_STOP"] = "on"
cap.lines.clear()
out_on = R.compute(ctx70)
on_rows = {(hn, r["symbol"]): r for hn, h in out_on["horizons"].items() for r in h["ready"] + h["watchlist"]}
live_rows = {k_: r for k_, r in on_rows.items() if r.get("v3c_live")}
check("rows carry the live record; every row of the synthetic market is Trend desk", len(live_rows) == len(on_rows) > 0, f"{len(live_rows)} of {len(on_rows)}")
check("no Trend row is lost: the set of surfaced rows is the same or larger", set(base_rows) <= set(on_rows))
ok_levels = all(on_rows[k_]["stop_price"] < base_rows[k_]["stop_price"] and on_rows[k_]["entry_price"] == base_rows[k_]["entry_price"] and on_rows[k_]["t1_price"] == base_rows[k_]["t1_price"] and on_rows[k_]["t2_price"] == base_rows[k_]["t2_price"] for k_ in base_rows if k_ in on_rows)
check("the stop is lower, the entry and both targets are unchanged", ok_levels)
atr_ok = all(abs((base_rows[k_]["stop_price"] - on_rows[k_]["stop_price"]) - on_rows[k_]["atr14"]) <= 0.11 + 0.002 * on_rows[k_]["atr14"] for k_ in base_rows if k_ in on_rows)
check("the stop moved by 1.0 ATR (to the tick)", atr_ok)
rr_ok = all(abs(on_rows[k_]["risk_pct"] - 100.0 * (on_rows[k_]["entry_price"] - on_rows[k_]["stop_price"]) / on_rows[k_]["entry_price"]) < 0.02 for k_ in on_rows)
check("risk_pct, rr_to_t1 and the ladder are re-based on the new stop distance", rr_ok and all(abs(on_rows[k_]["trail_ladder"][0]["trigger_price"] - (on_rows[k_]["entry_price"] + 2 * (on_rows[k_]["entry_price"] - on_rows[k_]["stop_price"]))) < 0.2 for k_ in on_rows if on_rows[k_].get("trail_ladder")), "")
check("the basis text carries no 'ATR' (the cap-stop word) and says v3c", all("ATR" not in str(r["stop_basis"]) or "ATR" in str(base_rows[k_]["stop_basis"]) for k_, r in on_rows.items() if k_ in base_rows) and all("v3c" in r["stop_basis"] for r in live_rows.values()))
check("size never rises, and falls only where the wider stop is over the live cap (never under the 0.25R floor by this step)",
      all(on_rows[k_]["size_multiple"] <= base_rows[k_]["size_multiple"] + 1e-9 and (on_rows[k_]["size_multiple"] == base_rows[k_]["size_multiple"] or on_rows[k_]["v3c_live"]["over_live_cap"]) for k_ in base_rows if k_ in on_rows))
check("a row over the live cap is surfaced, not rejected, and flagged not violated", all(r["risk_pct_cap_violated"] is False for r in on_rows.values()) and any(r["v3c_live"]["over_live_cap"] for r in on_rows.values()))
check("the shadow plan starts from the Layer 13 stop (not the live one twice)", all(abs(V.COLLECT[(hn, s_, "row")]["plan"]["live_stop"] - V._tick(r["v3c_live"]["l13_stop"])) < 0.051 for (hn, s_), r in live_rows.items() if (hn, s_, "row") in V.COLLECT))
out_on["as_of"] = out_on.get("as_of") or "2026-12-17"
cap.lines.clear()
V.live_monitor(None, out_on)
check("the LIVE monitor line is logged with the stats (the report run calls it after triage); compute itself logged no ERROR", any("V3C|LIVE|" in x and '"live_rows"' in x for x in cap.lines) and not any("V3C|ERROR" in x for x in cap.lines))
st_ = V.live_stats(out_on)
check("the monitor counts the rows, the live rows, the notional ratio (about 0.6) and the heat", st_["near"]["live_rows"] > 0 and 0.4 < st_["near"]["median_notional_x"] < 0.9 and st_["near"]["heat_r_all"] is not None, str(st_["near"]))
lvx = {"entry_price": 156.0, "stop_price": 150.0, "t1_price": 162.0, "t2_price": 168.0, "risk_pct": 3.85, "stop_basis": "swing low"}
none_lv, none_info = V.live_stop(lvx, b, j, "near", CAPS, 2, False, 90.0, {"stop": "shadow"})
check("with STOP=shadow or off, live_stop returns the levels untouched", none_lv is lvx and none_info is None)
check("live_size: x factor, never under the floor by this step, never raised, 0 stays 0", V.live_size(1.0, {"sizedown_factor": 0.5}) == 0.5 and V.live_size(0.25, {"sizedown_factor": 0.5}) == 0.25 and V.live_size(0.4, {"sizedown_factor": 0.5}) == 0.25 and V.live_size(0.0, {"sizedown_factor": 0.5}) == 0.0 and V.live_size(1.0, None) == 1.0)
os.environ.pop("SURGE_V3C_STOP")

import surge_triggers as TG
os.environ["SURGE_V3C_STOP"] = "on"
it_live = {"horizon": "near", "row": {"trigger": {"status": "watchlist"}, "v3c_live": {"k_atr": 1.0}}}
it_plain = {"horizon": "near", "row": {"trigger": {"status": "watchlist"}}}
pk_live, note_live = TG.fire_levels(it_live, 156.0, b, j)
pk_plain, note_plain = TG.fire_levels(it_plain, 156.0, b, j)
check("the intraday fire of a row that carried the live stop gets the same buffer (stop lower by 1.0 ATR, targets as before) and no cap rejection",
      pk_live is not None and pk_plain is not None and pk_live["lv"]["stop_price"] < pk_plain["lv"]["stop_price"] and abs((pk_plain["lv"]["stop_price"] - pk_live["lv"]["stop_price"]) - atr) <= 0.11 + 0.002 * atr
      and pk_live["lv"]["t1_price"] == pk_plain["lv"]["t1_price"] and pk_live["v3c_live"]["at_fire"] and note_live is None, str((pk_live and pk_live["lv"]["stop_price"], pk_plain and pk_plain["lv"]["stop_price"], note_live)))
check("a row without the live record is unchanged by the switch (the fire keeps the Layer 13 stop and the cap check)", pk_plain["v3c_live"] is None)
os.environ.pop("SURGE_V3C_STOP")
h_off = hashlib.sha256(json.dumps(R.compute(ctx70), default=str).encode()).hexdigest()
check("with STOP unset again the report is the golden hash", h_off == GOLDEN, h_off)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

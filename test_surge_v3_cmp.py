"""
Tests for the 79e24f4 comparator (surge_v3_cmp.py), owner's order of 12 Dec 2026 16:25 IST.   python test_surge_v3_cmp.py
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0")]:
    os.environ.pop(k)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_p0 as P0
import surge_p0_size as SZ
import surge_report as R
import surge_shadow_store as SS
import surge_v3 as V3
import surge_v3_cmp as CMP

PASS = FAIL = 0
GOLDEN = "fa3684fb62252200c52b1b8aa0e891780fc97276cff221c8980244cfc86ab703"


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
logging.getLogger().addHandler(cap)
logging.getLogger().setLevel(logging.INFO)


def hsh(o):
    return hashlib.sha256(json.dumps(o, default=str).encode()).hexdigest()


print("1. when the comparator runs")
check("master off / shadow: not active (off is 79e24f4 byte for byte, shadow already is)", not CMP.active({}) and not CMP.active({"SURGE_V3_PHASE1": "off"}) and not CMP.active({"SURGE_V3_PHASE1": "shadow"}))
check("master on: active; one component on: active", CMP.active({"SURGE_V3_PHASE1": "on"}) and CMP.active({"SURGE_V3_L12": "on"}))
check("SURGE_V3_CMP=off silences it even with the master on", not CMP.active({"SURGE_V3_PHASE1": "on", "SURGE_V3_CMP": "off"}))

print("2. the report comparator on a 70-stock synthetic market, master on")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s_, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for cc in ("open", "high", "low", "close"):
        df[cc] = df[cc] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
os.environ["SURGE_V3_PHASE1"] = "on"
P0.MODE = V3.log_only(V3.resolve("hardzero"))
SZ.MODE = V3.log_only(V3.resolve("sizingv2"))
cap.lines.clear()
on_out = R.compute(ctx)
lines_plain = [x for x in cap.lines if x.startswith(("SURGE|SURFACED|", "SURGE|DISMISS|", "SURGE|CONVERT|"))]
h_on = hsh(on_out)
cap.lines.clear()
res = CMP.compare_report(ctx, on_out)
lines_cmp = list(cap.lines)
check("the comparator returned a result and did not touch the `on` report", res is not None and hsh(on_out) == h_on)
check("THE 79e24f4 PASS REPRODUCES THE 79e24f4 REPORT EXACTLY: its hash is the golden fa3684fb...ab703", hsh(res["off_out"]) == GOLDEN, hsh(res["off_out"]))
check("the switches, the D1 / D2 modes and the layer registry are back as the `on` environment says (L10 / L11 registered)", os.environ.get("SURGE_V3_PHASE1") == "on" and P0.MODE == "shadow" and SZ.MODE == "shadow" and "price_action" in R.LAYER_FNS and "entry_refinement" in R.LAYER_FNS)
check("the comparator pass logged no D1 / D2 shadow lines (they are not written twice)", not [x for x in lines_cmp if x.startswith(("SURGE|SURFACED|", "SURGE|DISMISS|", "SURGE|CONVERT|", "SURGE|SIZE|", "SURGE|P0|"))], str(len(lines_cmp)))
rep = [json.loads(x.split("SURGE|CMP|REPORT|", 1)[1]) for x in lines_cmp if x.startswith("SURGE|CMP|REPORT|")]
sm = [json.loads(x.split("SURGE|CMP|REPORTSUM|", 1)[1]) for x in lines_cmp if x.startswith("SURGE|CMP|REPORTSUM|")]
check("one REPORT line per horizon and one REPORTSUM per run", len(rep) == 3 and len(sm) == 1 and {x["h"] for x in rep} == {"near", "medium", "long"})
off_rows = {hn: {r["symbol"] for r in res["off_out"]["horizons"][hn]["ready"] + res["off_out"]["horizons"][hn]["watchlist"]} for hn in on_out["horizons"]}
on_rows = {hn: {r["symbol"] for r in on_out["horizons"][hn]["ready"] + on_out["horizons"][hn]["watchlist"]} for hn in on_out["horizons"]}
check("the REPORT line says exactly who 79e24f4 surfaced and Phase 1 does not (dropped) and the reverse (added)", all({d["symbol"] for d in x["dropped_by_phase1"]} == off_rows[x["h"]] - on_rows[x["h"]] and {d["symbol"] for d in x["added_by_phase1"]} == on_rows[x["h"]] - off_rows[x["h"]] and x["n_79e24f4"] == len(off_rows[x["h"]]) and x["n_phase1"] == len(on_rows[x["h"]]) for x in rep))
check("no level moved between the two reports on any common row (Phase 1 adds fields, not levels)", all(not x["levels_moved"] for x in rep) and sm[0]["levels_moved"] == 0)
check("the summary adds up the lines", sm[0]["dropped"] == sum(len(x["dropped_by_phase1"]) for x in rep) and sm[0]["added"] == sum(len(x["added_by_phase1"]) for x in rep) and sm[0]["modes"]["l12"] == "on")
check("the comparator lines are shadow-store kinds (captured into surge_shadow_rows when persistence is on)", all(SS.parse(x) is not None for x in lines_cmp if x.startswith("SURGE|CMP|")), "")
cap.lines.clear()
again = R.compute(ctx)
check("after the comparator the `on` report computes exactly as before (no state leaked from the off pass)", hsh(again) == h_on and [x for x in cap.lines if x.startswith(("SURGE|SURFACED|", "SURGE|DISMISS|", "SURGE|CONVERT|"))] == lines_plain)

print("3. failures never reach the live path")
saved = R.compute
R.compute = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
cap.lines.clear()
r2 = CMP.compare_report(ctx, on_out)
R.compute = saved
check("a failing comparator pass returns None, logs an ERROR line, and restores everything", r2 is None and any("SURGE|CMP|ERROR" in x for x in cap.lines) and os.environ.get("SURGE_V3_PHASE1") == "on" and P0.MODE == "shadow" and "price_action" in R.LAYER_FNS)

print("4. trigger and Event comparators")
cap.lines.clear()
CMP.trigger_blocked([{"symbol": "PNB", "horizon": "near", "leg": "pivot_break", "reasons": ["volume_not_confirmed"]}], {("PNB", "near"): {"entry_price": 101.0, "trigger_price": 100.5, "stop_price": 95.0, "t1_price": 110.0, "t2_price": 118.0, "note": None}})
CMP.trigger_blocked([{"symbol": "KOTAKBANK", "horizon": "medium", "leg": "pivot_break", "reasons": ["fire_without_levels"]}], {("KOTAKBANK", "medium"): {"entry_price": 1700.0, "trigger_price": 1699.0, "stop_price": None, "note": "levels_failed: ValueError"}})
CMP.event_blocked([{"symbol": "AFFLE", "detector": "gap_and_go", "score": 71.0, "entry": 1500.0, "stop": 1440.0, "t1": 1600.0, "gap_pct": 6.1}], [["gap_volume_below_5x"]])
tl = [json.loads(x.split("SURGE|CMP|TRIGGER|", 1)[1]) for x in cap.lines if x.startswith("SURGE|CMP|TRIGGER|")]
el = [json.loads(x.split("SURGE|CMP|EVENT|", 1)[1]) for x in cap.lines if x.startswith("SURGE|CMP|EVENT|")]
check("TRIGGER lines carry what 79e24f4 would have written as READY (levels, or the failure when the levels failed)", len(tl) == 2 and tl[0]["s"] == "PNB" and tl[0]["stop"] == 95.0 and tl[0]["would_have_published"] == "READY" and tl[1]["stop"] is None and "levels_failed" in tl[1]["levels_failed"], str(tl))
check("EVENT lines carry the pick 79e24f4 would have published", len(el) == 1 and el[0]["s"] == "AFFLE" and el[0]["detector"] == "gap_and_go" and el[0]["stop"] == 1440.0 and el[0]["would_have_published"] is True, str(el))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "surge_triggers.py")).read() + open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "e2_live.py")).read() + open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "surge_report.py")).read()
check("the three live hooks are wired: report run(), the trigger monitor's L12 block, the Event Desk's L12 block", "CMP.compare_report" in src and "CMP.trigger_blocked" in src and "CMP.event_blocked" in src)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

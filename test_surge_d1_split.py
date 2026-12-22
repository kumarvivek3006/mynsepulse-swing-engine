"""test_surge_d1_split.py — R-130 the D1 size split (SURGE_D1_SPLIT). python3 test_surge_d1_split.py (no database)"""
from __future__ import annotations

import copy
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_D1_SPLIT", "SURGE_D1_SPLIT_HORIZONS", "SURGE_WEAK_CONV"):
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_d1_split as DS
import surge_data as SD
import surge_report as R
import surge_trades as TR
import surge_weak as WK

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok   ' if cond else 'FAIL '} {name}  {'' if cond else detail}")


S1, BC, NA = "stage_graduate_to_core", "below_tier_cut", "not_actionable"
print("1. switch and rule")
check("default off, garbage off, shadow and on accepted", [DS.mode({}), DS.mode({"SURGE_D1_SPLIT": "yes"}), DS.mode({"SURGE_D1_SPLIT": "shadow"}), DS.mode({"SURGE_D1_SPLIT": "ON"})] == ["off", "off", "shadow", "on"])
check("the rule by conversion set", [DS.watch_only(x) for x in ([S1], [BC], [NA], [BC, NA], [S1, BC], [NA, S1], [BC, NA, S1], [], None)] == [False, True, True, True, True, True, True, False, False])


def row(sym, conv, size=0.25, on=0.75, status="watchlist", **kw):
    r = {"symbol": sym, "status": status, "tier": "A", "score": 70.0, "stop_price": 95.0, "size_multiple": size, "trigger_condition": "Buy above 101 | Size: 0.25R now, 0.75R on trigger",
         "trigger_label": "Buy-stop 101 — 0.25R now, 0.75R on trigger", **kw}
    if conv:
        r["d1_converted"] = conv
    if on is not None:
        r.update(on_trigger_size=on, size_effective_r=size, size_state="pre_trigger_cap")
    return r


def rep():
    def h():
        return {"counts": {}, "ready": [row("RDY", [BC], 0.25, None, "ready", actionable_tier="A", size_decomposition={"formula": "x = 0.25R", "size_after": 0.25}), row("NAT", None, 1.0, None, "ready")],
                "watchlist": [row("ST1", [S1]), row("BCT", [BC]), row("NOA", [NA]), row("MIX", [S1, NA]), row("WK0", [BC], 0.0, 0.0), row("TRC", None, 0.25, None)]}
    return {"horizons": {k: h() for k in ("near", "medium", "long")}}


base = rep()
o = copy.deepcopy(base)
check("off: nothing moves", DS.apply(o, "off") == {} and o == base)
o = copy.deepcopy(base)
c = DS.apply(o, "shadow")
check("shadow: rows untouched, counts returned", o == base and c["near"]["zeroed"] == 4 and c["near"]["kept"] == 1 and c["near"]["already_zero"] == 1, str(c["near"]))
o = copy.deepcopy(base)
c = DS.apply(o, "on")
g = {r["symbol"]: r for r in o["horizons"]["near"]["ready"] + o["horizons"]["near"]["watchlist"]}
b0 = {r["symbol"]: r for r in base["horizons"]["near"]["ready"] + base["horizons"]["near"]["watchlist"]}
check("on: the four split types are 0R before and after the trigger", all(not g[s].get(k) for s in ("RDY", "BCT", "NOA", "MIX") for k in DS.SIZE_KEYS))
check("Stage 1 alone, natural, Tier C and already-zero rows are byte-identical", all(g[s] == b0[s] for s in ("ST1", "NAT", "TRC", "WK0")))
check("long is out of scope and unchanged", o["horizons"]["long"]["ready"] == base["horizons"]["long"]["ready"] and o["horizons"]["long"]["watchlist"] == base["horizons"]["long"]["watchlist"] and c["long"]["zeroed"] == 0)
check("no row disappears and score, tier and stop do not move", all((g[s]["score"], g[s]["tier"], g[s]["stop_price"]) == (b0[s]["score"], b0[s]["tier"], b0[s]["stop_price"]) for s in b0) and set(g) == set(b0))
check("texts no longer promise a size on trigger", all("on trigger" not in g[s]["trigger_condition"] + g[s]["trigger_label"] and "0R, watch-only" in g[s]["trigger_condition"] for s in ("BCT", "NOA", "MIX")), g["BCT"]["trigger_condition"])
check("previous sizes are kept", g["BCT"]["size_multiple_before_split"] == 0.25 and g["BCT"]["on_trigger_size_before_split"] == 0.75)
check("a watch-only row is not actionable; its breakdown ends at 0", g["RDY"]["actionable_tier"] is None and g["RDY"]["size_decomposition"]["size_after"] == 0.0)
check("before / after counts of sized rows", (c["near"]["sized_before"], c["near"]["sized_after"]) == (7, 3), str(c["near"]))
again = copy.deepcopy(o)
DS.apply(again, "on")
check("idempotent on rows", again["horizons"]["near"]["watchlist"] == o["horizons"]["near"]["watchlist"])
snap = TR.snapshot_of(g["BCT"], "2026-12-23")
check("the trade snapshot reads 0 (not the natural size), so a fire opens no trade", snap["size_multiple"] == 0.0, str(snap.get("size_multiple")))
check("Stage 1 alone still snapshots its natural size", TR.snapshot_of(g["ST1"], "2026-12-23")["size_multiple"] == 0.75)

o = copy.deepcopy(base)
ex = row("EXH", [BC]); o["horizons"]["near"]["excluded"], o["horizons"]["near"]["skipped_exhausted"] = [ex, row("EXN", None)], [ex, copy.deepcopy(ex)]
o["horizons"]["long"]["excluded"] = [row("EXL", [BC])]
c = DS.apply(o, "on")
check("excluded / exhausted lists: converted rows zeroed once per object, natural and long rows untouched", c["near"]["excluded_zeroed"] == 2 and ex["on_trigger_size"] == 0.0 and o["horizons"]["near"]["excluded"][1]["size_multiple"] == 0.25
      and o["horizons"]["long"]["excluded"][0]["size_multiple"] == 0.25 and c["near"]["sized_after"] == 3, str(c["near"]))

print("2. a computed report with D1 on")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for col in ("open", "high", "low", "close"):
        df[col] = df[col] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
os.environ.update(SURGE_P0_D1_LIVE="on", SURGE_REGIME_SIZING="on", SURGE_EXH_DEFER="on", SURGE_ACTIONABLE_TIER="on")
out = R.compute(ctx)
for k in ("SURGE_P0_D1_LIVE", "SURGE_REGIME_SIZING", "SURGE_EXH_DEFER", "SURGE_ACTIONABLE_TIER"):
    os.environ.pop(k, None)
os.environ["SURGE_WEAK_HORIZONS"] = "near,medium"
WK.apply(out, "on")
pre = copy.deepcopy(out)
c = DS.apply(out, "on")
print("     ", json.dumps(c.get("near")))
rows = [(hn, a, b) for hn in out["horizons"] for l in ("ready", "watchlist") for a, b in zip(pre["horizons"][hn][l], out["horizons"][hn][l])]
check("real rows exist for the split types", sum(x["zeroed"] for x in c.values()) > 0, str(c))
check("near / medium: every converted row other than Stage 1 alone is 0R, everywhere", all(not (b.get("size_multiple") or b.get("on_trigger_size")) for hn, a, b in rows if hn != "long" and DS.watch_only(a.get("d1_converted"))))
check("every other row is byte-identical", all(a == b for hn, a, b in rows if hn == "long" or not DS.watch_only(a.get("d1_converted"))))
check("the report still serialises", bool(json.dumps(out, default=str)))
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

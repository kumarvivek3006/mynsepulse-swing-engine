"""
Tests for COILING and the accumulation ingredients (surge_coil.py, 15 Dec 2026). Synthetic only.   python test_surge_coil.py
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_arming as AR
import surge_coil as C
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


def bars(c, v=None, spread=0.01, close_pos=None):
    c = np.asarray(c, float)
    n = len(c)
    v = np.full(n, 1e6) if v is None else np.asarray(v, float)
    h, l = c * (1 + spread), c * (1 - spread)
    obv = np.cumsum(np.where(np.diff(c, prepend=c[0]) > 0, v, np.where(np.diff(c, prepend=c[0]) < 0, -v, 0.0)))
    return SimpleNamespace(o=c, h=h, l=l, c=c, v=v, obv=obv, n=n, high52=np.maximum.accumulate(h), relvol=np.full(n, 1.0), range_atr=np.full(n, 1.0), close_pos=np.full(n, 0.5),
                           atr_pct=np.full(n, 2.0))


print("switch resolution")
check("COILING with nothing set follows the master as SHADOW at most: master off is off", V3.resolve_shadow_default("coiling", {"SURGE_V3_PHASE1": "off"}) == "off")
check("master on, own variable unset: shadow (never on by itself)", V3.resolve_shadow_default("coiling", {"SURGE_V3_PHASE1": "on"}) == "shadow")
check("master shadow, own variable unset: shadow", V3.resolve_shadow_default("coiling", {"SURGE_V3_PHASE1": "shadow"}) == "shadow")
check("own variable on: on, whatever the master says", V3.resolve_shadow_default("coiling", {"SURGE_V3_PHASE1": "off", "SURGE_V3_COILING": "on"}) == "on")
check("own variable off wins over the master", V3.resolve_shadow_default("coiling", {"SURGE_V3_PHASE1": "on", "SURGE_V3_COILING": "off"}) == "off")
check("on() and active() agree", C.on({"SURGE_V3_COILING": "on"}) and C.active({"SURGE_V3_COILING": "shadow"}) and not C.on({"SURGE_V3_COILING": "shadow"}))

print("ingredients")
rng = np.random.default_rng(3)
c = 100 + np.cumsum(rng.standard_normal(200) * 0.4)
v = np.where(np.diff(c, prepend=c[0]) > 0, 2e6, 1e6)                          # up days on double volume
b = bars(c, v)
check("up/down volume is above 1 when up days carry more volume", C.up_down_volume(b, 150) > 1.4, str(C.up_down_volume(b, 150)))
vd = np.where(np.diff(c, prepend=c[0]) > 0, 1e6, 2e6)
check("and below 1 when down days carry more", C.up_down_volume(bars(c, vd), 150) < 0.7)
check("too little history returns None", C.up_down_volume(b, 10) is None)
bh = bars(c)
bh.c = bh.h.copy()
check("a close on the high gives CLV +1", abs(C.clv_mean(bh, 100) - 1.0) < 1e-6)
bl = bars(c)
bl.c = bl.l.copy()
check("a close on the low gives CLV -1", abs(C.clv_mean(bl, 100) + 1.0) < 1e-6)
flat = bars(np.full(120, 100.0), spread=0.0)
check("a flat series has no profile (no range): None, not a crash", C.poc_reading(flat, 100) is None)
cc = np.r_[np.linspace(90, 110, 30), np.full(60, 100.0) + rng.standard_normal(60) * 0.3]
bp = bars(cc, spread=0.004)
pr = C.poc_reading(bp, 89)
check("the point of control sits in the long flat cluster near 100", pr is not None and abs(pr["poc"] - 100) < 1.5 and pr["in_value"], str(pr))
o = C.obv_reading(b, 150)
check("OBV slope is positive when up days carry the volume", o["slope"] > 0.05, str(o))

print("delivery in context")
dv = np.full(200, 40.0)
dv[190:] = 70.0
dv[:190] += rng.standard_normal(190) * 3
low_loc = bars(np.linspace(130, 100, 200))
low_loc.high52 = np.full(200, 140.0)
d1 = C.delivery_context(dv, low_loc, 199)
check("delivery rising at the base low reads as accumulation", d1 is not None and d1["z"] > 1 and d1["accumulation"] and not d1["distribution_warning"], str(d1))
hi_loc = bars(np.r_[np.linspace(100, 130, 150), np.full(50, 130.0)])
hi_loc.high52 = np.full(200, 131.0)
hi_loc.c = hi_loc.l.copy() * 1.0                                               # closes on the lows: negative CLV
d2 = C.delivery_context(dv, hi_loc, 199)
check("high delivery at the range high with weak closes is a distribution warning, not accumulation", d2 is not None and d2["distribution_warning"] and not d2["accumulation"], str(d2))
check("the score is above 50 for accumulation, below 50 for the warning, and None without data", C.deliv_ctx_score(d1) > 50 and C.deliv_ctx_score(d2) < 50 and C.deliv_ctx_score(None) is None)
check("no delivery data: None, never a zero", C.delivery_context(None, low_loc, 199) is None)

print("assessment")
n = 260
up = np.r_[np.linspace(60, 100, 200), 100 + np.cumsum(rng.standard_normal(60) * 0.15)]
ba = bars(up, np.where(np.diff(up, prepend=up[0]) > 0, 1.6e6, 1.0e6), spread=0.006)
ba.high52 = np.full(n, float(up.max()) * 1.05)
m = {"distance_to_pivot_pct": 5.0, "atr_pct_rank": 20.0, "swing_lows": [96.0, 97.0], "rs_percentile": 90.0}
a = C.assess(ba, 255, 2, True, m, None, None)
check("a tight base 5% under the pivot with rising flow, rising lows and strong RS passes the distance and the ATR criterion", a["criteria"]["distance"] and a["criteria"]["atr"] and a["criteria"]["rs"] and a["criteria"]["lows"], str(a["criteria"]))
check("the score is the count of passed criteria and total is 8", a["score"] == sum(a["criteria"].values()) and a["total"] == 8)
far = C.assess(ba, 255, 2, True, {**m, "distance_to_pivot_pct": 9.5}, None, None)
check("10% under the pivot fails the distance precondition: never ok, whatever the score", not far["criteria"]["distance"] and not far["ok"])
broken = C.assess(ba, 255, 3, False, m, None, None)
check("Stage 3 is never COILING", not broken["ok"] and not broken["criteria"]["base"])
weak = C.assess(ba, 255, 2, False, {**m, "atr_pct_rank": 90.0, "rs_percentile": 20.0, "swing_lows": [97.0, 90.0]}, None, None)
check("a late Stage 2 (not early) with wide ATR, weak RS and falling lows fails the base, ATR, RS and lows criteria", not any(weak["criteria"][k] for k in ("base", "atr", "rs", "lows")) and not weak["ok"])
check("size is the provisional floor 0.25R, 0.5R at the high score; never above 0.5R", a["size"] in (C.COIL_SIZE_BASE, C.COIL_SIZE_HIGH) and C.COIL_SIZE_HIGH <= 0.5)
rf = C.row_fields(a, ["not_actionable"])
check("row fields are all v3_* (the comparator allows additive v3_ keys) and carry the reasons", all(k.startswith("v3_") for k in rf) and rf["v3_coil_admitted_via"] == ["not_actionable"])

print("arming knobs (defaults are the old behaviour)")
check("R-79: COIL_MAX_DIST default is 5 (was 8), ATR<=20 is a separate shadow flag that is not in the criteria or the score", C.COIL_MAX_DIST == 5.0 and C.COIL_ATR20_PCTL == 20.0 and "atr20" in a and "atr20" not in a["criteria"] and a["score"] == sum(a["criteria"].values()) and len(a["criteria"]) == 8)
check("defaults: RS mode 'high' and ARMED needs 8", AR.RS_MODE == "high" and AR.ARMED_MIN == 8)
mm = {"rs_percentile": 88, "rs_at_high": False, "rs_at_high_63": True, "rs_rising_20": False}
check("rs_leading: the old rule says no, pct85 and the interim rule say yes", not AR.rs_leading_from(mm, "high") and AR.rs_leading_from(mm, "pct85") and AR.rs_leading_from(mm, "interim") and AR.rs_leading_from(mm, "high63"))
check("missing RS inputs are False in every mode", not any(AR.rs_leading_from({"rs_percentile": None, "rs_at_high": None, "rs_at_high_63": None, "rs_rising_20": None}, md) for md in AR.RS_MODES))
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

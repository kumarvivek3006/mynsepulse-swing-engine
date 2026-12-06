"""
Tests for the arming sub-layer (surge_arming.py), 6 Dec. Synthetic only.   python test_surge_arming.py
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_arming as A
import surge_report as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def make_bars(close, spread, vol, sym="COIL"):
    n = len(close)
    c = np.asarray(close, float)
    sp = np.asarray(spread, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": c, "high": c * (1 + sp), "low": c * (1 - sp), "close": c, "volume": np.asarray(vol, float)})
    return F.Bars(sym, df)


def coil(tight=True, dry=True, lows_rising=True, trend=True, spread_end=0.006):
    """A 260-session advance, then a 70-session base under a peak at bar 262: contraction in range and volume, three rising swing lows, five tight closes."""
    t = np.arange(260)
    adv = 100 * np.exp(0.004 * t) if trend else 600 - 1.2 * t          # no trend: a long decline into the base, 200-day average above price
    knots_x = [260, 262, 275, 285, 296, 303, 312, 320, 324, 325, 326, 327, 328, 329]
    low2 = 278 if lows_rising else 268
    low3 = 284 if lows_rising else 262
    knots_y = [adv[-1], 290, 270, 288, low2, 289, low3, 287.5, 287.0, 287.2, 287.0, 287.4, 287.2 if tight else 281.0, 287.3 if tight else 295.0]
    base = np.interp(np.arange(260, 330), knots_x, knots_y)
    close = np.concatenate([adv, base])
    spread = np.concatenate([np.full(260, 0.02), np.linspace(0.02, spread_end, 70)])
    vol = np.concatenate([np.full(320, 1e6), np.full(10, 4e5 if dry else 1.1e6)])
    return make_bars(close, spread, vol)


b = coil()
j = b.n - 1
rs = np.concatenate([np.linspace(60, 80, 100), np.linspace(80, 95, 27)])
trig = R.classify(b, j, rs)
check("the coil classifies as an un-broken watchlist setup near the high", trig["status"] == "watchlist" and trig["near_high"], str(trig))

ok, val = A.criteria(b, j, rs, 2, "neutral")
check("all eight criteria are true on the coil", all(ok.values()), f"{ok} {val}")
check("the values carry their evidence (distance, ATR rank, volume ratio, swing lows, close range)", val["distance_to_pivot_pct"] < 3 and val["atr_pct_rank"] <= 30 and val["volume_ratio"] < 0.7 and len(val["swing_lows"]) >= 3 and val["close_range_pct"] <= 2, str(val))
a = A.assess(b, j, trig, rs, 2, "neutral")
pivot = float(b.high52[j])
check("ARMED: state, 8 of 8, buy-stop at pivot + 0.25% rounded up to the tick, expiry set, no retest zone", a["setup_state"] == "armed" and a["arming_criteria_met"] == 8 and a["arm_order_price"] == A._tick_up(pivot * 1.0025) and
      a["arm_order_price"] > pivot and a["arm_expiry_sessions"] == 5 and a["pullback_retest_zone"] is None, str(a))
check("the arm order sits above the pivot the funnel calls a breakout, so a fired order is a READY the same session", a["arm_order_price"] > float(b.high52[j]))

print("each criterion alone can stop it being ARMED")
cases = {
    "pivot_proximity": (coil(), None, 2, "neutral", {"PROX": 0.1}),
    "atr_contraction": (coil(spread_end=0.02), rs, 2, "neutral", {}),
    "volume_dryup": (coil(dry=False), rs, 2, "neutral", {}),
    "higher_lows": (coil(lows_rising=False), rs, 2, "neutral", {}),
    "ma_alignment": (coil(trend=False), rs, 2, "neutral", {}),
    "rs_leading": (coil(), np.concatenate([np.linspace(95, 80, 100), np.linspace(80, 70, 27)]), 2, "neutral", {}),
    "tight_closes": (coil(tight=False), rs, 2, "neutral", {}),
    "sector_regime": (coil(), rs, 9, "neutral", {}),
}
for name, (bb, rr, sec, reg, extra) in cases.items():
    jj = bb.n - 1
    old = A.PROX_PCT
    if "PROX" in extra:
        A.PROX_PCT = extra["PROX"]
    tr = R.classify(bb, jj, rr)
    res = A.assess(bb, jj, tr, rr, sec, reg)
    A.PROX_PCT = old
    check(f"{name} false -> not armed, and it is the criterion that failed", res["setup_state"] != "armed" and res["arming_criteria_detail"][name] is False, f"{res['setup_state']} {res['arming_criteria_detail']}")

print("unknown inputs are false and named, never silently true")
ok_u, val_u = A.criteria(b, j, None, None, None)
check("no RS history and no sector: rs_leading and sector_regime are false and listed unknown", ok_u["rs_leading"] is False and ok_u["sector_regime"] is False and {"rs_leading", "sector_regime"} <= set(val_u["unknown"]), str(val_u["unknown"]))
check("...so a candidate with unknown inputs can never be ARMED", A.assess(b, j, trig, None, None, None)["setup_state"] != "armed")

print("watching / watchlist")
a_w = A.assess(coil(dry=False), coil(dry=False).n - 1, R.classify(coil(dry=False), coil(dry=False).n - 1, rs), rs, 2, "neutral")
check("seven of eight and near the high is WATCHING (needs more coiling), with no arm order", a_w["setup_state"] == "watching" and a_w["arming_criteria_met"] == 7 and a_w["arm_order_price"] is None, str(a_w["setup_state"]))
fb = dict(trig, failed_breakout=True)
check("a failed breakout is never ARMED even with eight of eight", A.assess(b, j, fb, rs, 2, "neutral")["setup_state"] == "watching")
fb2 = coil(trend=False, dry=False, lows_rising=False)
far = A.assess(fb2, fb2.n - 1, {"status": "watchlist", "failed_breakout": False}, None, None, None)
check("few criteria: WATCHLIST", far["setup_state"] == "watchlist" and far["arming_criteria_met"] < A.WATCHING_MIN, str(far["arming_criteria_met"]))

print("regime does not block unless switched on")
a_r = A.assess(b, j, trig, rs, 2, "risk_off")
check("risk_off, default: still ARMED (regime sizes, never blocks)", a_r["setup_state"] == "armed" and a_r["arming_values"]["regime_state"] == "risk_off")
A.REGIME_BLOCKS = True
check("risk_off with SURGE_ARM_REGIME_BLOCKS=1: not armed", A.assess(b, j, trig, rs, 2, "risk_off")["setup_state"] != "armed")
A.REGIME_BLOCKS = False

print("ready rows: fresh vs late")
def ready_bars(days_ago, ext_pct):
    n = 300
    c = np.full(n, 100.0)
    c[:] = np.linspace(80, 99.0, n)
    k = n - 1 - days_ago
    c[k:] = 99.0 * (1 + ext_pct / 100.0)
    c[k - 1] = 98.8
    v = np.full(n, 1e6); v[k] = 3e6
    return make_bars(c, np.full(n, 0.005), v)
def state_for(days_ago, ext):
    bb = ready_bars(days_ago, ext)
    jj = bb.n - 1
    tr = R.classify(bb, jj, None)
    return tr, A.assess(bb, jj, tr, None, None, None)
tr0, s0 = state_for(0, 0.6)
check("broke out today, 0.6% over the pivot: FRESH", tr0["status"] == "ready" and tr0["sessions_ago"] == 0 and s0["setup_state"] == "fresh" and s0["pullback_retest_zone"] is None, str((tr0, s0["setup_state"])))
tr1, s1 = state_for(1, 0.9)
check("broke out yesterday, 0.9% over: FRESH", tr1["status"] == "ready" and s1["setup_state"] == "fresh", str((tr1["status"], s1["setup_state"])))
tr2, s2 = state_for(0, 3.3)
check("broke out today but the close is already 3.3% over the pivot (a gap): LATE, entry is chasing", s2["setup_state"] == "late", str(s2["setup_state"]))
tr3, s3 = state_for(4, 0.5)
check("broke out 4 sessions ago, still near the pivot: LATE (age alone makes it late)", tr3["status"] == "ready" and tr3["sessions_ago"] == 4 and s3["setup_state"] == "late", str((tr3, s3["setup_state"])))
piv = tr3["pivot"]
check("LATE carries the retest zone pivot-1.5% .. pivot, ticked", s3["pullback_retest_zone"] == [A._tick(piv * 0.985), A._tick(piv)] and s3["pullback_retest_zone"][0] < s3["pullback_retest_zone"][1], str(s3["pullback_retest_zone"]))
check("every state is one of the five and every ready row is fresh or late, every un-broken row armed / watching / watchlist", s0["setup_state"] in A.STATES and a["setup_state"] in ("armed", "watching", "watchlist") and a_w["setup_state"] in ("armed", "watching", "watchlist"))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

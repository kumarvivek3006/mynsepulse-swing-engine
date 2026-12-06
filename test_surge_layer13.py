"""
Tests for Surge layer 13, risk and auto-trail (surge_layer13.py), 6 Dec. Synthetic only.   python test_surge_layer13.py
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_layer13 as L13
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


def bars(close, vol=None, spread=0.01, sym="TEST"):
    n = len(close)
    c = np.asarray(close, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2024-01-01", periods=n), "open": c * 0.998, "high": c * (1 + spread), "low": c * (1 - spread), "close": c,
                       "volume": np.full(n, 1e6) if vol is None else np.asarray(vol, float)})
    return F.Bars(sym, df)


base = np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(20)) * 2])
vol = np.full(300, 1e6)
c1 = np.concatenate([base[:296], [158, 160, 161, 162]])
v1 = vol.copy()
v1[296] = 3e6
b1 = bars(c1, v1)
j = 299
trig = R.classify(b1, j)
atr = float(b1.atr14[j])

print("stop: structural, below the breakout pivot / 5-bar low, capped and floored")
check("fixture is a ready breakout", trig["status"] == "ready", str(trig))
st = L13.structural_stop(b1, j, 162.0, atr, 2.5, "ready", trig["pivot"])
swing5 = float(b1.l[j - 4:j + 1].min())
check("ready: the stop sits below both the pivot and the 5-bar low, by the buffer", st["stop"] <= min(trig["pivot"], swing5) - L13.STOP_BUFFER_ATR * atr + 1e-9 or st["basis"].endswith("cap"), str(st))
check("ready: the basis names the structure", "pivot" in st["basis"] or "5-bar low" in st["basis"] or "cap" in st["basis"], st["basis"])
tight = L13.structural_stop(b1, j, 162.0, atr, 0.8, "ready", trig["pivot"])
check("the ATR cap wins when the structure is further away than the horizon's cap", tight["basis"].startswith("0.8 x ATR cap") or tight["basis"].endswith("floor"), str(tight))
L13_buf = L13.STOP_BUFFER_ATR
L13.STOP_BUFFER_ATR = 0.0
flat = bars(np.full(300, 100.0) + np.arange(300) * 1e-6, spread=0.0005)
fl = L13.structural_stop(flat, 299, float(flat.c[299]), 2.0, 2.5, "watchlist", None)
L13.STOP_BUFFER_ATR = L13_buf
check("a structure closer than the floor is pushed out to the floor", fl is not None and "floor" in fl["basis"] and abs((float(flat.c[299]) - fl["stop"]) - L13.MIN_STOP_ATR * 2.0) < 1e-9, str(fl))
wl = L13.structural_stop(b1, 280, float(b1.c[280]), float(b1.atr14[280]), 2.5, "watchlist", None)
check("watchlist: the stop is below a confirmed swing low or the 5-bar low", wl is not None and ("swing low" in wl["basis"] or "5-bar low" in wl["basis"] or "cap" in wl["basis"]), str(wl))

print("targets: first resistance paying the minimum R, labelled; fallbacks labelled")
entry, d = 100.0, 5.0
lv = lambda r, lab="swing high": {"price": entry + r * d, "kind": "swing_high", "label": f"{lab} {r}"}
tg = L13.pick_targets([lv(1.2), lv(2.4), lv(3.6), lv(7)], entry, d)
check("T1 = the first level at >= 2R (the 1.2R level is skipped and reported), T2 = the next at >= 3R", tg["t1"] == 112.0 and tg["t2"] == 118.0 and [x["price"] for x in tg["resistance_below_t1"]] == [106.0], str(tg))
check("T1 basis is the level's own label", tg["t1_basis"] == "swing high 2.4", tg["t1_basis"])
tg = L13.pick_targets([lv(5)], entry, d)
check("a first level beyond the maximum multiple is not used: T1 falls back to 2R, labelled", tg["t1"] == 110.0 and "no resistance" in tg["t1_basis"], str(tg))
check("...and T2 takes the next level that fits (5R, between 3R and 6R)", tg["t2"] == 125.0, str(tg))
tg = L13.pick_targets([], entry, d)
check("no levels at all: 2R / 3R mechanical, both labelled", tg["t1"] == 110.0 and tg["t2"] == 115.0 and "no resistance" in tg["t2_basis"], str(tg))
tg = L13.pick_targets([lv(3.5)], entry, d)
check("T1 at 3.5R: the fallback T2 sits at least 1R beyond it", tg["t1"] == 117.5 and tg["t2"] >= 122.5, str(tg))

tg = L13.pick_targets([lv(2.4), lv(3.0), lv(3.1), lv(4.2)], entry, d)
check("T2 is at least 0.75R above T1: the 3.0R and 3.1R levels are too close to 2.4R, the 4.2R level is used", tg["t1"] == 112.0 and tg["t2"] == 121.0 and tg["t2_basis"] == "swing high 4.2", str(tg))
tg = L13.pick_targets([lv(2.4), lv(3.1)], entry, d)
check("no level far enough above T1: the labelled fallback keeps T2 at least 1R beyond T1", tg["t2"] >= tg["t1"] + d and "no resistance" in tg["t2_basis"], str(tg))
rng = np.random.default_rng(5)
spacing_ok = True
for _ in range(400):
    pool_r = sorted(rng.uniform(0.5, 8.0, size=int(rng.integers(0, 7))))
    t = L13.pick_targets([lv(float(r)) for r in pool_r], entry, d)
    spacing_ok &= (t["t2"] - t["t1"]) / d >= L13.T2_MIN_GAP_R - 1e-9 and (t["t1"] - entry) / d >= L13.T1_MIN_R - 1e-9 and (t["t2"] - entry) / d >= L13.T2_MIN_R - 1e-9
check("400 random pools: T2 always >= 0.75R above T1, T1 >= 2R, T2 >= 3R", spacing_ok)

print("resistance pool")
pk = np.concatenate([np.linspace(100, 200, 120), np.linspace(200, 140, 100), np.linspace(140, 170, 80)])          # a peak at 200, then a recovery to 170
bp = bars(pk)
pool = L13.resistance_pool(bp, 299, float(bp.c[299]), float(bp.atr14[299]), "watchlist", None, None)
check("the prior peak is in the pool as a swing high / 52-week high", any(x["kind"] in ("swing_high", "52w_high") and x["price"] > 195 for x in pool), str(pool[:6]))
check("the pool is ascending, every level above the entry, no duplicate prices", [x["price"] for x in pool] == sorted({x["price"] for x in pool}) and all(x["price"] > float(bp.c[299]) for x in pool))
kinds = {x["kind"] for x in L13.resistance_pool(b1, j, 162.0, atr, "ready", trig["pivot"], trig["bar"])}
check("a breakout at the highs (no overhead swing high) is measured by the 52-week high, a measured move and Fibonacci extensions", {"52w_high", "measured_move", "fib_extension"} <= kinds, str(kinds))

print("trail ladder")
ld = L13.trail_ladder(b1, j, 162.0, 6.0, "near")
check("rungs 2R, 3R, 5R, 10R, 20R ascending, trigger prices = entry + R x risk", [s["at_r"] for s in ld["steps"]] == [2.0, 3.0, 5.0, 10.0, 20.0] and ld["steps"][0]["trigger_price"] == 174.0 and ld["steps"][-1]["trigger_price"] == 282.0)
check("EMA references exist for a symbol with history", all(ld["refs"][k] is not None for k in ("ema8", "ema10", "ema20")), str(ld["refs"]))
check("time stop by horizon", L13.trail_ladder(b1, j, 162.0, 6.0, "long")["time_stop_sessions"] > L13.trail_ladder(b1, j, 162.0, 6.0, "near")["time_stop_sessions"])
check("the text carries the ladder and the time stop", "+2R" in ld["text"] and "Time stop" in ld["text"] and "extend the target" in ld["text"])

print("risk_and_trail: contract and invariants")
res = L13.risk_and_trail(b1, j, 162.0, "near", trig, 1.5)
need = {"entry_price", "stop_price", "t1_price", "t2_price", "risk_pct", "rr_to_t1", "rr_to_t2", "stop_distance", "stop_atr", "t1_pct", "t2_pct", "atr14", "stop_basis"}
check("it returns every key Phase 1 levels() returns, plus its own", res is not None and need <= set(res) and {"t1_basis", "t2_basis", "trail_ladder", "time_stop_sessions", "levels_method"} <= set(res), str(sorted(res or {})))
check("method is labelled structural", res["levels_method"] == "structural")
rng = np.random.RandomState(7)
bad, n, none = [], 0, 0
for k in range(60):
    px = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.018, 400)))
    bb = bars(px, rng.uniform(0.5e6, 2e6, 400), spread=0.012 + 0.01 * rng.rand())
    for jj in (300, 340, 399):
        tr = R.classify(bb, jj)
        if tr["status"] == "not_actionable":
            tr = {"status": "watchlist"}
        e = float(bb.c[jj]) if tr["status"] == "ready" else float(bb.high52[jj])
        for h, m in (("near", 1.5), ("medium", 2.0), ("long", 2.5)):
            out = L13.risk_and_trail(bb, jj, e, h, tr, m)
            n += 1
            if out is None:
                none += 1
                continue
            ok = (out["stop_price"] < out["entry_price"] < out["t1_price"] < out["t2_price"] and out["rr_to_t1"] >= L13.T1_MIN_R - 0.06 and out["rr_to_t2"] > out["rr_to_t1"]
                  and out["stop_atr"] <= m + 0.06 and out["stop_atr"] >= L13.MIN_STOP_ATR - 0.06)
            if not ok:
                bad.append((k, jj, h, out["entry_price"], out["stop_price"], out["t1_price"], out["t2_price"], out["rr_to_t1"], out["stop_atr"]))
check(f"{n} random-walk cases: stop < entry < T1 < T2, R:R to T1 >= 2, stop width between the floor and the horizon cap", not bad, str(bad[:3]))
check("almost every case yields levels", none <= n * 0.02, f"{none}/{n} none")
check("no ATR: no levels", L13.risk_and_trail(bars(np.linspace(100, 101, 8)), 7, 101.0, "near", {"status": "watchlist"}, 1.5) is None)
check("the ready fixture: T1 is the first level paying 2R (the 1.272 extension; the 52-week high and measured move are closer and listed), T2 the next", res["t1_basis"] == "1.272 extension" and res["t2_basis"] == "1.618 extension"
      and [x["label"] for x in res["resistance_below_t1"]] == ["52-week high", "measured move (base height)"], str((res["t1_basis"], res["t2_basis"], res["resistance_below_t1"])))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

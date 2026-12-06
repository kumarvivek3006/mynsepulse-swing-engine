"""
Tests for Surge layer 6 (accumulation / Wyckoff) and the delivery access in SurgeCtx, 6 Dec. Synthetic only.   python test_surge_layers_a3.py
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_layers_a as LA

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


base = SM.make_market(n_stocks=14, n_days=760, seed=5)
panels = BT.build_panels(base)
N = 300
dates = panels.cal[-N:]
last_i = len(panels.cal) - 1


def frame(kind="acc", trend=0.004, dry=True, spring=False, seed=1):
    """Sideways market, 300 bars. acc: heavy volume on up days, light on down days; dist: the reverse; flat: neutral."""
    rng = np.random.default_rng(seed)
    t = np.arange(N)
    c = 100 + trend * t + 3 * np.sin(2 * np.pi * t / 30) + 0.1 * rng.standard_normal(N)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + 0.3
    l = np.minimum(o, c) - 0.3
    up = c > o
    mult = {"acc": np.where(up, 1.8, 0.6), "dist": np.where(up, 0.6, 1.8), "flat": np.ones(N)}[kind]
    v = 1e6 * mult * (1 + 0.02 * rng.standard_normal(N))
    if dry:
        v[-10:] *= 0.4
    if spring:
        k = N - 7
        l[k] = float(l[k - 60:k].min()) - 2.5                 # undercut the lowest low of the prior 60 bars
        c[k] = float(l[k - 60:k].min()) + 1.0                 # and close back above it
    return pd.DataFrame({"trade_date": dates, "open": o, "high": h, "low": l, "close": c, "volume": v})


def mkctx(frames, delivery=None):
    d = BT.Data(dict(frames), base.index_close, base.index_symbol, base.vix, {k: None for k in frames}, {k: None for k in frames}, {}, {}, base.coverage)
    return SD.SurgeCtx(panels=panels, data=d, delivery=delivery or {})


def dlv(start, end, ramp_bars=60):
    """Delivery % flat at `start`, then moving to `end` over the last `ramp_bars` sessions."""
    x = np.r_[np.full(N - ramp_bars, float(start)), np.linspace(start, end, ramp_bars)]
    return (np.array(dates.values, dtype="datetime64[D]"), x)


F = {"ACC": frame("acc", spring=True), "DIST": frame("dist", trend=0.0, dry=False), "FLAT": frame("flat", dry=False, trend=0.0), "NODRY": frame("acc", dry=False), "NOSPR": frame("acc")}
ctx = mkctx(F, delivery={"ACC": dlv(30, 45), "DIST": dlv(45, 30)})
R = {k: LA.layer_accumulation(ctx, k, last_i, "long") for k in F}

print("layer 6: accumulation")
check("every case scores inside 0-100", all(r.score is not None and 0 <= r.score <= 100 for r in R.values()), str({k: r.score for k, r in R.items()}))
check("accumulation scores far above distribution", R["ACC"].score > R["DIST"].score + 20, f"{R['ACC'].score} {R['DIST'].score}")
check("OBV drift is positive when up days carry the volume and negative when down days do", R["ACC"].detail["obv_drift"] > 0.1 and R["DIST"].detail["obv_drift"] < -0.1, f"{R['ACC'].detail['obv_drift']} {R['DIST'].detail['obv_drift']}")
check("price counted as flat in the sideways frames", R["ACC"].detail["price_flat"] and R["DIST"].detail["price_flat"])
check("volume dry-up shows in the base: the dried-up frame scores high on it, the normal-volume one low", R["ACC"].detail["parts"]["dryup"] > 60 and R["NODRY"].detail["parts"]["dryup"] < 20,
      f"{R['ACC'].detail['parts']['dryup']} {R['NODRY'].detail['parts']['dryup']}")
check("a spring 6 bars ago is found (age 6) and scored by recency; without it the part is 0", R["ACC"].detail["spring_age"] == 6 and abs(R["ACC"].detail["parts"]["spring"] - 80.0) < 0.2 and R["NOSPR"].detail["parts"]["spring"] == 0.0,
      f"{R['ACC'].detail['spring_age']} {R['ACC'].detail['parts']['spring']} {R['NOSPR'].detail['parts']['spring']}")
check("rising troughs score as higher lows, a falling series does not", R["ACC"].detail["parts"]["higher_lows"] >= 50 and LA.layer_accumulation(mkctx({"FALL": frame("flat", trend=-0.05, dry=False)}), "FALL", last_i, "long").detail["parts"]["higher_lows"] == 0.0,
      f"{R['ACC'].detail['parts']['higher_lows']}")
check("delivery rising while price is flat scores high; falling scores low", R["ACC"].detail["parts"]["delivery"] > 80 and R["DIST"].detail["parts"]["delivery"] < 10, f"{R['ACC'].detail['parts'].get('delivery')} {R['DIST'].detail['parts'].get('delivery')}")
check("no delivery data: the part is left out, named as a gap, coverage falls by its weight", "acc_delivery" in R["NODRY"].missing and abs(R["NODRY"].detail["coverage"] - 0.85) < 1e-9, str(R["NODRY"].detail["coverage"]))
LA.ACC_DELIV_SIGN = -1
flip = LA.layer_accumulation(ctx, "ACC", last_i, "long")
LA.ACC_DELIV_SIGN = 1
check("the fitted-sign switch inverts the delivery part (100 - part)", abs(flip.detail["parts"]["delivery"] - (100 - R["ACC"].detail["parts"]["delivery"])) < 0.2)
w0 = dict(LA.ACC_W)
LA.ACC_W["delivery"] = 0
z = LA.layer_accumulation(ctx, "ACC", last_i, "long")
LA.ACC_W.update(w0)
pp = R["ACC"].detail["parts"]
exp = sum(w0[k] * pp[k] for k in pp if k != "delivery") / sum(w0[k] for k in pp if k != "delivery")
check("delivery weight 0 (unstable sign) takes it out of the score; that is a decision, not a data gap, so coverage stays 100%", abs(z.score - exp) < 0.2 and z.detail["coverage"] == 1.0, f"{z.score} {exp} {z.detail['coverage']}")
check("short history is a data gap, not a score", LA.layer_accumulation(ctx, "ACC", last_i - (N - 100), "long").score is None and LA.layer_accumulation(ctx, "ACC", last_i - (N - 100), "long").missing == ["history"])
check("unknown symbol is a data gap", LA.layer_accumulation(ctx, "NOPE", last_i, "long").score is None)
check("same score for every horizon", len({round(LA.layer_accumulation(ctx, "ACC", last_i, h).score, 9) for h in ("near", "medium", "long")}) == 1)

print("no look-ahead and delivery lag")
cutN = 220
Fc = {k: v.iloc[:cutN].reset_index(drop=True) for k, v in F.items()}
ctx_c = mkctx(Fc, delivery={"ACC": dlv(30, 45)})
day_i = len(panels.cal) - N + cutN - 1                 # the panel day of the last bar in the truncated frames
a_full, a_cut = LA.layer_accumulation(ctx, "ACC", day_i, "long"), LA.layer_accumulation(ctx_c, "ACC", day_i, "long")
check("score on day i is identical with every later bar removed", a_full.score is not None and abs(a_full.score - a_cut.score) < 1e-9, f"{a_full.score} {a_cut.score}")
d0, d1 = ctx.deliv("ACC", 0), ctx.deliv("ACC", 1)
check("lag 1: bar j carries the delivery known at the close of bar j-1; the first bar has none", np.isnan(d1[0]) and abs(d1[150] - d0[149]) < 1e-12)
check("default delivery lag is 1 session (the live-feasible reading)", np.allclose(ctx.deliv("ACC")[1:], d1[1:], equal_nan=True))
check("symbol without delivery data returns None", ctx.deliv("FLAT") is None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

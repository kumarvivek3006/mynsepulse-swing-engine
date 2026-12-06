"""
Tests for the Surge production report (surge_report.py), 6 Dec. Synthetic only.   python test_surge_report.py
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_features as F
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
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


print("trigger classification (Phase 1 entry)")
base = np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(20)) * 2])          # an uptrend then a tight base under ~152
vol = np.full(300, 1e6)
b0 = bars(base, vol)
check("a base under the high with no breakout and price within 3% is on the watchlist", R.classify(b0, 299)["status"] == "watchlist", str(R.classify(b0, 299)))
far = np.concatenate([np.linspace(100, 150, 280), np.linspace(150, 120, 20)])
check("price 20% under the high with no RS signal is not actionable", R.classify(bars(far), 299)["status"] == "not_actionable")
c1 = np.concatenate([base[:296], [158, 160, 161, 162]])                                         # closes above the prior high from bar 296
v1 = vol.copy()
v1[296] = 3e6
t1 = R.classify(bars(c1, v1), 299)
check("a close above the prior 52-week high on > 1.5x volume inside 5 sessions, still above it, is ready", t1["status"] == "ready" and t1["sessions_ago"] == 3, str(t1))
v2 = vol.copy()
v2[296] = 1.2e6
check("the same breakout on ordinary volume is not ready (watchlist, price is at the high)", R.classify(bars(c1, v2), 299)["status"] == "watchlist")
c3 = np.concatenate([base[:296], [158, 160, 161, 140]])
check("a breakout that has fallen back below the broken level is not ready", R.classify(bars(c3, v1), 299)["status"] != "ready")
c4 = np.concatenate([base[:290], [158, 160, 161, 162, 163, 164, 165, 166, 167, 168]])
v4 = vol.copy()
v4[290] = 3e6
check("a breakout older than 5 sessions is not ready", R.classify(bars(c4, v4), 299)["status"] != "ready")
rs_up = np.linspace(50, 90, 127)
check("RS at a 6-month high puts a far-from-high stock on the watchlist", R.classify(bars(far), 299, rs_up)["status"] == "watchlist" and R.classify(bars(far), 299, rs_up)["rs_6m_high"])
check("RS below its own 6-month peak does not", R.classify(bars(far), 299, np.concatenate([rs_up[:-5], [50] * 5]))["status"] == "not_actionable")

print("Phase 1 levels")
lv = R.levels(b0, 299, float(b0.c[299]))
check("stop below entry, T1 < T2 above entry, 2x and 3x ATR", lv is not None and lv["stop_price"] < lv["entry_price"] < lv["t1_price"] < lv["t2_price"])
check("T1 is entry + 2 ATR and T2 is entry + 3 ATR (to the 0.05 tick)", abs(lv["t1_price"] - (lv["entry_price"] + 2 * b0.atr14[299])) < 0.06 and abs(lv["t2_price"] - (lv["entry_price"] + 3 * b0.atr14[299])) < 0.06)
check("stop is the closer of the 5-bar low and entry - 2.5 ATR", lv["stop_price"] >= round(round((lv["entry_price"] - 2.5 * b0.atr14[299]) / 0.05) * 0.05, 2) - 0.051 and
      lv["stop_price"] >= round(round(float(np.min(b0.l[295:300])) / 0.05) * 0.05, 2) - 0.051)
check("risk percentage and R:R are internally consistent", abs(lv["risk_pct"] - 100 * (lv["entry_price"] - lv["stop_price"]) / lv["entry_price"]) < 0.01 and
      abs(lv["rr_to_t1"] - (lv["t1_price"] - lv["entry_price"]) / (lv["entry_price"] - lv["stop_price"])) < 0.02)
wide = bars(np.concatenate([np.linspace(100, 150, 295), [150, 120, 100, 160, 150]]), spread=0.06)
lw = R.levels(wide, 299, 150.0)
check("a volatile stock's stop is far (the report skips it above 8% risk)", lw is not None and lw["risk_pct"] > R.MAX_RISK_PCT, str(lw))
check("no ATR, no levels", R.levels(bars(np.linspace(100, 110, 8)), 7, 110.0) is None)

print("report on a synthetic market")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
P = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=P, data=data)
out = R.compute(ctx)
check("three horizons, the banner says 10 of 14 layers, the not-built layers are named", set(out["horizons"]) == {"near", "medium", "long"} and out["layers_active"] == 10 and
      out["layers_not_built"] == ["price_action", "entry_refinement", "entry_timing", "risk_trail"] and "10 of 14" in out["coverage_banner"])
for hn, h in out["horizons"].items():
    c = h["counts"]
    accounted = (c["no_history"] + c["no_bar_on_as_of_day"] + c["failed_quality"] + c["thin_coverage"] + c["stage_unknown"] + c["failed_stage"] + c["below_tier_cut"] +
                 c["not_actionable"] + c["risk_too_wide"] + c["ready"] + c["watchlist"])
    check(f"{hn}: every symbol is accounted for in exactly one rejection or outcome bucket", accounted == c["universe"], f"{accounted} vs {c['universe']} {c}")
    check(f"{hn}: passed layers 1-9 = not actionable + too wide + ready + watchlist", c["passed_layers_1_9"] == c["not_actionable"] + c["risk_too_wide"] + c["ready"] + c["watchlist"], str(c))
rows = [r for h in out["horizons"].values() for r in h["ready"] + h["watchlist"]]
print(f"      ({len(rows)} candidate rows on the synthetic market)")
check("coverage never exceeds what the built layers can carry (no price_action / entry_refinement weight)", all(r["coverage_pct"] <= 94.01 for r in rows) and
      all(set(r["missing_layers"]) >= {"price_action", "entry_refinement"} for r in rows))
check("every row: stop < entry < T1 < T2, risk <= 8%, tier A/B/C, score 0-100", all(r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] and r["risk_pct"] <= R.MAX_RISK_PCT and
      r["tier"] in "ABC" and 0 <= r["score"] <= 100 for r in rows))
check("rows carry the order's fields", all({"symbol", "horizon", "score", "tier", "coverage_pct", "layer_breakdown", "sector_name", "sector_rank", "stage", "key_thesis", "entry_price", "stop_price",
                                          "t1_price", "t2_price", "risk_pct", "rr_to_t1", "trigger_condition", "days_in_stage", "trail_plan", "trigger_status"} <= set(r) for r in rows))
check("stage rule: near and medium rows are Stage 2; long rows Stage 1 or 2", all(r["stage"] == 2 for h in ("near", "medium") for r in out["horizons"][h]["ready"] + out["horizons"][h]["watchlist"]) and
      all(r["stage"] in (1, 2) for r in out["horizons"]["long"]["ready"] + out["horizons"]["long"]["watchlist"]))
check("layer breakdown lists all 14 layers with the unbuilt ones flagged", all(len(r["layer_breakdown"]) == 14 and r["layer_breakdown"]["price_action"]["status"] == "not_built" and
      r["layer_breakdown"]["risk_trail"]["status"] == "phase1_simplified" for r in rows))
check("the report is JSON serialisable and the rejection line is plain text", json.dumps(out, default=str) and all(isinstance(h["rejection_line"], str) for h in out["horizons"].values()))
check("render is plain text with the horizon lines and the summary", "[near" in R.render({**out, "state": "done", "runtime_sec": 1}) and "summary" in R.render({**out, "state": "done", "runtime_sec": 1}))
check("the report reads nothing after the as-of day (as-of is the last bar of the panel)", out["as_of"] == str(P.cal[-1].date()))

print("a planted breakout is found")
data2 = SM.make_market(n_stocks=70, n_days=760, seed=21)
for k, (s, df) in enumerate(sorted(data2.frames.items())):
    f = np.exp((0.0016 if k % 2 == 0 else 0.0004) * np.arange(len(df)))            # half the stocks trend strongly: Stage 2 with 52-week highs
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
sym = sorted(data2.frames)[0]
df = data2.frames[sym]
hi = float(df["high"].iloc[-300:-3].max())
n = len(df)
for off, px in ((3, 1.03), (2, 1.04), (1, 1.045)):
    df.iloc[n - off, df.columns.get_loc("close")] = hi * px
    df.iloc[n - off, df.columns.get_loc("high")] = hi * (px + 0.005)
    df.iloc[n - off, df.columns.get_loc("open")] = hi * (px - 0.005)
    df.iloc[n - off, df.columns.get_loc("low")] = hi * (px - 0.012)
df.iloc[n - 3, df.columns.get_loc("volume")] = float(df["volume"].iloc[-60:-3].mean()) * 3
P2 = BT.build_panels(data2)
ctx2 = SD.SurgeCtx(panels=P2, data=data2)
b = ctx2.bars(sym)
tr = R.classify(b, b.n - 1)
check("the planted breakout (3 sessions ago, 3x volume) classifies as ready on the bars", tr["status"] == "ready" and tr["sessions_ago"] == 2, str(tr))
out2 = R.compute(ctx2)
found = [r for h in out2["horizons"].values() for r in h["ready"] if r["symbol"] == sym]
check("it appears in Ready rows only if it passes layers 1-9 and risk; if present its levels use the broken level", (not found) or all(r["trigger"]["pivot"] > 0 for r in found), str(found[:1]))
print(f"      (planted symbol surfaced in {len(found)} horizon(s); ready rows by horizon {[h['counts']['ready'] for h in out2['horizons'].values()]})")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

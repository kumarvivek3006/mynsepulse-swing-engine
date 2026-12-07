"""
Tests for the exhaustion gate (surge_exhaustion.py), range positioning (surge_range.py) and their wiring into surge_report.py, 6 Dec. Synthetic only.   python test_surge_exhaustion.py
"""
from __future__ import annotations

import dataclasses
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
import surge_exhaustion as EX
import surge_layers_a as LA
import surge_range as RG
import surge_report as R

PASS = FAIL = 0
R.L13_MODE = "off"
R.TT_MODE = "off"                                     # these tests pin the funnel before range-aware triggers (test_surge_trigger_types.py covers those)


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def mk(close, vol=None, hi=None, lo=None):
    n = len(close)
    c = np.asarray(close, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": c * 0.999, "high": c * 1.008 if hi is None else hi, "low": c * 0.992 if lo is None else lo, "close": c,
                       "volume": np.full(n, 1e6) if vol is None else np.asarray(vol, float)})
    return F.Bars("T", df)


def base_close(n=320, seed=3):
    r = np.random.default_rng(seed)
    return 100.0 * np.exp(np.cumsum(r.normal(0.0004, 0.009, n)))


print("a clean stock passes")
c0 = base_close()
b0 = mk(c0)
a0 = EX.assess(b0, len(c0) - 1, "near")
check("an ordinary stock: pass, no reasons, nothing unknown, score well above half", a0["exhaustion_pass"] and a0["exhaustion_reasons"] == [] and a0["exhaustion_unknown"] == [] and a0["exhaustion_score"] > 50 and a0["exhaustion_triggers"] == [], str(a0))
check("all the order's output fields are present", {"exhaustion_pass", "exhaustion_reasons", "exhaustion_score", "rsi_14", "extension_50ema_pct", "extension_200ema_pct", "consecutive_up_days", "gain_10sessions_pct",
                                                    "volume_climax_detected", "divergence_detected"} <= set(a0))

print("each trigger fires alone, and not below its limit")
j = len(c0) - 1
rsi, e50, e200 = a0["rsi_14"], a0["extension_50ema_pct"], a0["extension_200ema_pct"]
saved = (dict(EX.RSI_MAX), dict(EX.EXT_MAX))
EX.RSI_MAX.update(near=rsi - 1, medium=rsi - 1, long=rsi + 1)
check("RSI above the limit blocks near and medium; RSI below the (higher) long limit does not", not EX.assess(b0, j, "near")["exhaustion_pass"] and not EX.assess(b0, j, "medium")["exhaustion_pass"] and EX.assess(b0, j, "long")["exhaustion_pass"]
      and "rsi" in EX.assess(b0, j, "near")["exhaustion_triggers"])
EX.RSI_MAX.update(saved[0])
EX.EXT_MAX.update(near=e50 - 1, medium=e50 + 1, long=e200 - 1)
check("extension: near uses the 50-day EMA (blocked when above), medium passes when under its limit, long uses the 200-day EMA", not EX.assess(b0, j, "near")["exhaustion_pass"] and EX.assess(b0, j, "medium")["exhaustion_pass"]
      and "extension" in EX.assess(b0, j, "long")["exhaustion_triggers"], f"{e50} {e200}")
EX.EXT_MAX.update(saved[1])
check("limits restored: the clean stock passes again at the order's values", EX.assess(b0, j, "near")["exhaustion_pass"] and EX.RSI_MAX == {"near": 75.0, "medium": 75.0, "long": 80.0} and EX.EXT_MAX == {"near": 15.0, "medium": 15.0, "long": 25.0})
for days, pct, want in ((3, 1.02, True), (2, 1.02, False), (3, 1.014, False), (4, 1.016, True)):
    c = list(c0)
    for _ in range(days):
        c.append(c[-1] * pct)
    a = EX.assess(mk(c), len(c) - 1, "near")
    check(f"{days} up days of {100 * (pct - 1):.1f}%: up-streak {'fires' if want else 'does not fire'} (streak {a['consecutive_up_days']})", ("up_streak" in a["exhaustion_triggers"]) == want, str(a))
c = list(c0) + [c0[-1]] * 9
c = list(c0[:-1]) + [c0[-1] * 1.0]
c = list(c0) + [c0[-1] * 1.22] + [c0[-1] * 1.22] * 9
a = EX.assess(mk(c), len(c) - 1, "near")
check("parabolic: +22% over the last 10 sessions fires on its own (no streak: one jump then flat)", a["exhaustion_triggers"] == ["parabolic"] or ("parabolic" in a["exhaustion_triggers"] and "up_streak" not in a["exhaustion_triggers"]), str(a))
c = list(c0) + [c0[-1] * 1.15] + [c0[-1] * 1.15] * 9
check("+15% over 10 sessions is not parabolic", "parabolic" not in EX.assess(mk(c), len(c) - 1, "near")["exhaustion_triggers"])


def climax(rel_x, ago, close_low=True):
    v = np.full(len(c0), 1e6)
    v[len(c0) - 1 - ago] = rel_x * 1e6
    cl = c0[len(c0) - 1 - ago]
    hi, lo = c0 * 1.008, c0 * 0.992
    k = len(c0) - 1 - ago
    hi[k], lo[k] = (cl * 1.04, cl * 0.99) if close_low else (cl * 1.01, cl * 0.96)
    return EX.assess(mk(c0, v, hi, lo), len(c0) - 1, "near")
check("volume climax: 6x average with the close in the lower half, yesterday, fires", "climax" in climax(6, 1)["exhaustion_triggers"] and climax(6, 1)["volume_climax_detected"])
check("the same volume with the close in the upper half does not fire (that is a strong day)", "climax" not in climax(6, 1, close_low=False)["exhaustion_triggers"])
check("4x average does not fire; 6x four sessions ago is outside the 3-session look", "climax" not in climax(4, 1)["exhaustion_triggers"] and "climax" not in climax(6, 4)["exhaustion_triggers"])


def diverge(price_new_up=True, rsi_gap=8.0):
    b = mk(c0)
    b.h, b.rsi14 = np.array(b.h), np.array(b.rsi14)
    jj = len(c0) - 1
    lo = jj - 39
    b.h[lo:jj + 1] = c0[lo:jj + 1] * 1.002
    b.rsi14[lo:jj + 1] = 55.0
    old, new = jj - 30, jj - 5
    b.h[old], b.rsi14[old] = 200.0, 72.0
    b.h[new], b.rsi14[new] = (203.0 if price_new_up else 197.0), 72.0 - rsi_gap
    return EX.assess(b, jj, "near")
dv = diverge()
check("bearish divergence: a higher high with a lower RSI high over 40 bars fires and says both highs", "divergence" in dv["exhaustion_triggers"] and dv["divergence_detected"] and "bearish RSI divergence" in " ".join(dv["exhaustion_reasons"]), str(dv))
check("no divergence when price made a lower high, or when RSI fell by less than the 2-point margin", "divergence" not in diverge(price_new_up=False)["exhaustion_triggers"] and "divergence" not in diverge(rsi_gap=1.0)["exhaustion_triggers"])
check("a divergence-only block fails the gate and is one of the three layer 9 triggers; an up-streak-only block is not", not dv["exhaustion_pass"] and "divergence" in dv["layer9_triggers"]
      and (lambda a: not a["exhaustion_pass"] and a["layer9_triggers"] == [])(EX.assess(mk(list(c0) + [c0[-1] * 1.02, c0[-1] * 1.0404, c0[-1] * 1.0612]), len(c0) + 2, "near")) )
check("a failed gate scores 0 and says why; a clean one scores above half", dv["exhaustion_score"] == 0.0 and dv["exhaustion_reasons"] and a0["exhaustion_score"] > 50)
short = EX.assess(mk(c0[:120]), 119, "long")
check("short history: the 200-day extension is unknown, listed, and never counted as a pass of that test", "extension_200" in short["exhaustion_unknown"] and short["extension_200ema_pct"] is None and "extension" not in short["exhaustion_triggers"])

print("range positioning")
ramp = mk(np.linspace(100, 200, 320))
r = RG.assess(ramp, 319)
check("at the top of a rising range: 52w position ~100, distance from the high 0, archetype at_range_high, label says exhaustion risk", r["range_position_52w"] > 95 and r["distance_from_52w_high_pct"] < 1.0
      and r["setup_archetype"] == "at_range_high" and "Range:" in r["range_label"] and "exhaustion risk" in r["range_label"], str(r))
check("20d and 60d positions are 0-100 and the distance from the low is how far above the 52-week low", 0 <= r["range_position_20d"] <= 100 and 0 <= r["range_position_60d"] <= 100 and r["distance_from_52w_low_pct"] > 40)
check("archetype map: 96 at_range_high, 92 late_stage_continuation, 50 mid_range_breakout, 20 + reclaim fresh_reversal, 20 without reclaim none, 80 none, unknown none",
      [RG.archetype(96, False), RG.archetype(92, False), RG.archetype(50, False), RG.archetype(20, True), RG.archetype(20, False), RG.archetype(80, False), RG.archetype(None, True)]
      == ["at_range_high", "late_stage_continuation", "mid_range_breakout", "fresh_reversal", None, None, None])
down_up = np.concatenate([np.linspace(200, 100, 250), np.linspace(100, 130, 70)])
bd = mk(down_up)
rd = RG.assess(bd, len(down_up) - 1)
check("a stock well off its low but still in the lower half of its range, back above the 200-day average, is not mislabelled as a late-stage continuation", rd["setup_archetype"] != "late_stage_continuation" and rd["range_position_52w"] < 70, str(rd))

print("wired into the report")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for cc in ("open", "high", "low", "close"):
        df[cc] = df[cc] * f
P = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=P, data=data)
base = R.compute(ctx)
rows = [r for h in base["horizons"].values() for r in h["ready"] + h["watchlist"]]
check("every surfaced row carries the exhaustion and range fields", rows and all({"exhaustion_pass", "exhaustion_reasons", "exhaustion_score", "rsi_14", "range_position_52w", "range_position_20d", "range_position_60d", "setup_archetype",
                                                                              "distance_from_52w_low_pct", "distance_from_52w_high_pct"} <= set(r) for r in rows))
check("the report names the mode and each horizon has a skipped_exhausted list and counts for the gate and for layer 9", base["exh_mode"] == "on" and all("skipped_exhausted" in h and "exh_pass" in h["counts"] and "l9_exhaustion_zeroed" in h["counts"] for h in base["horizons"].values()))
check("report is JSON serialisable and the render prints the exhaustion line", json.dumps(base, default=str) and "exhaustion gate (on)" in R.render({**base, "state": "done", "runtime_sec": 1}))
lates = [r for h in base["horizons"].values() for r in h["ready"] if r.get("setup_state") == "late"]
check("the render lists the exhaustion verdict of every LATE row", all(f"LATE exhaustion {r['symbol']}" in R.render({**base, "state": "done", "runtime_sec": 1}) for r in lates[:3]) if lates else True)

orig_ex, orig_ar = EX.assess, R.AR.assess


def fail_all(b, j, hz):
    return {**orig_ex(b, j, hz), "exhaustion_pass": False, "exhaustion_reasons": ["forced for the test"], "exhaustion_triggers": ["rsi"], "layer9_triggers": []}


def late_to_fresh(*a, **k):
    r = orig_ar(*a, **k)
    return {**r, "setup_state": "fresh", "pullback_retest_zone": None} if r["setup_state"] == "late" else r


R.AR.assess = late_to_fresh
R.EXH_MODE = "shadow"
fresh_base = R.compute(ctx)
R.EXH_MODE = "on"
EX.assess = fail_all
gated = R.compute(ctx)
EX.assess, R.AR.assess = orig_ex, orig_ar
nfresh = sum(1 for h in fresh_base["horizons"].values() for r in h["ready"] if r.get("setup_state") == "fresh")
check("test setup: there are fresh rows to block", nfresh > 0, str(nfresh))
for hn, h in gated["horizons"].items():
    fb = fresh_base["horizons"][hn]
    fresh_syms = {r["symbol"] for r in fb["ready"] if r.get("setup_state") == "fresh"}
    sk = {r["symbol"] for r in h["skipped_exhausted"]}
    check(f"{hn}: an exhausted fresh breakout leaves READY and appears under skipped_exhausted with its reasons", fresh_syms == sk and all(r["exhaustion_reasons"] == ["forced for the test"] for r in h["skipped_exhausted"])
          and not any(r.get("setup_state") in ("fresh", "armed") for r in h["ready"] + h["watchlist"]), f"{fresh_syms} {sk}")
    check(f"{hn}: exhausted rows that are not entries (late, watching, watchlist) stay visible, flagged, and the counts add up", all(r["exhaustion_pass"] is False for r in h["ready"] + h["watchlist"])
          and h["counts"]["skipped_exhausted"] == len(h["skipped_exhausted"]) and h["counts"]["exh_fail"] == len(h["ready"]) + len(h["watchlist"]) + len(h["skipped_exhausted"])
          and h["counts"]["passed_layers_1_9"] == h["counts"]["not_actionable"] + h["counts"]["risk_pct_exceeds_cap"] + h["counts"]["levels_unavailable"] + h["counts"]["ready"] + h["counts"]["watchlist"] + h["counts"]["skipped_exhausted"], str(h["counts"]))
R.EXH_MODE = "shadow"
R.AR.assess = late_to_fresh
EX.assess = fail_all
sh = R.compute(ctx)
EX.assess, R.AR.assess = orig_ex, orig_ar
check("shadow mode: the fields are there, nothing is blocked", all(h["skipped_exhausted"] == [] for h in sh["horizons"].values()) and sum(1 for h in sh["horizons"].values() for r in h["ready"] if r.get("setup_state") == "fresh") == nfresh)
R.EXH_MODE = "off"
off = R.compute(ctx)
check("off mode: no exhaustion fields on a row, nothing blocked, layer 9 untouched", all("exhaustion_pass" not in r for h in off["horizons"].values() for r in h["ready"] + h["watchlist"]) and all(h["skipped_exhausted"] == [] for h in off["horizons"].values()))
R.EXH_MODE = "on"

print("layer 9 hard gate")
i = len(P.cal) - 1
sym = next(s for s in sorted(data.frames) if LA.layer_technical(ctx, s, i, "near").score is not None)
raw = LA.layer_technical(ctx, sym, i, "near")
EX.assess = lambda b, j, hz: {"layer9_triggers": ["rsi", "divergence"]}
g = R.layer_technical_gated(ctx, sym, i, "near")
EX.assess = lambda b, j, hz: {"layer9_triggers": []}
g0 = R.layer_technical_gated(ctx, sym, i, "near")
EX.assess = orig_ex
check("RSI / divergence trigger: technical score is 0, the reason says exhausted, the original score is kept in detail", g.score == 0.0 and g.detail["exhaustion_zeroed"] == ["rsi", "divergence"] and g.detail["score_before_exhaustion"] == round(raw.score, 1)
      and "exhausted" in g.reason)
check("no trigger: the layer is exactly the original; and the layer function itself (used by the layer study) is not changed by the gate", g0.score == raw.score and g0.detail == raw.detail and LA.layer_technical(ctx, sym, i, "near").score == raw.score)
R.EXH_MODE = "shadow"
EX.assess = lambda b, j, hz: {"layer9_triggers": ["rsi"]}
gs = R.layer_technical_gated(ctx, sym, i, "near")
EX.assess = orig_ex
R.EXH_MODE = "on"
check("shadow mode never zeroes layer 9", gs.score == raw.score)
check("impact counter returns zero counts when nothing was zeroed", R.l9_impact({"A": ({"technical": raw}, 60.0, 1.0, 2, None, 0)}, {"A": ("A", 1.0)}, "near") == {"l9_exhaustion_zeroed": 0, "l9_tier_changed": 0, "l9_fell_below_cut": 0})
zeroed_total = sum(h["counts"]["l9_exhaustion_zeroed"] for h in base["horizons"].values())
check("on the synthetic market the gate zeroed some candidates and the tier / cut effect is reported (not hidden)", zeroed_total > 0 and all(h["counts"]["l9_tier_changed"] <= h["counts"]["l9_exhaustion_zeroed"] + h["counts"]["passed_layers_1_9"] for h in base["horizons"].values()), str(zeroed_total))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

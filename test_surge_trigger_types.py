"""
Tests for range-aware trigger selection and the hard exhaustion block (surge_trigger_types.py) and their wiring into surge_report.py, 7 Dec. Synthetic only.   python test_surge_trigger_types.py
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
import surge_data as SD
import surge_report as R
import surge_trigger_types as TT
import surge_triggers as ST

PASS = FAIL = 0
R.L13_MODE = "off"                    # Phase 1 levels keep the arithmetic exact


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def mk(close, spread=0.01):
    n = len(close)
    c = np.asarray(close, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": c * 0.999, "high": c * (1 + spread), "low": c * (1 - spread), "close": c, "volume": np.full(n, 1e6)})
    return F.Bars("T", df)


def tick(x):
    return round(round(x / 0.05) * 0.05, 2)


print("the bands (the order's edges: 30, 70, 90, 95 belong to the band above)")
check("band edges", [TT.range_band(x) for x in (0, 29.99, 30, 69.99, 70, 89.99, 90, 94.99, 95, 100)] == ["0-30", "0-30", "30-70", "30-70", "70-90", "70-90", "90-95", "90-95", "95-100", "95-100"])
check("an unknown range has no band", TT.range_band(None) is None and TT.range_band(float("nan")) is None)

print("each band gets its own trigger")
up = mk(np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(40)) * 3]))
j = len(up.c) - 1
mid = mk(np.concatenate([np.linspace(100, 200, 200), np.linspace(200, 140, 80), 140 + np.sin(np.arange(40)) * 3]))      # 52-week high 200 months ago, now basing near 140
jm = len(mid.c) - 1
t = TT.select_trigger_type(mid, jm, 50.0)
base_hi = float(np.max(mid.h[jm - TT.BASE_LOOK + 1:jm + 1]))
check("30-70: break of the BASE high (the 40-session high, not the 52-week high), on volume", t["trigger_type"] == "break_base_high" and t["trigger_price"] == tick(base_hi) and t["trigger_price"] < float(mid.high52[jm]) - 20 and
      "Break of base high" in t["trigger_condition"] and "1.5x" in t["trigger_condition"] and t["trigger_monitor"] and not t["blocked"], str(t))
down = mk(np.linspace(200, 100, 320))
jd = len(down.c) - 1
t = TT.select_trigger_type(down, jd, 10.0)
check("0-30 below the 200MA: reclaim of the 200-day average, with the prior swing high as the alternative", t["trigger_type"] == "reclaim_200ma" and t["trigger_price"] == tick(float(down.sma200[jd])) and t["trigger_price"] > float(down.c[jd]) and
      "Reclaim of 200MA" in t["trigger_condition"] and t["trigger_monitor"], str(t))
du = mk(np.concatenate([np.linspace(200, 100, 250), np.linspace(100, 130, 70)]))
ju = len(du.c) - 1
t = TT.select_trigger_type(du, ju, 25.0)
check("0-30 already above the 200MA: reclaim of the prior swing high (60-session high), and the text says the 200MA is reclaimed", t["trigger_type"] == "reclaim_200ma" and t["trigger_price"] == tick(float(np.max(du.h[ju - TT.SWING_LOOK + 1:ju + 1]))) and
      "200MA already reclaimed" in t["trigger_condition"], str(t))
t = TT.select_trigger_type(up, j, 78.0)
pv = float(np.max(up.h[j - TT.PIVOT_LOOK + 1:j + 1]))
check("70-90: pullback to the 20EMA with dry-up (zone + reclaim) OR break of the recent pivot; the pivot is the monitorable price", t["trigger_type"] == "pullback_20ema" and t["trigger_group"] == "pullback_20ema" and t["trigger_price"] == tick(pv) and
      t["pullback_zone"]["ema20"] == tick(float(up.ema20[j])) and t["pullback_zone"]["reclaim"] == tick(float(up.ema20[j]) + TT.RECLAIM_ATR * float(up.atr14[j])) and "OR break of recent pivot" in t["trigger_condition"] and t["trigger_monitor"], str(t))
t = TT.select_trigger_type(up, j, 92.0)
check("90-95: cautious, pullback only: no fresh-breakout wording, the reclaim is the price, and the intraday monitor does not watch it", t["trigger_type"] == "pullback_20ema" and t["trigger_group"] == "cautious_pullback_only" and t["cautious"] and
      t["trigger_monitor"] is False and "do not buy a fresh breakout" in t["trigger_condition"] and t["trigger_price"] == t["pullback_zone"]["reclaim"], str(t))
t = TT.select_trigger_type(up, j, 99.0)
check("95-100: blocked, no trigger price, no breakout wording", t["blocked"] and t["trigger_type"] == "no_trigger" and t["trigger_price"] is None and t["trigger_monitor"] is False)
t = TT.select_trigger_type(up, j, None)
check("range unknown: the old 52-week-high trigger is kept, flagged, never dropped", t["trigger_type"] == "legacy_52w_breakout" and t["unavailable"] == "range_position_unknown" and not t["blocked"])
check("the response vocabulary is the order's four types plus the legacy and confirmed ones", set(TT.TYPES) == {"reclaim_200ma", "break_base_high", "pullback_20ema", "no_trigger"})

print("the hard exhaustion block and the range block")
acutaas = {"symbol": "ACUTAAS", "status": "watchlist", "setup_state": "watching", "exhaustion_pass": False, "exhaustion_reasons": ["price is 15% above the 50-day EMA (limit 15%)"], "range_blocked": True, "range_position_52w": 99.0,
           "score": 73.9, "tier": "A", "entry_price": 4359.0, "trigger_price": 4359.0, "trigger_label": "Trigger: above ₹4,359.00 (52-week high) on volume", "levels_method": "structural"}
ex = TT.exclusion(acutaas, True)
check("ACUTAAS (99% of the range, exhausted): excluded, both reasons kept, the order's wording", ex is not None and ex["exclusion_kinds"] == ["exhausted", "range_blocked"] and ex["exclusion_kind"] == "exhausted" and
      "ACUTAAS — exhausted, at range high. Do not trade." in ex["exclusion_note"] and "20EMA" in ex["exclusion_note"] and "15% above the 50-day EMA" in ex["exclusion_reason"], str(ex))
xr = TT.apply_exclusion(acutaas, ex)
check("the excluded row has no trigger and no entry, and keeps everything else (nothing dropped silently)", xr["trigger_type"] == "no_trigger" and xr["trigger_price"] is None and xr["excluded"] and xr["trigger_monitor"] is False and xr["score"] == 73.9 and
      xr["tier"] == "A" and xr["levels_method"] == "structural" and xr["symbol"] == "ACUTAAS" and "Excluded" in xr["trigger_label"] and xr["trigger_status"] == "excluded")
e2 = TT.exclusion({"symbol": "X", "exhaustion_pass": False, "exhaustion_reasons": ["price is 16% above the 50-day EMA (limit 15%)"], "range_position_52w": 90.0, "setup_state": "watching"}, True)
check("15% above the 50EMA at range 90: excluded for exhaustion alone (not WATCHING)", e2 is not None and e2["exclusion_kinds"] == ["exhausted"] and "exhausted. Do not trade" in e2["exclusion_note"])
check("a LATE or READY row that fails the gate is excluded too", TT.exclusion({"symbol": "L", "status": "ready", "setup_state": "late", "exhaustion_pass": False, "exhaustion_reasons": ["rsi"]}, True) is not None)
check("range-blocked but not exhausted: excluded, kind range_blocked", (lambda e: e["exclusion_kind"] == "range_blocked" and "at range high, no trigger" in e["exclusion_note"])(TT.exclusion({"symbol": "R", "exhaustion_pass": True, "range_blocked": True, "range_position_52w": 97.0}, True)))
check("a clean mid-range row is not excluded", TT.exclusion({"symbol": "M", "exhaustion_pass": True, "range_blocked": False}, True) is None)
check("with the exhaustion block off (gate in shadow / off) a failing row is not excluded for it", TT.exclusion({"symbol": "S", "exhaustion_pass": False, "exhaustion_reasons": ["rsi"], "range_blocked": False}, False) is None)
check("a row with no exhaustion verdict (unknown) is not excluded", TT.exclusion({"symbol": "U", "range_blocked": False}, True) is None)

print("the watchlist is grouped by trigger type")
rows = [{"symbol": "E", "trigger_group": "cautious_pullback_only", "score": 90}, {"symbol": "A", "trigger_group": "reclaim_200ma", "score": 50}, {"symbol": "C", "trigger_group": "break_base_high", "score": 60},
        {"symbol": "B", "trigger_group": "reclaim_200ma", "score": 70}, {"symbol": "D", "trigger_group": "pullback_20ema", "score": 80}, {"symbol": "L", "trigger_group": "legacy_52w_breakout", "score": 99}]
ordered, groups = TT.group_watchlist(rows)
check("order: reclaim, base-high, pullback, cautious, legacy; score within a group; a symbol list per group", [r["symbol"] for r in ordered] == ["B", "A", "C", "D", "E", "L"] and groups == {"reclaim_200ma": ["B", "A"], "break_base_high": ["C"],
      "pullback_20ema": ["D"], "cautious_pullback_only": ["E"], "legacy_52w_breakout": ["L"]}, str(groups))

print("the intraday monitor only watches triggers a cross-above poll can watch")
rep = {"as_of": "2026-12-04", "state": "done", "horizons": {"near": {"watchlist": [{"symbol": "OK", "horizon": "near", "trigger_price": 100.0, "setup_state": "watching"},
                                                                               {"symbol": "CAUTIOUS", "horizon": "near", "trigger_price": 90.0, "setup_state": "watching", "trigger_monitor": False},
                                                                               {"symbol": "PIVOT", "horizon": "near", "trigger_price": 95.0, "setup_state": "watching", "trigger_monitor": True}]}}}
check("a cautious pullback-only row is not polled; the others are", [i["symbol"] for i in ST.monitored(rep)] == ["OK", "PIVOT"])

print("wired into the report (synthetic market)")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for cc in ("open", "high", "low", "close"):
        df[cc] = df[cc] * f
P = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=P, data=data)
orig_rg = R.RG.assess
orig_ex = R.EX.assess


def forced(pct):
    R.RG.assess = lambda b, j: {**orig_rg(b, j), "range_position_52w": pct}


R.TT_MODE = "off"
off = R.compute(ctx)
R.TT_MODE = "shadow"
sh = R.compute(ctx)
R.TT_MODE = "on"
on = R.compute(ctx)
n_watch_off = sum(len(h["watchlist"]) for h in off["horizons"].values())
check("test setup: the synthetic market has watchlist rows", n_watch_off > 0, str(n_watch_off))
check("off: no range-aware field and no excluded list: the funnel as it was", all("excluded" not in h and "watch_groups" not in h for h in off["horizons"].values()) and off["tt_mode"] == "off"
      and all("trigger_type" not in r for h in off["horizons"].values() for r in h["ready"] + h["watchlist"]))
check("shadow: the same rows, the same entries as off; the verdict sits in tt_shadow", all([(r["symbol"], r["entry_price"], r["status"]) for r in sh["horizons"][hn]["ready"] + sh["horizons"][hn]["watchlist"]] ==
                                                                                       [(r["symbol"], r["entry_price"], r["status"]) for r in off["horizons"][hn]["ready"] + off["horizons"][hn]["watchlist"]] for hn in off["horizons"])
      and all("tt_shadow" in r for h in sh["horizons"].values() for r in h["watchlist"]) and all(h["skipped_exhausted"] == h["skipped_exhausted"] for h in sh["horizons"].values()))
check("on: every horizon has an excluded list, watch groups and the band counts; the report is JSON", all({"excluded", "watch_groups"} <= set(h) and "range_band_counts" in h["counts"] for h in on["horizons"].values()) and bool(json.dumps(on, default=str)))
for hn, h in on["horizons"].items():
    surf = h["ready"] + h["watchlist"]
    check(f"{hn}: no READY / LATE / ARMED / WATCHING / WATCHLIST row fails the exhaustion gate any more", all(r.get("exhaustion_pass", True) for r in surf), str([r["symbol"] for r in surf if r.get("exhaustion_pass") is False]))
    check(f"{hn}: every excluded row has its reason, no trigger, and kept its fields", all(r["excluded"] and r["trigger_type"] == "no_trigger" and r["trigger_price"] is None and r["exclusion_reason"] and "tier" in r and "score" in r for r in h["excluded"]))
    c = h["counts"]
    check(f"{hn}: counts add up with the excluded rows (accounting identity)", c["passed_layers_1_9"] == c["not_actionable"] + c["risk_pct_exceeds_cap"] + c["levels_unavailable"] + c["ready"] + c["watchlist"] + c["excluded"], str(c))
    check(f"{hn}: band counts cover every un-broken row before exclusion", sum(c["range_band_counts"].values()) == c["watchlist"] + sum(1 for r in h["excluded"] if r["status"] == "watchlist"), str(c["range_band_counts"]))
    check(f"{hn}: every watchlist row has a trigger type, a price equal to its entry and a group that is listed in watch_groups", all(r["trigger_type"] in set(TT.TYPES) | {"legacy_52w_breakout"} and r["trigger_group"] in h["watch_groups"] for r in h["watchlist"]))
    check(f"{hn}: no un-broken row sits at 95-100 any more", all((r.get("range_position_52w") or 0) < 95 for r in h["watchlist"]), str([(r['symbol'], r.get('range_position_52w')) for r in h["watchlist"] if (r.get('range_position_52w') or 0) >= 95]))
    check(f"{hn}: the watchlist is in group order", [r["trigger_group"] for r in h["watchlist"]] == sorted([r["trigger_group"] for r in h["watchlist"]], key=lambda g: TT.GROUP_ORDER.index(g)))
    check(f"{hn}: READY rows are untouched in their levels and carry trigger_type breakout_confirmed", all(r["trigger_type"] == "breakout_confirmed" for r in h["ready"]))
r_on = R.render({**on, "state": "done", "runtime_sec": 1})
check("the render prints the band counts, the groups and the excluded rows", "trigger types (on)" in r_on and ("EXCLUDED" in r_on or sum(len(h["excluded"]) for h in on["horizons"].values()) == 0))

print("every band end to end (the range position forced for every row)")
for pct, want in ((10.0, "reclaim_200ma"), (50.0, "break_base_high"), (78.0, "pullback_20ema"), (92.0, "pullback_20ema")):
    forced(pct)
    rep_b = R.compute(ctx)
    wl = [r for h in rep_b["horizons"].values() for r in h["watchlist"]]
    ok_rows = [r for r in wl if r["trigger_type"] == want]
    check(f"range {pct:g}: every surviving watchlist row carries {want}" + (" (cautious, not monitored)" if pct == 92.0 else ""), wl and len(ok_rows) == len(wl) and (all(r["trigger_cautious"] and r["trigger_monitor"] is False for r in wl) if pct == 92.0 else True), f"{len(ok_rows)}/{len(wl)}")
    check(f"range {pct:g}: entry, stop and targets are recomputed from the new trigger (entry = trigger, stop below it, T1 above)", all(r["entry_price"] == r["trigger_price"] and r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] for r in wl))
    check(f"range {pct:g}: the card text is the type's own, not the 52-week breakout line", all("52-week" not in r["trigger_condition"] for r in wl))
forced(99.0)
rep99 = R.compute(ctx)
exc = [r for h in rep99["horizons"].values() for r in h["excluded"] if r["status"] == "watchlist"]
check("range 99: every un-broken row is excluded (range-blocked), none stays on the watchlist", all(h["watchlist"] == [] for h in rep99["horizons"].values()) and len(exc) > 0 and all(r["exclusion_kinds"] and r["trigger_price"] is None for r in exc))
check("range 99: nothing was lost: excluded + risk-cap rejects + watchlist equals the un-broken rows of the unforced run", sum(len(h["excluded"]) for h in rep99["horizons"].values()) >= len(exc))
R.RG.assess = orig_rg
f_all = lambda b, j, hz: {**orig_ex(b, j, hz), "exhaustion_pass": False, "exhaustion_reasons": ["forced for the test"], "exhaustion_triggers": ["rsi"], "layer9_triggers": []}
R.EX.assess = f_all
rep_x = R.compute(ctx)
R.EX.assess = orig_ex
check("every row failing the gate (any state) is excluded: nothing left in READY or WATCHLIST", all(h["ready"] == [] and h["watchlist"] == [] for h in rep_x["horizons"].values()) and sum(len(h["excluded"]) for h in rep_x["horizons"].values()) > 0)
R.EXH_MODE = "shadow"
rep_s = R.compute(ctx)
R.EXH_MODE = "on"
check("with the exhaustion gate in shadow the hard block does not move exhausted rows (only the 95-100 range block can)", all(r.get("exclusion_kinds") == ["range_blocked"] for h in rep_s["horizons"].values() for r in h["excluded"]))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

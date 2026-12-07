"""
Tests for range-aware trigger selection, range as a SIZE input and the exhaustion-only exclusion (surge_trigger_types.py) and their wiring into surge_report.py, 7 Dec (revised 20:35 IST). Synthetic only.   python test_surge_trigger_types.py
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


print("the bands (edges: 30, 70, 90, 98 belong to the band above) and the size multipliers")
check("band edges", [TT.range_band(x) for x in (0, 29.99, 30, 69.99, 70, 89.99, 90, 97.99, 98, 100)] == ["0-30", "0-30", "30-70", "30-70", "70-90", "70-90", "90-98", "90-98", "98-100", "98-100"])
check("an unknown range has no band and no multiplier", TT.range_band(None) is None and TT.range_band(float("nan")) is None and TT.size_multiplier(None) is None)
check("size multipliers: 1.0 / 1.0 / 0.75 / 0.5 / 0.25", [TT.size_multiplier(x) for x in (10, 50, 80, 93, 99)] == [1.0, 1.0, 0.75, 0.5, 0.25] and TT.BANDS == ("0-30", "30-70", "70-90", "90-98", "98-100"))
check("a size note appears only below 1.0R and names the band; the range never blocks", TT.size_note(50) is None and "0.25R size" in TT.size_note(99.0) and "does not block" in TT.size_note(99.0) and "0.5R" in TT.size_note(93.0))

print("each band gets its own trigger; 70-100 all carry BOTH pullback and pivot legs")
up = mk(np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(40)) * 3]))
j = len(up.c) - 1
mid = mk(np.concatenate([np.linspace(100, 200, 200), np.linspace(200, 140, 80), 140 + np.sin(np.arange(40)) * 3]))
jm = len(mid.c) - 1
t = TT.select_trigger_type(mid, jm, 50.0)
base_hi = float(np.max(mid.h[jm - TT.BASE_LOOK + 1:jm + 1]))
check("30-70: break of the BASE high (the 40-session high, not the 52-week high), on volume, 1.0R", t["trigger_type"] == "break_base_high" and t["trigger_price"] == tick(base_hi) and t["trigger_price"] < float(mid.high52[jm]) - 20 and
      "Break of base high" in t["trigger_condition"] and "1.5x" in t["trigger_condition"] and t["trigger_monitor"] and t["range_size_multiplier"] == 1.0 and t["size_note"] is None, str(t))
down = mk(np.linspace(200, 100, 320))
jd = len(down.c) - 1
t = TT.select_trigger_type(down, jd, 10.0)
check("0-30 below the 200MA: reclaim of the 200-day average, 1.0R", t["trigger_type"] == "reclaim_200ma" and t["trigger_price"] == tick(float(down.sma200[jd])) and t["trigger_price"] > float(down.c[jd]) and
      "Reclaim of 200MA" in t["trigger_condition"] and t["trigger_monitor"] and t["range_size_multiplier"] == 1.0, str(t))
du = mk(np.concatenate([np.linspace(200, 100, 250), np.linspace(100, 130, 70)]))
ju = len(du.c) - 1
t = TT.select_trigger_type(du, ju, 25.0)
check("0-30 already above the 200MA: reclaim of the prior swing high (60-session high)", t["trigger_type"] == "reclaim_200ma" and t["trigger_price"] == tick(float(np.max(du.h[ju - TT.SWING_LOOK + 1:ju + 1]))) and
      "200MA already reclaimed" in t["trigger_condition"], str(t))
pv = float(np.max(up.h[j - TT.PIVOT_LOOK + 1:j + 1]))
for pct, mult in ((78.0, 0.75), (92.0, 0.5), (96.0, 0.5), (98.0, 0.25), (99.5, 0.25)):
    t = TT.select_trigger_type(up, j, pct)
    check(f"range {pct:g} ({t['range_band']}): pullback to the 20EMA + reclaim OR break of the recent pivot, monitorable, {mult:g}R", t["trigger_type"] == "pullback_20ema" and t["trigger_group"] == "pullback_20ema" and t["trigger_price"] == tick(pv) and
          t["pullback_zone"]["ema20"] == tick(float(up.ema20[j])) and t["pullback_zone"]["reclaim"] == tick(float(up.ema20[j]) + TT.RECLAIM_ATR * float(up.atr14[j])) and t["alt_trigger_price"] == t["pullback_zone"]["reclaim"] and
          "OR break of recent pivot" in t["trigger_condition"] and t["trigger_monitor"] and t["range_size_multiplier"] == mult and t["size_note"] is not None, str(t))
    check(f"range {pct:g}: nothing in the selection can block (no blocked / cautious flag, a trigger price exists)", "blocked" not in t and "cautious" not in t and t["trigger_price"] is not None and "do not buy" not in t["trigger_condition"].lower())
t = TT.select_trigger_type(up, j, 99.0)
check("98-100: the text carries the 0.25R size note", "0.25R size" in t["trigger_condition"] and "0.25R" in t["trigger_label"])
t = TT.select_trigger_type(up, j, None)
check("range unknown: the old 52-week-high trigger is kept, flagged, never dropped; no multiplier", t["trigger_type"] == "legacy_52w_breakout" and t["unavailable"] == "range_position_unknown" and t["range_size_multiplier"] is None)
check("the response vocabulary: the order's types, the ARMED buy-stop and no_trigger", set(TT.TYPES) == {"reclaim_200ma", "break_base_high", "pullback_20ema", "armed_buystop", "no_trigger"})

print("ARMED is exempt from the range bands; READY / LATE are not range-gated")
for pct in (10.0, 50.0, 80.0, 93.0, 99.5):
    a = TT.armed_fields(pct)
    check(f"ARMED at range {pct:g}: armed_buystop, group armed, 1.0R, exempt, monitored", a["trigger_type"] == "armed_buystop" and a["trigger_group"] == "armed_buystop" and a["range_size_multiplier"] == 1.0 and a["range_exempt"] and a["size_note"] is None and a["trigger_monitor"])
r99 = TT.ready_fields(99.0)
check("READY at 99%: stays READY (breakout_confirmed), 0.25R, with the size note, not monitored, not exempt", r99["trigger_type"] == "breakout_confirmed" and r99["range_size_multiplier"] == 0.25 and "0.25R size" in r99["size_note"] and r99["trigger_monitor"] is False and not r99["range_exempt"])
check("READY at 50%: 1.0R, no note", TT.ready_fields(50.0)["range_size_multiplier"] == 1.0 and TT.ready_fields(50.0)["size_note"] is None)

print("exhaustion is the ONLY exclusion")
acutaas = {"symbol": "ACUTAAS", "status": "watchlist", "setup_state": "watching", "exhaustion_pass": False, "exhaustion_reasons": ["price is 15% above the 50-day EMA (limit 15%)"], "range_position_52w": 99.0,
           "score": 73.9, "tier": "A", "entry_price": 4359.0, "trigger_price": 4359.0, "trigger_label": "Trigger: above ₹4,359.00 (52-week high) on volume", "levels_method": "structural", "range_size_multiplier": 0.25}
ex = TT.exclusion(acutaas, True)
check("ACUTAAS (99% of the range, exhausted): excluded with the gate's reason", ex is not None and ex["exclusion_kinds"] == ["exhausted"] and ex["exclusion_kind"] == "exhausted" and "ACUTAAS — exhausted" in ex["exclusion_note"] and
      "Do not trade" in ex["exclusion_note"] and "15% above the 50-day EMA" in ex["exhaustion_excluded_reason"] and ex["exclusion_reason"] == ex["exhaustion_excluded_reason"], str(ex))
xr = TT.apply_exclusion(acutaas, ex)
check("the excluded row has no trigger and no entry, size 0, and keeps everything else (nothing dropped silently)", xr["trigger_type"] == "no_trigger" and xr["trigger_price"] is None and xr["excluded"] and xr["trigger_monitor"] is False and xr["score"] == 73.9 and
      xr["tier"] == "A" and xr["levels_method"] == "structural" and xr["symbol"] == "ACUTAAS" and "Excluded" in xr["trigger_label"] and xr["trigger_status"] == "excluded" and xr["range_size_multiplier"] == 0.0 and "size 0" in xr["size_note"])
check("a clean row at 99% is NOT excluded (the range never excludes)", TT.exclusion({"symbol": "N", "exhaustion_pass": True, "range_position_52w": 99.0, "range_blocked": True}, True) is None)
check("a clean row at 99.9% with no exhaustion field is not excluded", TT.exclusion({"symbol": "N2", "range_position_52w": 99.9}, True) is None)
check("a READY / LATE row that fails the gate is excluded, ARMED too", all(TT.exclusion({"symbol": "L", "status": st, "setup_state": ss, "exhaustion_pass": False, "exhaustion_reasons": ["rsi"]}, True) is not None for st, ss in (("ready", "late"), ("ready", "fresh"), ("watchlist", "armed"))))
check("with the exhaustion block off (gate in shadow / off) a failing row is not excluded", TT.exclusion({"symbol": "S", "exhaustion_pass": False, "exhaustion_reasons": ["rsi"]}, False) is None)
check("a row with no exhaustion verdict (unknown) is not excluded", TT.exclusion({"symbol": "U"}, True) is None)

print("the watchlist is grouped by trigger type")
rows = [{"symbol": "L", "trigger_group": "legacy_52w_breakout", "score": 99}, {"symbol": "A", "trigger_group": "reclaim_200ma", "score": 50}, {"symbol": "C", "trigger_group": "break_base_high", "score": 60},
        {"symbol": "B", "trigger_group": "reclaim_200ma", "score": 70}, {"symbol": "D", "trigger_group": "pullback_20ema", "score": 80}, {"symbol": "R", "trigger_group": "armed_buystop", "score": 10}]
ordered, groups = TT.group_watchlist(rows)
check("order: armed, reclaim, base-high, pullback, legacy; score within a group", [r["symbol"] for r in ordered] == ["R", "B", "A", "C", "D", "L"] and groups == {"armed_buystop": ["R"], "reclaim_200ma": ["B", "A"], "break_base_high": ["C"],
      "pullback_20ema": ["D"], "legacy_52w_breakout": ["L"]}, str(groups))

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
real_assess = R.AR.assess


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
      and all("tt_shadow" in r for h in sh["horizons"].values() for r in h["watchlist"] if r.get("setup_state") != "armed"))
check("on: every horizon has an excluded list, watch groups and the band / size counts; the report is JSON", all({"excluded", "watch_groups"} <= set(h) and {"range_band_counts", "range_size_multipliers", "range_band_counts_all", "size_reduced", "armed_exempt"} <= set(h["counts"])
                                                                                                                   for h in on["horizons"].values()) and bool(json.dumps(on, default=str)))
for hn, h in on["horizons"].items():
    surf = h["ready"] + h["watchlist"]
    check(f"{hn}: no READY / LATE / ARMED / WATCHING / WATCHLIST row fails the exhaustion gate", all(r.get("exhaustion_pass", True) for r in surf), str([r["symbol"] for r in surf if r.get("exhaustion_pass") is False]))
    check(f"{hn}: every excluded row is exhausted, has its reason, no trigger, size 0, and kept its fields", all(r["excluded"] and r["exclusion_kind"] == "exhausted" and r["exhaustion_pass"] is False and r["exhaustion_excluded_reason"] and r["trigger_type"] == "no_trigger" and
                                                                                                                  r["trigger_price"] is None and r["range_size_multiplier"] == 0.0 and "tier" in r and "score" in r for r in h["excluded"]))
    c = h["counts"]
    check(f"{hn}: counts add up with the excluded rows (accounting identity)", c["passed_layers_1_9"] == c["not_actionable"] + c["risk_pct_exceeds_cap"] + c["levels_unavailable"] + c["ready"] + c["watchlist"] + c["excluded"], str(c))
    check(f"{hn}: every surfaced row carries a size multiplier equal to its band's, and the skipped list is exactly the excluded list", all(r["range_size_multiplier"] == TT.size_multiplier(r.get("range_position_52w")) or r.get("range_exempt") for r in surf)
          and [r["symbol"] for r in h["skipped_exhausted"]] == [r["symbol"] for r in h["excluded"]] and c["excluded"] == c["excluded_exhausted"])
    check(f"{hn}: every watchlist row has a trigger type and a group that is listed in watch_groups", all(r["trigger_type"] in set(TT.TYPES) | {"legacy_52w_breakout"} and r["trigger_group"] in h["watch_groups"] for r in h["watchlist"]))
    check(f"{hn}: the watchlist is in group order", [r["trigger_group"] for r in h["watchlist"]] == sorted([r["trigger_group"] for r in h["watchlist"]], key=lambda g: TT.GROUP_ORDER.index(g)))
    check(f"{hn}: READY rows keep their levels and carry trigger_type breakout_confirmed with a size", all(r["trigger_type"] == "breakout_confirmed" and "range_size_multiplier" in r for r in h["ready"]))
r_on = R.render({**on, "state": "done", "runtime_sec": 1})
check("the render prints the band counts with their sizes, the groups and the excluded rows", "trigger types (on)" in r_on and "(0.25R)" in r_on and ("EXCLUDED" in r_on or sum(len(h["excluded"]) for h in on["horizons"].values()) == 0))

print("every band end to end (the range position forced for every row)")
for pct, want, mult in ((10.0, "reclaim_200ma", 1.0), (50.0, "break_base_high", 1.0), (78.0, "pullback_20ema", 0.75), (92.0, "pullback_20ema", 0.5), (96.0, "pullback_20ema", 0.5), (99.0, "pullback_20ema", 0.25)):
    forced(pct)
    rep_b = R.compute(ctx)
    wl = [r for h in rep_b["horizons"].values() for r in h["watchlist"] if r.get("setup_state") != "armed"]
    ok_rows = [r for r in wl if r["trigger_type"] == want]
    check(f"range {pct:g}: every surviving watchlist row carries {want} at {mult:g}R, none excluded for the range", wl and len(ok_rows) == len(wl) and all(r["range_size_multiplier"] == mult and r["trigger_monitor"] and not r.get("excluded") for r in wl) and
          all(e["exclusion_kind"] == "exhausted" for h in rep_b["horizons"].values() for e in h["excluded"]), f"{len(ok_rows)}/{len(wl)}")
    check(f"range {pct:g}: entry, stop and targets are recomputed from the new trigger (entry = trigger, stop below it, T1 above)", all(r["entry_price"] == r["trigger_price"] and r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] for r in wl))
    check(f"range {pct:g}: the card text is the type's own, not the 52-week breakout line" + (", with the size note" if mult < 1.0 else ""), all("52-week high" not in r["trigger_condition"] and "52-week-high" not in r["trigger_condition"] for r in wl) and (all("R size" in r["trigger_condition"] for r in wl) if mult < 1.0 else True))
    if pct == 99.0:
        wl99 = wl
        rd = [r for h in rep_b["horizons"].values() for r in h["ready"]]
        check("range 99: READY / LATE rows stay READY, 0.25R with the size note, none excluded for the range", all(r["range_size_multiplier"] == 0.25 and "0.25R size" in r["size_note"] and "0.25R size" in r["trigger_condition"] and r["status"] == "ready" for r in rd), f"{len(rd)} ready rows")
        check("range 99: no row anywhere is range-excluded (the old 95-100 block is gone)", sum(len(h["watchlist"]) for h in rep_b["horizons"].values()) >= sum(len(h["watchlist"]) for h in off["horizons"].values()) - sum(len(h["excluded"]) for h in rep_b["horizons"].values()) - 5)
R.RG.assess = orig_rg

print("ARMED at any range stays ARMED (forced arming on every un-broken row)")


def force_arm(b, j, trig, rs_hist=None, sector_rank=None, regime_state=None):
    out = real_assess(b, j, trig, rs_hist, sector_rank, regime_state)
    if trig["status"] == "watchlist" and not trig.get("failed_breakout"):
        piv = float(b.high52[j])
        out.update(setup_state="armed", arm_order_price=R.AR._tick_up(piv * 1.0025), arm_expiry_sessions=5, arming_criteria_met=8, arming_criteria_detail={k: True for k in R.AR.CRITERIA})
    return out


R.AR.assess = force_arm
for pct in (20.0, 55.0, 80.0, 93.0, 99.0):
    forced(pct)
    rep_a = R.compute(ctx)
    arm = [r for h in rep_a["horizons"].values() for r in h["watchlist"] if r["setup_state"] == "armed"]
    check(f"range {pct:g}: ARMED rows exist and show ARMED with the buy-stop, 1.0R, exempt, not cautious / excluded", len(arm) > 0 and all(r["trigger_type"] == "armed_buystop" and r["range_size_multiplier"] == 1.0 and r["range_exempt"] and r["entry_price"] == r["arm_order_price"] and
          "Buy-stop" in r["trigger_label"] and "do not enter at market" in r["trigger_condition"] and r["trigger_monitor"] and r["size_note"] is None for r in arm), f"{len(arm)} armed")
R.AR.assess = real_assess
R.RG.assess = orig_rg

print("exhaustion forced on every row: READY / LATE / ARMED / WATCHING all excluded with a reason")
forced(99.0)
R.EX.assess = lambda b, j, hz: {**orig_ex(b, j, hz), "exhaustion_pass": False, "exhaustion_reasons": ["forced for the test"], "exhaustion_triggers": ["rsi"], "layer9_triggers": []}
rep_x = R.compute(ctx)
R.EX.assess = orig_ex
R.RG.assess = orig_rg
check("every row failing the gate (any state, range 99) is excluded: nothing left in READY or WATCHLIST", all(h["ready"] == [] and h["watchlist"] == [] for h in rep_x["horizons"].values()) and sum(len(h["excluded"]) for h in rep_x["horizons"].values()) > 0)
exr = [r for h in rep_x["horizons"].values() for r in h["excluded"]]
check("the excluded rows include READY ones, each with its reason and size 0", any(r["status"] == "ready" for r in exr) and all(r["exhaustion_excluded_reason"] == "forced for the test" and r["range_size_multiplier"] == 0.0 for r in exr))
R.EXH_MODE = "shadow"
rep_s = R.compute(ctx)
R.EXH_MODE = "on"
check("with the exhaustion gate in shadow nothing is excluded at all (the range never excludes)", all(h["excluded"] == [] for h in rep_s["horizons"].values()))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

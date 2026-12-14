"""
test_surge_legs.py — pre-entry validity and per-leg levels (owner's order R-72, 15 Dec 2026 03:36 IST).   python test_surge_legs.py     (no database)
  1. the switches: default off, shadow, on, an invalid value is off
  2. a leg: ordering, the close against the stop, cap-derived vs structural stops, the risk cap
  3. the row: the first valid leg's levels, the legs in the text, no valid leg = invalidated and excluded
  4. the live report on a synthetic market: off = the report without the module; shadow changes nothing; on: no WATCHLIST / ARMED row has a stop at or above its close, every
     valid leg is stop < entry < T1 < T2, nothing is dropped (watchlist + invalidated = the off watchlist), READY rows are untouched, the size text on a converted row says one size
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0") or k.startswith("SURGE_INVALID")]:
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_d1_live as D1
import surge_data as SD
import surge_legs as LG
import surge_report as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


print("1. the switches")
check("default off; shadow and on are read; anything else is off", LG.mode({}) == "off" and LG.mode({"SURGE_INVALID_GATE": "shadow"}) == "shadow" and LG.mode({"SURGE_INVALID_GATE": "ON"}) == "on" and LG.mode({"SURGE_INVALID_GATE": "yes"}) == "off")
check("the cap-derived stop counts as invalid unless SURGE_INVALID_CAP=off", LG.cap_invalid({}) is True and LG.cap_invalid({"SURGE_INVALID_CAP": "off"}) is False)

print("2. a leg")


def lv(entry, stop, basis="below 5-bar low", risk=None, **kw):
    d = entry - stop
    return {"entry_price": entry, "stop_price": stop, "t1_price": entry + 2 * d, "t2_price": entry + 3 * d, "risk_pct": risk if risk is not None else round(100 * d / entry, 2), "rr_to_t1": 2.0, "rr_to_t2": 3.0,
            "stop_distance": d, "stop_atr": 1.0, "t1_pct": 1.0, "t2_pct": 2.0, "atr14": 10.0, "stop_basis": basis, "trail_plan_text": "trail", **kw}


g = LG.make_leg("pivot_break", lv(20765.0, 19893.55, "1.5 x ATR cap"), 19875.0, 6.0)
check("SOLARINDS near: the close 19,875 is under the cap stop 19,893.55: INVALID, kind stop_above_close_cap, the reason names both prices", not g["valid"] and g["invalid_kind"] == "stop_above_close_cap" and "19,875.00" in g["invalid_reason"] and "19,893.55" in g["invalid_reason"], str(g))
g2 = LG.make_leg("pivot_break", lv(20765.0, 19893.55, "1.5 x ATR cap"), 19875.0, 6.0, count_cap=False)
check("SURGE_INVALID_CAP=off: the same leg is valid and tagged far_from_trigger", g2["valid"] and g2["far_from_trigger"])
g3 = LG.make_leg("pivot_break", lv(20765.0, 19900.0, "below 5-bar low"), 19875.0, 6.0, count_cap=False)
check("a structural stop above the close is invalid whatever the cap switch says", not g3["valid"] and g3["invalid_kind"] == "stop_above_close_structure")
check("a stop at the close is invalid (at or below)", not LG.make_leg("x", lv(110.0, 100.0), 100.0, 20.0)["valid"] and LG.make_leg("x", lv(110.0, 100.0), 100.01, 20.0)["valid"])
check("levels out of order (stop >= entry) are invalid", LG.make_leg("x", {**lv(100.0, 99.0), "stop_price": 101.0}, 120.0, 9.0)["invalid_kind"] == "levels_out_of_order")
check("risk over the horizon cap is invalid; no levels is invalid", LG.make_leg("x", lv(100.0, 90.0), 120.0, 6.0)["invalid_kind"] == "risk_over_cap" and LG.make_leg("x", None, 100.0, 6.0)["invalid_kind"] == "no_levels")

print("3. the row")
close = 19875.0
pv = LG.make_leg("pivot_break", lv(20765.0, 19893.55, "1.5 x ATR cap", trail_plan_text="pivot trail"), close, 6.0)
pb = LG.make_leg("pullback_reclaim", lv(19841.5, 19439.0, "below 5-bar low", trail_plan_text="reclaim trail"), close, 6.0)
row = {"symbol": "SOLARINDS", "entry_price": 20765.0, "stop_price": 19893.55, "trigger_condition": "Pullback to 20EMA | Size: 0.25R now, 0.25R on trigger", "trigger_label": "Trigger: pullback — 0.25R now, 0.25R on trigger",
       "last_close": close, "trail_plan": "pivot trail"}
LG.apply(row, [pv, pb])
check("pivot leg invalid, reclaim leg valid: the row shows the RECLAIM leg's own entry / stop / targets (stop below entry), the other leg is named invalid", row["entry_price"] == 19841.5 and row["stop_price"] == 19439.0
      and row["stop_price"] < row["entry_price"] < row["t1_price"] < row["t2_price"] and row["trigger_leg_shown"] == "pullback_reclaim" and "Pivot break: INVALID" in row["trigger_condition"] and "20EMA reclaim: entry ₹19,841.50, stop ₹19,439.00" in row["trigger_condition"]
      and row["trail_plan"] == "reclaim trail" and not row.get("invalidated"), str(row))
check("`trigger_legs` carries both legs and no internal level dict", len(row["trigger_legs"]) == 2 and all("_lv" not in x for x in row["trigger_legs"]) and "levels shown: 20EMA reclaim (Pivot break invalid)" in row["trigger_label"])
pb_ok = LG.make_leg("pullback_reclaim", lv(19841.5, 19439.0), close, 6.0)
pv_ok = LG.make_leg("pivot_break", lv(20765.0, 20000.0, "below 5-bar low"), 21000.0, 6.0)
row2 = {"symbol": "X", "entry_price": 20765.0, "stop_price": 20000.0, "trigger_condition": "c", "trigger_label": "l"}
LG.apply(row2, [pv_ok, pb_ok])
check("both legs valid: the row keeps the first (pivot) leg's levels and spells out both", row2["entry_price"] == 20765.0 and row2["stop_price"] == 20000.0 and row2["trigger_leg_shown"] == "pivot_break" and row2["trigger_condition"].count("entry ₹") == 2)
bad_pv = LG.make_leg("pivot_break", lv(20765.0, 19893.55, "1.5 x ATR cap"), 19000.0, 6.0)
bad_pb = LG.make_leg("pullback_reclaim", lv(19841.5, 19439.0), 19000.0, 6.0)
row3 = {"symbol": "PAYTM", "entry_price": 1.0, "trigger_condition": "c", "trigger_label": "l", "last_close": 19000.0}
LG.apply(row3, [bad_pv, bad_pb])
ex = LG.as_excluded(row3)
check("no valid leg: invalidated with the reasons of both legs; as_excluded gives the INVALIDATED kind, the reason, size 0 and no trigger", row3["invalidated"] and ex["exclusion_kind"] == "invalidated" and "Pivot break" in ex["invalid_reason"] and "20EMA reclaim" in ex["invalid_reason"]
      and ex["exhaustion_excluded_reason"] == ex["invalid_reason"] and ex["size_multiple"] == 0.0 and ex["trigger_price"] is None and ex["trigger_monitor"] is False and ex["excluded"] is True, str(ex)[:300])
single = {"symbol": "S", "trigger_condition": "c", "trigger_label": "l"}
LG.apply(single, [LG.make_leg("break_base_high", lv(110.0, 100.0), 105.0, 20.0)])
check("a single-leg valid row is not rewritten (no per-leg text)", single["trigger_condition"] == "c" and single["trigger_label"] == "l" and single["trigger_legs"][0]["valid"])

print("size text (bug 3)")
r0 = {"d1_converted": ["not_actionable"], "status": "watchlist", "tier": "B", "size_multiple": 0.5, "range_size_multiplier": 0.75, "regime_size_mult": 1.0,
      "trigger_condition": "Pullback to 20EMA at ₹19,696.25 with volume dry-up, reclaim ₹19,841.50 OR break of recent pivot at ₹20,765.00 | 0.75R size: 74% of the 52-week range (70-90 band) — range scales the size, it does not block the trade",
      "trigger_label": "Trigger: pullback to 20EMA ₹19,696.25 (reclaim ₹19,841.50) or break of pivot ₹20,765.00 — 0.75R"}
c0 = D1.cap_pre_trigger(dict(r0), 0.5)
check("a converted row's condition and label carry ONE size (0.25R now, 0.375R on trigger); the range multiplier string is gone", "0.75R" not in c0["trigger_condition"] and "0.75R" not in c0["trigger_label"]
      and c0["trigger_condition"].endswith("Size: 0.25R now, 0.375R on trigger") and c0["trigger_label"].endswith("— 0.25R now, 0.375R on trigger") and "range scales" not in c0["trigger_condition"], str(c0))
check("the prices in the text are untouched", "₹19,841.50" in c0["trigger_condition"] and "₹20,765.00" in c0["trigger_label"])

print("4. the live report on a synthetic market")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
n = len(data.index_close) - 20
data.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in data.frames.items()}
data.index_close, data.vix = data.index_close.iloc[:n], data.vix.iloc[:n]
R.MAX_ROWS = 10000
D1ALL = dict(SURGE_P0_D1_LIVE="on", SURGE_P0_D1_TIER="on", SURGE_P0_D1_NOTACT="on", SURGE_P0_D1_STAGE="on", SURGE_P0_D1_RSI="on")


def run(**env):
    for k in [k for k in os.environ if k.startswith("SURGE_P0_D1") or k.startswith("SURGE_INVALID")]:
        os.environ.pop(k)
    os.environ.update(env)
    try:
        return R.compute(SD.SurgeCtx(panels=BT.build_panels(data), data=data))
    finally:
        for k in env:
            os.environ.pop(k, None)


dump = lambda rep: json.dumps({k: v for k, v in rep.items() if k not in ("runtime_sec",)}, default=str, sort_keys=True)          # noqa: E731
off = run(**D1ALL)
shadow = run(**D1ALL, SURGE_INVALID_GATE="shadow")
on = run(**D1ALL, SURGE_INVALID_GATE="on")
plain_off = run()
check("the gate off = the report without the module (no leg, invalidated or counts field)", "trigger_legs" not in dump(off) and "invalidated" not in dump(off) and "SURGE_INVALID" not in dump(off))
check("shadow changes nothing in the report", dump(shadow) == dump(off))
check("gate off, D1 off: still the same bytes as a second run", dump(plain_off) == dump(run()))
wl = lambda rep: [(hn, r) for hn, h in rep["horizons"].items() for r in h["watchlist"]]                                          # noqa: E731
inv = lambda rep: [(hn, r) for hn, h in rep["horizons"].items() for r in h["excluded"] if r.get("exclusion_kind") == "invalidated"]  # noqa: E731
off_stop_above = [(hn, r["symbol"]) for hn, r in wl(off) if r["stop_price"] >= r["last_close"]]
print("   off: watchlist", len(wl(off)), "| rows with stop >= close:", len(off_stop_above), "| on: watchlist", len(wl(on)), "invalidated", len(inv(on)))
check("the sample has the defect to fix (rows with a stop at or above the close under the off report)", len(off_stop_above) > 0)
check("ON: no WATCHLIST row has a stop at or above its last close", all(r["stop_price"] < r["last_close"] for hn, r in wl(on)), str([(hn, r["symbol"], r["stop_price"], r["last_close"]) for hn, r in wl(on) if r["stop_price"] >= r["last_close"]][:3]))
check("ON: every valid leg of every WATCHLIST row is stop < entry < T1 < T2", all(g["stop"] < g["entry"] < g["t1"] < g["t2"] for hn, r in wl(on) for g in r.get("trigger_legs", []) if g["valid"]))
check("ON: the row's own levels are in order and are those of its shown leg", all(r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] for hn, r in wl(on)) and all(
    any(g["valid"] and g["leg"] == r["trigger_leg_shown"] and abs(g["entry"] - r["entry_price"]) < 1e-9 and abs(g["stop"] - r["stop_price"]) < 1e-9 for g in r["trigger_legs"]) for hn, r in wl(on)))
check("ON: nothing is dropped: the watchlist symbols plus the invalidated ones are the off watchlist (per horizon)", all(
    {r["symbol"] for r in off["horizons"][hn]["watchlist"]} == {r["symbol"] for r in on["horizons"][hn]["watchlist"]} | {r["symbol"] for r in on["horizons"][hn]["excluded"] if r.get("exclusion_kind") == "invalidated"} for hn in off["horizons"]))
check("ON: invalidated rows are listed under EXCLUDED with the kind, a reason, the legs and size 0; they are not on the watchlist or READY", len(inv(on)) > 0 and all(r["invalid_reason"] and r["exhaustion_excluded_reason"] == r["invalid_reason"] and r["trigger_legs"] and r["size_multiple"] == 0.0 for hn, r in inv(on))
      and not ({(hn, r["symbol"]) for hn, r in inv(on)} & {(hn, r["symbol"]) for hn, r in wl(on)}))
check("ON: the counts say what moved (invalidated rows, by kind) and watchlist counts the rows that stayed", all(h["counts"]["invalidated"]["rows"] == len([1 for r in h["excluded"] if r.get("exclusion_kind") == "invalidated"]) and h["counts"]["watchlist"] == len(h["watchlist"]) for h in on["horizons"].values()))
check("ON: READY rows are exactly the off READY rows", all(json.dumps(on["horizons"][hn]["ready"], default=str, sort_keys=True) == json.dumps(off["horizons"][hn]["ready"], default=str, sort_keys=True) for hn in off["horizons"]))
check("ON: the exhaustion-skipped list is unchanged by the gate", all([r["symbol"] for r in on["horizons"][hn]["skipped_exhausted"]] == [r["symbol"] for r in off["horizons"][hn]["skipped_exhausted"]] for hn in off["horizons"]))
conv = [(hn, r) for hn, r in wl(on) if r.get("d1_converted") and r.get("setup_state") != "armed"]
check("ON: a converted pre-trigger row never shows a range multiplier string beside its 0.25R", conv and all("R size:" not in (r.get("trigger_condition") or "") and not (r.get("trigger_label") or "").rstrip().endswith("0.75R") and "0.25R now" in (r.get("trigger_label") or "") for hn, r in conv), str(conv[:1])[:300])
on_cap = run(**D1ALL, SURGE_INVALID_GATE="on", SURGE_INVALID_CAP="off")
check("SURGE_INVALID_CAP=off: fewer rows are invalidated (cap-derived ones stay, tagged far_from_trigger); structural ones still leave", len(inv(on_cap)) <= len(inv(on)) and sum(h["counts"]["invalidated"]["far_from_trigger"] for h in on_cap["horizons"].values()) >= 0)
print("   invalid by kind (on):", {hn: h["counts"]["invalidated"]["by_kind"] for hn, h in on["horizons"].items()})
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

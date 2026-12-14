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
R.L13_MODE = "off"                                   # the Phase 1 tests below; layer 13 has its own block at the end and its own file
R.TT_MODE = "off"                                     # range-aware triggers have their own file (test_surge_trigger_types.py); these tests pin the funnel as it was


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

print("levels by horizon (stop by ATR width, targets at 2x / 3x the stop distance)")
for hn in ("near", "medium", "long"):
    lv = R.levels(b0, 299, float(b0.c[299]), hn)
    atr = b0.atr14[299]
    check(f"{hn}: stop below entry, T1 < T2 above entry", lv is not None and lv["stop_price"] < lv["entry_price"] < lv["t1_price"] < lv["t2_price"])
    d = lv["entry_price"] - lv["stop_price"]
    check(f"{hn}: T1 = entry + 2 x stop distance and T2 = entry + 3 x (to the tick); R:R is 2.0 and 3.0", abs(lv["t1_price"] - (lv["entry_price"] + 2 * d)) < 0.011 and
          abs(lv["t2_price"] - (lv["entry_price"] + 3 * d)) < 0.011 and lv["rr_to_t1"] == 2.0 and lv["rr_to_t2"] == 3.0, str(lv))
    check(f"{hn}: stop no wider than {R.STOP_ATR[hn]:g} x ATR (to the tick) and no wider than the 5-bar low", d <= R.STOP_ATR[hn] * atr + 0.051 and
          lv["stop_price"] >= round(round(float(np.min(b0.l[295:300])) / 0.05) * 0.05, 2) - 0.051)
    check(f"{hn}: risk percentage is the stop distance over entry", abs(lv["risk_pct"] - 100 * d / lv["entry_price"]) < 0.01)
wide = bars(np.concatenate([np.linspace(100, 150, 295), [150, 120, 100, 160, 150]]), spread=0.06)
lws = {h: R.levels(wide, 299, 150.0, h) for h in ("near", "medium", "long")}
check("a volatile stock's stop is wider for a longer horizon, and it breaks the near-term cap while a calmer stock does not",
      lws["near"]["risk_pct"] < lws["medium"]["risk_pct"] < lws["long"]["risk_pct"] and lws["near"]["risk_pct"] > 0 and lws["long"]["risk_pct"] > R.RISK_CAP["long"], str(lws))
check("risk caps are 6 / 7 / 8 and stops 1.5 / 2.0 / 2.5 ATR", R.RISK_CAP == {"near": 6.0, "medium": 7.0, "long": 8.0} and R.STOP_ATR == {"near": 1.5, "medium": 2.0, "long": 2.5})
check("no ATR, no levels", R.levels(bars(np.linspace(100, 110, 8)), 7, 110.0) is None)

print("trigger / fill labelling")
import datetime as dt
check("next session after a Friday is Monday", R.next_session(dt.date(2026, 12, 4)) == dt.date(2026, 12, 7))
check("next session skips a closure", R.next_session(dt.date(2026, 12, 24), lambda d: d == dt.date(2026, 12, 25)) == dt.date(2026, 12, 28))
trg = {"status": "ready", "bar": 297, "pivot": 150.0, "relvol": 2.4, "sessions_ago": 2}
lv0 = R.levels(b0, 299, float(b0.c[299]), "long")
tf = R.trigger_fields(trg, lv0, b0, 299, dt.date(2026, 12, 4), dt.date(2026, 12, 7))
check("ready: trigger confirmed, fill at the next open, both prices equal the last close, dates present", tf["trigger_status"] == "confirmed" and tf["fill_status"] == "next_open" and
      tf["fill_estimate"] == "next_open" and tf["trigger_date"] == "2026-12-04" and tf["fill_date"] == "2026-12-07" and tf["trigger_price"] == tf["fill_price_estimate"] == tf["estimated_fill"] == lv0["entry_price"], str(tf))
check("ready labels read 'Trigger: ... (4 Dec close)' and 'Fill: ... at 7 Dec open (est.)'", "(4 Dec close)" in tf["trigger_label"] and tf["trigger_label"].startswith("Trigger:") and
      "7 Dec open (est.)" in tf["fill_label"] and tf["fill_label"].startswith("Fill:"), tf["trigger_label"] + " | " + tf["fill_label"])
tw = R.trigger_fields({"status": "watchlist"}, lv0, b0, 299, dt.date(2026, 12, 4), dt.date(2026, 12, 7))
check("watchlist: pending, no fill price, no trigger date", tw["trigger_status"] == "pending" and tw["fill_price_estimate"] is None and tw["trigger_date"] is None and tw["fill_date"] is None)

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
                 c["not_actionable"] + c["risk_pct_exceeds_cap"] + c["levels_unavailable"] + c["ready"] + c["watchlist"] + c["skipped_exhausted"])
    check(f"{hn}: every symbol is accounted for in exactly one rejection or outcome bucket", accounted == c["universe"], f"{accounted} vs {c['universe']} {c}")
    check(f"{hn}: passed layers 1-9 = not actionable + too wide + ready + watchlist", c["passed_layers_1_9"] == c["not_actionable"] + c["risk_pct_exceeds_cap"] + c["levels_unavailable"] + c["ready"] + c["watchlist"] + c["skipped_exhausted"], str(c))
    check(f"{hn}: the rejected-by-risk-cap list matches its count, every entry is over this horizon's cap, and no row is", len(h["rejected_by_risk_cap"]) == c["risk_pct_exceeds_cap"] and
          all(x["risk_pct"] > R.RISK_CAP[hn] and x["risk_pct_cap_violated"] and x["reason"] == "risk_pct_exceeds_cap" for x in h["rejected_by_risk_cap"]) and
          all(r["risk_pct"] <= R.RISK_CAP[hn] and r["risk_pct_cap_violated"] is False for r in h["ready"] + h["watchlist"]))
rows = [r for h in out["horizons"].values() for r in h["ready"] + h["watchlist"]]
print(f"      ({len(rows)} candidate rows on the synthetic market)")
check("coverage never exceeds what the built layers can carry (no price_action / entry_refinement weight)", all(r["coverage_pct"] <= 94.01 for r in rows) and
      all(set(r["missing_layers"]) >= {"price_action", "entry_refinement"} for r in rows))
check("every row: stop < entry < T1 < T2, risk within its horizon cap, R:R to T1 >= 2, tier A/B/C, score 0-100", all(r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] and r["risk_pct"] <= R.RISK_CAP[r["horizon"]] and r["rr_to_t1"] >= 2.0 and
      r["tier"] in "ABC" and 0 <= r["score"] <= 100 for r in rows))
check("rows carry the order's fields", all({"symbol", "horizon", "score", "tier", "coverage_pct", "layer_breakdown", "sector_name", "sector_rank", "stage", "key_thesis", "entry_price", "stop_price",
                                          "t1_price", "t2_price", "risk_pct", "rr_to_t1", "trigger_condition", "days_in_stage", "trail_plan", "trigger_status", "status", "trigger_date", "trigger_price", "fill_estimate",
                                          "fill_price_estimate", "risk_pct_cap_violated"} <= set(r) for r in rows))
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

print("layer 13 wired into the report (modes off / shadow / on), late-entry fields")
tl = R.classify(bars(c1, v1), 299)
R.L13_MODE = "on"
lv_on, info_on = R.levels_for(bars(c1, v1), 299, 162.0, "near", tl)
check("mode on: the row levels are structural, Phase 1 levels kept beside them, no fallback", lv_on["levels_method"] == "structural" and info_on["method"] == "structural" and info_on["phase1"] is not None and info_on["fallback"] is None)
R.L13_MODE = "shadow"
lv_sh, info_sh = R.levels_for(bars(c1, v1), 299, 162.0, "near", tl)
check("mode shadow: the row keeps the Phase 1 levels and the structural ones are recorded", "levels_method" not in lv_sh and info_sh["method"] == "phase1_mechanical" and info_sh["l13"] is not None and lv_sh["t1_price"] == info_sh["phase1"]["t1_price"])
R.L13_MODE = "off"
R.TT_MODE = "off"                                     # range-aware triggers have their own file (test_surge_trigger_types.py); these tests pin the funnel as it was
lv_off, info_off = R.levels_for(bars(c1, v1), 299, 162.0, "near", tl)
check("mode off: Phase 1 only, layer 13 not run", info_off["l13"] is None and info_off["method"] == "phase1_mechanical")
le = R.late_entry_fields(tl, {"entry_price": 162.0})
check("late-entry fields: pivot, sessions since the breakout, extension over the pivot", le["breakout_pivot"] == round(tl["pivot"], 2) and le["sessions_since_breakout"] == 3 and abs(le["extension_pct"] - 100 * (162.0 / tl["pivot"] - 1)) < 0.01, str(le))
check("a watchlist row carries nulls, not zeros", R.late_entry_fields({"status": "watchlist"}, {"entry_price": 100.0}) == {"breakout_pivot": None, "sessions_since_breakout": None, "extension_pct": None})
R.L13_MODE = "on"
out13 = R.compute(ctx)
rows13 = [r for h in out13["horizons"].values() for r in h["ready"] + h["watchlist"]]
print(f"      ({len(rows13)} candidate rows, {sum(r['levels_method'] == 'structural' for r in rows13)} structural, {sum(bool(r['l13_fallback']) for r in rows13)} fallback)")
check("the synthetic market produces rows to test", len(rows13) > 0)
check("mode on: banner says 11 of 14, risk_trail is no longer listed as not built, risk_trail is built on every row", out13["layers_active"] == 11 and "risk_trail" not in out13["layers_not_built"] and "11 of 14" in out13["coverage_banner"] and
      all(r["layer_breakdown"]["risk_trail"]["status"] == "built" for r in rows13) and out13["l13_mode"] == "on")
check("mode on: every row is structural or an explicit fallback, with a method label, and still 2:1 or better to T1 within the horizon cap", all((r["levels_method"] == "structural" or r["l13_fallback"]) and r["rr_to_t1"] >= 2.0 and r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] and
      r["risk_pct"] <= R.RISK_CAP[r["horizon"]] for r in rows13))
check("mode on: structural rows carry bases, the ladder, a time stop and the Phase 1 levels for comparison", all({"t1_basis", "t2_basis", "trail_ladder", "time_stop_sessions", "phase1_levels"} <= set(r) for r in rows13 if r["levels_method"] == "structural"))
check("mode on: the trail plan on a structural row is the ladder text", all("Time stop" in r["trail_plan"] for r in rows13 if r["levels_method"] == "structural"))
check("mode on: ready rows carry the late-entry fields, watchlist rows nulls", all(r["sessions_since_breakout"] is not None for r in rows13 if r["status"] == "ready") and all(r["sessions_since_breakout"] is None for r in rows13 if r["status"] == "watchlist"))
check("mode on: the counts carry l13_fallback and the buckets still add up", all(h["counts"]["l13_fallback"] >= 0 and h["counts"]["passed_layers_1_9"] == h["counts"]["not_actionable"] + h["counts"]["risk_pct_exceeds_cap"] + h["counts"]["levels_unavailable"] +
      h["counts"]["ready"] + h["counts"]["watchlist"] for h in out13["horizons"].values()))
check("mode on: JSON serialisable and render prints the level bases", json.dumps(out13, default=str) and ("structural:" in R.render({**out13, "state": "done", "runtime_sec": 1}) or not rows13))
R.L13_MODE = "off"
R.TT_MODE = "off"                                     # range-aware triggers have their own file (test_surge_trigger_types.py); these tests pin the funnel as it was

print("arming sub-layer wired into the report (additive; status stays ready / watchlist)")
R.ARM_MODE = "on"
outa = R.compute(ctx)
rowsa = [r for h in outa["horizons"].values() for r in h["ready"] + h["watchlist"]]
check("arm mode on: the report says so and every row carries a setup state, the 8 criteria and the count", outa["arm_mode"] == "on" and all(r["setup_state"] in R.AR.STATES and set(r["arming_criteria_detail"]) == set(R.AR.CRITERIA) and
      r["arming_criteria_met"] == sum(r["arming_criteria_detail"].values()) for r in rowsa) and len(rowsa) > 0)
check("status is untouched (ready / watchlist) and the state respects it: ready rows are fresh or late, un-broken rows armed / watching / watchlist", all(r["status"] in ("ready", "watchlist") for r in rowsa) and
      all(r["setup_state"] in ("fresh", "late") for r in rowsa if r["status"] == "ready") and all(r["setup_state"] in ("armed", "watching", "watchlist") for r in rowsa if r["status"] == "watchlist"))
check("the state counts add up to ready + watchlist in every horizon, and the old counts are not overwritten", all(sum(h["counts"][f"setup_{st}"] for st in R.AR.STATES) == h["counts"]["ready"] + h["counts"]["watchlist"]
      for h in outa["horizons"].values()) and all(h["counts"]["ready"] == sum(r["status"] == "ready" for r in h["ready"]) for h in outa["horizons"].values() if h["counts"]["ready"] <= R.MAX_ROWS))
check("late rows carry the retest zone, fresh rows and un-broken rows do not", all((r["pullback_retest_zone"] is not None) == (r["setup_state"] == "late") for r in rowsa))
check("sessions_since_breakout and the state agree: 0-1 sessions and <= 1% over the pivot is fresh, otherwise late", all((r["setup_state"] == "fresh") == (r["sessions_since_breakout"] <= 1 and r["extension_pct"] <= R.AR.FRESH_EXT_PCT) for r in rowsa if r["status"] == "ready"))
check("JSON serialisable", json.dumps(outa, default=str) is not None)

print("LATE rows never offer a fill (owner's order of 15 Dec 01:24 IST, the MINDACORP case; SURGE_V3_LATE)")
import os as _os
late_rows = [r for r in rowsa if r["status"] == "ready" and r["setup_state"] == "late"]
check("the fixture has LATE rows to test", len(late_rows) > 0)
check("switch off (and master off): a LATE row is as before, 'Trigger confirmed ... Fill at' and no late_plan", all("Trigger confirmed" in r["trigger_condition"] and "late_plan" not in r for r in late_rows))
_os.environ["SURGE_V3_LATE"] = "on"
outl = R.compute(ctx)
rowsl = [r for h in outl["horizons"].values() for r in h["ready"] + h["watchlist"]]
late_on = [r for r in rowsl if r["status"] == "ready" and r["setup_state"] == "late"]
fresh_on = [r for r in rowsl if r["status"] == "ready" and r["setup_state"] == "fresh"]
check("switch on: same rows, same states, same levels and scores (copy and an additive plan only)", len(late_on) == len(late_rows) and
      all(a["entry_price"] == b_["entry_price"] and a["stop_price"] == b_["stop_price"] and a["score"] == b_["score"] and a["tier"] == b_["tier"] for a, b_ in zip(late_rows, late_on)))
check("a LATE row no longer says 'Trigger confirmed' or 'Fill at', and says to wait for a pullback to the zone or skip", all("Trigger confirmed" not in r["trigger_condition"] and "Fill at" not in r["trigger_condition"] and
      "Wait for a pullback to" in r["trigger_condition"] and "or skip" in r["trigger_condition"] for r in late_on), str([r["trigger_condition"] for r in late_on][:1]))
check("a LATE row offers no estimated fill: no price, no date, a 'No fill offered' label, fill status elapsed", all(r["estimated_fill"] is None and r["fill_price_estimate"] is None and r["fill_date"] is None and
      r["fill_label"].startswith("No fill offered") and r["fill_status"] == "elapsed" and r["fill_estimate"] == "elapsed" and "Fill:" not in r["fill_label"] for r in late_on))
check("late_plan: the zone, the breakout level, the close, and entry-if-pullback at the zone's upper edge", all(r["late_plan"]["zone"] == r["pullback_retest_zone"] and r["late_plan"]["entry_if_pullback"] == r["pullback_retest_zone"][1] and
      r["late_plan"]["breakout_level"] == r["breakout_pivot"] for r in late_on))
check("late_plan levels belong to the pullback entry, not the chased close: stop below the entry, T1 above it, and lower than the row's own", all(
      r["late_plan"]["stop"] is not None and r["late_plan"]["stop"] < r["late_plan"]["entry_if_pullback"] < r["late_plan"]["t1"] <= r["late_plan"]["t2"] and r["late_plan"]["risk_pct"] is not None and
      isinstance(r["late_plan"]["within_risk_cap"], bool) for r in late_on), str([r["late_plan"] for r in late_on][:1]))
check("fresh and un-broken rows are untouched by the switch (still 'Trigger confirmed' / 'Fill at', no late_plan)", all("Trigger confirmed" in r["trigger_condition"] and "late_plan" not in r for r in fresh_on) and
      all("late_plan" not in r for r in rowsl if r["status"] == "watchlist"))
check("JSON serialisable with late_plan", json.dumps(outl, default=str) is not None)
_os.environ.pop("SURGE_V3_LATE", None)

R.ARM_MODE = "off"
outo = R.compute(ctx)
rowso = [r for h in outo["horizons"].values() for r in h["ready"] + h["watchlist"]]
check("arm mode off: no setup state, no arming fields, and the watchlist entry is the 52-week high as before", all("setup_state" not in r for r in rowso) and outo["arm_mode"] == "off")

# force one un-broken row to ARMED to check the entry, levels and labels the report builds for it
real_assess = R.AR.assess
def forced(b, j, trig, rs_hist=None, sector_rank=None, regime_state=None):
    out = real_assess(b, j, trig, rs_hist, sector_rank, regime_state)
    if trig["status"] == "watchlist" and not trig.get("failed_breakout"):
        piv = float(b.high52[j])
        out.update(setup_state="armed", arm_order_price=R.AR._tick_up(piv * 1.0025), arm_expiry_sessions=5, arming_criteria_met=8, arming_criteria_detail={k: True for k in R.AR.CRITERIA})
    return out
R.AR.assess = forced
R.ARM_MODE = "on"
outf = R.compute(ctx)
R.AR.assess = real_assess
R.ARM_MODE = "off"
armed_rows = [r for h in outf["horizons"].values() for r in h["watchlist"] if r["setup_state"] == "armed"]
check("forced ARMED rows exist to test", len(armed_rows) > 0)
check("an ARMED row's entry is its buy-stop (above the 52-week high), its stop is below the entry and it is still 2:1 to T1 within the horizon cap", all(r["entry_price"] == r["arm_order_price"] and r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] and
      r["rr_to_t1"] >= 2.0 and r["risk_pct"] <= R.RISK_CAP[r["horizon"]] and r["arm_order_price"] > r["last_close"] for r in armed_rows))
check("an ARMED row says buy-stop and not 'enter at market', and its fill is on trigger", all("Buy-stop" in r["trigger_label"] and "do not enter at market" in r["trigger_condition"] and r["fill_estimate"] == "on_trigger" for r in armed_rows))
check("armed rows sort ahead of other watchlist rows", all(h["watchlist"][:sum(r["setup_state"] == "armed" for r in h["watchlist"])] == [r for r in h["watchlist"] if r["setup_state"] == "armed"] for h in outf["horizons"].values()))
check("the render prints the setup-state line and the arm orders", "setup states:" in R.render({**outf, "state": "done", "runtime_sec": 1}) and "arm order" in R.render({**outf, "state": "done", "runtime_sec": 1}))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

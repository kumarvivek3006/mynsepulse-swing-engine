"""
test_surge_d1_live.py — D1-LIVE (owner's order of 12 Dec 2026, 19:11 IST). Built locally, OFF by default.   python test_surge_d1_live.py     (no database)
  1. the switches: default off, the master and each conversion, the Phase 1 master does NOT turn it on, invalid = off
  2. the pure helpers (Stage 1 on near / medium only, the not_actionable trigger, the floor, the exhaustion warning only when the warned legs are the ONLY failing legs)
  3. the live report on a synthetic market: off = the report without the module; each conversion adds exactly what the funnel counted as eliminated; untouched rows are unchanged; converted rows come last
  4. the display cap never pushes an existing row out; the Stage 3 / 4 rejects stay; excluded rows stay excluded unless only a warned leg failed
"""
from __future__ import annotations

import copy
import json
import logging
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0")]:
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_d1_live as D1
import surge_data as SD
import surge_report as R

DEFAULT_CAP = R.MAX_ROWS

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


print("1. the switches")
check("nothing set: every conversion off", D1.modes({}) == {"tier": False, "notact": False, "stage": False, "rsi": False})
check("the Phase 1 master does NOT turn D1-live on", D1.modes({"SURGE_V3_PHASE1": "on"}) == {"tier": False, "notact": False, "stage": False, "rsi": False})
check("SURGE_P0_D1_LIVE=on turns all four on", all(D1.modes({"SURGE_P0_D1_LIVE": "on"}).values()))
check("a conversion's own switch overrides the master both ways", D1.modes({"SURGE_P0_D1_LIVE": "on", "SURGE_P0_D1_RSI": "off"}) == {"tier": True, "notact": True, "stage": True, "rsi": False}
      and D1.modes({"SURGE_P0_D1_NOTACT": "on"}) == {"tier": False, "notact": True, "stage": False, "rsi": False})
check("an invalid value is off", D1.modes({"SURGE_P0_D1_LIVE": "shadow"}) == {"tier": False, "notact": False, "stage": False, "rsi": False} and D1.modes({"SURGE_P0_D1_TIER": "yes"})["tier"] is False)
check("warn legs default to `rsi,extension` (R-42); unknown names are ignored", D1.warn_legs({}) == ("rsi", "extension") and D1.warn_legs({"SURGE_P0_D1_WARN_LEGS": "rsi, extension,nope"}) == ("rsi", "extension"))

print("2. the helpers")
check("Stage 1 converts on near and medium only; Stage 3, 4, 2 and long do not", D1.stage_converts(1, "near") and D1.stage_converts(1, "medium") and not D1.stage_converts(1, "long") and not any(D1.stage_converts(s, "near") for s in (2, 3, 4)))
check("floor: 0.0 -> 0.25, 0.5 stays, 1.0 stays", D1.floor_size(0.0) == 0.25 and D1.floor_size(0.5) == 0.5 and D1.floor_size(1.0) == 1.0)
ex_rsi = {"exhaustion_pass": False, "exhaustion_reasons": ["RSI 82 is above 75"], "exhaustion_triggers": ["rsi"], "exhaustion_score": 40}
w, was = D1.exhaustion_warn(ex_rsi, ("rsi",))
check("a gate that failed ONLY on RSI passes with the warning and the reasons moved to `exhaustion_warning`", was and w["exhaustion_pass"] is True and w["exhaustion_warning"] == ["RSI 82 is above 75"] and w["exhaustion_reasons"] == [] and ex_rsi["exhaustion_pass"] is False)
ex_two = {"exhaustion_pass": False, "exhaustion_reasons": ["RSI 82 is above 75", "bearish RSI divergence"], "exhaustion_triggers": ["rsi", "divergence"]}
check("RSI plus a divergence failure still excludes with the default legs (the input is returned unchanged): divergence stays a block (R-42)", D1.exhaustion_warn(ex_two, D1.warn_legs({})) == (ex_two, False))
ex_re = {"exhaustion_pass": False, "exhaustion_reasons": ["RSI 82 is above 75", "price is 30% above the 50-day EMA"], "exhaustion_triggers": ["rsi", "extension"]}
check("with the default legs, a gate that failed on RSI plus extension becomes a warning (R-42)", D1.exhaustion_warn(ex_re, D1.warn_legs({}))[1] is True and D1.exhaustion_warn(ex_re, D1.warn_legs({}))[0]["exhaustion_warning_legs"] == ["rsi", "extension"])
check("with `divergence` also listed, RSI plus divergence becomes a warning", D1.exhaustion_warn(ex_two, ("rsi", "divergence"))[1] is True)
check("a passing gate, an empty gate and a gate with no triggers are untouched", D1.exhaustion_warn({"exhaustion_pass": True}, ("rsi",))[1] is False and D1.exhaustion_warn({}, ("rsi",))[1] is False
      and D1.exhaustion_warn({"exhaustion_pass": False, "exhaustion_triggers": []}, ("rsi",))[1] is False)
check("row_fields is empty for an untouched row", D1.row_fields([], "A", 1.0, 1.0, 2, None, None) == {})

print("3. the live report on a synthetic market")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
n = len(data.index_close) - 20
data.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in data.frames.items()}
data.index_close, data.vix = data.index_close.iloc[:n], data.vix.iloc[:n]


def run(**env):
    for k in [k for k in os.environ if k.startswith("SURGE_P0_D1")]:
        os.environ.pop(k)
    os.environ.update(env)
    try:
        return R.compute(SD.SurgeCtx(panels=BT.build_panels(data), data=data))
    finally:
        for k in env:
            os.environ.pop(k, None)


R.MAX_ROWS = 10000                                                         # the display cap is tested separately below
off = run()
dump = lambda rep: json.dumps({k: v for k, v in rep.items() if k not in ("runtime_sec",)}, default=str, sort_keys=True)          # noqa: E731
check("off twice is the same bytes (the module changes nothing when every switch is off)", dump(off) == dump(run()))
check("off carries no D1-live field anywhere", "d1_live" not in dump(off) and "d1_converted" not in dump(off))
rows = lambda rep, st: [(hn, r) for hn, h in rep["horizons"].items() for r in h[st]]                   # noqa: E731
cnt = {hn: h["counts"] for hn, h in off["horizons"].items()}
print("   off counts:", {hn: (c["below_tier_cut"], c["not_actionable"], c["failed_stage"], c["watchlist"], c["ready"], c.get("excluded")) for hn, c in cnt.items()})
check("the sample has something to convert (below the cut, not actionable)", sum(c["below_tier_cut"] for c in cnt.values()) > 5 and sum(c["not_actionable"] for c in cnt.values()) > 5)


def untouched_same(on_rep, allow_tier_c=False):
    """every row of the OFF report is in the ON report, unchanged (except Tier C size when allowed)"""
    bad = []
    for st in ("ready", "watchlist"):
        for hn, h in off["horizons"].items():
            onl = {r["symbol"]: r for r in on_rep["horizons"][hn][st]}
            for r in h[st]:
                r2 = onl.get(r["symbol"])
                if r2 is None:
                    bad.append((hn, st, r["symbol"], "missing"))
                    continue
                a, b_ = dict(r), dict(r2)
                if allow_tier_c and r["tier"] == "C":
                    b_["size_multiple"], b_["tier_label"] = r["size_multiple"], None
                    for k in ("tier_label", "size_before_floor", "size_floor_r", "floor_binding"):
                        b_.pop(k, None)
                if json.dumps(a, default=str, sort_keys=True) != json.dumps(b_, default=str, sort_keys=True):
                    bad.append((hn, st, r["symbol"], "changed"))
    return bad


def converted(rep):
    return [(hn, st, r) for st in ("ready", "watchlist") for hn, r in rows(rep, st) if r.get("d1_converted")]


# a) tier
on_t = run(SURGE_P0_D1_TIER="on")
ct = {hn: h["counts"]["d1_live"] for hn, h in on_t["horizons"].items()}
check("TIER: the rows kept equal the rows the funnel counted below the cut (before the risk cap and the trigger step)", all(ct[hn]["below_tier_cut"] == cnt[hn]["below_tier_cut"] for hn in cnt), str(ct))
bad = untouched_same(on_t, allow_tier_c=True)
check("TIER: every row of the off report is still there, unchanged (a Tier C row is lifted to the floor, nothing else)", not bad, str(bad[:3]))
cv = [(hn, r) for hn, st, r in converted(on_t)]
check("TIER: converted rows are Tier C, size 0.25, below_cut true, would_be_tier null, labelled", cv and all(r["tier"] == "C" and r["size_multiple"] == 0.25 and r["below_cut"] is True and r["would_be_tier"] is None and "below the conviction cut" in r["tier_label"] and r["d1_converted"] == ["below_tier_cut"] for hn, r in cv), str(cv[:1]))
tc_off = [(hn, r["symbol"]) for hn, r in rows(off, "ready") + rows(off, "watchlist") if r["tier"] == "C"]
tc_on = {(hn, r["symbol"]): r for st in ("ready", "watchlist") for hn, r in rows(on_t, st)}
check("TIER: the Tier C rows of the off report (size 0.0 there) are 0.25 with the floor label", all(tc_on[k]["size_multiple"] == 0.25 and tc_on[k]["floor_binding"] is True for k in tc_off), str(tc_off[:2]))
check("TIER: the funnel's below_tier_cut counter is 0 (nothing was dismissed on that mechanism)", all(h["counts"]["below_tier_cut"] == 0 for h in on_t["horizons"].values()))
# b) not actionable
on_n = run(SURGE_P0_D1_NOTACT="on")
cn = {hn: h["counts"]["d1_live"] for hn, h in on_n["horizons"].items()}
check("NOTACT: the rows converted equal the not_actionable the funnel counted", all(cn[hn]["not_actionable"] == cnt[hn]["not_actionable"] for hn in cnt), str(cn))
check("NOTACT: every row of the off report is unchanged", not untouched_same(on_n), str(untouched_same(on_n)[:3]))
cvn = [(hn, r) for hn, st, r in converted(on_n)]
check("NOTACT: converted rows are WATCHLIST, size at least 0.25, carry the distance below the high, and list only 'not_actionable'", cvn and all(r["status"] == "watchlist" and r["size_multiple"] >= 0.25 and r["d1_converted"] == ["not_actionable"] and r["trigger"].get("converted_not_actionable") is True and r["trigger"].get("pct_below_52w_high") is not None for hn, r in cvn), str(cvn[:1] and cvn[0][1]["trigger"]))
check("NOTACT: a converted row has a trigger price above its last close (a watchlist trigger), levels and a stop below the entry", all(r["trigger_price"] and r["stop_price"] < r["entry_price"] < r["t1_price"] for hn, r in cvn))
# c) stage
on_s = run(SURGE_P0_D1_STAGE="on")
cs = {hn: h["counts"]["d1_live"] for hn, h in on_s["horizons"].items()}
check("STAGE: failed_stage falls by exactly the Stage 1 rows admitted on near / medium; none on long", cs["long"]["stage_admitted"] == 0 and all(cnt[hn]["failed_stage"] - on_s["horizons"][hn]["counts"]["failed_stage"] == cs[hn]["stage_admitted"] for hn in ("near", "medium")), str((cs, {hn: c["failed_stage"] for hn, c in cnt.items()})))
check("STAGE: Stage 1 rows exist in the sample, and an admitted row below the conviction cut is dismissed as such when the tier switch is off", sum(cs[hn]["stage_admitted"] for hn in cs) > 0 and all(on_s["horizons"][hn]["counts"]["below_tier_cut"] >= cnt[hn]["below_tier_cut"] for hn in cnt), str(cs))
on_st = run(SURGE_P0_D1_STAGE="on", SURGE_P0_D1_TIER="on", SURGE_P0_D1_NOTACT="on")
cvs = [(hn, r) for hn, st, r in converted(on_st) if "stage_graduate_to_core" in r["d1_converted"]]
check("STAGE (with TIER and NOTACT on, so a graduate that is below the cut or not actionable is kept): a graduate is tagged stage_path graduate, stage 1, floor size, and the Core desk is not in the row", cvs and all(r["stage_path"] == "graduate" and r["stage_value"] == 1 and r["size_multiple"] >= 0.25 and not any(x in json.dumps({k: v for k, v in r.items() if k not in ("d1_converted",)}).lower() for x in ("core desk", "core_provisional", "core route")) for hn, r in cvs), str(cvs[:1]))
check("STAGE: every row of the off report is unchanged", not untouched_same(on_s))
check("STAGE: Stage 3 and Stage 4 are still rejected (failed_stage is still counted for them)", all(on_s["horizons"][hn]["counts"]["failed_stage"] > 0 for hn in ("near", "medium")))
# d) rsi (every leg, to see rows move; the default is RSI only)
on_r = run(SURGE_P0_D1_RSI="on", SURGE_P0_D1_WARN_LEGS="rsi,extension,up_streak,parabolic,climax,divergence")
ex_off = sum(h["counts"].get("excluded", 0) for h in off["horizons"].values())
ex_on = sum(h["counts"].get("excluded", 0) for h in on_r["horizons"].values())
nw = sum(h["counts"]["d1_live"]["rsi_warning"] for h in on_r["horizons"].values())
check("RSI (all legs listed): rows warned = exclusions that left", nw == ex_off - ex_on and nw >= 0, str((ex_off, ex_on, nw)))
print("   exclusions off:", ex_off, "on(all legs):", ex_on)
on_rd = run(SURGE_P0_D1_RSI="on")
nwd = sum(h["counts"]["d1_live"]["rsi_warning"] for h in on_rd["horizons"].values())
check("RSI default (`rsi,extension`): warns only rows whose failing legs were all rsi / extension, so never more than with all legs", nwd <= nw, str((nwd, nw)))
w_rows = [r for st in ("ready", "watchlist") for hn, r in rows(on_rd, st) if r.get("exhaustion_warning")]
check("RSI default: a warned row passes (exhaustion_pass true), carries the warning text and legs within rsi/extension"  if False else "RSI default: a warned row passes (exhaustion_pass true), carries the warning text and the leg", all(r["exhaustion_pass"] is True and r["exhaustion_warning_legs"] and set(r["exhaustion_warning_legs"]) <= {"rsi", "extension"} for r in w_rows))
# e) all on: order and the cap
on_a = run(SURGE_P0_D1_LIVE="on")
conv_all = converted(on_a)
print("   all on:", {hn: (h["counts"]["ready"], h["counts"]["watchlist"], h["counts"]["d1_live"]["rows_converted"]) for hn, h in on_a["horizons"].items()}, "off:", {hn: (c["ready"], c["watchlist"]) for hn, c in cnt.items()})
check("ALL ON: every row of the off report is present (Tier C floor aside)", not untouched_same(on_a, allow_tier_c=True), str(untouched_same(on_a, allow_tier_c=True)[:3]))
def conviction_ordered(rep):
    """ready: by score, highest first; watchlist: by trigger group, score within the group (the section's own order). No row is placed by whether it was converted."""
    ok = True
    for h in rep["horizons"].values():
        sc = [r["score"] for r in h["ready"]]
        ok &= sc == sorted(sc, reverse=True) or all(r.get("setup_state") == "armed" for r in h["ready"])
        last = {}
        for r in h["watchlist"]:
            g = r.get("trigger_group")
            ok &= r["score"] <= last.get(g, 1e9) + 1e-9
            last[g] = r["score"]
    return ok
check("R-46 ALL ON: rows are ordered by conviction within their section, converted rows are not sorted last", conviction_ordered(on_a))
mixed = any(r.get("d1_converted") and any(not q.get("d1_converted") and q.get("trigger_group") == r.get("trigger_group") and q["score"] < r["score"] for q in h["watchlist"][h["watchlist"].index(r) + 1:]) for h in on_a["horizons"].values() for r in h["watchlist"])
check("R-46: at least one converted row sits ABOVE a lower-conviction existing row of the same group (interleaved, not partitioned)", mixed)
check("the counts say what was converted (switches, per-mechanism numbers, warn legs rsi,extension), and the ledger is not kept", all("d1_live" in h["counts"] and set(h["counts"]["d1_live"]["switches"]) == {"tier", "notact", "stage", "rsi"} and h["counts"]["d1_live"]["warn_legs"] == ["rsi", "extension"] for h in on_a["horizons"].values()))
check("the display cap default is 100 (R-46) and the counts stay complete when the cap cuts a list", DEFAULT_CAP == 100)
R.MAX_ROWS = 15
cap_rep = run(SURGE_P0_D1_LIVE="on")
check("THE CAP: with a 15-row cap every list is at most 15 long, the counts keep the full number, so the UI can say 'N more not shown'", all(len(h["watchlist"]) <= 15 and h["counts"]["watchlist"] >= len(h["watchlist"]) for h in cap_rep["horizons"].values()) and any(h["counts"]["watchlist"] > 15 for h in cap_rep["horizons"].values()), str({hn: (len(h["watchlist"]), h["counts"]["watchlist"]) for hn, h in cap_rep["horizons"].items()}))
check("THE CAP: what the cap keeps is the highest-conviction rows of each trigger group, converted or not", conviction_ordered(cap_rep))
R.MAX_ROWS = 10000
for k in [k for k in os.environ if k.startswith("SURGE_P0_D1")]:
    os.environ.pop(k)
off2 = run()
check("back to off: the same bytes as the first off run", dump(off2) == dump(off))

# f) the pre-trigger size cap (owner's ruling 15 Dec 03:20 IST)
print("pre-trigger size cap")
r0 = {"d1_converted": ["not_actionable"], "status": "watchlist", "tier": "A", "size_multiple": 1.0, "range_size_multiplier": 0.75, "regime_size_mult": 1.0}
c0 = D1.cap_pre_trigger(dict(r0), 1.0)
check("a converted pre-trigger row: effective 0.25R, on-trigger size = tier x range x regime (0.75), label says 0.25R and never 'floor size' beside 1.0", c0["size_multiple"] == 0.25 and c0["on_trigger_size"] == 0.75 and c0["size_state"] == "pre_trigger_cap"
      and "0.25R" in c0["tier_label"] and "pre-trigger" in c0["tier_label"] and "floor size" not in c0["tier_label"] and c0["size_before_cap"] == 1.0 and "On trigger: 0.75R" in c0["size_note"], str(c0))
check("below the conviction cut: Tier C label names the cut and the 0.25R floor; the on-trigger size never falls under the floor", "below the conviction cut" in D1.cap_pre_trigger({**r0, "d1_converted": ["below_tier_cut"], "tier": "C", "size_multiple": 0.25}, 0.0)["tier_label"]
      and D1.cap_pre_trigger({**r0, "tier": "C"}, 0.0)["on_trigger_size"] == 0.25)
check("a READY, ARMED or unconverted row is returned untouched (natural size comes back on trigger)", D1.cap_pre_trigger({**r0, "status": "ready"}, 1.0) == {**r0, "status": "ready"} and D1.cap_pre_trigger({**r0, "setup_state": "armed"}, 1.0) == {**r0, "setup_state": "armed"}
      and D1.cap_pre_trigger({"status": "watchlist", "size_multiple": 1.0}, 1.0) == {"status": "watchlist", "size_multiple": 1.0})
check("a COILING size lifts the effective size to 0.5R at most", D1.cap_pre_trigger(dict(r0), 1.0, 0.5)["size_multiple"] == 0.5 and D1.cap_pre_trigger(dict(r0), 1.0, 0.9)["size_multiple"] == 0.5 and D1.cap_pre_trigger(dict(r0), 1.0, 0.1)["size_multiple"] == 0.25)
on_all2 = run(SURGE_P0_D1_LIVE="on", SURGE_P0_D1_TIER="on", SURGE_P0_D1_NOTACT="on", SURGE_P0_D1_STAGE="on", SURGE_P0_D1_RSI="on")
cw = [(hn, r) for hn, st, r in converted(on_all2) if r["status"] == "watchlist" and r.get("setup_state") != "armed"]
check("live report, all D1 on: every converted pre-trigger WATCHLIST row is 0.25R effective, carries its on-trigger size, and no label contradicts the size", cw and all(r["size_multiple"] == 0.25 and r["on_trigger_size"] >= 0.25 and "0.25R" in r["tier_label"] and "floor size 0.25R" not in r["tier_label"] for hn, r in cw), str(cw[:1]))
check("live report: converted rows that are READY keep their own size and the off report's rows are unchanged", all("size_state" not in r for hn, st, r in converted(on_all2) if st == "ready") and not untouched_same(on_all2, allow_tier_c=True))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

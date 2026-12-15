"""
test_surge_triage.py — the three-tier state machine (owner's design ruling of 15 Dec 2026 04:12 IST, R-75..R-78).   python test_surge_triage.py     (the DB part runs when DATABASE_URL is set)
  1. the switch
  2. the criteria: every promotion rule, far-from-trigger = Background, the 'missing' text
  3. promotion on ONE session; demotion with hysteresis (3 failing sessions, conviction below B for 3, 10+ sessions stale), cooldowns, exempt states
  4. the live report on a synthetic market: off = the report without the module; shadow changes nothing; on = Core + Background is the old WATCHLIST, READY untouched, counts, summary, groups
  5. the state table: self-creating, idempotent for a re-run of the same day, hysteresis across days
"""
from __future__ import annotations

import copy
import json
import os
import sys
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
DB = os.environ.get("DATABASE_URL")
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0") or k.startswith("SURGE_INVALID") or k.startswith("SURGE_TRIAGE")]:
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
import surge_triage as TR

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


def row(tier="B", ss="watchlist", conv=None, trig=105.0, close=100.0, **kw):
    return {"symbol": "X", "horizon": "near", "tier": tier, "setup_state": ss, "d1_converted": conv or [], "trigger_price": trig, "entry_price": trig, "last_close": close, "stage": 2, "score": 70.0, "status": "watchlist", **kw}


D0 = date(2026, 12, 10)

print("1. the switch")
check("default off; shadow and on are read; anything else is off", TR.mode({}) == "off" and TR.mode({"SURGE_TRIAGE": "shadow"}) == "shadow" and TR.mode({"SURGE_TRIAGE": "ON"}) == "on" and TR.mode({"SURGE_TRIAGE": "x"}) == "off")

print("2. the criteria")
m, miss, d = TR.criteria(row("B"), "watchlist")
check("Natural Tier B (not converted, Stage 2) is Core: label 'Natural Tier B'", m == [("natural_ab", "Natural Tier B")] and d == 5.0, str(m))
check("Natural Tier C with no technical state is Background, and says what it lacks", TR.criteria(row("C"), "watchlist")[0] == [] and any("Tier C" in x for x in TR.criteria(row("C"), "watchlist")[1]))
check("ARMED and WATCHING promote at any tier and any distance (by definition)", [k for k, _ in TR.criteria(row("C", ss="armed"), "watchlist")[0]] == ["armed"] and [k for k, _ in TR.criteria(row("C", ss="watching"), "watchlist")[0]] == ["watching"]
      and [k for k, _ in TR.criteria(row("C", ss="watching", trig=125.0), "watchlist")[0]] == ["watching"])
check("R-80: the COILING 6-of-8 criterion is REMOVED: a COILING row is Core only on its own merits, and TR no longer takes a coil switch", TR.criteria(row("C", v3_coiling=True), "watchlist")[0] == [] and TR.criteria(row("C", v3_coiling=True, trig=101.0), "watchlist")[0] == []
      and "coil_on" not in TR.criteria.__code__.co_varnames and "coil_on" not in TR.decide.__code__.co_varnames and "coil_on" not in TR.apply.__code__.co_varnames and not hasattr(TR, "COIL_NEAR_PCT"))
check("a READY or LATE row is Core by status", TR.criteria(row("C", status="ready"), "ready")[0][0] == ("ready", "READY") and TR.criteria(row("C", ss="late"), "ready")[0][0] == ("ready", "LATE"))
check("R-80: converted Tier B within 3% of the trigger is Core ('within 3%'); at 3.5% it is Background", [k for k, _ in TR.criteria(row("B", conv=["not_actionable"], trig=103.0), "watchlist")[0]] == ["converted_near"]
      and TR.criteria(row("B", conv=["not_actionable"], trig=103.0), "watchlist")[0][0][1] == "Tier B within 3% of the trigger" and TR.criteria(row("B", conv=["not_actionable"], trig=103.5), "watchlist")[0] == [] and TR.criteria(row("C", conv=["below_tier_cut"], trig=101.0), "watchlist")[0] == [])
check("R-80: at exactly 5% the row still carries the CLOSE_TO_TRIGGER badge; at 5.5% it does not; natural rows and Tier C never", TR.close_to_trigger(row("B", conv=["x"]), 3.5) and TR.close_to_trigger(row("A", conv=["x"]), 5.0) and not TR.close_to_trigger(row("B", conv=["x"]), 5.5)
      and not TR.close_to_trigger(row("B", conv=["x"]), 3.0) and not TR.close_to_trigger(row("B"), 4.0) and not TR.close_to_trigger(row("C", conv=["x"]), 4.0) and not TR.close_to_trigger(row("B", conv=["x"], far_from_trigger=True), 4.0)
      and any(x.startswith("CLOSE_TO_TRIGGER") for x in TR.criteria(row("B", conv=["x"], trig=104.0), "watchlist")[1]))
check("R-80: a natural Tier A/B row is Core to 8% and Background only beyond it (the study: beyond 8% hurts); the message says so", [k for k, _ in TR.criteria(row("B", trig=108.0), "watchlist")[0]] == ["natural_ab"] and TR.criteria(row("B", trig=108.5), "watchlist")[0] == []
      and "Background only" in TR.criteria(row("A", trig=112.0), "watchlist")[1][0] and [k for k, _ in TR.criteria(row("B", trig=None), "watchlist")[0]] == ["natural_ab"])
check("a converted row is never 'Natural'", "natural_ab" not in [k for k, _ in TR.criteria(row("A", conv=["stage_graduate_to_core"], trig=120.0), "watchlist")[0]])
check("far_from_trigger (R-77) is Background whatever else is true, ARMED and Tier A included", TR.criteria(row("A", ss="armed", far_from_trigger=True), "watchlist")[0] == [] and "far from trigger" in TR.criteria(row("A", far_from_trigger=True), "watchlist")[1][0])
check("distance: 0 when the price is at or above the trigger; None without a trigger", TR.trigger_distance_pct(row(trig=99.0)) == 0.0 and TR.trigger_distance_pct({"last_close": 10.0}) is None)

print("3. promotion and demotion")
d1 = TR.decide(row("B"), "watchlist", None, D0)
check("one passing session promotes: state core, event promote with the criteria and previous 'none'", d1["state"] == "core" and d1["event"]["kind"] == "promote" and d1["event"]["previous"] == "none" and d1["reason"] == "Natural Tier B" and d1["sessions_in_core"] == 1)


def step(prior, r, status="watchlist", day=0):
    d = TR.decide(r, status, prior, D0 + timedelta(days=day + 1))
    return d, {"state": d["state"], "reason": d.get("reason"), "fail_streak": d["fail_streak"], "below_b_streak": d["below_b_streak"], "sessions_in_core": d["sessions_in_core"], "promoted_on": d["promoted_on"],
               "dist_at_promo": d["dist_at_promo"], "block": d["block"]}


failing = row("B", conv=["not_actionable"], trig=130.0)                                 # Tier B, but 30% from its trigger: no criterion passes
_, p = step(None, row("B", conv=["not_actionable"], trig=102.0), day=0)
check("setup: a converted Tier B within 3% is Core", p["state"] == "core")
d, p = step(p, failing, day=1)
check("session 1 of failing: HELD in Core (not demoted yet), fail streak 1", d["state"] == "core" and d["held"] and d["fail_streak"] == 1 and d["event"] is None)
d, p = step(p, failing, day=2)
check("session 2 of failing: still held, streak 2", d["state"] == "core" and d["held"] and d["fail_streak"] == 2)
d, p = step(p, row("B", conv=["not_actionable"], trig=102.0), day=3)
check("a passing session in between resets the streak (hysteresis)", d["state"] == "core" and d["fail_streak"] == 0 and not d["held"] and d["event"] is None)
d, p = step(p, failing, day=4)
d, p = step(p, failing, day=5)
d, p = step(p, failing, day=6)
check("3 CONSECUTIVE failing sessions demote to Background (event demote, sessions in Core recorded), no cooldown", d["state"] == "background" and d["event"]["kind"] == "demote" and "3 consecutive" in d["event"]["why"][0]
      and d["event"]["sessions_in_core"] >= 3 and d["block"] is None, str(d["event"]))
d, p = step(p, row("B", conv=["not_actionable"], trig=102.0), day=7)
check("promotable again the next session the criteria pass (no cooldown after a plain demotion)", d["state"] == "core" and d["event"]["kind"] == "promote" and d["event"]["previous"] == "background")

# conviction below Tier B for 3 sessions: a WATCHING row stays Core on its state, then the conviction rule demotes it, with a cooldown
w = row("C", ss="watching", trig=101.0)
d, p = step(None, w, day=0)
check("a Tier C WATCHING row is promoted (the state passes)", d["state"] == "core" and d["reason"] == "WATCHING")
d, p = step(p, w, day=1)
d, p = step(p, w, day=2)
check("conviction below Tier B for 3 consecutive sessions demotes it even though WATCHING still passes", d["state"] == "background" and "conviction below Tier B" in d["event"]["why"][0] and d["block"] == {"kind": "tier"}, str(d["event"]))
d, p = step(p, w, day=3)
check("blocked: still WATCHING but Tier C, so it stays Background and says why", d["state"] == "background" and d["event"] is None and any("Tier A/B" in x for x in d["missing"]))
d, p = step(p, row("B", ss="watching", trig=101.0), day=4)
check("promotable again once it is Tier A/B", d["state"] == "core" and d["event"]["kind"] == "promote")
# stale: 10+ sessions in Core, the trigger is further away than at promotion
st_prior = {"state": "core", "reason": "Natural Tier B", "fail_streak": 0, "below_b_streak": 0, "sessions_in_core": 10, "promoted_on": D0, "dist_at_promo": 3.0, "block": None}
d = TR.decide(row("B", trig=107.0), "watchlist", st_prior, D0 + timedelta(days=15))
check("10+ sessions in Core without firing and the trigger further away (7% vs 3%): demoted with a proximity cooldown", d["state"] == "background" and "without firing" in d["event"]["why"][0] and d["block"] == {"kind": "proximity", "dist": 7.0}, str(d))
d = TR.decide(row("B", trig=102.0), "watchlist", st_prior, D0 + timedelta(days=15))
check("10+ sessions but the trigger is CLOSER than at promotion: stays in Core", d["state"] == "core" and d["event"] is None)
d = TR.decide(row("B", trig=106.0), "watchlist", {**st_prior, "sessions_in_core": 9}, D0 + timedelta(days=15))
check("9 sessions is not 10: no staleness demotion", d["state"] == "core")
bgp = {"state": "background", "block": {"kind": "proximity", "dist": 7.0}, "sessions_in_core": 0}
check("after a staleness demotion: blocked at 7% or further, promotable at 6%", TR.decide(row("B", trig=107.0), "watchlist", bgp, D0 + timedelta(days=16))["state"] == "background" and TR.decide(row("B", trig=106.0), "watchlist", bgp, D0 + timedelta(days=16))["state"] == "core")
# exempt
d = TR.decide(row("C", status="ready"), "ready", {**st_prior, "below_b_streak": 5}, D0 + timedelta(days=15))
check("READY / LATE and ARMED rows are exempt from the conviction and staleness rules", d["state"] == "core" and TR.decide(row("C", ss="armed", trig=110.0), "watchlist", {**st_prior, "below_b_streak": 5}, D0 + timedelta(days=15))["state"] == "core")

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
ENV = dict(SURGE_P0_D1_LIVE="on", SURGE_P0_D1_TIER="on", SURGE_P0_D1_NOTACT="on", SURGE_P0_D1_STAGE="on", SURGE_P0_D1_RSI="on", SURGE_INVALID_GATE="on", SURGE_INVALID_CAP="off")
base = R.compute(SD.SurgeCtx(panels=BT.build_panels(data), data=data)) if False else None


def compute(**env):
    for k in [k for k in os.environ if k.startswith("SURGE_P0_D1") or k.startswith("SURGE_INVALID")]:
        os.environ.pop(k)
    os.environ.update(ENV)
    os.environ.update(env)
    try:
        return R.compute(SD.SurgeCtx(panels=BT.build_panels(data), data=data))
    finally:
        for k in list(ENV) + list(env):
            os.environ.pop(k, None)


rep = compute()
dump = lambda r: json.dumps({k: v for k, v in r.items() if k not in ("runtime_sec",)}, default=str, sort_keys=True)      # noqa: E731
as_of = date.fromisoformat(rep["as_of"])
off = copy.deepcopy(rep)
sh = copy.deepcopy(rep)
TR.apply(None, sh, m="shadow", prior={}, persist=False)
check("shadow: the report is byte-identical (the badge is not left on any row)", dump(sh) == dump(off))
on = copy.deepcopy(rep)
sm = TR.apply(None, on, m="on", prior={}, persist=False)
on["summary"] = R.summary(on)
wl_off = {hn: [r["symbol"] for r in h["watchlist"]] for hn, h in off["horizons"].items()}
check("on: Core + Background is exactly the old WATCHLIST (nothing dropped), per horizon", all(sorted(wl_off[hn]) == sorted([r["symbol"] for r in h["watchlist"]] + [r["symbol"] for r in h["background"]]) for hn, h in on["horizons"].items()))
check("on: READY rows are untouched apart from their `triage` badge", all([{k: v for k, v in r.items() if k != "triage"} for r in h["ready"]] == off["horizons"][hn]["ready"] for hn, h in on["horizons"].items()) and all(r["triage"]["reason"] in ("READY", "LATE") for h in on["horizons"].values() for r in h["ready"]))
check("on: every Core row has a promotion reason and every Background row says what it lacks", all(r["triage"]["state"] == "core" and r["triage"]["reason"] for h in on["horizons"].values() for r in h["watchlist"])
      and all(r["triage"]["state"] == "background" and r["triage"]["missing"] is not None for h in on["horizons"].values() for r in h["background"]))
check("on: no far-from-trigger row is Core; every Core row has a technical state or Tier A/B", all(not r.get("far_from_trigger") and (r.get("setup_state") in ("armed", "watching") or r.get("tier") in ("A", "B")) for h in on["horizons"].values() for r in h["watchlist"]))
check("on: counts follow the lists, the summary is recomputed, Core is far smaller than the old WATCHLIST", all(h["counts"]["watchlist"] == len(h["watchlist"]) and h["counts"]["background"] == len(h["background"]) for h in on["horizons"].values())
      and on["summary"]["watchlist_rows"] == sum(len(h["watchlist"]) for h in on["horizons"].values()) and sum(len(h["watchlist"]) for h in on["horizons"].values()) < sum(len(v) for v in wl_off.values()),
      str({hn: (len(h["watchlist"]), len(h["background"])) for hn, h in on["horizons"].items()}))
check("on: watch_groups lists only Core symbols; the first scan logs a promotion for every Core row", all(set(s for syms in h["watch_groups"].values() for s in syms) == {r["symbol"] for r in h["watchlist"]} for h in on["horizons"].values())
      and all(len([e for e in h["triage_events"] if e["kind"] == "promote"]) >= len(h["watchlist"]) for h in on["horizons"].values()))
check("on: the report names the tiers", on["triage"]["mode"] == "on" and set(on["triage"]["tiers"]) == {"near", "medium", "long"})
check("R-80 on the report: every Background row carries `badge` (CLOSE_TO_TRIGGER or None) and only converted Tier A/B at 3-5% have it; no Core row is a converted row beyond 3%", all("badge" in r["triage"] for h in on["horizons"].values() for r in h["background"])
      and all((r["triage"]["badge"] == "CLOSE_TO_TRIGGER") == TR.close_to_trigger(r, r["triage"]["distance_to_trigger_pct"]) for h in on["horizons"].values() for r in h["background"])
      and all(not (r.get("d1_converted") and r["triage"]["reason"] and "within" in r["triage"]["reason"] and (r["triage"]["distance_to_trigger_pct"] or 0) > 3.0) for h in on["horizons"].values() for r in h["watchlist"]))
check("R-80 on the report: no natural Tier A/B Core row is more than 8% from its trigger unless it is ARMED / WATCHING", all((r["triage"]["distance_to_trigger_pct"] or 0) <= 8.0 or r.get("setup_state") in ("armed", "watching") or r.get("d1_converted") for h in on["horizons"].values() for r in h["watchlist"]))
off2 = copy.deepcopy(rep)
TR.apply(None, off2, m="off", prior={}, persist=False)
check("off: the module changes nothing", dump(off2) == dump(off))
print("   Core / Background / READY:", {hn: (len(h["watchlist"]), len(h["background"]), len(h["ready"])) for hn, h in on["horizons"].items()}, "| old WATCHLIST:", {hn: len(v) for hn, v in wl_off.items()})

# structural demotion: a Core row that left for INVALIDATED
on2 = copy.deepcopy(rep)
hn0 = "near"
gone = on2["horizons"][hn0]["watchlist"].pop(0)
on2["horizons"][hn0].setdefault("excluded", []).append({**gone, "exclusion_kind": "invalidated", "exhaustion_excluded_reason": "close under the swing low"})
TR.apply(None, on2, m="on", prior={(gone["symbol"], hn0): {"state": "core", "sessions_in_core": 4, "fail_streak": 0}}, persist=False)
ev = [e for e in on2["horizons"][hn0]["triage_events"] if e["symbol"] == gone["symbol"] and e["kind"] == "demote"]
check("a Core row that left for SKIPPED: INVALIDATED is demoted at once (event to INVALIDATED, sessions in Core)", len(ev) == 1 and ev[0]["to"] == "INVALIDATED" and ev[0]["sessions_in_core"] == 4, str(ev))

print("5. the state table")
if not DB:
    print("  (no DATABASE_URL: the table checks are skipped)")
else:
    import psycopg
    conn = psycopg.connect(DB)
    with conn.cursor() as cur:
        cur.execute("drop table if exists surge_triage")
    conn.commit()
    TR._ensured.discard(TR.TABLE)
    day1 = copy.deepcopy(rep)
    TR.apply(conn, day1, m="on")
    with conn.cursor() as cur:
        cur.execute("select count(*), count(*) filter (where state='core') from surge_triage where as_of = %s", (as_of,))
        n1, c1 = cur.fetchone()
    day1b = copy.deepcopy(rep)
    TR.apply(conn, day1b, m="on")
    with conn.cursor() as cur:
        cur.execute("select count(*) from surge_triage where as_of = %s", (as_of,))
        n1b = cur.fetchone()[0]
    check("the table creates itself; one row per surfaced (symbol, horizon); a re-run of the same day writes the same rows (no double count)", n1 == n1b and n1 == sum(len(h["ready"]) + len(h["watchlist"]) + len(h["background"]) for h in day1["horizons"].values()) and c1 > 0, f"{n1} {n1b} {c1}")
    check("a re-run of the same day gives the same Core / Background split and the same sessions in Core (the prior is an EARLIER day)", dump(day1b) == dump(day1) or all(
        [r["symbol"] for r in day1["horizons"][hn]["watchlist"]] == [r["symbol"] for r in day1b["horizons"][hn]["watchlist"]] for hn in day1["horizons"]))
    nxt = copy.deepcopy(rep)
    nxt["as_of"] = str(as_of + timedelta(days=1))
    TR.apply(conn, nxt, m="on")
    core_syms = [(r["symbol"], hn) for hn, h in nxt["horizons"].items() for r in h["watchlist"]]
    two = [r["triage"]["sessions_in_core"] for h in nxt["horizons"].values() for r in h["watchlist"] if not r["triage"].get("held")]
    check("the next day reads the prior: a row that stays in Core is on its 2nd session, and no promotion is logged for it", two and all(s == 2 for s in two) and all(not [e for e in h["triage_events"] if e["kind"] == "promote"] for h in nxt["horizons"].values()),
          str(set(two)))
    conn.close()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

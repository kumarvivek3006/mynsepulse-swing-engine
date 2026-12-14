"""
Tests for Layer 12 completion (surge_l12.py + its hooks in surge_triggers.poll and e2_live), Phase 1 item 2.   python test_surge_l12.py
Proves: the volume curve and the projected-volume rule (1.5x / 5x, unreadable = not confirmed); validity windows for every trigger type; the levels check; the verdict; the monitor under
off (byte-identical behaviour), shadow (log lines only, same rows) and on (NOT TRIGGERED on unconfirmed volume / no levels / risk cap / expired window, the next poll asks again) on both
the pivot buy-stop and the pullback reclaim paths; the Event gap check; the scan hook; and that off leaves the report hash alone. Synthetic only.
"""
from __future__ import annotations

import io
import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_V3_PHASE1", None)
os.environ.pop("SURGE_V3_L12", None)
import e2_features as F
import surge_l12 as L12
import surge_report as R
import surge_triggers as ST
import surge_v3 as V3

PASS = FAIL = 0
R.L13_MODE = "off"
R.EXH_MODE = "on"
ST.MODE = "on"
IST = timezone(timedelta(hours=5, minutes=30))
AS_OF = date(2026, 12, 4)


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def at(hhmm: str, day="2026-12-07") -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}:00+05:30")


def bars(close, spread=0.01, vol=1e6):
    n = len(close)
    c = np.asarray(close, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2024-01-01", periods=n), "open": c * 0.998, "high": c * (1 + spread), "low": c * (1 - spread), "close": c, "volume": np.full(n, vol)})
    return F.Bars("TEST", df)


base = np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(20)) * 2])
B_OK = (bars(base), 299)                                                                      # a 52-session grind into the level: OLD for every window
B_YOUNG = (bars(np.concatenate([np.linspace(100, 140, 294), 150 + np.sin(np.arange(6)) * 1.5])), 299)   # at the level for 6 sessions: inside every window
B_WIDE = (bars(np.concatenate([np.linspace(100, 150, 295), [150, 120, 100, 160, 150]]), spread=0.06), 299)


def row(sym, hz="near", trig=152.0, ss="watchlist", **kw):
    return {"symbol": sym, "horizon": hz, "status": "watchlist", "setup_state": ss, "trigger_price": trig, "entry_price": trig, "score": 80.0, "tier": "A", "exhaustion_pass": True,
            "trigger": {"status": "watchlist", "near_high": True, "rs_6m_high": False, "pct_below_52w_high": 1.0, "failed_breakout": False}, "trigger_status": "pending", **kw}


def prow(sym, hz="near", pivot=152.0, ema=148.0, reclaim=149.0, last_close=151.0):
    return {**row(sym, hz=hz, trig=pivot, ss="watching"), "trigger_type": "pullback_20ema", "alt_trigger_price": reclaim, "pullback_zone": {"ema20": ema, "reclaim": reclaim}, "last_close": last_close}


def report(watch):
    c = {"ready": 0, "watchlist": len(watch), "not_actionable": 5, "skipped_exhausted": 0, "setup_fresh": 0, "setup_late": 0, "setup_armed": 0, "setup_watching": 0, "setup_watchlist": len(watch)}
    z = {"span": "x", "counts": c, "ready": [], "watchlist": [], "skipped_exhausted": [], "coverage_pct_range": None}
    return {"as_of": str(AS_OF), "state": "done", "horizons": {"near": {**z, "watchlist": list(watch)}, "medium": dict(z), "long": dict(z)}}


class FakeStore:
    def __init__(self):
        self.rows, self.tracked = {}, []

    def states(self, report_date):
        return {(s, h): r for (s, h, d), r in self.rows.items() if d == report_date}

    def insert_fire(self, rec):
        k = (rec["symbol"], rec["horizon"], rec["report_date"])
        old = self.rows.get(k)
        if old is not None and old.get("trigger_fired_at") is not None:
            return False
        self.rows[k] = {**rec, "pullback_touched_at": (old or {}).get("pullback_touched_at") or rec.get("pullback_touched_at")}
        return True

    def touch(self, symbol, report_date, horizon, eod_state, ltp, now, method=None):
        self.rows.setdefault((symbol, horizon, report_date), {"symbol": symbol, "report_date": report_date, "horizon": horizon, "state": "WATCHING", "eod_state": eod_state, "trigger_fired_at": None,
                                                              "pullback_touched_at": now, "touch_method": method, "trigger_price": None, "levels": None, "reverted": False})

    dlows: dict = {}
    ltps: dict = {}

    def daily_lows(self, symbols, as_of):
        return {}

    def read_ltps(self):
        return self.ltps

    def write_ltps(self, blob):
        self.ltps = blob

    def track(self, symbol, report_date, horizon, ltp, reverted, now):
        self.rows[(symbol, horizon, report_date)]["last_ltp"] = ltp


def quotes(**px):
    def one(s, v):
        q = {"instrument_token": f"K{s}", "last_price": (v[0] if isinstance(v, tuple) else v), "volume": (v[1] if isinstance(v, tuple) else None)}
        if isinstance(v, tuple) and len(v) > 2 and v[2] is not None:
            q["ohlc"] = {"open": 150.0, "high": 155.0, "low": v[2], "close": 149.0}
        return q
    return {f"NSE_EQ:{s}": one(s, v) for s, v in px.items()}


def run_poll(rep, store, q, now, bars_for=lambda s: B_YOUNG):
    out = ST.poll(rep, store, [(i["symbol"], f"K{i['symbol']}") for i in ST.monitored(rep)], lambda ks: q, now, bars_for)
    return out


class Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


def set_mode(m):
    os.environ.pop("SURGE_V3_PHASE1", None)
    if m is None:
        os.environ.pop("SURGE_V3_L12", None)
    else:
        os.environ["SURGE_V3_L12"] = m


cap = Cap()
logging.getLogger("surge.v3").addHandler(cap)
logging.getLogger("surge.v3").setLevel(logging.INFO)

print("the intraday volume curve")
fr = [L12.day_fraction(at(t)) for t in ("09:00", "09:15", "09:30", "10:15", "11:15", "12:15", "13:15", "14:15", "15:00", "15:30", "16:00")]
check("zero before the open, one from the close, strictly increasing between", fr[0] == 0.0 and fr[1] == 0.0 and fr[-1] == 1.0 and fr[-2] == 1.0 and all(a < b for a, b in zip(fr[1:-2], fr[2:-1])), str(fr))
check("a U-shape: the first 15 minutes carry more than a midday hour and the last half hour more than a midday half hour",
      (L12.day_fraction(at("09:30")) - L12.day_fraction(at("09:15"))) > (L12.day_fraction(at("12:45")) - L12.day_fraction(at("12:30"))) * 2 and
      (L12.day_fraction(at("15:30")) - L12.day_fraction(at("15:00"))) > (L12.day_fraction(at("12:45")) - L12.day_fraction(at("12:15"))))
check("the curve is hand-set and says so (PROFILE ends at 375 minutes = 1.0)", L12.PROFILE[-1] == (375, 1.0) and len(L12.U_CURVE) == 26 and L12.SESSION_MIN == 375)

print("volume check: 1.5x for a breakout / pullback, 5x for an Event gap, projected to the poll time")
b, j = B_OK
check("avg20 of 1e6-share sessions is 1e6", L12.avg20(b, j) == 1e6 and L12.avg20(b, 5) is None)
v = L12.volume_check("breakout", 7e5, b, j, at("11:15"))                           # f(11:15) = 0.40 -> projected 7e5 / (1e6 x 0.40) = 1.75
check("11:15 with 7e5 traded: projected 1.75x >= 1.5 -> confirmed", v["confirmed"] and abs(v["ratio_projected"] - 1.75) < 1e-3 and v["ratio_raw"] == 0.7, str(v))
L12.VALIDITY_PAUSE_ON_VOLUME = False                                                  # the 12 Dec semantics (retry until the close); the 14 Dec deadline is tested in test_surge_volume_pace.py
v = L12.volume_check("breakout", 4e5, b, j, at("11:15"))
L12.VALIDITY_PAUSE_ON_VOLUME = True
check("the same time with 4e5: projected 1.0x -> NOT confirmed, volume_below_1.5x", not v["confirmed"] and v["reason"] == "volume_below_1.5x" and abs(v["ratio_projected"] - 1.0) < 1e-3, str(v))
check("the raw partial-day ratio would have failed the confirmed case (why a projection is needed)", L12.volume_check("breakout", 7e5, b, j, at("11:15"))["ratio_raw"] < 1.5)
v = L12.volume_check("breakout", 9e5, b, j, at("09:20"))
check("before the volume is readable (f < 0.10) the trigger waits: too_early_for_volume_read, not confirmed", not v["confirmed"] and v["reason"] == "too_early_for_volume_read", str(v))
check("no quote volume -> volume_unavailable, not confirmed", L12.volume_check("pullback", None, b, j, at("11:15"))["reason"] == "volume_unavailable")
check("fewer than 20 sessions of history -> volume_unavailable", L12.volume_check("pullback", 5e5, b, 10, at("11:15"))["reason"] == "volume_unavailable")
v = L12.volume_check("event_gap", 1.0e6, b, j, at("10:15"))                          # f(10:15) = 0.24 -> 4.17x
check("Event gap needs 5x: 4.2x projected fails", not v["confirmed"] and v["threshold"] == 5.0 and v["reason"] == "volume_below_5x", str(v))
check("Event gap 5x: 2e6 at 10:15 (8.3x) confirms", L12.volume_check("event_gap", 2e6, b, j, at("10:15"))["confirmed"])
check("at the close the projected ratio equals the raw ratio", L12.volume_check("breakout", 1.6e6, b, j, at("15:30"))["ratio_projected"] == 1.6)
vb = bars(base, vol=1e6)
vb.v = vb.v.copy()
vb.v[j] = 2.0e6
check("end-of-day confirmation reads the completed bar against its prior 20 sessions (2.0x)", L12.eod_volume_confirmed("breakout", vb, j) is True and L12.eod_volume_confirmed("event_gap", vb, j) is False and L12.eod_volume_confirmed("breakout", vb, 3) is None)

print("validity windows for every trigger type")
tp = 152.0
check("setup age counts consecutive closes under the trigger and within 5% of it; today's close outside the band gives 0; the grind in B_OK is 52 sessions old",
      L12.setup_age(b, j, 152.0) == 52 and L12.setup_age(b, j, 100.0) == 0 and L12.setup_age(b, j, 400.0) == 0 and L12.setup_age(*B_YOUNG, 152.0) == 6, str((L12.setup_age(b, j, 152.0), L12.setup_age(*B_YOUNG, 152.0))))
w = {t: L12.window_for(t) for t in ("armed_buystop", "break_base_high", "reclaim_200ma", "pullback_20ema", "legacy_52w_breakout")}
check("every trigger type has a window (armed 5 is the existing one; the others are hand-set)", w == {"armed_buystop": 5, "break_base_high": 10, "reclaim_200ma": 10, "pullback_20ema": 8, "legacy_52w_breakout": 8} and L12.window_for(None) == 8 and L12.window_for("x", "armed_buystop") == 5, str(w))
flat = bars(np.concatenate([np.linspace(100, 140, 270), np.full(30, 149.0)]))
it = {"trigger_price": 152.0, "kind": "breakout", "row": {"trigger_type": "break_base_high"}, "symbol": "X", "horizon": "near"}
vv = L12.validity(it, flat, 299, AS_OF, date(2026, 12, 7))
check("a base 30 sessions old is EXPIRED for a 10-session window, structure still valid", vv["structure_valid"] and not vv["valid"] and vv["age"] == 31 and vv["window"] == 10, str(vv))
young = bars(np.concatenate([np.linspace(100, 140, 292), np.full(8, 150.0)]))
vv = L12.validity(it, young, 299, AS_OF, date(2026, 12, 7))
check("a setup 8 sessions old + 1 elapsed = 9 <= 10 is valid", vv["valid"] and vv["age"] == 9, str(vv))
vv = L12.validity({**it, "row": {"trigger_type": "pullback_20ema"}}, young, 299, AS_OF, date(2026, 12, 7))
check("the same age is expired for the 8-session pullback window", not vv["valid"] and vv["window"] == 8)
vv = L12.validity({**it, "kind": "armed_buystop", "row": {}}, young, 299, AS_OF, date(2026, 12, 7))
check("an armed row uses its own 5-session window", vv["window"] == 5 and not vv["valid"])
vv = L12.validity({**it, "trigger_price": 200.0}, young, 299, AS_OF, date(2026, 12, 7))
check("a close more than 15% under the trigger is a collapsed structure (structure_valid False)", not vv["structure_valid"] and not vv["valid"])
check("sessions elapsed since the report are weekdays (Fri -> Mon = 1; Mon -> Fri = 4)", L12.sessions_since(date(2026, 12, 4), date(2026, 12, 7)) == 1 and L12.sessions_since(date(2026, 12, 7), date(2026, 12, 11)) == 4)

print("levels check")
check("valid levels pass", L12.levels_check(100, 95, 110, 120) == (True, None) and L12.levels_check(100, 95, 110) == (True, None))
check("missing, non-finite or non-positive levels: no_levels", all(L12.levels_check(*a) == (False, "no_levels") for a in [(None, 95, 110), (100, None, 110), (100, 95, None), (100, float("nan"), 110), (100, 0, 110), (100, 95, float("inf"))]))
check("out of order: stop >= entry, entry >= T1, T2 <= T1", all(L12.levels_check(*a) == (False, "levels_out_of_order") for a in [(100, 101, 110), (100, 95, 100), (100, 95, 110, 105), (100, 95, 110, 110)]))

print("the verdict on a fire")
item = {"symbol": "AAA", "horizon": "near", "kind": "breakout", "trigger_price": 152.0, "row": {"trigger_type": "break_base_high"}}
good = {"lv": {"stop_price": 147.0, "t1_price": 163.0, "t2_price": 168.0}}
dec = {"leg": "pivot_break", "entry": 153.05}
ok = L12.fire_verdict(item, dec, good, None, *B_YOUNG, 7e5, at("11:15"), AS_OF, date(2026, 12, 7))
check("levels fine, volume 1.75x projected, setup in its window: TRIGGERED", ok["triggered"] and ok["reasons"] == [] and ok["kind"] == "breakout", str(ok))
L12.VALIDITY_PAUSE_ON_VOLUME = False
nv = L12.fire_verdict(item, dec, good, None, *B_YOUNG, 2e5, at("11:15"), AS_OF, date(2026, 12, 7))
L12.VALIDITY_PAUSE_ON_VOLUME = True
check("volume below 1.5x: not triggered, reason volume_below_1.5x", not nv["triggered"] and nv["reasons"] == ["volume_below_1.5x"], str(nv["reasons"]))
nl = L12.fire_verdict(item, dec, None, "no_levels_at_new_entry", *B_YOUNG, 6e5, at("11:15"), AS_OF, date(2026, 12, 7))
check("no levels at the new entry: not triggered, reason no_levels", not nl["triggered"] and nl["reasons"] == ["no_levels"])
rc = L12.fire_verdict(item, dec, good, "risk 9% exceeds the near cap of 6% at the new entry", *B_YOUNG, 6e5, at("11:15"), AS_OF, date(2026, 12, 7))
check("risk over the cap: not triggered, reason risk_cap", not rc["triggered"] and rc["reasons"] == ["risk_cap"])
oo = L12.fire_verdict(item, dec, {"lv": {"stop_price": 160.0, "t1_price": 163.0, "t2_price": 168.0}}, None, *B_YOUNG, 6e5, at("11:15"), AS_OF, date(2026, 12, 7))
check("a stop above the entry: levels_out_of_order", oo["reasons"] == ["levels_out_of_order"])
ex = L12.fire_verdict({**item, "row": {"trigger_type": "pullback_20ema"}}, {"leg": "pullback_reclaim", "entry": 149.65}, good, None, young, 299, 9e5, at("12:15"), AS_OF, date(2026, 12, 7))
check("an expired setup: not triggered, reason setup_expired, and the pullback leg uses the pullback volume rule", not ex["triggered"] and ex["reasons"] == ["setup_expired"] and ex["kind"] == "pullback", str(ex["reasons"]))
many = L12.fire_verdict(item, dec, None, "x", None, None, None, at("09:20"), AS_OF, date(2026, 12, 7))
check("with no bars at all every reason is reported, nothing raises", not many["triggered"] and "no_levels" in many["reasons"] and "volume_unavailable" in many["reasons"] and "structure_invalid" in many["reasons"], str(many["reasons"]))

print("the monitor: off / shadow / on, pivot buy-stop path")
rep = report([row("AAA", trigger_type="break_base_high")])
set_mode(None)
st_off = FakeStore()
cap.lines.clear()
o_off = run_poll(rep, st_off, quotes(AAA=153.07), at("10:00"))
k = ("AAA", "near", AS_OF)
check("OFF: the live behaviour stands (no volume, still recorded and promoted), no Layer 12 line, no extra summary key", len(o_off["fired"]) == 1 and st_off.rows[k]["stop_price"] is not None and not [x for x in cap.lines if "L12" in x] and "l12_blocked" not in o_off)
set_mode("shadow")
st_sh = FakeStore()
cap.lines.clear()
o_sh = run_poll(rep, st_sh, quotes(AAA=153.07), at("10:00"))
l12 = [x for x in cap.lines if x.startswith("SURGE|V3|L12|")]
strip = lambda r: {a: b_ for a, b_ in r.items()}
check("SHADOW: the stored row, the summary and the fired list are identical to off", st_sh.rows[k] == st_off.rows[k] and o_sh["fired"] == o_off["fired"] and "l12_blocked" not in o_sh, str(o_sh["fired"]))
check("SHADOW: one log line says what Layer 12 WOULD have done (volume_unavailable) and that live promoted the row", len(l12) == 1 and '"volume_unavailable"' in l12[0] and '"live_outcome":"promoted"' in l12[0] and '"triggered":false' in l12[0], str(l12))
set_mode("on")
st_on = FakeStore()
cap.lines.clear()
o_on = run_poll(rep, st_on, quotes(AAA=153.07), at("10:00"))
check("ON: no quote volume -> NOT TRIGGERED: nothing written, listed as blocked with its reason", st_on.rows == {} and o_on["fired"] == [] and o_on["l12_blocked"] == [{"symbol": "AAA", "horizon": "near", "leg": "pivot_break", "reasons": ["volume_unavailable"]}] and any("NOT TRIGGERED" in p for p in o_on["problems"]), str(o_on))
o_on = run_poll(rep, st_on, quotes(AAA=(153.07, 1e5)), at("10:15"))
check("ON: volume traded so far below the projected 1.5x -> still NOT TRIGGERED", st_on.rows == {} and o_on["l12_blocked"][0]["reasons"] == ["volume_below_1.5x"], str(o_on["l12_blocked"]))
o_on = run_poll(rep, st_on, quotes(AAA=(153.07, 9e5)), at("10:30"))
s = st_on.rows.get(k, {})
check("ON: the next poll asks again; with the volume there it TRIGGERS (a blocked trigger is not sticky) and the row has its levels", len(o_on["fired"]) == 1 and s.get("stop_price") is not None and s["stop_price"] < s["entry_price"] < s["t1_price"] and o_on["l12_blocked"] == [], str(o_on))
o_on = run_poll(rep, st_on, quotes(AAA=(160.0, 9e5)), at("10:45"))
check("ON: a fired row is tracked as before (the gate sits before the fire only)", o_on["fired"] == [] and o_on["tracked"] == 1 and st_on.rows[k]["entry_price"] == s["entry_price"])
st_on = FakeStore()
o_on = run_poll(rep, st_on, quotes(AAA=(153.07, 9e5)), at("10:00"), bars_for=lambda sym: (None, "db down"))
st_off = FakeStore()
set_mode("off")
o_off2 = run_poll(rep, st_off, quotes(AAA=(153.07, 9e5)), at("10:00"), bars_for=lambda sym: (None, "db down"))
check("LIVE (off) with no bars writes a READY row with NULL stop / T1 / T2: the defect being fixed", len(o_off2["fired"]) == 1 and st_off.rows[k]["stop_price"] is None and st_off.rows[k]["t1_price"] is None and st_off.rows[k]["state"] == "READY")
check("ON: the same fire is NOT TRIGGERED (no_levels): no row at all", st_on.rows == {} and "no_levels" in o_on["l12_blocked"][0]["reasons"], str(o_on["l12_blocked"]))
set_mode("on")
st_on = FakeStore()
o_on = run_poll(rep, st_on, quotes(AAA=(153.07, 9e5)), at("10:00"), bars_for=lambda sym: B_WIDE)
check("ON: risk over the cap at the new entry is NOT TRIGGERED too (live records it flagged and unpromoted)", st_on.rows == {} and "risk_cap" in o_on["l12_blocked"][0]["reasons"], str(o_on["l12_blocked"]))
set_mode("off")
st_off = FakeStore()
run_poll(rep, st_off, quotes(AAA=(153.07, 9e5)), at("10:00"), bars_for=lambda sym: B_WIDE)
check("LIVE (off) records that row with risk_cap_violated = True", st_off.rows[k]["risk_cap_violated"] is True)

print("the monitor: pullback reclaim path")
prep = report([prow("PBK")])
set_mode("on")
st = FakeStore()
run_poll(prep, st, quotes(PBK=(148.4, 1e6, 147.6)), at("09:45"))
o = run_poll(prep, st, quotes(PBK=(149.65, 8e4)), at("10:15"))
pk = ("PBK", "near", AS_OF)
check("ON: a pullback reclaim on thin volume is NOT TRIGGERED (the touch row stays, no fire)", st.rows[pk]["trigger_fired_at"] is None and o["l12_blocked"][0]["leg"] == "pullback_reclaim" and "volume_below_1.5x" in o["l12_blocked"][0]["reasons"], str(o["l12_blocked"]))
o = run_poll(prep, st, quotes(PBK=(149.7, 9e5)), at("10:30"))
check("ON: the reclaim on volume triggers, with levels, from the persisted touch", st.rows[pk]["trigger_fired_at"] == at("10:30") and st.rows[pk]["stop_price"] < st.rows[pk]["entry_price"] < st.rows[pk]["t1_price"] and st.rows[pk]["pullback_touched_at"] == at("09:45"), str(st.rows[pk]))
set_mode("shadow")
st = FakeStore()
run_poll(prep, st, quotes(PBK=(148.4, 1e6, 147.6)), at("09:45"))
cap.lines.clear()
run_poll(prep, st, quotes(PBK=(149.65, 8e4)), at("10:15"))
check("SHADOW: the thin-volume reclaim still fires as it does live, and one line records that Layer 12 would have blocked it", st.rows[pk]["trigger_fired_at"] == at("10:15") and any('"leg":"pullback_reclaim"' in x and "volume_below_1.5x" in x for x in cap.lines), str(cap.lines))
set_mode("on")
exp = report([{**prow("OLD"), "trigger_type": "pullback_20ema"}])
st = FakeStore()
o = run_poll(exp, st, quotes(OLD=(153.0, 9e5)), at("10:30"), bars_for=lambda s: (young, 299))
check("ON: an expired setup (older than its window) does not fire", st.rows == {} and "setup_expired" in o["l12_blocked"][0]["reasons"], str(o["l12_blocked"]))

print("master switch: Layer 12 follows SURGE_V3_PHASE1 unless its own switch is set")
os.environ.pop("SURGE_V3_L12", None)
os.environ["SURGE_V3_PHASE1"] = "shadow"
check("master shadow -> L12 shadow; master on -> L12 on; master off -> off", V3.resolve("l12") == "shadow" and V3.resolve("l12", {"SURGE_V3_PHASE1": "on"}) == "on" and V3.resolve("l12", {"SURGE_V3_PHASE1": "off"}) == "off")
check("its own switch overrides the master", V3.resolve("l12", {"SURGE_V3_PHASE1": "on", "SURGE_V3_L12": "off"}) == "off" and V3.resolve("l12", {"SURGE_V3_PHASE1": "off", "SURGE_V3_L12": "shadow"}) == "shadow")
os.environ.pop("SURGE_V3_PHASE1", None)

print("the Event gap path")
def pick(det="episodic_pivot", entry=100.0, stop=95.0, t1=110.0, t2=120.0, **meta):
    return {"symbol": "EVT", "detector": det, "plan": {"entry_ref": entry, "stop": stop, "t1": t1, "t2": t2}, "meta": meta, "shadow": False}
n = 300
c = np.concatenate([np.full(298, 100.0), [100.0, 108.0]])
eb = bars(c, vol=1e6)
eb.v = eb.v.copy(); eb.gap_pct = eb.gap_pct.copy()
eb.v[299] = 6e6
eb.gap_pct[299] = 8.0
eb.relvol20 = eb.v / np.concatenate([[np.nan], pd.Series(eb.v).rolling(20).mean().shift(1).to_numpy()[1:]])
r = L12.event_pick_check(pick(relvol=6.0, gap_pct=8.0), eb)
check("episodic_pivot with 6x volume and ordered levels: ok", r["ok"] and r["volume"]["relvol20"] >= 5.0 and r["volume"]["gap_index"] == 299, str(r))
eb2 = bars(c, vol=1e6)
eb2.v = eb2.v.copy()
eb2.v[299] = 3e6
eb2.relvol20 = eb2.v / np.concatenate([[np.nan], pd.Series(eb2.v).rolling(20).mean().shift(1).to_numpy()[1:]])
r = L12.event_pick_check(pick(relvol=3.0), eb2)
check("a gap on 3x volume is not an Event gap: volume_below_5x", not r["ok"] and r["reasons"] == ["volume_below_5x"], str(r))
r = L12.event_pick_check(pick(det="gap_and_go", days_held=2, gap_pct=3.5), eb)
check("gap_and_go looks back days_held + 1 sessions for the gap day (here 296, a 1x day): not ok", not r["ok"] and r["volume"]["gap_index"] == 296 and r["volume"]["reason"] == "volume_below_5x", str(r["volume"]))
eb3 = bars(c, vol=1e6)
eb3.v = eb3.v.copy()
eb3.v[296] = 7e6
eb3.relvol20 = eb3.v / np.concatenate([[np.nan], pd.Series(eb3.v).rolling(20).mean().shift(1).to_numpy()[1:]])
check("gap_and_go whose gap day had 7x volume: ok", L12.event_pick_check(pick(det="gap_and_go", days_held=2), eb3)["ok"])
check("no bars supplied: volume_unavailable, not ok", L12.event_pick_check(pick(relvol=6.0))["reasons"] == ["volume_unavailable"])
bad = L12.event_pick_check(pick(stop=105.0), eb)
check("levels out of order (stop above entry) on the Event path: not ok, levels_out_of_order", not bad["ok"] and bad["reasons"] == ["levels_out_of_order"])
check("missing T1: no_levels", L12.event_pick_check(pick(t1=None), eb)["reasons"] == ["no_levels"])

print("the e2_live hook")
import e2_live as EL
set_mode(None)
check("OFF: nothing runs and nothing is returned", EL._l12_event([pick()], {"EVT": eb}, "2026-12-07") is None)
set_mode("shadow")
cap.lines.clear()
res = EL._l12_event([pick(), pick(stop=105.0), {**pick(), "detector": "momentum_burst"}], {"EVT": eb}, "2026-12-07")
check("SHADOW: every Event pick is checked and logged, none is blocked (returns None), other detectors are not touched", res is None and len([x for x in cap.lines if '"path":"event_gap"' in x]) == 2 and any("levels_out_of_order" in x for x in cap.lines), str(cap.lines))
set_mode("on")
p1, p2, p3 = pick(), pick(stop=105.0), {**pick(), "detector": "momentum_burst", "plan": {}}
res = EL._l12_event([p1, p2, p3], {"EVT": eb}, "2026-12-07")
check("ON: the failing Event pick is returned as blocked, the good one and the non-Event detector are not", res["blocked_rows"] == [p2] and res["blocked_reasons"] == [["levels_out_of_order"]])
check("a shadowed Event detector is never checked", EL._l12_event([{**p2, "shadow": True}], {"EVT": eb}, "x")["blocked_rows"] == [])
set_mode(None)

print("the report is untouched")
import subprocess
h = subprocess.run([sys.executable, "/tmp/hash_report.py", os.path.dirname(os.path.abspath(__file__))], capture_output=True, text=True, env={**os.environ, "SURGE_V3_L12": "shadow"}).stdout
check("the synthetic report hash is fa3684fb...ab703 with Layer 12 in shadow", "fa3684fb62252200c52b1b8aa0e891780fc97276cff221c8980244cfc86ab703" in h, h)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

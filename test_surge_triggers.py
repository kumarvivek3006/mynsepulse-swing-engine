"""
Tests for the Surge intraday trigger monitor (surge_triggers.py), 7 Dec. Synthetic only (no database, no broker).   python test_surge_triggers.py
"""
from __future__ import annotations

import copy
import os
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_report as R
import surge_triggers as ST

PASS = FAIL = 0
R.L13_MODE = "off"                    # Phase 1 levels: 2R / 3R by construction, so the arithmetic below is exact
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
B_OK = (bars(base), 299)
B_WIDE = (bars(np.concatenate([np.linspace(100, 150, 295), [150, 120, 100, 160, 150]]), spread=0.06), 299)


def row(sym, hz="near", trig=152.0, ss="watchlist", score=80.0, exh=True):
    return {"symbol": sym, "horizon": hz, "status": "watchlist", "setup_state": ss, "trigger_price": trig, "entry_price": trig, "score": score, "tier": "A", "exhaustion_pass": exh,
            "trigger": {"status": "watchlist", "near_high": True, "rs_6m_high": False, "pct_below_52w_high": 1.0, "failed_breakout": False}, "trigger_status": "pending"}


def report(near_watch, near_ready=(), long_watch=()):
    def hz(watch, ready=()):
        c = {"ready": len(ready), "watchlist": len(watch), "not_actionable": 5, "skipped_exhausted": 0, **{f"setup_{s}": sum(1 for r in watch if r.get("setup_state") == s) for s in ("armed", "watching", "watchlist")},
             "setup_fresh": 0, "setup_late": 0}
        return {"span": "x", "counts": c, "ready": list(ready), "watchlist": list(watch), "skipped_exhausted": [], "coverage_pct_range": None}
    return {"as_of": str(AS_OF), "state": "done", "horizons": {"near": hz(near_watch, near_ready), "medium": hz([]), "long": hz(long_watch)}}


class FakeStore:
    """The surge_state / heartbeat surface of PgStore, in memory. Survives a 'restart' because the test keeps the object."""

    def __init__(self):
        self.rows, self.tracked = {}, []

    def states(self, report_date):
        return {(s, h): r for (s, h, d), r in self.rows.items() if d == report_date}

    def insert_fire(self, rec):
        k = (rec["symbol"], rec["horizon"], rec["report_date"])
        old = self.rows.get(k)
        if old is not None and old.get("trigger_fired_at") is not None:                 # a fired row is never overwritten; a touch-only row is upgraded
            return False
        self.rows[k] = {**rec, "pullback_touched_at": (old or {}).get("pullback_touched_at") or rec.get("pullback_touched_at")}
        return True

    def touch(self, symbol, report_date, horizon, eod_state, ltp, now, method=None):
        k = (symbol, horizon, report_date)
        if k not in self.rows:
            self.rows[k] = {"symbol": symbol, "report_date": report_date, "horizon": horizon, "state": "WATCHING", "eod_state": eod_state, "trigger_fired_at": None, "pullback_touched_at": now,
                            "touch_method": method, "trigger_price": None, "levels": None, "reverted": False}
        elif self.rows[k].get("pullback_touched_at") is None:
            self.rows[k]["pullback_touched_at"] = now
            self.rows[k]["touch_method"] = method
        self.touched = getattr(self, "touched", 0) + 1

    dlows: dict = {}
    ltps: dict = {}

    def daily_lows(self, symbols, as_of):
        return {s_: v for s_, v in self.dlows.items() if s_ in symbols}

    def read_ltps(self):
        return self.ltps

    def write_ltps(self, blob):
        self.ltps = blob

    def track(self, symbol, report_date, horizon, ltp, reverted, now):
        r = self.rows[(symbol, horizon, report_date)]
        r["last_ltp"] = ltp
        if reverted is not None:
            r["reverted"] = reverted
        self.tracked.append((symbol, ltp))


def quotes(**px):
    """value: ltp | (ltp, volume) | (ltp, volume, day_low)"""
    def one(s, v):
        q = {"instrument_token": f"K{s}", "last_price": (v[0] if isinstance(v, tuple) else v), "volume": (v[1] if isinstance(v, tuple) else None)}
        if isinstance(v, tuple) and len(v) > 2 and v[2] is not None:
            q["ohlc"] = {"open": 150.0, "high": 155.0, "low": v[2], "close": 149.0}
        return q
    return {f"NSE_EQ:{s}": one(s, v) for s, v in px.items()}


def keys(*syms):
    return [(s, f"K{s}") for s in syms]


def run_poll(rep, store, q, now, bars_for=lambda s: B_OK):
    calls = []

    def fetch(ks):
        calls.append(list(ks))
        return q
    out = ST.poll(rep, store, keys(*{i["symbol"] for i in ST.monitored(rep)}), fetch, now, bars_for)
    out["_calls"] = calls
    return out


print("the session window and the late / open flags")
check("09:15 and 15:30 are inside, 09:14 and 15:31 are not", ST.in_window(at("09:15")) and ST.in_window(at("15:30")) and not ST.in_window(at("09:14")) and not ST.in_window(at("15:31")))
check("a Saturday is outside", not ST.in_window(at("10:00", "2026-12-05")))
check("a poll at 15:15 or 15:30 is late; 15:00 and 14:45 are not", ST.is_late(at("15:15")) and ST.is_late(at("15:30")) and not ST.is_late(at("15:00")) and not ST.is_late(at("14:45")))
check("the 09:15 and 09:20 polls are the open; 09:30 is not", ST.is_open_poll(at("09:15")) and ST.is_open_poll(at("09:20")) and not ST.is_open_poll(at("09:30")))

print("which report can be monitored")
check("Friday's report is usable on Monday", ST.usable_report(report([row("A")]), at("10:00"))[0] == AS_OF)
check("a report whose as_of is today already holds today's close: nothing to monitor", ST.usable_report(report([row("A")]), at("10:00", "2026-12-04"))[1] == "report_is_current_day")
check("a report more than 7 days old is stale", ST.usable_report(report([row("A")]), at("10:00", "2026-12-14"))[1] == "report_stale")
check("a report that is not done, or missing, is refused", ST.usable_report({**report([]), "state": "failed"}, at("10:00"))[1] == "report_state_failed" and ST.usable_report(None, at("10:00"))[1] == "no_report")
items = ST.monitored(report([row("AAA"), row("BBB", ss="armed", trig=153.5), row("CCC", ss="watching")], long_watch=[row("AAA", hz="long")]))
check("every watchlist row is monitored, per horizon; an ARMED row as a buy-stop", len(items) == 4 and {i["kind"] for i in items if i["symbol"] == "BBB"} == {"armed_buystop"} and
      {i["eod_state"] for i in items} == {"WATCHLIST", "ARMED", "WATCHING"})
check("a row with no trigger price is left out, not guessed", ST.monitored(report([{**row("X"), "trigger_price": None, "entry_price": None}])) == [])

print("poll: below the trigger nothing changes")
rep = report([row("AAA")])
st = FakeStore()
o = run_poll(rep, st, quotes(AAA=151.0), at("10:00"))
check("LTP below the trigger: stays on the watchlist, nothing stored", o["fired"] == [] and st.rows == {} and o["monitored"] == 1 and o["quotes"] == 1)
check("the poll summary carries the batch timing (14 Dec): quotes_ms, poll_ms, instruments_requested", set(o["timing"]) == {"quotes_ms", "poll_ms", "instruments_requested"} and o["timing"]["quotes_ms"] >= 0 and o["timing"]["poll_ms"] >= o["timing"]["quotes_ms"] and o["timing"]["instruments_requested"] == 1, str(o.get("timing")))
o = run_poll(rep, st, quotes(AAA=152.0), at("10:15"))
check("LTP exactly at the trigger is not above it", o["fired"] == [] and st.rows == {})
check("one batched quote call per poll", len(o["_calls"]) == 1 and o["_calls"][0] == ["KAAA"])

print("poll: above the trigger fires, locks the entry, recomputes the levels")
o = run_poll(rep, st, quotes(AAA=(153.07, 2.5e6)), at("10:30"))
s = st.rows[("AAA", "near", AS_OF)]
check("a trigger is stored: READY, entry = the tick-rounded LTP", len(o["fired"]) == 1 and s["state"] == "READY" and s["entry_price"] == 153.05, str(s))
check("stop below the entry, T1 and T2 above it, R:R 2 and 3 (Phase 1 multiples)", s["stop_price"] < s["entry_price"] < s["t1_price"] < s["t2_price"] and s["levels"]["lv"]["rr_to_t1"] == 2.0 and s["levels"]["lv"]["rr_to_t2"] == 3.0, str(s["levels"]))
check("recorded when it fired, from which state, the original trigger and a not-late, not-at-open flag", s["trigger_fired_at"] == at("10:30") and s["eod_state"] == "WATCHLIST" and s["trigger_price"] == 152.0 and
      not s["late_trigger"] and not s["fired_at_open"] and s["reverted"] is False)
check("volume so far over the 50-session average: 2.5e6 / 1e6 = 2.5 (partial day)", s["trigger_volume_ratio"] == 2.5, str(s["trigger_volume_ratio"]))
check("the risk cap holds at the new entry, so it is promotable", s["risk_cap_violated"] is False and s["levels"] is not None and s["note"] is None)

print("poll: a fired row is tracked, never re-fired; the entry stays locked")
entry0 = s["entry_price"]
o = run_poll(rep, st, quotes(AAA=160.0), at("10:45"))
check("a higher quote later: no second trigger, same entry and levels", o["fired"] == [] and st.rows[("AAA", "near", AS_OF)]["entry_price"] == entry0 and o["tracked"] == 1 and st.rows[("AAA", "near", AS_OF)]["last_ltp"] == 160.0)
o = run_poll(rep, st, quotes(AAA=151.5), at("11:00"))
check("LTP back below the trigger: reverted = true, entry untouched, still READY", st.rows[("AAA", "near", AS_OF)]["reverted"] is True and o["reverted"] == 1 and st.rows[("AAA", "near", AS_OF)]["entry_price"] == entry0 and st.rows[("AAA", "near", AS_OF)]["state"] == "READY")
o = run_poll(rep, st, quotes(AAA=156.0), at("11:15"))
check("and back above again: reverted clears (it follows the live price)", st.rows[("AAA", "near", AS_OF)]["reverted"] is False and o["fired"] == [])
st2 = FakeStore()
st2.rows = copy.deepcopy(st.rows)
o = run_poll(rep, st2, quotes(AAA=170.0), at("11:30"))
check("a restart (state reloaded from the table) resumes: it does not fire again", o["fired"] == [] and st2.rows[("AAA", "near", AS_OF)]["entry_price"] == entry0)

print("poll: gap-up at the open, late trigger, several at once")
st = FakeStore()
rep3 = report([row("AAA"), row("BBB", trig=100.0), row("CCC", trig=500.0)])
o = run_poll(rep3, st, quotes(AAA=154.0, BBB=100.4, CCC=499.0), at("09:15"))
check("a gap-up is READY on the first quote, entry = that quote, flagged as an open trigger", {f["symbol"] for f in o["fired"]} == {"AAA", "BBB"} and st.rows[("AAA", "near", AS_OF)]["entry_price"] == 154.0 and st.rows[("AAA", "near", AS_OF)]["fired_at_open"])
check("two stocks crossing in the same poll both fire; the one below does not", ("CCC", "near", AS_OF) not in st.rows and len(o["_calls"]) == 1)
st = FakeStore()
o = run_poll(rep, st, quotes(AAA=153.0), at("15:15"))
check("first seen at the 15:15 poll: late_trigger", st.rows[("AAA", "near", AS_OF)]["late_trigger"] is True)
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("15:30"))
check("first seen at the 15:30 poll: late_trigger", st.rows[("AAA", "near", AS_OF)]["late_trigger"] is True)
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("14:45"))
check("first seen at 14:45: not late", st.rows[("AAA", "near", AS_OF)]["late_trigger"] is False)

print("poll: ARMED rows trigger at the buy-stop, not the pivot")
repa = report([row("BBB", ss="armed", trig=153.5)])
st = FakeStore()
run_poll(repa, st, quotes(BBB=153.0), at("10:00"))
check("above the pivot but under the buy-stop: an ARMED row has not triggered", st.rows == {})
run_poll(repa, st, quotes(BBB=153.6), at("10:15"))
check("above the buy-stop: it triggers, recorded as an armed trigger", st.rows[("BBB", "near", AS_OF)]["trigger_kind"] == "armed_buystop" and st.rows[("BBB", "near", AS_OF)]["eod_state"] == "ARMED")

print("poll: levels that cannot be used do not promote")
repw = report([], long_watch=[row("WWW", hz="long", trig=149.0)])
st = FakeStore()
o = run_poll(repw, st, quotes(WWW=150.0), at("10:00"), bars_for=lambda s: B_WIDE)
w = st.rows[("WWW", "long", AS_OF)]
check("risk over the horizon cap at the new entry: recorded, flagged, not promotable", o["fired"][0]["promoted"] is False and w["risk_cap_violated"] is True and "exceeds" in w["note"], str(w["note"]))
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("10:00"), bars_for=lambda s: (None, "only_3_bars"))
check("no bars to level from: recorded with the reason, no levels", st.rows[("AAA", "near", AS_OF)]["levels"] is None and "only_3_bars" in st.rows[("AAA", "near", AS_OF)]["note"])
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("10:00"), bars_for=lambda s: (_ for _ in ()).throw(RuntimeError("db down")))
check("a failure while levelling one stock is contained and recorded", st.rows[("AAA", "near", AS_OF)]["levels"] is None and "db down" in st.rows[("AAA", "near", AS_OF)]["note"])

print("poll: missing data is loud, not quiet")
try:
    run_poll(rep, FakeStore(), {}, at("10:00"))
    check("no quote for any watched symbol raises", False)
except RuntimeError as e:
    check("no quote for any watched symbol raises", "surge_trigger_no_quotes" in str(e))
o = run_poll(rep3, FakeStore(), quotes(AAA=151.0), at("10:00"))
check("a symbol with no quote is listed as missing, the others still evaluated", set(o["missing"]) == {"BBB", "CCC"} and o["quotes"] == 1)
o = ST.poll(report([]), FakeStore(), [], lambda k: {}, at("10:00"))
check("an empty watchlist is fine and makes no broker call", o["status"] == "ok" and o["monitored"] == 0)
o = ST.poll(report([row("AAA")]), FakeStore(), [], lambda k: {}, at("10:00", "2026-12-04"))
check("a report from the current day is skipped with the reason", o["status"] == "skipped" and o["reason"] == "report_is_current_day")

print("merge: the report with the triggers laid over it")
st = FakeStore()
repm = report([row("AAA", score=80), row("BBB", ss="armed", trig=153.5, score=70), row("CCC", ss="watching", trig=200.0), row("EXH", trig=152.0, exh=False, score=90)], near_ready=[{**row("RDY"), "status": "ready", "setup_state": "fresh", "score": 60.0}])
orig = copy.deepcopy(repm)
run_poll(repm, st, quotes(AAA=(153.0, 3e6), BBB=153.6, CCC=190.0, EXH=153.0), at("10:30"))
now = at("10:50")
m = ST.merge(repm, st.states(AS_OF), [], now)
mn = m["horizons"]["near"]
check("the input report is not modified", repm == orig)
check("a triggered watchlist row moves to READY; an untriggered one stays", {r["symbol"] for r in mn["ready"]} == {"AAA", "BBB", "RDY"} and [r["symbol"] for r in mn["watchlist"]] == ["CCC"], str([r["symbol"] for r in mn["ready"]]))
a = next(r for r in mn["ready"] if r["symbol"] == "AAA")
check("the promoted row carries the recomputed levels, status ready and the intraday fields", a["status"] == "ready" and a["setup_state"] == "fresh" and a["entry_price"] == 153.0 and a["stop_price"] < 153.0 < a["t1_price"] and
      a["intraday_trigger_status"] == "fired_intraday" and a["trigger_fired_at"] == at("10:30").isoformat() and a["minutes_since_trigger"] == 20 and a["reverted"] is False and a["late_trigger"] is False)
check("its labels say when and at what price it triggered", "10:30 IST" in a["trigger_label"] and "153.00" in a["fill_label"] and a["trigger_status"] == "confirmed" and a["fill_estimate"] == "on_trigger", f"{a['trigger_label']} | {a['fill_label']}")
check("its score, tier, thesis fields are the end-of-day row's", a["score"] == 80 and a["tier"] == "A")
b_ = next(r for r in mn["ready"] if r["symbol"] == "BBB")
check("an ARMED row promotes at the actual LTP (153.60), above the buy-stop", b_["entry_price"] == 153.6 and b_["intraday_trigger_status"] == "fired_intraday")
check("a row that was already READY at the end of day reads fired_eod; an unfired watchlist row reads pending", next(r for r in mn["ready"] if r["symbol"] == "RDY")["intraday_trigger_status"] == "fired_eod" and mn["watchlist"][0]["intraday_trigger_status"] == "pending")
check("a triggered row the exhaustion gate fails goes to skipped_exhausted, not READY", [r["symbol"] for r in mn["skipped_exhausted"]] == ["EXH"] and mn["counts"]["skipped_exhausted"] == 1)
c = mn["counts"]
check("counts follow the moved rows: ready 1+2, watchlist 4-3, fresh +2, armed and watching reduced", c["ready"] == 3 and c["watchlist"] == 1 and c["setup_fresh"] == 2 and c["setup_armed"] == 0 and c["setup_watching"] == 1 and c["setup_watchlist"] == 0, str(c))
check("accounting: rows listed equal the counts", len(mn["ready"]) == c["ready"] and len(mn["watchlist"]) == c["watchlist"] and len(mn["skipped_exhausted"]) == c["skipped_exhausted"])
check("the summary is recomputed from the merged rows", m["summary"]["ready_rows"] == 3 and m["summary"]["watchlist_rows"] == 1)
check("the merge records what it did", m["intraday"]["merged"] is True and m["intraday"]["promoted"] == 2 and m["intraday"]["routed_to_skipped_exhausted"] == 1 and m["intraday"]["fired_states"] == 3)
check("ready rows stay ordered by score", [r["score"] for r in mn["ready"]] == sorted((r["score"] for r in mn["ready"]), reverse=True))

print("merge: reverted, late, not promotable")
run_poll(repm, st, quotes(AAA=150.0), at("11:00"))
m = ST.merge(repm, st.states(AS_OF), [], at("11:05"))
a = next(r for r in m["horizons"]["near"]["ready"] if r["symbol"] == "AAA")
check("reverted: still READY, flagged, with the order's wording", a["reverted"] is True and "Triggered but reverted — entry valid only if close above ₹152.00" in a["intraday_note"] and a["trigger_condition"].count("reverted") == 1, str(a["intraday_note"]))
check("a reverted row keeps its locked entry", a["entry_price"] == 153.0)
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("15:30"))
a = ST.merge(rep, st.states(AS_OF), [], at("15:40"))["horizons"]["near"]["ready"][0]
check("late: the order's wording, and minutes since trigger stop counting at the close", a["late_trigger"] is True and "Fired in last 15 min — verify close behavior" in a["intraday_note"] and a["minutes_since_trigger"] == 0)
a = ST.merge(rep, st.states(AS_OF), [], at("20:00"))["horizons"]["near"]["ready"][0]
check("minutes since trigger are capped at the 15:30 close after hours", a["minutes_since_trigger"] == 0)
st = FakeStore()
run_poll(repw, st, quotes(WWW=150.0), at("10:00"), bars_for=lambda s: B_WIDE)
m = ST.merge(repw, st.states(AS_OF), [], at("10:10"))
ml = m["horizons"]["long"]
check("a trigger whose new risk breaks the cap stays on the watchlist, flagged, and is not READY", ml["ready"] == [] and [r["symbol"] for r in ml["watchlist"]] == ["WWW"] and ml["watchlist"][0]["intraday_trigger_status"] == "fired_intraday" and
      "exceeds" in ml["watchlist"][0]["intraday_note"] and m["intraday"]["held_on_watchlist"] == 1)
check("and the counts are untouched for it", ml["counts"]["ready"] == 0 and ml["counts"]["watchlist"] == 1)

print("merge: the evening report and edge cases")
st = FakeStore()
run_poll(rep, st, quotes(AAA=153.0), at("10:30"))
fired = list(st.rows.values())
eve = {"as_of": "2026-12-07", "state": "done", "horizons": {"near": {"counts": {"ready": 2, "watchlist": 0, "not_actionable": 0}, "ready": [{"symbol": "AAA", "horizon": "near", "score": 80}, {"symbol": "ZZZ", "horizon": "near", "score": 70}],
                                                                       "watchlist": [], "skipped_exhausted": [], "coverage_pct_range": None}}}
me = ST.merge(eve, {}, fired, at("19:40"))
r_ = {r["symbol"]: r for r in me["horizons"]["near"]["ready"]}
check("the evening report: a READY row that crossed intraday that day reads fired_intraday, the others fired_eod", r_["AAA"]["intraday_trigger_status"] == "fired_intraday" and r_["AAA"]["trigger_fired_at"] == at("10:30").isoformat() and r_["ZZZ"]["intraday_trigger_status"] == "fired_eod")
check("the evening merge does not move or recompute any row", [r["symbol"] for r in me["horizons"]["near"]["ready"]] == ["AAA", "ZZZ"] and "entry_price" not in r_["AAA"])
check("no report in, no report out", ST.merge(None, {}) is None and ST.merged_report(None, None) is None)
nostate = ST.merge(rep, {}, [], at("10:00"))
check("no triggers: every row pending, nothing moved", [r["symbol"] for r in nostate["horizons"]["near"]["watchlist"]] == ["AAA"] and nostate["horizons"]["near"]["watchlist"][0]["intraday_trigger_status"] == "pending" and nostate["horizons"]["near"]["ready"] == [])


class Boom:
    def cursor(self):
        raise RuntimeError("db down")

    def rollback(self):
        pass


mr = ST.merged_report(Boom(), rep, at("10:00"))
check("a storage failure never fails the report: the end-of-day report comes back with the reason", mr["horizons"] == rep["horizons"] and mr["intraday"]["merged"] is False and "db down" in mr["intraday"]["error"])
ST.MODE = "off"
check("SURGE_TRIGGER_MODE=off: the report is served untouched and the check refuses", ST.merged_report(Boom(), rep, at("10:00")) is rep and ST.run(None, lambda k: {}, at("10:00"))["reason"] == "mode_off")
ST.MODE = "on"
check("outside the session the check refuses without touching anything", ST.run(None, lambda k: {}, at("08:00"))["reason"] == "outside_market_hours" and ST.run(None, lambda k: {}, at("16:00"))["reason"] == "outside_market_hours")


print("TWO LEGS: a pullback-type row is watched for the pivot break AND the 20EMA touch + reclaim")


def prow(sym, hz="near", pivot=152.0, ema=148.0, reclaim=149.0, last_close=151.0, ss="watching", mult=0.25):
    return {**row(sym, hz=hz, trig=pivot, ss=ss), "trigger_type": "pullback_20ema", "trigger_group": "pullback_20ema", "alt_trigger_price": reclaim, "pullback_zone": {"ema20": ema, "reclaim": reclaim},
            "last_close": last_close, "range_position_52w": 99.0, "range_band": "98-100", "range_size_multiplier": mult, "size_note": f"{mult:g}R size: 99% of the 52-week range (98-100 band)" if mult < 1 else None, "trigger_monitor": True}


rp = report([prow("PBK"), row("PLAIN"), row("ARM", ss="armed", trig=153.5)])
its = {i["symbol"]: i for i in ST.monitored(rp)}
check("a pullback-type row has two legs (pivot + pullback); a plain row and an ARMED row have one", its["PBK"]["pullback"] == {"ema20": 148.0, "reclaim": 149.0, "touched_at_report": False} and its["PLAIN"]["pullback"] is None and its["ARM"]["pullback"] is None)
check("an ARMED row stays a buy-stop even if it carried pullback fields", ST.monitored(report([{**prow("A2", ss="armed"), "trigger_type": "pullback_20ema"}]))[0]["pullback"] is None)
check("a row that already closed at or under the 20EMA has the touch from the start", ST.monitored(report([prow("LOW", last_close=147.5)]))[0]["pullback"]["touched_at_report"] is True)
check("a row with trigger_monitor false is still not watched (explicit opt-out)", ST.monitored(report([{**prow("OFF"), "trigger_monitor": False}])) == [])

# --- leg 2: touch, persisted, then reclaim
st = FakeStore()
o = run_poll(rp, st, quotes(PBK=150.0, PLAIN=150.0, ARM=150.0), at("09:30"))
check("above the EMA, below the pivot, never touched: nothing happens", o["fired"] == [] and st.rows == {} and o["legs"] == {"pivot": 3, "pullback": 1, "triggers_watched": 4}, str(o.get("legs")))
o = run_poll(rp, st, quotes(PBK=(148.4, 1e6, 147.6), PLAIN=150.0, ARM=150.0), at("09:45"))
k = ("PBK", "near", AS_OF)
check("the day low under the 20EMA (a dip between polls) records the touch although LTP is back above the EMA", k in st.rows and st.rows[k]["pullback_touched_at"] == at("09:45") and st.rows[k]["trigger_fired_at"] is None and o["fired"] == [] and o["new_touches"] == ["PBK/near"] and o["low_quotes"] == 1)
check("the touch row is WATCHING and carries no entry", st.rows[k]["state"] == "WATCHING" and st.rows[k].get("entry_price") is None)
o = run_poll(rp, st, quotes(PBK=148.9), at("10:00"))
check("touched, LTP below the reclaim: still waiting; the touch is not re-recorded", o["fired"] == [] and st.rows[k]["pullback_touched_at"] == at("09:45") and o["new_touches"] == [] and st.touched == 1)
# a 'restart' = the same store, a new run
o = run_poll(rp, st, quotes(PBK=149.65), at("10:15"))
s = st.rows[k]
check("after the touch, LTP above the reclaim fires the PULLBACK leg: entry = LTP, trigger price = the reclaim", len(o["fired"]) == 1 and o["fired"][0]["leg"] == "pullback_reclaim" and s["trigger_leg"] == "pullback_reclaim" and s["trigger_kind"] == "pullback_reclaim" and
      s["trigger_price"] == 149.0 and s["entry_price"] == 149.65 and s["state"] == "READY" and s["trigger_fired_at"] == at("10:15") and s["pullback_touched_at"] == at("09:45"), str(s))
check("its levels are recomputed from the new entry (stop below, T1 / T2 above, 2R / 3R)", s["stop_price"] < s["entry_price"] < s["t1_price"] < s["t2_price"] and s["levels"]["lv"]["rr_to_t1"] == 2.0)
o = run_poll(rp, st, quotes(PBK=148.5), at("10:30"))
check("a fired pullback row is tracked against ITS OWN price (the reclaim): back under 149 -> reverted; never re-fired", o["fired"] == [] and st.rows[k]["reverted"] is True and st.rows[k]["entry_price"] == 149.65)
o = run_poll(rp, st, quotes(PBK=150.5), at("10:45"))
check("above the reclaim again (but under the pivot): the revert flag follows the reclaim, not the pivot (150.5 > 149 -> not reverted)", st.rows[k]["reverted"] is False)
check("a fired pullback row stays fired at the entry whatever the pivot does", st.rows[k]["entry_price"] == 149.65)

# --- no touch -> no pullback fire even above the reclaim
st2 = FakeStore()
o = run_poll(rp, st2, quotes(PBK=(150.2, 1e6, 149.4)), at("11:00"))
check("above the reclaim with NO touch of the 20EMA (low 149.4 > 148): the pullback leg does not fire", o["fired"] == [] and ("PBK", "near", AS_OF) not in st2.rows)
# --- the touch already true at the report close
rl = report([prow("LOW", last_close=147.5)])
st3 = FakeStore()
o = run_poll(rl, st3, quotes(LOW=149.4), at("09:20"))
check("a stock that closed at / under the 20EMA fires the pullback leg on its first reclaim, without a recorded touch; opening poll flagged", len(o["fired"]) == 1 and o["fired"][0]["leg"] == "pullback_reclaim" and o["fired"][0]["at_open"] and st3.rows[("LOW", "near", AS_OF)]["pullback_touched_at"] is None)
# --- LTP at or under the EMA is a touch even without a day low
st4 = FakeStore()
o = run_poll(rp, st4, quotes(PBK=147.9), at("11:15"))
check("LTP at or under the 20EMA records the touch without any ohlc in the quote", ("PBK", "near", AS_OF) in st4.rows and st4.rows[("PBK", "near", AS_OF)]["pullback_touched_at"] == at("11:15") and o["low_quotes"] == 0)
# --- a bogus low (above the LTP) is ignored
st5 = FakeStore()
o = run_poll(rp, st5, quotes(PBK=(150.0, 1e6, 151.0)), at("11:30"))
check("a day low above the LTP is not trusted (no touch recorded)", st5.rows == {})

o = run_poll(rp, FakeStore(), quotes(PBK=(150.0, 1e6, 147.6)), at("13:00"))
check("a dip to the 20EMA and a reclaim inside ONE 15-minute interval fires on the next poll (day low under the EMA, LTP over the reclaim)", len(o["fired"]) == 1 and o["fired"][0]["leg"] == "pullback_reclaim" and o["fired"][0]["entry"] == 150.0)
# --- leg 1 unchanged, and it wins when both are met
st6 = FakeStore()
o = run_poll(rp, st6, quotes(PBK=(153.1, 1e6, 147.0)), at("12:00"))
check("pivot break: fires the PIVOT leg at the pivot even if the 20EMA was touched earlier in the day", len(o["fired"]) == 1 and o["fired"][0]["leg"] == "pivot_break" and st6.rows[("PBK", "near", AS_OF)]["trigger_price"] == 152.0 and st6.rows[("PBK", "near", AS_OF)]["trigger_leg"] == "pivot_break")
o = run_poll(rp, FakeStore(), quotes(PLAIN=153.2, ARM=154.0), at("12:15"))
check("a plain watchlist row and an ARMED buy-stop still fire on the pivot leg only", {f["symbol"]: f["leg"] for f in o["fired"]} == {"PLAIN": "pivot_break", "ARM": "pivot_break"})
o = run_poll(rp, FakeStore(), quotes(PLAIN=(149.9, 1e6, 140.0), ARM=(150.0, 1e6, 140.0)), at("12:30"))
check("a plain row or an ARMED row has no pullback leg: a dip under any EMA changes nothing", o["fired"] == [] and o["new_touches"] == [])

# --- coverage in the heartbeat
o = run_poll(rp, FakeStore(), quotes(PBK=150.0, PLAIN=150.0, ARM=150.0), at("12:45"))
check("coverage: symbols polled, pivot legs, pullback legs and the triggers watched are reported", o["symbols"] == 3 and o["monitored"] == 3 and o["legs"] == {"pivot": 3, "pullback": 1, "triggers_watched": 4})
dup = report([prow("PBK")], long_watch=[prow("PBK", hz="long")])
o = run_poll(dup, FakeStore(), quotes(PBK=150.0), at("12:50"))
check("a symbol on two horizons is quoted once and watched twice", o["symbols"] == 1 and o["monitored"] == 2 and o["legs"]["triggers_watched"] == 4)

# --- the merge: a touch shows on the card, a fired pullback row becomes READY keeping its size note
mg = ST.merge(rp, st.rows and {kk[:2]: v for kk, v in {(a, b): v for (a, b, c), v in st.rows.items()}.items()} or {}, [], at("10:20"))
rr = {r["symbol"]: r for r in mg["horizons"]["near"]["ready"]}
check("the fired pullback row is READY with its trigger leg, its size multiplier and its size note", "PBK" in rr and rr["PBK"]["trigger_leg"] == "pullback_reclaim" and rr["PBK"]["trigger_type"] == "pullback_reclaim_confirmed" and rr["PBK"]["range_size_multiplier"] == 0.25 and
      "0.25R size" in rr["PBK"]["trigger_condition"] and "reclaimed above" in rr["PBK"]["trigger_condition"] and "touched 09:45" in rr["PBK"]["trigger_condition"] and rr["PBK"]["entry_price"] == 149.65, str(rr.get("PBK", {}).get("trigger_condition")))
stt = FakeStore()
run_poll(rp, stt, quotes(PBK=147.9), at("09:30"))
mg2 = ST.merge(rp, {kk[:2]: v for kk, v in {(a, b): v for (a, b, c), v in stt.rows.items()}.items()}, [], at("09:40"))
wl = {r["symbol"]: r for r in mg2["horizons"]["near"]["watchlist"]}
check("a touched-but-not-reclaimed row stays on the watchlist, pending, with the touch time and what it waits for", wl["PBK"]["intraday_trigger_status"] == "pending" and wl["PBK"]["pullback_touched_at"] == at("09:30").isoformat() and "reclaim above ₹149.00" in wl["PBK"]["intraday_note"])
exh_row = {**prow("EXH"), "exhaustion_pass": False, "exhaustion_reasons": ["rsi 82 (limit 75)"], "range_size_multiplier": 0.25}
rx = report([exh_row])
rx["horizons"]["near"]["excluded"] = []
stx = FakeStore()
run_poll(rx, stx, quotes(EXH=153.4), at("10:00"))
mx = ST.merge(rx, {kk[:2]: v for kk, v in {(a, b): v for (a, b, c), v in stx.rows.items()}.items()}, [], at("10:05"))
hx = mx["horizons"]["near"]
check("a trigger on an exhausted row is EXCLUDED with its reason (not READY), in both lists, size 0", hx["ready"] == [] and [r["symbol"] for r in hx["excluded"]] == ["EXH"] and [r["symbol"] for r in hx["skipped_exhausted"]] == ["EXH"] and
      hx["excluded"][0]["exhaustion_excluded_reason"] == "rsi 82 (limit 75)" and hx["excluded"][0]["range_size_multiplier"] == 0.0 and hx["counts"]["excluded"] == 1, str(hx["counts"]))

print("TOUCH DETECTION: ohlc.low, then the daily-low fallback, then LTP only; the method is reported")
st = FakeStore()
st.dlows, st.ltps = {}, {}
o = run_poll(rp, st, quotes(PBK=(150.0, 1e6, 149.5), PLAIN=150.0, ARM=150.0), at("09:30"))
check("quotes with ohlc.low: the method is ohlc_low and the raw quote keys are in the heartbeat", o["touch_detection_method"] == "ohlc_low" and o["touch_methods"]["ohlc_low"] == 1 and "ohlc" in o["quote_keys"] and "last_price" in o["quote_keys"] and
      o["ohlc_keys"] == ["close", "high", "low", "open"] and o["ohlc_low_present"] == 1, str(o))
o = run_poll(rp, st, quotes(PBK=(148.4, 1e6, 147.6)), at("09:45"))
check("a day low under the 20EMA records the touch with method ohlc_low", st.rows[("PBK", "near", AS_OF)]["touch_method"] == "ohlc_low")

# --- no ohlc in the quote: the fallback
fb = FakeStore()
fb.dlows = {"PBK": 149.0}                                                               # yesterday's (the report bar's) low
o = run_poll(rp, fb, quotes(PBK=150.0), at("09:30"))
check("no ohlc.low and no LTP history: ltp_only; nothing is touched", o["touch_detection_method"] == "ltp_only" and o["ohlc_low_present"] == 0 and o["quote_keys"] == ["instrument_token", "last_price", "volume"] and fb.rows == {} and o["daily_lows_loaded"] == 1, str(o))
o = run_poll(rp, fb, quotes(PBK=148.7), at("09:45"))
check("the history now exists: the method is daily_low_fallback; LTP 148.7 is not under the EMA (148) so no touch yet, but it IS under yesterday's low and within 1% of the EMA -> touch", o["touch_detection_method"] == "daily_low_fallback"
      and fb.rows[("PBK", "near", AS_OF)]["touch_method"] == "daily_low_fallback" and fb.rows[("PBK", "near", AS_OF)]["pullback_touched_at"] == at("09:45"), str(fb.rows))
o = run_poll(rp, fb, quotes(PBK=149.7), at("10:00"))
check("the reclaim then fires the pullback leg; the fired row keeps the touch method", len(o["fired"]) == 1 and fb.rows[("PBK", "near", AS_OF)]["touch_method"] == "daily_low_fallback" and fb.rows[("PBK", "near", AS_OF)]["trigger_leg"] == "pullback_reclaim")
fb2 = FakeStore()
fb2.dlows = {"PBK": 149.0}
run_poll(rp, fb2, quotes(PBK=150.0), at("09:30"))
o = run_poll(rp, fb2, quotes(PBK=151.0), at("09:45"))
check("fallback: LTP never under yesterday's low -> no touch, even though it is within the daily range", fb2.rows == {})
fb3 = FakeStore()
fb3.dlows = {"PBK": 160.0}                                                              # yesterday's low far above: every LTP is under it
run_poll(rp, fb3, quotes(PBK=150.0), at("09:30"))
o = run_poll(rp, fb3, quotes(PBK=150.4), at("09:45"))
check("fallback: under yesterday's low but more than 1% above the 20EMA (150.4 vs 148) -> not a touch", fb3.rows == {})
fb4 = FakeStore()
fb4.dlows = {"PBK": 149.0}
fb4.ltps = {"day": "2026-12-06", "ltps": {"PBK": [140.0]}}                              # yesterday's history must not leak into today
o = run_poll(rp, fb4, quotes(PBK=149.9), at("09:30"))
check("the LTP history is today's only (a stale day is ignored)", o["touch_detection_method"] == "ltp_only" and fb4.rows == {} and fb4.ltps["day"] == "2026-12-07")
o = run_poll(rp, fb4, quotes(PBK=148.5), at("09:45"))
fb4.ltps["ltps"]["PBK"] = [150.0, 150.1, 150.2, 150.3, 150.4, 150.5, 150.6]
o2 = run_poll(rp, fb4, quotes(PBK=150.7), at("10:00"))
check("only the last 5 polls are kept", len(fb4.ltps["ltps"]["PBK"]) == 5, str(fb4.ltps))
mixed = quotes(PBK=(150.0, 1e6, 149.5))
o = run_poll(rp, FakeStore(), mixed, at("11:00"))
check("the report's merge carries the method: heartbeat method on the report and on each pullback row", (lambda m: m["intraday"]["touch_detection_method"] == "ohlc_low" and all(r.get("touch_detection_method") == "ohlc_low" for r in m["horizons"]["near"]["watchlist"] if r["symbol"] == "PBK"))(
    ST.merge(rp, {}, [], at("11:05"), {"touch_detection_method": "ohlc_low"})))
check("the DDL adds touch_method in place", "add column if not exists touch_method" in ST.DDL and "touch_method" in ST.COLS)

print("storage: the DDL adds the new columns safely and the upsert keeps a fired row")
check("the DDL adds pullback_touched_at and trigger_leg with 'if not exists' (an existing table is upgraded in place)", "add column if not exists pullback_touched_at" in ST.DDL and "add column if not exists trigger_leg" in ST.DDL and "pullback_touched_at" in ST.COLS and "trigger_leg" in ST.COLS)


class Cur:
    def __init__(self, log):
        self.log, self.rowcount = log, 1

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql)


class Conn:
    def __init__(self):
        self.log = []

    def cursor(self):
        return Cur(self.log)

    def commit(self):
        pass


cn = Conn()
ps = ST.PgStore(cn)
rec = {c: None for c in ST.COLS}
rec.update(symbol="X", report_date=AS_OF, horizon="near", state="READY", reverted=False, late_trigger=False, fired_at_open=False, risk_cap_violated=False)
ps.insert_fire(rec)
ps.touch("X", AS_OF, "near", "WATCHING", 148.0, at("10:00"))
sql_fire, sql_touch = cn.log
check("insert_fire is an upsert that only replaces a row that has not fired; a touch never overwrites a fired row", "on conflict (symbol, report_date, horizon) do update" in sql_fire and "where surge_state.trigger_fired_at is null" in sql_fire and
      "coalesce(surge_state.pullback_touched_at" in sql_fire and "where surge_state.trigger_fired_at is null" in sql_touch and "coalesce(surge_state.pullback_touched_at" in sql_touch)

print("R-78: the Background pool is monitored and a trigger from it is promoted")
bg_a = {**row("BGA", trig=152.0), "triage": {"state": "background", "missing": ["conviction Tier C"]}, "tier": "C"}
bg_b = {**row("BGB", trig=300.0), "triage": {"state": "background", "missing": []}, "tier": "C"}
repbg = report([row("AAA", trig=400.0)])
repbg["horizons"]["near"]["background"] = [bg_a, bg_b]
repbg["horizons"]["near"]["counts"]["background"] = 2
check("the monitor watches Core AND Background rows", {i["symbol"] for i in ST.monitored(repbg)} == {"AAA", "BGA", "BGB"})
st = FakeStore()
o = run_poll(repbg, st, quotes(AAA=390.0, BGA=153.0, BGB=250.0), at("10:30"))
check("a Background row that crosses its trigger is recorded as fired; the others are not", set(k[0] for k in st.rows) == {"BGA"} and o["fired"][0]["symbol"] == "BGA")
mbg = ST.merge(repbg, st.states(AS_OF), [], at("10:50"))["horizons"]["near"]
check("it is promoted to READY with the triage badge 'intraday fire' (previous: background); the unfired ones stay where they were", [r["symbol"] for r in mbg["ready"]] == ["BGA"] and mbg["ready"][0]["triage"]["reason"] == "intraday fire"
      and mbg["ready"][0]["triage"]["previous"] == "background" and [r["symbol"] for r in mbg["watchlist"]] == ["AAA"] and [r["symbol"] for r in mbg["background"]] == ["BGB"], str(mbg["ready"][0].get("triage")))
check("counts: background 2 -> 1, watchlist unchanged, ready 1, the intraday promotions counted", mbg["counts"]["background"] == 1 and mbg["counts"]["watchlist"] == 1 and mbg["counts"]["ready"] == 1 and mbg["counts"]["triage"]["intraday_promoted"] == 1, str(mbg["counts"]))
import surge_live as SL
check("the live quotes cover the Background pool too", set(SL.report_symbols(repbg)) == {"AAA", "BGA", "BGB"})
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

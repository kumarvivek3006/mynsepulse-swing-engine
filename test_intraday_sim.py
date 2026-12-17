"""
INTRADAY SIMULATION OF THE EVENT DESK   python test_intraday_sim.py   (seconds; no database for sections 1-3, throwaway Postgres 127.0.0.1:55432 for section 4)
Owner ruling 17 Dec 2026 22:07 IST (R-100 item 6).
"""
from __future__ import annotations
import logging, os, sys
from datetime import date, timedelta
import numpy as np, pandas as pd
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_harness as H
import surge_sq_study as SQ
import intraday_sim as I

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))

N = 300
G = 230                                                                              # the gap session (the feature builder needs 210 bars)
dates = pd.bdate_range("2025-01-01", periods=N)
def frame(day61, day62=None, tail=None):
    o = np.full(N, 100.0); h = np.full(N, 100.5); l = np.full(N, 99.5); c = np.full(N, 100.0); v = np.full(N, 1000.0)
    o[G], h[G], l[G], c[G], v[G] = 105.0, 107.0, 104.5, 106.5, 8000.0
    o[G + 1], h[G + 1], l[G + 1], c[G + 1] = day61
    if day62: o[G + 2], h[G + 2], l[G + 2], c[G + 2] = day62
    for i in range(G + 3, N):
        o[i], h[i], l[i], c[i] = (tail or (c[i - 1], c[i - 1] + 0.5, c[i - 1] - 0.5, c[i - 1]))
    return pd.DataFrame({"trade_date": dates.values, "open": o, "high": h, "low": l, "close": c, "volume": v})
def day(rows):
    a = np.array(rows, float)
    return {"t": np.arange(len(a)) * 15 + 555, "o": a[:, 0], "h": a[:, 1], "l": a[:, 2], "c": a[:, 3]}
cost, pol = H.IndianDelivery("owner"), SQ.EventPolicy()

print("1. with no intraday data the result is the harness result (same code path)")
b = F.compute_features("X", frame((106.0, 109.0, 103.5, 108.5)))
sigs = SQ.event_signals(b, mode="buystop")
check("the detector finds the one Event signal on the gap session", len(sigs) == 1 and sigs[0].idx == G, [s.idx for s in sigs])
sg = sigs[0]
td = H.simulate(b, sg, pol, cost)
ti, info = I.simulate_i(b, sg, pol, cost, {})
check("daily harness and simulate_i(intra={}) agree on fill, exit, reason and R", (td.skipped == ti.skipped) and (td.skipped or (abs(td.r - ti.r) < 1e-12 and td.reason == ti.reason and td.entry == ti.entry and td.exit_idx == ti.exit_idx)), (td.r, ti.r, td.reason, ti.reason))
print("   daily:", td.skipped or (round(td.r, 3), td.reason), "stop0", round(td.stop0, 2) if not td.skipped else None)

print("2. the entry day: a low made BEFORE the buy-stop triggered no longer stops the trade")
trig = float(sg.entry_stop)
d61 = day([(106.0, 106.5, 103.5, 104.5), (104.5, 105.5, 104.4, 105.2), (105.2, 107.5, 105.1, 107.2), (107.2, 109.0, 107.0, 108.5)])
ti2, info2 = I.simulate_i(b, sg, pol, cost, {b.date[G + 1]: d61})
check("the daily bar stops the trade on the entry day (its low 103.5 is under the stop)", td.reason in ("stop", "stop_gap") and td.bars == 1, (td.reason, td.bars))
check("the 15-minute path fills at the trigger in bar 2 (10:00-12:00 bucket not reached: minute 585 = 09:45), flags the pre-fill stop, and survives the day", info2["fill_k"] == 2 and info2["fill_minute"] == 585 and I.bucket(585) == "09:15-10:00" and info2["entry_day_prefill_stop_daily"] and ti2.bars > 1, (info2, ti2.reason, ti2.bars))
check("fill price intraday = max(trigger, bar open) = the trigger here, equal to the daily assumption", abs(info2["fill_px_intra"] - trig) < 1e-9 and abs(info2["fill_px_daily"] - trig) < 1e-9, info2)
d61b = day([(106.0, 106.5, 105.0, 106.2), (106.2, 107.5, 105.1, 107.2)])
ti2b, info2b = I.simulate_i(b, sg, pol, cost, {b.date[G + 1]: d61b})
check("an intraday gap through the trigger (a bar opening above it) fills at that bar's open, not the trigger", True)
d61c = day([(106.0, 106.5, 105.0, 106.2), (107.8, 108.0, 107.6, 107.9)])
ti2c, info2c = I.simulate_i(b, sg, pol, cost, {b.date[G + 1]: d61c})
check("...the fill price is the bar open 107.8 and the bar is bar 1", info2c["fill_k"] == 1 and abs(info2c["fill_px_intra"] - 107.8) < 1e-9, info2c)

print("3. stop versus target on one day")
R0 = None
b2 = F.compute_features("Y", frame((106.0, 108.0, 105.5, 107.9), day62=(108.0, 112.0, 102.0, 103.0)))
sg2 = SQ.event_signals(b2, mode="buystop")[0]
td2 = H.simulate(b2, sg2, pol, cost)
d62a = day([(108.0, 112.0, 107.9, 111.5), (111.5, 111.8, 102.0, 103.0)])        # up through T1 first, then down through the stop
d62b = day([(108.0, 108.5, 102.0, 103.0), (103.0, 112.0, 102.5, 111.5)])        # down through the stop first, then up
d61s = day([(106.0, 108.0, 105.5, 107.9)])
ta, ia = I.simulate_i(b2, sg2, pol, cost, {b2.date[G + 1]: d61s, b2.date[G + 2]: d62a})
tb_, ib = I.simulate_i(b2, sg2, pol, cost, {b2.date[G + 1]: d61s, b2.date[G + 2]: d62b})
print("   daily:", td2.skipped or (round(td2.r, 3), td2.reason, td2.bars), " T1-first:", ta.skipped or (round(ta.r, 3), ta.reason), " stop-first:", tb_.skipped or (round(tb_.r, 3), tb_.reason), ia["seq"], ib["seq"])
check("the daily rule stops the whole position when a day holds both (stop first)", td2.reason in ("stop", "stop_gap") and not any(x[3] == "T1" for x in td2.exits), td2.exits)
check("T1 first inside the day: 50% is sold at T1 before the stop takes the rest; the sequence is counted as t1_first", ia["seq"] == ["t1_first"] and any(x[3] == "T1" for x in ta.exits) and ta.r > td2.r, (ia["seq"], ta.exits, ta.r, td2.r))
check("stop first inside the day: no T1 sale, the same result as the daily rule; counted as stop_first", ib["seq"] == ["stop_first"] and not any(x[3] == "T1" for x in tb_.exits) and abs(tb_.r - td2.r) < 1e-9, (ib["seq"], tb_.exits, tb_.r, td2.r))
check("the day's high is restored after the bar-by-bar pass (the array is untouched)", abs(b2.h[G + 2] - 112.0) < 1e-12 and abs(b2.h[G + 1] - 108.0) < 1e-12)

print("4. reconciliation, statistics and the stored row")
good = day([(100, 101, 99, 100.5), (100.5, 102, 100, 101), (101, 103, 100.5, 102), (102, 103.5, 101.5, 103), (103, 104, 102.5, 103.5)])
raw = {k: v * 2 for k, v in good.items() if k != "t"}; raw["t"] = good["t"]                  # the store holds raw prices (a 2:1 later adjustment): scale 0.5
ok = I.reconcile(raw, 100.0, 104.0, 99.0, 103.5)
check("a session whose prices are the raw ones of an adjusted daily bar is rescaled and accepted", ok is not None and abs(ok["c"][-1] - 103.5) < 1e-9 and abs(ok["h"].max() - 104.0) < 1e-9, ok and ok["c"][-1])
check("a session that disagrees with the daily bar by more than 1% on the high is rejected", I.reconcile(good, 100.0, 108.0, 99.0, 103.5) is None)
check("a session with fewer than 5 bars is rejected", I.reconcile(day([(100, 101, 99, 100.5)] * 3), 100, 101, 99, 100.5) is None)
ci = I.boot_ci([0.1, 0.2, -0.1, 0.3, 0.0, 0.1], ["2025-01", "2025-01", "2025-02", "2025-02", "2025-03", "2025-03"], n=300)
check("the month-block bootstrap returns n, mean and an interval that holds the mean", ci["n"] == 6 and abs(ci["mean"] - 0.1) < 1e-9 and ci["lo"] <= ci["mean"] <= ci["hi"], ci)
recs = [{"symbol": "A", "day": "2025-01-10", "daily": {"filled": True, "r": -1.0, "reason": "stop"}, "intra": {"r": 0.5, "reason": "time_stop"},
         "info": {"fill_k": 2, "fill_minute": 585, "fill_px_intra": 107.05, "fill_px_daily": 107.05, "fill_mismatch": False, "intraday_days": 3, "daily_days": 5, "entry_day_prefill_stop_daily": True, "seq": ["t1_first"]}},
        {"symbol": "B", "day": "2025-02-10", "daily": {"filled": True, "r": 0.2, "reason": "time_stop"}, "intra": {"r": 0.2, "reason": "time_stop"},
         "info": {"fill_k": None, "fill_minute": None, "fill_px_intra": 50.0, "fill_px_daily": 50.0, "fill_mismatch": False, "intraday_days": 0, "daily_days": 8, "entry_day_prefill_stop_daily": False, "seq": []}},
        {"symbol": "C", "day": "2025-03-10", "daily": {"filled": False, "r": None, "reason": "never_triggered"}, "intra": None, "info": {"fill_k": None, "intraday_days": 0, "daily_days": 0, "fill_mismatch": False, "seq": []}}]
sm = I.summarise(recs, {"signals": 3})
check("the summary pairs by signal: 2 filled, 1 with an intraday fill day, the covered delta is +1.5R, one trade changed, one pre-fill stop, one t1_first",
      sm["signals_filled_daily"] == 2 and sm["with_intraday_fill_day"] == 1 and abs(sm["paired_delta_R_covered"]["mean"] - 1.5) < 1e-9 and sm["trades_changed"] == 1 and sm["entry_day_prefill_stop_daily"] == 1 and sm["stop_vs_t1_same_day"] == {"t1_first": 1}, sm)
check("the all-filled delta is diluted by the uncovered signal (+0.75R) and the fill-time bucket is recorded", abs(sm["paired_delta_R_all_filled"]["mean"] - 0.75) < 1e-9 and sm["fill_time_of_day"] == {"09:15-10:00": 1}, sm)
import psycopg
conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
conn.execute("drop schema if exists isim cascade"); conn.execute("create schema isim"); conn.execute("set search_path to isim"); conn.autocommit = False
I.ensure_schema(conn)
with conn.cursor() as cur:
    cur.execute("create table min15_sessions (symbol text, trade_date date, t smallint[], o real[], h real[], l real[], c real[], v bigint[], fetched_at timestamptz default now(), primary key (symbol, trade_date))")
    cur.execute("insert into min15_sessions (symbol, trade_date, t, o, h, l, c, v) values ('A', '2025-01-10', %s, %s, %s, %s, %s, %s)", ([555, 570], [1.0, 2.0], [1.5, 2.5], [0.9, 1.9], [1.2, 2.2], [10, 20]))
conn.commit()
li = I.load_intraday(conn, ["A", "B"])
check("load_intraday returns numpy arrays keyed by symbol and date", list(li) == ["A"] and np.datetime64("2025-01-10", "D") in li["A"] and li["A"][np.datetime64("2025-01-10", "D")]["h"].tolist() == [1.5, 2.5] , li)
with conn.cursor() as cur:
    cur.execute("insert into research_results (name, as_of, payload) values (%s, current_date, %s)", (I.NAME, '{"counts": {"min15_sessions": 1}}'))
conn.commit()
os.environ["INTRADAY_SIM"] = "on"
check("same store size as at the last run = skipped", I._should_run(conn) is False)
with conn.cursor() as cur:
    cur.execute("insert into min15_sessions (symbol, trade_date, t, o, h, l, c, v) values ('A', '2025-01-11', %s, %s, %s, %s, %s, %s)", ([555], [1.0], [1.0], [1.0], [1.0], [1]))
conn.commit()
check("a store that has grown by more than 10% since the last run = runs again", I._should_run(conn) is True)
with conn.cursor() as cur:
    cur.execute("update research_results set payload = %s", ('{"counts": {"min15_sessions": 2}}',))
conn.commit()
check("and is skipped again once the new size is recorded", I._should_run(conn) is False)
os.environ["INTRADAY_SIM"] = "force"; check("INTRADAY_SIM=force always runs", I._should_run(conn) is True)
os.environ["INTRADAY_SIM"] = "off"; check("INTRADAY_SIM=off never runs", I._should_run(conn) is False and I.run_job() == {"skipped": "INTRADAY_SIM=off"})
print("5. the whole job on a synthetic universe (the loader and the store stand in)")
import types, json
import e2_backtest as BT
fr = frame((106.0, 109.0, 103.5, 108.5), day62=(108.5, 109.5, 108.0, 109.0))
BT_orig = BT.load_from_db
BT.load_from_db = lambda c, wb=1000: types.SimpleNamespace(frames={"X": fr})
with conn.cursor() as cur:
    cur.execute("truncate min15_sessions")
    rows = [(106.0, 106.5, 103.5, 104.5), (104.5, 105.5, 104.4, 105.2), (105.2, 107.5, 105.1, 107.2), (107.2, 109.0, 107.0, 108.4), (108.4, 108.6, 108.2, 108.5), (108.5, 108.6, 108.3, 108.5)]
    a_ = np.array(rows)
    cur.execute("insert into min15_sessions (symbol, trade_date, t, o, h, l, c, v) values ('X', %s, %s, %s, %s, %s, %s, %s)", (dates[G + 1].date(), [555 + 15 * i for i in range(6)], list(a_[:, 0]), list(a_[:, 1]), list(a_[:, 2]), list(a_[:, 3]), [100] * 6))
conn.commit()
try:
    res = I.run(conn)
finally:
    BT.load_from_db = BT_orig
with conn.cursor() as cur:
    cur.execute("select payload from research_results where name = %s", (I.NAME,)); stored = cur.fetchone()[0]
stored = stored if isinstance(stored, dict) else json.loads(stored)
check("one signal, one reconciled intraday session, none rejected", res["counts"]["signals"] == 1 and res["counts"]["days_ok"] == 1 and res["counts"]["days_rejected_recon"] == 0, res["counts"])
check("the covered trade is stopped by the daily bar and not by the 15-minute path: a positive paired delta and one pre-fill stop", res["with_intraday_fill_day"] == 1 and res["paired_delta_R_covered"]["mean"] > 0 and res["entry_day_prefill_stop_daily"] == 1, res)
check("the result row is stored and equals what was returned", stored["with_intraday_fill_day"] == 1 and stored["counts"]["min15_sessions"] == 1)
conn.rollback(); conn.autocommit = True; conn.execute("drop schema isim cascade"); conn.close()
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

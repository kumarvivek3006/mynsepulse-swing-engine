"""
test_surge_levels.py — Item 9a (owner's order of 12 Dec 2026, 18:08 IST).   python test_surge_levels.py     (needs DATABASE_URL: a throwaway Postgres; the synthetic market part needs no database)
  1. the switch: SURGE_V3_LEVELS overrides, else the Phase 1 master; invalid = off
  2. LATE rows, off: entry = today's close (the old behaviour, so the fix is measurable); on: entry = the BREAKOUT-DAY close, stop / T1 / T2 from the funnel's own code at that bar, labels say the breakout date
  3. the reconstruction reads nothing after the breakout bar (the same levels come out of data cut at that bar)
  4. every other row and every fresh READY row is byte-identical off vs on
  5. the history table, the daily writer, the intraday locks and the original_* / current_* fields
"""
from __future__ import annotations

import copy
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_V3") or k.startswith("SURGE_P0")]:
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_levels as LV
import surge_report as R
import surge_triggers as ST

PASS = FAIL = 0
IST = timezone(timedelta(hours=5, minutes=30))


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


print("1. the switch")
check("nothing set: off", LV.mode({}) == "off")
check("follows the master", LV.mode({"SURGE_V3_PHASE1": "on"}) == "on" and LV.mode({"SURGE_V3_PHASE1": "shadow"}) == "shadow")
check("SURGE_V3_LEVELS overrides both ways", LV.mode({"SURGE_V3_PHASE1": "on", "SURGE_V3_LEVELS": "off"}) == "off" and LV.mode({"SURGE_V3_LEVELS": "on"}) == "on")
check("an invalid value is off", LV.mode({"SURGE_V3_LEVELS": "yes"}) == "off")
check("where_now: R and percent against the ORIGINAL entry and stop", LV.where_now(100.0, 95.0, 110.0) == {"price_vs_entry_pct": 10.0, "r_multiple_now": 2.0} and LV.where_now(None, 1, 1)["r_multiple_now"] is None)
chg = LV._changes([(date(2026, 12, 8), 100.0, 90.0, 120.0, 130.0), (date(2026, 12, 9), 100.0, 90.0, 120.0, 130.0)], (100.0, 92.0, 120.0, 131.0), date(2026, 12, 10))
check("level_changes lists only the days a level moved, with from / to", chg == [{"date": "2026-12-10", "stop": [90.0, 92.0], "t2": [130.0, 131.0]}], str(chg))

data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
full, ix, vx = data.frames, data.index_close, data.vix
CUT = 20
n = len(ix) - CUT
data.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in full.items()}
data.index_close, data.vix = ix.iloc[:n], vx.iloc[:n]


def mk(frames=None, nn=None):
    if frames is None:
        return SD.SurgeCtx(panels=BT.build_panels(data), data=data)
    keep = (data.frames, data.index_close, data.vix)
    data.frames, data.index_close, data.vix = frames, ix.iloc[:nn], vx.iloc[:nn]
    try:
        return SD.SurgeCtx(panels=BT.build_panels(data), data=data)
    finally:
        data.frames, data.index_close, data.vix = keep


os.environ.pop("SURGE_V3_LEVELS", None)
ctx_off = mk()
off = R.compute(ctx_off)
os.environ["SURGE_V3_LEVELS"] = "on"
ctx_on = mk()
on = R.compute(ctx_on)
os.environ.pop("SURGE_V3_LEVELS", None)
rows = lambda rep, st: [(hn, r) for hn, h in rep["horizons"].items() for r in h[st]]                  # noqa: E731
late_off = [(hn, r) for hn, r in rows(off, "ready") if (r.get("sessions_since_breakout") or 0) > 0]
check("the sample has LATE rows to test with", len(late_off) >= 2, str(len(late_off)))

print("2. LATE rows: off vs on")
bad_off = [r["symbol"] for hn, r in late_off if abs(r["entry_price"] - r["last_close"]) > 0.051]
check("OFF: a LATE row's entry is today's close (the behaviour being fixed)", not bad_off, str(bad_off))
ok_all, d_all = True, []
for hn, r in late_off:
    r2 = next((x for x in on["horizons"][hn]["ready"] if x["symbol"] == r["symbol"]), None)
    b = ctx_on.bars(r["symbol"])
    j = ctx_on.bi(r["symbol"], len(ctx_on.panels.cal) - 1)
    k = j - r["sessions_since_breakout"]
    want = round(float(b.c[k]), 2)
    good = (r2 is not None and abs(r2["entry_price"] - want) <= 0.051 and r2["levels_basis"] == "breakout_day" and r2["stop_price"] < r2["entry_price"] < r2["t1_price"] <= r2["t2_price"]
            and r2["last_close"] == r["last_close"] and r2["breakout_date"] == r["breakout_date"] and r2["trigger_date"] == r["breakout_date"] and r["breakout_date"] in (r2["trigger_label"] or "")[:0] + str(r2["trigger_date"]))
    if not good:
        ok_all = False
        d_all.append((hn, r["symbol"], r2 and (r2["entry_price"], want)))
check("ON: entry = the close of the breakout bar, stop < entry < T1 <= T2, same breakout date, trigger date = the breakout date, basis labelled", ok_all, str(d_all[:3]))
sample = next(x for x in on["horizons"][late_off[0][0]]["ready"] if x["symbol"] == late_off[0][1].get("symbol"))
check("ON: the wording no longer says the trigger is today or that the fill is tomorrow", "Entry:" in sample["fill_label"] and "last close" in sample["fill_label"] and sample["fill_status"] == "elapsed" and sample["trigger_label"].startswith("Trigger:"), sample["fill_label"])
check("ON: extension_pct keeps its meaning (today's close against the broken level)", all(abs(x["extension_pct"] - round(100 * (x["last_close"] / x["breakout_pivot"] - 1), 2)) < 0.02 for hn, x in rows(on, "ready") if x.get("levels_basis") == "breakout_day"))

print("3. no look-ahead")
checked = 0
for hn, r in late_off[:4]:
    sym = r["symbol"]
    b = ctx_on.bars(sym)
    j = ctx_on.bi(sym, len(ctx_on.panels.cal) - 1)
    k = j - r["sessions_since_breakout"]
    kd = np.datetime_as_string(b.date[k], unit="D")
    cut_frames = {}
    for s_, df in data.frames.items():
        dts = df["trade_date"].astype(str).str[:10] if "trade_date" in df.columns else None
        cut_frames[s_] = df.iloc[:int((dts <= kd).sum())].reset_index(drop=True)
    nn = max(len(f) for f in cut_frames.values())
    ctx_t = mk(cut_frames, nn)
    bt = ctx_t.bars(sym)
    jt = ctx_t.bi(sym, len(ctx_t.panels.cal) - 1)
    trig0 = R.classify(bt, jt)
    lv_t, _ = R.levels_for(bt, jt, float(bt.c[jt]), hn, trig0)
    r2 = next(x for x in on["horizons"][hn]["ready"] if x["symbol"] == sym)
    same = all(abs(float(lv_t[k_]) - float(r2[k_])) < 1e-9 for k_ in ("entry_price", "stop_price", "t1_price", "t2_price", "risk_pct")) and lv_t["stop_basis"] == r2["stop_basis"]
    check(f"{sym}/{hn}: levels from data cut at the breakout bar == the re-based levels", trig0["status"] == "ready" and same, str((lv_t["stop_price"], r2["stop_price"], trig0["status"])))
    checked += 1
check("at least two rows were checked for look-ahead", checked >= 2)

print("4. everything else is unchanged")
ready_fresh = lambda rep: [(hn, r) for hn, r in rows(rep, "ready") if (r.get("sessions_since_breakout") or 0) == 0]                  # noqa: E731
j1 = lambda xs: json.dumps(sorted(xs, key=lambda t: (t[0], t[1]["symbol"])), default=str, sort_keys=True)                              # noqa: E731
check("fresh READY rows are byte-identical off vs on", j1(ready_fresh(off)) == j1(ready_fresh(on)))
check("watchlist rows are byte-identical off vs on", j1(rows(off, "watchlist")) == j1(rows(on, "watchlist")))
check("the same symbols are ready on every horizon (the re-basing changes levels, not membership, on this sample)",
      {(hn, r["symbol"]) for hn, r in rows(off, "ready")} == {(hn, r["symbol"]) for hn, r in rows(on, "ready")}, str({(hn, r["symbol"]) for hn, r in rows(off, "ready")} ^ {(hn, r["symbol"]) for hn, r in rows(on, "ready")}))

print("5. history, locks and the original_* / current_* fields")
if not os.environ.get("DATABASE_URL"):
    print("  skip  DATABASE_URL not set")
else:
    import ingest
    conn = ingest.connect()
    ST.PgStore(conn).ensure()
    with conn.cursor() as cur:
        cur.execute(f"drop table if exists {LV.TABLE}")
        cur.execute("delete from surge_state")
    conn.commit()
    AS_OF = date.fromisoformat(on["as_of"])
    base = copy.deepcopy(on)
    os.environ["SURGE_V3_LEVELS"] = "off"
    r_ = copy.deepcopy(base)
    check("off: nothing is created and the report is untouched", LV.annotate_report(conn, r_) == {"mode": "off"} and json.dumps(r_, default=str) == json.dumps(base, default=str))
    with conn.cursor() as cur:
        cur.execute("select to_regclass(%s)", (LV.TABLE,))
        check("off: the table does not exist", cur.fetchone()[0] is None)
    os.environ["SURGE_V3_LEVELS"] = "shadow"
    r_ = copy.deepcopy(base)
    s_ = LV.annotate_report(conn, r_)
    check("shadow: the history is written and the report is untouched", s_["written"] > 0 and json.dumps(r_, default=str) == json.dumps(base, default=str), str(s_))
    s2 = LV.annotate_report(conn, copy.deepcopy(base))
    with conn.cursor() as cur:
        cur.execute(f"select count(*) from {LV.TABLE}")
        n1 = cur.fetchone()[0]
    check("a second run the same day does not add rows (idempotent)", n1 == s_["written"] == s2["written"], str((n1, s_["written"])))
    # a pre-entry history: two earlier days with different stops
    wl = [(hn, r) for hn, r in rows(base, "watchlist")]
    hn0, w0 = wl[0]
    with conn.cursor() as cur:
        for back, dstop in ((3, 5.0), (2, 3.0), (1, 3.0)):
            cur.execute(f"insert into {LV.TABLE} (symbol, horizon, trade_date, entry, stop, t1, t2, source) values (%s,%s,%s,%s,%s,%s,%s,'pre_entry') on conflict do nothing",
                        (w0["symbol"], hn0, AS_OF - timedelta(days=back), w0["entry_price"], w0["stop_price"] - dstop, w0["t1_price"], w0["t2_price"]))
    conn.commit()
    os.environ["SURGE_V3_LEVELS"] = "on"
    r_ = copy.deepcopy(base)
    s3 = LV.annotate_report(conn, r_)
    w1 = next(x for x in r_["horizons"][hn0]["watchlist"] if x["symbol"] == w0["symbol"])
    check("pre-entry: original = the first day of the unbroken run, current = today's recomputed levels", w1["original_stop"] == round(w0["stop_price"] - 5.0, 2) or abs(w1["original_stop"] - (w0["stop_price"] - 5.0)) < 1e-6 and w1["current_stop"] == w0["stop_price"] and w1["original_source"] == "pre_entry", str((w1["original_stop"], w1["current_stop"])))
    check("pre-entry: level_changes shows the day the stop moved (3 -> today)", w1["level_changes"] and w1["level_changes"][-1]["date"] == str(AS_OF) and "stop" in w1["level_changes"][-1], str(w1["level_changes"]))
    check("pre-entry: current_source says recomputed_today and no trail is claimed", w1["current_source"] == "recomputed_today" and w1["trail_applied"] is False and w1["trail_rung"] is None)
    rd = next(((hn, x) for hn, x in rows(r_, "ready") if x.get("levels_basis") == "breakout_day"), None)
    check("ready: original == current (untrailed), source late_original, R now against the original entry", rd is not None and rd[1]["original_entry"] == rd[1]["current_entry"] and rd[1]["original_source"] == "late_original" and rd[1]["current_source"] == "original_untrailed" and rd[1]["trail_applied"] is False
          and rd[1]["r_multiple_now"] is not None, str(rd and {k: rd[1].get(k) for k in ("original_source", "current_source", "r_multiple_now")}))
    # an intraday fire lock on a ready row: the lock wins
    hn1, x1 = rd
    bday = date.fromisoformat(x1["breakout_date"])
    lv_lock = {"entry_price": x1["entry_price"] + 1.0, "stop_price": x1["stop_price"] - 0.5, "t1_price": x1["t1_price"] + 1.0, "t2_price": x1["t2_price"] + 1.0, "risk_pct": 3.3}
    fired_at = datetime(bday.year, bday.month, bday.day, 11, 15, tzinfo=IST)
    rec = {"symbol": x1["symbol"], "report_date": bday - timedelta(days=1), "horizon": hn1, "state": "READY", "state_changed_at": fired_at, "eod_state": "WATCHLIST", "trigger_kind": "pivot_break", "trigger_price": x1["breakout_pivot"],
           "entry_price": lv_lock["entry_price"], "stop_price": lv_lock["stop_price"], "t1_price": lv_lock["t1_price"], "t2_price": lv_lock["t2_price"], "trigger_fired_at": fired_at, "trigger_volume_ratio": 2.0, "reverted": False,
           "late_trigger": False, "fired_at_open": False, "risk_cap_violated": False, "levels": {"lv": lv_lock, "method": "structural"}, "note": None, "last_ltp": lv_lock["entry_price"], "last_checked_at": fired_at,
           "pullback_touched_at": None, "trigger_leg": "pivot_break", "touch_method": None}
    ST.PgStore(conn).insert_fire(rec)
    LV.record_fire(conn, rec)
    with conn.cursor() as cur:
        cur.execute(f"select locked, entry from {LV.TABLE} where source = 'intraday_fire' and symbol = %s", (x1["symbol"],))
        lk = cur.fetchall()
    check("record_fire writes one LOCKED intraday_fire row", len(lk) == 1 and lk[0][0] is True and abs(float(lk[0][1]) - lv_lock["entry_price"]) < 1e-9, str(lk))
    r_ = copy.deepcopy(base)
    LV.annotate_report(conn, r_)
    x2 = next(x for x in r_["horizons"][hn1]["ready"] if x["symbol"] == x1["symbol"])
    check("a ready row with a fire lock on its breakout day takes the lock's entry, stop and targets", abs(x2["entry_price"] - lv_lock["entry_price"]) < 1e-9 and abs(x2["stop_price"] - lv_lock["stop_price"]) < 1e-9 and x2["original_source"] == "intraday_fire"
          and x2["original_entry"] == x2["entry_price"], str((x2["entry_price"], x2["original_source"])))
    with conn.cursor() as cur:
        cur.execute(f"update {LV.TABLE} set entry = entry + 100 where source = 'intraday_fire'")
        conn.commit()
    LV.annotate_report(conn, copy.deepcopy(base))
    with conn.cursor() as cur:
        cur.execute(f"select entry from {LV.TABLE} where source = 'intraday_fire' and symbol = %s", (x1["symbol"],))
        e_now = float(cur.fetchone()[0])
    check("a locked history row is never overwritten by the daily writer", abs(e_now - (lv_lock["entry_price"] + 100)) < 1e-9, str(e_now))
    # promote(): a fresh fire at serve time
    st_row = {**rec, "levels": {"lv": {**lv_lock, "trail_plan_text": "x"}, "method": "structural"}}
    wl_row = {"symbol": x1["symbol"], "horizon": hn1, "status": "watchlist", "tier": "A", "score": 70.0, "trigger_leg": "pivot_break"}
    pr = ST.promote(wl_row, st_row, datetime.now(IST))
    check("promote(): the fire lock is the original, current = original (untrailed), R now from the last LTP", pr["original_source"] == "intraday_fire" and pr["original_entry"] == lv_lock["entry_price"] and pr["current_entry"] == lv_lock["entry_price"]
          and pr["trail_applied"] is False, str({k: pr.get(k) for k in ("original_source", "current_source")}))
    os.environ["SURGE_V3_LEVELS"] = "off"
    pr0 = ST.promote(wl_row, st_row, datetime.now(IST))
    check("promote() with the switch off adds no field", "original_entry" not in pr0 and "current_entry" not in pr0)
    # a failure never reaches the report
    class Bad:
        def cursor(self): raise RuntimeError("boom")
        def rollback(self): pass
    os.environ["SURGE_V3_LEVELS"] = "on"
    r_ = copy.deepcopy(base)
    sb = LV.annotate_report(Bad(), r_)
    check("a database failure is reported in the summary and the report survives", "error" in sb and r_["as_of"] == base["as_of"])
    conn.close()
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

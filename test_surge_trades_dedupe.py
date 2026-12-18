"""
test_surge_trades_dedupe.py — owner's rulings of 19 Dec 2026 (00:27 IST): issues 58 and 59.   DATABASE_URL=<throwaway Postgres> python test_surge_trades_dedupe.py
  1. a fire on a size-0 row opens NO trade (activity row instead); unknown size still opens one; SURGE_TRADES_SKIP_ZERO_SIZE=off restores the old behaviour
  2. one open algorithmic trade per symbol and horizon: a fresh trigger is logged on the open trade and in the activity table, no second trade; a "your trade" row does not count;
     SURGE_TRADES_ONE_OPEN=off restores the old behaviour; a closed trade allows a re-entry
  3. cleanup: size-0 open trades close `size_zero_not_tradeable`, second open trades close `duplicate_superseded` (earliest kept), history and events kept, closed_r NULL, idempotent,
     user trades untouched, dry run writes nothing, the daily update_all enforces it too
  4. the read side carries the activity feed
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_")]:
    os.environ.pop(k, None)
import surge_trades as TR

PASS = FAIL = 0
IST = timezone(timedelta(hours=5, minutes=30))


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


check("flags: on by default, off values turn them off, an invalid value is on", TR.skip_zero_size() and TR.one_open_per_horizon()
      and not TR._flag("X", {"X": "off"}) and not TR._flag("X", {"X": "0"}) and TR._flag("X", {"X": "banana"}) and TR._flag("X", {}))

if not os.environ.get("DATABASE_URL"):
    print("  skip  DATABASE_URL not set")
else:
    import ingest
    import surge_report as R
    conn = ingest.connect()
    with conn.cursor() as cur:
        for t in (TR.TE, TR.ACT, TR.T):
            cur.execute(f"drop table if exists {t}")
    conn.commit()
    TR._ensured.clear()
    os.environ["SURGE_V3_TRADES"] = "shadow"
    now = datetime(2026, 12, 18, 11, 0, tzinfo=IST)

    def rep(rows):
        return {"as_of": "2026-12-18", "horizons": {"near": {"ready": rows, "watchlist": []}, "medium": {"ready": [], "watchlist": []}, "long": {"ready": [], "watchlist": []}}}

    def rec(sym, hz, day=date(2026, 12, 18), entry=100.0):
        return {"symbol": sym, "report_date": day, "horizon": hz, "entry_price": entry, "stop_price": entry * 0.95, "t1_price": entry * 1.1, "t2_price": entry * 1.2,
                "trigger_fired_at": datetime(day.year, day.month, day.day, 11, 0, tzinfo=IST), "levels": {"lv": {"time_stop_sessions": 40}}}

    def count(where="true"):
        with conn.cursor() as cur:
            cur.execute(f"select count(*) from {TR.T} where {where}")
            return cur.fetchone()[0]

    R_read = R.read_latest
    try:
        R.read_latest = lambda c: rep([{"symbol": "ZERO", "horizon": "near", "tier": "C", "size_multiple": 0.0}, {"symbol": "SIZED", "horizon": "near", "tier": "B", "size_multiple": 0.5},
                                       {"symbol": "NOSIZE", "horizon": "near", "tier": "B"}])
        # 1 -- size 0
        check("a fire on a size-0 row opens no trade", TR.register_fire(conn, rec("ZERO", "near")) is None and count("symbol = 'ZERO'") == 0)
        with conn.cursor() as cur:
            cur.execute(f"select kind, trade_id, price from {TR.ACT} where symbol = 'ZERO'")
            a = cur.fetchall()
        check("... and leaves an activity row (zero_size_fire_not_traded)", len(a) == 1 and a[0][0] == "zero_size_fire_not_traded" and a[0][1] is None and float(a[0][2]) == 100.0, str(a))
        check("the same fire twice leaves one activity row", TR.register_fire(conn, rec("ZERO", "near")) is None and count("symbol = 'ZERO'") == 0)
        with conn.cursor() as cur:
            cur.execute(f"select count(*) from {TR.ACT} where symbol = 'ZERO'")
            check("... (one row, not two)", cur.fetchone()[0] == 1)
        check("a sized row opens a trade", TR.register_fire(conn, rec("SIZED", "near")) is not None)
        check("a row with no size in the report opens a trade (unknown is not zero)", TR.register_fire(conn, rec("NOSIZE", "near")) is not None)
        os.environ["SURGE_TRADES_SKIP_ZERO_SIZE"] = "off"
        check("SKIP_ZERO_SIZE=off: the old behaviour (a trade opens on a size-0 row)", TR.register_fire(conn, rec("ZERO", "near", day=date(2026, 12, 17))) is not None)
        os.environ.pop("SURGE_TRADES_SKIP_ZERO_SIZE")
        # 2 -- one open per symbol + horizon
        first = TR.register_fire(conn, rec("SIZED", "medium", day=date(2026, 12, 15)))
        check("a first trade on SIZED/medium opens", first is not None)
        again = TR.register_fire(conn, rec("SIZED", "medium", day=date(2026, 12, 18), entry=110.0))
        check("a fresh trigger on the same symbol and horizon opens NO second trade", again is None and count("symbol = 'SIZED' and horizon = 'medium' and origin = 'auto'") == 1)
        with conn.cursor() as cur:
            cur.execute(f"select kind, price, note, trade_id from {TR.ACT} where symbol = 'SIZED' and horizon = 'medium'")
            ign = cur.fetchall()
            cur.execute(f"select kind, price, note from {TR.TE} where trade_id = %s and kind = 'trigger_ignored_already_active'", (first,))
            ev = cur.fetchall()
        check("... the ignored trigger is an activity row AND an event on the open trade, with the fresh price", len(ign) == 1 and ign[0][3] == first and float(ign[0][1]) == 110.0 and len(ev) == 1 and "re-entry" in ev[0][2], str((ign, ev)))
        check("the same ignored trigger twice adds nothing", TR.register_fire(conn, rec("SIZED", "medium", day=date(2026, 12, 18), entry=110.0)) is None)
        check("another horizon of the same symbol is independent", TR.register_fire(conn, rec("SIZED", "long", day=date(2026, 12, 18))) is not None)
        os.environ["SURGE_TRADES_ONE_OPEN"] = "off"
        check("ONE_OPEN=off: the old behaviour (a second open trade)", TR.register_fire(conn, rec("SIZED", "medium", day=date(2026, 12, 17), entry=105.0)) is not None)
        os.environ.pop("SURGE_TRADES_ONE_OPEN")
        with conn.cursor() as cur:
            cur.execute(f"update {TR.T} set state = 'CLOSED', exit_date = '2026-12-19', exit_reason = 'stop' where symbol = 'SIZED' and horizon = 'medium'")
        conn.commit()
        check("after the trade is closed a re-entry is allowed", TR.register_fire(conn, rec("SIZED", "medium", day=date(2026, 12, 22), entry=120.0)) is not None)
        # a user trade does not block / is not touched
        with conn.cursor() as cur:
            cur.execute(f"insert into {TR.T} (origin, symbol, horizon, signal_key, entry_date, entry_price, initial_stop, r_unit, current_stop, time_stop_sessions, last_bar_date, variant) values ('user','USR','near','u1','2026-12-10',100,95,5,95,40,'2026-12-10','{{}}'::jsonb)")
        conn.commit()
        R.read_latest = lambda c: rep([{"symbol": "USR", "horizon": "near", "tier": "B", "size_multiple": 0.5}])
        check("an open 'your trade' does not block the algorithmic trade", TR.register_fire(conn, rec("USR", "near")) is not None)
    finally:
        R.read_latest = R_read

    # 3 -- cleanup on a hand-built legacy book
    with conn.cursor() as cur:
        for t in (TR.TE, TR.ACT, TR.T):
            cur.execute(f"delete from {t}")
        def ins(sym, hz, day, size, key, origin="auto"):
            snap = "null" if size is None else f"'{{\"size_multiple\": {size}}}'::jsonb"
            cur.execute(f"insert into {TR.T} (origin, symbol, horizon, signal_key, entry_date, entry_price, initial_stop, r_unit, current_stop, time_stop_sessions, last_bar_date, variant, signal_snapshot) "
                        f"values (%s,%s,%s,%s,%s,100,95,5,95,40,%s,'{{}}'::jsonb,{snap}) returning id", (origin, sym, hz, key, day, day))
            return cur.fetchone()[0]
        ids = {"b15n": ins("BIO", "near", "2026-12-15", 0.25, "k1"), "b18n": ins("BIO", "near", "2026-12-18", 0.0, "k2"), "b18m": ins("BIO", "medium", "2026-12-18", 0.0, "k3"),
               "b15m": ins("BIO", "medium", "2026-12-15", 0.25, "k4"), "d1": ins("DUP", "near", "2026-12-14", 0.5, "k5"), "d2": ins("DUP", "near", "2026-12-16", 0.5, "k6"), "d3": ins("DUP", "near", "2026-12-17", 0.5, "k7"),
               "ok": ins("OK", "long", "2026-12-16", None, "k8"), "usr0": ins("USR", "near", "2026-12-16", 0.0, "k9", "user")}
    conn.commit()
    dry = TR.cleanup(conn, today=date(2026, 12, 19), dry_run=True)
    check("dry run: reports the lists and writes nothing", dry["before"] == {"open_auto": 8, "size_zero": 2, "duplicates": 2, "symbol_horizons_with_duplicates": 1} and count("state = 'ACTIVE'") == 9 and len(dry["closed"]) == 4, str(dry["before"]))
    out = TR.cleanup(conn, today=date(2026, 12, 19))
    check("cleanup: counts before / after", out["before"]["open_auto"] == 8 and out["after"] == {"open_auto": 4, "size_zero": 0, "duplicates": 0}, str(out))
    with conn.cursor() as cur:
        cur.execute(f"select id, state, exit_reason, closed_r, exit_price, exit_date from {TR.T} order by id")
        st = {r[0]: r for r in cur.fetchall()}
    check("size-0 trades closed size_zero_not_tradeable (BIO 18 Dec near and medium)", st[ids["b18n"]][1:3] == ("CLOSED", "size_zero_not_tradeable") and st[ids["b18m"]][2] == "size_zero_not_tradeable")
    check("the earliest of the duplicates stays open, the others are duplicate_superseded", st[ids["d1"]][1] == "ACTIVE" and st[ids["d2"]][2] == "duplicate_superseded" and st[ids["d3"]][2] == "duplicate_superseded")
    check("closed rows carry no R and no exit price (never an outcome); the exit date is the cleanup day", all(st[ids[k]][3] is None and st[ids[k]][4] is None and str(st[ids[k]][5]) == "2026-12-19" for k in ("b18n", "b18m", "d2", "d3")))
    check("the sized trades, the unknown-size trade and the user trade are untouched", all(st[ids[k]][1] == "ACTIVE" for k in ("b15n", "b15m", "d1", "ok", "usr0")))
    with conn.cursor() as cur:
        cur.execute(f"select count(*) from {TR.TE} where kind = 'cleanup_closed'")
        check("history kept: one cleanup event per closed trade, no row deleted", cur.fetchone()[0] == 4 and count() == 9)
    again = TR.cleanup(conn, today=date(2026, 12, 19))
    check("idempotent: a second run finds nothing", again["closed"] == [] and again["before"]["size_zero"] == 0 and again["before"]["duplicates"] == 0)
    # the daily update_all enforces it too
    with conn.cursor() as cur:
        ins2 = ins("BIO2", "near", "2026-12-18", 0.0, "k10")
    conn.commit()
    TR.update_all(conn, today=date(2026, 12, 19))
    with conn.cursor() as cur:
        cur.execute(f"select state, exit_reason from {TR.T} where id = %s", (ins2,))
        check("update_all runs the cleanup first", cur.fetchone() == ("CLOSED", "size_zero_not_tradeable"))
    # 4 -- the read side
    TR._log_activity(conn, date(2026, 12, 18), "ZZ", "near", "zero_size_fire_not_traded", "ZZ|near|x", 50.0, None, "n")
    out = TR.read_trades(conn, now=datetime(2026, 12, 19, 12, 0, tzinfo=IST))
    check("read_trades carries the activity feed", any(a["symbol"] == "ZZ" and a["kind"] == "zero_size_fire_not_traded" and a["price"] == 50.0 for a in out["activity"]))
    check("closed cleanup rows are listed with their reason (history), no R", any(t["exit_reason"] == "duplicate_superseded" and t["closed_r"] is None for t in out["trades"]))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

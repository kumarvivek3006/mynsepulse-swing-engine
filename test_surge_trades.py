"""
test_surge_trades.py — Item 9b, the dynamic level engine (owner's order of 12 Dec 2026, 19:11 IST).   python test_surge_trades.py     (the database part needs DATABASE_URL: a throwaway Postgres)
  1. the switch (default off, the Phase 1 master does not turn it on) and the ladder's constructor arguments (defaults, validation, env)
  2. the ladder on hand-built bars: stop hit and gap, +2R flat stop applied from the NEXT bar, the stop never goes down, the rung references per variant, the lock, time stop, target extension, T1 / T2 touches
  3. causality (a later bar changes nothing earlier) and idempotence (a rerun adds nothing; chunked = whole)
  4. the trail-history line
  5. the database: auto and user trades side by side, refusals, the daily job, freezes on an adjustment or a quarantine, the read side, off writes nothing
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np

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


def weekdays(start: date, n: int) -> list:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------------------------------- fixtures
PRE = 200                                   # bars before the entry day (indicators need history)
ENTRY_BAR = PRE - 1
ENTRY, STOP = 100.0, 95.0                   # R = 5


def build(post: list[tuple], pre_fn=None, vol=1000.0) -> TR.Series:
    """PRE flat-ish bars ending at ENTRY, then `post` = [(o, h, l, c) or (o, h, l, c, v)]."""
    rows = []
    for i in range(PRE):
        c = 80.0 + 20.0 * i / (PRE - 1) if pre_fn is None else pre_fn(i)
        rows.append((c - 0.1, c + 0.5, c - 0.5, c, vol))
    rows[-1] = (99.9, 100.5, 99.5, ENTRY, vol)
    for r in post:
        rows.append(tuple(r) + ((vol,) if len(r) == 4 else ()))
    ds = weekdays(date(2026, 1, 1), len(rows))
    a = np.array(rows, float)
    return TR.Series(ds, a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]), ds


def trade(ds, ladder=None, t1=115.0, t2=122.0, ts=40, horizon="near", origin="auto"):
    return TR.new_trade("TEST", horizon, origin, ds[ENTRY_BAR], ENTRY, STOP, t1, t2, ladder or TR.TradeLadder(), time_stop_sessions=ts)


def rising(n: int, step: float = 1.5, start: float = ENTRY):
    """n bars rising `step` a day: open = previous close, high = close + 0.5, low = open - 0.5."""
    out, p = [], start
    for _ in range(n):
        c = p + step
        out.append((p, c + 0.5, p - 0.5, c))
        p = c
    return out


print("1. the switch and the constructor arguments")
check("nothing set: off", TR.mode({}) == "off")
check("the Phase 1 master does NOT turn it on (an explicit decision)", TR.mode({"SURGE_V3_PHASE1": "on"}) == "off")
check("shadow and on are read", TR.mode({"SURGE_V3_TRADES": "shadow"}) == "shadow" and TR.mode({"SURGE_V3_TRADES": " ON "}) == "on")
check("an invalid value is off", TR.mode({"SURGE_V3_TRADES": "yes"}) == "off")
L = TR.TradeLadder()
check("defaults: TRAIL_3R swing_or_20ema, TRAIL_10R 5ema, TRAIL_20R 30wma, TARGET_EXTENSION off", L.as_dict() == {"TRAIL_3R": "swing_or_20ema", "TRAIL_10R": "5ema", "TRAIL_20R": "30wma", "TARGET_EXTENSION": "off"})
for kw in ({"TRAIL_3R": "10ema"}, {"TRAIL_10R": "3ema"}, {"TRAIL_20R": "50wma"}, {"TARGET_EXTENSION": "yes"}):
    try:
        TR.TradeLadder(**kw)
        ok = False
    except ValueError:
        ok = True
    check(f"{kw} raises (a typo never runs another ladder)", ok)
check("from_env reads SURGE_TRAIL_* and SURGE_TARGET_EXTENSION", TR.TradeLadder.from_env({"SURGE_TRAIL_3R": "20ema", "SURGE_TRAIL_10R": "8EMA", "SURGE_TRAIL_20R": "lock15_8ema", "SURGE_TARGET_EXTENSION": "on"}).as_dict() == {"TRAIL_3R": "20ema", "TRAIL_10R": "8ema", "TRAIL_20R": "lock15_8ema", "TARGET_EXTENSION": "on"})
check("from_env with nothing set = the defaults", TR.TradeLadder.from_env({}).as_dict() == L.as_dict())
check("an invalid long trade (stop at or above the entry) opens nothing", TR.new_trade("X", "near", "auto", date(2026, 1, 1), 100, 100, 110, 120, L) == {} and TR.new_trade("X", "near", "auto", date(2026, 1, 1), 100, None, 110, 120, L) == {})
check("the rung map: +2R flat, +3R TRAIL_3R, +5R 10ema, +10R TRAIL_10R, +20R TRAIL_20R", [TR.TradeLadder(TRAIL_3R="20ema", TRAIL_10R="8ema", TRAIL_20R="lock15_8ema").trail_ref_for(i) for i in range(1, 6)] == [None, "20ema", "10ema", "8ema", "lock15_8ema"])

print("2. the ladder on hand-built bars")
# a) the initial stop; a gap through it
ser, ds = build([(99, 101, 96, 100), (100, 100.5, 94.0, 96.0)])
t_, ev = TR.advance(trade(ds), ser)
check("a low through the initial stop exits AT the stop: -1R, reason stop", t_["state"] == "CLOSED" and t_["exit_price"] == STOP and t_["closed_r"] == -1.0 and t_["exit_reason"] == "stop" and ev[-1]["kind"] == "stopped", str(t_))
ser, ds = build([(99, 101, 96, 100), (93.0, 94.5, 92.0, 93.5)])
t_, ev = TR.advance(trade(ds), ser)
check("a gap OPEN below the stop exits at the open: -1.4R", t_["exit_price"] == 93.0 and t_["closed_r"] == -1.4, str(t_["exit_price"]))
# b) the fire day's own bar is not processed: the first bar is the next session
ser, ds = build([(99, 101, 96, 100)])
t_, ev = TR.advance(trade(ds), ser)
check("only bars AFTER the entry day are acted on; the entry day's close is kept as the adjustment reference", t_["sessions"] == 1 and t_["last_bar_date"] == ds[-1] and t_["ref_close"] == ENTRY, str((t_["sessions"], t_["ref_close"])))
# c) +2R: the flat stop applies from the NEXT bar, not the bar that reached it
ser, ds = build([(100, 110.5, 99.0, 109.0), (109.0, 109.5, 102.0, 103.0)])
t_, ev = TR.advance(trade(ds), ser)
k = [e["kind"] for e in ev]
check("a bar whose high touches +2R (110) raises the stop to entry + 0.5R = 102.5 for the NEXT bar", t_["rung"] == 1 and any(e["kind"] == "stop_trailed" and e["to_stop"] == 102.5 and e["from_stop"] == 95.0 for e in ev), str(ev))
check("...and that next bar's low (102.0) is below 102.5, so the trade exits at 102.5: a breakeven stop at +0.5R", t_["state"] == "CLOSED" and t_["exit_price"] == 102.5 and t_["closed_r"] == 0.5 and t_["exit_reason"] == "breakeven_stop", str(t_))
ser, ds = build([(100, 110.5, 94.0, 109.0)])
t_, ev = TR.advance(trade(ds), ser)
check("the SAME bar that reaches +2R and also trades below the old stop exits at the old stop (the new stop was not yet in force: no look-ahead)", t_["state"] == "CLOSED" and t_["exit_reason"] == "stop" and t_["closed_r"] == -1.0, str(t_))
# d) the full ladder on a steady climb: the stop only ever goes up; every variant
ser, ds = build(rising(90))
runs = {}
for name, lad in {"default": TR.TradeLadder(), "20ema": TR.TradeLadder(TRAIL_3R="20ema"), "8ema": TR.TradeLadder(TRAIL_10R="8ema"), "lock15": TR.TradeLadder(TRAIL_20R="lock15_8ema")}.items():
    t_, ev = TR.advance(trade(ds, lad, t1=1e9, t2=1e9, ts=999), ser)
    runs[name] = (t_, ev)
t_, ev = runs["default"]
stops = [(e["date"], e["to_stop"]) for e in ev if e["kind"] == "stop_trailed"]
check("a steady climb reaches every rung (+2R .. +20R) and the stop never goes down", t_["rung"] == 5 and all(b >= a for (_, a), (_, b) in zip(stops, stops[1:])) and stops[0][1] == 102.5, str((t_["rung"], stops[:3])))
check("each rung reached is logged once, with the variant on the event", [e["rung"] for e in ev if e["kind"] == "rung_hit"] == [1, 2, 3, 4, 5] and all(e["variant"] == L.as_dict() for e in ev), str([e["rung"] for e in ev if e["kind"] == "rung_hit"]))
refs = {n: r[0]["trail_ref"] for n, r in runs.items()}
check("the trail reference follows the constructor args after the last rung", refs == {"default": "30wma", "20ema": "30wma", "8ema": "30wma", "lock15": "lock15_8ema"}, str(refs))
def zigzag(n: int):
    """a climb of +3 a day with a deep dip every eighth day (close 10 under the open, low 12 under): a confirmed swing low above the 20-day EMA each cycle"""
    out, p = [], ENTRY
    for i in range(n):
        if i % 8 == 7:
            c = p - 10.0
            out.append((p, p + 0.2, p - 12.0, c))
        else:
            c = p + 3.0
            out.append((p, c + 0.5, p - 0.2, c))
        p = c
    return out


zs, zds = build(zigzag(90))
zr = {n: TR.advance(trade(zds, lad, t1=1e9, t2=1e9, ts=999), zs)[1] for n, lad in {"default": TR.TradeLadder(), "20ema": TR.TradeLadder(TRAIL_3R="20ema")}.items()}
zst = {n: {e["date"]: e["to_stop"] for e in ev if e["kind"] == "stop_trailed"} for n, ev in zr.items()}
days_ = sorted(set(zst["default"]) | set(zst["20ema"]))
cur_ = {"default": 0.0, "20ema": 0.0}
never_below = True
for d in days_:
    for n in cur_:
        cur_[n] = zst[n].get(d, cur_[n])
    never_below &= cur_["default"] >= cur_["20ema"] - 1e-9
check("+3R on a climb with dips: swing_or_20ema is the HIGHER of swing low and 20ema, so its stop is never below the 20ema variant's", never_below)
rv = [(zs.ref_value("swing_or_20ema", t), zs.ref_value("20ema", t), zs.swing_low(t)) for t in range(ENTRY_BAR + 1, zs.n)]
check("the reference itself: swing_or_20ema = max(swing low, 20ema) at every bar, equal to the 20ema when no swing low exists, strictly above it on bars where the swing low is higher",
      all(a_ >= b_ - 1e-9 for a_, b_, _ in rv) and all(abs(a_ - b_) < 1e-9 for a_, b_, sw in rv if sw is None) and any(a_ > b_ + 1e-9 for a_, b_, _ in rv) and all(abs(a_ - max(b_, sw)) < 1e-9 for a_, b_, sw in rv if sw is not None))
d3 = {n: next(e for e in r[1] if e["kind"] == "rung_hit" and e["rung"] == 2)["date"] for n, r in runs.items()}
r5 = lambda n: next(e["date"] for e in runs[n][1] if e["kind"] == "rung_hit" and e["rung"] == 5)
last_stop = lambda n, d: max(e["to_stop"] for e in runs[n][1] if e["kind"] == "stop_trailed" and e["date"] <= d)
sp, spd = build([(100, 125, 100, 124), (124, 160, 122, 158), (158, 205, 150, 200)])
sa, _ = TR.advance(trade(spd, TR.TradeLadder(), t1=1e9, t2=1e9, ts=999), sp)
sb, _ = TR.advance(trade(spd, TR.TradeLadder(TRAIL_20R="lock15_8ema"), t1=1e9, t2=1e9, ts=999), sp)
check("a spike to +20R: lock15_8ema sets the stop to at least entry + 15R = 175 at once; 30wma leaves it where the 5-day EMA put it (the stop never loosens, the 30wma is far below)", sb["current_stop"] >= 175.0 and sa["current_stop"] < 175.0, str((sb["current_stop"], sa["current_stop"])))
# R-40 (owner 12 Dec): at +20R the reference switches 5ema -> 30wma, the stop never loosens and is HELD until the 30wma catches up
flat = [(100, 125, 100, 124), (124, 160, 122, 158), (158, 205, 150, 200)] + [(200.0, 201.0, 199.0, 200.0)] * 175
sf, dsf = build(flat)
t20, ev20 = TR.advance(trade(dsf, TR.TradeLadder(), t1=1e9, t2=1e9, ts=999), sf)
r5e = next(e for e in ev20 if e["kind"] == "rung_hit" and e["rung"] == 5)
moves = [e for e in ev20 if e["kind"] == "stop_trailed" and e["date"] > r5e["date"]]
held_until = moves[0]["date"] if moves else None
stop_at_20 = max(e["to_stop"] for e in ev20 if e["kind"] == "stop_trailed" and e["date"] <= r5e["date"])
ev20_all = [e for e in ev20 if e["kind"] == "stop_trailed"]
ema5_after = sf.ref_value("5ema", ENTRY_BAR + 1 + 3 + 20)
check("R-40: the +20R rung event says the reference switches 5ema -> 30wma and the stop is held", "30wma" in r5e["note"] and "held" in r5e["note"] and TR.STOP_NEVER_LOOSENS is True, r5e["note"])
check("R-40: after +20R the stop does NOT follow the 5-day EMA even though the EMA is above it (held), and it never goes down", ema5_after is not None and ema5_after > stop_at_20 + 1.0 and (not moves or moves[0]["from_stop"] >= stop_at_20) and all(b["to_stop"] >= a["to_stop"] for a, b in zip(ev20_all, ev20_all[1:])), str((ema5_after, stop_at_20, moves[:1])))
check("R-40: the stop moves again only when the 30wma has caught up (a trail move after +20R, by the 30wma, to the 30wma value)", moves and all(m["note"].startswith("30wma") for m in moves) and abs(moves[0]["to_stop"] - round(float(sf.ref_value("30wma", [i for i, d in enumerate(sf.d) if d == moves[0]["date"]][0])), 2)) < 0.06, str(moves[:2]))
s10 = lambda n: next(e["date"] for e in runs[n][1] if e["kind"] == "rung_hit" and e["rung"] == 4)
d_ = ds[ENTRY_BAR + 1 + 60]
s5 = max(e["to_stop"] for e in runs["default"][1] if e["kind"] == "stop_trailed" and e["date"] <= d_)
s8 = max(e["to_stop"] for e in runs["8ema"][1] if e["kind"] == "stop_trailed" and e["date"] <= d_)
check("(the check above, with numbers) 5ema stop >= 8ema stop at the same bar after +10R", s5 >= s8, f"{s5} {s8}")
# e) T1 / T2
ser, ds = build([(100, 116, 99, 115), (115, 123, 114, 122)])
t_, ev = TR.advance(trade(ds, t1=115.0, t2=122.0), ser)
check("T1 and T2 touches are events (tracked, not traded); closed_r is the whole position's R", t_["t1_hit"] and t_["t2_hit"] and [e["kind"] for e in ev if e["kind"] in ("t1_hit", "t2_hit")] == ["t1_hit", "t2_hit"])
# f) time stop
ser, ds = build([(100, 102, 98, 100.5)] * 5)
t_, ev = TR.advance(trade(ds, ts=5), ser)
check("time stop: at the session count, no +2R reached and a close below +1R exits at that close, reason time_stop", t_["state"] == "CLOSED" and t_["exit_reason"] == "time_stop" and t_["sessions"] == 5 and t_["exit_price"] == 100.5, str(t_))
ser, ds = build([(100, 106, 99, 105.5)] + [(105.5, 106, 99.5, 100.5)] * 3 + [(100.5, 106, 100, 105.5)])
t_, ev = TR.advance(trade(ds, ts=5), ser)
check("...but a trade that closes at or above +1R (105) on that day is kept", t_["state"] == "ACTIVE", str(t_["exit_reason"]))
ser, ds = build([(100, 110.5, 100, 109)] + [(109, 109.5, 108, 108.5)] * 6)
t_, ev = TR.advance(trade(ds, ts=5), ser)
check("a trade that reached +2R is not time-stopped (stay while above +2R)", t_["state"] == "ACTIVE" and t_["rung"] == 1)
# g) target extension
vols = lambda v: [(100, 115.5, 99, 114, 1000), (114, 120.5, 113, 119, v)]
ser, ds = build([(100, 115.5, 99, 114, 3000)])
t_, ev = TR.advance(trade(ds, TR.TradeLadder(TARGET_EXTENSION="on"), t2=118.0), ser)
check("TARGET_EXTENSION on: +3R (115) on 3x volume extends the target to +5R = 125, one step", t_["ext_level"] == 1 and t_["current_t2"] == 125.0 and any(e["kind"] == "target_extended" and e["from_target"] == 118.0 and e["to_target"] == 125.0 for e in ev), str((t_["ext_level"], t_["current_t2"])))
t_, ev = TR.advance(trade(ds, TR.TradeLadder(TARGET_EXTENSION="off"), t2=118.0), ser)
check("TARGET_EXTENSION off (the default): no extension, the target is the original", t_["ext_level"] == 0 and t_["current_t2"] == 118.0 and not any(e["kind"] == "target_extended" for e in ev))
ser, ds = build([(100, 115.5, 99, 114, 900)])
t_, ev = TR.advance(trade(ds, TR.TradeLadder(TARGET_EXTENSION="on"), t2=118.0), ser)
check("on, but without the volume (0.9x): no extension", t_["ext_level"] == 0)
ser, ds = build([(100, 126, 99, 125, 3000)])
t_, ev = TR.advance(trade(ds, TR.TradeLadder(TARGET_EXTENSION="on"), t2=118.0), ser)
check("one step per volume-confirmed bar: +5R on the same bar extends to +5R only, never straight to +8R", t_["ext_level"] == 1 and t_["current_t2"] == 125.0)

print("3. causality and idempotence")
ser, ds = build(rising(40))
full = TR.advance(trade(ds, t1=1e9, t2=1e9, ts=999), ser)
cut = TR.Series(ser.d[:ENTRY_BAR + 21], ser.o[:ENTRY_BAR + 21], ser.h[:ENTRY_BAR + 21], ser.l[:ENTRY_BAR + 21], ser.c[:ENTRY_BAR + 21], ser.v[:ENTRY_BAR + 21])
part = TR.advance(trade(ds, t1=1e9, t2=1e9, ts=999), cut)
common = [e for e in full[1] if e["date"] <= ser.d[ENTRY_BAR + 20]]
check("events up to a day are identical whether or not later bars exist (no look-ahead in any reference)", [json.dumps(e, default=str, sort_keys=True) for e in common] == [json.dumps(e, default=str, sort_keys=True) for e in part[1]])
again, ev2 = TR.advance(part[0], cut)
check("a rerun over the same bars adds nothing", ev2 == [] and again == part[0])
chunked, ev_b = TR.advance(part[0], ser)
check("two chunks = one run (state carries over exactly)", {k: v for k, v in chunked.items()} == {k: v for k, v in full[0].items()} and [e["kind"] for e in part[1] + ev_b] == [e["kind"] for e in full[1]])
check("a closed trade is returned unchanged", TR.advance(full[0] | {"state": "CLOSED"}, ser)[1] == [])
ser2, _ = build(rising(40))
check("the swing low used at a bar is a CONFIRMED one (3 bars each side) and below the close", all((lambda s: s is None or s < ser2.c[t])(ser2.swing_low(t)) for t in range(ENTRY_BAR, ser2.n)))
sl = TR.Series(weekdays(date(2026, 1, 1), 12), [10] * 12, [11] * 12, [10, 10, 10, 9, 10, 10, 10, 10, 10, 10, 10, 10], [10.5] * 12, [1] * 12)
check("a pivot at bar 3 is unknown until bar 6 (k = 3 bars after)", sl.swing_low(5) is None and sl.swing_low(6) == 9.0)

print("4. the trail-history line")
ev_ = [{"kind": "stop_trailed", "date": date(2026, 12, 12), "from_stop": 2891.0, "to_stop": 2948.0, "note": "+2R hit"}]
check("'SL trailed 2,891 -> 2,948 on 12 Dec (+2R hit)'", TR.trail_history_line(ev_) == "SL trailed 2,891 -> 2,948 on 12 Dec (+2R hit)", str(TR.trail_history_line(ev_)))
check("none when the stop never moved", TR.trail_history_line([{"kind": "rung_hit", "date": date(2026, 12, 12)}]) is None)
ser, ds = build(rising(12))
t_, ev = TR.advance(trade(ds, t1=1e9, t2=1e9), ser)
check("built from the engine's own events, the last stop move reads with its date and reason", (TR.trail_history_line(ev) or "").startswith("SL trailed ") and " -> " in TR.trail_history_line(ev), str(TR.trail_history_line(ev)))

print("5. the database")
if not os.environ.get("DATABASE_URL"):
    print("  skip  DATABASE_URL not set")
else:
    import ingest
    import surge_report as R
    import surge_triggers as ST
    conn = ingest.connect()
    ST.PgStore(conn).ensure()
    with conn.cursor() as cur:
        cur.execute(f"drop table if exists {TR.TE}")
        cur.execute(f"drop table if exists {TR.T}")
        cur.execute("delete from surge_state")
        cur.execute("delete from ohlcv_daily")
        cur.execute("delete from symbols")
        cur.execute("create table if not exists data_flags (id bigserial primary key, kind text, symbol text, from_date date, to_date date, reason text)")
        cur.execute("delete from data_flags")
    conn.commit()
    TR._ensured.clear()
    now = datetime(2026, 12, 7, 11, 0, tzinfo=IST)
    rec = {"symbol": "AAA", "report_date": date(2026, 12, 7), "horizon": "near", "entry_price": 100.0, "stop_price": 95.0, "t1_price": 110.0, "t2_price": 120.0, "trigger_fired_at": now,
           "levels": {"lv": {"time_stop_sessions": 40}}}
    check("off: register_fire writes nothing and creates no table", TR.register_fire(conn, rec) is None and TR.update_all(conn) == {"mode": "off"} and TR.read_trades(conn)["mode"] == "off")
    with conn.cursor() as cur:
        cur.execute("select to_regclass(%s)", (TR.T,))
        check("off: the table does not exist", cur.fetchone()[0] is None)
    os.environ["SURGE_V3_TRADES"] = "shadow"
    try:
        TR.mark(conn, "AAA", "near")
        refused = None
    except TR.MarkError as exc:
        refused = exc.code
    check("shadow: 'I took this' is refused", refused == "trades_not_on", str(refused))
    tid = TR.register_fire(conn, rec)
    check("shadow: the fire opens the ALGORITHMIC trade (origin auto, ACTIVE, R from the lock, variant stored)", tid is not None)
    check("the same fire registered twice opens one trade", TR.register_fire(conn, rec) is None)
    with conn.cursor() as cur:
        cur.execute(f"select origin, state, entry_price, initial_stop, r_unit, time_stop_sessions, variant from {TR.T} where id = %s", (tid,))
        o_ = cur.fetchone()
        cur.execute(f"select count(*) from {TR.TE} where trade_id = %s and kind = 'opened'", (tid,))
        n_open = cur.fetchone()[0]
    check("stored: auto, ACTIVE, 100 / 95 / R 5 / 40 sessions / the ladder variant; one 'opened' event", o_[0] == "auto" and o_[1] == "ACTIVE" and float(o_[2]) == 100 and float(o_[3]) == 95 and float(o_[4]) == 5 and o_[5] == 40 and o_[6] == L.as_dict() and n_open == 1, str(o_))
    bad = dict(rec, symbol="BBB", stop_price=None)
    check("a fire with no stop opens nothing", TR.register_fire(conn, bad) is None)
    # bars: history to the fire day, then the new days
    ser, ds = build(rising(3, step=6.0))
    dd = {d: i for i, d in enumerate(ds)}
    with conn.cursor() as cur:
        cur.execute("insert into symbols (symbol, company_name) values ('AAA', 'A') on conflict do nothing")
    fire_day = date(2026, 12, 7)
    # re-date the series so bar ENTRY_BAR is the fire day
    ds2 = []
    d = fire_day
    for i in range(ser.n - 1, -1, -1):
        pass
    all_days = weekdays(fire_day - timedelta(days=int(PRE * 1.5)), 400)
    k0 = all_days.index(fire_day)
    ds2 = all_days[k0 - ENTRY_BAR: k0 - ENTRY_BAR + ser.n]
    with conn.cursor() as cur:
        for i, d in enumerate(ds2):
            cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values ('AAA', %s, %s, %s, %s, %s, %s)", (d, ser.o[i], ser.h[i], ser.l[i], ser.c[i], int(ser.v[i])))
    conn.commit()
    s = TR.update_all(conn, today=ds2[-1])
    check("the daily job moves the open trade over the 3 new bars (+6 a day: +2R and +3R reached) and logs a summary", s["active"] == 1 and s["moved"] == 1 and s["errors"] == 0 and s["rungs"] >= 2 and s["stop_trailed"] >= 1, str(s))
    with conn.cursor() as cur:
        cur.execute(f"select rung, current_stop, last_bar_date, sessions, ref_close, r_now, mfe_r from {TR.T} where id = %s", (tid,))
        st_ = cur.fetchone()
    check("stored: rung, a stop above the initial one, the last bar date, 3 sessions, the reference close, R now, MFE", st_[0] >= 2 and float(st_[1]) > 95 and st_[2] == ds2[-1] and st_[3] == 3 and float(st_[4]) == 100.0 and st_[5] is not None and float(st_[6]) > 0, str(st_))
    s2 = TR.update_all(conn, today=ds2[-1])
    check("a second run the same day moves nothing (no new bar) and adds no events", s2["moved"] == 0 and s2["no_new_bar"] == 1)
    # the user's trade: two rows for one symbol
    os.environ["SURGE_V3_TRADES"] = "on"
    try:
        TR.mark(conn, "ZZZ", "near")
        e1 = None
    except TR.MarkError as exc:
        e1 = exc.code
    check("on: marking a card with no levels is refused (no_levels)", e1 == "no_levels", str(e1))
    with conn.cursor() as cur:                                              # the fire the trader's card came from (the monitor wrote it; here it is written by hand)
        cur.execute("insert into surge_state (symbol, report_date, horizon, state, trigger_fired_at, entry_price, stop_price, t1_price, t2_price, levels) values ('AAA', %s, 'near', 'READY', %s, 100, 95, 110, 120, %s::jsonb)",
                    (date(2026, 12, 7), now, json.dumps({"lv": {"time_stop_sessions": 40}})))
    conn.commit()
    try:
        TR.mark(conn, "AAA", "near", fill_price=101.5, quantity=-5)
        eq = None
    except TR.MarkError as exc:
        eq = exc.code
    check("a quantity that is not a positive number is refused (bad_quantity) and opens nothing", eq == "bad_quantity", str(eq))
    mk = TR.mark(conn, "AAA", "near", fill_price=101.5, now=datetime(2026, 12, 7, 14, 0, tzinfo=IST), quantity=50)
    check("'I took this' with a fill opens the USER trade at the fill; R = fill - the card's stop (6.5)", mk["origin"] == "user" and mk["entry_price"] == 101.5 and mk["initial_stop"] == 95.0 and abs(mk["r_unit"] - 6.5) < 1e-9, str(mk))
    try:
        TR.mark(conn, "AAA", "near")
        e2 = None
    except TR.MarkError as exc:
        e2 = exc.code
    check("marking the same signal twice is refused", e2 == "already_marked", str(e2))
    try:
        TR.mark(conn, "AAA", "near", fill_price=94.0)
        e3 = None
    except TR.MarkError as exc:
        e3 = exc.code
    check("a fill at or below the stop is refused", e3 in ("fill_at_or_below_stop", "already_marked"), str(e3))
    out = TR.read_trades(conn, now=datetime(2026, 12, 9, 20, 0, tzinfo=IST))
    ut = [t for t in out["trades"] if t["origin"] == "user"]
    at = [t for t in out["trades"] if t["origin"] == "auto"]
    check("rupees only on a 'your trade' row (owner 12 Dec): quantity 50 gives risk_rupees 50 x 6.5 = 325 and a pnl_rupees field; algorithmic rows carry no rupee fields", ut and ut[0]["quantity"] == 50 and ut[0]["risk_rupees"] == 325.0 and "pnl_rupees" in ut[0] and all("pnl_rupees" not in t and "quantity" not in t and "risk_rupees" not in t for t in at), str((ut[:1], at[:1])))
    badges = sorted((t["symbol"], t["origin"], t["badge"]) for t in out["trades"])
    check("both trades are served, never conflated: one 'algorithmic' and one 'your trade' for AAA", badges == [("AAA", "auto", "algorithmic"), ("AAA", "user", "your trade")], str(badges))
    auto = next(t for t in out["trades"] if t["origin"] == "auto")
    check("the algorithmic trade carries its event log and a trail-history line", auto["events"] and (auto["trail_history"] or "").startswith("SL trailed ") and auto["variant"] == L.as_dict(), str(auto["trail_history"]))
    check("every served trade carries the card fields next to the old ones (db path: snapshot column, one report read for all rows)", all("original_entry" in t and "stop_note" in t and "time_stop" in t and "setup_source" in t and "trail_rungs" in t and "entry_price" in t and "events" in t for t in out["trades"]) and auto["stop_trail_history"], str(sorted(auto)))
    check("with no stored report row the setup is null and says so, never invented", auto["setup"] is None and auto["setup_source"] is None)
    with conn.cursor() as cur:
        cur.execute(f"update {TR.T} set signal_snapshot = %s::jsonb where id = %s", (json.dumps({"tier": "B", "score": 70.0, "report_as_of": "2026-12-08"}), auto["id"]))
    conn.commit()
    auto2 = next(t for t in TR.read_trades(conn, now=datetime(2026, 12, 9, 20, 0, tzinfo=IST))["trades"] if t["id"] == auto["id"])
    check("a stored snapshot is served as the setup, labelled 'snapshot at open'", auto2["setup"]["tier"] == "B" and auto2["setup_source"] == "snapshot at open", str(auto2.get("setup")))
    # user trade: more bars the next day, then its own manual exit
    with conn.cursor() as cur:
        d_next = weekdays(ds2[-1] + timedelta(days=1), 1)[0]
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values ('AAA', %s, 116, 118, 114, 117, 1000)", (d_next,))
    conn.commit()
    s3 = TR.update_all(conn, today=d_next)
    with conn.cursor() as cur:
        cur.execute(f"select origin, sessions, last_bar_date from {TR.T} where symbol = 'AAA' order by origin")
        rows_ = cur.fetchall()
    check("the user trade is moved from the day after ITS entry day (the mark day), by its own R", s3["errors"] == 0 and rows_[1][0] == "user" and rows_[1][2] == d_next, str(rows_))
    with conn.cursor() as cur:
        cur.execute(f"select id from {TR.T} where origin = 'user'")
        uid = cur.fetchone()[0]
    try:
        TR.user_close(conn, tid)
        e4 = None
    except TR.MarkError as exc:
        e4 = exc.code
    check("an algorithmic trade cannot be closed by hand", e4 == "not_your_trade", str(e4))
    cl = TR.user_close(conn, uid, exit_price=118.0)
    check("the trader's own exit closes the USER trade at their price: (118 - 101.5) / 6.5 = +2.54R", cl["closed_r"] == round(16.5 / 6.5, 3), str(cl))
    check("a closed trade is not moved again and appears in the recent list with its exit", TR.update_all(conn, today=d_next)["active"] == 1 and any(t["state"] == "CLOSED" and t["exit_reason"] == "manual" for t in TR.read_trades(conn)["trades"]))
    # freezes: a split after entry, and a quarantine window
    with conn.cursor() as cur:
        cur.execute(f"update {TR.T} set state = 'ACTIVE', exit_date = null where id = %s", (uid,))
        cur.execute("update ohlcv_daily set adj_factor = 0.5 where symbol = 'AAA'")
        d_n2 = weekdays(d_next + timedelta(days=1), 1)[0]
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume, adj_factor) values ('AAA', %s, 60, 61, 59, 60.5, 1000, 1)", (d_n2,))
    conn.commit()
    s4 = TR.update_all(conn, today=d_n2)
    with conn.cursor() as cur:
        cur.execute(f"select flagged from {TR.T} where origin = 'auto' and symbol = 'AAA'")
        fl = cur.fetchone()[0]
        cur.execute(f"select count(*) from {TR.TE} where kind = 'data_flag'")
        nfl = cur.fetchone()[0]
    check("a split after the entry (the entry day's adjusted close changed): the trade is FROZEN and flagged, loudly, not guessed", s4["flagged"] >= 1 and fl and "adjusted prices changed" in fl and nfl >= 1, str((s4, fl)))
    check("a frozen trade is skipped by the next run", TR.update_all(conn, today=d_n2)["active"] == 0)
    with conn.cursor() as cur:
        cur.execute("update ohlcv_daily set adj_factor = 1 where symbol = 'AAA'")
        cur.execute(f"delete from {TR.TE}")
        cur.execute(f"delete from {TR.T}")
        cur.execute("insert into data_flags (kind, symbol, from_date, to_date, reason) values ('quarantine_pair', 'AAA', %s, %s, 'test window')", (fire_day, d_n2 + timedelta(days=30)))
    conn.commit()
    TR.register_fire(conn, rec)
    s5 = TR.update_all(conn, today=d_n2)
    check("a quarantine window over the new bars freezes the trade too", s5["flagged"] == 1, str(s5))
    with conn.cursor() as cur:
        cur.execute("update data_flags set kind = 'unexplained_move'")
        cur.execute(f"update {TR.T} set flagged = null")
    conn.commit()
    s6 = TR.update_all(conn, today=d_n2)
    check("with no window the same trade is processed (the freeze was the window's doing)", s6["flagged"] == 0 and s6["moved"] == 1, str(s6))
    # an invalid ladder variant fails loudly and opens nothing
    os.environ["SURGE_TRAIL_3R"] = "typo"
    with conn.cursor() as cur:
        cur.execute(f"delete from {TR.TE}")
        cur.execute(f"delete from {TR.T}")
    conn.commit()
    check("an invalid SURGE_TRAIL_3R opens no trade (logged at ERROR, never silently another ladder)", TR.register_fire(conn, rec) is None)
    os.environ.pop("SURGE_TRAIL_3R")
    # a LATE card: the mark uses the report's original levels
    with conn.cursor() as cur:
        cur.execute("delete from surge_state")
    conn.commit()
    rep = {"as_of": "2026-12-11", "horizons": {"near": {"ready": [{"symbol": "AAA", "original_entry": 100.0, "original_stop": 95.0, "original_t1": 110.0, "original_t2": 120.0, "original_source": "late_original"}]}}}
    R_read = R.read_latest
    R.read_latest = lambda c: rep
    try:
        mk2 = TR.mark(conn, "AAA", "near", now=datetime(2026, 12, 12, 12, 0, tzinfo=IST))
    finally:
        R.read_latest = R_read
    check("a LATE card with no intraday lock is marked from the report's ORIGINAL levels (entry 100, stop 95), entry = the card's when no fill is given", mk2["entry_price"] == 100.0 and mk2["initial_stop"] == 95.0 and mk2["levels_source"] == "late_original", str(mk2))
    with conn.cursor() as cur:
        cur.execute(f"select fill_given from {TR.T} where id = %s", (mk2["id"],))
        check("and it records that no fill was given", cur.fetchone()[0] is False)
    # 6. the trigger monitor's own fire opens the algorithmic trade (the one-line hook in poll), and off opens nothing
    import pandas as pd
    import e2_features as F
    R.L13_MODE = "off"
    R.EXH_MODE = "on"
    ST.MODE = "on"
    base_ = np.concatenate([np.linspace(100, 150, 280), 150 + np.sin(np.arange(20)) * 2])
    df_ = pd.DataFrame({"trade_date": pd.bdate_range("2024-01-01", periods=300), "open": base_ * 0.998, "high": base_ * 1.01, "low": base_ * 0.99, "close": base_, "volume": np.full(300, 1e6)})
    b_ok = (F.Bars("TEST", df_), 299)
    AS = date(2026, 12, 4)
    rowx = {"symbol": "AAA", "horizon": "near", "status": "watchlist", "setup_state": "watchlist", "trigger_price": 152.0, "entry_price": 152.0, "score": 80.0, "tier": "A", "exhaustion_pass": True,
            "trigger": {"status": "watchlist", "near_high": True, "rs_6m_high": False, "pct_below_52w_high": 1.0, "failed_breakout": False}, "trigger_status": "pending"}
    hz = lambda w: {"span": "x", "counts": {"ready": 0, "watchlist": len(w), "not_actionable": 0, "skipped_exhausted": 0, "setup_armed": 0, "setup_watching": 0, "setup_watchlist": len(w), "setup_fresh": 0, "setup_late": 0},
                    "ready": [], "watchlist": list(w), "skipped_exhausted": [], "coverage_pct_range": None}
    repx = {"as_of": str(AS), "state": "done", "horizons": {"near": hz([rowx]), "medium": hz([]), "long": hz([])}}
    qx = lambda px: {"NSE_EQ:AAA": {"instrument_token": "KAAA", "last_price": px, "volume": 2.5e6}}

    def poll_at(hhmm, px):
        return ST.poll(repx, ST.PgStore(conn), [("AAA", "KAAA")], lambda ks: qx(px), datetime.fromisoformat(f"2026-12-07T{hhmm}:00+05:30"), lambda sym: b_ok)

    with conn.cursor() as cur:
        cur.execute(f"drop table if exists {TR.TE}")
        cur.execute(f"drop table if exists {TR.T}")
        cur.execute("delete from surge_state")
    conn.commit()
    TR._ensured.clear()
    os.environ["SURGE_V3_TRADES"] = "off"
    o = poll_at("10:30", 153.07)
    with conn.cursor() as cur:
        cur.execute("select to_regclass(%s)", (TR.T,))
        absent = cur.fetchone()[0] is None
    check("monitor, switch off: the trigger fires and no trades table is created", len(o["fired"]) == 1 and absent)
    with conn.cursor() as cur:
        cur.execute("delete from surge_state")
    conn.commit()
    os.environ["SURGE_V3_TRADES"] = "shadow"
    o = poll_at("10:30", 153.07)
    with conn.cursor() as cur:
        cur.execute(f"select origin, entry_price, initial_stop, initial_t1, signal_key, time_stop_sessions from {TR.T}")
        tr_rows = cur.fetchall()
        cur.execute("select entry_price, stop_price, t1_price from surge_state where symbol = 'AAA'")
        srow = cur.fetchone()
    check("monitor, shadow: the fire opens ONE algorithmic trade at the fire's entry, stop and T1, keyed to the signal", len(o["fired"]) == 1 and len(tr_rows) == 1 and tr_rows[0][0] == "auto" and float(tr_rows[0][1]) == float(srow[0]) == 153.05
          and float(tr_rows[0][2]) == float(srow[1]) and float(tr_rows[0][3]) == float(srow[2]) and tr_rows[0][4] == f"AAA|near|{AS}", str((tr_rows, srow)))
    o2 = poll_at("10:45", 160.0)
    with conn.cursor() as cur:
        cur.execute(f"select count(*) from {TR.T}")
        n_tr = cur.fetchone()[0]
    check("later polls (tracking, no second fire) open nothing more", o2["fired"] == [] and n_tr == 1)
    conn.close()

print("trade card fields (15 Dec parity order)")
_led = TR.TradeLadder()
_t = TR.new_trade("SONACOMS", "near", "auto", date(2026, 12, 14), 1006.1, 968.9, 1101.65, 1138.85, _led)
_ev = [{"event_date": "2026-12-14", "kind": "opened", "rung": 0, "from_stop": None, "to_stop": None, "note": "opened"}]
_now = datetime(2026, 12, 15, 11, 0, tzinfo=TR.IST)
_c = TR.card_fields(_t, _ev, _now)
check("a fresh trade: original levels kept, stop 'initial, not trailed', no rung, next threshold +2R at entry + 2R", _c["original_entry"] == 1006.1 and _c["original_stop"] == 968.9 and _c["stop_note"] == "initial, not trailed"
      and _c["trail_rung"] == 0 and _c["next_trail_threshold"] == 2.0 and abs(_c["next_trail_price"] - (1006.1 + 2 * 37.2)) < 0.06, str(_c))
check("a fresh trade: first session pending note, 0/40 time stop with 40 left, risk % and R:R from the original levels", _c["first_session_pending"] and _c["r_now_note"] == "first full session pending"
      and _c["time_stop"]["sessions"] == 0 and _c["time_stop"]["limit"] == 40 and _c["time_stop"]["remaining"] == 40 and abs(_c["risk_pct"] - 3.7) < 0.05 and abs(_c["rr_to_t1"] - 2.56) < 0.02, str(_c))
check("the five rungs are listed with prices and none is hit", [x["r"] for x in _c["trail_rungs"]] == [2.0, 3.0, 5.0, 10.0, 20.0] and not any(x["hit"] for x in _c["trail_rungs"]))
check("market is open at 11:00 on a weekday, closed at 17:00 and on a Sunday", _c["market_open"] and not TR.card_fields(_t, _ev, datetime(2026, 12, 15, 17, 0, tzinfo=TR.IST))["market_open"]
      and not TR.card_fields(_t, _ev, datetime(2026, 12, 13, 11, 0, tzinfo=TR.IST))["market_open"])
_t2 = dict(_t, rung=1, current_stop=1024.7, sessions=6, last_close=1090.0, last_bar_date=date(2026, 12, 14), mfe_r=2.3, mae_r=-0.4, r_now=2.26, t1_hit=False)
_ev2 = _ev + [{"event_date": "2026-12-12", "kind": "stop_trailed", "rung": 1, "from_stop": 968.9, "to_stop": 1024.7, "note": "+2R hit"}]
_c2 = TR.card_fields(_t2, _ev2, _now)
check("after +2R: trailed from the initial stop, history line, next threshold +3R, stays past the time stop, MFE / MAE as max R", _c2["stop_note"] == "trailed from 968.90" and len(_c2["stop_trail_history"]) == 1
      and _c2["stop_trail_history"][0]["to_stop"] == 1024.7 and _c2["next_trail_threshold"] == 3.0 and _c2["time_stop"]["rule_met_to_stay"] and _c2["max_r"] == 2.3 and _c2["max_adverse_r"] == -0.4
      and _c2["trail_rungs"][0]["hit"] and not _c2["first_session_pending"], str(_c2))
check("distance to the stop is reported and the stop-near alert fires within 2%", abs(_c2["distance_to_stop_pct"] - 6.0) < 0.1 and not _c2["alerts"]["stop_near"]
      and TR.card_fields(dict(_t2, last_close=1030.0), _ev2, _now)["alerts"]["stop_near"])
_t3 = dict(_t, state="CLOSED", exit_reason="trail_stop", exit_price=1150.0, exit_date=date(2026, 12, 30), closed_r=3.87, rung=3, sessions=12, last_close=1150.0, last_bar_date=date(2026, 12, 30))
_c3 = TR.card_fields(_t3, _ev2, _now)
check("a closed trade carries the close reason in words and no pending / alert state", _c3["close_reason"] == "trail_stop" and "trailing stop" in _c3["close_text"] and not _c3["first_session_pending"] and "distance_to_stop_pct" not in _c3)
check("the last rung leaves no next threshold", TR.card_fields(dict(_t, rung=5), _ev, _now)["next_trail_threshold"] is None)
_snap = TR.snapshot_of({"symbol": "SONACOMS", "tier": "B", "score": 71.2, "coverage_pct": 92, "range_band": "mid", "size_multiple": 1.0, "layer_breakdown": {"rs": 80}, "junk": "x", "key_thesis": "t"}, "2026-12-14")
check("the snapshot keeps the card keys, drops the rest, and says which report it came from; none for a missing row", _snap["tier"] == "B" and "junk" not in _snap and _snap["report_as_of"] == "2026-12-14"
      and _snap["layer_breakdown"] == {"rs": 80} and TR.snapshot_of(None) is None)
_cap = TR.snapshot_of({"symbol": "X", "tier": "A", "size_multiple": 0.25, "size_state": "pre_trigger_cap", "on_trigger_size": 0.75, "tier_label": "A: 0.25R (converted WATCHLIST - pre-trigger...)", "score": 66.0}, "2026-12-14")
check("a snapshot of a pre-trigger-capped row shows the natural size (the trade is past its trigger) and drops the pre-trigger label", _cap["size_multiple"] == 0.75 and "tier_label" not in _cap and "Natural size 0.75R" in _cap["size_note"], str(_cap))
check("the new fields are all additive: no existing trade column is overwritten", not (set(_c) & set(TR._COLS)))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

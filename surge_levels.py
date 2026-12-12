"""
surge_levels.py — ITEM 9a: ORIGINAL vs CURRENT LEVELS (owner's order of 12 Dec 2026, 18:08 IST).

What it fixes. At 2c5b677 a LATE / READY row (a stock that broke out N sessions ago) was priced as if it entered at TODAY'S CLOSE: entry = last close, stop / T1 / T2 recomputed from it. The card told the trader the trade
starts today when the breakout was N sessions ago. Under SURGE_V3_LEVELS=on the row carries the ORIGINAL breakout entry, stop, T1 and T2:
  - an intraday fire: the lock the trigger monitor wrote to surge_state at the poll that saw the crossing (source `intraday_fire`);
  - otherwise the breakout-day reconstruction: the same code the funnel ran on the breakout bar (classify + levels_for at that bar, entry = that bar's close; source `late_original`). The test proves the
    reconstruction uses no bar after the breakout bar (the same levels come out of data truncated at that bar).
The row also says where price is now: price_vs_entry_pct and r_multiple_now (last close against the original entry and stop). Nothing is re-based to today's close.

Item 9a, the record. A self-creating table `surge_levels_history` (symbol, horizon, trade_date, entry, stop, t1, t2, trail_rung, trail_plan, locked, source pre_entry | intraday_fire | late_original). The 19:30 run writes
today's levels of every surfaced row (history accumulates from the first day, no backfill); an intraday fire writes a LOCKED row at the fire. Every row of the report then carries, flat:
  original_entry / _stop / _t1 / _t2 / _source / _as_of     the levels the setup was first shown with (pre-entry: the first day of the unbroken run of daily records; ready: the breakout-day or the fire lock)
  current_entry / _stop / _t1 / _t2 / _source               pre-entry: today's recomputed levels; ready: the original (no trail is applied until Item 9b), flagged `trail_applied: false`
  level_changes                                             pre-entry rows: up to 5 latest days on which the recomputed stop / T1 / T2 / entry moved, [{date, stop: [from, to], ...}]
`current_*` is NOT a trailed stop yet: the ladder is applied by Item 9b. Until then a ready row's current levels equal its original ones and say so (current_source `original_untrailed`).

Switch SURGE_V3_LEVELS = off | shadow | on, default: follows SURGE_V3_PHASE1. off = 2c5b677 byte-identical (the report JSON is the same bytes; the table is never created). shadow = the history is written, the
report is untouched. on = rows re-based to the original levels and annotated, history written. A failure here is logged at ERROR and never reaches the report (the report is stored first-class either way).
Writes only surge_levels_history. Never reads a layer, never changes a tier, a score or a size.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger("surge.levels")
TABLE = "surge_levels_history"
SOURCES = ("pre_entry", "intraday_fire", "late_original")
MAX_STREAK_GAP_DAYS = 5               # consecutive daily records further apart than this (a long weekend plus a holiday) end a pre-entry run
CHANGES_KEPT = 5
IST = timezone(timedelta(hours=5, minutes=30))

DDL = f"""
create table if not exists {TABLE} (
    id          bigserial primary key,
    symbol      text not null,
    horizon     text not null,
    trade_date  date not null,
    entry       numeric,
    stop        numeric,
    t1          numeric,
    t2          numeric,
    trail_rung  text,
    trail_plan  text,
    locked      boolean not null default false,
    source      text not null check (source in ('pre_entry', 'intraday_fire', 'late_original')),
    created_at  timestamptz not null default now()
);
create unique index if not exists {TABLE}_uq on {TABLE} (symbol, horizon, trade_date, source);
create index if not exists {TABLE}_lookup on {TABLE} (symbol, horizon, trade_date desc);
alter table {TABLE} enable row level security;
"""


def mode(env=None) -> str:
    """off | shadow | on. SURGE_V3_LEVELS when set, else the Phase 1 master. An invalid value is off."""
    import surge_v3 as V3
    env = os.environ if env is None else env
    raw = env.get("SURGE_V3_LEVELS")
    if raw is None or raw.strip() == "":
        return V3.master(env)
    v = raw.strip().lower()
    if v not in V3.VALUES:
        log.error("SURGE_V3_LEVELS=%r is not off|shadow|on; using off", raw)
        return "off"
    return v


_ensured: set = set()


def ensure_schema(conn) -> None:
    """Self-creating (the owner runs no SQL). Once per process and database: the trigger monitor calls this at every fire."""
    if TABLE in _ensured:
        return
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()
    _ensured.add(TABLE)


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _day(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------ the row fields
def original_fields(entry, stop, t1, t2, source: str, as_of) -> dict:
    return {"original_entry": entry, "original_stop": stop, "original_t1": t1, "original_t2": t2, "original_source": source, "original_as_of": str(as_of) if as_of is not None else None}


def current_fields(entry, stop, t1, t2, source: str, trail_applied: bool = False) -> dict:
    return {"current_entry": entry, "current_stop": stop, "current_t1": t1, "current_t2": t2, "current_source": source, "trail_applied": trail_applied, "trail_rung": None}


def where_now(entry, stop, last_close) -> dict:
    """Where price is against the ORIGINAL entry and stop. r_multiple_now = (close - entry) / (entry - stop)."""
    e, s, c = _f(entry), _f(stop), _f(last_close)
    if not e or c is None:
        return {"price_vs_entry_pct": None, "r_multiple_now": None}
    d = e - s if s is not None else None
    return {"price_vs_entry_pct": round(100.0 * (c / e - 1.0), 2), "r_multiple_now": round((c - e) / d, 2) if d and d > 0 else None}


def lock_fields(st: dict) -> dict:
    """The row fields an intraday fire lock gives (the same ones surge_triggers.promote sets, restricted to what a re-labelled EOD row needs). st = a surge_state row."""
    pack = st.get("levels") or {}
    lv = dict(pack.get("lv") or {})
    entry, trig_px = _f(st.get("entry_price")), _f(st.get("trigger_price"))
    fired = st["trigger_fired_at"]
    fired = fired.astimezone(IST) if isinstance(fired, datetime) else None
    out = {**lv, "levels_method": pack.get("method"), "trigger_price": trig_px, "estimated_fill": entry, "fill_price_estimate": entry, "fill_status": "filled_intraday"}
    if fired is not None:
        out["trigger_label"] = f"Trigger: ₹{trig_px:,.2f} crossed {fired:%H:%M} IST (intraday)" if trig_px else None
        out["fill_label"] = f"Fill: ₹{entry:,.2f} (LTP at trigger, intraday)" if entry else None
        out["trigger_date"] = str(fired.date())
    return out


# ------------------------------------------------------------------------------------------------ the 19:30 annotation and the record
def _locks(conn, since: date) -> dict:
    """(symbol, horizon, IST fire date) -> surge_state row, for fires that carry usable levels."""
    out: dict = {}
    try:
        with conn.cursor() as cur:
            cur.execute("select symbol, horizon, trigger_fired_at, trigger_price, entry_price, stop_price, t1_price, t2_price, levels, risk_cap_violated from surge_state "
                        "where trigger_fired_at is not null and (trigger_fired_at at time zone 'Asia/Kolkata')::date >= %s order by trigger_fired_at", (since,))
            for sym, hn, at, tp, ep, sp, t1, t2, lv, rc in cur.fetchall():
                if lv is None or rc:
                    continue
                if isinstance(lv, str):
                    lv = json.loads(lv)
                out[(sym, hn, at.astimezone(IST).date())] = {"symbol": sym, "horizon": hn, "trigger_fired_at": at, "trigger_price": tp, "entry_price": ep, "stop_price": sp, "t1_price": t1, "t2_price": t2, "levels": lv}
    except Exception:                                                              # noqa: BLE001
        conn.rollback()
        log.exception("SURGE|LEVELS|ERROR could not read the intraday locks")
    return out


def _streaks(conn, keys: set, as_of: date) -> dict:
    """(symbol, horizon) -> the unbroken run of daily pre_entry records before `as_of`, oldest first: [(date, entry, stop, t1, t2)]."""
    hist: dict = {}
    try:
        with conn.cursor() as cur:
            cur.execute(f"select symbol, horizon, trade_date, entry, stop, t1, t2 from {TABLE} where source = 'pre_entry' and trade_date < %s and trade_date >= %s "
                        "order by symbol, horizon, trade_date desc", (as_of, as_of - timedelta(days=60)))
            for sym, hn, d, e, s, t1, t2 in cur.fetchall():
                if (sym, hn) in keys:
                    hist.setdefault((sym, hn), []).append((d, _f(e), _f(s), _f(t1), _f(t2)))
    except Exception:                                                              # noqa: BLE001
        conn.rollback()
        return {}
    out = {}
    for k, rows in hist.items():                                                   # newest first
        run = [rows[0]]
        if (as_of - rows[0][0]).days > MAX_STREAK_GAP_DAYS:
            continue
        for r in rows[1:]:
            if (run[-1][0] - r[0]).days > MAX_STREAK_GAP_DAYS:
                break
            run.append(r)
        out[k] = list(reversed(run))
    return out


def _changes(run: list, today: tuple, as_of: date) -> list:
    """Days on which the recomputed entry / stop / T1 / T2 moved, newest last, capped. run = earlier records oldest first; today = (entry, stop, t1, t2)."""
    pts = [(d, (e, s, t1, t2)) for d, e, s, t1, t2 in run] + [(as_of, today)]
    out = []
    for (d0, a), (d1, b) in zip(pts, pts[1:]):
        ch = {n: [x, y] for n, x, y in zip(("entry", "stop", "t1", "t2"), a, b) if x is not None and y is not None and abs(x - y) > 1e-9}
        if ch:
            out.append({"date": str(d1), **ch})
    return out[-CHANGES_KEPT:]


def annotate_report(conn, out: dict) -> dict:
    """Called by surge_report.run after compute and before the report is stored. Adds the original_* / current_* fields (mode on), applies intraday fire locks to ready rows (on) and writes the history
    (shadow and on). Never raises. Returns a small summary (also logged as SURGE|LEVELS|)."""
    m = mode()
    if m == "off":
        return {"mode": "off"}
    summ = {"mode": m, "rows": 0, "locked_from_fire": 0, "reconstructed": 0, "pre_entry": 0, "written": 0}
    try:
        ensure_schema(conn)
        as_of = _day(out.get("as_of"))
        if as_of is None:
            raise ValueError("report as_of unreadable")
        locks = _locks(conn, as_of - timedelta(days=15))
        pre_keys = {(r["symbol"], hn) for hn, h in (out.get("horizons") or {}).items() for r in (h.get("watchlist") or [])}
        streaks = _streaks(conn, pre_keys, as_of) if pre_keys else {}
        recs = []
        for hn, h in (out.get("horizons") or {}).items():
            for status in ("ready", "watchlist"):
                for r in h.get(status) or []:
                    sym = r["symbol"]
                    e, s, t1, t2 = (_f(r.get(k)) for k in ("entry_price", "stop_price", "t1_price", "t2_price"))
                    summ["rows"] += 1
                    if status == "ready":
                        bday = _day(r.get("breakout_date"))
                        lock = locks.get((sym, hn, bday)) if bday else None
                        if lock is not None and m == "on":
                            r.update(lock_fields(lock))
                            e, s, t1, t2 = (_f(r.get(k)) for k in ("entry_price", "stop_price", "t1_price", "t2_price"))
                            src = "intraday_fire"
                            summ["locked_from_fire"] += 1
                        else:
                            src = "late_original"
                            summ["reconstructed"] += 1
                        if m == "on":
                            r.update(original_fields(e, s, t1, t2, src, bday or as_of), **current_fields(e, s, t1, t2, "original_untrailed"), **where_now(e, s, r.get("last_close")))
                        recs.append((sym, hn, as_of, e, s, t1, t2, None, (r.get("trail_plan") or "")[:600], src == "intraday_fire", src))
                    else:
                        summ["pre_entry"] += 1
                        run = streaks.get((sym, hn), [])
                        if m == "on":
                            o = run[0] if run else (as_of, e, s, t1, t2)
                            r.update(original_fields(o[1], o[2], o[3], o[4], "pre_entry", o[0]), **current_fields(e, s, t1, t2, "recomputed_today"), level_changes=_changes(run, (e, s, t1, t2), as_of))
                        recs.append((sym, hn, as_of, e, s, t1, t2, None, (r.get("trail_plan") or "")[:600], False, "pre_entry"))
        with conn.cursor() as cur:
            for rec in recs:
                cur.execute(f"insert into {TABLE} (symbol, horizon, trade_date, entry, stop, t1, t2, trail_rung, trail_plan, locked, source) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                            f"on conflict (symbol, horizon, trade_date, source) do update set entry = excluded.entry, stop = excluded.stop, t1 = excluded.t1, t2 = excluded.t2, trail_plan = excluded.trail_plan "
                            f"where {TABLE}.locked = false", rec)
        conn.commit()
        summ["written"] = len(recs)
    except Exception as exc:                                                       # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        log.error("SURGE|LEVELS|ERROR %s: %s (the report is stored without the level annotations)", type(exc).__name__, str(exc)[:200])
        summ["error"] = str(exc)[:200]
    log.info("SURGE|LEVELS|%s", json.dumps(summ, separators=(",", ":"), sort_keys=True))
    return summ


def record_fire(conn, rec: dict) -> None:
    """A LOCKED history row for an intraday fire (called by the trigger monitor after the surge_state row is written). Add-only; never raises."""
    if mode() == "off" or rec.get("stop_price") is None:
        return
    try:
        ensure_schema(conn)
        at = rec["trigger_fired_at"]
        day = at.astimezone(IST).date() if isinstance(at, datetime) else date.today()
        with conn.cursor() as cur:
            cur.execute(f"insert into {TABLE} (symbol, horizon, trade_date, entry, stop, t1, t2, trail_plan, locked, source) values (%s,%s,%s,%s,%s,%s,%s,%s,true,'intraday_fire') on conflict (symbol, horizon, trade_date, source) do nothing",
                        (rec["symbol"], rec["horizon"], day, rec["entry_price"], rec["stop_price"], rec["t1_price"], rec["t2_price"], ((rec.get("levels") or {}).get("lv") or {}).get("trail_plan_text")))
        conn.commit()
    except Exception:                                                              # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        log.exception("SURGE|LEVELS|ERROR could not record the fire lock")

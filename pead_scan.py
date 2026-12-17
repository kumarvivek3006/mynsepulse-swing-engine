"""
PEAD SHADOW SCANNER on the REACTION PROXY (owner's ruling of 17 Dec 2026 22:07 IST, R-96; rows and forward marks only, no weight, no UI, no live row, size, level or text).

EVERY ROW IS TAGGED "momentum proxy, not earnings surprise". The proxy sees the price and volume reaction to a results date, never the earnings number; the SUE test (results_xbrl.py) is what measures the surprise.

The declared rule (written on 17 Dec before the data was cut, unchanged here):
  results event E = an `events_calendar` row of type `results`; iE = the first session on or after E.
  reaction session r = the larger-volume session of {iE, iE+1};
  volume[r] >= 2.0 x the mean volume of the 20 sessions before r;
  abnormal 4-day return = close[r+2] / close[r-1] - 1 minus the equal-weight universe over the same two dates >= +5%;
  close[r+2] >= close[r];
  the signal is known after the close of r+2; the planned entry is the OPEN of r+3.
Prices are the adjusted series (adj_open / adj_close); volume is the raw volume. The equal-weight universe = the daily mean return of every symbol in `ohlcv_daily` (daily returns outside -50%..+100% are dropped as bad data), compounded.

Table `pead_shadow` (self-creating, RLS on): symbol, results_date, react_date, signal_date (= r+2), entry_date, entry_open, abn4, relvol, tag, detected_on, late (true when the entry session had already happened at detection),
  ret20 / ret60 / ret120 / ret250 = close[entry+N] / entry_open - 1 (N sessions after the entry session) and ew20..ew250 = the equal-weight universe over close[entry-1] -> close[entry+N]; a mark is written once its session exists and never rewritten.
Logs: PEAD|ROW|{json} for a new signal, PEAD|SUMMARY|{json} per run (counts and the mean mark and excess per horizon). Run: once 16 minutes after start and Mon-Fri 20:05 IST. PEAD_SHADOW=off disables;
PEAD_LOOKBACK_DAYS (default 75, set 17 Dec 23:35 IST after the first run found no results dates in the last 14 days: the Q2 season ended in November and Q3 starts mid-January) is how far back a results date is examined. The first run therefore
picks up the Oct-Nov 2026 season; those rows are flagged `late` (the entry session had already passed at detection). The rule uses only data up to r+2, so a late row is not look-ahead, but it is not independent forward evidence: the report
splits `late` rows from rows detected before their entry session. Nothing older is back-filled (the history was measured offline, research_17dec/).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, datetime, timedelta

import numpy as np

log = logging.getLogger("pead")
TAG = "momentum proxy, not earnings surprise"
HORIZONS = (20, 60, 120, 250)
VOL_X, ABN_MIN, VOL_WIN = 2.0, 0.05, 20
_lock = threading.Lock()

DDL = ["""create table if not exists pead_shadow (
            symbol text not null, results_date date not null, react_date date not null, signal_date date not null, entry_date date, entry_open real,
            abn4 real not null, relvol real not null, tag text not null default 'momentum proxy, not earnings surprise', detected_on date not null, late boolean not null default false,
            ret20 real, ret60 real, ret120 real, ret250 real, ew20 real, ew60 real, ew120 real, ew250 real, updated_at timestamptz not null default now(),
            primary key (symbol, results_date))""",
       "alter table pead_shadow enable row level security"]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("PEAD_SHADOW", "on") or "on").strip().lower() != "off"


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


# ---------------------------------------------------------------------------------------------- pure functions
def ew_cum(daily: dict) -> dict:
    """{date: compounded equal-weight index} from {date: mean daily return}, in date order."""
    out, lvl = {}, 1.0
    for d in sorted(daily):
        lvl *= 1.0 + float(daily[d])
        out[d] = lvl
    return out


def _ew_between(cum: dict, d0, d1):
    a, b = cum.get(d0), cum.get(d1)
    return None if a is None or b is None or a <= 0 else b / a - 1.0


def detect(dates, o, c, v, event_dates, cum) -> list[dict]:
    """The declared rule on one symbol's bars. dates: list of date; o, c, v arrays. Returns one dict per qualifying results event whose r+2 session exists."""
    n = len(dates)
    out = []
    for ev in event_dates:
        iE = next((i for i in range(n) if dates[i] >= ev), None)
        if iE is None or iE + 1 >= n:
            continue
        r = iE if v[iE] >= v[iE + 1] else iE + 1
        if r < VOL_WIN + 1 or r + 2 >= n:
            continue
        av = float(np.mean(v[r - VOL_WIN:r]))
        if not (av > 0 and v[r] >= VOL_X * av):
            continue
        if not (c[r - 1] > 0 and c[r + 2] >= c[r]):
            continue
        ew = _ew_between(cum, dates[r - 1], dates[r + 2])
        if ew is None:
            continue
        abn = float(c[r + 2] / c[r - 1] - 1.0) - ew
        if abn < ABN_MIN:
            continue
        e = r + 3
        out.append({"results_date": ev, "react_date": dates[r], "signal_date": dates[r + 2], "relvol": float(v[r] / av), "abn4": abn, "entry_idx": e,
                    "entry_date": dates[e] if e < n else None, "entry_open": float(o[e]) if e < n else None})
    return out


def marks(dates, o, c, entry_idx, cum) -> dict:
    """{ret20, ew20, ...}: only the horizons whose close session exists."""
    n = len(dates)
    res = {}
    if entry_idx is None or entry_idx >= n or not o[entry_idx] > 0:
        return res
    for h in HORIZONS:
        j = entry_idx + h
        if j >= n:
            continue
        res[f"ret{h}"] = float(c[j] / o[entry_idx] - 1.0)
        ew = _ew_between(cum, dates[entry_idx - 1] if entry_idx > 0 else None, dates[j])
        if ew is not None:
            res[f"ew{h}"] = float(ew)
    return res


# ---------------------------------------------------------------------------------------------- data access
def _load(conn, symbols, since):
    out = {}
    with conn.cursor() as cur:
        cur.execute("""select symbol, trade_date, coalesce(adj_open, open), coalesce(adj_close, close), volume from ohlcv_daily
                       where symbol = any(%s) and trade_date >= %s and coalesce(adj_close, close) > 0 order by symbol, trade_date""", (list(symbols), since))
        for s, d, op, cl, vo in cur.fetchall():
            x = out.setdefault(s, ([], [], [], []))
            x[0].append(d); x[1].append(float(op or cl)); x[2].append(float(cl)); x[3].append(float(vo or 0))
    return {s: (x[0], np.array(x[1]), np.array(x[2]), np.array(x[3])) for s, x in out.items()}


def _ew_daily(conn, since) -> dict:
    with conn.cursor() as cur:
        cur.execute("""select trade_date, avg(r) from (
                          select trade_date, coalesce(adj_close, close) / nullif(lag(coalesce(adj_close, close)) over (partition by symbol order by trade_date), 0) - 1 as r
                          from ohlcv_daily where trade_date >= %s) t
                       where r between -0.5 and 1.0 group by trade_date order by trade_date""", (since,))
        return {d: float(m) for d, m in cur.fetchall() if m is not None}


def run(conn, today: date | None = None) -> dict:
    today = today or datetime.now().date()
    look = int(os.environ.get("PEAD_LOOKBACK_DAYS", "75") or 75)
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("select symbol, event_date from events_calendar where event_type='results' and event_date between %s and %s", (today - timedelta(days=look), today))
        events: dict = {}
        for s, d in cur.fetchall():
            events.setdefault(s, []).append(d)
        cur.execute("select symbol, results_date, entry_date from pead_shadow where ret250 is null or ret120 is null or ret60 is null or ret20 is null or entry_date is null")
        open_rows = cur.fetchall()
        cur.execute("select symbol, results_date from pead_shadow")
        known = {(s, d) for s, d in cur.fetchall()}
    syms = set(events) | {r[0] for r in open_rows}
    out = {"events_examined": sum(len(v) for v in events.values()), "new_signals": 0, "marks_updated": 0}
    if not syms:
        log.info("PEAD|SUMMARY|%s", json.dumps({**out, "note": "no results events in the window and no open rows"}))
        return out
    first = min([today - timedelta(days=look)] + [r[1] for r in open_rows])
    px = _load(conn, syms, first - timedelta(days=60))
    cum = ew_cum(_ew_daily(conn, first - timedelta(days=60)))
    new_rows = []
    for s, evs in events.items():
        if s not in px:
            continue
        dts, o, c, v = px[s]
        for sig in detect(dts, o, c, v, [e for e in evs if (s, e) not in known], cum):
            late = sig["entry_date"] is not None and sig["entry_date"] <= today
            new_rows.append((s, sig, late))
    with conn.cursor() as cur:
        for s, sig, late in new_rows:
            cur.execute("""insert into pead_shadow (symbol, results_date, react_date, signal_date, entry_date, entry_open, abn4, relvol, tag, detected_on, late)
                           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (symbol, results_date) do nothing""",
                        (s, sig["results_date"], sig["react_date"], sig["signal_date"], sig["entry_date"], sig["entry_open"], sig["abn4"], sig["relvol"], TAG, today, late))
            out["new_signals"] += cur.rowcount
            log.info("PEAD|ROW|%s", json.dumps({"symbol": s, "results_date": str(sig["results_date"]), "react_date": str(sig["react_date"]), "signal_date": str(sig["signal_date"]),
                                                 "entry_date": str(sig["entry_date"]), "abn4": round(sig["abn4"], 4), "relvol": round(sig["relvol"], 2), "late": late, "tag": TAG}))
    # entry price and forward marks of open rows
    with conn.cursor() as cur:
        cur.execute("select symbol, results_date, signal_date, entry_date, entry_open, ret20, ret60, ret120, ret250 from pead_shadow where ret250 is null or entry_date is null")
        for s, rd, sd, ed, eo, r20, r60, r120, r250 in cur.fetchall():
            if s not in px:
                continue
            dts, o, c, v = px[s]
            try:
                i_sig = dts.index(sd)
            except ValueError:
                continue
            e = i_sig + 1
            sets = {}
            if ed is None and e < len(dts):
                sets["entry_date"], sets["entry_open"] = dts[e], float(o[e])
            if e < len(dts):
                have = {20: r20, 60: r60, 120: r120, 250: r250}
                m = marks(dts, o, c, e, cum)
                for h in HORIZONS:
                    if have[h] is None and f"ret{h}" in m:                      # a mark is written once and never rewritten
                        sets[f"ret{h}"] = m[f"ret{h}"]
                        if f"ew{h}" in m:
                            sets[f"ew{h}"] = m[f"ew{h}"]
            if sets:
                cols = ", ".join(f"{k} = %s" for k in sets)
                cur.execute(f"update pead_shadow set {cols}, updated_at = now() where symbol = %s and results_date = %s", (*sets.values(), s, rd))
                out["marks_updated"] += 1
    conn.commit()
    # a one-line state
    with conn.cursor() as cur:
        cur.execute("select count(*), count(entry_date), " + ", ".join(f"count(ret{h}), avg(ret{h}), avg(ret{h} - ew{h})" for h in HORIZONS) + " from pead_shadow")
        r = cur.fetchone()
    st = {"rows": r[0], "with_entry": r[1]}
    for i, h in enumerate(HORIZONS):
        n_, m_, x_ = r[2 + 3 * i], r[3 + 3 * i], r[4 + 3 * i]
        st[f"n{h}"] = n_
        st[f"mean{h}"] = None if m_ is None else round(float(m_), 4)
        st[f"excess{h}"] = None if x_ is None else round(float(x_), 4)
    out.update(st)
    log.info("PEAD|SUMMARY|%s", json.dumps({**out, "tag": TAG}))
    return out


def run_job() -> dict:
    if not enabled():
        return {"skipped": "PEAD_SHADOW=off"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import ingest
        conn = ingest.connect()
        try:
            return run(conn)
        finally:
            conn.close()
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("pead_scan not scheduled (PEAD_SHADOW=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=16), timezone=ist), args=["pead_scan", run_job], id="pead_scan_once", replace_existing=True, misfire_grace_time=600)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=20, minute=5, timezone=ist), args=["pead_scan", run_job], id="pead_scan_daily", replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled pead_scan (PEAD_SHADOW=on): once at start + Mon-Fri 20:05 IST")

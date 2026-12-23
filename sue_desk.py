"""
SUE EARNINGS-SURPRISE DESK, LONG ONLY, SHADOW (R-149, pre-registration research_21dec/r149_prereg_23dec.md; owner's file of 23 Dec 2026 11:24 IST).

Rows and forward marks only: no weight, no UI, no live row, size, level or text. SUE_DESK = off | shadow (default off).

Declared rule (fixed before the build):
  SUE = swing.sue_quarterly.sue, sue_flag 'ok' (seasonal random walk).
  decile = point-in-time against the 'ok' SUEs filed in the 120 calendar days before the filing date (same day excluded), >= 400 references, else unscored; D10 = signal.
  entry = open of the first session strictly after the filing date.
  universe = swing.symbols, 20-session median traded value >= Rs 10 crore and previous close >= Rs 10 on the session before entry (variant floor Rs 1 crore recorded as liq_cr).
  PRIMARY (owner amendment of 23 Dec 2026 12:4x IST, R-149a): hold 60 sessions, exit at the open of session entry + 60, NO STOP.
  variants (recorded beside it): -8 % close stop (exit next open), -1.5 x ATR(14) close stop, 120-session hold (no stop).
  per trade: entry / exit price, return, R multiple on a notional 8 % unit (no stop means no natural R), MFE / MAE over the 60 sessions (close basis), MAE path every 5 sessions, exit reasons.
  portfolio: <= 20 open, <= 4 per sector, by entry date then SUE high first; a position occupies its slot until its 60-session time exit; skipped rows keep their marks.
  backfill: the first run writes rows for filings from 2025-05-01 (out of sample vs R-115 / R-137), mode 'backfill'; later rows: 'forward' when detected before the entry session, else 'late'.
Table swing.sue_desk_shadow (self-creating, RLS on). Logs SUE|DESK|ROW and SUE|DESK|SUMMARY. Runs 20 minutes after start and Mon-Fri 20:15 IST.
"""
from __future__ import annotations

import bisect
import json
import logging
import os
import threading
from datetime import date, datetime, timedelta

import numpy as np

log = logging.getLogger("sue.desk")
_lock = threading.Lock()
WIN_DAYS, MIN_REF, LIQ_CR, MIN_PX = 120, 400, 10.0, 10.0
HOLDS = (60, 120)
STOP_PCT, STOP_ATR = 0.08, 1.5
MAX_OPEN, MAX_SECTOR = 20, 4
BACKFILL_FROM = date(2025, 5, 1)
COST = 0.005

DDL = ["""create table if not exists sue_desk_shadow (
            symbol text not null, quarter_end date not null, filing_date date not null, sue real not null, pct real not null, decile int not null, refs int not null,
            entry_date date, entry_open real, prev_close real, liq_cr real, atr14 real, sector text, mode text not null, taken boolean, skip_reason text,
            exit_date60 date, exit_open60 real, ret60 real, r60 real, mfe60 real, mae60 real, mae_path text, ret120 real,
            ret60_s8 real, hit_s8 boolean, exit_s8 date, exit_reason_s8 text, ret60_atr real, hit_atr boolean, exit_reason_atr text, ew60 real, ew120 real,
            detected_on date not null, updated_at timestamptz not null default now(), primary key (symbol, quarter_end))""",
       "alter table sue_desk_shadow enable row level security"]


def mode(env=None) -> str:
    v = ((os.environ if env is None else env).get("SUE_DESK", "off") or "off").strip().lower()
    return v if v in ("off", "shadow") else "off"


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


# ---------------------------------------------------------------------------------------------- pure functions
def pit_deciles(rows: list[tuple]) -> dict:
    """rows: (key, filing_date, sue). Returns {key: (pct, decile, refs)} for rows with >= MIN_REF references filed in [fd - WIN_DAYS, fd)."""
    rows = sorted(rows, key=lambda r: r[1])
    fds = [r[1] for r in rows]
    out = {}
    for key, fd, v in rows:
        lo = bisect.bisect_left(fds, fd - timedelta(days=WIN_DAYS)); hi = bisect.bisect_left(fds, fd)
        ref = [r[2] for r in rows[lo:hi]]
        if len(ref) < MIN_REF:
            continue
        a = np.asarray(ref, float)
        pct = float((np.sum(a < v) + 0.5 * np.sum(a == v)) / len(a))
        out[key] = (pct, min(10, int(pct * 10) + 1), len(ref))
    return out


def atr14(h, l, c, j) -> float | None:
    """Wilder-free simple ATR of the 14 sessions ending at j."""
    if j < 14:
        return None
    tr = [max(h[k] - l[k], abs(h[k] - c[k - 1]), abs(l[k] - c[k - 1])) for k in range(j - 13, j + 1)]
    return float(np.mean(tr))


def exit_with_stop(o, c, e, H, stop):
    """Return (ret, stopped, exit_idx) or None when the exit session does not exist yet. Stop on closes, exit next open; else the open of e + H."""
    n = len(o)
    for k in range(e, min(e + H, n)):
        if stop is not None and c[k] <= stop:
            if k + 1 >= n:
                return None
            return float(o[k + 1] / o[e] - 1.0), True, k + 1
    if e + H >= n:
        return None
    return float(o[e + H] / o[e] - 1.0), False, e + H


def portfolio(rows: list[dict]) -> None:
    """Sets taken / skip_reason in place. rows need entry_date, sue, sector, exit_date60 (the primary time exit; None = still open). Only universe rows (skip_reason None) compete."""
    open_: list[dict] = []
    for r in sorted([r for r in rows if r.get("skip_reason") is None and r.get("entry_date") is not None], key=lambda r: (r["entry_date"], -r["sue"])):
        d = r["entry_date"]
        open_ = [x for x in open_ if x["exit_date60"] is None or x["exit_date60"] > d]
        if len(open_) >= MAX_OPEN:
            r["taken"], r["skip_reason"] = False, "max_open_20"
        elif sum(1 for x in open_ if x["sector"] == r["sector"]) >= MAX_SECTOR:
            r["taken"], r["skip_reason"] = False, "max_sector_4"
        else:
            r["taken"] = True; open_.append(r)


def _ew_between(cum, d0, d1):
    a, b = cum.get(d0), cum.get(d1)
    return None if a is None or b is None or a <= 0 else b / a - 1.0


def build_row(sym, qe, fd, sue, pct, dec, refs, px, sector, today, cum, backfill: bool) -> dict:
    """px = (dates, o, h, l, c, v) adjusted. Universe test and marks."""
    dts, o, h, l, c, v = px
    e = bisect.bisect_right(dts, fd)
    r = {"symbol": sym, "quarter_end": qe, "filing_date": fd, "sue": float(sue), "pct": pct, "decile": dec, "refs": refs, "sector": sector, "taken": None, "skip_reason": None,
         "entry_date": None, "entry_open": None, "prev_close": None, "liq_cr": None, "atr14": None, "exit_s8": None, "exit_date60": None}
    if e < 21:
        r["skip_reason"] = "no_history"; return r
    r["prev_close"] = float(c[e - 1])
    r["liq_cr"] = float(np.median([c[k] * v[k] for k in range(e - 20, e)]) / 1e7)
    r["atr14"] = atr14(h, l, c, e - 1)
    r["mode"] = "backfill" if backfill else ("forward" if (e >= len(dts) or dts[e] > today) else "late")
    if r["liq_cr"] < LIQ_CR:
        r["skip_reason"] = "illiquid"
    elif r["prev_close"] < MIN_PX:
        r["skip_reason"] = "price_below_10"
    if e >= len(dts):
        return r
    r["entry_date"], r["entry_open"] = dts[e], float(o[e])
    for H in HOLDS:
        x = exit_with_stop(o, c, e, H, None)
        if x:
            r[f"ret{H}"] = x[0] - COST
            ew = _ew_between(cum, dts[e - 1], dts[x[2]] if x[2] < len(dts) else None)
            if ew is not None:
                r[f"ew{H}"] = ew
    x = exit_with_stop(o, c, e, 60, None)
    if x:
        r["exit_date60"], r["exit_open60"] = dts[x[2]], float(o[x[2]])
        r["r60"] = r["ret60"] / STOP_PCT
        path = [c[k] / o[e] - 1.0 for k in range(e, e + 60)]
        r["mfe60"], r["mae60"] = float(max(path)), float(min(path))
        r["mae_path"] = json.dumps([round(float(min(path[:k])), 4) for k in range(5, 61, 5)])
    x = exit_with_stop(o, c, e, 60, o[e] * (1 - STOP_PCT))
    if x:
        r["ret60_s8"], r["hit_s8"], r["exit_s8"], r["exit_reason_s8"] = x[0] - COST, x[1], dts[x[2]], "stop" if x[1] else "time"
    if r["atr14"]:
        x = exit_with_stop(o, c, e, 60, o[e] - STOP_ATR * r["atr14"])
        if x:
            r["ret60_atr"], r["hit_atr"], r["exit_reason_atr"] = x[0] - COST, x[1], "stop" if x[1] else "time"
    return r


# ---------------------------------------------------------------------------------------------- data access
def _load_px(conn, symbols, since):
    out = {}
    with conn.cursor() as cur:
        cur.execute("""select symbol, trade_date, coalesce(adj_open, open), coalesce(adj_high, high), coalesce(adj_low, low), coalesce(adj_close, close), volume from ohlcv_daily
                       where symbol = any(%s) and trade_date >= %s and coalesce(adj_close, close) > 0 order by symbol, trade_date""", (list(symbols), since))
        for s, d, op, hi, lo, cl, vo in cur.fetchall():
            x = out.setdefault(s, ([], [], [], [], [], []))
            x[0].append(d); x[1].append(float(op or cl)); x[2].append(float(hi or cl)); x[3].append(float(lo or cl)); x[4].append(float(cl)); x[5].append(float(vo or 0))
    return {s: (x[0],) + tuple(np.array(a) for a in x[1:]) for s, x in out.items()}


def run(conn, today: date | None = None) -> dict:
    import pead_scan as PS
    today = today or datetime.now().date()
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("select count(*) from sue_desk_shadow")
        first_run = cur.fetchone()[0] == 0
        start = BACKFILL_FROM if first_run else today - timedelta(days=75)
        cur.execute("select symbol, quarter_end, filing_date, sue from sue_quarterly where sue_flag = 'ok' and sue is not null and filing_date >= %s", (start - timedelta(days=WIN_DAYS + 5),))
        sue_rows = cur.fetchall()
        cur.execute("select symbol, coalesce(sector, industry) from symbols")
        sectors = dict(cur.fetchall())
        cur.execute("select symbol, quarter_end from sue_desk_shadow")
        known = {(s, q) for s, q in cur.fetchall()}
    dec = pit_deciles([((s, q), fd, float(v)) for s, q, fd, v in sue_rows])
    cand = [(s, q, fd, float(v)) + dec[(s, q)] for s, q, fd, v in sue_rows if fd >= start and (s, q) in dec and dec[(s, q)][1] == 10 and s in sectors and (s, q) not in known]
    out = {"first_run": first_run, "scored": sum(1 for s, q, fd, v in sue_rows if fd >= start and (s, q) in dec), "d10_new": len(cand), "written": 0, "marks_updated": 0}
    with conn.cursor() as cur:
        cur.execute("select symbol, quarter_end, filing_date, sue, pct, decile, refs, mode from sue_desk_shadow where ret120 is null")
        open_rows = cur.fetchall()
    syms = {c[0] for c in cand} | {r[0] for r in open_rows}
    if not syms:
        log.info("SUE|DESK|SUMMARY %s", json.dumps({**out, "note": "no new D10 filings and no open rows"}, default=str)); return out
    first = min([c[2] for c in cand] + [r[2] for r in open_rows]) - timedelta(days=60)
    px = _load_px(conn, syms, first)
    cum = PS.ew_cum(PS._ew_daily(conn, first))
    rows = []
    for s, q, fd, v, pct, d_, refs in cand:
        if s in px:
            rows.append(build_row(s, q, fd, v, pct, d_, refs, px[s], sectors.get(s), today, cum, first_run))
    for s, q, fd, v, pct, d_, refs, md in open_rows:
        if s in px:
            r = build_row(s, q, fd, v, pct, d_, refs, px[s], sectors.get(s), today, cum, md == "backfill"); r["mode"] = md; r["_update"] = True; rows.append(r)
    with conn.cursor() as cur:                                                                     # the portfolio is recomputed over every stored row plus the new ones (decisions use only exits known by each entry date)
        cur.execute("select symbol, quarter_end, entry_date, sue, sector, exit_date60, skip_reason from sue_desk_shadow")
        stored = {(a, b): {"symbol": a, "quarter_end": b, "entry_date": c, "sue": d, "sector": e, "exit_date60": f, "skip_reason": None if g in ("max_open_20", "max_sector_4") else g} for a, b, c, d, e, f, g in cur.fetchall()}
    for r in rows:
        stored[(r["symbol"], r["quarter_end"])] = r
    allr = list(stored.values()); portfolio(allr)
    cols = ("filing_date", "sue", "pct", "decile", "refs", "entry_date", "entry_open", "prev_close", "liq_cr", "atr14", "sector", "mode", "taken", "skip_reason",
            "exit_date60", "exit_open60", "ret60", "r60", "mfe60", "mae60", "mae_path", "ret120",
            "ret60_s8", "hit_s8", "exit_s8", "exit_reason_s8", "ret60_atr", "hit_atr", "exit_reason_atr", "ew60", "ew120")
    with conn.cursor() as cur:
        for r in allr:
            vals = [r.get(k) for k in cols]
            if r.get("mode") is None:                                                              # a stored row not rebuilt this run: only the portfolio flags can change
                cur.execute("update sue_desk_shadow set taken = %s, skip_reason = %s where symbol = %s and quarter_end = %s", (r.get("taken"), r.get("skip_reason"), r["symbol"], r["quarter_end"]))
                continue
            cur.execute(f"""insert into sue_desk_shadow (symbol, quarter_end, {', '.join(cols)}, detected_on) values (%s, %s, {', '.join(['%s'] * len(cols))}, %s)
                            on conflict (symbol, quarter_end) do update set {', '.join(f'{k} = coalesce(sue_desk_shadow.{k}, excluded.{k})' for k in cols if k not in ('taken', 'skip_reason'))},
                            taken = excluded.taken, skip_reason = excluded.skip_reason, updated_at = now()""", [r["symbol"], r["quarter_end"], *vals, today])
            if r.get("_update"): out["marks_updated"] += 1
            else:
                out["written"] += 1
                log.info("SUE|DESK|ROW %s", json.dumps({k: r.get(k) for k in ("symbol", "filing_date", "sue", "decile", "entry_date", "mode", "taken", "skip_reason")}, default=str))
    conn.commit()
    with conn.cursor() as cur:
        cur.execute("""select count(*), count(*) filter (where taken), count(ret60) filter (where taken), avg(ret60) filter (where taken), avg(ret60 - ew60) filter (where taken),
                              count(*) filter (where mode = 'backfill'), count(*) filter (where mode = 'forward') from sue_desk_shadow""")
        n, nt, n60, m8, x60, nb, nf = cur.fetchone()
    out.update({"rows": n, "taken": nt, "taken_with_60": n60, "mean_ret60_nostop": None if m8 is None else round(float(m8), 4), "mean_excess60_vs_ew": None if x60 is None else round(float(x60), 4),
                "backfill_rows": nb, "forward_rows": nf})
    log.info("SUE|DESK|SUMMARY %s", json.dumps(out, default=str))
    return out


def run_job() -> dict:
    if mode() == "off":
        return {"skipped": "SUE_DESK=off"}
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
    if mode() == "off":
        log.info("sue_desk not scheduled (SUE_DESK=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=20), timezone=ist), args=["sue_desk", run_job], id="sue_desk_once", replace_existing=True, misfire_grace_time=600)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=20, minute=15, timezone=ist), args=["sue_desk", run_job], id="sue_desk_daily", replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled sue_desk (SUE_DESK=shadow): once 20 minutes after start + Mon-Fri 20:15 IST")

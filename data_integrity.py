"""
data_integrity.py -- data-integrity flags, the daily corporate-action adjustment check, the price-history extension,
and the exclusions a backtest applies (owner's order of 12 Dec 2026, 17:07 IST).

What is in here, and what is deliberately not:

* data_flags (self-creating, RLS on): quarantine_pair / phantom_delivery_date / short_session / data_gap / unexplained_move.
  Nothing LIVE reads it. The daily check and the backtest tooling do.
* check_adjustments(conn): every split / bonus / demerger in corporate_actions is compared with the close-to-close move across its
  ex-date. A split or bonus whose move sits closer to its ratio than to 1.0 is UNADJUSTED (the same rule ingest.apply_adjustments
  uses, which raises and is not scheduled). A demerger carries no ratio, so it is judged by size alone: a move over 25% is a break.
  Findings are logged loudly, quarantined (idempotent) and written to ingestion_runs; prices are never changed.
* extend_history(conn, client, ...): backfill_prices only fetches FORWARD from each symbol's last stored bar, so BACKFILL_YEARS
  cannot lengthen history that is already stored. This fetches BACKWARD from the first stored bar, checks the seam (the vendor
  adjusts history as of the day it is fetched, so old bars fetched today can sit on a different adjustment basis from bars stored
  earlier) and refuses to stitch across a mismatch. Never overwrites an existing bar. NOT scheduled: it runs only when called.
* apply_exclusions(ctx, flags): for a backtest context only. Short-session volumes are replaced by the median of the neighbouring
  sessions (so they stop dragging volume baselines), phantom delivery dates are dropped from the delivery series.
  quarantined(flags, symbol, day) lets the backtest skip rows whose price window crosses a quarantined event.

Switches: DQ_ADJ_CHECK (on|off, default on), DQ_ADJ_TIME_IST (default 19:20). Behaviour of the live report is untouched.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, timedelta

log = logging.getLogger("data_integrity")

TABLE = "data_flags"
SOURCE = "data_integrity"
PRE_DAYS = 90            # a trade opened this long before the ex-date can span it (longest hold in the model is well inside this)
POST_DAYS = 380          # the break stays inside the 252-session lookbacks (200-day gate, 52-week high) for about this long
BREAK_PCT = 0.25         # a demerger that moves the close by more than this is a break (quarantined)
MINOR_PCT = 0.03         # between this and BREAK_PCT it is a minor demerger break: flagged unexplained_move, not quarantined
KINDS = ("quarantine_pair", "phantom_delivery_date", "short_session", "data_gap", "unexplained_move")

DDL = [
    f"""create table if not exists {TABLE} (
          id         bigserial primary key,
          kind       text not null,
          symbol     text,
          from_date  date not null,
          to_date    date,
          reason     text not null,
          details    jsonb not null default '{{}}'::jsonb,
          source     text not null,
          created_at timestamptz not null default now())""",
    f"create unique index if not exists data_flags_uq on {TABLE} (kind, coalesce(symbol, ''), from_date)",
    f"create index if not exists data_flags_kind_idx on {TABLE} (kind, symbol, from_date)",
    f"alter table {TABLE} enable row level security",
]


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for stmt in DDL:
            cur.execute(stmt)
    conn.commit()


# ------------------------------------------------------------------------------------------------ adjustment check
def expected_ratio(kind: str, a: float, b: float) -> float | None:
    """Price ratio an UNADJUSTED series shows across the ex-date. Split 1:N -> a/b. Bonus X:Y (X new per Y held) -> b/(a+b), as ingest uses."""
    if kind == "split":
        e = (a / b) if b else None
    elif kind == "bonus":
        e = (b / (a + b)) if (a + b) else None
    else:
        return None
    return e if e and 0 < e < 0.95 else None


def classify(kind: str, a, b, observed: float | None) -> str:
    """'unadjusted' | 'demerger_break' | 'demerger_minor' | 'ok' | 'no_data'."""
    if observed is None or observed <= 0:
        return "no_data"
    if kind in ("split", "bonus"):
        if a is None or b is None:
            return "ok"
        e = expected_ratio(kind, float(a), float(b))
        if e is None:
            return "ok"
        return "unadjusted" if observed < (1.0 + e) / 2.0 else "ok"
    if kind == "demerger":
        m = abs(observed - 1.0)
        return "demerger_break" if m > BREAK_PCT else ("demerger_minor" if m > MINOR_PCT else "ok")
    return "ok"


EVENTS_SQL = """
select e.symbol, e.ex_date, e.action_type, e.ratio_from, e.ratio_to, o1.c1, o0.c0
from corporate_actions e
left join lateral (select close c1 from ohlcv_daily o where o.symbol = e.symbol and o.trade_date >= e.ex_date and o.trade_date <= e.ex_date + 10
                   order by o.trade_date limit 1) o1 on true
left join lateral (select close c0 from ohlcv_daily o where o.symbol = e.symbol and o.trade_date < e.ex_date and o.trade_date >= e.ex_date - 10
                   order by o.trade_date desc limit 1) o0 on true
where e.action_type in ('split', 'bonus', 'demerger') %s
order by e.ex_date, e.symbol
"""


def observed_moves(conn, since: date | None = None) -> list[dict]:
    where, args = ("and e.ex_date >= %s", (since,)) if since else ("", ())
    with conn.cursor() as cur:
        cur.execute(EVENTS_SQL % where, args)
        rows = cur.fetchall()
    out = []
    for sym, ex, kind, a, b, c1, c0 in rows:
        obs = (float(c1) / float(c0)) if c1 and c0 and float(c0) > 0 else None
        out.append({"symbol": sym, "ex_date": ex, "action_type": kind, "ratio_from": a, "ratio_to": b,
                    "observed": obs, "verdict": classify(kind, a, b, obs)})
    return out


def _flag(conn, kind, symbol, from_date, to_date, reason, details, source=SOURCE) -> bool:
    import json
    with conn.cursor() as cur:
        cur.execute(f"""insert into {TABLE} (kind, symbol, from_date, to_date, reason, details, source)
                        values (%s, %s, %s, %s, %s, %s::jsonb, %s)
                        on conflict (kind, coalesce(symbol, ''), from_date) do nothing""",
                    (kind, symbol, from_date, to_date, reason, json.dumps(details, default=str), source))
        return cur.rowcount == 1


def check_adjustments(conn, since: date | None = None, write: bool = True) -> dict:
    """Judge every split / bonus / demerger. Returns counts and the new findings; never raises on a finding, never changes a price."""
    ensure_schema(conn) if write else None
    moves = observed_moves(conn, since)
    new, known = [], 0
    for m in moves:
        v = m["verdict"]
        if v not in ("unadjusted", "demerger_break", "demerger_minor"):
            continue
        ex = m["ex_date"]
        added = False
        if v == "demerger_minor":                      # small break, no quarantine: recorded so a reader can see it
            if write:
                _flag(conn, "unexplained_move", m["symbol"], ex, None, "demerger_minor_price_break_ratio_unknown",
                      {"ex_date": str(ex), "observed_close_ratio": round(m["observed"], 4), "verdict": v})
            continue
        reason = "bonus_or_split_unadjusted" if v == "unadjusted" else "demerger_price_break_ratio_unknown"
        if write:
            added = _flag(conn, "quarantine_pair", m["symbol"], ex - timedelta(days=PRE_DAYS), ex + timedelta(days=POST_DAYS), reason,
                          {"ex_date": str(ex), "action_type": m["action_type"], "observed_close_ratio": round(m["observed"], 4),
                           "ratio": None if m["ratio_from"] is None else f"{m['ratio_from']}:{m['ratio_to']}", "verdict": v})
        if added or not write:
            new.append({**m, "ex_date": str(ex), "verdict": v})
        else:
            known += 1
    if write:
        conn.commit()
    unadj = [n for n in new if n["verdict"] == "unadjusted"]
    brk = [n for n in new if n["verdict"] == "demerger_break"]
    for n in unadj:
        log.error("DQ|ADJ|UNADJUSTED %s %s %s ratio %s:%s observed close ratio %.4f -> quarantined; prices are NOT adjusted",
                  n["symbol"], n["ex_date"], n["action_type"], n["ratio_from"], n["ratio_to"], n["observed"])
    for n in brk:
        log.warning("DQ|ADJ|DEMERGER_BREAK %s %s close ratio %.4f (no demerger ratio in corporate_actions) -> quarantined",
                    n["symbol"], n["ex_date"], n["observed"])
    log.info("DQ|ADJ|SUMMARY events=%d new_unadjusted=%d new_demerger_breaks=%d already_flagged=%d no_data=%d", len(moves), len(unadj), len(brk), known,
             sum(1 for m in moves if m["verdict"] == "no_data"))
    return {"events": len(moves), "new": new, "new_unadjusted": unadj, "new_demerger_breaks": brk, "already_flagged": known,
            "no_data": sum(1 for m in moves if m["verdict"] == "no_data")}


def enabled() -> bool:
    return os.environ.get("DQ_ADJ_CHECK", "on").strip().lower() != "off"


def run_daily() -> dict:
    """The scheduled job. Opens its own connection; writes one ingestion_runs row; a NEW unadjusted split/bonus makes the run 'failed' (loud)."""
    if not enabled():
        return {"skipped": "DQ_ADJ_CHECK=off"}
    import ingest
    conn = ingest.connect()
    try:
        res = check_adjustments(conn)
        bad = res["new_unadjusted"]
        status = "failed" if bad else "success"
        err = None if not bad else "; ".join(f"{n['symbol']} {n['ex_date']} {n['action_type']} observed {n['observed']:.4f}" for n in bad[:10])
        ingest._run_log(conn, "adjustment_check", status, len(res["new"]), err)
        return {"status": status, "events": res["events"], "new": len(res["new"]), "new_unadjusted": len(bad), "new_demerger_breaks": len(res["new_demerger_breaks"])}
    except Exception as exc:                                                      # noqa: BLE001
        try:
            conn.rollback()
            ingest._run_log(conn, "adjustment_check", "failed", 0, f"{type(exc).__name__}: {exc}"[:500])
        except Exception:                                                         # noqa: BLE001
            pass
        log.exception("DQ|ADJ|ERROR the adjustment check itself failed")
        return {"status": "failed", "error": type(exc).__name__}
    finally:
        conn.close()


def extend_enabled() -> bool:
    return os.environ.get("DQ_EXTEND_HISTORY", "off").strip().lower() == "on"


def _extend_stats(conn) -> dict:
    with conn.cursor() as cur:
        cur.execute("select count(*), min(trade_date), max(trade_date), count(distinct trade_date), count(distinct symbol) from ohlcv_daily")
        n, d0, d1, sessions, syms = cur.fetchone()
    return {"rows": int(n), "first": str(d0), "last": str(d1), "sessions": int(sessions), "symbols": int(syms)}


def run_extend() -> dict:
    """Owner, 12 Dec 17:35 IST: run extend_history after the push. Gated by DQ_EXTEND_HISTORY=on (default off). Waits (status 'waiting_for_token', logged at ERROR) when there is no valid Upstox
    token: it expires at 03:30 IST daily and a weekend has no login. Resumable (extend_history skips a symbol whose first bar is already at the target). Once a run finishes with nothing failed,
    later runs only say so. Writes ohlcv_daily rows older than each symbol's first stored bar; never touches an existing bar. Logs `DQ|EXTEND|SUMMARY` with before / after and the oldest date reached."""
    if not extend_enabled():
        return {"skipped": "DQ_EXTEND_HISTORY=off"}
    import ingest
    from upstox_client import TokenStore, UpstoxClient
    conn = ingest.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("select status from ingestion_runs where job = 'history_extension' order by id desc limit 1")
            last = cur.fetchone()
        if last and last[0] == "success" and os.environ.get("DQ_EXTEND_FORCE", "off").lower() != "on":
            log.info("DQ|EXTEND|SUMMARY already complete (latest run success); set DQ_EXTEND_FORCE=on to run again")
            return {"status": "already_complete"}
        store = TokenStore()
        if store.valid_token() is None:
            log.error("DQ|EXTEND|ERROR no valid Upstox token (expires 03:30 IST daily): waiting for the next login; retried Mon-Fri 20:00 IST")
            ingest._run_log(conn, "history_extension", "failed", 0, "waiting_for_token")
            return {"status": "waiting_for_token"}
        before = _extend_stats(conn)
        res = extend_history(conn, UpstoxClient(store=store))
        after = _extend_stats(conn)
        summary = {"before": before, "after": after, "bars_added": after["rows"] - before["rows"], **{k: res[k] for k in ("target_start", "symbols_to_extend", "symbols_extended")},
                   "seam_mismatch": len(res["seam_mismatch"]), "no_older_data": len(res["no_older_data"]), "failed": len(res["failed"]), "failed_symbols": res["failed"][:20]}
        log.info("DQ|EXTEND|SUMMARY %s", json.dumps(summary, default=str, separators=(",", ":")))
        ok = not res["failed"]
        ingest._run_log(conn, "history_extension", "success" if ok else "failed", summary["bars_added"], None if ok else f"{len(res['failed'])} symbols failed: {','.join(res['failed'][:10])}")
        return {"status": "success" if ok else "partial", **summary}
    except Exception as exc:                                                      # noqa: BLE001
        try:
            conn.rollback()
            ingest._run_log(conn, "history_extension", "failed", 0, f"{type(exc).__name__}: {exc}"[:500])
        except Exception:                                                         # noqa: BLE001
            pass
        log.exception("DQ|EXTEND|ERROR history extension failed")
        return {"status": "failed", "error": type(exc).__name__}
    finally:
        conn.close()


def schedule(scheduler, guarded, ist) -> None:
    """Daily, Mon-Fri, after the 19:00 data-quality and 19:10 reconciliation jobs and before the 19:30 surge report."""
    if not enabled():
        log.info("adjustment_check not scheduled (DQ_ADJ_CHECK=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    h, m = (int(x) for x in os.environ.get("DQ_ADJ_TIME_IST", "19:20").split(":"))
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=h, minute=m, timezone=ist), args=["adjustment_check", run_daily],
                      id="adjustment_check", replace_existing=True, misfire_grace_time=3600, coalesce=True, max_instances=1)
    log.info("Scheduled adjustment_check Mon-Fri %02d:%02d IST (DQ_ADJ_CHECK=on)", h, m)


def schedule_extend(scheduler, guarded, ist) -> None:
    """History extension, only when DQ_EXTEND_HISTORY=on: once ~2 minutes after the process starts, then Mon-Fri 20:00 IST until a run completes (a weekend start has no token)."""
    if not extend_enabled():
        return
    from datetime import datetime
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=2), timezone=ist), args=["history_extension", run_extend], id="history_extension_once", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=20, minute=0, timezone=ist), args=["history_extension", run_extend], id="history_extension", replace_existing=True,
                      misfire_grace_time=3600, coalesce=True, max_instances=1)
    log.info("Scheduled history_extension (DQ_EXTEND_HISTORY=on): once at start + Mon-Fri 20:00 IST")


# ------------------------------------------------------------------------------------------------ flags for backtests
@dataclass
class Flags:
    quarantine: dict = field(default_factory=dict)       # symbol -> [(from_date, to_date, reason)]
    short_sessions: set = field(default_factory=set)     # {date}
    phantom_delivery: set = field(default_factory=set)   # {date}
    data_gaps: set = field(default_factory=set)          # {date}
    loaded: bool = True                                  # False when the flags table could not be read


def load_flags(conn) -> Flags:
    f = Flags()
    try:
        with conn.cursor() as cur:
            cur.execute(f"select kind, symbol, from_date, to_date, reason from {TABLE} where kind in ('quarantine_pair','short_session','phantom_delivery_date','data_gap')")
            rows = cur.fetchall()
    except Exception:                                                            # noqa: BLE001  (table absent = no flags, say so)
        conn.rollback()
        log.warning("DQ|FLAGS table %s is absent: no exclusions applied", TABLE)
        f.loaded = False
        return f
    for kind, sym, d0, d1, reason in rows:
        if kind == "quarantine_pair" and sym:
            f.quarantine.setdefault(sym, []).append((d0, d1 or d0, reason))
        elif kind == "short_session":
            f.short_sessions.add(d0)
        elif kind == "phantom_delivery_date":
            f.phantom_delivery.add(d0)
        elif kind == "data_gap":
            f.data_gaps.add(d0)
    return f


def quarantined(flags: Flags, symbol: str, day) -> bool:
    d = date.fromisoformat(day[:10]) if isinstance(day, str) else (day if type(day) is date else day.date())
    return any(a <= d <= b for a, b, _ in flags.quarantine.get(symbol, ()))


def apply_exclusions(ctx, flags: Flags) -> dict:
    """Backtest contexts only. Returns what it changed (counted, so the report can say)."""
    import numpy as np
    changed = {"volume_bars_replaced": 0, "delivery_rows_dropped": 0}
    if ctx.data is not None and flags.short_sessions:
        sd = {np.datetime64(d, "D") for d in flags.short_sessions}
        for sym, df in ctx.data.frames.items():
            dates = df["trade_date"].values.astype("datetime64[D]")
            mask = np.isin(dates, list(sd))
            if not mask.any():
                continue
            v = df["volume"].astype(float).copy()
            v[mask] = np.nan
            fill = v.rolling(11, center=True, min_periods=1).median()
            df["volume"] = v.fillna(fill)
            changed["volume_bars_replaced"] += int(mask.sum())
        ctx.cache.clear()
    if ctx.delivery and flags.phantom_delivery:
        pd_ = np.array(sorted(np.datetime64(d, "D") for d in flags.phantom_delivery))
        for sym, (dates, pct) in list(ctx.delivery.items()):
            keep = ~np.isin(dates, pd_)
            if not keep.all():
                changed["delivery_rows_dropped"] += int((~keep).sum())
                ctx.delivery[sym] = (dates[keep], pct[keep])
        ctx.cache.clear()
    return changed


# ------------------------------------------------------------------------------------------------ live read (owner, 12 Dec 17:35 IST: same push as the Phase 1 switch)
def live_mode(env=None) -> str:
    """off | shadow | on. SURGE_V3_DQ when set, else the Phase 1 master (SURGE_V3_PHASE1). off = 79e24f4: nothing here runs. shadow = counted and logged, nothing excluded. on = enforced."""
    import surge_v3 as V3
    env = os.environ if env is None else env
    raw = env.get("SURGE_V3_DQ")
    if raw is None or raw.strip() == "":
        return V3.master(env)
    v = raw.strip().lower()
    if v not in V3.VALUES:
        log.error("SURGE_V3_DQ=%r is not off|shadow|on; using off", raw)
        return "off"
    return v


def live_apply(conn, ctx, mode: str | None = None) -> dict:
    """The production loader's hook (surge_data.build_ctx). Reads the flags once. Quarantined symbols (a window that contains the as-of day) are recorded on ctx.quarantined, which the report skips
    (counted as data_quarantined); phantom delivery dates are dropped from ctx.delivery. Under `shadow` both are only counted and logged. Never raises: a failure is logged at ERROR and the
    report runs as before. Never writes."""
    mode = live_mode() if mode is None else mode
    if mode == "off":
        return {"mode": "off"}
    out = {"mode": mode, "quarantined": [], "phantom_dates_in_window": 0, "delivery_rows_dropped": 0}
    try:
        import numpy as np
        flags = load_flags(conn)
        if not flags.loaded:
            log.error("DQ|LIVE|ERROR the flags table could not be read: no quarantine and no phantom-date exclusion on this run")
            out["error"] = "flags_unreadable"
            return out
        as_of = ctx.day(len(ctx.panels.cal) - 1)
        out["as_of"] = str(as_of)
        q = sorted(s for s in ctx.panels.close.columns if quarantined(flags, s, as_of))
        out["quarantined"] = q
        if flags.phantom_delivery and ctx.delivery:
            pd_ = np.array(sorted(np.datetime64(d, "D") for d in flags.phantom_delivery))
            for sym, (dates, pct) in list(ctx.delivery.items()):
                hit = np.isin(dates, pd_)
                if hit.any():
                    out["delivery_rows_dropped"] += int(hit.sum())
                    if mode == "on":
                        ctx.delivery[sym] = (dates[~hit], pct[~hit])
            out["phantom_dates_in_window"] = len({str(d) for d in pd_ if d >= np.datetime64(ctx.panels.cal[0].date(), "D")})
        if mode == "on":
            ctx.quarantined = frozenset(q)
            ctx.cache.clear()
        log.info("DQ|LIVE|%s quarantined=%s phantom_rows=%d", mode, ",".join(q) or "-", out["delivery_rows_dropped"])
    except Exception as exc:                                                     # noqa: BLE001
        log.error("DQ|LIVE|ERROR %s: %s (report runs without the exclusions)", type(exc).__name__, str(exc)[:200])
        out["error"] = str(exc)[:200]
    return out


# ------------------------------------------------------------------------------------------------ history extension
def extend_history(conn, client, years: int | None = None, symbols: list | None = None, limit: int | None = None, tol: float = 0.002) -> dict:
    """Fetch BACKWARD from each symbol's first stored bar to today - years. The fetch overlaps the first stored bar; the ratio of the stored
    close to the fetched close on that day is the seam factor. Inside `tol` the older bars are inserted (ON CONFLICT DO NOTHING: an existing bar is
    never touched). Outside it the symbol is skipped and flagged (kind data_gap), because stitching would put a false price break into history.
    Resumable: a symbol whose first bar is already at the target is not fetched again."""
    ensure_schema(conn)
    years = years if years is not None else int(os.environ.get("BACKFILL_YEARS", "3"))
    target = date.today() - timedelta(days=365 * years)
    with conn.cursor() as cur:
        cur.execute("""select s.symbol, s.upstox_instrument_key, min(o.trade_date)
                       from symbols s join ohlcv_daily o on o.symbol = s.symbol
                       where s.upstox_instrument_key is not null and (s.is_active or s.series = 'INDEX')
                         and (%s::text[] is null or s.symbol = any(%s))
                       group by s.symbol, s.upstox_instrument_key
                       having min(o.trade_date) > %s + 7
                       order by s.symbol""", (symbols, symbols, target))
        todo = cur.fetchall()
    if limit:
        todo = todo[:limit]
    res = {"target_start": str(target), "symbols_to_extend": len(todo), "symbols_extended": 0, "bars_added": 0, "seam_mismatch": [], "no_older_data": [], "failed": []}
    for symbol, key, first in todo:
        failed: list = []
        try:
            candles = client.historical_daily(key, target, first, label=symbol, failures=failed)
        except Exception as exc:                                                  # noqa: BLE001
            log.error("DQ|EXTEND fetch failed for %s: %s", symbol, exc)
            res["failed"].append(symbol)
            continue
        if failed:
            res["failed"].append(symbol)
        rows = []
        for c in candles:
            ts = c[0][:10] if isinstance(c[0], str) else None
            if ts:
                rows.append((ts, c[1], c[2], c[3], c[4], int(c[5] or 0)))
        seam = [r for r in rows if r[0] == str(first)]
        older = [r for r in rows if r[0] < str(first)]
        if not older:
            res["no_older_data"].append(symbol)
            continue
        with conn.cursor() as cur:
            cur.execute("select close from ohlcv_daily where symbol = %s and trade_date = %s", (symbol, first))
            stored = cur.fetchone()
        if seam and stored and float(seam[0][4]) > 0:
            f = float(stored[0]) / float(seam[0][4])
            if abs(f - 1.0) > tol:
                log.error("DQ|EXTEND seam mismatch %s: stored close %s vs fetched %s on %s (factor %.4f) -> older bars NOT stitched", symbol, stored[0], seam[0][4], first, f)
                _flag(conn, "data_gap", symbol, first, None, "history_extension_seam_mismatch", {"factor": round(f, 5), "target_start": str(target)})
                conn.commit()
                res["seam_mismatch"].append({"symbol": symbol, "factor": round(f, 5)})
                continue
        elif not seam:
            log.warning("DQ|EXTEND %s: the fetch did not return the first stored bar (%s), so the seam cannot be checked -> older bars NOT stitched", symbol, first)
            _flag(conn, "data_gap", symbol, first, None, "history_extension_seam_unchecked", {"target_start": str(target)})
            conn.commit()
            res["seam_mismatch"].append({"symbol": symbol, "factor": None})
            continue
        with conn.cursor() as cur:
            cur.executemany("""insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values (%s,%s,%s,%s,%s,%s,%s)
                               on conflict (symbol, trade_date) do nothing""", [(symbol, *r) for r in older])
        conn.commit()
        res["symbols_extended"] += 1
        res["bars_added"] += len(older)
    log.info("DQ|EXTEND target %s: %d symbols to extend, %d extended, %d bars added, %d seam mismatches, %d without older data, %d failed",
             target, res["symbols_to_extend"], res["symbols_extended"], res["bars_added"], len(res["seam_mismatch"]), len(res["no_older_data"]), len(res["failed"]))
    return res

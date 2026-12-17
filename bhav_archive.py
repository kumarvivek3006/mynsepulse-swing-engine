"""
SURVIVOR-FREE PRICE HISTORY from the NSE bhavcopy archive (owner's order of 17 Dec 2026 22:07 IST, R-97).

Why. `ohlcv_daily` holds today's 533 symbols only, so every study since 11 Dec is survivor-only (the delisted, merged, suspended and index-dropped names are missing, and they are the losers). The NSE archive
keeps one file per trading day for EVERY traded security. The 17 Dec probe (DATAPROBE|px_bhav_2019_zip, px_bhav_2021) showed both the old cm bhavcopy zip (2019) and the full bhavcopy (2021) reachable from Railway.

What it stores. Per (security, month), the daily arrays of open / high / low / close / PREVIOUS CLOSE / volume for series EQ, BE, BZ, keyed by ISIN (stable across symbol changes; 'SYM:<symbol>' when the file has none).
PREVIOUS CLOSE is the exchange's own corporate-action-adjusted previous close, so close / prev_close - 1 is a split- and bonus-free daily return even for a stock that no longer exists: the study chains those.
Whole months only (the current month is never stored), one month written in one transaction (a half month is never stored), months are processed newest first.
Sources per day: date <= 2024-07-05 the cm zip `content/historical/EQUITIES/<YYYY>/<MON>/cm<DD><MON><YYYY>bhav.csv.zip`; later the full bhavcopy `products/content/sec_bhavdata_full_<DDMMYYYY>.csv`;
the other one is tried when the first answers 404. Both 404 on a weekday = a market holiday. 403 / 429 / network errors stop the run (8 in a row); the month is retried next slot.
Politeness: one request at a time, BHAV_SLEEP (0.5 s), at most BHAV_MAX_REQUESTS (900) requests per run. No credential. Writes only `bhav_months` and `bhav_px` (self-creating, RLS on).
Storage (measured 17 Dec on the first month: 3,022 securities = 4.9 MB, i.e. ~460 MB for 2019-2026, far above the 110-125 MB first estimated): only securities averaging at least BHAV_MIN_TURNOVER_CR (default Rs 3.0 crore a day over the month; the first filter at 1.0 kept 1,700-1,800 of ~2,900 securities and cost ~1.7 MB a month) are kept and the high / low arrays are not stored; the run stops when the database passes BHAV_MAX_DB_MB (default 400; the Supabase free plan allows 500 MB, 290 MB were used).
Run: once ~14 minutes after start and daily 20:35, 21:20, 22:20, 23:20 IST (BHAV_SLOTS). BHAV_ARCHIVE=off disables. BHAV_FROM (default 2019-01-01).
Logs: BHAV|MONTH (per month), BHAV|SUMMARY, BHAV|ERROR.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import threading
import time
import zipfile
from datetime import date, datetime, timedelta

log = logging.getLogger("bhav")
ARC = "https://nsearchives.nseindia.com"
SERIES = ("EQ", "BE", "BZ")
OLD_END = date(2024, 7, 5)
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_lock = threading.Lock()

DDL = ["""create table if not exists bhav_months (month date primary key, status text not null, days int not null default 0, rows int not null default 0, tries int not null default 0, fetched_at timestamptz not null default now(), note text)""",
       """create table if not exists bhav_px (
            key text not null, month date not null, symbol text not null, series text, d smallint[] not null, o real[] not null, h real[] not null, l real[] not null, c real[] not null, pc real[] not null, v bigint[] not null,
            primary key (key, month))""",
       "alter table bhav_months enable row level security", "alter table bhav_px enable row level security"]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("BHAV_ARCHIVE", "on") or "on").strip().lower() != "off"


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


def url_old(d: date) -> str:
    return f"{ARC}/content/historical/EQUITIES/{d.year}/{MON[d.month - 1]}/cm{d.day:02d}{MON[d.month - 1]}{d.year}bhav.csv.zip"


def url_full(d: date) -> str:
    return f"{ARC}/products/content/sec_bhavdata_full_{d.day:02d}{d.month:02d}{d.year}.csv"


def _num(x):
    try:
        v = float(str(x).strip().replace(",", ""))
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def parse_day(content: bytes, kind: str) -> list[dict]:
    """Rows {symbol, series, isin, o, h, l, c, pc, v} of one file. kind 'zip' (old cm bhavcopy) or 'csv' (full bhavcopy). A row with a missing price or a non-positive previous close is skipped."""
    if kind == "zip":
        zf = zipfile.ZipFile(io.BytesIO(content))
        text = zf.read(zf.namelist()[0]).decode("utf-8-sig", errors="replace")
    else:
        text = content.decode("utf-8-sig", errors="replace")
    rd = csv.DictReader(io.StringIO(text))
    out = []
    for r in rd:
        r = {(k or "").strip().upper(): (v or "").strip() for k, v in r.items()}
        ser = r.get("SERIES")
        if ser not in SERIES:
            continue
        if kind == "zip":
            o, h, l, c, pc, v = (_num(r.get(k)) for k in ("OPEN", "HIGH", "LOW", "CLOSE", "PREVCLOSE", "TOTTRDQTY"))
            isin = r.get("ISIN") or ""
        else:
            o, h, l, c, pc, v = (_num(r.get(k)) for k in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "PREV_CLOSE", "TTL_TRD_QNTY"))
            isin = ""
        sym = r.get("SYMBOL")
        if not sym or None in (o, h, l, c, pc) or pc <= 0 or c <= 0:
            continue
        out.append({"symbol": sym, "series": ser, "isin": isin, "o": o, "h": h, "l": l, "c": c, "pc": pc, "v": int(v or 0)})
    return out


def fetch_day(session, d: date):
    """(rows, source) or (None, 'holiday') when both sources answer 404; raises RuntimeError('blocked') on 403 / 429 and the underlying error on a network failure."""
    order = [("zip", url_old(d)), ("csv", url_full(d))] if d <= OLD_END else [("csv", url_full(d)), ("zip", url_old(d))]
    for kind, url in order:
        r = session.get(url, timeout=40)
        if r.status_code in (403, 429):
            raise RuntimeError("blocked")
        if r.status_code == 404:
            continue
        if r.status_code != 200:
            continue
        try:
            rows = parse_day(r.content, kind)
        except Exception:                                                           # noqa: BLE001
            continue
        if rows:
            return rows, kind
    return None, "holiday"


def month_days(m: date) -> list[date]:
    d, out = m, []
    while d.month == m.month:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def write_month(conn, m: date, per_day: dict) -> int:
    """One month, one transaction: arrays per security. per_day: date -> rows."""
    acc: dict = {}
    for d in sorted(per_day):
        for r in per_day[d]:
            key = r["isin"] or f"SYM:{r['symbol']}"
            a = acc.setdefault(key, {"symbol": r["symbol"], "series": r["series"], "d": [], "o": [], "h": [], "l": [], "c": [], "pc": [], "v": []})
            a["symbol"], a["series"] = r["symbol"], r["series"]
            a["d"].append(d.day)
            for k in ("o", "h", "l", "c", "pc", "v"):
                a[k].append(r[k])
    min_cr = float(os.environ.get("BHAV_MIN_TURNOVER_CR", "3.0") or 0)
    seen = len(acc)
    for key in [k for k, a in acc.items() if min_cr > 0 and (sum(c * v for c, v in zip(a["c"], a["v"])) / max(1, len(a["c"])) / 1e7) < min_cr]:
        del acc[key]                                                                         # a security trading under BHAV_MIN_TURNOVER_CR (Rs crore a day, month average) is not a tradable name for any study here
    for a in acc.values():
        a["h"], a["l"] = [], []                                                              # high and low are not needed by the close-to-close and open-entry studies; dropping them halves the row
    log.info("BHAV|FILTER %s kept=%d of %d (min turnover Rs %.2f Cr a day)", m, len(acc), seen, min_cr)
    with conn.cursor() as cur:
        cur.execute("delete from bhav_px where month = %s", (m,))
        for key, a in acc.items():
            cur.execute("insert into bhav_px (key, month, symbol, series, d, o, h, l, c, pc, v) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (key, m, a["symbol"], a["series"], a["d"], a["o"], a["h"], a["l"], a["c"], a["pc"], a["v"]))
        cur.execute("""insert into bhav_months (month, status, days, rows, tries, note) values (%s,'done',%s,%s,1,null)
                       on conflict (month) do update set status='done', days=excluded.days, rows=excluded.rows, tries=bhav_months.tries+1, fetched_at=now(), note=null""", (m, len(per_day), len(acc)))
    conn.commit()
    return len(acc)


def todo_months(conn, start: date, today: date) -> list[date]:
    with conn.cursor() as cur:
        cur.execute("select month from bhav_months where status='done'")
        done = {r[0] for r in cur.fetchall()}
    out, m = [], date(today.year, today.month, 1)
    m = date(m.year - 1, 12, 1) if m.month == 1 else date(m.year, m.month - 1, 1)             # the last COMPLETE month
    while m >= date(start.year, start.month, 1):
        if m not in done:
            out.append(m)
        m = date(m.year - 1, 12, 1) if m.month == 1 else date(m.year, m.month - 1, 1)
    return out


def run_months(conn, session, start: date, today: date | None = None, max_requests: int | None = None, sleep: float | None = None) -> dict:
    max_requests = int(os.environ.get("BHAV_MAX_REQUESTS", "900")) if max_requests is None else max_requests
    sleep = float(os.environ.get("BHAV_SLEEP", "0.5")) if sleep is None else sleep
    today = today or date.today()
    st = {"months_todo": 0, "months_done": 0, "requests": 0, "days": 0, "holidays": 0, "rows": 0, "stopped": None}
    months = todo_months(conn, start, today)
    st["months_todo"] = len(months)
    streak = 0
    cap_mb = float(os.environ.get("BHAV_MAX_DB_MB", "400") or 0)
    for m in months:
        if cap_mb > 0:
            with conn.cursor() as cur:
                cur.execute("select pg_database_size(current_database()) / 1048576.0")
                size_mb = float(cur.fetchone()[0])
            if size_mb > cap_mb:
                st["stopped"] = f"database {size_mb:.0f} MB is over BHAV_MAX_DB_MB={cap_mb:.0f}"
                log.error("BHAV|ERROR storage guard: %s", st["stopped"])
                break
        days = month_days(m)
        if st["requests"] + 2 * len(days) > max_requests and st["months_done"] > 0:
            st["stopped"] = "request budget used"
            break
        per_day, hol, failed = {}, 0, False
        for d in days:
            try:
                rows, src = fetch_day(session, d)
                st["requests"] += 2 if src == "holiday" else 1
                streak = 0
            except Exception as exc:                                                # noqa: BLE001
                streak += 1
                st["requests"] += 1
                log.error("BHAV|ERROR %s: %s", d, str(exc)[:80] if isinstance(exc, RuntimeError) else type(exc).__name__)
                failed = True
                if streak >= 8:
                    st["stopped"] = "8 consecutive 403 / 429 / network errors"
                break
            if rows is None:
                hol += 1
            else:
                per_day[d] = rows
            time.sleep(sleep)
        if st["stopped"]:
            break
        if failed:                                                                  # this month is retried in the next slot; the streak carries over, so a wall of errors stops the run after 8
            continue
        if len(per_day) < 10:                                                       # a month with fewer than 10 sessions is a failed month, not a quiet one
            with conn.cursor() as cur:
                cur.execute("insert into bhav_months (month, status, days, tries, note) values (%s,'short',%s,1,%s) on conflict (month) do update set status='short', days=%s, tries=bhav_months.tries+1, fetched_at=now(), note=%s",
                            (m, len(per_day), f"{len(per_day)} sessions", len(per_day), f"{len(per_day)} sessions"))
            conn.commit()
            log.error("BHAV|ERROR %s: only %d sessions found", m, len(per_day))
            continue
        n = write_month(conn, m, per_day)
        st["months_done"] += 1
        st["days"] += len(per_day)
        st["holidays"] += hol
        st["rows"] += n
        log.info("BHAV|MONTH %s sessions=%d holidays_or_missing=%d securities=%d", m, len(per_day), hol, n)
    log.info("BHAV|SUMMARY %s", ";".join(f"{k}={v}" for k, v in st.items()))
    return st


def run_job() -> dict:
    if not enabled():
        return {"skipped": "BHAV_ARCHIVE=off"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            ensure_schema(conn)
            cli = NSEClient()
            return run_months(conn, cli.session, datetime.strptime(os.environ.get("BHAV_FROM", "2019-01-01"), "%Y-%m-%d").date())
        finally:
            conn.close()
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("bhav_archive not scheduled (BHAV_ARCHIVE=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=14), timezone=ist), args=["bhav_archive", run_job], id="bhav_archive_once", replace_existing=True, misfire_grace_time=600)
    slots = [s.strip() for s in os.environ.get("BHAV_SLOTS", "20:35,21:20,22:20,23:20").split(",") if s.strip()]
    for s in slots:
        h, m = s.split(":")
        scheduler.add_job(guarded, CronTrigger(hour=int(h), minute=int(m), timezone=ist), args=["bhav_archive", run_job], id=f"bhav_archive_{h}_{m}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled bhav_archive (BHAV_ARCHIVE=on): once at start + daily %s IST", ", ".join(slots))

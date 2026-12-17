"""
15-MINUTE INTRADAY STORE, TARGETED (Phase 3 item 3, owner order of 17 Dec 2026; approved 17:25 IST item 4: "15-min store build").

Why targeted: a full store (500 symbols x 4.7 years x 25 bars) is about 15 million rows, far over what the database can hold next to the 231 MB already used. The validation needs the 15-minute path
only around the signals it replays (the entry / trigger order, the stop-or-target order on the bars that matter, the Event desk's gap days). `min15_wanted.csv` (symbol, from_date, to_date; in the
repository, produced by the replay) lists exactly those windows; this module fetches the months that cover them from Upstox (V3 historical candles, 15-minute, ONE MONTH PER REQUEST, Analytics Token,
read-only) and stores only the SESSIONS inside the wanted windows, as one row per (symbol, session) with the five series as compact arrays (about 300 bytes after compression; 40k sessions = about 15 MB).

Tables (self-creating, schema of the connection, add-only):
  min15_sessions (symbol, trade_date, t smallint[] minutes since midnight IST, o, h, l, c real[], v bigint[], fetched_at)   primary key (symbol, trade_date)
  min15_requests (symbol, month date, status int, sessions int, fetched_at, note)                                          primary key (symbol, month): a month already fetched (status 200) is never fetched again

Rules: the token is read from UPSTOX_ANALYTICS_TOKEN (never logged, never stored, removed from any response text before it is logged); every request waits MIN15_SLEEP seconds (default 0.3, about 3 per
second, inside Upstox's published limits); one run makes at most MIN15_MAX_REQUESTS requests (default 1500) so a run never holds the scheduler for long, and the next run continues where this one stopped;
401 / 403 stops the run at once (a token problem, logged once, no retry storm); 429 stops the run for this slot (logged); any other failure is recorded in min15_requests and retried on a later run at most
3 times. An unknown or inactive symbol, or one without an instrument key, is recorded and skipped. Nothing in the live report path reads these tables. MIN15_STORE=off disables the schedule (default on).
Run: once ~6 minutes after the process starts and Mon-Fri 21:05 IST and 22:05 IST.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote

log = logging.getLogger(__name__)
BASE = os.environ.get("UPSTOX_API_BASE", "https://api.upstox.com")
ENV_TOKEN = "UPSTOX_ANALYTICS_TOKEN"
WANTED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "min15_wanted.csv")
MAX_TRIES = 3
_lock = threading.Lock()

DDL = ["""create table if not exists min15_sessions (
            symbol text not null, trade_date date not null, t smallint[] not null, o real[] not null, h real[] not null, l real[] not null, c real[] not null, v bigint[] not null,
            fetched_at timestamptz not null default now(), primary key (symbol, trade_date))""",
       """create table if not exists min15_requests (
            symbol text not null, month date not null, status int not null, sessions int not null default 0, tries int not null default 1, fetched_at timestamptz not null default now(), note text,
            primary key (symbol, month))"""]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("MIN15_STORE", "on") or "on").strip().lower() != "off"


def token(env=None) -> str | None:
    v = ((os.environ if env is None else env).get(ENV_TOKEN) or "").strip()
    return v or None


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


# ---------------------------------------------------------------------------------------------- the wanted list
def parse_wanted(text: str) -> dict:
    """symbol -> sorted list of (from_date, to_date) windows, overlapping or touching windows merged. Header: symbol,from_date,to_date (ISO dates)."""
    out: dict = {}
    for r in csv.DictReader(io.StringIO(text)):
        sym = (r.get("symbol") or "").strip()
        try:
            a, b = date.fromisoformat(r["from_date"].strip()), date.fromisoformat(r["to_date"].strip())
        except (KeyError, ValueError, AttributeError):
            continue
        if sym and a <= b:
            out.setdefault(sym, []).append((a, b))
    for sym, w in out.items():
        w.sort()
        m = [list(w[0])]
        for a, b in w[1:]:
            if a <= m[-1][1] + timedelta(days=1):
                m[-1][1] = max(m[-1][1], b)
            else:
                m.append([a, b])
        out[sym] = [(a, b) for a, b in m]
    return out


def months_needed(windows: list) -> list:
    """The first-of-month dates whose month overlaps any window."""
    ms = set()
    for a, b in windows:
        y, m = a.year, a.month
        while (y, m) <= (b.year, b.month):
            ms.add(date(y, m, 1))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return sorted(ms)


def in_windows(d: date, windows: list) -> bool:
    return any(a <= d <= b for a, b in windows)


# ---------------------------------------------------------------------------------------------- the response
def parse_candles(payload, windows: list) -> dict:
    """{trade_date: {"t": [...], "o": [...], ...}} for the sessions inside `windows`. Candle = [timestamp ISO with +05:30, open, high, low, close, volume, oi], newest first (as Upstox returns them).
    A malformed candle is skipped; the session keeps its bars in time order."""
    candles = ((payload or {}).get("data") or {}).get("candles") or []
    by: dict = {}
    for c in candles:
        try:
            ts = datetime.fromisoformat(str(c[0]))
            d = ts.date()
            if not in_windows(d, windows):
                continue
            o, h, l, cl, v = float(c[1]), float(c[2]), float(c[3]), float(c[4]), int(float(c[5]))
        except (ValueError, TypeError, IndexError):
            continue
        by.setdefault(d, []).append((ts.hour * 60 + ts.minute, o, h, l, cl, v))
    out = {}
    for d, bars in by.items():
        bars.sort()
        out[d] = {"t": [x[0] for x in bars], "o": [x[1] for x in bars], "h": [x[2] for x in bars], "l": [x[3] for x in bars], "c": [x[4] for x in bars], "v": [x[5] for x in bars]}
    return out


def _prefix(text, tok: str, n: int = 100) -> str:
    s = (text or "").replace("\r", " ").replace("\n", " ")
    if tok:
        s = s.replace(tok, "***")
    return s[:n]


def _default_get(url: str, headers: dict):
    import requests
    return requests.get(url, headers=headers, timeout=30, allow_redirects=False)


def month_range(first: date) -> tuple:
    nxt = date(first.year + (first.month == 12), 1 if first.month == 12 else first.month + 1, 1)
    return first, nxt - timedelta(days=1)


# ---------------------------------------------------------------------------------------------- the run
def run(conn, wanted_text: str | None = None, get=None, env=None, sleep=time.sleep, today: date | None = None) -> dict:
    """One slice: fetch up to MIN15_MAX_REQUESTS (symbol, month) pairs not yet fetched, store the wanted sessions. Returns the counters."""
    env = os.environ if env is None else env
    tok = token(env)
    tot = {"wanted_symbols": 0, "pairs_total": 0, "pairs_done_before": 0, "requests": 0, "ok": 0, "sessions": 0, "failed": 0, "skipped_no_key": 0, "stopped": None}
    if tok is None:
        log.info("MIN15|SKIP no %s", ENV_TOKEN)
        tot["stopped"] = "no_token"
        return tot
    text = wanted_text if wanted_text is not None else (open(WANTED_FILE).read() if os.path.exists(WANTED_FILE) else "")
    wanted = parse_wanted(text)
    tot["wanted_symbols"] = len(wanted)
    if not wanted:
        log.info("MIN15|SKIP no wanted windows (%s)", WANTED_FILE)
        tot["stopped"] = "no_wanted"
        return tot
    get = get or _default_get
    ensure_schema(conn)
    today = today or date.today()
    max_req = int(env.get("MIN15_MAX_REQUESTS", "1500"))
    pause = float(env.get("MIN15_SLEEP", "0.3"))
    headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    with conn.cursor() as cur:
        cur.execute("select symbol, upstox_instrument_key from symbols where upstox_instrument_key is not null")
        keys = dict(cur.fetchall())
        cur.execute("select symbol, month, status, tries from min15_requests")
        done = {(s, m): (st, tr) for s, m, st, tr in cur.fetchall()}
    pairs = [(s, m) for s in sorted(wanted) for m in months_needed(wanted[s]) if m <= today]
    tot["pairs_total"] = len(pairs)
    for s, m in pairs:
        st = done.get((s, m))
        if st is not None and (st[0] == 200 or st[1] >= MAX_TRIES):
            tot["pairs_done_before"] += 1
    for s, m in pairs:
        st = done.get((s, m))
        if st is not None and (st[0] == 200 or st[1] >= MAX_TRIES):
            continue
        if tot["requests"] >= max_req:
            tot["stopped"] = "request_budget"
            break
        key = keys.get(s.split("~")[0])
        if key is None:
            tot["skipped_no_key"] += 1
            _record(conn, s, m, 0, 0, (st[1] + 1) if st else 1, "no_instrument_key")
            continue
        a, b = month_range(m)
        url = f"{BASE}/v3/historical-candle/{quote(key, safe='')}/minutes/15/{min(b, today).isoformat()}/{a.isoformat()}"
        tot["requests"] += 1
        try:
            resp = get(url, headers)
            code = resp.status_code
            body = getattr(resp, "text", "")
        except Exception as exc:                                                              # noqa: BLE001
            code, body = -1, type(exc).__name__
        if code in (401, 403):
            log.error("MIN15|ERROR status=%s: the Analytics Token was refused; the run stops (no retries). body=%s", code, _prefix(body, tok))
            tot["stopped"] = f"auth_{code}"
            break
        if code == 429:
            log.error("MIN15|ERROR status=429: rate limited; the run stops for this slot")
            tot["stopped"] = "rate_limited"
            break
        if code != 200:
            tot["failed"] += 1
            _record(conn, s, m, code, 0, (st[1] + 1) if st else 1, _prefix(body, tok, 80))
            sleep(pause)
            continue
        try:
            import json as _json
            sess = parse_candles(_json.loads(body), wanted[s])
        except Exception as exc:                                                              # noqa: BLE001
            tot["failed"] += 1
            _record(conn, s, m, -2, 0, (st[1] + 1) if st else 1, f"parse:{type(exc).__name__}")
            sleep(pause)
            continue
        _store(conn, s, sess)
        _record(conn, s, m, 200, len(sess), (st[1] + 1) if st else 1, None)
        tot["ok"] += 1
        tot["sessions"] += len(sess)
        sleep(pause)
    log.info("MIN15|SUMMARY %s", ";".join(f"{k}={v}" for k, v in tot.items()))
    return tot


def _store(conn, symbol: str, sessions: dict) -> None:
    with conn.cursor() as cur:
        for d, x in sessions.items():
            cur.execute("""insert into min15_sessions (symbol, trade_date, t, o, h, l, c, v) values (%s,%s,%s,%s,%s,%s,%s,%s)
                           on conflict (symbol, trade_date) do nothing""", (symbol, d, x["t"], x["o"], x["h"], x["l"], x["c"], x["v"]))
    conn.commit()


def _record(conn, symbol: str, month: date, status: int, sessions: int, tries: int, note) -> None:
    with conn.cursor() as cur:
        cur.execute("""insert into min15_requests (symbol, month, status, sessions, tries, note) values (%s,%s,%s,%s,%s,%s)
                       on conflict (symbol, month) do update set status = excluded.status, sessions = excluded.sessions, tries = excluded.tries, fetched_at = now(), note = excluded.note""",
                    (symbol, month, status, sessions, tries, note))
    conn.commit()


def run_job() -> dict:
    if not enabled():
        return {"skipped": "MIN15_STORE=off"}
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
        log.info("min15_store not scheduled (MIN15_STORE=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=6), timezone=ist), args=["min15_store", run_job], id="min15_store_once", replace_existing=True, misfire_grace_time=600)
    for h in (21, 22):
        scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=h, minute=5, timezone=ist), args=["min15_store", run_job], id=f"min15_store_{h}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled min15_store (MIN15_STORE=on): once at start + Mon-Fri 21:05 and 22:05 IST")

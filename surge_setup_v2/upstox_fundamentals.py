"""
Upstox Analytics fundamentals for setup v2 (owner, 23 Dec 2026 18:20 IST: "We have already API feed from upstox related to stock financials, you may leverage that").
Why: swing.fundamentals_quarterly carries no ROCE, debt / equity or operating cash flow and swing.shareholding no pledge, so the Wyckoff quality gate and three red flags had no data.
What: for the v2 universe (top 250 by 20-day traded value, at or above Rs 10 crore) store the raw bodies of key-ratios, cash-flow (yearly), income-statement (quarterly),
share-holdings and corporate-actions in swing.surge_setup_v2_fundamentals, one row per symbol x endpoint, refreshed when older than REFRESH_DAYS.
The token (UPSTOX_ANALYTICS_TOKEN, a Railway variable) is sent as the Bearer and never logged. Paced at 4 calls a second. Never raises into the scheduler.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger("surge.setup_v2.fund")
BASE = os.environ.get("UPSTOX_API_BASE", "https://api.upstox.com")
FUND = "/v2/fundamentals"
ENDPOINTS = {"key-ratios": "", "cash-flow": "type=consolidated&time_period=yearly&fs=true", "income-statement": "type=consolidated&time_period=quarterly&fs=true",
             "share-holdings": "", "corporate-actions": "", "balance-sheet": "type=consolidated&fs=true"}          # key-ratios carry ROE but no debt / equity: D/E comes from the balance sheet
PACE, REFRESH_DAYS, TIMEOUT, RETRY_429 = 0.5, 6, 20, 3                    # 23 Dec: 190 of 308 calls answered 429 at 4 a second: 2 a second plus back-off
DDL = ["""create table if not exists surge_setup_v2_fundamentals (symbol text not null, isin text, endpoint text not null, status int, body jsonb, fetched_at timestamptz not null default now(),
          primary key (symbol, endpoint))""", "alter table surge_setup_v2_fundamentals enable row level security"]


def token() -> str | None:
    return (os.environ.get("UPSTOX_ANALYTICS_TOKEN") or "").strip() or None


def _get(url, headers):
    import requests
    return requests.get(url, headers=headers, timeout=TIMEOUT, allow_redirects=False)


def ensure(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


def universe_isins(conn, n: int = 250, floor_cr: float = 10.0) -> list[tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute("""with tv as (select symbol, percentile_cont(0.5) within group (order by coalesce(close, 0) * coalesce(volume, 0)) / 1e7 as cr
                                   from ohlcv_daily where trade_date > (select max(trade_date) from ohlcv_daily) - 30 group by symbol)
                       select s.symbol, s.isin from tv join symbols s on s.symbol = tv.symbol where s.isin is not null and tv.cr >= %s order by tv.cr desc limit %s""", (floor_cr, n))
        return [(a, b) for a, b in cur.fetchall()]


def standalone_on(env=None) -> bool:
    """R-179: with SURGE_HEALTH=v2, a statement that comes back with no consolidated history is fetched again as standalone (companies without subsidiaries,
    and some insurers / banks, publish standalone accounts only). Otherwise exactly as before."""
    return ((os.environ if env is None else env).get("SURGE_HEALTH", "off") or "off").strip().lower() == "v2"


def _empty_consolidated(body) -> bool:
    """A consolidated statement body whose every history list is empty (the 24 Dec bodies of SBILIFE, IRFC, PAGEIND, BANDHANBNK ...)."""
    if not isinstance(body, dict) or str(body.get("type", "consolidated")).lower() != "consolidated":
        return False
    lists = [body.get("history")] + [x.get("history") for k in ("income_statement", "cash_flow") for x in (body.get(k) or []) if isinstance(x, dict)]
    lists = [x for x in lists if x is not None]
    return bool(lists) and all(isinstance(x, list) and not x for x in lists)


def collect(conn, get=None, sleep=time.sleep, now=None, pairs=None) -> dict:
    tok = token()
    if not tok:
        log.warning("SURGE|SETUPV2|FUND skipped: UPSTOX_ANALYTICS_TOKEN not set")
        return {"skipped": "no token"}
    get = get or _get
    ensure(conn)
    now = now or datetime.now(timezone.utc)
    if pairs is None:
        from .watchlist_flow import universe_unified, universe_floor_cr                 # R-177: fundamentals for the one universe (floor, no top-250 cap)
        pairs = universe_isins(conn, 2000, universe_floor_cr()) if universe_unified() else universe_isins(conn)
    with conn.cursor() as cur:
        cur.execute("select symbol, endpoint, fetched_at, body from surge_setup_v2_fundamentals where status = 200")
        sa = standalone_on()
        fresh = {(s, e) for s, e, at, b in cur.fetchall() if at is not None and now - at < timedelta(days=REFRESH_DAYS) and not (sa and _empty_consolidated(b))}
    out = {"symbols": len(pairs), "calls": 0, "ok": 0, "statuses": {}}
    for sym, isin in pairs:
        for ep, q in ENDPOINTS.items():
            if (sym, ep) in fresh:
                continue
            url = f"{BASE}{FUND}/{isin}/{ep}" + (f"?{q}" if q else "")
            status, body = None, None
            try:
                r = get(url, {"Authorization": f"Bearer {tok}", "Accept": "application/json"})
                for k in range(RETRY_429):
                    if r.status_code != 429:
                        break
                    sleep(2.0 * (k + 1))                                              # back off 2, 4, 6 seconds, then give up until the next run
                    r = get(url, {"Authorization": f"Bearer {tok}", "Accept": "application/json"})
                status = r.status_code
                if status == 200:
                    j = json.loads(r.text)
                    body = j.get("data", j) if isinstance(j, dict) else j
                if status == 200 and sa and "type=consolidated" in q and _empty_consolidated(body):   # R-179: no consolidated accounts -> the standalone ones
                    sleep(PACE)
                    r2 = get(url.replace("type=consolidated", "type=standalone"), {"Authorization": f"Bearer {tok}", "Accept": "application/json"})
                    out["standalone_calls"] = out.get("standalone_calls", 0) + 1
                    if r2.status_code == 200:
                        j2 = json.loads(r2.text)
                        b2 = j2.get("data", j2) if isinstance(j2, dict) else j2
                        if isinstance(b2, dict):
                            body = {**b2, "type": "standalone"}
            except Exception as exc:                                                    # noqa: BLE001
                status = -1
                log.warning("SURGE|SETUPV2|FUND %s %s %s", sym, ep, type(exc).__name__)
            finally:
                sleep(PACE)
            out["calls"] += 1
            out["statuses"][str(status)] = out["statuses"].get(str(status), 0) + 1
            if status == 200:
                out["ok"] += 1
            with conn.cursor() as cur:
                cur.execute("insert into surge_setup_v2_fundamentals (symbol, isin, endpoint, status, body, fetched_at) values (%s,%s,%s,%s,%s::jsonb,%s) "
                            "on conflict (symbol, endpoint) do update set isin = excluded.isin, status = excluded.status, fetched_at = excluded.fetched_at, "
                            "body = case when excluded.status = 200 then excluded.body else surge_setup_v2_fundamentals.body end",
                            (sym, isin, ep, status, json.dumps(body) if body is not None else None, now))
            conn.commit()
    log.info("SURGE|SETUPV2|FUND|SUMMARY %s", json.dumps(out))
    return out


def load(conn) -> dict:
    """symbol -> {endpoint: body} of the stored bodies (last good body kept on a failed refresh)."""
    with conn.cursor() as cur:
        cur.execute("select to_regclass('surge_setup_v2_fundamentals')")
        if cur.fetchone()[0] is None:
            return {}
        cur.execute("select symbol, endpoint, body from surge_setup_v2_fundamentals where body is not null")
        out = {}
        for s, e, b in cur.fetchall():
            out.setdefault(s, {})[e] = b if not isinstance(b, str) else json.loads(b)
        return out

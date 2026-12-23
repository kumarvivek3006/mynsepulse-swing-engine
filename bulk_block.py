"""
bulk_block.py — R-119 item 9c (owner's order of 22 Dec 2026): the BULK / BLOCK DEAL collector. BULK_BLOCK = off | on, DEFAULT OFF: nothing is scheduled and nothing is fetched.
Known issue 41: the historical bulk / block API returns HTML, so the past cannot be backfilled; only the LATEST file from the NSE archive is reachable (`/content/equities/bulk.csv`, `.../block.csv`). A daily collector therefore
builds the history FORWARD from the day it is switched on. The table `bulk_block_deals` (self-creating, RLS; one row per deal, primary key on the full row so a re-read of the same file adds nothing) holds trade date, symbol, kind,
client, side, quantity, price, remarks. Nothing reads it yet: a smart-money part needs months of data and a test first (the history test needs the owner-supplied export, handover Section 15). The parser is header-tolerant
(column names matched case-insensitively by keyword) and fails loudly: a file without the symbol / side / quantity columns logs `BULK|ERROR` and stores nothing. One job a day (BULK_BLOCK_SLOTS, default 20:05 IST) shares the
results_xbrl lock; 403 / 429 stop the job.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from datetime import datetime

import results_xbrl as RX

log = logging.getLogger("bulk.block")
FILES = {"bulk": "/content/equities/bulk.csv", "block": "/content/equities/block.csv"}
DDL = ["""create table if not exists bulk_block_deals (
            trade_date date not null, symbol text not null, kind text not null, client text not null, side text not null, quantity bigint not null, price numeric not null, remarks text not null default '',
            fetched_at timestamptz not null default now(), primary key (trade_date, symbol, kind, client, side, quantity, price))""",
       "alter table bulk_block_deals enable row level security"]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("BULK_BLOCK", "off") or "off").strip().lower() == "on"


def _col(header, *keys):
    for i, h in enumerate(header):
        hl = h.lower()
        if all(k in hl for k in keys):
            return i
    return None


def _date(s):
    s = (s or "").strip()
    for f in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%B-%Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def parse_deals(text: str, kind: str) -> list:
    """[(trade_date, symbol, kind, client, side 'BUY'|'SELL', quantity, price, remarks)]. Raises ValueError when the symbol / side / quantity columns are not found."""
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 1:
        return []
    h = [c.strip().strip('"') for c in rows[0]]
    ix = {"date": _col(h, "date"), "sym": _col(h, "symbol"), "client": _col(h, "client"), "side": _col(h, "buy"), "qty": _col(h, "quantity"), "price": _col(h, "price"), "rem": _col(h, "remark")}
    if any(ix[k] is None for k in ("sym", "side", "qty", "price", "date")):
        raise ValueError(f"unexpected header {h[:10]}")
    out = []
    for r in rows[1:]:
        try:
            d = _date(r[ix["date"]])
            side = r[ix["side"]].strip().upper()
            side = "BUY" if side.startswith("B") else "SELL" if side.startswith("S") else None
            q = int(float(re.sub(r"[,\s]", "", r[ix["qty"]])))
            p = float(re.sub(r"[,\s]", "", r[ix["price"]]))
        except (ValueError, IndexError):
            continue
        sym = r[ix["sym"]].strip()
        if d is None or side is None or not sym or q <= 0 or p <= 0:
            continue
        out.append((d, sym, kind, (r[ix["client"]].strip() if ix["client"] is not None else ""), side, q, p, (r[ix["rem"]].strip() if ix["rem"] is not None else "")))
    return out


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for q in DDL:
            cur.execute(q)
    conn.commit()


def store(conn, deals: list) -> int:
    n = 0
    with conn.cursor() as cur:
        for d in deals:
            cur.execute("insert into bulk_block_deals (trade_date, symbol, kind, client, side, quantity, price, remarks) values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing", d)
            n += cur.rowcount
    conn.commit()
    return n


def run_job() -> dict:
    if not enabled():
        return {"skipped": "BULK_BLOCK=off"}
    import time as _time
    t0 = _time.monotonic()
    while not RX._lock.acquire(blocking=False):                                         # R-163: wait for the XBRL job instead of skipping silently (23 Dec: the first run was lost)
        if _time.monotonic() - t0 > 2700:
            log.warning("BULK|SKIP the results_xbrl job held the shared NSE lock for 45 minutes: today's bulk / block files are skipped")
            return {"skipped": "results_xbrl running for 45 minutes"}
        _time.sleep(60)
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            ensure_schema(conn)
            sess = NSEClient().session
            st = {}
            for kind, path in FILES.items():
                r = sess.get(RX.ARC + path, timeout=30)
                if r.status_code in (403, 429):
                    st[kind] = f"stopped {r.status_code}"
                    break
                if r.status_code != 200:
                    st[kind] = f"http {r.status_code}"
                    continue
                try:
                    deals = parse_deals(r.text, kind)
                except ValueError as exc:
                    log.error("BULK|ERROR %s: %s", kind, exc)
                    st[kind] = "bad header"
                    continue
                st[kind] = {"read": len(deals), "new": store(conn, deals)}
            log.info("BULK|SUMMARY %s", json.dumps(st, default=str, separators=(",", ":")))
            return st
        finally:
            conn.close()
    finally:
        RX._lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("bulk_block not scheduled (BULK_BLOCK=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    for s in [x.strip() for x in os.environ.get("BULK_BLOCK_SLOTS", "20:05").split(",") if x.strip()]:
        h, m = s.split(":")
        scheduler.add_job(guarded, CronTrigger(hour=int(h), minute=int(m), timezone=ist), args=["bulk_block", run_job], id=f"bulk_block_{h}_{m}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled bulk_block (BULK_BLOCK=on)")

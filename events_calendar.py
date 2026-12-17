"""
EVENTS CALENDAR FEED (Phase 3 item 2, owner order of 17 Dec 2026). `events_calendar` (symbol, event_date, event_type results|agm|ex_date|other, description, is_confirmed) was EMPTY, so the
earnings-date gate / `earnings_unknown` 0.5R modifier the owner wants to test could not be measured. Two sources, one writer:

  1. NSE board meetings (the intimation of the meeting that will consider the quarterly results is the earnings date): NSEClient._get_json("/api/corporate-board-meetings"), the same session,
     headers and retry the corporate-actions sync already uses. Rows whose purpose mentions "financial result" or "results" are event_type `results`; "annual general" -> `agm`; any other board
     meeting -> `board_meeting`. is_confirmed = True (an exchange intimation).
  2. CSV fallback, for when NSE refuses: load_csv(conn, text) with the header symbol,event_date,event_type,description,is_confirmed (event_date ISO or dd-Mon-YYYY; is_confirmed optional, default true).

Rules: only symbols already in `symbols` are written (the table references it); ON CONFLICT DO NOTHING, an existing row is never changed; a response whose shape is not understood (no recognisable
rows, or rows without a date) is logged at ERROR with the field names of the first record and writes nothing: fail loudly. Read-only for every other table. NOTHING in the live report path reads
this table yet: it feeds the offline events studies, and any live use (an earnings modifier) waits for the owner's D-SQ approval. EVENTS_SYNC=off disables the schedule (default on).
Run: once ~4 minutes after the process starts, then Mon-Fri 19:55 IST; window = today - EVENTS_BACK_DAYS (default 400) .. today + EVENTS_FWD_DAYS (default 90), fetched in 90-day windows.
"""
from __future__ import annotations

import csv
import io
import logging
import os
from datetime import date, datetime, timedelta

log = logging.getLogger(__name__)
TYPES = ("results", "agm", "ex_date", "board_meeting", "other")


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("EVENTS_SYNC", "on") or "on").strip().lower() != "off"


def _date(raw) -> date | None:
    s = str(raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:11] if fmt == "%d-%b-%Y" else s[:10], fmt).date()
        except ValueError:
            continue
    return None


def classify(purpose: str, desc: str = "") -> str:
    t = f"{purpose} {desc}".lower()
    if "financial result" in t or "results" in t or "quarterly result" in t:
        return "results"
    if "annual general" in t or " agm" in t:
        return "agm"
    return "board_meeting"


def parse_board_meetings(payload) -> tuple[list[tuple], int, list]:
    """(rows (symbol, date, type, description), rows_seen, first_record_keys). Rows without a symbol or a parseable date are counted in rows_seen only."""
    rows = payload if isinstance(payload, list) else (payload.get("data") if isinstance(payload, dict) else None) or []
    out, keys = [], sorted(rows[0].keys()) if rows and isinstance(rows[0], dict) else []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = (r.get("symbol") or r.get("bm_symbol") or "").strip().upper()
        d = _date(r.get("bm_date") or r.get("date") or r.get("meetingDate"))
        purpose = (r.get("bm_purpose") or r.get("purpose") or "").strip()
        desc = (r.get("bm_desc") or r.get("description") or "").strip()
        if sym and d:
            out.append((sym, d, classify(purpose, desc), (purpose + (" | " + desc if desc else ""))[:300]))
    return out, len(rows), keys


def _write(conn, rows: list[tuple], confirmed: bool = True) -> dict:
    with conn.cursor() as cur:
        cur.execute("select symbol from symbols")
        known = {r[0] for r in cur.fetchall()}
        written = unknown = 0
        for sym, d, et, desc, *rest in rows:
            if sym not in known:
                unknown += 1
                continue
            cur.execute("""insert into events_calendar (symbol, event_date, event_type, description, is_confirmed) values (%s,%s,%s,%s,%s)
                           on conflict (symbol, event_date, event_type) do nothing""", (sym, d, et, desc, rest[0] if rest else confirmed))
            written += cur.rowcount
    conn.commit()
    return {"written": written, "unknown_symbol": unknown}


def _effective_back(conn, today: date, back: int) -> int:
    """A long EVENTS_BACK_DAYS is a one-off backfill. When the table already reaches back to within 60 days of the requested start (and holds a real history), only the last EVENTS_REFRESH_DAYS (default 120) are re-fetched, so a nine-year window is not pulled from NSE again on every restart and every weekday."""
    refresh = int(os.environ.get("EVENTS_REFRESH_DAYS", "120"))
    if back <= max(400, refresh + 30):
        return back
    try:
        with conn.cursor() as cur:
            cur.execute("select min(event_date), count(*) from events_calendar")
            lo, n = cur.fetchone()
    except Exception:                                                             # noqa: BLE001
        return back
    if lo is not None and n and n > 1000 and lo <= today - timedelta(days=back - 60):
        log.info("EVENTS|BACKFILL already complete (table starts %s, requested start %s): refreshing the last %d days only", lo, today - timedelta(days=back), refresh)
        return refresh
    return back


def sync_nse(conn, nse, today: date | None = None, back_days: int | None = None, fwd_days: int | None = None) -> dict:
    today = today or date.today()
    back = back_days if back_days is not None else int(os.environ.get("EVENTS_BACK_DAYS", "400"))
    fwd = fwd_days if fwd_days is not None else int(os.environ.get("EVENTS_FWD_DAYS", "90"))
    back = _effective_back(conn, today, back)
    cur_d, end = today - timedelta(days=back), today + timedelta(days=fwd)
    tot = {"windows": 0, "rows_seen": 0, "parsed": 0, "written": 0, "unknown_symbol": 0, "windows_failed": 0}
    while cur_d <= end:
        w_end = min(cur_d + timedelta(days=89), end)
        tot["windows"] += 1
        try:
            payload = nse._get_json("/api/corporate-board-meetings", {"index": "equities", "from_date": cur_d.strftime("%d-%m-%Y"), "to_date": w_end.strftime("%d-%m-%Y")})
            rows, seen, keys = parse_board_meetings(payload)
            tot["rows_seen"] += seen
            if seen and not rows:
                log.error("EVENTS|ERROR %s..%s: %d records but none with a symbol and a date; field names of the first record: %s -> nothing written for this window", cur_d, w_end, seen, keys)
                tot["windows_failed"] += 1
            else:
                tot["parsed"] += len(rows)
                w = _write(conn, rows)
                tot["written"] += w["written"]; tot["unknown_symbol"] += w["unknown_symbol"]
        except Exception as exc:                                                  # noqa: BLE001
            log.error("EVENTS|ERROR %s..%s: %s", cur_d, w_end, type(exc).__name__)
            tot["windows_failed"] += 1
            try:
                conn.rollback()
            except Exception:                                                     # noqa: BLE001
                pass
        cur_d = w_end + timedelta(days=1)
    log.info("EVENTS|SUMMARY %s", ";".join(f"{k}={v}" for k, v in tot.items()))
    if tot["parsed"] == 0:
        log.error("EVENTS|ERROR no event rows parsed from NSE in %d windows: the table stays as it was; use the CSV fallback or check the endpoint", tot["windows"])
    return tot


def load_csv(conn, text: str) -> dict:
    """CSV fallback. Strict: a bad row is counted and skipped with its line number, never guessed."""
    rd = csv.DictReader(io.StringIO(text))
    need = {"symbol", "event_date", "event_type"}
    if not rd.fieldnames or not need <= {f.strip().lower() for f in rd.fieldnames}:
        raise ValueError(f"CSV needs the columns {sorted(need)} (optional: description, is_confirmed); got {rd.fieldnames}")
    rows, bad = [], []
    for n, r in enumerate(rd, start=2):
        r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        d, et = _date(r.get("event_date")), r.get("event_type", "").lower()
        if not r.get("symbol") or d is None or et not in TYPES:
            bad.append(n)
            continue
        conf = r.get("is_confirmed", "true").lower() not in ("false", "0", "no", "n")
        rows.append((r["symbol"].upper(), d, et, r.get("description", "")[:300], conf))
    out = _write(conn, rows)
    out.update({"rows": len(rows), "bad_lines": bad})
    log.info("EVENTS|CSV %s", out)
    return out


def run_sync() -> dict:
    if not enabled():
        return {"skipped": "EVENTS_SYNC=off"}
    import ingest
    from nse_client import NSEClient
    conn = ingest.connect()
    try:
        return sync_nse(conn, NSEClient())
    finally:
        conn.close()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("events_calendar not scheduled (EVENTS_SYNC=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=4), timezone=ist), args=["events_calendar", run_sync], id="events_calendar_once", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=19, minute=55, timezone=ist), args=["events_calendar", run_sync], id="events_calendar", replace_existing=True, misfire_grace_time=3600, coalesce=True, max_instances=1)
    log.info("Scheduled events_calendar (EVENTS_SYNC=on): once at start + Mon-Fri 19:55 IST")

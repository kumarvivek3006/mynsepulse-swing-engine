"""
corp_announcements.py - R-163 (owner, 23 Dec 2026 23:0x IST: "Build the code for engine to interpret based on the information on corp announcement / news feed"; shadow first).

COLLECTOR: NSE corporate announcements (`/api/corporate-announcements?index=equities&from_date=DD-MM-YYYY&to_date=DD-MM-YYYY`), the last 3 days on every run, through the
engine's own NSE session (cookies primed). The response field names are NOT verified from this workspace (no route to NSE): the parser is name-tolerant (symbol / desc /
attchmntText / an_dt / sort_date / seq_id, matched case-insensitively) and FAILS LOUDLY: a payload that is not a list of dicts with a symbol and a text logs CORPANN|ERROR and
stores nothing. The first run logs CORPANN|NAMES with the keys seen, so the mapping can be checked against a real file.

INTERPRETER (interpret()): keyword rules on the subject and text -> one category, a polarity (+1 / 0 / -1) and the matched words. Categories:
  results, order_win, buyback, bonus_split, dividend, fund_raise (dilution), pledge_created, pledge_released, promoter_buy, promoter_sell, management_exit,
  rating_upgrade, rating_downgrade, regulatory_action, litigation, merger_acquisition, capacity_expansion, operations_disruption, other.
Rules are hand-written, not fitted; they are a reading aid, never a trading rule.

MODE: CORP_ANN = off | shadow (default off). shadow: collect, interpret and store; the Surge route shows a status line and the latest items on the Health page. Nothing reads it
for a signal, a tier, a level or a card until the owner approves (R-163: "collect and tag in shadow first"). Table swing.corp_announcements (self-creating, RLS on).
Schedule: 5 minutes after start, then Mon-Fri 08:40, 13:10 and 18:40 IST. Shares the results_xbrl lock (one NSE fetcher at a time), waiting up to 15 minutes for it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger("corp.ann")
IST = timezone(timedelta(hours=5, minutes=30))
PATH = "/api/corporate-announcements"
DDL = ["""create table if not exists corp_announcements (
           symbol text not null, seq text not null, an_time timestamptz, subject text, body text, category text, polarity int, matched text[],
           fetched_at timestamptz not null default now(), primary key (symbol, seq))""",
       "alter table corp_announcements enable row level security",
       "create index if not exists corp_announcements_time on corp_announcements (an_time desc)"]
_names_logged = False

RULES = [  # (category, polarity, all-of word groups: each group is any-of)
    ("regulatory_action", -1, [("action(s) initiated or orders passed", "actions initiated or orders passed", "action initiated or order passed"),]),   # NSE's Reg 30 subject for actions / orders by authorities (23 Dec live check)
    ("pledge_released", 1, [("pledge", "encumbrance"), ("release", "revocation", "revoked", "released")]),
    ("pledge_created", -1, [("pledge", "encumbrance"), ("creation", "created", "invocation", "invoked")]),
    ("promoter_buy", 1, [("promoter", "sast", "regulation 29", "acquisition of shares"), ("acqui", "purchase", "bought")]),
    ("promoter_sell", -1, [("promoter", "sast", "regulation 29"), ("disposal", "sale of shares", "sold", "offer for sale")]),
    ("buyback", 1, [("buyback", "buy-back", "buy back")]),
    ("order_win", 1, [("order", "contract", "letter of award", "letter of intent", "work order", "loa"), ("receiv", "bag", "secur", "award", "win", "won", "bagging")]),
    ("rating_downgrade", -1, [("rating",), ("downgrade", "lowered", "revised downward", "negative watch")]),
    ("rating_upgrade", 1, [("rating",), ("upgrade", "raised", "revised upward", "positive")]),
    ("regulatory_action", -1, [("sebi", "income tax", "gst", "enforcement directorate", "cbi", "regulator", "show cause", "search", "raid"), ("order", "notice", "penalty", "search", "survey", "action", "show cause")]),
    ("management_exit", -1, [("resign", "cessation"), ("chief financial", "cfo", "chief executive", "ceo", "managing director", "auditor", "statutory auditor", "whole-time director")]),
    ("operations_disruption", -1, [("fire", "shutdown", "suspension of operations", "strike", "lockout", "accident", "explosion"),]),
    ("capacity_expansion", 1, [("commission", "commercial production", "capacity expansion", "new plant", "expansion")]),
    ("fund_raise", -1, [("qualified institutions placement", "qip", "preferential", "rights issue", "fund raising", "warrants", "raising of funds")]),
    ("bonus_split", 1, [("bonus", "sub-division", "split")]),
    ("dividend", 0, [("dividend",)]),
    ("merger_acquisition", 0, [("acquisition", "amalgamation", "merger", "scheme of arrangement", "demerger")]),
    ("litigation", -1, [("litigation", "arbitration", "legal proceeding", "claim against")]),
    ("results", 0, [("financial result", "results for the quarter", "audited results", "unaudited results")]),
]


def mode(env=None) -> str:
    v = ((os.environ if env is None else env).get("CORP_ANN", "off") or "off").strip().lower()
    return v if v in ("off", "shadow") else "off"


def interpret(subject: str | None, body: str | None) -> dict:
    """Category, polarity and matched words for one announcement (first rule whose every word group matches wins)."""
    txt = f"{subject or ''} {body or ''}".lower()
    for cat, pol, groups in RULES:
        hits = []
        for g in groups:
            m = next((w for w in g if (re.search(r"\b" + re.escape(w), txt) if len(w) <= 4 else w in txt)), None)
            if m is None:
                break
            hits.append(m)
        else:
            return {"category": cat, "polarity": pol, "matched": hits}
    return {"category": "other", "polarity": 0, "matched": []}


def _pick(d: dict, *names):
    low = {k.lower(): v for k, v in d.items()}
    for n in names:
        if n.lower() in low and low[n.lower()] not in (None, ""):
            return low[n.lower()]
    return None


def _time(x) -> datetime | None:
    if not x:
        return None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%d-%b-%Y"):
        try:
            return datetime.strptime(str(x).strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


def parse(payload) -> list[dict]:
    """Rows from the NSE payload. Raises ValueError (logged loudly by the caller) when the shape is not a list of announcement dicts."""
    global _names_logged
    items = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        raise ValueError(f"payload is {type(payload).__name__}, not a list")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if not _names_logged:
            log.info("CORPANN|NAMES %s", sorted(it.keys())[:40]); _names_logged = True
        sym = _pick(it, "symbol", "sm_symbol")
        subj = _pick(it, "desc", "subject", "sm_desc", "purpose")
        body = _pick(it, "attchmntText", "attachmentText", "text", "details")
        if not sym or not (subj or body):
            continue
        t = _time(_pick(it, "an_dt", "sort_date", "exchdisstime", "date"))
        seq = str(_pick(it, "seq_id", "seqId", "id") or hashlib.sha1(f"{sym}|{t}|{subj}|{body}".encode()).hexdigest()[:20])
        out.append({"symbol": str(sym).upper(), "seq": seq, "an_time": t, "subject": (subj or "")[:500], "body": (body or "")[:2000], **interpret(subj, body)})
    if items and not out:
        raise ValueError(f"{len(items)} items but none had a symbol and a text (keys {sorted(items[0].keys())[:20] if isinstance(items[0], dict) else '?'})")
    return out


def ensure(conn) -> None:
    with conn.cursor() as cur:
        for q in DDL:
            cur.execute(q)
    conn.commit()


def store(conn, rows: list[dict]) -> int:
    n = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute("insert into corp_announcements (symbol, seq, an_time, subject, body, category, polarity, matched) values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing",
                        (r["symbol"], r["seq"], r["an_time"], r["subject"], r["body"], r["category"], r["polarity"], r["matched"]))
            n += cur.rowcount
    conn.commit()
    return n


def run_job() -> dict:
    if mode() == "off":
        return {"skipped": "CORP_ANN=off"}
    import results_xbrl as RX
    t0 = time.monotonic()
    while not RX._lock.acquire(blocking=False):
        if time.monotonic() - t0 > 900:
            log.warning("CORPANN|SKIP the results_xbrl job held the shared NSE lock for 15 minutes: this run is skipped")
            return {"skipped": "results_xbrl running for 15 minutes"}
        time.sleep(30)
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            ensure(conn)
            today = datetime.now(IST).date()
            params = {"index": "equities", "from_date": (today - timedelta(days=3)).strftime("%d-%m-%Y"), "to_date": today.strftime("%d-%m-%Y")}
            try:
                rows = parse(NSEClient()._get_json(PATH, params))
            except ValueError as exc:
                log.error("CORPANN|ERROR %s", exc)
                return {"error": str(exc)}
            new = store(conn, rows)
            by = {}
            for r in rows:
                by[r["category"]] = by.get(r["category"], 0) + 1
            st = {"read": len(rows), "new": new, "by_category": by}
            log.info("CORPANN|SUMMARY %s", json.dumps(st, separators=(",", ":")))
            return st
        finally:
            conn.close()
    finally:
        RX._lock.release()


def status(conn) -> dict:
    """For the Surge route (shadow): mode, last fetch, counts of the last 7 days by category, the latest 30 interpreted items."""
    out = {"mode": mode(), "last_fetch": None, "last7d": 0, "by_category": {}, "latest": [], "note": "shadow: collected and interpreted, not used in any signal"}
    with conn.cursor() as cur:
        cur.execute("select to_regclass('corp_announcements')")
        if cur.fetchone()[0] is None:
            return out
        cur.execute("select max(fetched_at), count(*) filter (where an_time >= now() - interval '7 days') from corp_announcements")
        lf, n7 = cur.fetchone()
        out["last_fetch"], out["last7d"] = (None if lf is None else str(lf)), int(n7 or 0)
        cur.execute("select category, count(*) from corp_announcements where an_time >= now() - interval '7 days' group by 1 order by 2 desc")
        out["by_category"] = {c: int(n) for c, n in cur.fetchall()}
        cur.execute("select symbol, an_time, subject, category, polarity from corp_announcements where category <> 'other' order by an_time desc nulls last limit 30")
        out["latest"] = [{"symbol": s, "time": None if t is None else str(t), "subject": sub, "category": c, "polarity": p} for s, t, sub, c, p in cur.fetchall()]
    return out


def schedule(scheduler, guarded, ist) -> None:
    if mode() == "off":
        log.info("corp_announcements not scheduled (CORP_ANN=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=5), timezone=ist), args=["corp_announcements", run_job], id="corp_ann_once",
                      replace_existing=True, misfire_grace_time=900)
    for h, m in ((8, 40), (13, 10), (18, 40)):
        scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=h, minute=m, timezone=ist), args=["corp_announcements", run_job], id=f"corp_ann_{h}_{m}",
                          replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled corp_announcements (CORP_ANN=shadow): 5 minutes after start, Mon-Fri 08:40, 13:10, 18:40 IST")

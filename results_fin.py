"""
RESULTS XBRL -> POINT-IN-TIME FINANCIALS (R-119 item 2, owner's order of 22 Dec 2026 00:17 IST: "extend the parser beyond EPS to full PIT financials with filing date").

`results_xbrl.py` keeps ONE number per filing (basic EPS) because the free database holds 500 MB. This module reads the SAME filings (the listing, the URL rules and the politeness gate are results_xbrl's) and stores ONE WIDE ROW per
(symbol, quarter end, filing): about 25 numbers, 80 bytes of them, 41,000 filings = roughly 12 MB with the index. Table `results_fin` (self-creating, RLS on):
  quarter (duration context = the filing's quarter, 80-100 days):  revenue, other_income, total_income, total_expenses, finance_cost, depreciation, pbt, tax, pat, pat_owners, eps_basic, eps_diluted
  balance sheet (instant context at the quarter end; present in half-year and annual filings):  equity, total_assets, borrowings, receivables, inventories, cash
  cash flow (the filing's half-year / annual duration ending at the quarter end):  cfo, capex, cf_days
  and  filing_date (the SEBI filing date: the point-in-time stamp), consolidated, fields_found, parser_version.
Element names are matched by anchored regular expressions on the local tag name, in a stated preference order (FIELDS); the NSE taxonomy varies by form type (Ind-AS, NBFC, bank, non-Ind-AS), and the exact names for the balance sheet and cash
flow were NOT verified against a live file when this was written (the workspace cannot reach NSE). Therefore every run logs `XBRL|FIN|NAMES` (the numeric element names that look like balance-sheet / cash-flow items in the first
files, no values) and `XBRL|FIN|COVERAGE` (the share of parsed filings carrying each field), so the mapping is tuned from evidence, not guessed. A field that is not found is NULL, never zero.

SWITCH: XBRL_FIN = off | on, DEFAULT OFF. Off: nothing is scheduled, no table is created, nothing is fetched. On: the job fetches (at most XBRL_FIN_MAX_REQUESTS = 1500 files per run, one at a time, XBRL_FIN_SLEEP = 0.5 s
apart, the same 403 / 429 stop rule) the filings with fetch_status = 'ok' that have no results_fin row, universe symbols and the newest quarters first, in the slots XBRL_FIN_SLOTS (default 3:15, 4:15, 5:15 IST: after the EPS slots).
It stops at XBRL_MAX_DB_MB (default 450). No live report reads this table until `SURGE_V3_FUNDPIT` is set (own-only, default off). Never logs a value.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

import results_xbrl as RX

log = logging.getLogger("xbrl.fin")
PARSER_VERSION = "2"        # 2: depreciation pattern widened (DepreciationDepletionAndAmortisationExpense); stale rows are re-parsed last

COLUMNS = ("revenue", "other_income", "total_income", "total_expenses", "finance_cost", "depreciation", "pbt", "tax", "pat", "pat_owners", "eps_basic", "eps_diluted",
           "equity", "total_assets", "borrowings", "receivables", "inventories", "cash", "cfo", "capex")
KIND = {c: "q" for c in COLUMNS[:12]}
KIND.update({c: "i" for c in COLUMNS[12:18]})
KIND.update({"cfo": "cf", "capex": "cf"})

# canonical field -> anchored patterns on the local element name, first pattern preferred. 'borrowings' is special (exact total, else the sum of its parts).
FIELDS = {
    "revenue": [r"^RevenueFromOperations$", r"^RevenueFromOperationsNet$", r"^InterestEarned$"],
    "other_income": [r"^OtherIncome$"],
    "total_income": [r"^Income$", r"^TotalIncome$"],
    "total_expenses": [r"^Expenses$", r"^TotalExpenses$"],
    "finance_cost": [r"^FinanceCosts$", r"^FinanceCost$"],
    "depreciation": [r"^DepreciationDepletionAndAmortisationExpense$", r"^DepreciationDepreciationAndAmortisationExpense$", r"^DepreciationAndAmortisationExpense$",
                     r"^DepreciationAmortisationAndImpairmentExpense$", r"^DepreciationAndAmortisation$"],
    "pbt": [r"^ProfitBeforeTax$", r"^ProfitLossBeforeTax$"],
    "tax": [r"^TaxExpense$", r"^TotalTaxExpense$"],
    "pat": [r"^ProfitLossForPeriod$", r"^ProfitLoss$", r"^ProfitLossForThePeriod$"],
    "pat_owners": [r"^ProfitOrLossAttributableToOwnersOfParent$", r"^ProfitLossForPeriodAttributableToOwnersOfParent$", r"^ProfitLossAttributableToOwnersOfParent$"],
    "eps_basic": [r"^BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations$", r"^BasicEarningsPerShareAfterExtraordinaryItems$", r"^BasicEarningsLossPerShareFromContinuingOperations$",
                  r"^BasicEarningsPerShareBeforeExtraordinaryItems$"],
    "eps_diluted": [r"^DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations$", r"^DilutedEarningsPerShareAfterExtraordinaryItems$", r"^DilutedEarningsLossPerShareFromContinuingOperations$",
                    r"^DilutedEarningsPerShareBeforeExtraordinaryItems$"],
    "equity": [r"^Equity$", r"^EquityAttributableToOwnersOfParent$", r"^TotalEquity$"],
    "total_assets": [r"^Assets$", r"^TotalAssets$"],
    "receivables": [r"^TradeReceivablesCurrent$", r"^TradeReceivables$", r"^CurrentTradeReceivables$"],
    "inventories": [r"^Inventories$", r"^CurrentInventories$"],
    "cash": [r"^CashAndCashEquivalents$", r"^CashAndBankBalances$"],
    "cfo": [r"^CashFlowsFromUsedInOperatingActivities$", r"^NetCashFlowsFromUsedInOperatingActivities$", r"^CashFlowsFromUsedInOperationsBeforeTax$"],
    "capex": [r"^PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities$", r"^PurchaseOfPropertyPlantAndEquipment$", r"^PurchaseOfFixedAssets$"],
}
BORROW_TOTAL = [r"^Borrowings$", r"^TotalBorrowings$"]
BORROW_PARTS = re.compile(r"^(BorrowingsNoncurrent|BorrowingsCurrent|NonCurrentBorrowings|CurrentBorrowings|LongTermBorrowings|ShortTermBorrowings|DebtSecuritiesNoncurrent|DebtSecuritiesCurrent)$")
LOOSE = re.compile(r"(Borrow|Equity|Receivable|Inventor|CashAndCash|Assets$|OperatingActivities|PropertyPlant|Deprec|Amortis|CashFlow)", re.I)                    # discovery only
_COMPILED = {k: [re.compile(p) for p in v] for k, v in FIELDS.items()}
_BT = [re.compile(p) for p in BORROW_TOTAL]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("XBRL_FIN", "off") or "off").strip().lower() == "on"


# ---------------------------------------------------------------------------------------------- parse
def _contexts(root):
    """id -> ('d', start, end) | ('i', None, instant) for NON-dimensional contexts; dimensional or undated ones are absent. raw: id -> (start, end) for the prefix rule (any dims)."""
    ok, raw = {}, {}
    for el in root.iter():
        if RX._local(el.tag) != "context":
            continue
        cid = el.get("id")
        sd = ed = inst = None
        dim = False
        for ch in el.iter():
            ln = RX._local(ch.tag).lower()
            if ln in ("explicitmember", "typedmember"):
                dim = True
            elif ln == "startdate":
                sd = RX._d((ch.text or "").strip())
            elif ln == "enddate":
                ed = RX._d((ch.text or "").strip())
            elif ln == "instant":
                inst = RX._d((ch.text or "").strip())
        raw[cid] = (sd, ed)
        if dim:
            continue
        if inst is not None:
            ok[cid] = ("i", None, inst)
        elif sd is not None and ed is not None:
            ok[cid] = ("d", sd, ed)
    return ok, raw


def parse_fin(data, period: tuple | None) -> dict:
    """{'row': {column: value|None}, 'names': loose-matching numeric element names (discovery), 'found': n} for ONE filing. `period` = the listing's (from, to) for the quarter; a context the file does not define is
    resolved as results_xbrl does: OneD = the filing's quarter, OneI = the instant at its end; other undefined references are skipped. Raises ValueError on unparsable XML."""
    try:
        root = ET.fromstring(data if isinstance(data, bytes) else data.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"xml: {exc}") from exc
    pf, pt = (period or (None, None))[0], (period or (None, None))[1]
    ctx, raw = _contexts(root)
    vals: dict[str, dict] = {}                                  # local name -> {(kind, ctx_from, ctx_to): value}
    names = set()
    for el in root.iter():
        ref = el.get("contextRef")
        if ref is None:
            continue
        name = RX._local(el.tag)
        txt = (el.text or "").strip().replace(",", "")
        if not txt or el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        try:
            v = float(txt)
        except ValueError:
            continue
        c = ctx.get(ref)
        if c is None and ref not in raw:                           # undefined reference: the NSE shorthand
            if ref == "OneD" and pf and pt:
                c = ("d", pf, pt)
            elif ref == "OneI" and pt:
                c = ("i", None, pt)
            else:
                per = RX.prefix_period(ref, {k: (a, b, []) for k, (a, b) in raw.items()})
                c = ("d", per[0], per[1]) if per else None
        if c is None:
            continue
        if len(names) < 400 and LOOSE.search(name):
            names.add(name)
        vals.setdefault(name, {})[c] = v

    def pick(patterns, kind):
        for rx in patterns:
            for nm, by in vals.items():
                if not rx.match(nm):
                    continue
                for (k, a, b), v in by.items():
                    if kind == "q" and k == "d" and 80 <= (b - a).days <= 100 and (pt is None or b == pt):
                        return v
                    if kind == "i" and k == "i" and (pt is None or b == pt):
                        return v
                    if kind == "cf" and k == "d" and ((170 <= (b - a).days <= 200) or (350 <= (b - a).days <= 380)) and (pt is None or b == pt):
                        return v
        return None
    row = {c: pick(_COMPILED[c], KIND[c]) for c in COLUMNS if c != "borrowings"}
    tot = pick(_BT, "i")
    if tot is None:
        parts = [v for nm, by in vals.items() if BORROW_PARTS.match(nm) for (k, a, b), v in by.items() if k == "i" and (pt is None or b == pt)]
        tot = float(sum(parts)) if parts else None
    row["borrowings"] = tot
    cf_days = None
    for nm, by in vals.items():
        if any(rx.match(nm) for rx in _COMPILED["cfo"]):
            for (k, a, b), v in by.items():
                if k == "d" and (pt is None or b == pt) and ((170 <= (b - a).days <= 200) or (350 <= (b - a).days <= 380)):
                    cf_days = (b - a).days
    row["cf_days"] = cf_days
    return {"row": row, "names": sorted(names), "found": sum(1 for c in COLUMNS if row.get(c) is not None)}


# ---------------------------------------------------------------------------------------------- storage
DDL = ["""create table if not exists results_fin (
          symbol text not null, period_to date not null, seq_number text not null, filing_date date, consolidated boolean, revenue double precision, other_income double precision, total_income double precision,
          total_expenses double precision, finance_cost double precision, depreciation double precision, pbt double precision, tax double precision, pat double precision, pat_owners double precision,
          eps_basic double precision, eps_diluted double precision, equity double precision, total_assets double precision, borrowings double precision, receivables double precision,
          inventories double precision, cash double precision, cfo double precision, capex double precision, cf_days int, fields_found int, parser_version text, stored_at timestamptz not null default now(),
          primary key (symbol, period_to, seq_number))""",
       "alter table results_fin enable row level security", "create index if not exists results_fin_pit on results_fin (symbol, filing_date)"]


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


def store(conn, symbol: str, period_to, seq: str, filing_date, consolidated, parsed: dict) -> None:
    row = parsed["row"]
    cols = list(COLUMNS) + ["cf_days"]
    with conn.cursor() as cur:
        cur.execute(f"insert into results_fin (symbol, period_to, seq_number, filing_date, consolidated, {', '.join(cols)}, fields_found, parser_version) values (%s,%s,%s,%s,%s,{', '.join(['%s'] * len(cols))},%s,%s) "
                    "on conflict (symbol, period_to, seq_number) do update set " + ", ".join(f"{c} = excluded.{c}" for c in cols) + ", fields_found = excluded.fields_found, parser_version = excluded.parser_version, stored_at = now() "
                    "where results_fin.parser_version is distinct from excluded.parser_version",
                    (symbol, period_to, seq, filing_date, consolidated, *[row.get(c) for c in cols], parsed["found"], PARSER_VERSION))


PENDING = """select f.symbol, f.seq_number, f.xbrl_url, f.period_from, f.period_to, f.filing_date, f.consolidated from results_filings f
             where f.fetch_status = 'ok' and f.xbrl_url is not null and f.xbrl_url not in ('', '-')
               and not exists (select 1 from results_fin r where r.symbol = f.symbol and r.period_to = f.period_to and r.seq_number = f.seq_number and r.parser_version = %s)
             order by (exists (select 1 from results_fin r where r.symbol = f.symbol and r.period_to = f.period_to and r.seq_number = f.seq_number)) asc, (exists (select 1 from symbols k where k.symbol = f.symbol)) desc, f.period_to desc, f.consolidated desc, f.symbol limit %s"""


def fetch_pending(conn, session, max_requests: int | None = None, sleep: float | None = None) -> dict:
    max_requests = int(os.environ.get("XBRL_FIN_MAX_REQUESTS", "1500")) if max_requests is None else max_requests
    sleep = float(os.environ.get("XBRL_FIN_SLEEP", "0.5")) if sleep is None else sleep
    with conn.cursor() as cur:
        cur.execute(PENDING, (PARSER_VERSION, max_requests))
        todo = cur.fetchall()
    st = {"todo": len(todo), "stored": 0, "no_fields": 0, "http_other": 0, "bad_xml": 0, "stopped": None}
    streak, shown, found_by = 0, 0, {c: 0 for c in COLUMNS}
    for sym, seq, raw_url, pfrom, pto, fdate, cons in todo:
        url = RX.url_of(raw_url)
        if url is None:
            continue
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 404 and RX.alt_url(raw_url):
                r = session.get(RX.alt_url(raw_url), timeout=30)
        except Exception as exc:                                                    # noqa: BLE001
            streak += 1
            log.error("XBRL|FIN|ERROR fetch %s %s: %s", sym, seq, type(exc).__name__)
            if streak >= 8:
                st["stopped"] = "8 consecutive network errors"
                break
            time.sleep(sleep)
            continue
        if r.status_code in (403, 429):
            streak += 1
            if streak >= 8:
                st["stopped"] = f"8 consecutive {r.status_code}"
                break
            time.sleep(max(sleep, 2.0) * min(streak, 5))
            continue
        streak = 0
        if r.status_code != 200:
            st["http_other"] += 1
            continue
        try:
            p = parse_fin(r.content, (pfrom, pto))
        except ValueError:
            st["bad_xml"] += 1
            continue
        if p["found"] == 0:
            st["no_fields"] += 1
            continue
        store(conn, sym, pto, seq, fdate, cons, p)
        st["stored"] += 1
        for c in found_by:
            if p["row"].get(c) is not None:
                found_by[c] += 1
        if shown < 5 and (p["found"] >= 14 or st["stored"] <= 2):                  # balance-sheet filings are the minority: show those
            shown += 1
            log.info("XBRL|FIN|NAMES %s %s %s", sym, seq, p["names"][:60])
        if st["stored"] % 100 == 0:
            conn.commit()
        time.sleep(sleep)
    conn.commit()
    st["field_share"] = {c: round(n / st["stored"], 3) for c, n in found_by.items()} if st["stored"] else {}
    log.info("XBRL|FIN|COVERAGE %s", json.dumps(st, default=str, separators=(",", ":")))
    return st


def coverage(conn) -> dict:
    with conn.cursor() as cur:
        cur.execute("select count(*), count(distinct symbol), min(period_to), max(period_to), avg(fields_found) from results_fin")
        n, s, a, b, f = cur.fetchone()
        cur.execute("select count(*) from results_filings where fetch_status = 'ok'")
        ok = cur.fetchone()[0]
    return {"fin_rows": n, "symbols": s, "span": f"{a}..{b}", "avg_fields": round(float(f or 0), 1), "ok_filings": ok, "pct_of_ok_filings": round(100.0 * n / ok, 1) if ok else 0.0}


def run_job() -> dict:
    if not enabled():
        return {"skipped": "XBRL_FIN=off"}
    if not RX._lock.acquire(blocking=False):
        return {"skipped": "results_xbrl running"}
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute("select pg_database_size(current_database()) / 1048576.0")
                size_mb = float(cur.fetchone()[0])
            if size_mb > float(os.environ.get("XBRL_MAX_DB_MB", "450") or 0):
                log.error("XBRL|FIN|ERROR storage guard: database %.0f MB; nothing fetched", size_mb)
                return {"stopped": "storage guard", "db_mb": round(size_mb)}
            st = fetch_pending(conn, NSEClient().session)
            st["coverage"] = coverage(conn)
            log.info("XBRL|FIN|SUMMARY %s", json.dumps(st["coverage"], default=str, separators=(",", ":")))
            return st
        finally:
            conn.close()
    finally:
        RX._lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("results_fin not scheduled (XBRL_FIN=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    for s in [x.strip() for x in os.environ.get("XBRL_FIN_SLOTS", "3:15,4:15,5:15").split(",") if x.strip()]:
        h, m = s.split(":")
        scheduler.add_job(guarded, CronTrigger(hour=int(h), minute=int(m), timezone=ist), args=["results_fin", run_job], id=f"results_fin_{h}_{m}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled results_fin (XBRL_FIN=on)")

"""
shp_pledge.py — R-119 item 9b (owner's order of 22 Dec 2026): the PLEDGE PARSER for the shareholding-pattern (SHP) XBRL filing, Column XIV (shares pledged or otherwise encumbered by the promoter group).
SHP_PLEDGE = off | on, DEFAULT OFF: nothing is scheduled and nothing is read. NSE's shareholding summary API carries no pledge figure (fundamentals.py, gates.py); each `shareholding` row stores the filing's `xbrl_url`
(migration 002) and `pledge_parsed_at`. With the switch on, one job a night (slots SHP_PLEDGE_SLOTS, default 4:45 and 5:45 IST) parses the newest unparsed filings and writes `shareholding.promoter_pledge_pct`
(pledged shares as % of the promoter group's shares), which Layer 2's pledge veto and the smart-money layer already read; a filing that cannot be resolved gets `pledge_parsed_at` set and the pledge left NULL (unknown, never zero).
The SHP taxonomy's element names are NOT verified against live files in this workspace (no route to NSE), so the parser is name-tolerant and FAILS LOUDLY on ambiguity:
  - facts whose local name matches Pledg|Encumber are collected with their context (non-dimensional contexts are the promoter-group TOTAL; dimensional ones are rows);
  - a percentage fact (name has Percent) from the non-dimensional context wins; failing that, pledged shares / promoter shares from the non-dimensional context; failing that, ambiguous: logged `SHP|PLEDGE|AMBIGUOUS` with the candidate names, nothing stored;
  - a value outside 0-100 is rejected. The first five parsed filings log their candidate names (`SHP|PLEDGE|NAMES`) so the mapping can be corrected from real files before the owner relies on the number.
Shares the results_xbrl lock (one NSE fetcher at a time) and its 403/429 stop rule.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET

import results_xbrl as RX

log = logging.getLogger("shp.pledge")
PLEDGE_NAME = re.compile(r"(Pledg|Encumber)", re.I)
PERCENT_NAME = re.compile(r"Percent", re.I)
SHARES_NAME = re.compile(r"(NumberOfShares|Shares)", re.I)
PROMOTER_SHARES = [re.compile(p, re.I) for p in (r"^NumberOfSharesHeldByPromoter", r"^TotalNumberOfSharesHeldByPromoter", r"^PromoterAndPromoterGroup.*(Shares|Held)")]


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("SHP_PLEDGE", "off") or "off").strip().lower() == "on"


def _num(txt):
    try:
        return float((txt or "").replace(",", "").strip())
    except ValueError:
        return None


def parse_pledge(data) -> dict:
    """{pct, how, names, ambiguous}: pct = pledged % of the promoter group's shares (0-100) or None; how = 'percent_fact' | 'shares_ratio' | None."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("bad xml") from exc
    dimensional = set()
    for el in root.iter():
        if RX._local(el.tag) == "context":
            if any(RX._local(ch.tag).lower() in ("explicitmember", "typedmember") for ch in el.iter()):
                dimensional.add(el.get("id"))
    pl_pct, pl_sh, prom_sh, names = [], [], [], set()
    for el in root.iter():
        ln = RX._local(el.tag)
        cr = el.get("contextRef")
        if cr is None or el.text is None or cr in dimensional:
            continue
        v = _num(el.text)
        if v is None:
            continue
        if PLEDGE_NAME.search(ln):
            names.add(ln)
            if PERCENT_NAME.search(ln):
                pl_pct.append(v)
            elif SHARES_NAME.search(ln):
                pl_sh.append(v)
        elif any(p.search(ln) for p in PROMOTER_SHARES):
            prom_sh.append(v)
    out = {"pct": None, "how": None, "names": sorted(names)[:12], "ambiguous": False}
    if pl_pct:
        cands = sorted(set(round(x, 4) for x in pl_pct))
        if len(cands) == 1 or max(cands) - min(cands) < 1e-6:
            v = cands[0]
        else:
            out["ambiguous"] = True
            return out
        if 0.0 <= v <= 100.0:
            out.update(pct=round(v, 2), how="percent_fact")
        else:
            out["ambiguous"] = True
        return out
    if pl_sh and prom_sh:
        a, b = sorted(set(pl_sh)), sorted(set(prom_sh))
        if len(a) == 1 and len(b) == 1 and b[0] > 0 and 0 <= a[0] <= b[0]:
            out.update(pct=round(100.0 * a[0] / b[0], 2), how="shares_ratio")
        else:
            out["ambiguous"] = True
    return out


PENDING = """select symbol, period_end, xbrl_url from shareholding where xbrl_url is not null and pledge_parsed_at is null order by period_end desc, symbol limit %s"""


def fetch_pending(conn, session, max_requests: int | None = None, sleep: float | None = None) -> dict:
    max_requests = int(os.environ.get("SHP_PLEDGE_MAX_REQUESTS", "800")) if max_requests is None else max_requests
    sleep = float(os.environ.get("SHP_PLEDGE_SLEEP", "0.6")) if sleep is None else sleep
    with conn.cursor() as cur:
        cur.execute(PENDING, (max_requests,))
        todo = cur.fetchall()
    st = {"todo": len(todo), "pledge_found": 0, "unresolved": 0, "http_other": 0, "bad_xml": 0, "stopped": None}
    streak = shown = 0
    for sym, pend, raw_url in todo:
        url = RX.url_of(raw_url)
        if url is None:
            continue
        try:
            r = session.get(url, timeout=30)
        except Exception as exc:                                                    # noqa: BLE001
            streak += 1
            log.error("SHP|PLEDGE|ERROR fetch %s: %s", sym, type(exc).__name__)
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
            p = parse_pledge(r.content)
        except ValueError:
            st["bad_xml"] += 1
            continue
        if shown < 5:
            shown += 1
            log.info("SHP|PLEDGE|NAMES %s %s %s", sym, pend, p["names"])
        with conn.cursor() as cur:
            cur.execute("update shareholding set promoter_pledge_pct = %s, pledge_parsed_at = now() where symbol = %s and period_end = %s", (p["pct"], sym, pend))
        if p["pct"] is None:
            st["unresolved"] += 1
            if p["ambiguous"]:
                log.error("SHP|PLEDGE|AMBIGUOUS %s %s %s", sym, pend, p["names"])
        else:
            st["pledge_found"] += 1
        if (st["pledge_found"] + st["unresolved"]) % 100 == 0:
            conn.commit()
        time.sleep(sleep)
    conn.commit()
    log.info("SHP|PLEDGE|COVERAGE %s", json.dumps(st, default=str, separators=(",", ":")))
    return st


def run_job() -> dict:
    if not enabled():
        return {"skipped": "SHP_PLEDGE=off"}
    if not RX._lock.acquire(blocking=False):
        return {"skipped": "results_xbrl running"}
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            return fetch_pending(conn, NSEClient().session)
        finally:
            conn.close()
    finally:
        RX._lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("shp_pledge not scheduled (SHP_PLEDGE=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    for s in [x.strip() for x in os.environ.get("SHP_PLEDGE_SLOTS", "4:45,5:45").split(",") if x.strip()]:
        h, m = s.split(":")
        scheduler.add_job(guarded, CronTrigger(hour=int(h), minute=int(m), timezone=ist), args=["shp_pledge", run_job], id=f"shp_pledge_{h}_{m}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled shp_pledge (SHP_PLEDGE=on)")

"""
results_integrated.py — known issue 62 (owner's approval of 22 Dec 2026, R-122): the SECOND LISTER for the Integrated Filing (Financials) that replaced the old results format from the quarter ended 31 Mar 2025.
XBRL_INTEGRATED = off | probe | on, DEFAULT OFF.
  probe  READ-ONLY. One 31-day window (XBRL_INTEGRATED_PROBE_FROM, default 2025-10-15, the September-2025-quarter season), listed from `/api/integrated-filing-results`, then FIVE XBRL files fetched and parsed in memory. NOTHING IS WRITTEN
         to any table; the answer is in the log lines `XBRL|INTEGRATED|PROBE` (status codes, totalCount, rows, field names, type_Sub mix), `XBRL|INTEGRATED|FILE` (per file: HTTP status, bytes, element names found, what the EPS and
         results_fin parsers extract) and `XBRL|INTEGRATED|VERDICT` (the one-line finding). Runs once, a few minutes after a start (`probe_job`), shares the results_xbrl lock, stops on a 403 / 429.
  on     the lister joins results_xbrl's run: windows from 2025-03-27 (XBRL_INTEGRATED_FROM) to today, paged, written into `results_filings` with the sequence id prefixed `I` (so it cannot collide with old ids), `consolidated` mapped, `period_from`
         derived as the quarter start, `filing_date` = broadcast date else creation date. A window whose rows fall short of `totalCount` is REFUSED (not stored, not marked done). Only `Original` filings are stored (a Revision would double-count in
         `sue_quarterly`; they are counted in the log). Backfill resumes window by window inside the existing time box. Nothing in the live signal path reads these rows.
The endpoint, its parameters (`type` exactly `Integrated Filing- Financials`) and field names come from public reports and are NOT verified against the live host from this workspace; that is what the probe is for.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta

import results_xbrl as RX

log = logging.getLogger("results.integrated")
PATH = "/api/integrated-filing-results"
TYPE = "Integrated Filing- Financials"
PAGE = 500
_done = threading.Event()


def mode(env=None) -> str:
    v = ((os.environ if env is None else env).get("XBRL_INTEGRATED", "off") or "off").strip().lower()
    if v not in ("off", "probe", "on"):
        log.error("XBRL_INTEGRATED=%r is not off|probe|on; using off", v)
        return "off"
    return v


def _qstart(pto: date) -> date:
    """First day of the 3-month quarter ending on `pto` (a month end)."""
    y, m = pto.year, pto.month - 2
    if m < 1:
        m += 12
        y -= 1
    return date(y, m, 1)


def _first(r: dict, *keys):
    low = {k.lower(): v for k, v in r.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, "", "-"):
            return v
    return None


def parse_integrated(payload) -> tuple[list[dict], int, int, list, dict]:
    """(filings in results_xbrl.parse_list's shape, rows seen, totalCount or -1, first record's keys, {'original': n, 'revision': n}). A record without a symbol, period end or sequence id is counted in `seen` only."""
    total = -1
    if isinstance(payload, dict):
        rows = payload.get("data") or payload.get("results") or []
        try:
            total = int(payload.get("totalCount", payload.get("total", -1)))
        except (TypeError, ValueError):
            total = -1
    else:
        rows = payload if isinstance(payload, list) else []
    out, mix = [], {"original": 0, "revision": 0}
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(_first(r, "symbol") or "").strip().upper()
        pt = RX._d(_first(r, "qe_Date", "qeDate", "toDate"))
        sid = str(_first(r, "seq_Id", "seqId", "seqNumber") or "").strip()
        sub = str(_first(r, "type_Sub", "typeSub") or "Original").strip().lower()
        mix["revision" if sub.startswith("rev") else "original"] += 1
        if not (sym and pt and sid):
            continue
        cons = str(_first(r, "consolidated") or "").strip().lower()
        fdate = RX._d(_first(r, "broadcast_Date", "broadcastDate")) or RX._d(_first(r, "creation_Date", "creationDate"))
        out.append({"symbol": sym, "seq": "I" + sid, "period_from": _qstart(pt), "period_to": pt, "relating_to": "Integrated", "fy": "", "consolidated": cons.startswith("consolidated"),
                    "cumulative": "", "audited": str(_first(r, "audited") or "")[:30], "filing_date": fdate, "broadcast": str(_first(r, "broadcast_Date", "broadcastDate") or "")[:30],
                    "xbrl": str(_first(r, "xbrl") or "").strip(), "isin": "", "ind_as": "", "revision": sub.startswith("rev")})
    return out, len(rows), total, sorted(rows[0].keys()) if rows and isinstance(rows[0], dict) else [], mix


def _params(a: date, b: date, page: int) -> dict:
    return {"index": "equities", "type": TYPE, "from_date": a.strftime("%d-%m-%Y"), "to_date": b.strftime("%d-%m-%Y"), "page": page, "size": PAGE}


def list_window(nse, a: date, b: date) -> dict:
    """All pages of one window. {'filings', 'seen', 'total', 'keys', 'mix', 'complete', 'status'}; complete False when the rows fall short of totalCount."""
    allf, seen, mix, keys, total, status = [], 0, {"original": 0, "revision": 0}, [], -1, None
    for page in range(1, 40):
        payload = nse._get_json(PATH, _params(a, b, page))
        fl, n, tot, k, m = parse_integrated(payload)
        status = 200
        if not keys:
            keys = k
        if tot >= 0:
            total = tot
        seen += n
        allf += fl
        mix = {x: mix[x] + m[x] for x in mix}
        if n < PAGE or (total >= 0 and seen >= total):
            break
    return {"filings": allf, "seen": seen, "total": total, "keys": keys, "mix": mix, "complete": total < 0 and seen > 0 or (total >= 0 and seen >= total), "status": status}


def list_filings_integrated(conn, nse, start: date, end: date, sleep: float = 1.0, max_seconds: float | None = None, recent_days: int = 75) -> dict:
    """The `on` mode lister: results_xbrl.list_filings' window scheme (31-day windows, resumable, recent windows re-read), the new endpoint, Original filings only. Windows are recorded in results_windows with
    win_start = the window start, which cannot clash with the old lister because it never lists after 2025-03-26 in `on` mode (the old windows end there)."""
    tot = {"windows": 0, "skipped_done": 0, "seen": 0, "written": 0, "revisions_skipped": 0, "refused": 0, "failed": 0, "time_boxed": 0}
    t0 = time.time()
    with conn.cursor() as cur:
        cur.execute("select win_start from results_windows where win_start >= %s", (start,))
        done = {r[0] for r in cur.fetchall()}
    cur_d = start
    while cur_d <= end:
        w_end = min(cur_d + timedelta(days=30), end)
        nxt = w_end + timedelta(days=1)
        if cur_d in done and w_end < end - timedelta(days=recent_days):
            tot["skipped_done"] += 1
            cur_d = nxt
            continue
        if max_seconds is not None and time.time() - t0 > max_seconds:
            tot["time_boxed"] = 1
            break
        tot["windows"] += 1
        try:
            w = list_window(nse, cur_d, w_end)
            tot["seen"] += w["seen"]
            if not w["complete"]:
                log.error("XBRL|INTEGRATED|ERROR %s..%s: %d rows of totalCount %s; window refused", cur_d, w_end, w["seen"], w["total"])
                tot["refused"] += 1
            else:
                keep = [f for f in w["filings"] if not f["revision"]]
                tot["revisions_skipped"] += len(w["filings"]) - len(keep)
                res = RX.write_list(conn, keep)
                tot["written"] += res["written"]
                with conn.cursor() as cur:
                    cur.execute("insert into results_windows (win_start, win_end, seen) values (%s,%s,%s) on conflict (win_start) do update set win_end = excluded.win_end, seen = excluded.seen, listed_at = now()", (cur_d, w_end, w["seen"]))
                conn.commit()
        except Exception as exc:                                                    # noqa: BLE001
            log.error("XBRL|INTEGRATED|ERROR list %s..%s: %s", cur_d, w_end, type(exc).__name__)
            tot["failed"] += 1
            try:
                conn.rollback()
            except Exception:                                                       # noqa: BLE001
                pass
        cur_d = nxt
        time.sleep(sleep)
    log.info("XBRL|INTEGRATED|LIST %s", ";".join(f"{k}={v}" for k, v in tot.items()))
    return tot


# ---------------------------------------------------------------------------------------------- the read-only probe
NAME_RX = re.compile(r"(EarningsLossPerShare|EarningsPerShare|^ProfitLoss|^RevenueFromOperations|^Income$|^Equity$|Borrowings|Assets$)", re.I)


def probe(nse, a: date, files: int = 5) -> dict:
    """One window, five files, NOTHING written. Returns the summary dict (also logged)."""
    b = a + timedelta(days=30)
    out = {"window": f"{a}..{b}", "endpoint": PATH, "files": []}
    nse._prime()
    first = nse.session.get(f"https://www.nseindia.com{PATH}", params=_params(a, b, 1), timeout=45)
    out["status"] = first.status_code
    out["content_type"] = first.headers.get("content-type", "")[:60]
    log.info("XBRL|INTEGRATED|PROBE status=%s content_type=%s bytes=%d", first.status_code, out["content_type"], len(first.content))
    try:
        payload = first.json()
    except ValueError:
        out["verdict"] = f"not JSON (HTTP {first.status_code}); first bytes {first.text[:120]!r}"
        log.error("XBRL|INTEGRATED|VERDICT %s", out["verdict"])
        return out
    fl, seen, total, keys, mix = parse_integrated(payload)
    out.update({"seen_page1": seen, "totalCount": total, "usable": len(fl), "keys": keys, "type_sub": mix})
    log.info("XBRL|INTEGRATED|PROBE rows=%d totalCount=%s usable=%d type_Sub=%s keys=%s", seen, total, len(fl), mix, keys)
    if not fl:
        out["verdict"] = f"no usable filings (rows {seen}, totalCount {total}); check the type value and the field names"
        log.error("XBRL|INTEGRATED|VERDICT %s", out["verdict"])
        return out
    import results_fin as RF
    picks = [f for f in fl if f["xbrl"] and not f["revision"]]
    step = max(1, len(picks) // files)
    picks = picks[::step][:files]
    got = 0
    for f in picks:
        url = RX.url_of(f["xbrl"])
        rec = {"symbol": f["symbol"], "period_to": str(f["period_to"]), "consolidated": f["consolidated"]}
        if url is None:
            rec["note"] = "no usable url"
            out["files"].append(rec)
            continue
        try:
            r = nse.session.get(url, timeout=45)
            rec["http"] = r.status_code
            rec["bytes"] = len(r.content)
            if r.status_code in (403, 429):
                out["files"].append(rec)
                out["stopped"] = f"HTTP {r.status_code}"
                break
            if r.status_code == 200:
                import xml.etree.ElementTree as ET
                names = sorted({RX._local(el.tag) for el in ET.fromstring(r.content).iter() if NAME_RX.search(RX._local(el.tag))})
                rec["names"] = names[:40]
                try:
                    p = RX.parse_xbrl(r.content, (f["period_from"], f["period_to"]))
                    rec["eps_facts"] = len(p.get("facts", [])) if isinstance(p, dict) else None
                except Exception as exc:                                            # noqa: BLE001
                    rec["eps_error"] = type(exc).__name__
                try:
                    q = RF.parse_fin(r.content, (f["period_from"], f["period_to"]))
                    rec["fin_fields_found"] = q["found"]
                except Exception as exc:                                            # noqa: BLE001
                    rec["fin_error"] = type(exc).__name__
                got += 1
        except Exception as exc:                                                    # noqa: BLE001
            rec["error"] = type(exc).__name__
        out["files"].append(rec)
        log.info("XBRL|INTEGRATED|FILE %s", json.dumps(rec, default=str, separators=(",", ":")))
        time.sleep(1.5)
    eps_ok = sum(1 for x in out["files"] if x.get("eps_facts"))
    out["verdict"] = (f"endpoint answers JSON, totalCount {total}, {len(fl)} usable rows on page 1; {got} of {len(picks)} files fetched; EPS parsed in {eps_ok}; "
                      f"results_fin fields found in {sum(1 for x in out['files'] if x.get('fin_fields_found'))}")
    log.info("XBRL|INTEGRATED|VERDICT %s", out["verdict"])
    return out


def probe_job() -> dict:
    if mode() != "probe":
        return {"skipped": f"XBRL_INTEGRATED={mode()}"}
    if _done.is_set():
        return {"skipped": "probe already ran in this process"}
    if not RX._lock.acquire(blocking=False):
        return {"skipped": "results_xbrl running"}
    try:
        from nse_client import NSEClient
        a = RX._d(os.environ.get("XBRL_INTEGRATED_PROBE_FROM", "2025-10-15")) or date(2025, 10, 15)
        res = probe(NSEClient(), a)
        _done.set()
        return res
    except Exception as exc:                                                        # noqa: BLE001
        log.error("XBRL|INTEGRATED|VERDICT probe failed: %s: %s", type(exc).__name__, str(exc)[:200])
        return {"error": type(exc).__name__}
    finally:
        RX._lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if mode() != "probe":
        log.info("results_integrated probe not scheduled (XBRL_INTEGRATED=%s)", mode())
        return
    from apscheduler.triggers.date import DateTrigger
    for k, mins in enumerate((3, 40)):                                              # a second try only runs if the first one could not take the lock
        scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=mins), timezone=ist), args=["results_integrated_probe", probe_job], id=f"results_integrated_probe_{k}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled results_integrated probe (XBRL_INTEGRATED=probe): read-only, once")

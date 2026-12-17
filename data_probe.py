"""Phase 3 data reachability probe (owner order 17 Dec 2026, Day 1 item 5).

Answers one question per dataset from the engine's own network: can the Railway service reach it, and what shape does it have?
It logs STATUS CODES, content type, size and COLUMN / FIELD NAMES only, never a value, and it stores nothing.

    DATAPROBE|<id>|<dataset>|status=<code>|ctype=<..>|bytes=<n or ?>|shape=<field or column names>

Run: once about 8 minutes after the process starts (DATA_PROBE=off disables it). Requests are spaced 1.5 s apart, one GET each, only the first
4 kB of a body is read, nothing is parsed beyond the first record's field names. No credential of any kind is sent.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import time
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

NSE = "https://www.nseindia.com"
ARC = "https://nsearchives.nseindia.com"

# (id, dataset, kind, url-or-path, params)   kind: api = nseindia.com JSON (cookie-primed session), plain = any other host
PROBES = [
    ("pit_nse_results_2018", "PIT fundamentals (filing date)", "api", "/api/corporates-financial-results", {"index": "equities", "period": "Quarterly", "from_date": "01-10-2018", "to_date": "31-12-2018"}),
    ("pit_nse_results_recent", "PIT fundamentals (filing date)", "api", "/api/corporates-financial-results", {"index": "equities", "period": "Quarterly", "from_date": "01-10-2026", "to_date": "30-11-2026"}),
    ("pit_bse_results_2018", "PIT fundamentals (filing date)", "plain", "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=Result&strPrevDate=20181001&strScrip=&strSearch=P&strToDate=20181231&strType=C", None),
    ("idx_nifty500_current", "Nifty 500 membership (current)", "plain", "https://niftyindices.com/IndexConstituent/ind_nifty500list.csv", None),
    ("idx_nifty500_arc", "Nifty 500 membership (current)", "plain", ARC + "/content/indices/ind_nifty500list.csv", None),
    ("idx_equity_l", "listed universe (current)", "plain", ARC + "/content/equities/EQUITY_L.csv", None),
    ("idx_symbolchange", "symbol changes", "plain", ARC + "/content/equities/symbolchange.csv", None),
    ("px_bhav_2019", "survivor-free prices (full bhavcopy, old date)", "plain", ARC + "/products/content/sec_bhavdata_full_01032019.csv", None),
    ("px_bhav_2021", "survivor-free prices (full bhavcopy, old date)", "plain", ARC + "/products/content/sec_bhavdata_full_01032021.csv", None),
    ("px_bhav_2019_zip", "survivor-free prices (old cm bhavcopy zip)", "plain", ARC + "/content/historical/EQUITIES/2019/MAR/cm01MAR2019bhav.csv.zip", None),
    ("est_yahoo_earnings", "earnings estimates / surprise", "plain", "https://query2.finance.yahoo.com/v10/finance/quoteSummary/TCS.NS?modules=earningsHistory", None),
    ("est_screener_page", "earnings estimates / surprise", "plain", "https://www.screener.in/company/TCS/consolidated/", None),
    ("est_trendlyne", "earnings estimates / surprise", "plain", "https://trendlyne.com/equity/1/TCS/", None),
    ("flow_bulk_hist_2019", "smart money (bulk deals, history)", "api", "/api/historical/bulk-deals", {"from": "01-01-2019", "to": "31-01-2019"}),
    ("flow_block_hist_2019", "smart money (block deals, history)", "api", "/api/historical/block-deals", {"from": "01-01-2019", "to": "31-01-2019"}),
    ("flow_bulk_csv", "smart money (bulk deals, latest)", "plain", ARC + "/content/equities/bulk.csv", None),
    ("flow_fiidii", "smart money (FII / DII)", "api", "/api/fiidiiTradeReact", None),
    ("flow_shareholding", "smart money (shareholding pattern)", "api", "/api/corporate-share-holdings-master", {"index": "equities", "from_date": "01-01-2018", "to_date": "31-12-2018"}),
    ("flow_pledge", "smart money (promoter pledge)", "api", "/api/corporate-pledgedata", {"index": "equities"}),
    ("oi_fo_bhav_2019", "F&O open interest (old date)", "plain", ARC + "/content/historical/DERIVATIVES/2019/MAR/fo01MAR2019bhav.csv.zip", None),
    ("evt_board_2018", "events (board meetings, 2018)", "api", "/api/corporate-board-meetings", {"index": "equities", "from_date": "01-10-2018", "to_date": "31-12-2018"}),
]


def enabled(env=None) -> bool:
    return (env if env is not None else os.environ).get("DATA_PROBE", "on").strip().lower() not in ("off", "0", "false", "no")


def shape_of(body: bytes, ctype: str) -> str:
    """Field or column NAMES only, never a value."""
    ct = (ctype or "").lower()
    if body[:2] == b"PK":
        return "zip"
    text = body.decode("utf-8-sig", errors="replace")
    if "json" in ct or text.lstrip()[:1] in "{[":
        try:
            obj = json.loads(text)
        except ValueError:
            return "json-truncated" if len(body) >= 4096 else "json-invalid"
        return "json:" + _keys(obj)
    if text.lstrip().lower().startswith(("<!doctype", "<html")):
        return "html"
    first = text.splitlines()[0] if text.strip() else ""
    try:
        cols = next(csv.reader(io.StringIO(first)))
    except Exception:                                                              # noqa: BLE001
        cols = []
    return "csv:" + "|".join(c.strip()[:30] for c in cols[:40]) if len(cols) > 1 else "other"


def _keys(obj, depth: int = 0) -> str:
    if isinstance(obj, dict):
        if depth < 2:
            for k in ("data", "rows", "records", "results"):
                if isinstance(obj.get(k), (list, dict)) and obj.get(k):
                    return "{" + ",".join(list(obj)[:12]) + "}>" + k + ":" + _keys(obj[k], depth + 1)
        return "{" + ",".join(list(obj)[:40]) + "}"
    if isinstance(obj, list):
        return f"[{len(obj)}]" + (_keys(obj[0], depth + 1) if obj else "")
    return type(obj).__name__


def probe_one(session, pid: str, dataset: str, kind: str, url: str, params, timeout: int = 20) -> dict:
    full = (NSE + url) if kind == "api" else url
    out = {"id": pid, "dataset": dataset, "status": "error", "ctype": "?", "bytes": "?", "shape": ""}
    try:
        r = session.get(full, params=params, timeout=timeout, stream=True, headers={"Referer": "https://www.bseindia.com/"} if "bseindia" in full else None)
        body = b""
        for chunk in r.iter_content(4096):
            body = chunk
            break
        r.close()
        out["status"] = r.status_code
        out["ctype"] = (r.headers.get("Content-Type") or "?").split(";")[0]
        out["bytes"] = r.headers.get("Content-Length") or "?"
        out["shape"] = shape_of(body, out["ctype"]) if r.status_code == 200 else ""
    except Exception as exc:                                                          # noqa: BLE001
        out["status"] = type(exc).__name__
    return out


def run_probe(session=None, sleep: float = 1.5) -> list[dict]:
    if not enabled():
        return []
    if session is None:
        from nse_client import NSEClient
        cli = NSEClient()
        try:
            cli._prime()
        except Exception as exc:                                                      # noqa: BLE001
            log.error("DATAPROBE|ERROR NSE session could not be primed: %s (NSE api probes will show their own status)", type(exc).__name__)
        session = cli.session
    res = []
    for pid, ds, kind, url, params in PROBES:
        o = probe_one(session, pid, ds, kind, url, params)
        res.append(o)
        log.info("DATAPROBE|%s|%s|status=%s|ctype=%s|bytes=%s|shape=%s", o["id"], o["dataset"], o["status"], o["ctype"], o["bytes"], o["shape"][:400])
        time.sleep(sleep)
    ok = sum(1 for o in res if o["status"] == 200)
    log.info("DATAPROBE|SUMMARY probes=%d;ok=%d;failed=%d", len(res), ok, len(res) - ok)
    return res


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("data_probe not scheduled (DATA_PROBE=off)")
        return
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=8), timezone=ist), args=["data_probe", run_probe], id="data_probe_once", replace_existing=True, misfire_grace_time=3600)
    log.info("Scheduled data_probe (DATA_PROBE=on): once 8 minutes after start")

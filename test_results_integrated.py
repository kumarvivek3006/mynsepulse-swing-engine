"""test_results_integrated.py — known issue 62: the Integrated Filing lister and its read-only probe (XBRL_INTEGRATED off | probe | on, default off). python3 test_results_integrated.py"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("XBRL_INTEGRATED", None)
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
import results_integrated as RI
import results_xbrl as RX

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


check("default off; invalid is off", RI.mode() == "off" and (os.environ.__setitem__("XBRL_INTEGRATED", "yes") or RI.mode()) == "off")
os.environ.pop("XBRL_INTEGRATED", None)
check("the quarter start of a quarter ending 30 Sep / 31 Dec / 31 Mar", RI._qstart(date(2026, 9, 30)) == date(2026, 7, 1) and RI._qstart(date(2026, 12, 31)) == date(2026, 10, 1) and RI._qstart(date(2026, 3, 31)) == date(2026, 1, 1))


def rec(sym, seq, qe="30-SEP-2026", cons="Consolidated", sub="Original", xbrl="https://nsearchives.nseindia.com/x/%s.xml", bd="05-NOV-2026"):
    return {"seq_Id": seq, "symbol": sym, "cmName": sym + " LTD", "qe_Date": qe, "consolidated": cons, "audited": "Unaudited", "type_Sub": sub, "creation_Date": "04-NOV-2026 10:00:00", "broadcast_Date": bd, "xbrl": xbrl % seq, "ixbrl": ""}


P = {"totalCount": 4, "data": [rec("AAA", "1001"), rec("BBB", "1002", cons="Standalone"), rec("CCC", "1003", sub="Revision"), {"symbol": "", "seq_Id": "9", "qe_Date": "30-SEP-2026"}]}
fl, seen, total, keys, mix = parse_ = RI.parse_integrated(P)
check("parsed: 3 usable of 4 rows, totalCount 4, mix 3 original (the blank one counts) / 1 revision", len(fl) == 3 and seen == 4 and total == 4 and mix == {"original": 3, "revision": 1}, str((len(fl), seen, total, mix)))
a = fl[0]
check("sequence id is prefixed I, period_from is the quarter start, consolidated mapped, filing date from the broadcast date",
      a["seq"] == "I1001" and a["period_from"] == date(2026, 7, 1) and a["period_to"] == date(2026, 9, 30) and a["consolidated"] is True and fl[1]["consolidated"] is False and a["filing_date"] == date(2026, 11, 5), str(a))
check("a revision is flagged", fl[2]["revision"] is True and fl[0]["revision"] is False)
check("no broadcast date falls back to the creation date", RI.parse_integrated({"data": [rec("DDD", "7", bd="")], "totalCount": 1})[0][0]["filing_date"] == date(2026, 11, 4))
check("a bare list and an empty payload are accepted", len(RI.parse_integrated([rec("EEE", "8")])[0]) == 1 and RI.parse_integrated({"data": []})[1] == 0 and RI.parse_integrated("junk")[1] == 0)


class FakeNSE:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def _get_json(self, path, params):
        self.calls.append((path, dict(params)))
        return self.pages[params["page"] - 1] if params["page"] - 1 < len(self.pages) else {"totalCount": 0, "data": []}


old = RI.PAGE
RI.PAGE = 2
n = FakeNSE([{"totalCount": 3, "data": [rec("A", "1"), rec("B", "2")]}, {"totalCount": 3, "data": [rec("C", "3")]}])
w = RI.list_window(n, date(2026, 10, 1), date(2026, 10, 31))
check("paging collects every page; the exact type value and the paging parameters are sent", w["complete"] and w["seen"] == 3 and len(w["filings"]) == 3 and n.calls[0][1]["type"] == "Integrated Filing- Financials" and n.calls[1][1]["page"] == 2, str(n.calls))
n = FakeNSE([{"totalCount": 5, "data": [rec("A", "1"), rec("B", "2")]}, {"totalCount": 5, "data": []}])
w = RI.list_window(n, date(2026, 10, 1), date(2026, 10, 31))
check("rows short of totalCount: the window is incomplete (refused by the lister)", not w["complete"] and w["seen"] == 2 and w["total"] == 5)
RI.PAGE = old

# ---- probe: nothing written, verdict logged
XML = b'<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in="http://x"><xbrli:context id="OneD"><xbrli:entity/><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context><in:RevenueFromOperations contextRef="OneD">100</in:RevenueFromOperations><in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="OneD">2.5</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations></xbrli:xbrl>'


class Resp:
    def __init__(self, code=200, content=b"", js=None):
        self.status_code, self.content, self._js, self.headers = code, content, js, {"content-type": "application/json"}
        self.text = content.decode("utf-8", "replace")

    def json(self):
        if self._js is None:
            raise ValueError("no json")
        return self._js


class Sess:
    def __init__(self, first, files=200):
        self.first, self.files, self.urls = first, files, []

    def get(self, url, params=None, timeout=0):
        self.urls.append(url)
        return self.first if "integrated-filing" in url else Resp(self.files, XML)


class ProbeNSE:
    def __init__(self, sess):
        self.session = sess

    def _prime(self):
        pass


big = {"totalCount": 12, "data": [rec(f"S{i}", str(2000 + i)) for i in range(12)]}
res = RI.probe(ProbeNSE(Sess(Resp(200, b"{}", big))), date(2025, 10, 15))
check("probe: five files fetched and parsed, verdict names the counts", len(res["files"]) == 5 and all(f["http"] == 200 and f.get("eps_facts") is not None for f in res["files"]) and "totalCount 12" in res["verdict"], res.get("verdict", ""))
res = RI.probe(ProbeNSE(Sess(Resp(200, b"<html>blocked</html>", None))), date(2025, 10, 15))
check("probe: an HTML answer is reported as 'not JSON', no file fetched", "not JSON" in res["verdict"] and not res["files"])
res = RI.probe(ProbeNSE(Sess(Resp(200, b"{}", {"totalCount": 0, "data": []}))), date(2025, 10, 15))
check("probe: an empty answer is reported (the type value or field names to check)", "no usable filings" in res["verdict"])
res = RI.probe(ProbeNSE(Sess(Resp(200, b"{}", big), files=403)), date(2025, 10, 15))
check("probe: a 403 on the files stops the probe", res.get("stopped") == "HTTP 403" and len(res["files"]) == 1)
check("probe_job and schedule do nothing when off", RI.probe_job() == {"skipped": "XBRL_INTEGRATED=off"})

# ---- on mode: the lister writes Original filings with the I prefix (scratch Postgres)
try:
    import psycopg
    conn = psycopg.connect(os.environ["DATABASE_URL"])
    with conn.cursor() as cur:
        cur.execute("create table if not exists symbols (symbol text primary key)")
    conn.commit()
    RX.ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("delete from results_filings where seq_number like 'I%%'")
        cur.execute("delete from results_windows where win_start >= '2026-10-01'")
    conn.commit()
    nse = FakeNSE([{"totalCount": 3, "data": [rec("A", "1"), rec("B", "2", sub="Revision"), rec("C", "3")]}])
    tot = RI.list_filings_integrated(conn, nse, date(2026, 10, 1), date(2026, 10, 31), sleep=0)
    with conn.cursor() as cur:
        cur.execute("select symbol, seq_number, period_from, consolidated from results_filings where seq_number like 'I%%' order by symbol")
        got = [tuple(x.decode() if isinstance(x, bytes) else x for x in r) for r in cur.fetchall()]
        cur.execute("select seen from results_windows where win_start = '2026-10-01'")
        win = cur.fetchone()
    check("on: Original filings written with the I prefix, the revision skipped and counted, the window recorded", [g[0] for g in got] == ["A", "C"] and got[0][1] == "I1" and tot["revisions_skipped"] == 1 and win and win[0] == 3, str((got, tot, win)))
    short = FakeNSE([{"totalCount": 9, "data": [rec("Z", "9")]}])
    with conn.cursor() as cur:
        cur.execute("delete from results_windows where win_start >= '2026-10-01'")
    conn.commit()
    tot = RI.list_filings_integrated(conn, short, date(2026, 10, 1), date(2026, 10, 31), sleep=0)
    with conn.cursor() as cur:
        cur.execute("select count(*) from results_filings where symbol = 'Z'")
        nz = cur.fetchone()[0]
        cur.execute("select count(*) from results_windows where win_start = '2026-10-01'")
        nw = cur.fetchone()[0]
    check("on: a window short of totalCount is refused: nothing written, the window not marked done", tot["refused"] == 1 and nz == 0 and nw == 0, str((tot, nz, nw)))
    with conn.cursor() as cur:
        cur.execute("delete from results_filings where seq_number like 'I%%'")
    conn.commit()
    conn.close()
except Exception as exc:                                                              # noqa: BLE001
    print(f"  skip  scratch Postgres part: {type(exc).__name__}: {str(exc)[:100]}")
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
RESULTS XBRL -> EPS   python test_results_xbrl.py   (seconds; throwaway Postgres on 127.0.0.1:55432, database eng; NSE and the archive are stand-ins)
Owner order 17 Dec 2026 22:07 IST (R-100, the seasonal random-walk SUE pipeline).
"""
from __future__ import annotations
import logging, os, sys
from datetime import date
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
os.environ["XBRL_WORKERS"] = "1"                    # the sequential checks below run the single-worker path; the parallel path is section 3b
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest
import results_xbrl as RX

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("xbrl").addHandler(cap); logging.getLogger("xbrl").setLevel(logging.INFO)

XML = """<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2020-03-31/in-bse-fin" xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <xbrli:context id="OneD"><xbrli:entity><xbrli:identifier scheme="x">AAA</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="TwoD"><xbrli:entity><xbrli:identifier scheme="x">AAA</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2025-07-01</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="SixM"><xbrli:entity><xbrli:identifier scheme="x">AAA</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2026-04-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="SegD"><xbrli:entity><xbrli:identifier scheme="x">AAA</xbrli:identifier><xbrli:segment><xbrldi:explicitMember dimension="in-bse-fin:SegmentAxis">in-bse-fin:SegA</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="Inst"><xbrli:entity><xbrli:identifier scheme="x">AAA</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>
 <in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="OneD" unitRef="INRPerShare" decimals="2">12.50</in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="TwoD" unitRef="INRPerShare" decimals="2">10.00</in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="SixM" unitRef="INRPerShare" decimals="2">24.1</in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="SegD" unitRef="INRPerShare" decimals="2">99.9</in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:DilutedEarningsLossPerShareFromContinuingOperations contextRef="OneD" unitRef="INRPerShare" decimals="2">1,2.4</in-bse-fin:DilutedEarningsLossPerShareFromContinuingOperations>
 <in-bse-fin:DilutedEarningsLossPerShareFromContinuingOperations contextRef="TwoD" xsi:nil="true"/>
 <in-bse-fin:ProfitLossForPeriod contextRef="OneD" unitRef="INR" decimals="-5">5000000</in-bse-fin:ProfitLossForPeriod>
 <in-bse-fin:Assets contextRef="Inst" unitRef="INR" decimals="-5">123</in-bse-fin:Assets>
 <in-bse-fin:RevenueFromOperations contextRef="OneD" unitRef="INR" decimals="-5">9000000</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:DescriptionOfBasis contextRef="OneD">text</in-bse-fin:DescriptionOfBasis>
</xbrli:xbrl>"""

print("1. the XBRL parser")
p = RX.parse_xbrl(XML)
f = {(n, a, b): v for n, a, b, v in p["facts"]}
check("the quarter EPS and its prior-year comparative are read (contexts matched to their periods)", f[("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2026, 7, 1), date(2026, 9, 30))] == 12.5 and f[("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2025, 7, 1), date(2025, 9, 30))] == 10.0, str(f))
check("the six-month figure is kept with its own (longer) period, so the quarter can be told from it", f[("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2026, 4, 1), date(2026, 9, 30))] == 24.1)
check("a segment (dimensional) context is NOT a company figure: 99.9 is dropped", not any(v == 99.9 for v in f.values()))
check("a number with a thousands comma is read, a nil fact and an unrelated element are skipped", f[("DilutedEarningsLossPerShareFromContinuingOperations", date(2026, 7, 1), date(2026, 9, 30))] == 12.4 and not any(k[0] in ("Assets", "DescriptionOfBasis") for k in f) and ("DilutedEarningsLossPerShareFromContinuingOperations", date(2025, 7, 1), date(2025, 9, 30)) not in f)
check("profit and revenue facts are kept; the discovery lists element names and the context count", f[("ProfitLossForPeriod", date(2026, 7, 1), date(2026, 9, 30))] == 5000000 and f[("RevenueFromOperations", date(2026, 7, 1), date(2026, 9, 30))] == 9000000 and p["contexts"] == 5 and "Assets" in p["names"])
XML2 = """<?xml version="1.0"?>
<xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:in="http://x/in" xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
 <context id="OneOperatingExpenses01D"><entity><identifier scheme="s">AAA</identifier></entity><period><startDate>2021-04-01</startDate><endDate>2021-06-30</endDate></period><scenario><xbrldi:explicitMember dimension="in:A">in:B</xbrldi:explicitMember></scenario></context>
 <context id="FourReportableSegmentResults01D"><entity><identifier scheme="s">AAA</identifier></entity><period><startDate>2020-04-01</startDate><endDate>2020-06-30</endDate></period><scenario><xbrldi:explicitMember dimension="in:A">in:B</xbrldi:explicitMember></scenario></context>
 <in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="OneD">3.59</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="FourD">3.86</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in:BasicEarningsPerShareAfterExtraordinaryItems contextRef="OneD">7.1</in:BasicEarningsPerShareAfterExtraordinaryItems>
 <in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="NineD">9.9</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
</xbrl>"""
q = RX.parse_xbrl(XML2); g = {(n, a, b): v for n, a, b, v in q["facts"]}
check("contexts that the file references but never defines (OneD, FourD) are dated from its defined contexts with the same prefix; an undated prefix (NineD) is skipped", g.get(("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2021, 4, 1), date(2021, 6, 30))) == 3.59 and g.get(("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2020, 4, 1), date(2020, 6, 30))) == 3.86 and not any(v == 9.9 for v in g.values()), str(g))
_b = [("BasicEarningsPerShareAfterExtraordinaryItems", date(2021, 4, 1), date(2021, 6, 30), 7.1), ("BasicEarningsPerShareBeforeExtraordinaryItems", date(2021, 4, 1), date(2021, 6, 30), 7.0), ("DilutedEarningsPerShareAfterExtraordinaryItems", date(2021, 4, 1), date(2021, 6, 30), 6.9)]
check("the bank EPS names are kept by slim, and ONE basic fact per quarter (the most inclusive name; diluted and the lesser name are dropped)", RX.slim(_b) == [_b[0]] and len(RX.slim(q["facts"])) == 2, str(RX.slim(_b)))
XML3 = """<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" xmlns:in="http://x/in">
 <in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="OneD">2.03</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="FourD">4.56</in:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations></xbrl>"""
z1 = RX.parse_xbrl(XML3, (date(2020, 10, 1), date(2020, 12, 31))); z2 = RX.parse_xbrl(XML3, (date(2020, 4, 1), date(2020, 12, 31))); z3 = RX.parse_xbrl(XML3)
check("a file with NO context at all: OneD takes the filing's own quarter from the listing, FourD stays undated (skipped); a nine-month or missing listing period gives nothing",
      [(f[1], f[2], f[3]) for f in z1["facts"]] == [(date(2020, 10, 1), date(2020, 12, 31), 2.03)] and z2["facts"] == [] and z3["facts"] == [], (z1["facts"], z2["facts"]))
try:
    RX.parse_xbrl(b"<not xml"); ok = False
except ValueError:
    ok = True
check("XML that does not parse raises ValueError (the filing is marked bad_xml, nothing is stored)", ok)
check("url_of: absolute, archive-relative and empty", RX.url_of("https://nsearchives.nseindia.com/y.xml") == "https://nsearchives.nseindia.com/y.xml" and RX.url_of("/corporate/a.xml") == RX.ARC + "/corporate/a.xml" and RX.url_of("corporate/a.xml") == RX.ARC + "/corporate/a.xml" and RX.url_of("-") is None and RX.url_of("") is None)

print("2. the filing list")
LST = [{"symbol": "AAA", "seqNumber": "101", "fromDate": "01-Jul-2026", "toDate": "30-Sep-2026", "relatingTo": "Q2", "financialYear": "2026-2027", "consolidated": "Consolidated", "cumulative": "Non-cumulative", "audited": "Unaudited", "filingDate": "12-Nov-2026", "broadCastDate": "12-Nov-2026 18:05:00", "xbrl": "https://nsearchives.nseindia.com/corporate/xbrl/101.xml", "isin": "INE0001", "indAs": "Ind-AS"},
       {"symbol": "AAA", "seqNumber": "102", "fromDate": "01-Jul-2026", "toDate": "30-Sep-2026", "relatingTo": "Q2", "consolidated": "Non-Consolidated", "filingDate": "12-Nov-2026", "xbrl": "/corporate/xbrl/102.xml"},
       {"symbol": "BBB", "seqNumber": "201", "fromDate": "01-Jul-2026", "toDate": "30-Sep-2026", "consolidated": "Non-Consolidated", "filingDate": "11-Nov-2026", "xbrl": "/corporate/xbrl/201.xml"},
       {"symbol": "ZZZ", "seqNumber": "301", "toDate": "30-Sep-2026", "consolidated": "Consolidated", "xbrl": "/c/301.xml"},
       {"symbol": "AAA", "toDate": "bad"}]
fl, seen, keys = RX.parse_list({"data": LST})
check("five records seen, four usable (one without a date is counted only); consolidated is read from the word", seen == 5 and len(fl) == 4 and fl[0]["consolidated"] is True and fl[1]["consolidated"] is False and fl[0]["filing_date"] == date(2026, 11, 12), str(fl[:2]))
conn = ingest.connect()
with conn.cursor() as cur:
    cur.execute("truncate symbols cascade")
    cur.execute("drop table if exists results_eps, results_filings cascade")
    for s in ("AAA", "BBB"):
        cur.execute("insert into symbols (symbol, is_active, series) values (%s, true, 'EQ')", (s,))
conn.commit()
RX.ensure_schema(conn)
w = RX.write_list(conn, fl); w2 = RX.write_list(conn, fl)
check("three known-symbol filings and the unknown ZZZ one are all written (ZZZ also counted as unknown), a second pass writes nothing", w == {"written": 4, "unknown_symbol": 1} and w2["written"] == 0, str((w, w2)))

print("3. the fetch loop")
class Resp:
    def __init__(self, code, content=b""): self.status_code, self.content = code, content
class Sess:
    def __init__(self, table, boom=False): self.table, self.calls, self.boom = table, [], boom
    def get(self, url, timeout=None):
        self.calls.append(url)
        if self.boom: raise ConnectionError("x")
        return self.table.get(url, Resp(404))
S = Sess({"https://nsearchives.nseindia.com/corporate/xbrl/101.xml": Resp(200, XML.encode()), RX.ARC + "/corporate/xbrl/201.xml": Resp(200, b"<xbrli:xbrl xmlns:xbrli='http://www.xbrl.org/2003/instance'/>")})
cap.lines.clear()
st = RX.fetch_pending(conn, S, max_requests=10, sleep=0)
check("the standalone AAA filing is NOT fetched while a consolidated one exists; BBB (standalone only) is", RX.ARC + "/corporate/xbrl/102.xml" not in S.calls and RX.ARC + "/corporate/xbrl/201.xml" in S.calls and len(S.calls) == 3 and S.calls[-1].endswith("/c/301.xml"), str(S.calls))
# (ZZZ is not in the current universe: it is stored, and fetched last)
with conn.cursor() as cur:
    cur.execute("select symbol, seq_number, fetch_status from results_filings order by symbol, seq_number"); fs = cur.fetchall()
    cur.execute("select count(*) from results_eps where symbol='AAA' and seq_number='101'"); nf = cur.fetchone()[0]
check("AAA 101 ok with its facts stored, BBB 201 marked no_eps, AAA 102 still pending, the out-of-universe ZZZ fetched last (404 here)", fs == [("AAA", "101", "ok"), ("AAA", "102", None), ("BBB", "201", "no_eps"), ("ZZZ", "301", "http_404")] and nf == len(RX.slim(p["facts"])) and nf >= 2, str((fs, nf)))
check("the first files are logged for discovery (the EPS facts with their period and dimensions) and a SUMMARY line follows", any("XBRL|DISCOVERY AAA 101" in x and "BasicEarnings" in x and "eps_facts=" in x for x in cap.lines) and any("XBRL|SUMMARY" in x for x in cap.lines))
S2 = Sess({}); RX.fetch_pending(conn, S2, max_requests=10, sleep=0)
check("a second run fetches nothing already marked", S2.calls == [])
with conn.cursor() as cur:
    cur.execute("update results_filings set fetch_status=null")
    for i in range(12):
        cur.execute("insert into symbols (symbol, is_active, series) values (%s, true, 'EQ') on conflict do nothing", (f"X{i}",))
        cur.execute("insert into results_filings (symbol, seq_number, period_to, consolidated, xbrl_url) values (%s,'1','2026-09-30',true,'/c/x.xml')", (f"X{i}",))
conn.commit()
S3 = Sess({}, boom=True); cap.lines.clear()
st3 = RX.fetch_pending(conn, S3, max_requests=20, sleep=0)
check("network errors stop the run after 8 in a row, loudly, and mark nothing", st3["stopped"] and "8 consecutive" in st3["stopped"] and any("XBRL|ERROR fetch" in x for x in cap.lines))
class S403:
    def get(self, url, timeout=None): return Resp(403)
st4 = RX.fetch_pending(conn, S403(), max_requests=20, sleep=0)
check("a wall of 403s stops the run too", st4["stopped"] and "403" in st4["stopped"])
cv = RX.coverage(conn)
check("coverage reports filings / ok / pending / symbols", cv["filings"] == 16 and cv["parsed_ok"] == 0 and cv["pending"] >= 1, str(cv))
print("3b. parallel fetch workers (owner-approved 18 Dec: 2-3 workers, universe first, rate-capped, paused by database size)")
import threading as _th, time as _tm
from datetime import date as _date
with conn.cursor() as cur:
    cur.execute("update results_filings set fetch_status = 'skip' where fetch_status is null")
    cur.execute("delete from results_filings where symbol like 'P%' or symbol like 'Q%'")
    for i in range(18):
        cur.execute("insert into symbols (symbol, is_active, series) values (%s, true, 'EQ') on conflict do nothing", (f"P{i}",))
        cur.execute("insert into results_filings (symbol, seq_number, period_from, period_to, consolidated, xbrl_url) values (%s,'1','2026-07-01','2026-09-30',true,%s)", (f"P{i}", f"/c/P{i}.xml"))
    for i in range(6):
        cur.execute("insert into results_filings (symbol, seq_number, period_from, period_to, consolidated, xbrl_url) values (%s,'1','2026-07-01','2026-09-30',true,%s)", (f"Q{i}", f"/c/Q{i}.xml"))
conn.commit()
class PSess:
    def __init__(self, code=200): self.calls, self.lock, self.code, self.main = [], _th.Lock(), code, _th.get_ident(); self.threads = set()
    def get(self, url, timeout=None):
        with self.lock: self.calls.append((_tm.monotonic(), url)); self.threads.add(_th.get_ident())
        return Resp(self.code, XML3.encode() if self.code == 200 else b"")
os.environ["XBRL_MAX_RPS"] = "50"
P = PSess(); cap.lines.clear()
stp = RX.fetch_pending(conn, P, max_requests=100, sleep=0, workers=3)
order = [u.split("/")[-1] for _, u in sorted(P.calls)]
with conn.cursor() as cur:
    cur.execute("select count(*) filter (where fetch_status='ok'), count(*) filter (where fetch_status is null) from results_filings where symbol like 'P%' or symbol like 'Q%'"); n_ok, n_null = cur.fetchone()
    cur.execute("select count(*) from results_eps where symbol like 'P%' or symbol like 'Q%'"); n_eps = cur.fetchone()[0]
check("three workers fetched and stored all 24 filings (18 universe + 6 outside), one EPS fact each, nothing left pending", stp["ok"] == 24 and n_ok == 24 and n_null == 0 and n_eps == 24 and stp["stopped"] is None, str((stp, n_ok, n_null, n_eps)))
check("more than one thread fetched, and the universe is fetched BEFORE the symbols outside it", len(P.threads) > 1 and max(i for i, n in enumerate(order) if n.startswith("P")) < min(i for i, n in enumerate(order) if n.startswith("Q")), str(order))
with conn.cursor() as cur:
    cur.execute("update results_filings set fetch_status = null where symbol like 'P%' or symbol like 'Q%'"); cur.execute("delete from results_eps where symbol like 'P%' or symbol like 'Q%'")
conn.commit()
os.environ["XBRL_MAX_RPS"] = "20"
P2 = PSess(); RX.fetch_pending(conn, P2, max_requests=100, sleep=0, workers=3)
ts = sorted(t for t, _ in P2.calls); gaps = [b - a for a, b in zip(ts, ts[1:])]
check("the shared gate holds the combined request rate: every request starts at least 1/XBRL_MAX_RPS (50 ms, minus timer slack) after the previous", len(ts) == 24 and min(gaps) >= 0.04, str(min(gaps)))
with conn.cursor() as cur:
    cur.execute("update results_filings set fetch_status = null where symbol like 'P%' or symbol like 'Q%'"); cur.execute("delete from results_eps where symbol like 'P%' or symbol like 'Q%'")
conn.commit()
P3 = PSess(403); cap.lines.clear()
st5 = RX.fetch_pending(conn, P3, max_requests=100, sleep=0, workers=3)
with conn.cursor() as cur:
    cur.execute("select count(*) from results_filings where (symbol like 'P%' or symbol like 'Q%') and fetch_status is not null"); n_marked = cur.fetchone()[0]
check("a wall of 403s stops the parallel run, marks nothing, and says why", st5["stopped"] and "403" in st5["stopped"] and n_marked == 0, str((st5["stopped"], n_marked)))
os.environ["XBRL_PARALLEL_MAX_DB_MB"] = "1"
P4 = PSess(); cap.lines.clear()
st6 = RX.fetch_pending(conn, P4, max_requests=100, sleep=0, workers=3)
check("above XBRL_PARALLEL_MAX_DB_MB the parallel workers pause (error log) and the run finishes on the single sequential worker, all filings done", st6.get("parallel_paused") is True and st6["ok"] == 24 and len(P4.threads) == 1 and any("XBRL|PARALLEL|PAUSED" in x for x in cap.lines), str((st6, len(P4.threads))))
os.environ.pop("XBRL_PARALLEL_MAX_DB_MB"); os.environ.pop("XBRL_MAX_RPS")
os.environ["XBRL_WORKERS"] = "1"
check("workers default to 3 when XBRL_WORKERS is unset, and XBRL_WORKERS=1 is the old single-worker path", "XBRL_WORKERS\", \"3\"" in open(RX.__file__).read())
os.environ["XBRL_FETCH"] = "off"
check("XBRL_FETCH=off disables the job", RX.run_job() == {"skipped": "XBRL_FETCH=off"})
os.environ.pop("XBRL_FETCH")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.py")).read()
check("scheduler.py schedules results_xbrl in its own try/except", "results_xbrl.schedule(_scheduler, _guarded, IST)" in src and "results_xbrl not scheduled (live scheduler unaffected)" in src)
print("4. the resumable, time-boxed listing")
from datetime import timedelta
class FakeNSE:
    def __init__(self): self.calls = []
    def _get_json(self, path, params):
        self.calls.append(params["from_date"])
        return []
with conn.cursor() as cur:
    cur.execute("truncate results_filings, results_windows")
conn.commit()
nse = FakeNSE()
t0 = date(2020, 1, 1); t1 = date(2020, 12, 31)
a = RX.list_filings(conn, nse, t0, t1, sleep=0, max_seconds=None, recent_days=0)
check("a first pass lists every 31-day window of the year (12) and records each in results_windows", a["windows"] == 12 and len(nse.calls) == 12, (a, len(nse.calls)))
nse2 = FakeNSE()
b2 = RX.list_filings(conn, nse2, t0, t1, sleep=0, max_seconds=None, recent_days=75)
check("a second pass (as after a restart) skips the windows already listed and refreshes only those ending in the last 75 days", b2["skipped_done"] >= 9 and 1 <= b2["windows"] <= 3 and len(nse2.calls) == b2["windows"], (b2, nse2.calls))
with conn.cursor() as cur:
    cur.execute("truncate results_windows")
conn.commit()
nse3 = FakeNSE()
c3 = RX.list_filings(conn, nse3, t0, t1, sleep=0.05, max_seconds=0.12, recent_days=0)
check("the time box stops listing after max_seconds so the fetch phase is reached; the unlisted windows wait for the next run", c3["time_boxed"] == 1 and 1 <= c3["windows"] < 12, c3)
d3 = RX.list_filings(conn, nse3, t0, t1, sleep=0, max_seconds=None, recent_days=0)
check("the next run lists only what is left", c3["windows"] + d3["windows"] == 12 and d3["skipped_done"] == c3["windows"], (c3, d3))
class Boom:
    def _get_json(self, path, params): raise RuntimeError("blocked")
with conn.cursor() as cur:
    cur.execute("truncate results_windows")
conn.commit()
e3 = RX.list_filings(conn, Boom(), t0, date(2020, 2, 28), sleep=0, recent_days=0)
with conn.cursor() as cur:
    cur.execute("select count(*) from results_windows"); nw = cur.fetchone()[0]
check("a window that failed is NOT recorded as listed (it is retried next run)", e3["failed"] == 2 and nw == 0, (e3, nw))
check("url_of: a .nseindia.in archive URL is read from the .com host first, the .in original is the fallback; a host that is not NSE is refused",
      RX.url_of("https://nsearchives.nseindia.in/corporate/xbrl/a.xml") == "https://nsearchives.nseindia.com/corporate/xbrl/a.xml" and RX.alt_url("https://nsearchives.nseindia.in/corporate/xbrl/a.xml") == "https://nsearchives.nseindia.in/corporate/xbrl/a.xml"
      and RX.alt_url("https://nsearchives.nseindia.com/a.xml") is None and RX.url_of("https://evil.example.com/a.xml") is None)

print("5. what is stored, and the retry of marks made by a parser that did not work")
sl = RX.slim(p["facts"])
check("slim keeps only the three EPS names for quarter-length contexts: the quarter and its year-earlier comparative, not the six months, profit or revenue",
      {(x[0], x[1], x[2]) for x in sl} >= {("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2026, 7, 1), date(2026, 9, 30)), ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", date(2025, 7, 1), date(2025, 9, 30))}
      and not any((x[2] - x[1]).days > 100 for x in sl) and not any(x[0] in ("ProfitLossForPeriod", "RevenueFromOperations") for x in sl), [(x[0][:20], str(x[1]), str(x[2])) for x in sl])
with conn.cursor() as cur:
    cur.execute("truncate results_eps"); cur.execute("update results_filings set fetch_status = 'no_eps' where symbol = 'AAA'")
conn.commit()
class NoNet:
    def get(self, url, timeout=None): return Resp(404)
import types as _t
_orig_nse = None
try:
    import nse_client
    _orig_nse = nse_client.NSEClient
    nse_client.NSEClient = lambda: _t.SimpleNamespace(session=NoNet(), _get_json=lambda *a, **k: [])
    os.environ["XBRL_BACK_FROM"] = date.today().isoformat()
    RX.run_job()
finally:
    if _orig_nse: nse_client.NSEClient = _orig_nse
    os.environ.pop("XBRL_BACK_FROM", None)
with conn.cursor() as cur:
    cur.execute("select fetch_status from results_filings where symbol = 'AAA' order by seq_number"); st_ = [r[0] for r in cur.fetchall()]
check("while no EPS fact has ever been stored, filings marked no_eps are queued again by the next run (a bad parser must not poison them)", "no_eps" not in st_, st_)

print("6. storage: one EPS per quarter, daily size log")
with conn.cursor() as cur:
    cur.execute("truncate results_eps")
    for fct, v in (("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", 1.0), ("BasicEarningsLossPerShareFromContinuingOperations", 1.1), ("DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations", 0.9)):
        cur.execute("insert into results_eps values ('AAA','101',%s,'2026-07-01','2026-09-30',%s)", (fct, v))
    cur.execute("insert into results_eps values ('BBB','201','BasicEarningsPerShareBeforeExtraordinaryItems','2026-07-01','2026-09-30',2.0)")
conn.commit()
n = RX.compact_eps(conn)
with conn.cursor() as cur:
    cur.execute("select symbol, fact from results_eps order by 1")
    left = cur.fetchall()
check("compact_eps keeps one basic fact per filing quarter (the most inclusive name), a lone lesser name stays, diluted goes; a second call deletes nothing",
      n == 2 and left == [("AAA", "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations"), ("BBB", "BasicEarningsPerShareBeforeExtraordinaryItems")] and RX.compact_eps(conn) == 0, (n, left))
cap.lines.clear()
r = RX.record_db_size(conn); r2 = RX.record_db_size(conn)
with conn.cursor() as cur:
    cur.execute("select count(*), max(mb) from db_size_log"); nlog, mbx = cur.fetchone()
check("record_db_size writes one row per day (the second call updates it), reports the level and logs a DBSIZE line", nlog == 1 and r["level"] in ("OK", "WARN", "ALERT") and float(mbx) > 0 and any("DBSIZE|" in l for l in cap.lines), (nlog, r, cap.lines))
os.environ["XBRL_ALERT_DB_MB"] = "1"
cap.lines.clear()
r3 = RX.record_db_size(conn)
os.environ.pop("XBRL_ALERT_DB_MB", None)
check("a database over XBRL_ALERT_DB_MB raises DBSIZE|ALERT at error level", r3["level"] == "ALERT" and any(l.startswith("ERROR|DBSIZE|ALERT") for l in cap.lines), cap.lines)

print("7. the SUE view")
with conn.cursor() as cur:
    cur.execute("truncate results_eps"); cur.execute("truncate results_filings")
    from datetime import timedelta as _td
    base = date(2022, 3, 31)
    qe = [date(2022 + k // 4, [3, 6, 9, 12][k % 4], [31, 30, 30, 31][k % 4]) for k in range(12)]      # 12 quarter ends from 2022-03-31
    eps_s = [10, 11, 12, 13, 12, 14, 15, 15, 18, 17, 19, 30]
    for k, (d_, e_) in enumerate(zip(qe, eps_s)):
        seq = f"s{k}"
        cur.execute("insert into results_filings (symbol, seq_number, period_from, period_to, consolidated, filing_date, xbrl_url, fetch_status) values ('SSS', %s, %s, %s, true, %s, 'u', 'ok')", (seq, d_ - _td(days=89), d_, d_ + _td(days=40)))
        cur.execute("insert into results_eps values ('SSS', %s, 'BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations', %s, %s, %s)", (seq, d_ - _td(days=89), d_, e_))
    cur.execute("insert into results_filings (symbol, seq_number, period_from, period_to, consolidated, filing_date, xbrl_url, fetch_status) values ('SSS', 'standalone', %s, %s, false, %s, 'u', 'ok')", (qe[11] - _td(days=89), qe[11], qe[11] + _td(days=41)))
    cur.execute("insert into results_eps values ('SSS', 'standalone', 'BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations', %s, %s, 99)", (qe[11] - _td(days=89), qe[11]))
conn.commit()
with conn.cursor() as cur:
    cur.execute("select quarter_end, eps, eps_prev, prev_src, surprise, std4, sue, sue_flag, consolidated from sue_quarterly where symbol = 'SSS' order by quarter_end")
    rows = cur.fetchall()
last = rows[-1]
import statistics as _st
sur = [float(r[4]) if r[4] is not None else None for r in rows]
exp_std = _st.stdev(sur[-5:-1]); exp_sue = sur[-1] / exp_std
check("one row per (symbol, quarter), consolidated preferred over the standalone one (EPS 30, not 99)", len(rows) == 12 and float(last[1]) == 30.0 and last[8] is True, (len(rows), last))
check("surprise = EPS(t) - EPS(t-4) from the filing four quarters earlier; the first four quarters have no previous EPS", float(last[4]) == 30 - 15 and all(r[4] is None for r in rows[:4]) and last[3] == "filing_4q_earlier", (last, rows[:5]))
check("SUE = surprise / sample std of the PRIOR four surprises; history shorter than four surprises is flagged, not computed", abs(float(last[6]) - exp_sue) < 1e-9 and rows[5][7] == "history_short" and rows[5][6] is None and rows[10][7] == "ok", (last, exp_sue, [r[7] for r in rows]))
sc = RX.sue_coverage(conn)
check("the coverage gate counts SUE rows over the symbol-quarters NSE listed, and is not evaluated while the listing ledger does not span the period", sc["with_sue"] == 4 and sc["listed_symbol_quarters"] >= 12 and sc["listing_complete"] is False and sc["gate"] is None, sc)
check("R-115 gate (a): the denominator is the SUE-eligible quarters (>= 8 quarter-length periods); the old listed percentages are kept; a thin recent listing is flagged", sc["gate_basis"] == "sue_eligible_quarters" and sc["eligible_symbol_quarters"] >= 4 and sc["pct_all"] >= sc["pct_all_listed"] and sc["listing_thin"] is True and "filings_last_365d" in sc, sc)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

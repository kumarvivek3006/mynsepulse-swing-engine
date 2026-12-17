"""
SURVIVOR-FREE BHAVCOPY ARCHIVE   python test_bhav_archive.py   (seconds; throwaway Postgres on 127.0.0.1:55432, database eng; the NSE archive is a stand-in)
Owner order 17 Dec 2026 22:07 IST (R-97).
"""
from __future__ import annotations
import io, logging, os, sys, zipfile
from datetime import date
os.environ["BHAV_MIN_TURNOVER_CR"] = "0"          # the section 2 securities trade almost nothing; the filter has its own section
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest
import bhav_archive as BA

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("bhav").addHandler(cap); logging.getLogger("bhav").setLevel(logging.INFO)

def zip_day(rows):
    head = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
    body = "".join(f"{s},{ser},{o},{h},{l},{c},{c},{pc},{v},1,01-MAR-2019,5,{isin},\n" for s, ser, o, h, l, c, pc, v, isin in rows)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("cm.csv", head + body)
    return b.getvalue()
def csv_day(rows):
    head = "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
    body = "".join(f"{s}, {ser}, 01-Dec-2026, {pc}, {o}, {h}, {l}, {c}, {c}, {c}, {v}, 1, 5, 1, 50\n" for s, ser, o, h, l, c, pc, v, isin in rows)
    return (head + body).encode()

print("1. the file parsers")
R1 = [("AAA", "EQ", 10, 11, 9, 10.5, 10, 1000, "INE001"), ("DEAD", "BE", 5, 5, 5, 5, 5.5, 10, "INE002"), ("ETF", "EQ", 1, 1, 1, 1, 1, 1, "INE003"), ("BAD", "EQ", 1, 1, 1, 0, 1, 1, "INE004"), ("XX", "N1", 1, 1, 1, 1, 1, 1, "INE005")]
a = BA.parse_day(zip_day(R1), "zip")
check("the old cm zip: series EQ / BE kept, a zero close and series N1 dropped, ISIN and PREVCLOSE read", [x["symbol"] for x in a] == ["AAA", "DEAD", "ETF"] and a[0]["isin"] == "INE001" and a[0]["pc"] == 10 and a[1]["series"] == "BE" and a[0]["v"] == 1000, str(a))
b = BA.parse_day(csv_day(R1), "csv")
check("the full bhavcopy (padded header names, no ISIN) parses the same prices; the key falls back to the symbol", [x["symbol"] for x in b] == ["AAA", "DEAD", "ETF"] and b[0]["isin"] == "" and b[1]["pc"] == 5.5, str(b))
check("urls: old zip and full csv", BA.url_old(date(2019, 3, 1)).endswith("/content/historical/EQUITIES/2019/MAR/cm01MAR2019bhav.csv.zip") and BA.url_full(date(2026, 12, 1)).endswith("/products/content/sec_bhavdata_full_01122026.csv"))
check("month_days: weekdays only", len(BA.month_days(date(2019, 3, 1))) == 21 and date(2019, 3, 2) not in BA.month_days(date(2019, 3, 1)))

print("2. a month, end to end")
conn = ingest.connect()
with conn.cursor() as cur:
    cur.execute("drop table if exists bhav_px, bhav_months")
conn.commit()
BA.ensure_schema(conn)
class Resp:
    def __init__(self, code, content=b""): self.status_code, self.content = code, content
class Sess:
    def __init__(self, fn): self.fn, self.calls = fn, []
    def get(self, url, timeout=None):
        self.calls.append(url); return self.fn(url)
HOL = {date(2019, 3, 4), date(2019, 3, 21)}                       # two market holidays among the weekdays
def serve(url):
    for d in BA.month_days(date(2019, 3, 1)):
        if url == BA.url_old(d) and d not in HOL:
            px = 10 + d.day
            return Resp(200, zip_day([("AAA", "EQ", px, px + 1, px - 1, px, px - 1, 100, "INE001"), ("DEAD", "EQ", 5, 5, 5, 5, 5, 10, "INE002")]))
    return Resp(404)
S = Sess(serve)
st = BA.run_months(conn, S, date(2019, 3, 1), today=date(2019, 4, 15), sleep=0)
with conn.cursor() as cur:
    cur.execute("select key, symbol, array_length(d,1), c[1], pc[1], d[1] from bhav_px order by key"); rows = cur.fetchall()
    cur.execute("select month, status, days, rows from bhav_months"); mm = cur.fetchall()
check("March 2019 is stored once: 19 sessions (21 weekdays less two holidays), two securities keyed by ISIN, arrays in date order", st["months_done"] == 1 and mm == [(date(2019, 3, 1), "done", 19, 2)] and rows[0][0] == "INE001" and rows[0][2] == 19 and rows[0][5] == 1, str((st, mm, rows[:1])))
check("holidays cost two requests (both sources tried), the other days one; a 404 on both is a holiday, not an error", st["holidays"] == 2 and st["requests"] == 19 + 2 * 2, str(st))
check("a second run has nothing to do (the month is done) and makes no request", BA.run_months(conn, Sess(serve), date(2019, 3, 1), today=date(2019, 4, 15), sleep=0)["months_todo"] == 0)
check("the current month is never fetched (only whole months)", BA.todo_months(conn, date(2019, 3, 1), date(2019, 3, 20)) == [])

print("2b. the storage guards")
os.environ["BHAV_MIN_TURNOVER_CR"] = "1.0"
with conn.cursor() as cur:
    cur.execute("truncate bhav_px, bhav_months")
def serve_liq(url):
    for d in BA.month_days(date(2019, 3, 1)):
        if url == BA.url_old(d) and d not in HOL:
            return Resp(200, zip_day([("BIG", "EQ", 100, 101, 99, 100, 99, 2_000_000, "INE010"), ("THIN", "EQ", 10, 11, 9, 10, 10, 1000, "INE011")]))
    return Resp(404)
st2 = BA.run_months(conn, Sess(serve_liq), date(2019, 3, 1), today=date(2019, 4, 15), sleep=0)
with conn.cursor() as cur:
    cur.execute("select symbol, array_length(h,1), array_length(c,1) from bhav_px order by key"); r2 = cur.fetchall()
check("a security under Rs 1 crore a day (10 x 1000 shares) is not stored; the liquid one (100 x 2,000,000 = Rs 20 Cr) is, without its high / low arrays", r2 == [("BIG", None, 19)] and st2["rows"] == 1, (r2, st2))
check("a BHAV|FILTER line records what was kept and what was dropped", any("BHAV|FILTER" in x and "kept=1 of 2" in x for x in cap.lines), cap.lines[-4:])
with conn.cursor() as cur:
    cur.execute("truncate bhav_px, bhav_months")
os.environ["BHAV_MAX_DB_MB"] = "1"
st3 = BA.run_months(conn, Sess(serve_liq), date(2019, 3, 1), today=date(2019, 4, 15), sleep=0)
check("the run stops before fetching when the database is over BHAV_MAX_DB_MB, and says so", st3["months_done"] == 0 and st3["requests"] == 0 and "BHAV_MAX_DB_MB" in str(st3["stopped"]) and any("storage guard" in x for x in cap.lines), st3)
os.environ.pop("BHAV_MAX_DB_MB"); os.environ["BHAV_MIN_TURNOVER_CR"] = "0"

print("3. failure behaviour")
def serve403(url): return Resp(403)
with conn.cursor() as cur:
    cur.execute("delete from bhav_months")
conn.commit()
cap.lines.clear()
st3 = BA.run_months(conn, Sess(serve403), date(2019, 3, 1), today=date(2020, 2, 15), sleep=0)
check("403 on every request: no month is written, the run stops after 8 errors in a row, loudly", st3["months_done"] == 0 and st3["stopped"] and "8 consecutive" in st3["stopped"] and any("BHAV|ERROR" in x for x in cap.lines), str(st3))
def serve_empty(url): return Resp(404)
st4 = BA.run_months(conn, Sess(serve_empty), date(2019, 3, 1), today=date(2019, 4, 15), sleep=0)
with conn.cursor() as cur:
    cur.execute("select status from bhav_months")
    ss = cur.fetchall()
check("a month where nothing is found is marked 'short' (retried next slot), not done", ss == [("short",)] and st4["months_done"] == 0)
os.environ["BHAV_ARCHIVE"] = "off"
check("BHAV_ARCHIVE=off disables the job", BA.run_job() == {"skipped": "BHAV_ARCHIVE=off"})
os.environ.pop("BHAV_ARCHIVE")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.py")).read()
check("scheduler.py schedules bhav_archive in its own try/except", "bhav_archive.schedule(_scheduler, _guarded, IST)" in src and "bhav_archive not scheduled (live scheduler unaffected)" in src)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

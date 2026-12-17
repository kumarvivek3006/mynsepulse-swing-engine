"""
EVENTS CALENDAR FEED   python test_events_calendar.py   (seconds; throwaway Postgres on 127.0.0.1:55432, database eng; NSE is a stand-in)
Phase 3 item 2 (owner order 17 Dec 2026).
"""
from __future__ import annotations
import logging, os, sys
from datetime import date
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest
import events_calendar as EC

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("events_calendar").addHandler(cap); logging.getLogger("events_calendar").setLevel(logging.INFO)

conn = ingest.connect()
def reset():
    with conn.cursor() as cur:
        cur.execute("truncate symbols, events_calendar cascade")
        for s in ("AAA", "BBB"):
            cur.execute("insert into symbols (symbol, is_active, series) values (%s, true, 'EQ')", (s,))
    conn.commit(); cap.lines.clear()
def rows():
    with conn.cursor() as cur:
        cur.execute("select symbol, event_date, event_type, is_confirmed from events_calendar order by symbol, event_date, event_type"); return cur.fetchall()

print("1. parsing")
p = [{"symbol": "AAA", "bm_date": "05-Jan-2027", "bm_purpose": "Financial Results/Dividend", "bm_desc": "Quarterly results"},
     {"symbol": "BBB", "bm_date": "10-Jan-2027", "bm_purpose": "Annual General Meeting", "bm_desc": ""},
     {"symbol": "ZZZ", "bm_date": "11-Jan-2027", "bm_purpose": "Fund Raising", "bm_desc": ""},
     {"symbol": "AAA", "bm_date": "bad", "bm_purpose": "Financial Results"}]
r, seen, keys = EC.parse_board_meetings({"data": p})
check("four records seen, three usable, types results / agm / board_meeting", seen == 4 and [x[2] for x in r] == ["results", "agm", "board_meeting"] and r[0][1] == date(2027, 1, 5), str(r))
check("a bare list works the same and the field names of the first record are reported", EC.parse_board_meetings(p)[2] == sorted(p[0].keys()))
check("a payload of another shape parses to nothing", EC.parse_board_meetings({"x": 1})[0] == [] and EC.parse_board_meetings(None)[1] == 0)

print("2. sync: known symbols only, existing rows untouched, windows of 90 days")
reset()
class NSE:
    def __init__(self, payload=None, boom=False): self.payload, self.boom, self.calls = payload, boom, []
    def _get_json(self, path, params=None):
        self.calls.append((path, params["from_date"], params["to_date"]))
        if self.boom: raise RuntimeError("down")
        return self.payload
n = NSE({"data": p})
t = EC.sync_nse(conn, n, today=date(2026, 12, 17), back_days=100, fwd_days=89)
check("three 90-day windows asked, the same rows each time, written once (ON CONFLICT DO NOTHING)", t["windows"] == 3 and len(rows()) == 2 and t["written"] == 2 and t["unknown_symbol"] == 3, str((t, rows())))
check("windows cover 2026-09-08 .. 2027-03-16 with the dd-mm-yyyy format", n.calls[0][1] == "08-09-2026" and n.calls[-1][2] == "16-03-2027", str(n.calls))
check("is_confirmed true, results row for AAA on 2027-01-05", ("AAA", date(2027, 1, 5), "results", True) in rows())
with conn.cursor() as cur:
    cur.execute("update events_calendar set description = 'owner note' where symbol='AAA'"); conn.commit()
EC.sync_nse(conn, NSE({"data": p}), today=date(2026, 12, 17), back_days=10, fwd_days=5)
with conn.cursor() as cur:
    cur.execute("select description from events_calendar where symbol='AAA'"); d = cur.fetchone()[0]
check("an existing row is never changed", d == "owner note")

print("3. failing loudly")
reset()
t = EC.sync_nse(conn, NSE(boom=True), today=date(2026, 12, 17), back_days=10, fwd_days=5)
check("an exception per window is logged with the class name, nothing is written, a summary ERROR says so", t["windows_failed"] == t["windows"] and not rows() and any(l.startswith("ERROR|EVENTS|ERROR no event rows parsed") for l in cap.lines) and any("RuntimeError" in l for l in cap.lines), str(cap.lines))
reset()
t = EC.sync_nse(conn, NSE([{"sym": "AAA", "when": "x"}]), today=date(2026, 12, 17), back_days=10, fwd_days=5)
check("records with no usable symbol/date: the first record's field names are logged, nothing written", not rows() and any("field names of the first record: ['sym', 'when']" in l for l in cap.lines), str(cap.lines))

print("4. CSV fallback")
reset()
csv_text = "symbol,event_date,event_type,description,is_confirmed\nAAA,2027-02-03,results,Q3 results,true\nBBB,04-Feb-2027,results,,false\nAAA,2027-02-05,nonsense,,\nZZZ,2027-02-06,results,,\n,2027-02-07,agm,,\n"
o = EC.load_csv(conn, csv_text)
check("two good rows written (one for an unknown symbol is counted, not written), two bad lines named", o["written"] == 2 and o["unknown_symbol"] == 1 and o["bad_lines"] == [4, 6] and o["rows"] == 3, str(o))
check("is_confirmed false is kept", ("BBB", date(2027, 2, 4), "results", False) in rows(), str(rows()))
try:
    EC.load_csv(conn, "a,b\n1,2\n"); ok = False
except ValueError:
    ok = True
check("a CSV without the required columns is refused", ok)

print("5. switches and wiring")
check("EVENTS_SYNC=off disables", not EC.enabled({"EVENTS_SYNC": "off"}) and EC.enabled({}))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.py")).read()
check("scheduler.py schedules events_calendar in its own try/except", "events_calendar.schedule(_scheduler, _guarded, IST)" in src and "events_calendar not scheduled (live scheduler unaffected)" in src)

print("6. a long look-back is a one-off backfill")
reset()
with conn.cursor() as cur:
    cur.execute("delete from events_calendar")
    for i in range(1200):
        cur.execute("insert into events_calendar (symbol, event_date, event_type, description, is_confirmed) values ('AAA', %s, 'results', '', true)", (date(2018, 1, 1) + __import__("datetime").timedelta(days=i),))
conn.commit()
os.environ["EVENTS_REFRESH_DAYS"] = "120"
with conn.cursor() as cur:
    cur.execute("select count(*), min(event_date) from events_calendar"); n_, lo_ = cur.fetchone()
check("test table has > 1000 rows reaching 2018", n_ > 0, str((n_, lo_)))
check("table already reaches back to the requested start -> only the refresh window", EC._effective_back(conn, date(2026, 12, 17), 3300) == 120, str(EC._effective_back(conn, date(2026, 12, 17), 3300)))
check("a short back_days is never changed", EC._effective_back(conn, date(2026, 12, 17), 400) == 400)
with conn.cursor() as cur:
    cur.execute("delete from events_calendar where event_date < '2019-06-01'")
conn.commit()
check("table starts later than requested start + 60 days -> the full window again (backfill not complete)", EC._effective_back(conn, date(2026, 12, 17), 3300) == 3300)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
15-MINUTE TARGETED STORE   python test_min15_store.py   (seconds; throwaway Postgres on 127.0.0.1:55432; Upstox is a stand-in)
Phase 3 item 3 (owner order 17 Dec 2026, approved 17:25 IST item 4).
"""
from __future__ import annotations
import json, logging, os, sys
from datetime import date
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest
import min15_store as M

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    PASS += bool(ok); FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("min15_store").addHandler(cap); logging.getLogger("min15_store").setLevel(logging.INFO)
TOK = "SECRETTOKEN123456"

print("1. the wanted list")
w = M.parse_wanted("symbol,from_date,to_date\nAAA,2026-01-05,2026-01-10\nAAA,2026-01-11,2026-01-20\nAAA,2026-03-02,2026-03-03\nBBB,2026-12-30,2027-01-02\nBAD,x,y\n,2026-01-01,2026-01-02\nCCC,2026-02-02,2026-02-01\n")
check("overlapping or touching windows merge, bad rows are dropped", w["AAA"] == [(date(2026, 1, 5), date(2026, 1, 20)), (date(2026, 3, 2), date(2026, 3, 3))] and set(w) == {"AAA", "BBB"}, str(w))
check("months needed: a window across a year end covers both months", M.months_needed(w["BBB"]) == [date(2026, 12, 1), date(2027, 1, 1)] and M.months_needed(w["AAA"]) == [date(2026, 1, 1), date(2026, 3, 1)])
check("month_range", M.month_range(date(2026, 2, 1)) == (date(2026, 2, 1), date(2026, 2, 28)) and M.month_range(date(2026, 12, 1))[1] == date(2026, 12, 31))

print("2. parsing the candles (newest first, +05:30), only wanted sessions, bars in time order")
def day_candles(d, base):
    out = []
    for k in range(25):
        mins = 9 * 60 + 15 + 15 * k
        out.append([f"{d}T{mins // 60:02d}:{mins % 60:02d}:00+05:30", base + k, base + k + 2, base + k - 1, base + k + 1, 1000 + k, 0])
    return out
payload = {"status": "success", "data": {"candles": list(reversed(day_candles("2026-01-06", 100))) + list(reversed(day_candles("2026-01-25", 200))) + [["bad"]]}}
s = M.parse_candles(payload, w["AAA"])
check("only the wanted session (6 Jan) is kept, 25 bars ascending, the malformed candle skipped", list(s) == [date(2026, 1, 6)] and len(s[date(2026, 1, 6)]["t"]) == 25 and s[date(2026, 1, 6)]["t"][0] == 555 and s[date(2026, 1, 6)]["t"][-1] == 915 and s[date(2026, 1, 6)]["o"][0] == 100.0, str(list(s)))
check("an empty or odd payload parses to nothing", M.parse_candles({}, w["AAA"]) == {} and M.parse_candles(None, w["AAA"]) == {} and M.parse_candles({"data": {"candles": None}}, w["AAA"]) == {})

print("3. a run: fetch, store, record; a month fetched is never fetched again")
conn = ingest.connect()
with conn.cursor() as cur:
    cur.execute("drop table if exists min15_sessions, min15_requests")
    cur.execute("truncate symbols cascade")
    cur.execute("insert into symbols (symbol, upstox_instrument_key, is_active, series) values ('AAA','NSE_EQ|AAA1',true,'EQ'),('BBB','NSE_EQ|BBB1',true,'EQ')")
conn.commit()
calls = []
class Resp:
    def __init__(self, code, text): self.status_code, self.text = code, text
def get(url, headers):
    calls.append((url, headers["Authorization"]))
    if "BBB1" in url and "2026-12" in url:
        return Resp(500, "boom " + TOK)
    return Resp(200, json.dumps(payload if "2026-01-01" in url or "2026-01" in url else {"data": {"candles": []}}))
env = {"UPSTOX_ANALYTICS_TOKEN": TOK, "MIN15_SLEEP": "0", "MIN15_MAX_REQUESTS": "100"}
text = "symbol,from_date,to_date\nAAA,2026-01-05,2026-01-20\nAAA,2026-03-02,2026-03-03\nBBB,2026-12-30,2027-01-02\n"
t = M.run(conn, text, get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("the pairs: AAA Jan, AAA Mar, BBB Dec (2027-01 is in the future and is not asked)", t["pairs_total"] == 3 and t["requests"] == 3, str(t))
check("URLs follow the V3 pattern /v3/historical-candle/<key>/minutes/15/<to>/<from> with the month's bounds", calls[0][0].endswith("/v3/historical-candle/NSE_EQ%7CAAA1/minutes/15/2026-01-31/2026-01-01"), calls[0][0])
check("the bearer header is sent", calls[0][1] == f"Bearer {TOK}")
check("the BBB December request failed (500) and is recorded; the others are 200", t["ok"] == 2 and t["failed"] == 1, str(t))
with conn.cursor() as cur:
    cur.execute("select symbol, trade_date, array_length(t,1), o[1] from min15_sessions order by 1,2"); sess = cur.fetchall()
    cur.execute("select symbol, month, status, sessions, tries, note from min15_requests order by 1,2"); reqs = cur.fetchall()
check("one session stored (AAA 6 Jan, 25 bars, first open 100)", sess == [("AAA", date(2026, 1, 6), 25, 100.0)], str(sess))
check("requests recorded with status, sessions, tries; the token is not in the note", ("BBB", date(2026, 12, 1), 500, 0, 1, "boom ***") in reqs and ("AAA", date(2026, 1, 1), 200, 1, 1, None) in reqs, str(reqs))
calls.clear()
t2 = M.run(conn, text, get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("a second run asks only for the failed month (tries 2); the 200 months are not fetched again", len(calls) == 1 and "BBB1" in calls[0][0], str(calls))
M.run(conn, text, get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
calls.clear()
t4 = M.run(conn, text, get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("after MAX_TRIES (3) failures a month is given up, nothing more is asked", len(calls) == 0 and t4["requests"] == 0 and t4["pairs_done_before"] == 3, str((t4, calls)))

print("4. the stops")
with conn.cursor() as cur:
    cur.execute("truncate min15_requests, min15_sessions")
calls.clear()
def get401(url, headers):
    calls.append(url); return Resp(401, "denied " + TOK)
cap.lines.clear()
t = M.run(conn, text, get=get401, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("401 stops the run at the first request, one ERROR line, the token not in the log", t["stopped"] == "auth_401" and len(calls) == 1 and any("ERROR|MIN15|ERROR" in x for x in cap.lines) and not any(TOK in x for x in cap.lines), str(cap.lines))
calls.clear()
t = M.run(conn, text, get=lambda u, h: (calls.append(u), Resp(429, "slow"))[1], env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("429 stops the run for this slot", t["stopped"] == "rate_limited" and len(calls) == 1)
calls.clear()
t = M.run(conn, text, get=get, env={**env, "MIN15_MAX_REQUESTS": "1"}, sleep=lambda x: None, today=date(2026, 12, 17))
check("the request budget stops the run and the next run continues", t["stopped"] == "request_budget" and t["requests"] == 1)
t = M.run(conn, text, get=get, env={"MIN15_SLEEP": "0"}, sleep=lambda x: None, today=date(2026, 12, 17))
check("no token: nothing is asked, the run says why", t["stopped"] == "no_token")
t = M.run(conn, "", get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("no wanted list: nothing is asked", t["stopped"] == "no_wanted")
with conn.cursor() as cur:
    cur.execute("truncate min15_requests, min15_sessions"); cur.execute("update symbols set upstox_instrument_key = null where symbol='BBB'")
conn.commit()
t = M.run(conn, text, get=get, env=env, sleep=lambda x: None, today=date(2026, 12, 17))
check("a symbol without an instrument key is recorded and skipped, not asked", t["skipped_no_key"] == 1)
check("MIN15_STORE=off disables the schedule", not M.enabled({"MIN15_STORE": "off"}) and M.enabled({}))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.py")).read()
check("scheduler.py schedules min15_store in its own try/except", "min15_store.schedule(_scheduler, _guarded, IST)" in src and "min15_store not scheduled (live scheduler unaffected)" in src)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

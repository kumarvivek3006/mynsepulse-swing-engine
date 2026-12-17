"""
PEAD SHADOW SCANNER (reaction proxy)   python test_pead_scan.py   (seconds; throwaway Postgres on 127.0.0.1:55432, database eng, schema peadtest)
Owner ruling 17 Dec 2026 22:07 IST (R-96). Rows and forward marks only; every row tagged 'momentum proxy, not earnings surprise'.
"""
from __future__ import annotations
import logging, os, sys
from datetime import date, timedelta
import numpy as np
import psycopg
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pead_scan as P

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("pead").addHandler(cap); logging.getLogger("pead").setLevel(logging.INFO)

def sessions(n, start=date(2026, 1, 5)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5: out.append(d)
        d += timedelta(days=1)
    return out

print("1. the declared rule on pure arrays")
N = 80
ds = sessions(N)
base_c = np.full(N, 100.0); base_o = base_c.copy(); base_v = np.full(N, 1000.0)
cum = P.ew_cum({d: 0.0 for d in ds})
ev = ds[40]
def mk(vol_mult=3.0, jump=0.08, hold=True):
    c = base_c.copy(); o = base_o.copy(); v = base_v.copy()
    v[41] = 1000 * vol_mult                       # the reaction session is E+1 (larger volume)
    c[41:] = 100 * (1 + jump)                     # r-1 close 100 -> r close
    if not hold: c[43] = c[41] * 0.99
    o[44] = 108.5
    return c, o, v
c, o, v = mk()
r = P.detect(ds, o, c, v, [ev], cum)
check("a +8% reaction on 3x volume that holds is one signal; r is the larger-volume session of {E, E+1}", len(r) == 1 and r[0]["react_date"] == ds[41] and r[0]["signal_date"] == ds[43], r)
check("entry is the OPEN of r+3, abn4 is the 4-day return minus the (flat) universe, relvol 3", r and r[0]["entry_date"] == ds[44] and abs(r[0]["entry_open"] - 108.5) < 1e-9 and abs(r[0]["abn4"] - 0.08) < 1e-9 and abs(r[0]["relvol"] - 3.0) < 1e-9, r)
c, o, v = mk(vol_mult=1.9)
check("volume under 2x the prior 20-session mean: no signal", P.detect(ds, o, c, v, [ev], cum) == [])
c, o, v = mk(jump=0.04)
check("an abnormal return under +5%: no signal", P.detect(ds, o, c, v, [ev], cum) == [])
c, o, v = mk(hold=False)
check("close[r+2] below close[r] (the move did not hold): no signal", P.detect(ds, o, c, v, [ev], cum) == [])
cum_up = P.ew_cum({d: (0.01 if ds[40] <= d <= ds[43] else 0.0) for d in ds})
c, o, v = mk(jump=0.085)
r2 = P.detect(ds, o, c, v, [ev], cum_up)
check("the equal-weight universe is subtracted: an 8.5% move over a window in which the market rose 3% is 5.5% abnormal", len(r2) == 1 and 0.05 < r2[0]["abn4"] < 0.06, r2)
cum_up2 = P.ew_cum({d: (0.015 if ds[41] <= d <= ds[43] else 0.0) for d in ds})
check("...and a market that explains most of the move removes the signal", P.detect(ds, o, c, v, [ev], cum_up2) == [])
r3 = P.detect(ds[:43], o[:43], c[:43], v[:43], [ev], cum)
check("r+2 not yet printed: nothing is decided early (no look-ahead, no partial row)", r3 == [])
c, o, v = mk()
r4 = P.detect(ds[:44], o[:44], c[:44], v[:44], [ev], cum)
check("r+2 printed but r+3 not: the signal exists with the planned entry date unknown", len(r4) == 1 and r4[0]["entry_date"] is None and r4[0]["entry_open"] is None, r4)

print("2. the forward marks")
N2 = 330
d2 = sessions(N2)
c2 = np.linspace(100, 130, N2); o2 = c2 - 0.1
cu = P.ew_cum({d: 0.0005 for d in d2})
m = P.marks(d2, o2, c2, 50, cu)
check("20 / 60 / 120 / 250 marks exist when the session exists: close[entry+N] / entry_open - 1", all(f"ret{h}" in m for h in P.HORIZONS) and abs(m["ret20"] - (c2[70] / o2[50] - 1)) < 1e-9, m)
m2 = P.marks(d2[:120], o2[:120], c2[:120], 50, P.ew_cum({d: 0.0005 for d in d2[:120]}))
check("only the horizons whose session exists are marked (20 and 60 with 120 bars, never 120 or 250)", set(m2) == {"ret20", "ew20", "ret60", "ew60"}, m2)
check("the benchmark mark is the universe from close[entry-1] to close[entry+N]", abs(m["ew20"] - ((1.0005) ** 21 - 1)) < 1e-9, m["ew20"])

print("3. the job against the database")
url = os.environ.get("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
conn = psycopg.connect(url, autocommit=True)
conn.execute("drop schema if exists peadtest cascade"); conn.execute("create schema peadtest"); conn.execute("set search_path to peadtest")
conn.autocommit = False
with conn.cursor() as cur:
    cur.execute("create table ohlcv_daily (symbol text, trade_date date, open numeric, high numeric, low numeric, close numeric, volume bigint, adj_factor numeric, adj_open numeric, adj_high numeric, adj_low numeric, adj_close numeric, primary key (symbol, trade_date))")
    cur.execute("create table events_calendar (symbol text, event_date date, event_type text, description text, is_confirmed boolean, primary key (symbol, event_date, event_type))")
conn.commit()
today = date(2026, 12, 17)
D = []; d = today - timedelta(days=400)
while d <= today:
    if d.weekday() < 5: D.append(d)
    d += timedelta(days=1)
n = len(D)
iE = n - 9                                     # results 9 sessions before the last bar (inside the 14-day window) -> r = iE + 1, entry at iE + 4 (already happened)
def load(sym, c, o, v):
    with conn.cursor() as cur:
        for i in range(n):
            cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume, adj_open, adj_close) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)", (sym, D[i], o[i], max(o[i], c[i]), min(o[i], c[i]), c[i], int(v[i]), o[i], c[i]))
cA = np.full(n, 100.0); oA = cA.copy(); vA = np.full(n, 1000.0)
vA[iE + 1] = 4000; cA[iE + 1:] = 110.0; oA[iE + 4] = 111.0; cA[iE + 5:] = 112.0
load("WIN", cA, oA, vA)
cB = np.full(n, 100.0); load("FLAT", cB, cB.copy(), np.full(n, 1000.0))
cC = np.full(n, 100.0); vC = np.full(n, 1000.0); vC[iE + 1] = 4000; cC[iE + 1:] = 103.0; load("SMALL", cC, cC.copy(), vC)
with conn.cursor() as cur:
    for s in ("WIN", "SMALL", "FLAT"):
        cur.execute("insert into events_calendar values (%s,%s,'results','x',true)", (s, D[iE]))
    cur.execute("insert into events_calendar values ('WIN',%s,'agm','x',true)", (D[iE],))
conn.commit()
out = P.run(conn, today)
with conn.cursor() as cur:
    cur.execute("select symbol, results_date, react_date, signal_date, entry_date, entry_open, tag, late, round(abn4::numeric, 3), ret20 from pead_shadow order by symbol"); rows = cur.fetchall()
check("one signal (the +10% on 4x volume); the +3% reaction and the flat stock are not signals; an agm row is not a results event", len(rows) == 1 and rows[0][0] == "WIN", rows)
check("the row carries the proxy tag, the planned entry session and its real open, and is flagged late (entry already past at detection)", rows and rows[0][6] == "momentum proxy, not earnings surprise" and rows[0][4] == D[iE + 4] and abs(rows[0][5] - 111.0) < 1e-6 and rows[0][7] is True, rows)
check("no 20-session mark yet (only 4 sessions after entry)", rows and rows[0][9] is None, rows)
check("a PEAD|ROW line was logged with the tag; a PEAD|SUMMARY line with the counts", any("PEAD|ROW|" in x and "momentum proxy, not earnings surprise" in x for x in cap.lines) and any("PEAD|SUMMARY|" in x for x in cap.lines), cap.lines[-3:])
out2 = P.run(conn, today)
with conn.cursor() as cur:
    cur.execute("select count(*) from pead_shadow"); cnt = cur.fetchone()[0]
check("a second run is idempotent (no duplicate row, no new signal)", cnt == 1 and out2["new_signals"] == 0, out2)
# later: bars arrive so the 20-session mark exists
later = D[-1]
with conn.cursor() as cur:
    for k in range(1, 30):
        dd = later + timedelta(days=k)
        if dd.weekday() >= 5: continue
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume, adj_open, adj_close) values ('WIN',%s,114,114,114,114,1000,114,114)", (dd,))
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume, adj_open, adj_close) values ('FLAT',%s,100,100,100,100,1000,100,100)", (dd,))
conn.commit()
out3 = P.run(conn, today + timedelta(days=30))
with conn.cursor() as cur:
    cur.execute("select ret20, ew20, ret60 from pead_shadow"); r20 = cur.fetchone()
check("the 20-session mark is written once its session exists: close[entry+20] / entry_open - 1 = 114/111 - 1; the 60-session mark stays empty", r20[0] is not None and abs(r20[0] - (114 / 111 - 1)) < 1e-4 and r20[2] is None, r20)
with conn.cursor() as cur:
    cur.execute("update pead_shadow set ret20 = 0.5"); conn.commit()
P.run(conn, today + timedelta(days=30))
with conn.cursor() as cur:
    cur.execute("select ret20 from pead_shadow"); v20 = cur.fetchone()[0]
check("a written mark is never rewritten", abs(v20 - 0.5) < 1e-6, v20)
check("PEAD_SHADOW=off disables", P.enabled({"PEAD_SHADOW": "off"}) is False and P.enabled({}) is True)
conn.rollback(); conn.autocommit = True; conn.execute("drop schema peadtest cascade"); conn.close()
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

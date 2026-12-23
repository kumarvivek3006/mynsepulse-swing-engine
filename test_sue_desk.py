"""
SUE DESK (R-149)   python test_sue_desk.py   (throwaway Postgres: env SUE_TEST_DSN, default host=/tmp/pg port=5544 dbname=suetest user=postgres; schema suedesk)
Pure rule checks, then one end-to-end run on a synthetic database: D10 only, universe floor, marks written once, portfolio caps, default off.
"""
from __future__ import annotations
import os, sys
from datetime import date, timedelta
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sue_desk as S

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))

def sessions(n, start=date(2025, 1, 6)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5: out.append(d)
        d += timedelta(days=1)
    return out

print("1. switch")
check("default off", S.mode({}) == "off" and S.mode({"SUE_DESK": "shadow"}) == "shadow" and S.mode({"SUE_DESK": "on"}) == "off")

print("2. point-in-time decile")
d0 = date(2025, 6, 1)
ref = [(("R", i), d0 - timedelta(days=1 + i % 100), float(i)) for i in range(500)]
dd = S.pit_deciles(ref + [(("T", 1), d0, 1e9), (("T", 2), d0, -1.0), (("T", 3), d0, 250.0)])
check("top value -> D10, bottom -> D1, middle -> D6", dd[("T", 1)][1] == 10 and dd[("T", 2)][1] == 1 and dd[("T", 3)][1] == 6, str([dd[("T", k)] for k in (1, 2, 3)]))
check("refs = filings in the 120 days before, same day excluded", dd[("T", 1)][2] == 500)
check("fewer than 400 references -> unscored", S.pit_deciles(ref[:399] + [(("T", 9), d0, 5.0)]).get(("T", 9)) is None)

print("3. exits")
o = np.array([100.0] * 80); c = np.array([100.0] * 80)
check("no stop: open of e + 60", S.exit_with_stop(o, c, 5, 60, None) == (0.0, False, 65))
c2 = c.copy(); c2[10] = 91.0; o2 = o.copy(); o2[11] = 90.0
x = S.exit_with_stop(o2, c2, 5, 60, 92.0)
check("close under the stop: exit at the next open", abs(x[0] + 0.1) < 1e-9 and x[1:] == (True, 11), str(x))
check("exit session not there yet -> None", S.exit_with_stop(o[:50], c[:50], 5, 60, None) is None)

print("4. portfolio caps")
d1 = date(2025, 7, 1)
rows = [{"entry_date": d1, "sue": float(i), "sector": f"s{i % 10}", "exit_date60": None, "skip_reason": None} for i in range(21)]
S.portfolio(rows)
check("21 the same day: 20 taken, lowest SUE skipped", sum(r["taken"] for r in rows) == 20 and rows[0]["skip_reason"] == "max_open_20")
rows = [{"entry_date": d1, "sue": float(i), "sector": "bank", "exit_date60": None, "skip_reason": None} for i in range(5)]
S.portfolio(rows)
check("5 in one sector: 4 taken", sum(r["taken"] for r in rows) == 4 and rows[0]["skip_reason"] == "max_sector_4")
rows = [{"entry_date": d1, "sue": 1.0, "sector": "bank", "exit_date60": d1 + timedelta(days=3), "skip_reason": None} for _ in range(4)] + [{"entry_date": d1 + timedelta(days=5), "sue": 1.0, "sector": "bank", "exit_date60": None, "skip_reason": None}]
S.portfolio(rows)
check("a closed position frees its slot", rows[-1]["taken"] is True)
rows = [{"entry_date": d1, "sue": 1.0, "sector": "x", "exit_date60": None, "skip_reason": "illiquid"}]
S.portfolio(rows)
check("an illiquid row does not compete", rows[0].get("taken") is None)

print("5. end to end on a synthetic database")
import psycopg
dsn = os.environ.get("SUE_TEST_DSN", "host=/tmp/pg port=5544 dbname=suetest user=postgres")
conn = psycopg.connect(dsn)
with conn.cursor() as cur:
    cur.execute("drop schema if exists suedesk cascade; create schema suedesk; set search_path to suedesk")
    cur.execute("create table ohlcv_daily (symbol text, trade_date date, open real, high real, low real, close real, volume real, adj_factor real, adj_open real, adj_high real, adj_low real, adj_close real)")
    cur.execute("create table symbols (symbol text primary key, sector text, industry text)")
    cur.execute("create table sue_quarterly (symbol text, quarter_end date, filing_date date, sue real, sue_flag text)")
    days = sessions(400)
    rng = np.random.default_rng(1)
    syms = [f"S{i:02d}" for i in range(30)] + ["THIN"]
    for s in syms:
        cur.execute("insert into symbols values (%s, %s, null)", (s, "bank" if s in ("S00", "S01", "S02", "S03", "S04", "S05") else f"sec{int(s[1:]) % 7}" if s != "THIN" else "x"))
        px = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, len(days)))
        vol = 1e3 if s == "THIN" else 5e6
        for d, p in zip(days, px):
            cur.execute("insert into ohlcv_daily values (%s,%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s)", (s, d, p, p * 1.01, p * 0.99, p, vol, p, p * 1.01, p * 0.99, p))
    fd_sig = days[200]
    for i in range(450):                                                               # references in the 120 days before
        cur.execute("insert into sue_quarterly values (%s,%s,%s,%s,'ok')", (f"R{i}", date(2025, 3, 31), fd_sig - timedelta(days=1 + i % 110), float(rng.normal())))
    for k, s in enumerate(syms):
        cur.execute("insert into sue_quarterly values (%s,%s,%s,%s,'ok')", (s, date(2025, 6, 30), fd_sig, 50.0 + k if k % 2 == 0 or s == "THIN" else -5.0))
    cur.execute("insert into sue_quarterly values ('S01', '2025-09-30', %s, 99, 'history_short')", (fd_sig,))
conn.commit()
with conn.cursor() as cur: cur.execute("set search_path to suedesk")
out = S.run(conn, today=days[-1])
with conn.cursor() as cur:
    cur.execute("select symbol, decile, mode, taken, skip_reason, ret60, ret60_s8, entry_date, exit_date60, mfe60, mae60, mae_path, r60, exit_reason_s8 from sue_desk_shadow order by symbol")
    rs = cur.fetchall()
names = {r[0] for r in rs}
check("only D10 filings stored (even-numbered symbols and THIN)", names == {s for k, s in enumerate(syms) if k % 2 == 0 or s == "THIN"}, str(sorted(names)))
check("all rows decile 10, mode backfill", all(r[1] == 10 and r[2] == "backfill" for r in rs))
check("THIN is illiquid and not taken", any(r[0] == "THIN" and r[4] == "illiquid" and r[3] is None for r in rs))
check("entry = first session after the filing date", all(r[7] == days[201] for r in rs))
check("bank sector capped at 4 (S00, S02, S04 = 3 here: all taken)", sum(1 for r in rs if r[0] in ("S00", "S02", "S04") and r[3]) == 3)
check("marks present (60-session no-stop and -8% stop)", all(r[5] is not None and r[6] is not None for r in rs if r[0] != "THIN"))
import json as _j
check("primary is the 60-session time exit with no stop (exit = entry + 60 sessions)", all(r[8] == days[261] for r in rs if r[0] != "THIN"), str([r[8] for r in rs][:2]))
check("MFE >= 0 >= MAE, 12-point MAE path, R on the 8 % unit", all(r[9] >= 0 >= r[10] and len(_j.loads(r[11])) == 12 and abs(r[12] - r[5] / 0.08) < 1e-4 for r in rs if r[0] != "THIN"))
check("stop variant carries its exit reason", all(r[13] in ("stop", "time") for r in rs if r[0] != "THIN"))
check("summary counts", out["written"] == len(rs) and out["first_run"] is True, str(out))
with conn.cursor() as cur:
    cur.execute("update sue_desk_shadow set ret60 = 0.123 where symbol = 'S00'")
conn.commit()
out2 = S.run(conn, today=days[-1])
with conn.cursor() as cur:
    cur.execute("select count(*), max(ret60) filter (where symbol = 'S00') from sue_desk_shadow")
    n2, r00 = cur.fetchone()
check("second run: no duplicates, no new rows", n2 == len(rs) and out2["written"] == 0, str(out2))
check("a written mark is never rewritten", abs(r00 - 0.123) < 1e-6)
with conn.cursor() as cur: cur.execute("drop schema suedesk cascade")
conn.commit(); conn.close()

print(f"\n{PASS} passed, {FAIL} failed"); sys.exit(1 if FAIL else 0)

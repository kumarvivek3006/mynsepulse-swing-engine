"""test_bulk_block.py — R-119 item 9c: the bulk / block deal collector (BULK_BLOCK, default off). Uses the scratch Postgres when DATABASE_URL answers. python3 test_bulk_block.py"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("BULK_BLOCK", None)
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
import bulk_block as BB

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


CSV = '''Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks
"18-DEC-2026","ABC","ABC LTD","XYZ FUND","BUY","1,250,000","245.50","-"
"18-Dec-2026","ABC","ABC LTD","XYZ FUND","SELL","50000","246.00","-"
"18-Dec-2026","","NO SYMBOL","P","BUY","10","5","-"
"bad date","DEF","DEF LTD","Q","BUY","10","5","-"
"18-Dec-2026","GHI","GHI LTD","R","HOLD","10","5","-"
"18-Dec-2026","JKL","JKL LTD","S","Buy","0","5","-"
'''
d = BB.parse_deals(CSV, "bulk")
check("good rows parsed (both date spellings, thousands separators); rows with no symbol, a bad date, an unknown side or zero quantity are dropped", len(d) == 2 and d[0][1:] == ("ABC", "bulk", "XYZ FUND", "BUY", 1250000, 245.5, "-") and d[1][4] == "SELL", str(d))
try:
    BB.parse_deals("Foo,Bar\n1,2\n", "bulk")
    check("an unexpected header raises (fail loudly)", False)
except ValueError:
    check("an unexpected header raises (fail loudly)", True)
check("an empty file is an empty list", BB.parse_deals("", "block") == [])
check("off: run_job does nothing; nothing is scheduled", BB.run_job() == {"skipped": "BULK_BLOCK=off"})
try:
    import psycopg
    conn = psycopg.connect(os.environ["DATABASE_URL"])
    BB.ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("delete from bulk_block_deals")
    conn.commit()
    n1 = BB.store(conn, d)
    n2 = BB.store(conn, d)
    check("store: new rows inserted, a re-read of the same file adds nothing", n1 == 2 and n2 == 0, f"{n1}/{n2}")
    conn.close()
except Exception as exc:                                                              # noqa: BLE001
    print(f"  skip  scratch Postgres not reachable: {type(exc).__name__}")
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

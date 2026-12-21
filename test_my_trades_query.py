"""R-116: /my-trades last-close lookup must stay a per-symbol index probe (no whole-table DISTINCT ON). Static check plus an equivalence check on a scratch database when MYTRADES_TEST_DSN is set."""
import os, re, sys
src = open(os.path.join(os.path.dirname(__file__), "server.py")).read()
i = src.index('def my_trades'); body = src[i:i + 3500]
ok = 0; bad = 0
def check(name, cond):
    global ok, bad
    print(("PASS " if cond else "FAIL ") + name); ok += cond; bad += (not cond)
check("no whole-table distinct on in /my-trades", "distinct on (symbol)" not in body.lower())
check("last close via lateral limit 1", "left join lateral" in body.lower() and "limit 1" in body.lower())
check("still selects last_close", "l.adj_close as last_close" in body)
dsn = os.environ.get("MYTRADES_TEST_DSN")
if dsn:
    import psycopg
    with psycopg.connect(dsn, autocommit=True) as c, c.cursor() as cur:
        cur.execute("create temp table od(symbol text, trade_date date, adj_close numeric, primary key(symbol, trade_date))")
        cur.execute("insert into od select 'S'||(g%5), date '2026-01-01'+(g/5), g from generate_series(0,99) g")
        cur.execute("with latest as (select distinct on (symbol) symbol, adj_close from od order by symbol, trade_date desc) select l.symbol, l.adj_close from latest l order by 1")
        old = cur.fetchall()
        cur.execute("select s.symbol, l.adj_close from (select distinct symbol from od) s left join lateral (select d.adj_close from od d where d.symbol=s.symbol order by d.trade_date desc limit 1) l on true order by 1")
        check("lateral equals distinct-on result", cur.fetchall() == old and len(old) == 5)
print(f"{ok} passed, {bad} failed"); sys.exit(1 if bad else 0)

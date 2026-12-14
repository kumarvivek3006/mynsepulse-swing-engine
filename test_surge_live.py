"""
Tests for the Surge live quote helper (surge_live.py), 6 Dec. Synthetic only.   python test_surge_live.py
"""
from __future__ import annotations

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_live as SL

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


rep = {"as_of": "2026-12-04", "horizons": {"near": {"ready": [{"symbol": "AAA"}, {"symbol": "BBB"}], "watchlist": [{"symbol": "CCC"}, {"symbol": "AAA"}]},
                                            "medium": {"ready": [{"symbol": "BBB"}], "watchlist": [{"symbol": "DDD"}]}, "long": {"ready": [], "watchlist": []}}}
check("report symbols are distinct, ready first", SL.report_symbols(rep) == ["AAA", "BBB", "CCC", "DDD"], str(SL.report_symbols(rep)))
check("no report: no symbols", SL.report_symbols(None) == [] and SL.report_symbols({}) == [])
check("symbol cap", len(SL.report_symbols({"horizons": {"near": {"ready": [{"symbol": f"S{i}"} for i in range(400)], "watchlist": []}}})) == SL.MAX_SYMBOLS)

quotes = {"NSE_EQ:AAA": {"instrument_token": "K1", "last_price": 101.5, "ohlc": {"close": 100.0}}, "NSE_EQ:BBB": {"symbol": "BBB", "last_price": 50.0, "close_price": 51.0}, "NSE_EQ:ZZZ": {"last_price": 9}}
out, un = SL.parse_quotes([("AAA", "K1"), ("BBB", "K2"), ("CCC", "K3")], quotes)
check("matched by instrument token, then by symbol; the unmatched one is named", [q["symbol"] for q in out] == ["AAA", "BBB"] and un == ["CCC"], str((out, un)))
check("day change from the previous close, rounded", out[0]["change_pct"] == 1.5 and out[1]["change_pct"] == -1.96 and out[0]["ltp"] == 101.5, str(out))
check("no previous close: change is null, not zero", SL.parse_quotes([("X", "K")], {"a": {"instrument_token": "K", "last_price": 10}})[0][0]["change_pct"] is None)

mon_open = datetime.fromisoformat("2026-12-07T10:00:00+05:30")
sun = datetime.fromisoformat("2026-12-06T10:00:00+05:30")
late = datetime.fromisoformat("2026-12-07T16:00:00+05:30")
check("market hours are Mon-Fri 09:15-15:45 IST", SL.market_open(mon_open) and not SL.market_open(sun) and not SL.market_open(late))

calls = []
def fetch(keys):
    calls.append(list(keys))
    return quotes
rows = [("AAA", "K1"), ("BBB", "K2")]
p1 = SL.build(rep, rows, fetch, now=mon_open)
check("live while the market is open and quotes came back", p1["is_live"] is True and p1["matched"] == 2 and p1["requested"] == 4 and p1["error"] is None)
check("symbols without an instrument key are reported unmatched", set(p1["unmatched"]) == {"CCC", "DDD"}, str(p1["unmatched"]))
p2 = SL.build(rep, rows, fetch, now=mon_open)
check("the second call inside 20 s is served from the cache: one broker call", len(calls) == 1 and p2["cached"] is True)
p3 = SL.build(rep, rows, fetch, now=sun, use_cache=False)
check("outside market hours it still returns last prices but is_live is false", p3["is_live"] is False and p3["matched"] == 2 and p3["market_open"] is False)
def boom(keys):
    raise RuntimeError("upstox down")
p4 = SL.build({**rep, "as_of": "2026-12-05"}, rows, boom, now=mon_open)
check("a failed fetch never raises: error reported, nothing live, no quotes", p4["error"] == "upstox down" and p4["is_live"] is False and p4["quotes"] == [])
p5 = SL.build({**rep, "as_of": "2026-12-05"}, rows, fetch, now=mon_open)
check("a failed fetch is not cached", p5["error"] is None and p5["matched"] == 2)
check("empty report: empty answer, no broker call", (lambda n0: (SL.build(None, [], fetch, now=mon_open, use_cache=False)["quotes"] == [] and len(calls) == n0))(len(calls)))

# ------------------------------------------------------------------------------------------------ open trades are priced (15 Dec): extra symbols first, never dropped by the cap
check("extra symbols (open trades) come first and are distinct", SL.report_symbols(rep, ["ZZZ", "AAA"]) == ["ZZZ", "AAA", "BBB", "CCC", "DDD"], str(SL.report_symbols(rep, ["ZZZ", "AAA"])))
many = {"horizons": {"near": {"ready": [{"symbol": f"S{i}"} for i in range(400)], "watchlist": []}}}
check("the cap never drops an open trade's symbol", SL.report_symbols(many, ["HELD"])[0] == "HELD" and len(SL.report_symbols(many, ["HELD"])) == SL.MAX_SYMBOLS)
check("no report but an open trade: the trade's symbol is still asked for", SL.report_symbols(None, ["SONACOMS"]) == ["SONACOMS"])
check("no extras: unchanged", SL.report_symbols(rep) == ["AAA", "BBB", "CCC", "DDD"])
calls2 = []
def fetch2(keys):
    calls2.append(list(keys))
    return {"NSE_EQ:HELD": {"instrument_token": "KH", "last_price": 978.0, "ohlc": {"close": 982.6}}}
ph = SL.build({"as_of": "2026-12-14", "horizons": {}}, [("HELD", "KH")], fetch2, now=mon_open, use_cache=False, extra_symbols=["HELD"])
check("an open trade absent from the report still gets a live quote", ph["matched"] == 1 and ph["quotes"][0]["symbol"] == "HELD" and ph["quotes"][0]["ltp"] == 978.0 and ph["requested"] == 1, str(ph))

import surge_trades as TR
class _Cur:
    def __init__(self, rows, boom=False): self.rows, self.boom, self.sql = rows, boom, None
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params=None):
        if self.boom and "distinct symbol" in sql: raise RuntimeError("db down")
        self.sql = sql
    def fetchall(self): return self.rows
class _Conn:
    def __init__(self, rows, boom=False): self.rows, self.boom, self.rolled = rows, boom, False
    def cursor(self): return _Cur(self.rows, self.boom)
    def commit(self): pass
    def rollback(self): self.rolled = True
_old = os.environ.get("SURGE_V3_TRADES")
os.environ.pop("SURGE_V3_TRADES", None)
TR._ensured.add(TR.T)
check("trades switch off: no open symbols, no query", TR.open_symbols(_Conn([("X",)])) == [])
os.environ["SURGE_V3_TRADES"] = "shadow"
check("shadow: the distinct symbols of ACTIVE trades", TR.open_symbols(_Conn([("SONACOMS",), ("TITAN",)])) == ["SONACOMS", "TITAN"])
bc = _Conn([], boom=True)
check("a database error returns [] and rolls back, never raises", TR.open_symbols(bc) == [] and bc.rolled is True)
if _old is None: os.environ.pop("SURGE_V3_TRADES", None)
else: os.environ["SURGE_V3_TRADES"] = _old

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

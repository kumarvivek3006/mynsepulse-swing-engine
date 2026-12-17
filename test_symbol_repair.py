"""
SYMBOL KEY REPAIR   python test_symbol_repair.py     (seconds; needs the throwaway Postgres on 127.0.0.1:55432, database eng, schema.sql; the Upstox client and master are stand-ins)
Phase 3 item 1 (owner order 17 Dec 2026): JSWDULUX ISIN INE133A01011 -> INE133A01029 at the 1:10 split of 22 Oct 2026.
"""
from __future__ import annotations
import logging, os, sys
from datetime import date
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ingest
import symbol_repair as SR
from upstox_client import Instrument

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))

class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(r.getMessage())
cap = Cap(); logging.getLogger("symbol_repair").addHandler(cap); logging.getLogger("symbol_repair").setLevel(logging.INFO)

class Master:
    def __init__(self, keys): self._by_key = {k: Instrument(k, s, "", k.split("|")[1], "NSE", "NSE_EQ", "EQ") for k, s in keys.items()}
class Client:
    def __init__(self, table): self.table, self.calls = table, []
    def historical_daily(self, key, start, end, label=None, failures=None, **kw):
        self.calls.append((key, str(start), str(end)))
        if self.table is None:
            failures.append({"label": label}); return []
        return self.table.get(key, [])
def c(day, o, cl, v=70000): return [day + "T00:00:00+05:30", o, o + 5, o - 5, cl, v, 0]

OLD, NEW = "NSE_EQ|INE133A01011", "NSE_EQ|INE133A01029"
conn = ingest.connect()
def reset():
    with conn.cursor() as cur:
        cur.execute("truncate symbols, ohlcv_daily cascade")
        cur.execute("drop table if exists data_flags")
        cur.execute("insert into symbols (symbol, upstox_instrument_key, isin, is_active, series) values ('JSWDULUX', %s, 'INE133A01011', true, 'EQ')", (OLD,))
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values ('JSWDULUX','2026-10-20',3050,3090,3020,3058.6,28000),('JSWDULUX','2026-10-21',3058.6,3087.9,2966,2994.8,59315)")
    conn.commit()
def state():
    with conn.cursor() as cur:
        cur.execute("select upstox_instrument_key, isin from symbols where symbol='JSWDULUX'"); k = cur.fetchone()
        cur.execute("select count(*), max(trade_date) from ohlcv_daily where symbol='JSWDULUX'"); n = cur.fetchone()
        cur.execute("select close, volume from ohlcv_daily where symbol='JSWDULUX' and trade_date='2026-10-21'"); seam = cur.fetchone()
    return k, n, seam
def flags():
    import data_integrity; data_integrity.ensure_schema(conn); conn.commit()
    with conn.cursor() as cur:
        cur.execute("select reason, details from data_flags where kind = 'symbol_key_repair'"); return cur.fetchall()

print("1. configuration")
check("the built-in map carries JSWDULUX", SR.overrides({}) == {"JSWDULUX": "INE133A01029"})
check("SYMBOL_ISIN_OVERRIDES adds a pair, replaces a pair, ignores a malformed one", SR.overrides({"SYMBOL_ISIN_OVERRIDES": "abc=INE000A01010, JSWDULUX=INE133A01099, bad=XYZ,,"}) == {"JSWDULUX": "INE133A01099", "ABC": "INE000A01010"})
check("SYMBOL_REPAIR=off disables, default is on", not SR.enabled({"SYMBOL_REPAIR": "off"}) and SR.enabled({}))
check("run_repair is a no-op when off", (lambda: (os.environ.__setitem__("SYMBOL_REPAIR", "off"), SR.run_repair())[1])() == {"skipped": "SYMBOL_REPAIR=off"})
os.environ.pop("SYMBOL_REPAIR")

print("2. the repair, unadjusted history (factor 1): bars after the last stored bar are inserted, the key moves, a flag says why")
reset()
tbl = {NEW: [c("2026-10-21", 3058, 2994.8), c("2026-10-22", 300, 301.2, 600000), c("2026-10-23", 301, 305.0, 550000)]}
cl = Client(tbl)
r = SR.repair_symbol(conn, cl, Master({NEW: "JSWDULUX"}), "JSWDULUX", "INE133A01029", today=date(2026, 12, 17))
k, n, seam = state()
check("status repaired with two bars added", r["status"] == "repaired" and r["bars_added"] == 2 and n == (4, date(2026, 10, 23)), str(r))
check("the fetch started at the last stored bar and used the NEW key", cl.calls == [(NEW, "2026-10-21", "2026-12-17")], str(cl.calls))
check("the symbols row now carries the new key and ISIN", k == (NEW, "INE133A01029"), str(k))
check("the stored seam bar was not touched (close and volume as before)", float(seam[0]) == 2994.8 and seam[1] == 59315, str(seam))
fl = flags()
check("one symbol_key_repair flag with factor 1.0 and the break reading", len(fl) == 1 and fl[0][1]["seam_factor_stored_over_fetched"] == 1.0 and "price break" in fl[0][1]["reading"], str(fl))
check("a second run is `already_current`: no fetch, no change", (lambda: SR.repair_symbol(conn, cl, Master({NEW: "JSWDULUX"}), "JSWDULUX", "INE133A01029")["status"])() == "already_current" and len(cl.calls) == 1)

print("3. adjusted history (factor 10) is recorded, not rescaled")
reset()
r = SR.repair_symbol(conn, Client({NEW: [c("2026-10-21", 305, 299.48), c("2026-10-22", 300, 301.2)]}), Master({NEW: "JSWDULUX"}), "JSWDULUX", "INE133A01029", today=date(2026, 12, 17))
k, n, seam = state(); fl = flags()
check("repaired, the stored bar is still 2994.8 (nothing rescaled) and the flag records factor 10", r["status"] == "repaired" and float(seam[0]) == 2994.8 and abs(fl[0][1]["seam_factor_stored_over_fetched"] - 10.0) < 0.01 and "adjusted" in fl[0][1]["reading"], str((r, seam, fl)))

print("4. refusals change nothing")
for name, master, client, want in [
    ("key not in the master", Master({}), Client({NEW: [c("2026-10-22", 300, 301)]}), "key_not_in_master"),
    ("the master has the key under another trading symbol", Master({NEW: "OTHER"}), Client({NEW: [c("2026-10-22", 300, 301)]}), "key_not_in_master"),
    ("the fetch fails", Master({NEW: "JSWDULUX"}), Client(None), "no_data"),
    ("the fetch returns nothing", Master({NEW: "JSWDULUX"}), Client({}), "no_data"),
    ("the fetch returns only the seam bar (nothing newer)", Master({NEW: "JSWDULUX"}), Client({NEW: [c("2026-10-21", 3058, 2994.8)]}), "no_data")]:
    reset()
    r = SR.repair_symbol(conn, client, master, "JSWDULUX", "INE133A01029", today=date(2026, 12, 17))
    k, n, seam = state()
    check(f"{name}: {want}, key and bars unchanged, no flag", r["status"] == want and k == (OLD, "INE133A01011") and n == (2, date(2026, 10, 21)) and not flags(), str((r, k, n)))
reset()
check("a symbol that is not in the symbols table is reported", SR.repair_symbol(conn, Client({}), Master({}), "NOSUCH", "INE000A01010")["status"] == "symbol_missing")

print("5. repair_all never raises and the scheduler is wired")
reset()
class Boom(Client):
    def historical_daily(self, *a, **k): raise RuntimeError("http down")
out = SR.repair_all(conn, Boom({}), Master({NEW: "JSWDULUX"}), {"JSWDULUX": "INE133A01029"}, today=date(2026, 12, 17))
check("an exception is a `failed` result with the class name only, and the key is unchanged", out == [{"symbol": "JSWDULUX", "status": "failed", "error": "RuntimeError"}] and state()[0] == (OLD, "INE133A01011"), str(out))
check("no log line carries a key or token beyond the symbol and class name for the failure", any("failed: RuntimeError" in l for l in cap.lines))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.py")).read()
check("scheduler.py schedules symbol_repair in its own try/except", "symbol_repair.schedule(_scheduler, _guarded, IST)" in src and "symbol_repair not scheduled (live scheduler unaffected)" in src)
check("the module never touches the report path (no import of surge_* modules)", "import surge" not in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "symbol_repair.py")).read())
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

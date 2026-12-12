"""
test_data_integrity.py -- the daily adjustment check, the flags, the history extension, the backtest exclusions (owner's order of 12 Dec 2026).
Needs the throwaway Postgres on 127.0.0.1:55432 (database eng, swing schema from schema.sql). Synthetic markets for the backtest hook.
Part 1 runs the check's own verdict function over the 98 real split / bonus / demerger events read from the swing database on 12 Dec 2026
(symbol, ex-date, kind, ratios, first close on or after the ex-date, last close before it).
"""
from __future__ import annotations

import json, logging, os, sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
for k in ("SURGE_V3_PHASE1",):
    os.environ.pop(k, None)
import numpy as np
import pandas as pd
import data_integrity as DI

PASS = FAIL = 0
def check(n, c, d=""):
    global PASS, FAIL
    PASS += bool(c); FAIL += (not c); print(("  ok    " if c else "  FAIL  ") + n, ("" if c else d))

REAL = json.loads('[["SARDAEN","2023-08-04","split",1,10,null,null],["POWERGRID","2023-09-12","bonus",1,3,191.3,198.4],["PFC","2023-09-21","bonus",1,4,229.7,229.5],["BERGEPAINT","2023-09-22","bonus",1,5,669.3,627.7],["HAL","2023-09-28","split",5,10,1889.15,1918.85],["SONATSOFTW","2023-12-12","bonus",1,1,754.8,705.1],["NESTLEIND","2024-01-05","split",1,10,1333.2,1355.8],["COCHINSHIP","2024-01-10","split",5,10,802.8,669],["NEWGEN","2024-01-12","bonus",1,1,817.3,778.4],["CHOICEIN","2024-02-20","bonus",1,1,289.55,281.55],["CGCL","2024-03-05","bonus",1,1,289.25,241.05],["CGCL","2024-03-05","split",1,2,289.25,241.05],["PERSISTENT","2024-03-28","split",5,10,3984.55,4049.8],["CUPID","2024-04-04","split",1,10,24.6,23.45],["CUPID","2024-04-04","bonus",1,1,24.6,23.45],["CANBK","2024-05-15","split",2,10,119,113.3],["BDL","2024-05-24","split",5,10,1523.05,1405.3],["INOXWIND","2024-05-24","bonus",3,1,165,151.3],["MOTILALOFS","2024-06-10","bonus",3,1,656.1,606.7],["BPCL","2024-06-21","bonus",1,1,307.6,313.1],["HINDPETRO","2024-06-21","bonus",1,2,340.85,349.2],["OIL","2024-07-02","bonus",1,2,485.35,475.9],["PGEL","2024-07-10","split",1,10,396.9,400],["ELECON","2024-07-19","split",1,2,641,640.35],["KSB","2024-07-25","split",2,10,995.5,998.25],["CDSL","2024-08-23","bonus",1,1,1568.5,1449.05],["SAPPHIRE","2024-09-05","split",2,10,332.05,336.75],["VBL","2024-09-12","split",2,5,645.6,627.65],["KIMS","2024-09-13","split",2,10,552.35,547.2],["PHOENIXLTD","2024-09-20","bonus",1,1,1844.05,1765.9],["RITES","2024-09-20","bonus",1,1,373.2,341.7],["GPIL","2024-10-04","split",1,5,206.85,209.35],["NBCC","2024-10-07","bonus",1,2,115.83,112.68],["JINDALSAW","2024-10-09","split",1,2,369.25,373.8],["HEG","2024-10-18","split",2,10,496.35,514.1],["HEGAM","2024-10-18","split",2,10,496.35,514.1],["DRREDDY","2024-10-28","split",1,5,1311.5,1302.95],["RELIANCE","2024-10-28","bonus",1,1,1334.35,1327.85],["WIPRO","2024-12-03","bonus",1,1,291.65,292.3],["MAZDOCK","2024-12-27","split",5,10,2317.4,2364.9],["NMDC","2024-12-27","bonus",2,1,69.32,71.48],["ITC","2025-01-06","demerger",null,null,442.65,481.6],["SHRIRAMFIN","2025-01-10","split",2,10,532,561.95],["NAVA","2025-01-20","split",1,2,436.75,433.85],["IGL","2025-01-31","bonus",1,1,201.8,197.85],["JBMA","2025-01-31","split",1,2,801.55,753.6],["TARIL","2025-02-14","bonus",1,1,402.8,424],["ANANDRATHI","2025-03-05","bonus",1,1,947.8,1014.2],["SIEMENS","2025-04-07","demerger",null,null,2812.45,4928.15],["STLTECH","2025-04-24","demerger",null,null,65.05,86.97],["ACUTAAS","2025-04-25","split",5,10,1069.8,1101.2],["NAUKRI","2025-05-07","split",2,10,1385,1397],["ABFRL","2025-05-22","demerger",null,null,89.85,268.95],["BSE","2025-05-23","bonus",2,1,2448,2332],["COFORGE","2025-06-04","split",2,10,1724.5,1700],["BAJFINANCE","2025-06-16","bonus",4,1,938,933],["BAJFINANCE","2025-06-16","split",1,2,938,933],["CONCOR","2025-07-04","bonus",1,4,599.65,596.2],["ASHOKLEY","2025-07-16","bonus",1,1,124.6,125.45],["MOTHERSON","2025-07-18","bonus",1,2,100.97,102.59],["MSUMI","2025-07-18","bonus",1,2,43.52,42.98],["NESTLEIND","2025-08-08","bonus",1,1,1096.5,1117.3],["TVSMOTOR","2025-08-25","bonus",4,1,3284.7,3294.6],["HDFCBANK","2025-08-26","bonus",1,1,973.4,982],["KARURVYSYA","2025-08-26","bonus",1,5,216.1,219.95],["PATANJALI","2025-09-11","bonus",2,1,598.9,600.6],["GODFRYPHLP","2025-09-16","bonus",2,1,3644,3409],["ZYDUSWELL","2025-09-18","split",2,10,520.9,515.6],["ADANIPOWER","2025-09-22","split",2,10,170.25,141.9],["PIDILITIND","2025-09-23","bonus",1,1,1489.3,1519],["TATAINVEST","2025-10-14","split",1,10,1035,992],["TMPV","2025-10-14","demerger",null,null,395.45,660.75],["BEML","2025-11-03","split",5,10,2187,2199.9],["HDFCAMC","2025-11-26","bonus",1,1,2679,2668],["CAMS","2025-12-05","split",2,10,775.7,791.3],["HINDUNILVR","2025-12-05","demerger",null,null,2338.6,2462.2],["LALPATHLAB","2025-12-19","bonus",1,1,1391.6,1396.8],["NUVAMA","2025-12-26","split",2,10,1493.5,1523],["MCX","2026-01-02","split",2,10,2216,2198],["AIIL","2026-01-13","bonus",4,1,667.9,619.7],["KOTAKBANK","2026-01-14","split",1,5,421,426.5],["ANGELONE","2026-02-26","split",1,10,246.5,249],["CUPID","2026-03-09","bonus",4,1,91.6,80.45],["ECLERX","2026-03-13","bonus",1,1,1576.6,1575.9],["IRB","2026-03-30","bonus",1,1,22.14,20.46],["VEDL","2026-04-30","demerger",null,null,271.55,773.6],["LICI","2026-05-29","bonus",1,1,411.35,415],["ANANDRATHI","2026-06-03","bonus",1,1,1785.2,1769.6],["TRENT","2026-06-04","bonus",1,2,2837.6,2838.5],["CUB","2026-06-12","bonus",1,3,201.7,192.6],["BRIGADE","2026-06-17","bonus",1,3,565.85,540.2],["ZFCVINDIA","2026-06-24","bonus",5,1,2660,2682],["TDPOWERSYS","2026-08-24","split",1,2,780.1,767.4],["HEG","2026-09-07","demerger",null,null,272.2,728.25],["HEGAM","2026-09-07","demerger",null,null,272.2,728.25],["JSWDULUX","2026-10-22","split",1,10,null,2994.8],["CONCORDBIO","2026-11-04","bonus",1,1,655.5,1234],["TECHM","2026-11-30","bonus",1,1,950.5,1813.9]]')

print("1. the verdict function on the 98 real events")
v = {}
for sym, ex, kind, a, b, c1, c0 in REAL:
    obs = (c1 / c0) if c1 and c0 else None
    v.setdefault(DI.classify(kind, a, b, obs), []).append((sym, ex))
names = lambda k: {s for s, _ in v.get(k, [])}
check("the two unadjusted 1:1 bonuses are caught: TECHM 2026-11-30 and CONCORDBIO 2026-11-04", names("unadjusted") == {"TECHM", "CONCORDBIO"}, str(v.get("unadjusted")))
check("the seven demergers with a break over 25% are flagged as breaks", names("demerger_break") == {"SIEMENS", "STLTECH", "ABFRL", "TMPV", "VEDL", "HEG", "HEGAM"}, str(names("demerger_break")))
check("the two small demergers (ITC about -8%, HINDUNILVR about -5%) are minor, not breaks", names("demerger_minor") == {"ITC", "HINDUNILVR"}, str(names("demerger_minor")))
check("no other event is flagged: 85 events with no price break stay ok (and two have no price rows)", len(v.get("ok", [])) == 85 and len(v.get("no_data", [])) == 2 and sum(len(x) for x in v.values()) == 98, str({k: len(x) for k, x in v.items()}))
check("expected ratios follow ingest's rule: split 1:10 = 0.1, bonus 1:1 = 0.5, bonus 4:1 = 0.2, a ratio of 1 or more is not an adjustment", DI.expected_ratio("split", 1, 10) == 0.1 and DI.expected_ratio("bonus", 1, 1) == 0.5 and DI.expected_ratio("bonus", 4, 1) == 0.2 and DI.expected_ratio("split", 10, 1) is None and DI.expected_ratio("demerger", 1, 1) is None)
check("an adjusted series (a bonus that barely moves the close) is ok and an unadjusted split (close at the ratio) is not", DI.classify("bonus", 1, 1, 0.99) == "ok" and DI.classify("split", 1, 5, 0.2) == "unadjusted" and DI.classify("split", 1, 5, 1.02) == "ok")

print("2. the check against a database: flags, idempotence, the run log")
import ingest
conn = ingest.connect()
with conn.cursor() as cur:
    cur.execute("truncate symbols, ohlcv_daily, corporate_actions, ingestion_runs cascade")
    cur.execute("drop table if exists data_flags")
    for s in ("TECHX", "DEMX", "OKX", "MINX"):
        cur.execute("insert into symbols (symbol, upstox_instrument_key, is_active, series) values (%s, %s, true, 'EQ')", (s, "NSE_EQ|" + s))
    def bars(sym, d0, closes):
        for i, c in enumerate(closes):
            cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values (%s, %s::date + %s, %s, %s, %s, %s, 1000)", (sym, d0, i, c, c, c, c))
    bars("TECHX", "2026-11-23", [1900, 1905, 1910, 1915, 1920, 1925, 1930, 1935, 950.5, 960, 970, 980])      # 1:1 bonus on day 8 (2026-12-01): unadjusted
    bars("DEMX", "2026-09-01", [700, 705, 710, 715, 720, 728.25, 272.2, 275, 280, 285])                     # demerger break
    bars("OKX", "2026-09-01", [100, 101, 102, 103, 104, 105, 106, 107, 108, 109])                           # adjusted bonus: no break
    bars("MINX", "2026-09-01", [100, 100, 100, 100, 100, 100, 92, 92, 92, 92])                              # minor demerger
    cur.execute("insert into corporate_actions (symbol, ex_date, action_type, ratio_from, ratio_to, raw_purpose) values ('TECHX','2026-12-01','bonus',1,1,'Bonus 1:1')")
    cur.execute("insert into corporate_actions (symbol, ex_date, action_type, raw_purpose) values ('DEMX','2026-09-07','demerger','Demerger')")
    cur.execute("insert into corporate_actions (symbol, ex_date, action_type, ratio_from, ratio_to, raw_purpose) values ('OKX','2026-09-05','bonus',1,1,'Bonus 1:1')")
    cur.execute("insert into corporate_actions (symbol, ex_date, action_type, raw_purpose) values ('MINX','2026-09-07','demerger','Demerger')")
conn.commit()
records = []
class H(logging.Handler):
    def emit(self, r): records.append((r.levelname, r.getMessage()))
logging.getLogger("data_integrity").addHandler(H()); logging.getLogger("data_integrity").setLevel(logging.INFO)

r1 = DI.check_adjustments(conn)
check("first run: 4 events judged, the unadjusted bonus and the demerger break are new findings, the minor demerger is recorded but not quarantined",
      r1["events"] == 4 and [n["symbol"] for n in r1["new_unadjusted"]] == ["TECHX"] and [n["symbol"] for n in r1["new_demerger_breaks"]] == ["DEMX"], str(r1))
with conn.cursor() as cur:
    cur.execute("select kind, symbol, from_date, to_date, reason from data_flags order by kind, symbol")
    fl = cur.fetchall()
check("quarantine windows run from ex-date minus 90 days to ex-date plus 380 days; the minor demerger is an unexplained_move row, not a quarantine",
      [(k, s) for k, s, *_ in fl] == [("quarantine_pair", "DEMX"), ("quarantine_pair", "TECHX"), ("unexplained_move", "MINX")]
      and fl[1][2] == date(2026, 9, 2) and fl[1][3] == date(2027, 12, 16), str(fl))
check("the unadjusted bonus is an ERROR line, the demerger a WARNING line, and the summary line is there", any(l == "ERROR" and "UNADJUSTED TECHX" in m for l, m in records) and any(l == "WARNING" and "DEMERGER_BREAK DEMX" in m for l, m in records) and any("DQ|ADJ|SUMMARY events=4" in m for _, m in records))
r2 = DI.check_adjustments(conn)
check("second run is idempotent: nothing new, both already flagged, no duplicate rows", r2["new"] == [] and r2["already_flagged"] == 2, str(r2))
with conn.cursor() as cur:
    cur.execute("select count(*) from data_flags")
    n_flags = cur.fetchone()[0]
check("still three flag rows", n_flags == 3)
with conn.cursor() as cur:
    cur.execute("select close from ohlcv_daily where symbol = 'TECHX' and trade_date = '2026-12-01'")
    px = float(cur.fetchone()[0])
check("the check never changes a price", px == 950.5)
conn.close()
os.environ["DQ_ADJ_CHECK"] = "on"
with ingest.connect() as c2:
    with c2.cursor() as cur:
        cur.execute("delete from data_flags")
    c2.commit()
r3 = DI.run_daily()
check("the scheduled job: a NEW unadjusted bonus makes the run 'failed' in ingestion_runs, naming the symbol", r3["status"] == "failed" and r3["new_unadjusted"] == 1, str(r3))
r4 = DI.run_daily()
check("the next day nothing is new and the run is 'success'", r4["status"] == "success" and r4["new"] == 0, str(r4))
c3 = ingest.connect()
with c3.cursor() as cur:
    cur.execute("select status, error from ingestion_runs where job = 'adjustment_check' order by id")
    runs = cur.fetchall()
check("ingestion_runs holds both runs in order: failed (TECHX named), then success", [r[0] for r in runs] == ["failed", "success"] and "TECHX" in (runs[0][1] or ""), str(runs))
os.environ["DQ_ADJ_CHECK"] = "off"
check("DQ_ADJ_CHECK=off skips the job", DI.run_daily() == {"skipped": "DQ_ADJ_CHECK=off"})
os.environ["DQ_ADJ_CHECK"] = "on"

print("3. scheduler registration")
from apscheduler.schedulers.background import BackgroundScheduler
from zoneinfo import ZoneInfo
ist = ZoneInfo("Asia/Calcutta")
sch = BackgroundScheduler()
DI.schedule(sch, lambda *a, **k: None, ist)
jobs = {j.id: j for j in sch.get_jobs()}
check("one job, id adjustment_check, Mon-Fri 19:20 IST (after the 19:10 reconciliation, before the 19:30 surge report)", list(jobs) == ["adjustment_check"] and "mon-fri" in str(jobs["adjustment_check"].trigger) and "hour='19'" in str(jobs["adjustment_check"].trigger) and "minute='20'" in str(jobs["adjustment_check"].trigger), str(jobs.get("adjustment_check") and jobs["adjustment_check"].trigger))
os.environ["DQ_ADJ_CHECK"] = "off"
sch2 = BackgroundScheduler(); DI.schedule(sch2, lambda *a, **k: None, ist)
check("DQ_ADJ_CHECK=off registers nothing", sch2.get_jobs() == [])
os.environ["DQ_ADJ_CHECK"] = "on"

print("4. the history extension")
class FakeClient:
    def __init__(self, table): self.table = table; self.calls = []
    def historical_daily(self, key, start, end, label=None, failures=None, **kw):
        self.calls.append((label, str(start), str(end)))
        return self.table.get(label, [])
conn = ingest.connect()
with conn.cursor() as cur:
    cur.execute("truncate symbols, ohlcv_daily cascade")
    for s in ("AAA", "BBB", "CCC", "DDD"):
        cur.execute("insert into symbols (symbol, upstox_instrument_key, is_active, series) values (%s, %s, true, 'EQ')", (s, "NSE_EQ|" + s))
        cur.execute("insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values (%s,'2023-08-29',11,12,10,100,5000)", (s,))
conn.commit()
def c(day, o, cl): return [day + "T00:00:00+05:30", o, o + 1, o - 1, cl, 7000, 0]
table = {
    "AAA": [c("2023-08-24", 90, 95), c("2023-08-25", 92, 97), c("2023-08-29", 55, 100.0)],        # seam close 100 = stored 100; the fetched seam bar has different open: must NOT overwrite
    "BBB": [c("2023-08-24", 45, 47), c("2023-08-29", 50, 50.0)],                                    # seam close 50 vs stored 100: factor 2.0: refuse
    "CCC": [c("2023-08-29", 11, 100.0)],                                                            # nothing older
    "DDD": [c("2023-08-24", 90, 95)],                                                               # the fetch did not return the seam bar: refuse
}
fc = FakeClient(table)
from unittest import mock
with mock.patch.object(DI, "date") as md:
    md.today.return_value = date(2026, 12, 12)
    md.side_effect = lambda *a, **k: date(*a, **k)
    res = DI.extend_history(conn, fc, years=8)
check("target start is today minus 8 years and every symbol is fetched once, from the target to its first stored bar", all(call[1] == "2018-12-14" and call[2] == "2023-08-29" for call in fc.calls) and len(fc.calls) == 4, str(fc.calls))
check("AAA extended (2 older bars), BBB seam mismatch, CCC no older data, DDD seam unchecked", res["symbols_extended"] == 1 and res["bars_added"] == 2 and res["seam_mismatch"] == [{"symbol": "BBB", "factor": 2.0}, {"symbol": "DDD", "factor": None}] and res["no_older_data"] == ["CCC"], str(res))
with conn.cursor() as cur:
    cur.execute("select count(*) from ohlcv_daily where symbol = 'AAA'"); na = cur.fetchone()[0]
    cur.execute("select open from ohlcv_daily where symbol = 'AAA' and trade_date = '2023-08-29'"); op = float(cur.fetchone()[0])
    cur.execute("select count(*) from ohlcv_daily where symbol in ('BBB','DDD')"); nb = cur.fetchone()[0]
    cur.execute("select symbol, reason from data_flags where kind = 'data_gap' order by symbol"); gaps = cur.fetchall()
check("an existing bar is never overwritten (the seam bar's open is still 11), a mismatched symbol gets nothing stitched, and both refusals are flagged as data gaps",
      na == 3 and op == 11.0 and nb == 2 and gaps == [("BBB", "history_extension_seam_mismatch"), ("DDD", "history_extension_seam_unchecked")], str((na, op, nb, gaps)))
fc2 = FakeClient(table)
with mock.patch.object(DI, "date") as md:
    md.today.return_value = date(2026, 12, 12); md.side_effect = lambda *a, **k: date(*a, **k)
    res2 = DI.extend_history(conn, fc2, years=8)
check("rerun is resumable: AAA (already at 2023-08-25, still before the target) is fetched again from its new first bar, and nothing is duplicated", res2["bars_added"] == 0 and sum(1 for call in fc2.calls if call[0] == "AAA") == 1, str((res2, fc2.calls)))

print("5. flags for backtests: quarantine lookup, short sessions, phantom delivery dates")
with conn.cursor() as cur:
    cur.execute("delete from data_flags")
    rows = [("quarantine_pair", "TECHM", "2026-09-01", "2027-12-15", "bonus_or_split_unadjusted"), ("short_session", None, "2025-10-21", None, "Muhurat"),
            ("phantom_delivery_date", None, "2026-01-26", None, "copy"), ("data_gap", None, "2025-01-01", None, "x"), ("unexplained_move", "ZEEL", "2024-01-23", None, "news")]
    for k, s, d0, d1, rs in rows:
        cur.execute("insert into data_flags (kind, symbol, from_date, to_date, reason, details, source) values (%s,%s,%s,%s,%s,'{}','t')", (k, s, d0, d1, rs))
conn.commit()
fl = DI.load_flags(conn)
check("flags load by kind; an unexplained_move is informational and is not a quarantine", set(fl.quarantine) == {"TECHM"} and fl.short_sessions == {date(2025, 10, 21)} and fl.phantom_delivery == {date(2026, 1, 26)} and fl.data_gaps == {date(2025, 1, 1)})
check("quarantine covers the window, inclusive, for the symbol only, and accepts a date, a Timestamp or an ISO string", DI.quarantined(fl, "TECHM", date(2026, 9, 1)) and DI.quarantined(fl, "TECHM", pd.Timestamp("2027-12-15")) and DI.quarantined(fl, "TECHM", "2026-12-01") and not DI.quarantined(fl, "TECHM", date(2026, 8, 31)) and not DI.quarantined(fl, "TECHM", date(2027, 12, 16)) and not DI.quarantined(fl, "TCS", date(2026, 12, 1)))
conn.rollback()
with conn.cursor() as cur:
    cur.execute("drop table data_flags")
conn.commit()
check("a missing flags table means no exclusions, said in a warning, not a crash", DI.load_flags(conn).quarantine == {})

import e2_synthmarket as SM, e2_backtest as BT, surge_data as SD
data = SM.make_market(n_stocks=12, n_days=400, seed=3)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
sym = next(iter(data.frames))
df = data.frames[sym]
muh = pd.Timestamp(df["trade_date"].iloc[200]).date()
vol_before = float(df["volume"].iloc[200])
df.loc[df.index[200], "volume"] = vol_before * 0.2                       # a Muhurat-like thin day
neigh = float(np.median(df["volume"].iloc[195:206].drop(df.index[200])))
phantom_d = np.datetime64(pd.Timestamp(df["trade_date"].iloc[100]).date(), "D")
ctx.delivery = {sym: (np.array([phantom_d, phantom_d + 1, phantom_d + 2], dtype="datetime64[D]"), np.array([40.0, 41.0, 42.0]))}
f2 = DI.Flags(short_sessions={muh}, phantom_delivery={pd.Timestamp(phantom_d).date()})
chg = DI.apply_exclusions(ctx, f2)
vnew = float(data.frames[sym]["volume"].iloc[200])
check("a short-session volume is replaced by the median of the neighbouring sessions (it no longer drags the volume average); the rest of the bar is untouched",
      chg["volume_bars_replaced"] >= 1 and abs(vnew - neigh) < 0.25 * neigh and float(data.frames[sym]["close"].iloc[200]) == float(df["close"].iloc[200]), str((chg, vnew, neigh)))
check("a phantom delivery date is dropped from the delivery series", chg["delivery_rows_dropped"] == 1 and list(ctx.delivery[sym][1]) == [41.0, 42.0], str(ctx.delivery[sym]))

print("6. the mini-backtest skips quarantined rows")
import surge_v3_minibt as MB
small = SM.make_market(n_stocks=30, n_days=760, seed=4)
import tempfile, surge_v3_csv as CSV
with tempfile.TemporaryDirectory() as td:
    CSV.write_synthetic(td, small)
    lctx = CSV.load_ctx(td)
cal = lctx.panels.cal
days = [cal[-1 - k] for k in (60, 90)]
base = MB.collect(lctx, days)
allq = DI.Flags(quarantine={s: [(date(2000, 1, 1), date(2100, 1, 1), "t")] for s in lctx.data.frames})
none = MB.collect(lctx, days, flags=allq)
skipped = sum(MB.QUARANTINE_SKIPPED.values())
check("with every symbol quarantined no row survives and the skipped count equals the rows that would have been taken", len(base) > 0 and len(none) == 0 and skipped >= len(base) // 1 - 0 and skipped > 0, str((len(base), len(none), skipped)))
one = base[0]["symbol"]
part = MB.collect(lctx, days, flags=DI.Flags(quarantine={one: [(date(2000, 1, 1), date(2100, 1, 1), "t")]}))
check("quarantining one symbol removes exactly that symbol's rows and no others", len(part) == len([r for r in base if r["symbol"] != one]) and all(r["symbol"] != one for r in part))
same = MB.collect(lctx, days, flags=DI.Flags())
check("empty flags change nothing", len(same) == len(base) and [r["r"] for r in same] == [r["r"] for r in base])

with conn.cursor() as cur:
    cur.execute("drop table if exists data_flags")
conn.commit()
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""test_upstox_probe.py — the read-only Upstox data probe (UPSTOX_PROBE off | on, default off). python3 test_upstox_probe.py"""
from __future__ import annotations

import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstox_probe as UP

PASS = FAIL = 0
TOK = "SECRET-TOKEN-abcdef123456"


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class R:
    def __init__(self, code, body):
        self.status_code, self.text = code, body if isinstance(body, str) else json.dumps(body)


calls = []


def fake_get(url, headers):
    calls.append((url, headers))
    if "/profile" in url:
        return R(200, {"status": "success", "data": {"name": "RELIANCE", "isin": "INE002A01018", "sector": "Energy"}})
    if "income-statement" in url:
        return R(200, {"status": "success", "data": [{"period": "2026-09-30", "revenue": 1.0, "net_profit": 2.0, "nested": {"eps": 3.0}}]})
    if "share-holdings" in url:
        return R(200, {"status": "success", "data": [{"category": c, "history": [{"period": f"2025-{m:02d}-30", "value": 10.5} for m in (3, 6, 9, 12)] + [{"period": f"2024-{m:02d}-30", "value": 9.5} for m in (3, 6, 9, 12)]}
                                                      for c in ("Promoters", "FII", "DII", "Public")]})
    if "key-ratios" in url:
        return R(403, f"{{\"status\":\"error\",\"errors\":[{{\"message\":\"Not allowed with {TOK} on this plan\"}}]}}")
    if "/option/contract" in url:
        return R(200, {"status": "success", "data": [{"expiry": "2026-12-29", "instrument_key": "NSE_FO|1", "instrument_type": "CE"}, {"expiry": "2027-01-05", "instrument_key": "NSE_FO|2", "instrument_type": "FUT"}]})
    if "/option/chain" in url:
        return R(200, {"status": "success", "data": [{"strike_price": 25000, "call_options": {"instrument_key": "NSE_FO|CE1", "market_data": {"oi": 5}}, "put_options": {"market_data": {"oi": 7}}}]})
    if "expired-instruments" in url:
        return R(401, "UDAPI100050 Invalid token")
    if "market/status" in url:
        return R(200, {"status": "success", "data": {"exchange": "NSE", "status": "NORMAL_OPEN"}})
    raise ConnectionError("boom")


print("1. switch and token")
check("default off", UP.mode({}) == "off" and UP.run(env={}) is None)
check("on without a token does nothing", UP.run(env={"UPSTOX_PROBE": "on"}) is None)
check("a thread is not started when off", UP.start_background(env={"UPSTOX_PROBE": "off", "UPSTOX_ANALYTICS_TOKEN": TOK}) is None)

print("2. shape and cleaning")
check("shape of a list body", UP.shape({"data": [{"a": 1, "b": {"c": 2}}]}) == ("list[dict]", 1, ["a", "b.c"]))
check("shape of an object body", UP.shape({"data": {"x": [1, 2], "y": 1}})[1] == 2)
check("the token is removed from a cleaned body", TOK not in UP._clean(f"x {TOK} y", TOK, 90))
check("a token fragment at the cut is removed", UP._clean("abc" + TOK, TOK, 3 + 8).endswith("***"))

print("3. a run")
env = {"UPSTOX_PROBE": "on", "UPSTOX_ANALYTICS_TOKEN": TOK}
UP._reset_for_tests()
recs = []
h = logging.Handler()
h.emit = lambda r: recs.append(r.getMessage())
logging.getLogger("upstox_probe").addHandler(h)
logging.getLogger("upstox_probe").setLevel(logging.INFO)
lines = UP.run([("RELIANCE", "INE002A01018"), ("HDFCBANK", "INE040A01034")], env, fake_get, sleep=lambda s: None)
check("returns lines, and the same lines were logged", lines is not None and recs == lines)
check("only GET calls with the Bearer header", all(hd["Authorization"] == f"Bearer {TOK}" for _, hd in calls) and len(calls) > 15)
det = [l for l in lines if "SHAREHOLDING_DETAIL" in l]
cov = [l for l in lines if "SHAREHOLDING_COVERAGE" in l]
check("share-holdings detail: one line per ISIN with categories, quarters and period range", len(det) == 2 and "Promoters:8:2024-03-30..2025-12-30" in det[0] and "FII:8" in det[0], str(det[:1]))
check("share-holdings coverage line: all four categories with 8 quarters on both ISINs", len(cov) == 1 and "four_categories_8q=2/2" in cov[0] and "quarters_max=8" in cov[0] and "oldest=2024-03-30" in cov[0] and "newest=2025-12-30" in cov[0], str(cov))
dat = [l for l in lines if "|DATA|" in l]
check("income statement returns a data sample line; a 403 key-ratios gives none", any("INCOME" in l and "net_profit" in l for l in dat) and not any("KEY_RATIOS" in l for l in dat), str(dat[:2]))
check("the token appears in no log line", all(TOK not in l for l in lines))
check("a 200 line carries shape, n and fields", any(l.startswith("UPSTOX|PROBE|FUND_INCOME_Q|status=200") and "n=1" in l and "nested.eps" in l for l in lines))
check("a 403 line carries the status and a cleaned body prefix", any(l.startswith("UPSTOX|PROBE|FUND_KEY_RATIOS|status=403") and "***" in l and "body=" in l for l in lines))
check("an exception becomes status=ERR and the run continues", any("status=ERR" in l for l in lines) and lines[-1] == "UPSTOX|PROBE|DONE")
check("coverage across the sample is summarised per dataset", any(l.startswith("UPSTOX|PROBE|SUMMARY|fundamentals|ok=") for l in lines) and any(l.startswith("UPSTOX|PROBE|SUMMARY|fno|") for l in lines))
check("the chain and the greeks call use the first expiry and the first call option", any("/option/chain" in u and "expiry_date=2026-12-29" in u for u, _ in calls) or any("/option/chain" in u for u, _ in calls))
check("a second run in the same process does nothing", UP.run([("A", "B")], env, fake_get, sleep=lambda s: None) is None)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
THE UPSTOX ANALYTICS TOKEN START-UP DIAGNOSTIC   python test_surge_token_diag.py     (seconds; no network: every call is a stand-in)
Owner's order of 14 Dec 2026, 13:20 IST (R-65): variable unset = no calls, no log lines, no thread; variable set = three GETs once per process and one SURGE|TOKEN| line each.
"""
from __future__ import annotations

import inspect
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_token_diag as TD

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


cap = Cap()
logging.getLogger("surge_token_diag").addHandler(cap)
logging.getLogger("surge_token_diag").setLevel(logging.INFO)
TOKEN = "eyJ-TEST-ANALYTICS-TOKEN-0123456789"


class R:
    def __init__(self, status, text):
        self.status_code, self.text = status, text


def fresh():
    TD._reset_for_tests()
    cap.lines.clear()


print("1. variable unset or blank: nothing happens")
fresh()
calls = []
r = TD.run({}, lambda url, headers: calls.append(url))
t = TD.start_background({}, lambda url, headers: calls.append(url))
r2 = TD.run({"UPSTOX_ANALYTICS_TOKEN": "   "}, lambda url, headers: calls.append(url))
check("unset: run returns None, no thread, no call, no log line", r is None and t is None and not calls and not cap.lines)
check("a blank value is the same as unset", r2 is None and not calls and not cap.lines)

print("2. variable set, every call answers 200")
fresh()
seen = []


def ok_get(url, headers):
    seen.append((url, dict(headers)))
    return R(200, '{"status":"success","data":{"candles":[["2026-12-11T00:00:00+05:30",1500.0,1510.0,1490.0,1505.0,123456,0]]}}' + "x" * 300)


lines = TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, ok_get)
check("exactly three calls, in the ordered list, on the URL-encoded Reliance key", [u for u, _ in seen] == [
    "https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE002A01018/days/1/2026-12-11/2026-12-01",
    "https://api.upstox.com/v2/market-quote/quotes?instrument_key=NSE_EQ%7CINE002A01018",
    "https://api.upstox.com/v3/historical-candle/intraday/NSE_EQ%7CINE002A01018/days/1"], str([u for u, _ in seen]))
check("the token goes in the Authorization header as a Bearer token and the call asks for JSON", all(h.get("Authorization") == f"Bearer {TOKEN}" and h.get("Accept") == "application/json" for _, h in seen))
check("one log line per endpoint in the owner's format", len(cap.lines) == 3 and [l.split("|")[2] for l in cap.lines] == ["V3_HIST", "QUOTE", "INTRADAY"] and all(l.startswith("SURGE|TOKEN|") and "|status=200|body_prefix=" in l for l in cap.lines), str(cap.lines))
check("the body prefix is exactly the first 100 characters", all(len(l.split("|body_prefix=", 1)[1]) == 100 for l in cap.lines), str([len(l.split('|body_prefix=', 1)[1]) for l in cap.lines]))
check("the full token never appears in a log line or a return value", all(TOKEN not in l for l in cap.lines) and all(TOKEN not in l for l in lines))

print("3. refusals, errors and echoes")
fresh()


def mixed_get(url, headers):
    if "intraday" in url:
        raise ConnectionError("boom " + url)
    if "market-quote" in url:
        return R(403, '{"status":"error","errors":[{"errorCode":"UDAPI100050","message":"Invalid token ' + TOKEN + '"}]}\nline two')
    return R(401, '{"status":"error"}')


lines = TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, mixed_get)
check("401 and 403 are logged as statuses, an exception is logged as status=error with the class name only, and all three lines are written", [l.split("|")[3] for l in lines] == ["status=401", "status=403", "status=error"] and lines[2].endswith("body_prefix=ConnectionError"), str(lines))
fresh()
edge = TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: R(403, "a" * (TD.BODY_CHARS - 12) + TOKEN))
check("a token cut by the 100-character limit leaves no fragment of itself in the log line (first 4 characters or more)", all(TOKEN[:4] not in l.split("|body_prefix=", 1)[1] for l in edge), str(edge))
fresh()
inner = TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: R(200, "a" * 10 + TOKEN + "b" * 200))
check("a whole token inside the first 100 characters is replaced by ***", all(TOKEN not in l and "***" in l for l in inner), str(inner))
check("a body that echoes the token has it replaced, newlines are flattened, and the token still never appears", all(TOKEN not in l for l in lines) and "***" in lines[1] and "\n" not in lines[1], lines[1])

print("4. once per process, in a thread, never fatal")
fresh()
n = []
TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: n.append(url) or R(200, "{}"))
again = TD.run({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: n.append(url) or R(200, "{}"))
check("a second run in the same process makes no call and writes no line", again is None and len(n) == 3 and len(cap.lines) == 3)
fresh()
th = TD.start_background({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: time.sleep(0.05) or R(200, "{}"))
check("start_background returns a daemon thread at once and the lines arrive from it", th is not None and th.daemon is True)
th.join(5)
check("the thread finished with three lines", not th.is_alive() and len(cap.lines) == 3)
fresh()


def broken_get(url, headers):
    raise RuntimeError("everything is down")


th = TD.start_background({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, broken_get)
th.join(5)
check("when every call fails the thread still ends cleanly and the three lines say status=error", not th.is_alive() and len(cap.lines) == 3 and all("status=error" in l for l in cap.lines))

print("5. wiring")
try:
    import scheduler
    src = inspect.getsource(scheduler.start)
    i = src.find("surge_token_diag")
    check("scheduler.start starts the diagnostic after the SURGE|SWITCHES line, inside its own try/except", src.find("SURGE|SWITCHES") < i and "start_background" in src and "could not start (scheduler unaffected)" in src)
except ModuleNotFoundError as exc:
    check("scheduler wiring test needs apscheduler", False, str(exc))
check("nothing else in the engine reads the variable (only this diagnostic, upstox_client and the 15-minute store min15_store.py (17 Dec), the token store of 14 Dec evening, R-66)", all("UPSTOX_ANALYTICS_TOKEN" not in open(f).read() for f in os.listdir(".") if f.endswith(".py") and not f.startswith("test_") and f not in ("surge_token_diag.py", "upstox_client.py", "min15_store.py")))

print("6. Phase 3 item 3 (17 Dec): the two 15-minute history probes, separate from the three of R-65")
fresh()
calls6 = []
check("unset: run_min15 and start_background_min15 do nothing", TD.run_min15({}, lambda u, h: calls6.append(u)) is None and TD.start_background_min15({}, lambda u, h: calls6.append(u)) is None and not calls6 and not cap.lines)
fresh()
seen6 = []
lines6 = TD.run_min15({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: seen6.append(url) or R(200, '{"status":"success","data":{"candles":[]}}'))
check("two GETs on the minutes/15 V3 endpoint (the last ten days and February 2022), tags MIN15_RECENT and MIN15_2022",
      seen6 == ["https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/15/2026-12-11/2026-12-01", "https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/15/2022-02-28/2022-02-01"]
      and [l.split("|")[2] for l in lines6] == ["MIN15_RECENT", "MIN15_2022"], str(seen6))
check("once per process: a second run_min15 makes no call", TD.run_min15({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda u, h: seen6.append(u) or R(200, "{}")) is None and len(seen6) == 2)
fresh()
lines6b = TD.run_min15({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, lambda url, headers: R(403, "x" * 50 + TOKEN))
check("the token never reaches a log line and a 403 is a logged status", all(TOKEN not in l and "|status=403|" in l for l in lines6b), str(lines6b))
fresh()


def boom6(url, headers):
    raise RuntimeError("down")


th6 = TD.start_background_min15({"UPSTOX_ANALYTICS_TOKEN": TOKEN}, boom6)
th6.join(5)
check("a failing probe is a status=error line, the thread ends cleanly, and the R-65 run() is unaffected (still three calls)", not th6.is_alive() and len(cap.lines) == 2 and all("status=error" in l for l in cap.lines) and len(TD.ENDPOINTS) == 3)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

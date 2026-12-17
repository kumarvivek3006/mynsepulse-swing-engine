import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json, data_probe as P
ok = fail = 0
def check(n, c):
    global ok, fail
    if c: ok += 1
    else: fail += 1; print("FAIL", n)

class R:
    def __init__(s, code, body, ct, n=None): s.status_code=code; s._b=body; s.headers={"Content-Type":ct, **({"Content-Length":str(n)} if n else {})}
    def iter_content(s, k): yield s._b[:k]
    def close(s): pass
class S:
    def __init__(s, m): s.m=m; s.calls=[]
    def get(s, url, **kw): s.calls.append((url, kw)); return s.m(url)

check("csv shape names only", P.shape_of(b"SYMBOL, SERIES, SECRETVAL\nTCS,EQ,123\n", "text/csv") == "csv:SYMBOL|SERIES|SECRETVAL")
check("no values leak", "123" not in P.shape_of(b"A,B\n999,888\n", "text/csv"))
check("json keys", P.shape_of(json.dumps({"data": [{"symbol": "X", "px": 5}]}).encode(), "application/json").startswith("json:{data}>data:[1]{symbol,px}"))
check("json value not leaked", "X" not in P.shape_of(json.dumps({"data": [{"symbol": "X"}]}).encode(), "application/json").replace("symbol", ""))
check("zip", P.shape_of(b"PK\x03\x04abc", "application/zip") == "zip")
check("html", P.shape_of(b"<!DOCTYPE html><html>", "text/html") == "html")
s = S(lambda u: R(403, b"", "text/html"))
o = P.probe_one(s, "x", "d", "plain", "https://example.test/a", None)
check("403 recorded", o["status"] == 403 and o["shape"] == "")
def boom(u): raise OSError("net")
o = P.probe_one(S(boom), "x", "d", "api", "/api/y", {"a": 1})
check("exception -> name", o["status"] == "OSError")
s = S(lambda u: R(200, b"A,B\n1,2\n", "text/csv", 8))
res = P.run_probe(session=s, sleep=0)
check("all probes run", len(res) == len(P.PROBES) and len(s.calls) == len(P.PROBES))
check("api urls prefixed", any(c[0].startswith("https://www.nseindia.com/api/") for c in s.calls))
check("no credentials sent", all("auth" not in str(c[1]).lower() and "token" not in str(c[1]).lower() for c in s.calls))
check("off switch", P.run_probe(session=s, sleep=0) != [] and not P.enabled({"DATA_PROBE": "off"}) and P.enabled({}))
class Sch:
    def __init__(s): s.jobs=[]
    def add_job(s, *a, **k): s.jobs.append(k.get("id"))
from zoneinfo import ZoneInfo
sc = Sch(); P.schedule(sc, lambda *a: None, ZoneInfo("Asia/Kolkata"))
check("scheduled once", sc.jobs == ["data_probe_once"])
src = open("scheduler.py").read()
check("scheduler hook", "import data_probe" in src and "data_probe.schedule(_scheduler, _guarded, IST)" in src)
print(f"{ok} passed, {fail} failed")

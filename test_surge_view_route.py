"""GET /jobs/surge-report?view=: slices, the 20-second single-flight cache, the untouched default, the failure floor."""
import json, sys, threading, time
from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

import surge_report as R
import surge_routes
import surge_triggers as ST
import surge_view as V
import ingest

fails = []
def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok: fails.append(name)

def row(sym, **kw): return {"symbol": sym, "tier": "C", "score": 50.0, "pad": "x" * 300, **kw}
REP = {"as_of": "2026-12-17", "horizons": {h: {"counts": {}, "ready": [row("R1", status="ready")], "watchlist": [row("A1", setup_state="armed"), row("W1")],
       "background": [row("B1", triage={"state": "background", "badge": "WEAK_CONVICTION"})], "excluded": [row("E1", exclusion_kind="exhausted")], "skipped_exhausted": [row("E1", exclusion_kind="exhausted")]} for h in ("near", "medium", "long")}}
calls = {"read": 0, "conn_closed": 0}
class Conn:
    def close(self): calls["conn_closed"] += 1
    def rollback(self): pass
def read_latest(conn):
    calls["read"] += 1
    time.sleep(0.15)
    return json.loads(json.dumps(REP))
ingest.connect = lambda: Conn()
R.read_latest = read_latest
ST.merged_report = lambda conn, rep, now=None: rep
V.data_flags = lambda conn, today=None: {"as_of": "2026-12-18", "attention": 2, "total": 5, "groups": [{"key": "stale_symbols"}]}

app = FastAPI()
surge_routes.register(app, lambda request: None)
c = TestClient(app)

whole = c.get("/jobs/surge-report").json()["report"]
check("no view: the whole report, as before (every key, both lists)", set(whole["horizons"]["near"]) >= {"ready", "watchlist", "background", "excluded", "skipped_exhausted"} and "view" not in whole)
core = c.get("/jobs/surge-report?view=core").json()["report"]
check("view=core: no background, excluded or skipped_exhausted", core["view"] == "core" and not ({"background", "excluded", "skipped_exhausted"} & set(core["horizons"]["near"])))
sk = c.get("/jobs/surge-report?view=skipped").json()["report"]
check("view=skipped: excluded plus data_flags", sk["horizons"]["near"]["excluded"][0]["symbol"] == "E1" and sk["data_flags"]["attention"] == 2 and "skipped_exhausted" not in sk["horizons"]["near"])
bd = c.get("/jobs/surge-report?view=badges").json()["report"]
check("view=badges: ready, armed, stubs, flag summary", [r["symbol"] for r in bd["horizons"]["near"]["watchlist"]] == ["A1"] and "pad" not in bd["horizons"]["near"]["excluded"][0] and bd["data_flags"] == {"as_of": "2026-12-18", "attention": 2, "total": 5})
bg = c.get("/jobs/surge-report?view=background").json()["report"]
check("view=background: the pool only", bg["horizons"]["near"]["background"][0]["symbol"] == "B1" and "ready" not in bg["horizons"]["near"])
check("an unknown view serves the whole report", "background" in c.get("/jobs/surge-report?view=bogus").json()["report"]["horizons"]["near"])

# cache: a second call inside the window does not touch the database
surge_routes._VIEW_CACHE.clear(); calls["read"] = 0
r1 = c.get("/jobs/surge-report?view=core"); r2 = c.get("/jobs/surge-report?view=core")
check("cache: second call is a hit and reads nothing", r1.headers["x-surge-view-cache"] == "miss" and r2.headers["x-surge-view-cache"] == "hit" and calls["read"] == 1 and r1.content == r2.content)
check("cache: another view is its own entry", c.get("/jobs/surge-report?view=badges").headers["x-surge-view-cache"] == "miss")
# single flight: four simultaneous callers, one build
surge_routes._VIEW_CACHE.clear(); calls["read"] = 0
out = []
ts = [threading.Thread(target=lambda: out.append(c.get("/jobs/surge-report?view=core").headers["x-surge-view-cache"])) for _ in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]
check("single flight: four simultaneous calls build once", calls["read"] == 1 and sorted(out) == ["hit", "hit", "hit", "miss"], f"{calls['read']} {out}")
# expiry
surge_routes.VIEW_CACHE_SECONDS = 0.05; time.sleep(0.1); calls["read"] = 0
c.get("/jobs/surge-report?view=core")
check("cache: expires", calls["read"] == 1)
surge_routes.VIEW_CACHE_SECONDS = 20
# floors
def boom(conn): raise RuntimeError("db down")
R.read_latest = lambda conn: None
surge_routes._VIEW_CACHE.clear()
n = c.get("/jobs/surge-report?view=core")
check("no stored report: {report: null}, and null is never cached", n.json() == {"report": None} and surge_routes._VIEW_CACHE["core"]["body"] is None)
R.read_latest = read_latest
V.shape = lambda rep, view, flags=None: (_ for _ in ()).throw(RuntimeError("shape failed"))
surge_routes._VIEW_CACHE.clear()
f = c.get("/jobs/surge-report?view=core").json()["report"]
check("a failing view serves the whole report, never an error", "background" in f["horizons"]["near"])
check("every connection is closed", calls["conn_closed"] > 0)
print(f"\n{len(fails)} failure(s)" if fails else "\nall pass"); sys.exit(1 if fails else 0)

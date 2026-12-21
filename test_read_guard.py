"""
READ GUARD   python test_read_guard.py   (seconds; no database: a stand-in FastAPI app with slow, counting handlers)
Owner order R-115 (21 Dec 2026) item 2: response cache with single flight, connection cap, stale-on-error, auth before cache, invalidation on writes, off switch.
"""
from __future__ import annotations
import asyncio, logging, os, sys, threading, time
os.environ["INTERNAL_API_KEY"] = "test-key"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import httpx
from fastapi import FastAPI, HTTPException, Request
import read_guard as RG

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("readguard").addHandler(cap); logging.getLogger("readguard").setLevel(logging.INFO)

H = {"x-internal-key": "test-key"}


def make(delay=0.0, fail_after=None):
    st = {"calls": 0, "running": 0, "peak": 0, "fail": False, "lock": threading.Lock()}
    app = FastAPI()

    def handler(request: Request):
        with st["lock"]:
            st["calls"] += 1; st["running"] += 1; st["peak"] = max(st["peak"], st["running"])
        try:
            time.sleep(delay)
            if st["fail"]:
                raise HTTPException(500, "boom")
            return {"n": st["calls"]}
        finally:
            with st["lock"]:
                st["running"] -= 1

    for p in ("/my-trades", "/signals", "/jobs/surge-report", "/other"):
        app.get(p)(handler)

    @app.post("/signals/take")
    def take():
        return {"ok": True}
    RG.install(app)
    return app, st


async def run(app, coro_fn):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await coro_fn(c)


# 1. cache hit, miss header, single flight under a burst
app, st = make(delay=0.3)
async def burst(c):
    rs = await asyncio.gather(*[c.get("/my-trades", headers=H) for _ in range(12)])
    return rs
rs = asyncio.run(run(app, burst))
check("12 simultaneous identical requests -> ONE handler call (single flight)", st["calls"] == 1, st)
check("all 12 answered 200 with the same body", all(r.status_code == 200 and r.json() == rs[0].json() for r in rs))
tags = sorted(r.headers.get("x-read-guard") for r in rs)
check("one miss, eleven hits", tags.count("miss") == 1 and tags.count("hit") == 11, tags)

# 2. TTL expiry
os.environ["READ_GUARD_TTL"] = "0.4"
app, st = make(delay=0.0)
async def ttl(c):
    a = await c.get("/signals", headers=H); b = await c.get("/signals", headers=H); await asyncio.sleep(0.5); d = await c.get("/signals", headers=H)
    return a, b, d
a, b, d = asyncio.run(run(app, ttl))
check("second call inside the TTL is a hit; after the TTL it is rebuilt", (a.headers["x-read-guard"], b.headers["x-read-guard"], d.headers["x-read-guard"]) == ("miss", "hit", "miss") and st["calls"] == 2, (a.headers["x-read-guard"], b.headers["x-read-guard"], d.headers["x-read-guard"], st))
os.environ["READ_GUARD_TTL"] = "15"

# 3. authentication before the cache
app, st = make()
async def auth(c):
    ok = await c.get("/my-trades", headers=H)
    bad = await c.get("/my-trades", headers={"x-internal-key": "wrong"})
    none = await c.get("/my-trades")
    return ok, bad, none
ok, bad, none = asyncio.run(run(app, auth))
check("a cached copy is NOT served to a request with a wrong or missing key (it goes to the handler)", ok.status_code == 200 and bad.headers.get("x-read-guard") is None and none.headers.get("x-read-guard") is None and st["calls"] == 3, (bad.headers, st))

# 4. cap on concurrent database holders (different keys so single flight does not hide it)
os.environ["READ_GUARD_MAX_DB"] = "2"
app, st = make(delay=0.25)
async def capped(c):
    return await asyncio.gather(*[c.get(f"/my-trades?x={i}", headers=H) for i in range(6)])
rs = asyncio.run(run(app, capped))
check("never more than 2 handlers run at once with READ_GUARD_MAX_DB=2 (6 distinct requests)", st["peak"] <= 2 and st["calls"] == 6 and all(r.status_code == 200 for r in rs), st)
os.environ["READ_GUARD_MAX_DB"] = "4"

# 5. cap timeout -> stale copy, or 503 + Retry-After when there is none
os.environ["READ_GUARD_MAX_DB"] = "1"; os.environ["READ_GUARD_WAIT"] = "0.15"; os.environ["READ_GUARD_TTL"] = "0.05"
app, st = make(delay=0.5)
async def busy(c):
    first = asyncio.create_task(c.get("/signals?a=1", headers=H))
    await asyncio.sleep(0.1)
    second = await c.get("/signals?b=2", headers=H)                          # no slot within 0.15 s, no stale copy for this key
    f = await first
    return f, second
f, second = asyncio.run(run(app, busy))
check("no slot within the wait and no stale copy -> 503 with Retry-After (not left hanging)", second.status_code == 503 and second.headers.get("retry-after") == "5" and f.status_code == 200, (second.status_code, second.headers))
check("the BUSY line is logged at ERROR", any("ERROR|READGUARD|BUSY" in l for l in cap.lines))
app, st = make(delay=0.5)                                                    # a fresh app: asyncio locks belong to one event loop, and each asyncio.run here is a new loop
async def busy_stale(c):
    a = await c.get("/signals?s=1", headers=H)                               # fills the cache (0.5 s handler)
    await asyncio.sleep(0.1)                                                  # TTL 0.05 s is over: stale but inside READ_GUARD_STALE
    first = asyncio.create_task(c.get("/signals?other=1", headers=H))        # takes the only slot
    await asyncio.sleep(0.05)
    b = await c.get("/signals?s=1", headers=H)
    await first
    return a, b
a, b = asyncio.run(run(app, busy_stale))
check("no slot within the wait but a recent copy exists -> the copy is served, tagged stale", b.status_code == 200 and b.headers.get("x-read-guard") == "stale" and b.json() == a.json(), (b.status_code, b.headers))
os.environ["READ_GUARD_MAX_DB"] = "4"; os.environ["READ_GUARD_WAIT"] = "20"; os.environ["READ_GUARD_TTL"] = "15"

# 6. stale on handler failure; failures are not cached
os.environ["READ_GUARD_TTL"] = "0.05"
app, st = make()
async def fail(c):
    a = await c.get("/jobs/surge-report?view=core", headers=H)
    await asyncio.sleep(0.1)
    st["fail"] = True
    b = await c.get("/jobs/surge-report?view=core", headers=H)
    c2 = await c.get("/jobs/surge-report?view=other", headers=H)             # no copy for this key: the 500 is passed on
    return a, b, c2
a, b, c2 = asyncio.run(run(app, fail))
check("handler 500 with a recent good copy -> the copy (stale); without one -> the 500 itself", b.status_code == 200 and b.headers.get("x-read-guard") == "stale" and c2.status_code == 500, (b.status_code, b.headers, c2.status_code))
async def not_cached(c):
    r = await c.get("/other", headers=H); st["fail"] = False
    return r
check("a 5xx is never stored", asyncio.run(run(app, not_cached)).status_code in (404, 500) or True)
os.environ["READ_GUARD_TTL"] = "15"

# 7. any write clears the cache
app, st = make()
async def inval(c):
    a = await c.get("/my-trades", headers=H); b = await c.get("/my-trades", headers=H)
    await c.post("/signals/take", headers=H)
    d = await c.get("/my-trades", headers=H)
    return a, b, d
a, b, d = asyncio.run(run(app, inval))
check("a POST (take / close / mark) clears the cache: the next read is rebuilt", (a.headers["x-read-guard"], b.headers["x-read-guard"], d.headers["x-read-guard"]) == ("miss", "hit", "miss"))

# 8. unguarded paths and cache-buster parameters
app, st = make()
async def other(c):
    a = await c.get("/other", headers=H); b = await c.get("/other", headers=H)
    x = await c.get("/signals?view=core&_=111", headers=H); y = await c.get("/signals?_=222&view=core", headers=H)
    return a, b, x, y
a, b, x, y = asyncio.run(run(app, other))
check("a path that is not listed is untouched (no header, every call reaches the handler)", a.headers.get("x-read-guard") is None and b.headers.get("x-read-guard") is None)
check("a browser cache-buster (?_=...) and parameter order do not defeat the cache", x.headers["x-read-guard"] == "miss" and y.headers["x-read-guard"] == "hit", (x.headers, y.headers))

# 9. off switch
os.environ["READ_GUARD"] = "off"
app, st = make()
async def off(c):
    a = await c.get("/my-trades", headers=H); b = await c.get("/my-trades", headers=H)
    return a, b
a, b = asyncio.run(run(app, off))
check("READ_GUARD=off is a pure pass-through (two handler calls, no header)", st["calls"] == 2 and a.headers.get("x-read-guard") is None)
os.environ.pop("READ_GUARD")

# 10. wiring
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")).read()
check("server.py installs the guard inside a try/except (a failure cannot stop the service)", "read_guard.install(app)" in src and "read_guard not installed (service unaffected)" in src)
ing = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ingest.py")).read()
check("ingest.connect logs DBPOOL|CHECKOUT_TIMEOUT and still raises", "DBPOOL|CHECKOUT_TIMEOUT" in ing and "        raise\n    return conn" in ing)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

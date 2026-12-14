"""
THE ANALYTICS TOKEN STORE   python test_upstox_token_source.py     (seconds; no network: every HTTP call is a stand-in)
Owner's ruling of 14 Dec 2026 evening (R-66): the engine reads UPSTOX_ANALYTICS_TOKEN from Railway and prefers it; the daily login is the fallback
when the variable is absent or the token is refused; the start-up SURGE|SWITCHES line carries token_source=analytics|daily_login|none.
"""
from __future__ import annotations

import inspect
import logging
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upstox_client as UC

PASS = FAIL = 0
ENV = "UPSTOX_ANALYTICS_TOKEN"
AN = "ANALYTICS-SECRET-aaaa1111bbbb2222"
DAILY = "DAILY-SECRET-cccc3333dddd4444"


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
logging.getLogger("upstox_client").addHandler(cap)
logging.getLogger("upstox_client").setLevel(logging.INFO)


def setenv(value):
    if value is None:
        os.environ.pop(ENV, None)
    else:
        os.environ[ENV] = value


tmp = Path(tempfile.mkdtemp(prefix="tokstore_"))


def store(daily: str | None, name="t.json", expired=False):
    st = UC.TokenStore(tmp / name)
    if daily:
        issued = datetime.now(UC.IST) - (timedelta(days=2) if expired else timedelta(minutes=5))
        st.write(daily, issued_at=issued)
    return st


class R:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body if body is not None else {"status": "success", "data": {}}
        self.text = str(self._body)

    def json(self):
        return self._body


class Session:
    def __init__(self, *statuses_by_token):
        self.calls = []
        self.rules = dict(statuses_by_token)

    def get(self, url, params=None, headers=None, timeout=None):
        bearer = (headers or {}).get("Authorization", "").replace("Bearer ", "")
        self.calls.append((url, bearer))
        return R(self.rules.get(bearer, 200))


class NoLimit:
    def acquire(self):
        return None


def client(st, session):
    c = UC.UpstoxClient(store=st)
    c.limiter = NoLimit()
    c.session = session
    return c


try:
    print("1. the variable: unset or blank means no Analytics Token")
    for v in (None, "", "   ", "\n"):
        setenv(v)
        check(f"analytics_token() is None for {v!r}", UC.analytics_token() is None)
    setenv(f"  {AN}\n")
    check("surrounding whitespace is stripped", UC.analytics_token() == AN)

    print("2. which token valid_token() hands out, and the source name")
    setenv(AN)
    check("set + a valid daily login: the Analytics Token is preferred", store(DAILY, "a.json").valid_token() == AN)
    check("set + no daily login: still the Analytics Token (no daily login needed)", store(None, "b.json").valid_token() == AN)
    check("source is analytics when set (with or without a daily login)", store(DAILY, "c.json").source() == "analytics" and store(None, "d.json").source() == "analytics")
    setenv(None)
    check("unset + a valid daily login: the daily token, source daily_login", store(DAILY, "e.json").valid_token() == DAILY and store(DAILY, "e.json").source() == "daily_login")
    check("unset + an expired daily login: None, source none", store(DAILY, "f.json", expired=True).valid_token() is None and store(DAILY, "f.json", expired=True).source() == "none")
    check("unset + no file: None, source none", store(None, "g.json").valid_token() is None and store(None, "g.json").source() == "none")
    check("daily_token() ignores the variable (it is the fallback path)", (setenv(AN) or store(DAILY, "h.json").daily_token()) == DAILY)
    setenv(AN)
    check("the Analytics Token is never written to the store file", AN not in (tmp / "h.json").read_text() and store(None, "i.json").read() == {})
    check("UpstoxClient.token() returns the Analytics Token when set", client(store(None, "j.json"), Session()).token() == AN)
    setenv(None)
    try:
        client(store(None, "k.json"), Session()).token()
        check("UpstoxClient.token() with nothing raises TokenExpired", False)
    except UC.TokenExpired as exc:
        check("UpstoxClient.token() with nothing raises TokenExpired and names both routes", "Analytics Token" in str(exc) and "03:30" in str(exc))

    print("3. requests: Analytics Token first, daily login only if it is refused")
    setenv(AN)
    sess = Session()
    out = client(store(DAILY, "m.json"), sess)._get("/v3/historical-candle/X/days/1/2026-12-11/2026-12-01")
    check("a normal call sends the Analytics Token as the Bearer, once", sess.calls == [("https://api.upstox.com/v3/historical-candle/X/days/1/2026-12-11/2026-12-01", AN)] and out.get("status") == "success", str(sess.calls))
    check("a normal call logs nothing", cap.lines == [])
    sess = Session((AN, 401))
    out = client(store(DAILY, "n.json"), sess)._get("/v2/market-quote/quotes", {"instrument_key": "k"})
    check("a refused Analytics Token retries this request with the daily token and returns its answer", [b for _, b in sess.calls] == [AN, DAILY] and out.get("status") == "success", str(sess.calls))
    check("one ERROR line names the path, the status and the fallback, and carries no token", len(cap.lines) == 1 and "ANALYTICS_REJECTED" in cap.lines[0] and "status=401" in cap.lines[0] and "fallback=daily_login" in cap.lines[0] and AN not in cap.lines[0] and DAILY not in cap.lines[0], str(cap.lines))
    sess = Session((AN, 403))
    client(store(DAILY, "o.json"), sess)._get("/v2/market-quote/quotes")
    check("the same path is logged once per process", len(cap.lines) == 1, str(cap.lines))
    sess = Session((AN, 403))
    client(store(DAILY, "p.json"), sess)._get("/v3/historical-candle/intraday/X/days/1")
    check("a different path logs its own line", len(cap.lines) == 2 and "intraday" in cap.lines[1], str(cap.lines))
    sess = Session((AN, 401))
    try:
        client(store(None, "q.json"), sess)._get("/v2/fundamentals/X/profile")
        check("refused Analytics Token and no daily login raises TokenExpired", False)
    except UC.TokenExpired as exc:
        check("refused Analytics Token and no daily login raises TokenExpired naming the path", "/v2/fundamentals/X/profile" in str(exc) and "401" in str(exc))
    check("... and says there was no daily login to fall back to", "fallback=none" in cap.lines[-1] and AN not in cap.lines[-1], cap.lines[-1])
    check("... after exactly one call (no retry storm)", len(sess.calls) == 1, str(sess.calls))
    setenv(None)
    sess = Session((DAILY, 401))
    try:
        client(store(DAILY, "r.json"), sess)._get("/v2/market-quote/quotes")
        check("daily-only 401 raises TokenExpired as before", False)
    except UC.TokenExpired:
        check("daily-only 401 raises TokenExpired as before, with no fallback line and one call", len(sess.calls) == 1 and len(cap.lines) == 3, str(cap.lines))

    print("4. the engine still only reads")
    src = inspect.getsource(UC)
    check("the only POST in the client is the OAuth code exchange", src.count(".post(") == 1 and "/v2/login/authorization/token" in src.split(".post(")[1][:200])
    check("the Bearer header is built in one place, _get, from valid_token()/daily_token()", src.count("Bearer") == 2 and "def _get" in src)

    print("5. SURGE|SWITCHES carries token_source")
    try:
        import scheduler
        os.environ["TOKEN_STORE_PATH"] = str(tmp / "sched.json")
        setenv(AN)
        check("_token_source() is analytics when the variable is set", scheduler._token_source() == "analytics")
        setenv(None)
        check("_token_source() is none with neither", scheduler._token_source() == "none")
        UC.TokenStore(tmp / "sched.json").write(DAILY, issued_at=datetime.now(UC.IST) - timedelta(minutes=5))
        check("_token_source() is daily_login with only the daily token", scheduler._token_source() == "daily_login")
        real = UC.TokenStore
        UC.TokenStore = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("store down"))
        try:
            check("a broken store reads as unknown and never raises", scheduler._token_source() == "unknown")
        finally:
            UC.TokenStore = real
        ssrc = inspect.getsource(scheduler.start)
        check("the SURGE|SWITCHES dict includes token_source from _token_source()", '"token_source": _token_source()' in ssrc and ssrc.find('"token_source"') < ssrc.find("surge_token_diag"))
    except ModuleNotFoundError as exc:
        check("scheduler wiring test needs apscheduler", False, str(exc))
finally:
    setenv(None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

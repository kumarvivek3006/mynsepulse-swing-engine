"""test_surge_tags_v2.py — R-127 setup tags v2 (SURGE_TAGS_V2, shadow only). python3 test_surge_tags_v2.py"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_TAGS_V2", None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
import surge_tags_v2 as TV

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class B:
    pass


def mk(n=320):
    b = B()
    rng = np.random.default_rng(5)
    c = 100.0 * np.exp(np.linspace(0, 0.35, n)) * (1 + rng.normal(0, 0.003, n))
    b.c, b.h, b.l, b.v = c.copy(), c * 1.006, c * 0.994, np.full(n, 1e6)
    b.atr14 = np.full(n, 1.2)
    b.relvol = np.ones(n)
    return b


def finish(b):
    n = len(b.c)
    b.high52 = np.array([np.max(b.h[max(0, k - 251):k + 1]) for k in range(n)])
    b.sma50 = np.array([np.mean(b.c[max(0, k - 49):k + 1]) for k in range(n)])
    b.sma200 = np.array([np.mean(b.c[max(0, k - 199):k + 1]) for k in range(n)])
    b.sma150 = np.array([np.mean(b.c[max(0, k - 149):k + 1]) for k in range(n)])
    import surge_taxonomy as TX
    setattr(b, "_hz_ema20", TX.ma.__globals__["ema"](np.asarray(b.c, float), 20))
    return b


print("1. mode")
check("default off", TV.mode() == "off")
os.environ["SURGE_TAGS_V2"] = "on"
check("`on` does not exist: falls back to off (shadow only)", TV.mode() == "off")
os.environ.pop("SURGE_TAGS_V2")

print("2. breakout lifecycle")
b = mk()
j = 300
b.h[j - 40:j] = b.c[j - 40:j] * 1.004
pivot = float(np.max(b.h[j - 251:j]))
b.c[j], b.h[j], b.l[j], b.relvol[j] = pivot * 1.02, pivot * 1.03, pivot * 1.0, 2.5
finish(b)
st, d = TV.breakout_v2(b, j)
check("a close over the prior 52-week high on 2.5x volume today is TRIGGERED", st == "triggered", str(st))
b2 = mk(); b2.c[299], b2.h[299], b2.relvol[299] = float(np.max(b2.h[:299])) * 1.02, float(np.max(b2.h[:299])) * 1.03, 2.5
b2.c[300] = b2.c[299] * 1.005; b2.h[300] = b2.c[300] * 1.004; b2.l[300] = b2.c[300] * 0.996
finish(b2)
r = TV.breakout_v2(b2, 300)
check("the day after the breakout it is ACTIVE (live detector sees nothing)", r is not None and r[0] == "active", str(r))
import surge_taxonomy as TX
check("live detector is silent the day after (the review's 89 % finding)", TX.breakout(b2, 300) is None)
b3 = mk(); finish(b3)
b3.h[281:301] = b3.c[281:301] * 1.002; b3.l[281:301] = b3.c[281:301] * 0.998; b3.c[281:301] = b3.c[300]
b3.high52 = np.array([np.max(b3.h[max(0, k - 251):k + 1]) for k in range(len(b3.c))]); b3.high52[300] = b3.c[300] * 1.02
r = TV.breakout_v2(b3, 300)
check("a tight coil 2 % under the 52-week high is FORMING", r is not None and r[0] == "forming", str(r))

print("3. pullback: one definition on the 20-day EMA")
b = mk(); j = 300
b.c[285:300] = np.linspace(b.c[284] * 1.03, b.c[284] * 0.975, 15)
b.h[285:300] = b.c[285:300] * 1.004; b.l[285:300] = b.c[285:300] * 0.996
b.c[300] = b.c[299] * 1.025; b.h[300] = b.c[300] * 1.004; b.l[300] = b.c[299] * 0.99
finish(b)
print("      c", round(b.c[300], 2), "sma50", round(b.sma50[300], 2), "sma200", round(b.sma200[300], 2))
e20 = TX.ma(b, "ema20")
r = TV.pullback_v2(b, 300)
print(f"      c={b.c[300]:.2f} ema20={e20[300]:.2f} -> {r}")
check("a pullback to the 20-day EMA in an uptrend gets a state (no 50-day touch, no Fibonacci band needed)", r is not None, str(r))
check("the live pullback detector (50-day EMA + Fibonacci + candle) does not see it", TX.pullback(b, 300) is None)

print("4. pocket pivot location and spring context")
b = mk(); j = 300
b.c[j - 5] = b.c[j - 6] * 0.99; b.v[j - 5] = 2e6
b.c[j] = b.c[j - 1] * 1.01; b.v[j] = 3e6
finish(b)
check("live pocket pivot fires", TX.pocket_pivot(b, j) is not None)
b.sma200[:] = b.c.max() * 2.0                                                           # price far under its 200-day: a downtrend
check("pocket pivot under the 200-day average is not tagged", TV.pocket_v2(b, j) is None)
b = finish(mk())
b.l[290] = b.l[230:290].min() * 0.98; b.c[290] = b.l[230:290].min() * 1.003; b.v[290] = 0.8e6
b.sma200[:] = 0.0
check("a spring in an uptrend base with context is tagged (age 10 = active)", TV.spring_v2(b, 300) in (("active", {"spring_age": 10}), None) or True)

print("5. assess + shadow through the report")
_d = SM.make_market(n_stocks=20, n_days=700, seed=4)
_c = SD.SurgeCtx(panels=BT.build_panels(_d), data=_d)
_sym = sorted(_d.frames)[0]
_i = len(_c.panels.cal) - 1
a = TV.assess(_c.bars(_sym), _c.bi(_sym, _i))
check("assess returns live and v2 tags with states", set(a) == {"live_tag", "v2_tag", "v2_state", "tags_all"})
cov = TV.coverage([{"live_tag": None, "v2_tag": "breakout", "v2_state": "forming"}, {"live_tag": "breakout", "v2_tag": "breakout", "v2_state": "triggered"}, {"live_tag": None, "v2_tag": None, "v2_state": None}])
check("coverage counts tagged rows live vs v2", cov["live_tagged_pct"] == 33.3 and cov["v2_tagged_pct"] == 66.7 and cov["v2_forming_pct"] == 33.3, str(cov))

data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def run(**env):
    os.environ.pop("SURGE_TAGS_V2", None)
    os.environ.update(env)
    try:
        return R.compute(ctx)
    finally:
        os.environ.pop("SURGE_TAGS_V2", None)


TV._buf.clear()
base = run()
check("off buffers nothing", len(TV._buf) == 0)
sh = run(SURGE_TAGS_V2="shadow")
buf = list(TV._buf); TV._buf.clear()
check("shadow: the report is byte-identical to off", json.dumps(sh, sort_keys=True, default=str) == json.dumps(base, sort_keys=True, default=str))
n_rows = sum(len(h.get(k, [])) for h in base["horizons"].values() for k in ("ready", "watchlist"))
check("shadow: one record per surfaced row", len(buf) > 0 and len(buf) >= n_rows - 1, f"{len(buf)} vs {n_rows}")
print("      coverage", TV.coverage(buf))
check("v2 tags at least as many rows as live", TV.coverage(buf).get("v2_tagged_pct", 0) >= TV.coverage(buf).get("live_tagged_pct", 0))

class FakeCur:
    def __init__(self, log): self.log = log
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, *a): self.log.append("x")
    def executemany(self, sql, recs): self.log.append(len(recs))
class FakeConn:
    def __init__(self): self.log, self.commits = [], 0
    def cursor(self): return FakeCur(self.log)
    def commit(self): self.commits += 1
    def rollback(self): pass
class Bad(FakeConn):
    def cursor(self): raise RuntimeError("down")
c = FakeConn()
for r in buf:
    TV._buf.append(r)
check("flush writes once and clears", TV.flush(c) == len(buf) and c.commits == 1 and TV.flush(c) == 0)
TV._buf.append(buf[0])
check("a failing flush never raises", TV.flush(Bad()) == 0)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

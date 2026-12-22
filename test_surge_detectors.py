"""test_surge_detectors.py — R-131 parallel detectors: textbook cases, near misses, no look-ahead, shadow store. python3 test_surge_detectors.py"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_detectors as D
for k in D.DETECTORS.values():
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_features as F
import e2_synthmarket as SM
import surge_data as SD

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print(f"  {'ok   ' if cond else 'FAIL '} {name}  {'' if cond else detail}")


def frame(c, rng=0.012, v=None, o=None, h=None, l=None):
    c = np.asarray(c, float)
    n = len(c)
    o = np.r_[c[0], c[:-1]] if o is None else o
    h = np.maximum(o, c) * (1 + rng / 2) if h is None else h
    l = np.minimum(o, c) * (1 - rng / 2) if l is None else l
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": np.full(n, 1e6) if v is None else v}, index=pd.bdate_range("2023-01-02", periods=n))


def bars(df):
    return F.compute_features("T", df.rename_axis("trade_date").reset_index())


print("1. switches and targets")
check("all off by default; `on` does not exist", D.active({}) == [] and D.mode("spring", {"SURGE_DET_SPRING": "on"}) == "off" and D.active({"SURGE_DET_EVENT": "shadow"}) == ["event"])
t = D.targets(100, 90, 108, "x", 112)
check("a structural target under 1.5R is raised to the floor and says so; an extension under T1 is not used for T2", t["t1"] == 115 and "floor" in t["t1_basis"] and t["t2"] == 130, str(t))
t = D.targets(100, 90, 120, "swing", 125)
check("a structural target over 1.5R is kept; T2 is the lower of 3R and the extension", t["t1"] == 120 and t["t1_basis"] == "swing" and t["t2"] == 125, str(t))

print("2. breakout (armed under the pivot)")
up = np.linspace(100, 200, 300)
base = 200 - 12 * np.sin(np.linspace(0, np.pi, 40)) ; base[-12:] = np.linspace(196, 198, 12)
c = np.r_[up, base]
v = np.r_[np.full(300, 1.5e6), np.full(40, 0.8e6)]
rg = np.r_[np.full(320, 0.02), np.full(20, 0.008)]
df = frame(c, rg, v)
b, j = bars(df), len(c) - 1
x = D.breakout(b, j, 90.0)
check("textbook base: ARMED before the break, buy-stop 0.25 % over the pivot, order valid 3 sessions", x is not None and b.c[j] < x["pivot"] and abs(x["entry"] - x["pivot"] * 1.0025) < 0.02 and x["arm_expiry"] == 3, str(x))
if x:
    check("stop = base low - 1.5 ATR, T1 at least 1.5R", abs(x["stop"] - (x["base_low"] - 1.5 * b.atr14[j])) < 0.02 and x["rr_t1"] >= 1.5 and x["t2"] > x["t1"])
    check("confidence is the mean of its breakdown and is marked provisional", abs(x["confidence"] - np.mean([q["score"] for q in x["confidence_breakdown"].values()])) < 0.06 and x["confidence_status"] == "provisional")
c2 = c.copy(); c2[-1] = 188
check("more than 3 % under the pivot: no order", D.breakout(bars(frame(c2, rg, v)), j) is None)
check("no dry-up: no order", D.breakout(bars(frame(c, rg, np.r_[np.full(330, 1e6), np.full(10, 2e6)])), j) is None)

print("3. pullback (20-day EMA reclaim)")
dip = np.array([200, 199.5, 199, 198.5, 193, 191]); c = np.r_[np.linspace(100, 201, 300), dip, 199]
b, j = bars(frame(c)), len(c) - 1
x = D.pullback(b, j)
check("a dip under the EMA reclaimed today", x is not None and b.c[j - 1] <= b.ema20[j - 1] and b.c[j] > b.ema20[j], str(x))
if x:
    check("entry over the reclaim high, stop = pullback low - 0.75 ATR, valid 2 sessions", abs(x["entry"] - b.h[j] * 1.0025) < 0.02 and abs(x["stop"] - (x["pullback_low"] - 0.75 * b.atr14[j])) < 0.02 and x["arm_expiry"] == 2)
c2 = np.r_[c, 200.5]
check("the day after the reclaim is not a second signal", D.pullback(bars(frame(c2)), j + 1) is None)
c3 = np.r_[np.linspace(100, 201, 300), dip, 191, 191, 191, 199]
check("under the EMA for more than 3 sessions: no signal", D.pullback(bars(frame(c3)), len(c3) - 1) is None)

c4 = np.r_[np.linspace(100, 201, 300), [200, 199, 197, 195.5, 180, 178], 199]
check("a dip far deeper than the 38-62 % band and 3 ATR: no signal", D.pullback(bars(frame(c4)), len(c4) - 1) is None)

print("4. spring")
rs_ = np.random.default_rng(2)
c = np.r_[np.linspace(98, 100, 260), 100 + 3 * np.sin(np.linspace(0, 6 * np.pi, 90))]; c[-4:] = [98.5, 97.6, 97.2, 98.6]
df = frame(c, 0.012)
sup = df["low"].iloc[-62:-2].min()
df.iloc[-2, df.columns.get_loc("low")] = sup * 0.985; df.iloc[-2, df.columns.get_loc("close")] = sup * 0.995
df.iloc[-1, df.columns.get_loc("close")] = sup * 1.012; df.iloc[-1, df.columns.get_loc("high")] = sup * 1.015; df.iloc[-1, df.columns.get_loc("volume")] = 2.2e6
b, j = bars(df), len(df) - 1
x = D.spring(b, j)
check("a shallow undercut reclaimed on 2x volume in a flat (Stage 1) base", x is not None and x["stage"] in (1, 2), str(x))
if x:
    check("stop = spring low - 1 ATR; 5-session order; long horizon", abs(x["stop"] - (x["spring_low"] - b.atr14[j])) < 0.02 and x["ref_level"] == x["spring_low"] and x["arm_expiry"] == 5 and x["natural_horizon"] == 250)
d2 = df.copy(); d2.iloc[-2, d2.columns.get_loc("low")] = sup * 0.80
check("a 20 % undercut is not a spring", D.spring(bars(d2), j) is None)
d3 = df.copy(); d3.iloc[-1, d3.columns.get_loc("volume")] = 1e6
check("no volume on the reclaim: not a spring", D.spring(bars(d3), j) is None)
c4 = np.r_[np.linspace(300, 100, 260), c[260:]]; d4 = frame(c4); d4.iloc[-2:] = df.iloc[-2:].values
check("a bounce under a falling 200-day average is not a spring", D.spring(bars(d4), j) is None)

print("5. pocket pivot")
c = np.r_[np.linspace(100, 200, 330), 199, 198.5, 199.5, 199, 202]
df = frame(c, 0.01); df.iloc[-1, df.columns.get_loc("volume")] = 2e6; df.iloc[-1, df.columns.get_loc("high")] = 202.2; df.iloc[-1, df.columns.get_loc("low")] = 198.5
b, j = bars(df), len(df) - 1
x = D.pocket_pivot(b, j)
check("volume over the biggest down-day at the 52-week high, close at the top of the day", x is not None and x["location"] == "52-week high" and x["clv"] > 0.5, str(x))
d2 = df.copy(); d2.iloc[-1, d2.columns.get_loc("high")] = 206.0
check("a close in the middle of the day (CLV under +0.50) is rejected", D.pocket_pivot(bars(d2), j) is None)
d3 = df.copy(); d3.iloc[-40, d3.columns.get_loc("high")] = 260.0
check("no location (far from the 52-week high, wide base): rejected", D.pocket_pivot(bars(d3), j) is None)

print("6. event")
c = np.r_[np.full(300, 100.0) + rs_.normal(0, 0.4, 300), 108]
df = frame(c); n = len(df) - 1
for col, val in (("open", 105.5), ("high", 108.5), ("low", 105.0), ("close", 108.0), ("volume", 6e6)):
    df.iloc[n, df.columns.get_loc(col)] = val
x = D.event(bars(df), n)
check("gap over 4 % and volume over 5x", x is not None and x["max_fill"] == 113.4 and x["exit_rules"]["time_stop_sessions"] == 20, str(x))
d2 = df.copy(); d2.iloc[n, d2.columns.get_loc("volume")] = 2e6
d3 = df.copy(); d3.iloc[n, d3.columns.get_loc("open")] = 101.0
check("gap without volume, and volume without a gap, are both rejected", D.event(bars(d2), n) is None and D.event(bars(d3), n) is None)

print("7. no look-ahead, scan and store")
data = SM.make_market(n_stocks=60, n_days=700, seed=5)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
D.MIN_TURNOVER_CR = 0.0
same = tot = 0
for s in sorted(data.frames)[:40]:
    full = ctx.bars(s)
    for q in range(400, full.n - 1, 37):
        cut = F.compute_features(s, data.frames[s].iloc[:q + 1])
        for f in D.FN.values():
            tot += 1; same += f(full, q) == f(cut, q)
check("every detector gives the same answer with the future removed", same == tot, f"{same}/{tot}")
hits = [i for i in range(400, len(ctx.panels.cal), 5) if D.scan(ctx, i, list(D.FN))]
check("no candidate carries a failed-setup exit: the structural stop only", all(r["exit_rules"]["failed_setup"] is None and "fail_level" not in r["exit_rules"] and r["exit_rules"]["stop"] == r["stop"] for i in hits for r in D.scan(ctx, i, list(D.FN))))
check("scan finds candidates with valid geometry", bool(hits) and all(r["stop"] < r["entry"] < r["t1"] and (r["t2"] is None or r["t2"] > r["t1"]) and r["rr_t1"] >= 1.49 for i in hits for r in D.scan(ctx, i, list(D.FN))), str(len(hits)))


class Cur:
    def __init__(s, g): s.g = g
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, *a): s.g.append(q.strip().split()[0])
    def executemany(s, q, r): s.g.append(len(r))


class Conn:
    def __init__(s, bad=False): s.g, s.bad, s.commits = [], bad, 0
    def cursor(s):
        if s.bad: raise RuntimeError("down")
        return Cur(s.g)
    def commit(s): s.commits += 1
    def rollback(s): s.g.append("rb")


cn = Conn()
check("off: no scan, no write", D.run_shadow(ctx, cn) == 0 and cn.g == [])
os.environ.update({k: "shadow" for k in D.DETECTORS.values()})
real = D.scan
D.scan = lambda c, i, n: real(c, hits[0], n)
cn = Conn()
check("shadow: creates the table, replaces the day and writes once", D.run_shadow(ctx, cn) > 0 and cn.commits == 1 and cn.g[:2] == ["create", "delete"], str(cn.g))
check("a failing database never raises", D.run_shadow(ctx, Conn(True)) == 0)


class RCur(Cur):
    def __init__(s, rows): s.rows, s.n = rows, 0
    def execute(s, q, *a): s.n += 1
    def fetchone(s): return (("surge_detector_signals",) if s.rows is not None else (None,))
    def fetchall(s): return s.rows


class RConn:
    def __init__(s, rows): s.c = RCur(rows)
    def cursor(s): return s.c


r = D.read_signals(RConn(None))
check("read: a missing table is an empty answer", r["signals"] == [] and r["as_of"] is None and set(r["detectors"]) == set(D.DETECTORS) and r["validated"] == [])
import datetime as _dt
r = D.read_signals(RConn([(_dt.date(2026, 12, 23), "AAA", "spring", 250, "ARMED", 5, 10.0, 9.0, 11.5, 12.0, 10.0, 1.5, 60.0, "IT", {"spring_low": 9.2})]))
check("read: rows carry the detail fields and a string date", r["as_of"] == "2026-12-23" and r["signals"][0]["spring_low"] == 9.2 and "detail" not in r["signals"][0])
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

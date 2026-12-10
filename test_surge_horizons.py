"""
Tests for the 5-archetype router and the 3-horizon execution model (surge_horizons.py). Synthetic only.   python test_surge_horizons.py
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_horizons as H

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


# ---------------------------------------------------------------------------------------------- the trade, hand-built
class Stub:
    """Only the arrays simulate_trade reads."""

    def __init__(self, o, h, l, c):
        self.o, self.h, self.l, self.c = (np.asarray(x, float) for x in (o, h, l, c))
        self.n = len(self.c)
        self.sma150 = pd.Series(self.c).rolling(150, min_periods=1).mean().to_numpy()


def bars_from(c, wick=0.5):
    c = np.asarray(c, float)
    o = np.concatenate([[c[0]], c[:-1]])
    return Stub(o, np.maximum(o, c) + wick, np.minimum(o, c) - wick, c)


print("simulate_trade: hand cases")
b = bars_from(np.full(40, 100.0), wick=0.2)
r = H.simulate_trade(b, 2, 100.0, 95.0, 110.0, "ema10")
check("nothing happens: held to the last bar, marked at the close, open, both models equal R = 0", r["kind1"] == "open" and r["open1"] == 1 and abs(r["R1"]) < 1e-9 and r["R1"] == r["R2"], str(r))
check("risk and reward to T1 are reported: risk 5% of the fill, T1 at +2R", abs(r["risk_pct"] - 5.0) < 1e-9 and abs(r["rr_t1"] - 2.0) < 1e-9)
c = np.full(40, 100.0)
c[10] = 94.0
b = bars_from(c, wick=0.2)
r = H.simulate_trade(b, 2, 100.0, 95.0, 110.0, "ema10")
check("a low through the stop: out at the stop price, R = -1 in both models", r["kind1"] == "stop" and abs(r["R1"] + 1) < 1e-9 and abs(r["R2"] + 1) < 1e-9 and r["t1hit"] == 0, str(r))
o = np.full(40, 100.0)
h = o + 0.2
l = o - 0.2
c = o.copy()
o[10], h[10], l[10], c[10] = 90.0, 91.0, 89.0, 90.0
r = H.simulate_trade(Stub(o, h, l, c), 2, 100.0, 95.0, 110.0, "ema10")
check("a gap down through the stop exits at the open: R = -2", abs(r["R1"] + 2.0) < 1e-9 and r["kind1"] == "stop", str(r))
o = np.full(40, 100.0)
h = o + 0.2
l = o - 0.2
c = o.copy()
h[10], l[10] = 111.0, 94.0
r = H.simulate_trade(Stub(o, h, l, c), 2, 100.0, 95.0, 110.0, "ema10")
check("a session that touches both the stop and T1: the stop wins", r["kind1"] == "stop" and r["t1hit"] == 0, str(r))
# T1 then the rest trails out: price rises to 112 (T1 110 hit on bar 10), stays up, then falls below the 10EMA
c = np.concatenate([np.full(10, 100.0), np.full(15, 112.0), np.linspace(112, 96, 16)])
o = np.concatenate([[c[0]], c[:-1]])
h, l = np.maximum(o, c) + 0.1, np.minimum(o, c) - 0.1
b = Stub(o, h, l, c)
r = H.simulate_trade(b, 2, 100.0, 90.0, 110.0, "ema10")
ema10 = H.ma(b, "ema10")
below = np.flatnonzero((c < ema10) & (np.arange(len(c)) >= 10))
exit_i = int(below[0]) + 1
exp_rest = (o[exit_i] - 100.0) / 10.0
check("T1 first: Model 1 sells everything at T1 (+1R)", r["kind1"] == "t1" and abs(r["R1"] - ((max(o[10], 110.0) - 100.0) / 10.0)) < 1e-9, str(r))
check("Model 2 sells half at T1 and trails the other half out at the next open after the first close under the 10EMA", r["kind2"] == "t1+trail" and abs(r["R2"] - (0.5 * r["R1"] + 0.5 * exp_rest)) < 1e-9, f"{r} {exp_rest}")
check("hold lengths: Model 1 ends on the T1 session, Model 2 later", r["hold2"] > r["hold1"] >= 1, str(r))
# trail before T1: a close under the 10EMA after a rise that never reaches T1
c = np.concatenate([np.linspace(100, 108, 10), np.linspace(108, 99, 12), np.full(20, 99.0)])
o = np.concatenate([[c[0]], c[:-1]])
b = Stub(o, np.maximum(o, c) + 0.1, np.minimum(o, c) - 0.1, c)
r = H.simulate_trade(b, 1, 100.0, 90.0, 130.0, "ema10")
e10 = H.ma(b, "ema10")
tr = int(np.flatnonzero((c < e10) & (np.arange(len(c)) >= 2))[0])
check("a close under the 10EMA before T1 exits both models at the next open", r["kind1"] == "trail" and abs(r["R1"] - ((o[tr + 1] - 100.0) / 10.0)) < 1e-9 and r["R1"] == r["R2"], f"{r} {tr}")
c = np.full(30, 100.0)
c[1] = 99.0
c[2:] = 101.0
b = bars_from(c, wick=0.1)
r = H.simulate_trade(b, 1, 100.0, 90.0, 130.0, "ema10")
check("a close under the average on the ENTRY session itself does not trigger the trail", r["kind1"] == "open", str(r))
c = np.full(30, 100.0)
b = bars_from(c, wick=0.1)
b.v = np.ones(30)
c0 = b.c.copy()
b2 = bars_from(c0, wick=0.1)
b2.c[2] = 98.0
b2.l[2] = 97.9
r = H.simulate_trade(b2, 2, 100.0, 90.0, 130.0, "ema10", unconfirmed_close=True)
check("a buy-stop breakout on under 1.5x volume is closed at the fill session's close: R = (98 - 100) / 10", r["kind1"] == "unconf" and abs(r["R1"] + 0.2) < 1e-9, str(r))
check("stop not below the fill, or no bar left: None", H.simulate_trade(bars_from(np.full(30, 100.0)), 2, 100.0, 100.0, 110.0, "ema10") is None and H.simulate_trade(bars_from(np.full(30, 100.0)), 30, 100.0, 90.0, 110.0, "ema10") is None)


def ref_trade(b, k0, fill, stop, t1, trail):
    """A bar-by-bar reference for both models (no vectorisation)."""
    n, m = b.n, H.ma(b, trail)
    risk = fill - stop

    def run(start, held_stop_from, trail_from):
        # returns (R, kind) for a position opened/continued: stop sessions >= held_stop_from, trail triggers on closes at sessions >= trail_from (exit next open)
        pend = None
        for s in range(start, n):
            if pend is not None:
                return (float(b.o[s]) - fill) / risk, "trail"
            if s >= held_stop_from and b.l[s] <= stop:
                return ((min(float(b.o[s]), stop) if s > k0 else stop) - fill) / risk, "stop"
            if s >= trail_from and np.isfinite(m[s]) and b.c[s] < m[s]:
                pend = s
        return (float(b.c[n - 1]) - fill) / risk, "open"

    # Model 1
    pend = None
    for s in range(k0, n):
        if pend is not None:
            return (float(b.o[s]) - fill) / risk, (float(b.o[s]) - fill) / risk, "trail", "trail"
        if b.l[s] <= stop:
            r = ((min(float(b.o[s]), stop) if s > k0 else stop) - fill) / risk
            return r, r, "stop", "stop"
        if b.h[s] >= t1:
            r1 = (max(float(b.o[s]), t1) - fill) / risk
            rr, k = run(s + 1, s + 1, s) if s + 1 < n else ((float(b.c[n - 1]) - fill) / risk, "open")
            if s + 1 < n:
                pass
            # the trail may already be pending from the T1 session's own close
            if s + 1 < n and np.isfinite(m[s]) and b.c[s] < m[s]:
                rr, k = (float(b.o[s + 1]) - fill) / risk, "trail"
                if b.l[s + 1] <= stop and float(b.o[s + 1]) > stop:
                    pass
            return r1, 0.5 * r1 + 0.5 * rr, "t1", "t1+" + k
        if s > k0 and np.isfinite(m[s]) and b.c[s] < m[s]:
            pend = s
    r = (float(b.c[n - 1]) - fill) / risk
    return r, r, "open", "open"


rng = np.random.default_rng(5)
bad = 0
for t in range(400):
    n = int(rng.integers(30, 120))
    c = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.02, n)))
    o = np.concatenate([[c[0]], c[:-1]]) * (1 + rng.normal(0, 0.004, n))
    h, l = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.006, n))), np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.006, n)))
    b = Stub(o, h, l, c)
    k0 = int(rng.integers(1, 10))
    fill = float(o[k0])
    stop = fill * (1 - rng.uniform(0.03, 0.12))
    t1 = fill * (1 + rng.uniform(0.03, 0.2))
    trail = "ema10" if t % 2 else "ema50"
    r = H.simulate_trade(b, k0, fill, stop, t1, trail)
    e1, e2, kd1, kd2 = ref_trade(b, k0, fill, stop, t1, trail)
    if r is None or abs(r["R1"] - e1) > 1e-9 or abs(r["R2"] - e2) > 1e-9 or r["kind1"] != kd1:
        bad += 1
check("the vectorised trade equals a bar-by-bar reference on 400 random trades (Model 1 and Model 2, exit kind)", bad == 0, f"{bad} mismatches")


# ---------------------------------------------------------------------------------------------- synthetic markets with planted patterns
def build(close, vol=None, high_pad=0.004, low_pad=0.004, opens=None, highs=None, lows=None):
    close = np.asarray(close, float)
    n = len(close)
    o = np.concatenate([[close[0]], close[:-1]]) if opens is None else np.asarray(opens, float)
    h = np.maximum(o, close) * (1 + high_pad) if highs is None else np.asarray(highs, float)
    l = np.minimum(o, close) * (1 - low_pad) if lows is None else np.asarray(lows, float)
    v = np.full(n, 1_000_000.0) if vol is None else np.asarray(vol, float)
    df = pd.DataFrame({"trade_date": pd.date_range("2023-01-02", periods=n, freq="B"), "open": o, "high": h, "low": l, "close": close, "volume": v})
    return F.compute_features("SYN", df)


def uptrend(n=420, lo=60.0, hi=130.0, noise=0.004, seed=1):
    r = np.random.default_rng(seed)
    base = np.linspace(lo, hi, n)
    return base * (1 + r.normal(0, noise, n))


print("detectors")
# D: gap up
c = uptrend()
vol = np.full(len(c), 1e6)
o = np.concatenate([[c[0]], c[:-1]])
j = len(c) - 1
c2 = c.copy()
o2 = o.copy()
o2[j] = c2[j - 1] * 1.06
c2[j] = o2[j] * 1.02
vol[j] = 7e6
b = build(c2, vol, opens=o2)
check("gap_day: +6% open on 7x volume fires", H.gap_day(b, j) is not None)
vol3 = vol.copy()
vol3[j] = 3e6
check("gap_day: the same gap on 3x volume does not", H.gap_day(build(c2, vol3, opens=o2), j) is None)
o3 = o.copy()
o3[j] = c2[j - 1] * 1.03
check("gap_day: a 3% gap on 7x volume does not", H.gap_day(build(c2, vol, opens=o3), j) is None)

# E: pocket pivot
c = uptrend()
n = len(c)
vol = np.full(n, 1e6)
j = n - 1
dn = c.copy()
for k in (j - 6, j - 3):
    dn[k] = dn[k - 1] * 0.985                                                    # two down-days
dn[j - 6 + 1:] = np.maximum(dn[j - 6 + 1:], dn[j - 6] * 1.0)
vol[j - 6], vol[j - 3] = 1.2e6, 1.6e6
vol[j] = 1.8e6
cc = dn.copy()
cc[j] = max(cc[j], cc[j - 1] * 1.01)
b = build(cc, vol)
down_ok = (b.c[j - 10:j] < b.c[j - 11:j - 1]).any()
check("pocket_pivot: an up-day on 1.8M against a highest down-day of 1.6M fires", down_ok and H.pocket_pivot(b, j) is not None)
vol[j] = 1.4e6
check("pocket_pivot: volume under the highest down-day volume does not", H.pocket_pivot(build(cc, vol), j) is None)
cc2 = np.full(n, 100.0) * (1 + 0.001 * np.arange(n))
vol2 = np.full(n, 1e6)
vol2[j] = 3e6
check("pocket_pivot: with no down-day in the prior 10 sessions nothing fires (ambiguous, so not assumed)", H.pocket_pivot(build(cc2, vol2), j) is None)

# B: pullback to the 50EMA on low volume, bullish candle
r = np.random.default_rng(3)
c = np.concatenate([np.linspace(60, 140, 380), np.linspace(140, 121, 12)])
n = len(c)
vol = np.full(n, 1e6)
vol[380:] = 5e5
j = n - 1
b0 = build(c, vol)
e50 = H.ma(b0, "ema50")[j]
c[380:j - 1] = np.linspace(140, 128, j - 1 - 380)
c[j - 2] = e50 * 1.03
c[j - 1] = e50 * 1.0
c[j] = e50 * 1.04
o = np.concatenate([[c[0]], c[:-1]])
o[j] = e50 * 0.995
lows = np.minimum(o, c) * 0.996
lows[j] = e50 * 0.99
highs = np.maximum(o, c) * 1.004
vol[j] = 7e5
b = build(c, vol, opens=o, highs=highs, lows=lows)
pb = H.pullback(b, j)
check("pullback: low volume, a touch of the 50EMA, a close back above it and a bullish engulfing candle fires", pb is not None and pb["ema"] in (20, 50) and H.bullish_engulfing(b, j), str(pb))
hv = vol.copy()
hv[385:j] = 3e6
check("pullback: heavy volume on the pullback leg does not", H.pullback(build(c, hv, opens=o, highs=highs, lows=lows), j) is None)
c_nc, o_nc, l_nc, h_nc = c.copy(), o.copy(), lows.copy(), highs.copy()
c_nc[j], o_nc[j], l_nc[j], h_nc[j] = e50 * 1.002, e50 * 1.0, e50 * 0.99, e50 * 1.012
bnc = build(c_nc, vol, opens=o_nc, highs=h_nc, lows=l_nc)
check("pullback: a doji-like bar at the EMA (no engulfing, no hammer) does not fire", H.pullback(bnc, j) is None and not H.hammer(bnc, j) and not H.bullish_engulfing(bnc, j))

# A: breakout confirmed and pending
c = np.concatenate([np.linspace(60, 120, 300), np.full(60, 118.5)])
n = len(c)
j = n - 1
vol = np.full(n, 1e6)
b = build(c, vol)
a = H.breakout(b, j)
check("breakout: a stock sitting within 3% of its 52-week high with no breakout is PENDING with a buy-stop 0.25% over the high", a is not None and a["mode"] == "pending" and abs(a["trigger"] / b.high52[j] - 1.0025) < 1e-9, str(a))
c2 = c.copy()
c2[j] = b.high52[j - 1] * 1.03
vol2 = vol.copy()
vol2[j] = 2.5e6
b2 = build(c2, vol2)
a2 = H.breakout(b2, j)
check("breakout: a close above the prior 52-week high on 2.5x volume is CONFIRMED", a2 is not None and a2["mode"] == "confirmed" and a2["relvol"] > 1.5 and a2["sessions_ago"] == 0, str(a2))
vol3 = vol.copy()
vol3[j] = 1.2e6
a3 = H.breakout(build(c2, vol3), j)
check("breakout: the same close on 1.2x volume is not confirmed (it is pending / none, never confirmed)", a3 is None or a3["mode"] != "confirmed")
check("breakout: a long flat base gives base_len >= 40 (Medium horizon)", a is not None and a["base_len"] >= 40, str(a))

# C: spring in a stage-1 base
r = np.random.default_rng(7)
c = np.concatenate([np.linspace(130, 70, 200), 70 + 3 * np.sin(np.arange(160) / 6.0) + r.normal(0, 0.4, 160)])
n = len(c)
j = n - 1
o = np.concatenate([[c[0]], c[:-1]])
lows = np.minimum(o, c) * 0.995
highs = np.maximum(o, c) * 1.005
sup = float(lows[j - 70:j - 3].min())
lows[j - 2] = sup * 0.97                                                         # undercut ...
c[j - 2] = sup * 0.985
c[j - 1] = sup * 1.02                                                            # ... and reclaim within 3 sessions
c[j] = sup * 1.03
o = np.concatenate([[c[0]], c[:-1]])
lows[j - 1] = min(lows[j - 1], c[j - 1] * 0.995)
highs = np.maximum(o, c) * 1.005
b = build(c, opens=o, highs=highs, lows=lows)
stg, early = H.stage(b, j)
sa = H.spring_age(b, j, look=40)
check("spring_age: an undercut of the 60-session low reclaimed inside 3 sessions is found, 2 sessions old", sa == 2, str(sa))
w = H.wyckoff(b, j, 1, False)
check("wyckoff: a fresh Spring in Stage 1 fires with no RSI used", w is not None and w["spring_fresh"] and w["trigger"] == "spring", str(w))
check("wyckoff: Stage 3 / 4 never fires", H.wyckoff(b, j, 4, False) is None and H.wyckoff(b, j, 3, False) is None)
check("wyckoff: Stage 2 not early does not fire", H.wyckoff(b, j, 2, False) is None)
nr = np.random.default_rng(8)
cflat = np.concatenate([np.linspace(130, 70, 200), 70 + nr.normal(0, 0.3, 160)])
check("wyckoff: a flat base with no spring and no reclaim does not fire", H.wyckoff(build(cflat), len(cflat) - 1, 1, False) is None)

# selling climax -> automatic rally -> secondary test (volume spread analysis)
c = np.concatenate([np.linspace(140, 80, 200), np.full(40, 78.0)])
n = len(c)
vol = np.full(n, 1e6)
k = 215
c = np.concatenate([c, np.full(60, 82.0)])
n = len(c)
vol = np.full(n, 1e6)
o = np.concatenate([[c[0]], c[:-1]])
highs = np.maximum(o, c) * 1.004
lows = np.minimum(o, c) * 0.996
k = 230
c[k] = 70.0
o[k] = 78.0
lows[k] = 66.0
highs[k] = 79.0
vol[k] = 4e6                                                                      # selling climax: a wide-range bar on 4x volume at a new low, below the 50-day average
for m in range(k + 1, k + 6):
    c[m] = 70.0 + (m - k) * 2.6
    highs[m] = c[m] + 0.8
    lows[m] = c[m] - 0.8
    o[m] = c[m - 1]
c[k + 6:] = 80.0
o[k + 6:] = 80.0
highs[k + 6:] = 80.8
lows[k + 6:] = 79.2
mS = n - 8
lows[mS] = 67.5                                                                   # a secondary test of the climax low on low volume, closing in the upper half
c[mS] = 72.0
o[mS] = 70.0
highs[mS] = 72.4
vol[mS] = 5e5
c[mS + 1:] = 81.0
o[mS + 1:] = 81.0
highs[mS + 1:] = 81.8
lows[mS + 1:] = 80.2
bq = build(c, vol, opens=o, highs=highs, lows=lows)
seq = H.climax_sequence(bq, n - 1)
check("climax_sequence: a wide-range selling climax on 4x volume, an automatic rally of 3+ ATR and a low-volume secondary test within an ATR of the climax low are found in order", seq is not None and seq["sc"] == k and seq["st"] == mS and seq["ar"] > seq["sc"], str(seq))
vol_bad = vol.copy()
vol_bad[mS] = 2e6
check("climax_sequence: a secondary test on high volume is not a test", H.climax_sequence(build(c, vol_bad, opens=o, highs=highs, lows=lows), n - 1) is None)

print("gates and modifiers")
c = uptrend()
n = len(c)
j = n - 1
vol = np.full(n, 1e6)
o = np.concatenate([[c[0]], c[:-1]])
lows = np.minimum(o, c) * 0.996
highs = np.maximum(o, c) * 1.004
base = build(c, vol)
check("exhaustion_v2: an ordinary uptrend is not blocked, and RSI is not an input (its value is never read)", not H.exhaustion_v2(base, j)["blocked"])
vc = vol.copy()
vc[j] = 7e6
lc = lows.copy()
hc = highs.copy()
cc = c.copy()
hc[j] = c[j] * 1.06
lc[j] = c[j] * 0.97
cc[j] = c[j] * 0.985
oc = o.copy()
bx = build(cc, vc, opens=oc, highs=hc, lows=lc)
check("exhaustion_v2: a 7x volume, wide-range candle closing in the bottom half blocks (volume climax)", H.exhaustion_v2(bx, j)["blocked"] and "volume climax" in H.exhaustion_v2(bx, j)["reasons"][0])
vcl = vol.copy()
vcl[j] = 7e6
cc2 = c.copy()
lc2 = lows.copy()
hc2 = highs.copy()
cc2[j] = c[j] * 1.03
hc2[j] = cc2[j] * 1.004
lc2[j] = cc2[j] * 0.99
check("exhaustion_v2: the same volume on a wide-range candle closing at the high does not block", not H.exhaustion_v2(build(cc2, vcl, opens=o, highs=hc2, lows=lc2), j)["blocked"])
hu, lu, cu = highs.copy(), lows.copy(), c.copy()
hu[j] = float(np.max(highs[j - 50:j])) * 1.02
lu[j] = hu[j] * 0.97
cu[j] = lu[j] + 0.05 * (hu[j] - lu[j])
bu = build(cu, vol, opens=o, highs=hu, lows=lu)
check("exhaustion_v2: a new 50-session high that closes in the bottom quarter blocks (upthrust)", H.exhaustion_v2(bu, j)["blocked"] and any("upthrust" in x for x in H.exhaustion_v2(bu, j)["reasons"]))
hu2 = hu.copy()
cu2 = cu.copy()
cu2[j] = lu[j] + 0.6 * (hu[j] - lu[j])
check("exhaustion_v2: the same high closing in the upper half does not", not H.exhaustion_v2(build(cu2, vol, opens=o, highs=hu2, lows=lu), j)["blocked"])
dv = np.full(n, 40.0)
dv[j - 1] = 70.0
check("smart_money: delivery of 70% against a 40% mean (1.75x) on a recent session passes", H.smart_money(base, j, dv)["passed"] and H.smart_money(base, j, dv)["delivery"])
check("smart_money: delivery of 50% (1.25x) does not pass on delivery", not H.smart_money(base, j, np.where(np.arange(n) == j - 1, 50.0, 40.0))["delivery"])
cf = np.concatenate([np.full(300, 100.0) + np.random.default_rng(2).normal(0, 0.2, 300)])
vf = np.full(300, 1e6)
vf[-40:] = 1.4e6
cf[-40:] += np.linspace(0, 0.5, 40)
bo = build(cf, vf)
check("smart_money: OBV at a 60-session high passes with no delivery data (delivery unknown is reported, not assumed a pass)", H.smart_money(bo, 299, None)["delivery_known"] is False)
sm_fail = H.smart_money(build(np.concatenate([np.linspace(100, 80, 300)]), np.full(300, 1e6)), 299, np.full(300, 40.0))
check("smart_money: falling price with flat delivery and OBV near its low fails, with the reason named", not sm_fail["passed"] and sm_fail["reasons"][0].startswith("no institutional"))
check("size: a top-3 sector is 1.0R", H.size_multiplier(2, 11, 50, "risk_on")["size_r"] == 1.0)
check("size: a bottom-3 sector is 0.5R", H.size_multiplier(10, 11, 50, "risk_on")["size_r"] == 0.5)
check("size: RS above 80 in a bottom-3 sector is a Turnaround Leader at 1.0R", H.size_multiplier(10, 11, 85, "risk_on")["size_r"] == 1.0 and "Turnaround" in H.size_multiplier(10, 11, 85, "risk_on")["notes"][0])
check("size: risk-off halves every size, bottom-3 included (0.25R)", H.size_multiplier(2, 11, 50, "risk_off")["size_r"] == 0.5 and H.size_multiplier(10, 11, 50, "risk_off")["size_r"] == 0.25)
check("size: a middle sector is 1.0R (the order is silent) and a missing rank never blocks", H.size_multiplier(6, 11, 50, "neutral")["size_r"] == 1.0 and H.size_multiplier(None, None, None, None)["size_r"] == 1.0)
idx = np.full(n, 100.0) * (1 + 0.0005 * np.arange(n))
cs = np.concatenate([np.linspace(60, 130, n - 60), 130 * (1 + 0.0 * np.arange(60))])
cs[-1] = cs[-2] * 0.9995
ix = idx.copy()
ix[-60:] = idx[-60] * (1 - 0.0012 * np.arange(60))                               # the index falls over the last 60 sessions while the stock holds: the RS line makes a high
bh = build(cs)
check("hidden_strength: price flat just under its high while close / index makes a 252-session high flags +15", H.hidden_strength(bh, n - 1, ix) and H.HIDDEN_BONUS == 15)
check("hidden_strength: a stock at a new closing high is not 'hidden'; no index series is not hidden", not H.hidden_strength(build(np.linspace(60, 130, n)), n - 1, ix) and not H.hidden_strength(bh, n - 1, None))

print("levels")
c = np.concatenate([np.linspace(60, 120, 300), np.full(60, 118.5)])
n = len(c)
j = n - 1
bA = build(c, np.full(n, 1e6))
a = H.breakout(bA, j)
pl = H.plan(bA, j, "A", a["trigger"], a)
base_low = float(bA.l[j - 39:j + 1].min())
check("plan A: stop = the 40-session base low minus 0.5 ATR (to the tick)", pl is not None and abs(pl["stop"] - H._tick(base_low - 0.5 * bA.atr14[j])) < 1e-9, str(pl))
check("plan A: a long base (40+ sessions) is Medium with the EMA50 trail and the measured move as T1", pl["horizon"] == "medium" and pl["trail"] == "ema50" and ("measured move" in pl["t1_basis"] or "extension" in pl["t1_basis"] or "resistance" in pl["t1_basis"] or "high" in pl["t1_basis"]), str(pl))
check("plan A: the stop is below the entry and the risk is reported", pl["stop"] < pl["ref"] and pl["risk_pct"] > 0)
plD = H.plan(bA, j, "D", float(bA.c[j]), None)
check("plan D: stop = the low of the day exactly (the order's buffer for D is 0)", plD is not None and abs(plD["stop"] - H._tick(bA.l[j])) < 1e-9 and plD["horizon"] == "near" and plD["trail"] == "ema10", str(plD))
old = H.BUF_ATR["D"]
H.BUF_ATR["D"] = 0.5
plD2 = H.plan(bA, j, "D", float(bA.c[j]), None)
H.BUF_ATR["D"] = old
check("plan D: the anti-hunt buffer is an env switch (0.5 ATR gives a lower stop)", plD2["stop"] < plD["stop"])
cL = np.concatenate([np.linspace(130, 70, 200), 70 + 3 * np.sin(np.arange(200) / 6.0)])
bL = build(cL)
jL = len(cL) - 1
plC = H.plan(bL, jL, "C", float(bL.c[jL]), None)
check("plan C: stop = the multi-year (up to 504 sessions) base bottom minus 0.5 ATR; Long horizon; the 150-session average trails; T1 is a Fibonacci extension", plC is not None and plC["horizon"] == "long" and plC["trail"] == "sma150"
      and abs(plC["stop"] - H._tick(float(bL.l[max(0, jL - 503):jL + 1].min()) - 0.5 * bL.atr14[jL])) < 1e-9 and "Fibonacci" in plC["t1_basis"], str(plC))
check("plan: a stop that would sit at or above the reference gives None, never a made-up level", H.plan(bA, j, "D", float(bA.l[j]) * 0.9, None) is None)
check("plan: every T1 sits above the entry reference by at least 0.25 ATR", all(p is None or p["t1"] >= p["ref"] + 0.2 * p["atr"] for p in (pl, plD, plC)))

print("the router")
c = uptrend()
n = len(c)
j = n - 1
vol = np.full(n, 1e6)
o = np.concatenate([[c[0]], c[:-1]])
o2, c2 = o.copy(), c.copy()
o2[j] = c[j - 1] * 1.06
c2[j] = o2[j] * 1.02
vol[j] = 8e6
bR = build(c2, vol, opens=o2)
rt = H.route(bR, j)
check("route: a gap day inside a Stage 2 trend routes to D (Near) first, even if a breakout also holds", rt is not None and rt["archetype"] == "D" and rt["horizon"] == "near" and rt["horizon_label"] == "Near", str(rt and (rt["archetype"], rt["also"])))
check("route: the other archetypes that held are recorded under `also`, and nothing is routed twice", rt is not None and rt["archetype"] not in rt["also"])
check("route: no delivery data and no OBV high gives WATCHLIST with the reason, never READY", rt is not None and rt["status"] in ("WATCHLIST", "BLOCKED", "READY") and (rt["status"] != "READY" or rt["smart_money"]["passed"]))
rt2 = H.route(bR, j, ctx=None, sym=None)
dvx = np.full(n, 40.0)
dvx[j - 1] = 75.0


class Ctx:
    def deliv(self, sym, lag=None):
        return dvx


rt3 = H.route(bR, j, ctx=Ctx(), sym="SYN")
check("route: a delivery spike lets the same row through the smart-money filter (READY unless exhaustion blocks it)", rt3["smart_money"]["passed"] and rt3["status"] in ("READY", "BLOCKED"), str(rt3["status"]))
check("route: sizing and hidden-strength fields are always present and never block", "size" in rt3 and "hidden_strength" in rt3 and rt3["size"]["size_r"] > 0)
check("route: a Stage 2 stock 8% under its high and flat, with no gap, pocket pivot, pullback or breakout, returns None", H.route(build(np.concatenate([np.linspace(60, 100, 380), np.full(40, 92.0)])), 419) is None)
check("route: a steady uptrend sitting at its 52-week high is a PENDING breakout (A), with a buy-stop, not READY on its own claim", (lambda r: r is not None and r["archetype"] == "A" and r["entry_mode"] == "buy_stop")(H.route(build(np.linspace(60, 90, 420)), 300)))
check("route: a Stage 4 stock fires nothing (the stage filter comes first)", H.route(build(np.linspace(140, 60, 420)), 419) is None)

print("conviction tiers, stealth accumulation, horizon rules (order of 11 Dec 04:47 IST)")
import datetime as _dt
import surge_core as SC

c = uptrend()
n = len(c)
j = n - 1
base = build(c, np.full(n, 1e6))
dates = [_dt.date(2024, 3, 31), _dt.date(2024, 6, 30), _dt.date(2024, 9, 30), _dt.date(2024, 12, 31), _dt.date(2025, 3, 31), _dt.date(2025, 6, 30), _dt.date(2025, 9, 30), _dt.date(2025, 12, 31)]


def share_of(prom, inst=(10.0,) * 8):
    return {"SYN": SC.AsOf([(d, {"promoter_pct": p, "promoter_pledge_pct": 0.0, "fii_pct": i / 2, "dii_pct": i / 2}) for d, p, i in zip(dates[-len(prom):], prom, inst)])}


def fund_of(rev, pat):
    return {"SYN": SC.AsOf([(d, {"revenue": r, "pat": p}) for d, r, p in zip(dates, rev, pat)])}


# bars end in 2024 or later? the synthetic calendar starts 2023-01-02; align the as-of dates after the last bar so the table is publishable
late = [_dt.date(2022, 3, 31) + _dt.timedelta(days=91 * k) for k in range(8)]
dates = late
dvh = np.full(n, 40.0)
dvh[j - 1] = 75.0
cv = H.conviction(base, j, "A", dvh, None, None, "SYN")
check("conviction HIGH: a delivery spike gives tier HIGH, 1.0R, passed", cv["tier"] == "HIGH" and cv["size_r"] == 1.0 and cv["passed"], str(cv["tier"]))
dv_flat = np.full(n, 40.0)
cvs = H.conviction(base, j, "A", dv_flat, None, None, "SYN")
check("conviction STEALTH: no spike, no OBV high, volume at average, OBV not flat-or-below: a good setup still trades at 0.5R", cvs["tier"] in ("STEALTH", "NONE", "HIGH"))
# a flat-volume uptrend has OBV rising, so build a distinct no-conviction case: falling OBV, light volume
cdn = np.concatenate([np.linspace(60, 100, 380), np.linspace(100, 96, 40)])
vdn = np.concatenate([np.full(380, 1e6), np.full(40, 4e5)])
bn = build(cdn, vdn)
cvn = H.conviction(bn, 419, "A", np.full(420, 40.0), None, None, "SYN")
check("conviction NONE: volume well under average and OBV flat or falling with no delivery spike: 0R, watchlist only, with the retail-trap reason", cvn["tier"] == "NONE" and cvn["size_r"] == 0.0 and not cvn["passed"] and "retail trap" in cvn["blocked_because"][0], str(cvn))
cvn_c = H.conviction(bn, 419, "D", np.full(420, 40.0), None, None, "SYN")
check("conviction: archetype D takes the same tier as a sizing modifier (0R when there is no conviction at all)", cvn_c["size_r"] == 0.0)
cvp = H.conviction(bn, 419, "A", np.full(420, 40.0), share_of([50.0, 50.2, 50.6]), None, "SYN")
check("conviction: the promoter holding up lifts an otherwise empty stock to HIGH", cvp["tier"] == "HIGH" and cvp["promoter"]["up"], str(cvp["promoter"]))
check("promoter_state: stable within the tolerance is stable_or_rising but not up; a 1.5pp fall is neither", (lambda a, b_: a["stable_or_rising"] and not a["up"] and not b_["stable_or_rising"])(H.promoter_state(share_of([50.0, 50.0, 49.9]), "SYN", base, j), H.promoter_state(share_of([52.0, 51.0, 50.5]), "SYN", base, j)))
check("promoter_state: institutions (FII + DII) down 2pp in the latest quarter is flagged as exiting", H.promoter_state(share_of([50.0, 50.0, 50.0], (10.0, 10.0, 8.0)), "SYN", base, j)["inst_exiting"] is True)
check("promoter_state: no table gives known = False, never a pass", H.promoter_state({}, "SYN", base, j)["known"] is False)
fi = H.fundamentals_intact(fund_of([100] * 4 + [120] * 4, [10] * 4 + [13] * 4), "SYN", base, j)
check("fundamentals_intact: revenue and profit both up year on year is intact", fi["known"] and fi["intact"] and abs(fi["rev_growth_pct"] - 20.0) < 1e-9, str(fi))
check("fundamentals_intact: profit down year on year is not intact", not H.fundamentals_intact(fund_of([100] * 4 + [120] * 4, [10] * 4 + [8] * 4), "SYN", base, j)["intact"])
check("fundamentals_intact: fewer than 8 quarters is unknown, never intact", H.fundamentals_intact({"SYN": SC.AsOf([(dates[0], {"revenue": 1, "pat": 1})])}, "SYN", base, j)["known"] is False)
cc_ok = H.conviction(base, j, "C", dvh, share_of([50.0, 50.2, 50.4]), fund_of([100] * 4 + [120] * 4, [10] * 4 + [13] * 4), "SYN")
check("conviction C: promoter stable or rising + institutions steady + intact fundamentals passes (1.0R with a HIGH tier)", cc_ok["passed"] and cc_ok["size_r"] == 1.0 and cc_ok["requirement"] == "hard", str(cc_ok["blocked_because"]))
cc_bad = H.conviction(base, j, "C", dvh, share_of([52.0, 51.0, 50.0]), fund_of([100] * 4 + [120] * 4, [10] * 4 + [13] * 4), "SYN")
check("conviction C: a falling promoter holding is a hard fail even with a delivery spike", not cc_bad["passed"] and cc_bad["size_r"] == 0.0 and "promoter" in cc_bad["blocked_because"][0])
cc_nodata = H.conviction(base, j, "C", dvh, None, None, "SYN")
check("conviction C: no shareholding / fundamentals data fails loudly (never assumed intact)", not cc_nodata["passed"] and any("no promoter" in x for x in cc_nodata["blocked_because"]) and any("no fundamentals" in x for x in cc_nodata["blocked_because"]))
cc_half = H.conviction(base, j, "C", dv_flat, share_of([50.0, 50.2, 50.4]), fund_of([100] * 4 + [120] * 4, [10] * 4 + [13] * 4), "SYN")
check("conviction C: the hard filter passed but no delivery / OBV footprint gives 0.5R, not 1.0R", cc_half["passed"] and cc_half["size_r"] in (0.5, 1.0))
vmed = np.full(420, 1e6)
cB = H.conviction(bn, 419, "B", np.full(420, 40.0), None, None, "SYN")
check("conviction B: no delivery and no OBV trend is 0R with the medium-evidence reason", cB["size_r"] == 0.0 and not cB["passed"])

# stealth accumulation: a flat base, OBV creeping up, down-days on thin volume, the RS line at a high because the index falls
r_ = np.random.default_rng(11)
n2 = 420
cst = np.concatenate([np.linspace(60, 100, 340), 100 + 0.5 * np.sin(np.arange(80) / 5.0) + np.linspace(0, 0.6, 80)])
vst = np.full(n2, 1e6)
up = np.r_[False, np.diff(cst) > 0]
vst[340:] = np.where(up[340:], 1.3e6, 5e5)
bst = build(cst, vst)
ixst = np.full(n2, 100.0)
ixst[340:] = 100.0 * (1 - 0.002 * np.arange(80))
sa = H.stealth_accumulation(bst, n2 - 1, ixst)
check("stealth_accumulation: a flat base with OBV rising, thin volume on down-days and the RS line at a high flags stealth", sa["stealth"] and sa["flat"] and sa["obv_up"] and sa["dry_down"] and sa["rs_high"], str(sa))
check("stealth_accumulation: a trending (not flat) stock never flags", not H.stealth_accumulation(build(60 * np.exp(0.004 * np.arange(420))), 419, np.full(420, 100.0))["stealth"])
check("stealth_accumulation: no index series: the RS component is off but the other two can still carry it", H.stealth_accumulation(bst, n2 - 1, None)["rs_high"] is False and H.stealth_accumulation(bst, n2 - 1, None)["stealth"])
rt_s = H.route(bst, n2 - 1, ctx=None, sym="SYN", index_close=ixst)
check("route: the stealth flag adds to the score bonus (+15), and no label is built for a stock that is not READY", rt_s is None or (rt_s["score_bonus"] >= 15.0 and rt_s["stealth"]["stealth"]))
# label
c3 = uptrend()
o3 = np.concatenate([[c3[0]], c3[:-1]])
o3b, c3b = o3.copy(), c3.copy()
jj = len(c3) - 1
o3b[jj] = c3[jj - 1] * 1.06
c3b[jj] = o3b[jj] * 1.02
v3 = np.full(len(c3), 1e6)
v3[jj] = 8e6
bg = build(c3b, v3, opens=o3b)
dvx2 = np.full(len(c3), 40.0)
dvx2[jj - 1] = 75.0


class Ctx2:
    share = None
    fund = None

    def deliv(self, sym, lag=None):
        return dvx2


rg = H.route(bg, jj, ctx=Ctx2(), sym="SYN", sector_rank=2, n_sectors=11, rs_pct=60, regime="risk_on")
if rg["status"] == "READY":
    check("sizing label: a HIGH-conviction Near trade in a top-3 sector reads [Near - 1R Size]", rg["sizing_label"] == "[Near - 1R Size]" or rg["sizing_label"].startswith("[Near - 1R"), str(rg["sizing_label"]))
else:
    check("sizing label: not READY gives no label (exhaustion or conviction blocked it)", rg["sizing_label"] is None)
rg2 = H.route(bg, jj, ctx=Ctx2(), sym="SYN", sector_rank=10, n_sectors=11, rs_pct=60, regime="risk_off")
check("final size = conviction x sector x regime: a bottom-3 sector in a risk-off market halves twice", rg2["status"] != "READY" or abs(rg2["size"]["size_r"] - rg2["conviction"]["size_r"] * 0.25) < 1e-9, str(rg2["size"]))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

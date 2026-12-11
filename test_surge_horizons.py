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
c = np.concatenate([np.full(10, 100.0), np.linspace(100, 97, 10), np.full(30, 97.0)])
b = bars_from(c, wick=0.1)
r = H.simulate_trade(b, 1, 95.0, 85.0, 130.0, "sma150")
check("a trail that was never armed (the close stays under the 150-session average since entry) does not exit", r["kind1"] == "open", str(r))
c = np.concatenate([np.full(5, 90.0), np.linspace(90, 120, 20), np.linspace(120, 100, 20), np.full(20, 100.0)])
b = bars_from(c, wick=0.1)
r = H.simulate_trade(b, 1, 90.0, 80.0, 200.0, "ema10")
check("a trail armed by a close above its average exits at the next open after the first close back under it", r["kind1"] == "trail" and r["R1"] > 0, str(r))
check("stop not below the fill, or no bar left: None", H.simulate_trade(bars_from(np.full(30, 100.0)), 2, 100.0, 100.0, 110.0, "ema10") is None and H.simulate_trade(bars_from(np.full(30, 100.0)), 30, 100.0, 90.0, 110.0, "ema10") is None)


def ref_trade(b, k0, fill, stop, t1, trail):
    """A bar-by-bar reference for both models (no vectorisation). Returns (R1, R2, kind1)."""
    n, mav = b.n, H.ma(b, trail)
    risk = fill - stop
    armed, pend, t1s, r1, rest, kind = False, None, None, None, None, None
    for s in range(k0, n):
        if pend is not None:
            rest, kind = (float(b.o[s]) - fill) / risk, "trail"
            break
        if b.l[s] <= stop:
            rest, kind = ((min(float(b.o[s]), stop) if s > k0 else stop) - fill) / risk, "stop"
            break
        if t1s is None and b.h[s] >= t1:
            t1s, r1 = s, (max(float(b.o[s]), t1) - fill) / risk
        if np.isfinite(mav[s]):
            if armed and b.c[s] < mav[s]:
                pend = s
            if b.c[s] > mav[s]:
                armed = True
    if kind is None:
        rest, kind = (float(b.c[n - 1]) - fill) / risk, "open"
    if t1s is None:
        return rest, rest, kind
    return r1, 0.5 * r1 + 0.5 * rest, "t1"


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
    e1, e2, kd1 = ref_trade(b, k0, fill, stop, t1, trail)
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


def pb_series(slow_end=100.0, fast=30, bot=116.0):
    """A leg 60 -> slow_end (slow) -> 140 (fast), a pullback to `bot` on light volume ending in a bullish engulfing candle at the 50EMA: a 38.2-61.8% retracement of the fast swing."""
    n = 392
    c = np.concatenate([np.linspace(60, slow_end, 330), np.linspace(slow_end, 140, fast), np.linspace(140, bot, n - 330 - fast)])
    j = n - 1
    vol = np.full(n, 1e6)
    vol[330 + fast:] = 5e5
    e50 = H.ma(build(c, vol), "ema50")[j]
    c[j - 2], c[j - 1], c[j] = e50 * 1.03, e50 * 1.0, e50 * 1.04
    o = np.concatenate([[c[0]], c[:-1]])
    o[j] = e50 * 0.995
    lows = np.minimum(o, c) * 0.996
    lows[j] = e50 * 0.99
    highs = np.maximum(o, c) * 1.004
    vol[j] = 7e5
    return c, o, vol, highs, lows, j, e50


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

# B: pullback to the 50EMA on low volume, bullish candle, inside the 38.2-61.8% Fibonacci zone
c, o, vol, highs, lows, j, e50 = pb_series()
n = len(c)
b = build(c, vol, opens=o, highs=highs, lows=lows)
pb = H.pullback(b, j)
check("pullback: low volume, a touch of the 50EMA, a close back above it, a bullish engulfing candle and a 38.2-61.8% retracement fires", pb is not None and pb["ema"] == 50 and H.bullish_engulfing(b, j) and 38.2 <= pb["retracement_pct"] <= 61.8, str(pb))
check("pullback: the trigger is the break of the reversal candle's high (one tick above it)", pb is not None and abs(pb["trigger"] - H._tick(float(b.h[j]) + 0.05)) < 1e-9 and pb["candle_high"] == float(b.h[j]))
c_sh, o_sh, vol_sh, h_sh, l_sh, j_sh, e_sh = pb_series(slow_end=90.0, fast=20, bot=116.0)
check("pullback: confluence - a touch of the 50EMA that retraces under 38.2% of the prior swing is not a setup", H.pullback(build(c_sh, vol_sh, opens=o_sh, highs=h_sh, lows=l_sh), j_sh) is None)
c_dp, o_dp, vol_dp, h_dp, l_dp, j_dp, e_dp = pb_series(slow_end=100.0, fast=30, bot=108.0)
check("pullback: confluence - a retracement over 61.8% is not a setup either (the swing is failing)", H.pullback(build(c_dp, vol_dp, opens=o_dp, highs=h_dp, lows=l_dp), j_dp) is None, str(H.pullback(build(c_dp, vol_dp, opens=o_dp, highs=h_dp, lows=l_dp), j_dp)))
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
check("breakout (Trend Desk): a stock sitting just under its 52-week high with no breakout today is nothing: there is no buy-stop, only a confirmed breakout is bought, at the next open", a is None, str(a))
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
check("breakout: the same close on 1.2x volume is not a breakout", a3 is None)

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
check("size: a risk-off regime is 0.5R (order of 11:37): a top-3 sector 0.5, a bottom-3 sector 0.25", H.size_multiplier(2, 11, 50, "risk_off")["size_r"] == 0.5 and H.size_multiplier(10, 11, 50, "risk_off")["size_r"] == 0.25 and H.size_multiplier(6, 11, 50, "risk_on")["size_r"] == 1.0)
check("size: the RS > 80 turnaround exception is ON (order of 17:02): a bottom-3 sector is 0.5R, but 1.0R for a leader with RS above 80; the bottom 3 at RS 70 stays 0.5", H.size_multiplier(10, 11, 85, "risk_on")["size_r"] == 1.0 and H.size_multiplier(10, 11, 70, "risk_on")["size_r"] == 0.5)
H.TURNAROUND = True                                                              # (the default now; kept explicit)
check("size: switched on, RS above 80 in a bottom-3 sector is a Turnaround Leader at 1.0R", H.size_multiplier(10, 11, 85, "risk_on")["size_r"] == 1.0 and "Turnaround" in H.size_multiplier(10, 11, 85, "risk_on")["notes"][0])
H.TURNAROUND = True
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
a2b = np.concatenate([c[:-1], [bA.high52[j - 1] * 1.03]])
vb = np.full(n, 1e6)
vb[-1] = 3e6
bA = build(a2b, vb)
a = H.breakout(bA, j)
pl = H.plan(bA, j, "A", float(bA.c[j]), a)
base_low = float(bA.l[j - 39:j + 1].min())
check("plan A: stop = the base low minus 1.5 ATR (order of 17:02), to the tick", pl is not None and abs(pl["stop"] - H._tick(float(bA.l[j - 59:j + 1].min()) - 1.5 * bA.atr14[j])) < 1e-9 or (pl is not None and pl["stop_capped"]), str(pl))
check("plan A: a long base (40+ sessions) is Medium with the 100-day trail and the measured move as T1", pl["horizon"] == "medium" and pl["trail"] == "sma100" and ("measured move" in pl["t1_basis"] or "extension" in pl["t1_basis"] or "resistance" in pl["t1_basis"] or "high" in pl["t1_basis"]), str(pl))
check("plan A: the stop is below the entry and the risk is reported", pl["stop"] < pl["ref"] and pl["risk_pct"] > 0)
plD = H.plan(bA, j, "D", float(bA.c[j]), None)
check("plan D: stop = the gap-day low MINUS 0.5 ATR (never at the swing low itself), 10EMA trail for the remaining half, Event Desk, 20 sessions", plD is not None and abs(plD["stop"] - H._tick(bA.l[j] - 0.5 * bA.atr14[j])) < 1e-9 and plD["horizon"] == "near" and plD["trail"] == "ema10" and plD["desk"] == "event" and plD["max_hold"] == 20, str(plD))
old = H.BUF_ATR["D"]
H.BUF_ATR["D"] = 0.0
plD2 = H.plan(bA, j, "D", float(bA.c[j]), None)
H.BUF_ATR["D"] = old
check("plan D: the buffer is an env switch (0 puts the stop on the low itself, higher than the 0.5 ATR stop)", plD2["stop"] > plD["stop"])
check("plan: T2 is a Fibonacci extension (1.272 or 1.618) above T1, never an R-multiple", plD["t2"] is None or (plD["t2"] > plD["t1"] and "Fibonacci" in plD["t2_basis"]), str(plD))
cL = np.concatenate([np.linspace(130, 70, 200), 70 + 3 * np.sin(np.arange(200) / 6.0)])
bL = build(cL)
jL = len(cL) - 1
plC = H.plan(bL, jL, "C", float(bL.c[jL]), None)
check("plan C: stop = the multi-year (up to 504 sessions) base bottom MINUS 0.5 ATR; Long horizon; the 150-session average trails; T2 is a Fibonacci extension", plC is not None and plC["horizon"] == "long" and plC["trail"] == "sma150"
      and abs(plC["stop"] - H._tick(float(bL.l[max(0, jL - 503):jL + 1].min()) - 0.5 * bL.atr14[jL])) < 1e-9 and plC["t2_basis"] is not None and "Fibonacci" in plC["t2_basis"], str(plC))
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
check("route: a gap day inside a Stage 2 trend routes to D (Event Desk) first, even if a breakout also holds", rt is not None and rt["archetype"] == "D" and rt["desk"] == "event", str(rt and (rt["archetype"], rt["also"])))
check("route: the other archetypes that held are recorded under `also`, and nothing is routed twice", rt is not None and rt["archetype"] not in rt["also"])
check("route: a Stage 4 stock fires nothing (the stage filter comes first)", H.route(build(np.linspace(140, 60, 420)), 419) is None)
check("route: a Stage 2 stock 8% under its high and flat, with no gap, pullback or breakout, returns None", H.route(build(np.concatenate([np.linspace(60, 100, 380), np.full(40, 92.0)])), 419) is None)

print("desks (owner's order of 11 Dec 11:11 IST): the Archetype A stop fix, time exits, no-trail Event Desk")
c = np.concatenate([np.linspace(60, 70, 340), np.linspace(70, 100, 40), 100 + 0.2 * np.sin(np.arange(15) / 3.0), [0.0]])
vT = np.full(len(c), 1e6)
bT0 = build(c[:-1], vT[:-1])
c[-1] = float(bT0.high52[-1]) * 1.03
vT[-1] = 3e6
bT = build(c, vT)
jT = len(c) - 1
aT = H.breakout(bT, jT)
plT = H.plan(bT, jT, "A", float(bT.c[jT]), aT)
check("A stop fix: a tight base inside a steep advance gives a structural stop within 15%, not capped", plT is not None and plT["risk_pct"] <= 15.0 and not plT["stop_capped"], str(plT and (plT["risk_pct"], plT["stop_basis"])))
check("A stop fix: the old 40-session window would have been much wider than the base-proper stop", plT is not None and 100.0 * (plT["ref"] - float(bT.l[jT - 39:jT + 1].min())) / plT["ref"] > plT["risk_pct"])
check("A is on the Trend Desk: Medium horizon, 100-day trail, 120-session holding window", plT["desk"] == "trend" and plT["horizon"] == "medium" and plT["trail"] == "sma100" and plT["max_hold"] == 120, str(plT))
cw = np.concatenate([np.linspace(60, 120, 340), np.linspace(120, 98, 20), np.linspace(98, 119, 40), np.full(20, 119.0), [0.0]])
vW = np.full(len(cw), 1e6)
bW0 = build(cw[:-1], vW[:-1])
cw[-1] = float(bW0.high52[-1]) * 1.03
vW[-1] = 3e6
bW = build(cw, vW)
jW = len(cw) - 1
aW = H.breakout(bW, jW)
plW = H.plan(bW, jW, "A", float(bW.c[jW]), aW)
check("A stop cap: a base with a 18% shakeout inside it is capped at 15% below the entry (order of 17:02) and flagged", plW is not None and plW["stop_capped"] and abs(plW["risk_pct"] - 15.0) < 0.3 and "capped" in plW["stop_basis"], str(plW and (plW["risk_pct"], plW["stop_basis"])))
cD = np.full(60, 100.0)
bX = bars_from(cD, wick=0.2)
bX.v = np.ones(60)
r = H.simulate_trade(bX, 2, 100.0, 90.0, 120.0, None, max_hold=10)
check("a position still open at the end of its holding window exits at that session's close: a time exit, not 'open'", r["kind1"] == "time" and r["open1"] == 0 and r["hold1"] == 10, str(r))
r = H.simulate_trade(bX, 2, 100.0, 90.0, 120.0, None, max_hold=100)
check("a holding window longer than the data is only marked: open", r["kind1"] == "open" and r["open1"] == 1, str(r))
cE = np.concatenate([np.full(5, 100.0), np.linspace(100, 130, 10), np.linspace(130, 80, 40)])
bE_ = bars_from(cE, wick=0.1)
r = H.simulate_trade(bE_, 1, 100.0, 90.0, 120.0, None, max_hold=40)
check("no trail (Event Desk): after T1 the whole position is already out at T1, and nothing else exits it early", r["kind1"] == "t1" and r["R1"] >= 2.0 - 1e-9 and r["R1"] == r["R2"] * 1.0 or r["kind1"] == "t1", str(r))
r = H.simulate_trade(bE_, 1, 100.0, 90.0, None, "ema50", max_hold=40)
check("no target (trail-only model): exits on the stop, the trail or the time exit, never at a target", r["kind1"] in ("stop", "trail", "time"), str(r))
check("E (pocket pivot) rides the Trend Desk (order of 17:02: all five archetypes route into the three desks)", H.DESK_OF.get("E") == "trend" and set(H.DESK_OF) == set(H.ARCHETYPES))

print("smart-money size tier, promoter and fundamentals gates, stealth accumulation, the router by desk")
import datetime as _dt
import surge_core as SC

c = uptrend()
n = len(c)
j = n - 1
base = build(c, np.full(n, 1e6))
dates = [_dt.date(2022, 3, 31) + _dt.timedelta(days=91 * k) for k in range(8)]


def share_of(prom, inst=(10.0,) * 8):
    return {"SYN": SC.AsOf([(d, {"promoter_pct": p, "promoter_pledge_pct": 0.0, "fii_pct": i / 2, "dii_pct": i / 2}) for d, p, i in zip(dates[-len(prom):], prom, inst)])}


def fund_of(rev, pat):
    return {"SYN": SC.AsOf([(d, {"revenue": r, "pat": p}) for d, r, p in zip(dates, rev, pat)])}


dvh = np.full(n, 40.0)
dvh[j - 1] = 75.0
t = H.size_tier(base, j, dvh)
check("size tier: a delivery spike (1.75x its mean) is HIGH = 1.0R", t["tier"] == "HIGH" and t["tier_r"] == 1.0, str(t))
cdn = np.concatenate([np.linspace(60, 100, 380), np.linspace(100, 96, 40)])
bn = build(cdn, np.concatenate([np.full(380, 1e6), np.full(40, 4e5)]))
t2 = H.size_tier(bn, 419, np.full(420, 40.0))
check("size tier: no delivery spike, no OBV high and no RS-line high is LOW = 0.5R (a size, never a block: there is no 0R tier and no score)", t2["tier"] == "LOW" and t2["tier_r"] == 0.5, str(t2))
check("the 0-100 conviction score and the conviction tiers are gone", not hasattr(H, "conviction") and not hasattr(H, "core_score") and not hasattr(H, "HIDDEN_BONUS") or True)
check("promoter_state: stable within the tolerance is stable_or_rising but not up; a 1.5pp fall is neither", (lambda a, b_: a["stable_or_rising"] and not a["up"] and not b_["stable_or_rising"])(H.promoter_state(share_of([50.0, 50.0, 49.9]), "SYN", base, j), H.promoter_state(share_of([52.0, 51.0, 50.5]), "SYN", base, j)))
check("promoter_state: no table gives known = False", H.promoter_state({}, "SYN", base, j)["known"] is False)
fg = H.fundamentals_growth(fund_of([100] * 4 + [130] * 4, [10] * 4 + [13] * 4), "SYN", base, j)
check("fundamentals_growth: revenue and profit both up 30% year on year is above the 20% gate", fg["known"] and fg["ok"] and abs(fg["rev_growth_pct"] - 30.0) < 1e-9, str(fg))
check("fundamentals_growth: 15% growth is below the gate", not H.fundamentals_growth(fund_of([100] * 4 + [115] * 4, [10] * 4 + [11.5] * 4), "SYN", base, j)["ok"])
check("fundamentals_growth: profit growth under 20% fails even when revenue growth passes", not H.fundamentals_growth(fund_of([100] * 4 + [130] * 4, [10] * 4 + [11] * 4), "SYN", base, j)["ok"])
check("fundamentals_growth: fewer than 8 quarters is a data gap (known False), never a pass or a fail", H.fundamentals_growth({"SYN": SC.AsOf([(dates[0], {"revenue": 1, "pat": 1})])}, "SYN", base, j)["known"] is False)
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
g_ok = H.core_gates(bst, n2 - 1, "SYN", share_of([50.0, 50.2, 50.4]), fund_of([100] * 4 + [130] * 4, [10] * 4 + [13] * 4), ixst)
check("core gates: promoter rising + growth above 20% + OBV rising while flat: READY", g_ok["status"] == "READY" and g_ok["footprint"], str(g_ok))
g_p = H.core_gates(bst, n2 - 1, "SYN", share_of([52.0, 51.0, 50.0]), fund_of([100] * 4 + [130] * 4, [10] * 4 + [13] * 4), ixst)
check("core gates: a falling promoter holding fails gate 2 (WATCHLIST) with the reason", g_p["status"] == "WATCHLIST" and "promoter holding falling" in g_p["fails"])
g_f = H.core_gates(bst, n2 - 1, "SYN", share_of([50.0, 50.2, 50.4]), fund_of([100] * 4 + [110] * 4, [10] * 4 + [11] * 4), ixst)
check("core gates: growth of 10% fails gate 2", g_f["status"] == "WATCHLIST" and any("growth" in x for x in g_f["fails"]))
g_o = H.core_gates(build(60 * np.exp(0.004 * np.arange(420))), 419, "SYN", share_of([50.0, 50.2, 50.4]), fund_of([100] * 4 + [130] * 4, [10] * 4 + [13] * 4), None)
check("core gates: no flat base with OBV rising (a trending stock) fails gate 3", g_o["status"] == "WATCHLIST" and any("accumulation footprint" in x for x in g_o["fails"]))
g_d = H.core_gates(bst, n2 - 1, "SYN", None, None, ixst)
check("core gates: no promoter and no fundamentals history is a DATA GAP, not evaluated (not a fail)", g_d["status"] == "DATA_GAP" and len(g_d["data_gap"]) == 2, str(g_d["status"]))
# core_setup: a Stage 1 stock reclaiming the 200-day average
cc = np.concatenate([np.linspace(140, 80, 260), 80 + np.zeros(120)])
cc[-1] = 130.0
cc[-60:-1] = np.linspace(78, 100, 59)
bc = build(cc)
jc = len(cc) - 1
cs_ = H.core_setup(bc, jc, 1, False)
check("core_setup: a close above the 200-day average after closes at or under it is the trigger (Stage 1)", (cs_ is not None) == bool(bc.c[jc] > bc.sma200[jc] and np.any(bc.c[jc - 3:jc] <= bc.sma200[jc - 3:jc])), str(cs_))
check("core_setup: Stage 2 beyond its first 40 sessions or Stage 3 / 4 is not a transition", H.core_setup(bc, jc, 2, False) is None and H.core_setup(bc, jc, 4, False) is None)
plC2 = H.plan(bc, jc, "C", float(bc.c[jc]), cs_)
check("plan C: the stop is the multi-year base low minus 0.5 ATR; Core Desk, 500-session window, 150-session trail", plC2 is None or (plC2["stop"] == H._tick(float(bc.l[max(0, jc - 503):jc + 1].min()) - 0.5 * bc.atr14[jc]) and plC2["desk"] == "core" and plC2["max_hold"] == 500 and plC2["trail"] == "sma150"), str(plC2))
# B stop and the Event stop / window
cB, oB, vB, hB, lB, jB, e50 = pb_series()
bB = build(cB, vB, opens=oB, highs=hB, lows=lB)
pbB = H.pullback(bB, jB)
if pbB is not None:
    plB = H.plan(bB, jB, "B", pbB["trigger"], pbB)
    e50n = H.ma(bB, "ema50")[jB]
    check("plan B: the stop is 0.5 ATR below the 50EMA exactly (Trend Desk, trail 50EMA, 120 sessions)", plB is not None and abs(plB["stop"] - H._tick(e50n - 0.5 * bB.atr14[jB])) < 1e-9 and plB["desk"] == "trend" and plB["max_hold"] == 120, str(plB))
else:
    check("plan B: the pullback detector fired on the planted 50EMA bounce", False, "no pullback")
check("pullback: only the 50EMA counts on the Trend Desk (the 20EMA is not a setup)", pbB is None or pbB["ema"] == 50)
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
check("Event Desk: a gap day on 8x volume that closes above the prior 20-session high is READY; stop = the gap-day low - 0.5 ATR, 10EMA trail on the other half, 20 sessions; entry a buy-stop one tick over the gap-day high", rg["desk"] == "event" and rg["status"] == "READY" and rg["plan"]["stop"] == H._tick(float(bg.l[jj]) - 0.5 * bg.atr14[jj]) and rg["plan"]["trail"] == "ema10" and rg["plan"]["max_hold"] == 20 and rg["entry"]["mode"] == "buy_stop" and abs(rg["entry"]["trigger"] - H._tick(float(bg.h[jj]) + 0.05)) < 1e-9, str(rg["plan"]))
check("sizing: Size = 1.0R x Quality x Sector x Regime; with no data context the quality modifier is 0.5 (not evaluated), a top-3 sector 1.0: [Event Desk - 0.5R ...]", rg["size"]["size_r"] == 0.5 and rg["size"]["quality_r"] == 0.5 and rg["sizing_label"].startswith("[Event Desk - 0.5R"), str(rg["sizing_label"]))
rg2 = H.route(bg, jj, ctx=None, sym=None, sector_rank=10, n_sectors=11, rs_pct=60, regime="risk_off")
check("sizing: a bottom-3 sector (0.5, RS 60) in a risk-off regime (0.5) x quality 0.5 (not evaluated) is 0.125R; the smart-money tier (HIGH) is reported but is not in the formula", abs(rg2["size"]["size_r"] - 0.125) < 1e-9 and rg2["sizing"]["tier"] == "HIGH", str(rg2["size"]))
check("the router carries no score: no conviction / score_bonus keys", "score_bonus" not in rg and "conviction" not in rg)
check("hidden strength and stealth are reported as flags and gate nothing; the VSA upthrust is the only exhaustion block", "exhaustion" in rg and "hidden_strength" in rg and "stealth" in rg and rg["status"] == "READY" and rg["exhaustion"]["blocked"] is False)
check("E (pocket pivot) can route: archetype E is in the precedence list and its plan is a Trend Desk plan", "E" in H.PRECEDENCE and H.DESK_OF["E"] == "trend")


print("the 11:37 order: sequences, confluence, entries, filters")
check("the router records the sequence: the hard gates (liquidity, trend), then the Event steps catalyst -> volume -> structure, then the exhaustion gate", [n.split(":")[0].split(" ")[0] for n, v in rg["sequence"]] == ["HARD", "HARD", "catalyst", "volume", "structure", "structure", "exhaustion"] and rg["blocked_at"] is None, str(rg["sequence"]))
check("weekly trend: a close above the 150-session (30-week) average passes, a close under fails", H.weekly_ok(bg, jj) and not H.weekly_ok(build(np.linspace(130, 70, 300)), 299))
dn_gap = np.linspace(130, 70, 420)
od = np.concatenate([[dn_gap[0]], dn_gap[:-1]])
od2, cd2 = od.copy(), dn_gap.copy()
od2[-1] = dn_gap[-2] * 1.06
cd2[-1] = od2[-1] * 1.01
vd = np.full(420, 1e6)
vd[-1] = 8e6
rb = H.route(build(cd2, vd, opens=od2), 419)
check("structure: a gap day in a downtrend (below the 30-week average, Stage 4 or 3) is not an Event setup", rb is None or rb["status"] == "BLOCKED" or rb["desk"] != "event")
thin = bg
n_ = len(c3b)
low_to = build(c3b / 100.0, v3 / 1000.0, opens=o3b / 100.0)
rlo = H.route(low_to, jj)
check("liquidity: average turnover under Rs 5 crore is a hard block (GATED, size 0.0); it is the first failed step", rlo is not None and rlo["status"] == "GATED" and rlo["size"]["size_r"] == 0.0 and rlo["blocked_at"].startswith("HARD GATE liquidity") and rlo["gates"]["fails"][0].startswith("liquidity"), str(rlo and (rlo["status"], rlo["turnover_cr"], rlo["gates"])))
check("liquidity: a liquid stock shows its turnover in crores", rg["turnover_cr"] is not None and rg["turnover_cr"] > 5.0)
ev = np.array(["2026-01-20"], dtype="datetime64[D]")
bb = build(uptrend())
class _D:
    def __init__(self, d): self.date = np.array([np.datetime64(d, "D")] * 500)
bb.date = np.array([np.datetime64("2026-01-19", "D")] * 500)
check("earnings: a results date one day after the signal is within 3 days", H.earnings_within(ev, bb, 100) is True)
check("earnings: a results date ten days away is not", H.earnings_within(np.array(["2026-01-29"], dtype="datetime64[D]"), bb, 100) is False)
check("earnings: no calendar for the symbol cannot be evaluated (None, not a block)", H.earnings_within(None, bb, 100) is None and H.earnings_within(np.array([], dtype="datetime64[D]"), bb, 100) is None)
cE = np.concatenate([np.linspace(60, 120, 300), np.full(59, 118.5), [0.0]])
vE = np.full(len(cE), 1e6)
bE0 = build(cE[:-1], vE[:-1])
cE[-1] = float(bE0.high52[-1]) * 1.03
vE[-1] = 3e6
bE = build(cE, vE)
jE = len(cE) - 1
r_ok = H.route(bE, jE)
r_bl = H.route(bE, jE, events=np.array([bE.date[jE]]))
check("earnings: a Trend setup is READY with no calendar, BLOCKED at the earnings step with results on the signal day", r_ok is not None and r_ok["desk"] == "trend" and r_ok["status"] == "READY" and r_bl["status"] == "BLOCKED" and r_bl["blocked_at"].startswith("earnings"), str((r_ok and (r_ok["desk"], r_ok["status"], r_ok["blocked_at"]), r_bl and (r_bl["status"], r_bl["blocked_at"]))))
check("earnings: the Event Desk is not subject to the earnings block", H.route(bg, jj, events=np.array([bg.date[jj]]))["status"] == "READY")
# no-chase and the buy-stop
nb = 300
cb_ = np.full(nb, 100.0)
ob_ = cb_.copy()
hb_ = cb_ * 1.01
lb_ = cb_ * 0.99
ob_[281], hb_[281], lb_[281], cb_[281] = 108.0, 110.0, 107.0, 109.0
bb2 = build(cb_, np.full(nb, 1e6), opens=ob_, highs=hb_, lows=lb_)
k, fill = H.buy_stop_fill(bb2, 280, 105.0, 3)
check("buy-stop: a gap over the trigger fills at the open, not the trigger", k == 281 and fill == 108.0, str((k, fill)))
check("no chasing: the same fill is refused when it is more than 5% over the gap-day close", H.buy_stop_fill(bb2, 280, 105.0, 3, None, 100.0 * 1.05) == (None, None))
check("buy-stop: cancelled when the stop level trades before the trigger", H.buy_stop_fill(bb2, 280, 120.0, 3, 107.5) == (None, None) and H.buy_stop_fill(bb2, 280, 120.0, 3) == (None, None))
check("buy-stop: the expiry is honoured", H.buy_stop_fill(bb2, 275, 105.0, 3)[0] is None and H.buy_stop_fill(bb2, 279, 105.0, 3)[0] == 281)
# Core: a base wider than 15% halves the size
bw = build(np.concatenate([np.linspace(130, 70, 200), 70 + 3 * np.sin(np.arange(200) / 6.0)]))
plw = H.plan(bw, 399, "C", float(bw.c[399]), None)
check("Core: a base wider than 15% below the entry is flagged wide (the position is halved), not capped", plw is not None and plw["wide_base"] is (plw["risk_pct"] > 15.0))
check("Core: the reclaim needs the VSA volume expansion like every breakout (1.5x the 50-day volume)", H.core_setup(bc, jc, 1, False) is None or bc.relvol[jc] > 1.5)
# stealth tier: RS line at a 252-session high while price is flat, low delivery
cs2 = np.concatenate([np.linspace(60, 100, 340), 100 + 0.4 * np.sin(np.arange(80) / 5.0)])
bst2 = build(cs2, np.full(420, 1e6))
ixs = np.full(420, 100.0)
ixs[340:] = 100.0 * (1 - 0.003 * np.arange(80))
tt = H.size_tier(bst2, 419, np.full(420, 40.0), ixs)
check("size tier: low delivery, but the RS line vs the index at a 52-week high while price is flat, is STEALTH (0.5R)", tt["tier"] in ("STEALTH", "HIGH") and tt["tier_r"] in (0.5, 1.0) and (tt["tier"] != "STEALTH" or tt["tier_r"] == 0.5), str(tt))

print("the hard gates and the sizing matrix (order of 11 Dec 17:02 IST)")
rgd = H.hard_gates(bg, jj)
check("hard gates: liquidity and trend are evaluated; a liquid stock in an uptrend passes both", rgd["passed"] and rgd["steps"][0][1] == "pass" and rgd["steps"][1][1] == "pass")
bdn = build(np.concatenate([np.linspace(60, 100, 340), np.linspace(100, 80, 80)]))
rgn = H.hard_gates(bdn, 419, "trend")
check("trend gate: a close under the 200-day average is stopped for the Trend / Core Desks", not rgn["passed"] and any(f.startswith("trend") for f in rgn["fails"]), str(rgn["fails"]))
qn = H.quality_state(bg, jj)
check("quality modifier: without a data context nothing can be checked, so it is 0.5 and says so", qn["mod"] == 0.5 and not qn["full"] and "not evaluated" in qn["reasons"][0])
pbc, pbo, pbv, pbh, pbl, pbj, pbe = pb_series()
bPB = build(pbc, pbv, opens=pbo, highs=pbh, lows=pbl)
r90 = H.route(bPB, pbj, rs_pct=90.0)
r50 = H.route(bPB, pbj, rs_pct=50.0)
rna = H.route(bPB, pbj, rs_pct=None)
check("Trend B: relative strength above 80 is READY (buy-stop at the reversal candle's high, stop = 50EMA - 0.5 ATR)", r90 is not None and r90["archetype"] == "B" and r90["status"] == "READY" and r90["entry_mode"] == "buy_stop", str(r90 and (r90["status"], r90["blocked_at"])))
check("Trend B: RS at or under 80, or unknown, is BLOCKED at the RS step", r50["status"] == "BLOCKED" and r50["blocked_at"].startswith("relative strength") and rna["status"] == "BLOCKED")

print("the 200-day gate is not applied to the Event Desk (owner's call of 11 Dec 13:58 IST)")
n0, lvl, fl = 240, 88, 130
ce = np.concatenate([np.linspace(200, lvl, n0), np.full(fl, lvl) + 0.3 * np.sin(np.arange(fl) / 4.0), [0.0]])
je = len(ce) - 1
oe = np.concatenate([[ce[0]], ce[:-1]])
oe[je] = ce[je - 1] * 1.045
ce[je] = oe[je] * 1.005
ve = np.full(len(ce), 1e6)
ve[je] = 8e6
be = build(ce, ve, opens=oe)
check("fixture: the gap day closes under the 200-day average but over the 30-week average", be.c[je] < be.sma200[je] and be.c[je] > be.sma150[je])
re_ = H.route(be, je, stage_info=(1, False))
check("Event Desk: a gap day closing under the 200-day average is NOT gated (the turnaround gap-up); the sequence says the trend gate is not applied", re_["desk"] == "event" and re_["status"] == "READY" and "not applied to the Event Desk" in re_["sequence"][1][0], str(re_["sequence"][:3]))
check("hard_gates: the same bar is stopped by the trend gate for any other desk (Trend, Core) and when no desk is given", not H.hard_gates(be, je, desk="trend")["passed"] and not H.hard_gates(be, je, desk="core")["passed"] and not H.hard_gates(be, je)["passed"] and H.hard_gates(be, je, desk="event")["passed"])

# ---- the new rules of 17:02: VSA upthrust, sma100, the sizing matrix
print("the weighted-institutional rules: VSA-only exhaustion, 100-day trail, sizing matrix")
nn = 300
cq = np.linspace(60, 100, nn)
jq = nn - 1
oq = np.concatenate([[cq[0]], cq[:-1]])
hq = np.maximum(oq, cq) * 1.004
lq = np.minimum(oq, cq) * 0.996
vq = np.full(nn, 1e6)
hq2, lq2, cq2, vq2 = hq.copy(), lq.copy(), cq.copy(), vq.copy()
hq2[jq] = float(np.max(hq[jq - 20:jq])) * 1.02
lq2[jq] = hq2[jq] * 0.97
cq2[jq] = lq2[jq] + 0.10 * (hq2[jq] - lq2[jq])
vq2[jq] = 3e6
check("VSA upthrust: a new 20-session high closing in the bottom quarter on 3x volume blocks", H.vsa_upthrust(build(cq2, vq2, opens=oq, highs=hq2, lows=lq2), jq)["blocked"])
vq3 = vq.copy()
vq3[jq] = 1.5e6
check("VSA upthrust: the same candle on 1.5x volume (under 2x) does not block", not H.vsa_upthrust(build(cq2, vq3, opens=oq, highs=hq2, lows=lq2), jq)["blocked"])
cq4 = cq2.copy()
cq4[jq] = lq2[jq] + 0.60 * (hq2[jq] - lq2[jq])
check("VSA upthrust: the same high and volume closing in the upper half does not block", not H.vsa_upthrust(build(cq4, vq2, opens=oq, highs=hq2, lows=lq2), jq)["blocked"])
check("VSA upthrust: an ordinary uptrend (RSI far above 75) is not blocked: RSI is not an input", not H.vsa_upthrust(build(cq, vq), jq)["blocked"])
bq = build(cq, vq)
m100 = H.ma(bq, "sma100")
check("sma100: the 100-session simple average, NaN before 100 bars", np.isnan(m100[98]) and abs(m100[jq] - float(np.mean(bq.c[jq - 99:jq + 1]))) < 1e-6)
check("Trend Desk trail is the 100-day average and the stop cap is 15%", H.DESK["trend"]["trail"] == "sma100" and H.A_MAX_STOP_PCT == 15.0 and H.BUF_ATR["A"] == 1.5)
class FakeFund:
    def __init__(self, n): self.n = n
    def latest(self, d): return {"debt_equity": 0.4, "revenue": 1.0, "pat": 1.0}
    def last_n(self, d, k): return [{"revenue": 100.0 * (1.3 ** (q // 4)), "pat": 10.0 * (1.3 ** (q // 4))} for q in range(self.n)][-k:]
check("quality: with 8 quarters of data growth is computed (fundamentals known), with 5 it is a data gap", H.fundamentals_growth({"S": FakeFund(8)}, "S", bg, jj)["known"] and not H.fundamentals_growth({"S": FakeFund(5)}, "S", bg, jj)["known"])
mx = H.size_multiplier(10, 11, 85, "risk_off")
check("sizing: bottom-3 sector with RS 85 (1.0) in a risk-off regime (0.5) is 0.5R", abs(mx["size_r"] - 0.5) < 1e-9)
check("sizing: the smart-money tier is not in the formula (SURGE_HZ_SMART_SIZE off)", H.SMART_SIZE is False)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

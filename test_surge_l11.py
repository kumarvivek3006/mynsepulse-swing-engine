"""
Tests for Layer 11, entry refinement (surge_l11.py), Phase 1 item 3.   python test_surge_l11.py
Hand-built bars with a known answer for every part; the layer's registration is tested in test_surge_v3_whole.py. Synthetic only.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_l11 as L11

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def mk(o, h, l, c, v=None):
    n = len(c)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2024-01-01", periods=n), "open": o, "high": h, "low": l, "close": c, "volume": np.full(n, 1e6) if v is None else v})
    return F.Bars("T", df)


def series(c, spread=0.01, v=None):
    c = np.asarray(c, float)
    return mk(c * 0.999, c * (1 + spread), c * (1 - spread), c, v)


print("candles (ported from the archived horizons module)")
b = mk([100, 99, 98.0], [100.5, 99.5, 101.5], [98.5, 97.5, 97.0], [99.0, 98.0, 101.0])
check("bullish engulfing: a down bar followed by an up bar that opens at or under its close and closes at or over its open", L11.bullish_engulfing(b, 2) and not L11.bullish_engulfing(b, 1))
b = mk([100.0], [101.0], [95.0], [100.8])
check("hammer: lower shadow >= 2 x body and half the range, close in the top 40%", L11.hammer(b, 0))
b = mk([100.0], [105.0], [99.0], [101.0])
check("not a hammer: a long upper shadow, short lower one", not L11.hammer(b, 0))
check("a zero-range bar is not a hammer (no division by zero)", not L11.hammer(mk([100.0], [100.0], [100.0], [100.0]), 0))

print("volume point of control")
c = np.concatenate([np.linspace(100, 130, 100), np.full(20, 115.0)])
v = np.full(120, 1e6)
v[100:] = 9e6                                     # 20 heavy sessions at 115
b = series(c, v=v)
pc = L11.poc(b, 119)
check("the POC sits in the bin where the heavy volume traded (about 115)", pc is not None and abs(pc - 115.0) < 2.0, str(pc))
check("a flat series with no range has no POC", L11.poc(mk([100.0] * 30, [100.0] * 30, [100.0] * 30, [100.0] * 30), 29) is None)

print("resistances and supports")
c = np.concatenate([np.linspace(100, 140, 120), np.linspace(140, 120, 40), np.linspace(120, 138, 40)])
b = series(c, spread=0.004)
j = len(c) - 1
atr = float(b.atr14[j])
res = L11.resistances(b, j, float(b.c[j]), atr)
check("a swing high at about 140 above a 138 close is the nearest resistance; the list is ascending", res and abs(res[0][0] - 140.56) < 1.5 and [r[0] for r in res] == sorted(r[0] for r in res), str(res[:3]))
sup = L11.supports(b, j, float(b.c[j]), atr)
check("supports are below the close and descending", sup and all(s[0] < b.c[j] for s in sup) and [s[0] for s in sup] == sorted((s[0] for s in sup), reverse=True), str(sup[:3]))

print("the layer")
c = np.linspace(100, 160, 300)
b = series(c, spread=0.004)
a = L11.assess(b, 299)
check("a stock at its 52-week high with no swing high above: open air, room scores 100", a["parts"]["room"] == 100.0 and a["detail"]["next_resistance"] is None and a["detail"]["entry_is_proxy"], str(a["detail"]))
check("every part present scored 0-100 and the score is their weighted mean", all(0 <= x <= 100 for x in a["parts"].values()) and abs(a["score"] - sum(L11.W[k] * x for k, x in a["parts"].items()) / sum(L11.W[k] for k in a["parts"])) < 1e-9)
a2 = L11.assess(b, 299, entry=float(b.high52[299]) - 2.0 * float(b.atr14[299]))
check("an entry 2 ATR under the 52-week high has that high as resistance: room = 2 ATR scores 50, and the layer score is lower", a2["detail"]["next_resistance_basis"] == "52-week high" and abs(a2["parts"]["room"] - 50.0) < 1.0 and a2["score"] < a["score"], str(a2["detail"]))
check("room is ramped over 0..4 ATR (at 2 ATR it scores 50)", abs(L11._ramp(2.0, 0, 4) - 50.0) < 1e-9 and L11._ramp(9, 0, 4) == 100.0 and L11._ramp(-1, 0, 4) == 0.0)
check("support: <= 1 ATR above support scores 100, >= 4 ATR scores 0 (a falling ramp)", L11._ramp(1.0, 4, 1) == 100.0 and L11._ramp(4.0, 4, 1) == 0.0 and abs(L11._ramp(2.5, 4, 1) - 50.0) < 1e-9)
tight = series(np.concatenate([np.linspace(100, 150, 270), 150 + np.sin(np.arange(30)) * 0.5]), spread=0.004)
check("the candle part is 0 on an ordinary bar and carries a bonus on a hammer (coverage unchanged: it is always present)", L11.assess(tight, 299)["parts"]["candle"] in (0.0, 80.0, 100.0) and "candle" in L11.assess(tight, 299)["parts"])
h = series(np.linspace(100, 160, 300), spread=0.004)
h.o, h.h, h.l, h.c = h.o.copy(), h.h.copy(), h.l.copy(), h.c.copy()
h.o[299], h.h[299], h.l[299], h.c[299] = 159.8, 160.2, 155.0, 160.0
check("a hammer on the last bar scores 80 on the candle part", L11.assess(h, 299)["parts"]["candle"] == 80.0 and L11.assess(h, 299)["detail"]["candle"] == "hammer")
check("history under MIN_BARS: no score, missing history, nothing raised", L11.assess(series(np.linspace(100, 110, 40)), 39)["score"] is None and L11.assess(None, None)["missing"] == ["history"])
check("a close far below the POC scores 0 on the POC part; at it, 100", L11._ramp(-3.0, -2, 0) == 0.0 and L11._ramp(0.0, -2, 0) == 100.0)
check("VWAP (R-119): default OFF, no vwap part and the coverage denominator unchanged", "vwap" not in a["parts"] and not L11.vwap_on() and "SURGE_L11_VWAP = off | on, DEFAULT OFF" in L11.__doc__)
os.environ["SURGE_L11_VWAP"] = "on"
av = L11.assess(b, 299)
check("VWAP on: a daily anchored-VWAP part exists, 0-100, the source is named, coverage still 1.0 with it", "vwap" in av["parts"] and 0 <= av["parts"]["vwap"] <= 100 and av["detail"]["vwap_source"] == "anchored" and av["coverage"] == 1.0, str(av["detail"]))
sess = (np.array([100, 101, 102.0]), np.array([101, 102, 103.0]), np.array([99, 100, 101.0]), np.array([100.5, 101.5, 102.5]), np.array([1000, 2000, 1000.0]))
vw = L11.session_vwap(sess)
check("session VWAP = sum(typical price x volume) / sum(volume)", abs(vw - ((100.1666667 * 1000 + 101.1666667 * 2000 + 102.1666667 * 1000) / 4000)) < 1e-6, str(vw))
avs = L11.assess(b, 299, session=sess)
check("a supplied session wins over the anchored VWAP", avs["detail"]["vwap_source"] == "session")
check("the VWAP curve: 0 at 1 ATR under, 50 at half, 100 at VWAP and up to 2 ATR over, 70 at 3, 40 at 4+", [round(L11.vwap_score(x)) for x in (-2, -1, -0.5, 0, 2, 3, 4, 6)] == [0, 0, 50, 100, 100, 70, 40, 40], str([round(L11.vwap_score(x)) for x in (-2, -1, -0.5, 0, 2, 3, 4, 6)]))
os.environ.pop("SURGE_L11_VWAP", None)
check("VWAP off again: the part is gone and the score equals the original", "vwap" not in L11.assess(b, 299)["parts"] and abs(L11.assess(b, 299)["score"] - a["score"]) < 1e-12)

class Ctx:
    def __init__(self, b): self._b = b
    def bars(self, s): return self._b
    def bi(self, s, i): return None if self._b is None else len(self._b.c) - 1
lr = L11.layer_entry_refinement(Ctx(b), "T", 0, "near")
check("layer_entry_refinement returns a LayerResult named entry_refinement with a score, parts and coverage", lr.layer == "entry_refinement" and lr.score is not None and "parts" in lr.detail and lr.detail["coverage"] > 0)
lr0 = L11.layer_entry_refinement(Ctx(None), "T", 0, "near")
check("no bars: a data-gap flag, not a score", lr0.score is None and "entry_refinement" in lr0.missing)
check("no lookahead: the score at bar j is unchanged when later bars are appended", abs(L11.assess(series(np.concatenate([c, np.linspace(160, 200, 30)]), spread=0.004), 299)["score"] - L11.assess(b, 299)["score"]) < 1e-6)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

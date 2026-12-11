"""
Tests for Layer 10, price action (surge_l10.py), Phase 1 item 4.   python test_surge_l10.py
Proves the weekly trend, multi-timeframe agreement, beta and the differentiated OBV measure, that nothing re-counts Layer 6 (volumes can change without moving the score), and no lookahead.
Synthetic only.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_features as F
import surge_l10 as L10

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def series(c, spread=0.01, v=None, start="2023-01-02"):
    c = np.asarray(c, float)
    n = len(c)
    df = pd.DataFrame({"trade_date": pd.bdate_range(start, periods=n), "open": c * 0.999, "high": c * (1 + spread), "low": c * (1 - spread), "close": c, "volume": np.full(n, 1e6) if v is None else v})
    return F.Bars("T", df)


N = 400
rng = np.random.default_rng(5)
up = 100 * np.exp(np.cumsum(np.full(N, 0.0015) + rng.normal(0, 0.004, N)))
down = 100 * np.exp(np.cumsum(np.full(N, -0.0015) + rng.normal(0, 0.004, N)))
bu, bd = series(up), series(down)

print("weekly trend")
wk = L10.weekly_closes(bu, N - 1)
check("weekly closes are week-ending-Friday closes, about N/5 of them, and the last is today's close", 75 <= len(wk) <= 85 and wk.iloc[-1] == up[-1])
pu, pd_ = L10.weekly_parts(bu, N - 1), L10.weekly_parts(bd, N - 1)
check("a steady uptrend passes all four weekly tests (100)", pu["score"] == 100.0 and pu["close_over_30w"] and pu["ma30w_rising"] and pu["ema10w_over_ma30w"] and pu["higher_weekly_lows"], str(pu))
check("a steady downtrend passes none (0)", pd_["score"] == 0.0, str(pd_))
check("under 45 weeks of history there is no weekly trend (None), not a neutral fill", L10.weekly_parts(series(up[:150]), 149) is None)
check("no lookahead: the weekly score at bar j does not change when later bars are appended", L10.weekly_parts(series(np.concatenate([up[:300], down[:100]])), 299)["score"] == L10.weekly_parts(series(up[:300]), 299)["score"])

print("multi-timeframe agreement")
check("both up 100; weekly up with a daily pullback 70; daily up against a weak weekly 40; neither 0", [L10.mtf_score(100, True), L10.mtf_score(100, False), L10.mtf_score(50, True), L10.mtf_score(25, False)] == [100.0, 70.0, 40.0, 0.0])
check("daily_up needs close > 20EMA > 50EMA: true in the uptrend, false in the downtrend", L10.daily_up(bu, N - 1) and not L10.daily_up(bd, N - 1))
a = L10.assess(bu, N - 1)
check("the uptrend scores weekly 100 and mtf 100", a["parts"]["weekly"] == 100.0 and a["parts"]["mtf"] == 100.0 and a["detail"]["daily_up"], str(a["parts"]))
check("the downtrend scores 0 on both", L10.assess(bd, N - 1)["parts"]["weekly"] == 0.0 and L10.assess(bd, N - 1)["parts"]["mtf"] == 0.0)

print("beta")
ix_r = rng.normal(0.0004, 0.01, N)
ix = pd.Series(10000 * np.exp(np.cumsum(ix_r)), index=pd.bdate_range("2023-01-02", periods=N))
sym15 = pd.Series(100 * np.exp(np.cumsum(1.5 * ix_r)), index=ix.index)
b15 = series(sym15.to_numpy())
bt = L10.beta(b15, N - 1, ix)
check("a stock that moves 1.5x the index has beta about 1.5", bt is not None and abs(bt - 1.5) < 0.05, str(bt))
check("no index series (or under 60 common days): beta is None and is left out of the score, not guessed", L10.beta(b15, N - 1, None) is None and L10.beta(b15, N - 1, ix.iloc[:30]) is None and "beta" in L10.assess(b15, N - 1, None)["missing"] and "beta" not in L10.assess(b15, N - 1, None)["parts"])
check("beta score: 0.8-1.6 = 100, 0.65 = 80, 2.2 = 60, 2.6 = 20, 0.2 = 40", [round(L10.beta_score(x)) for x in (1.0, 0.65, 2.2, 2.6, 0.2)] == [100, 80, 60, 20, 40], str([L10.beta_score(x) for x in (1.0, 0.65, 2.2, 2.6, 0.2)]))
check("beta is part of the score when an index is supplied", "beta" in L10.assess(b15, N - 1, ix)["parts"] and L10.assess(b15, N - 1, ix)["detail"]["beta"] == round(bt, 2))

print("the differentiated OBV measure")
o = series(up)
o.obv = np.zeros(N)
o.obv[-1], o.obv[-1 - L10.OBV_WIN] = 5e6, 0.0
ag = L10.obv_agreement(o, N - 1)
o2 = series(up)
o2.obv = np.zeros(N)
o2.obv[-1 - L10.OBV_WIN] = 5e6
check("(price up, OBV up) = 100 and (price up, OBV down) = 0", ag == 100.0 and L10.obv_agreement(o2, N - 1) == 0.0, str((ag, L10.obv_agreement(o2, N - 1))))
od = series(down)
od.obv = np.zeros(N)
od.obv[-1] = 5e6
od2 = series(down)
od2.obv = np.zeros(N)
od2.obv[-1 - L10.OBV_WIN] = 5e6
check("(price down, OBV up) = 75 (bullish divergence) and (price down, OBV down) = 25", L10.obv_agreement(od, N - 1) == 75.0 and L10.obv_agreement(od2, N - 1) == 25.0)
fl = series(np.full(N, 100.0))
check("flat price: 50", L10.obv_agreement(fl, N - 1) == 50.0)
check("OBV is reported in detail but carried at weight 0: it is not a scored part", "obv_agreement" in a["detail"] and "obv" not in a["parts"] and L10.W["obv"] == 0.0)

print("nothing re-counts Layer 6")
v1 = series(up)
v2 = series(up, v=np.abs(rng.normal(1e6, 5e5, N)) * np.linspace(2.0, 0.2, N))          # a dry-up and a different OBV path, identical prices
check("changing volume (OBV, dry-up, volume trend) with prices fixed does not move the Layer 10 score", L10.assess(v1, N - 1, ix)["score"] == L10.assess(v2, N - 1, ix)["score"], str((L10.assess(v1, N - 1, ix)["score"], L10.assess(v2, N - 1, ix)["score"])))
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "surge_l10.py")).read()
code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
check("the module does not import Layer 6 and touches no obv_sma20 / obv_trend / dry-up / volume-average field", "surge_layers_a" not in code and "obv_trend" not in code and "obv_sma20" not in code and "dryup" not in code.replace("dry-up", "") and "vavg" not in code and "relvol" not in code)
check("the parts that can be scored are weekly, mtf, beta (and obv only at weight > 0)", set(L10.W) == {"weekly", "mtf", "beta", "obv"})

print("the layer")
class Data:  # noqa: D401
    index_close = ix
class Ctx:
    data = Data()
    def __init__(self, b): self._b = b
    def bars(self, s): return self._b
    def bi(self, s, i): return None if self._b is None else len(self._b.c) - 1
lr = L10.layer_price_action(Ctx(bu), "T", 0, "near")
check("layer_price_action returns a LayerResult named price_action with the parts", lr.layer == "price_action" and lr.score is not None and lr.detail["parts"]["weekly"] == 100.0 and lr.detail["coverage"] == 1.0, str(lr))
check("no bars: a data-gap flag", L10.layer_price_action(Ctx(None), "T", 0, "near").score is None)
check("under MIN_BARS: no score", L10.assess(series(up[:200]), 199)["score"] is None)
check("with OBV weight set above zero the OBV part is scored (the switch the item 8 check controls)", (lambda: (setattr(L10, "W", {**L10.W, "obv": 10.0}), "obv" in L10.assess(bu, N - 1, ix)["parts"])[1])())

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

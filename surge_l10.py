"""
surge_l10.py — LAYER 10, PRICE ACTION (Phase 1 item 4; owner's order of 12 Dec 2026). Registered as the funnel layer "price_action" (weight 5 / 4 / 4 in surge_core.WEIGHTS, unscored at 79e24f4).
Pure functions of one symbol's daily bars plus the index close. SURGE_V3_L10 off | shadow | on (default: follows SURGE_V3_PHASE1).

THE OWNER'S RULE (03:23 IST, 12 Dec): Layer 10 must NOT re-count OBV or volume dry-up from Layer 6 (accumulation), and it must not repeat the volume trend. It adds only what no live layer measures:
  weekly      the WEEKLY trend, beyond the 150-session proxy the stage layer uses: the weekly close over its 30-week average; that average rising over 4 weeks; the 10-week EMA over the 30-week
              average; higher weekly lows (the last 8 weeks' low above the 8 weeks before).  Four tests, 25 points each.  weight 40
  mtf         multi-timeframe AGREEMENT of the daily trend (close > 20EMA > 50EMA) with the weekly trend: both up 100; weekly up, daily pulling back 70; daily up against a weak weekly 40; neither 0.  weight 30
  beta        beta to the index over the last 126 sessions (daily returns), a tradability score for a swing: 0.8-1.6 = 100 (moves with the market, enough to pay); 0.5-0.8 or 1.6-2.2 fades to 60; outside
              40 / 20.  Missing index data leaves it out.  weight 15
  obv         A DIFFERENTIATED OBV measure: agreement of the 20-session OBV slope with the 20-session price slope (confirmation 100, divergence 0, flat 50). Layer 6 measures the 60-session OBV DRIFT
              as accumulation inside a flat base. This one is a short-window price-vs-OBV agreement and is carried at WEIGHT 0 (OBV_WEIGHT) until the item 8 correlation check against Layer 6's OBV part shows it
              adds information (|correlation| < 0.5); it is always computed and reported in `detail`.  weight 0
NOT INCLUDED, by the same rule: volume trend, volume dry-up, inverse delivery (Layer 6 / 7), and VSA (a later phase).
All thresholds are hand-set and env-overridable, none fitted. Item 8's mini-backtest decides whether a part is kept, re-weighted or carried at zero (never deleted).
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from e2_core import ema
from surge_core import LayerResult


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


W = {"weekly": _f("SURGE_L10_W_WEEKLY", "40"), "mtf": _f("SURGE_L10_W_MTF", "30"), "beta": _f("SURGE_L10_W_BETA", "15"), "obv": _f("SURGE_L10_W_OBV", "0")}      # OBV_WEIGHT = W["obv"]: 0 until the check
BETA_WIN = int(_f("SURGE_L10_BETA_WIN", "126"))
MIN_BARS = int(_f("SURGE_L10_MIN_BARS", "250"))
OBV_WIN = int(_f("SURGE_L10_OBV_WIN", "20"))


def weekly_closes(b, j: int) -> pd.Series:
    """Week-ending-Friday closes of the sessions up to bar j (the last, possibly part, week carries its latest close; nothing after j is used)."""
    s = pd.Series(b.c[:j + 1].astype(float), index=pd.DatetimeIndex(b.date[:j + 1]))
    return s.resample("W-FRI").last().dropna()


def weekly_parts(b, j: int) -> dict | None:
    wk = weekly_closes(b, j)
    if len(wk) < 45:
        return None
    wl = pd.Series(b.l[:j + 1].astype(float), index=pd.DatetimeIndex(b.date[:j + 1])).resample("W-FRI").min().dropna()
    ma30 = wk.rolling(30).mean()
    e10 = pd.Series(ema(wk.to_numpy(), 10), index=wk.index)
    t1 = bool(wk.iloc[-1] > ma30.iloc[-1])
    t2 = bool(ma30.iloc[-1] > ma30.iloc[-5])
    t3 = bool(e10.iloc[-1] > ma30.iloc[-1])
    t4 = bool(float(wl.iloc[-8:].min()) > float(wl.iloc[-16:-8].min()))
    return {"close_over_30w": t1, "ma30w_rising": t2, "ema10w_over_ma30w": t3, "higher_weekly_lows": t4, "score": 25.0 * (t1 + t2 + t3 + t4)}


def daily_up(b, j: int) -> bool:
    e = ema(b.c[:j + 1].astype(float), 50)
    e20 = ema(b.c[:j + 1].astype(float), 20)
    return bool(b.c[j] > e20[-1] > e[-1])


def mtf_score(weekly: float, d_up: bool) -> float:
    w_up = weekly >= 75.0
    return 100.0 if (w_up and d_up) else 70.0 if w_up else 40.0 if d_up and weekly >= 50.0 else 0.0


def beta(b, j: int, index_close) -> float | None:
    """OLS beta of the symbol's daily returns on the index's over the last BETA_WIN sessions, on the dates both have a close; None when the index is missing or under 60 common returns."""
    if index_close is None or len(index_close) < 60:
        return None
    s = pd.Series(b.c[max(0, j - BETA_WIN):j + 1].astype(float), index=pd.DatetimeIndex(b.date[max(0, j - BETA_WIN):j + 1]))
    ix = index_close.copy()
    ix.index = pd.DatetimeIndex(ix.index)
    both = pd.concat([s, ix.reindex(s.index)], axis=1).dropna()
    if len(both) < 60:
        return None
    r = both.pct_change().dropna()
    v = float(np.var(r.iloc[:, 1]))
    return None if v <= 0 else float(np.cov(r.iloc[:, 0], r.iloc[:, 1])[0, 1] / v)


def beta_score(x: float) -> float:
    if 0.8 <= x <= 1.6:
        return 100.0
    if 0.5 <= x < 0.8:
        return 60.0 + 40.0 * (x - 0.5) / 0.3
    if 1.6 < x <= 2.2:
        return 60.0 + 40.0 * (2.2 - x) / 0.6
    return 40.0 if x < 0.5 and x >= 0.0 else 20.0


def obv_agreement(b, j: int, win: int = OBV_WIN) -> float | None:
    """Short-window price-vs-OBV agreement: price up with OBV up 100 (confirmation); price up with OBV down 0 (bearish divergence); price down with OBV up 75 (bullish divergence, hidden
    accumulation); price down with OBV down 25 (confirmed weakness); 50 when price is flat (|move| < 1%). Differs from Layer 6's 60-session drift-in-a-base measure by construction (window, direction test, no flatness requirement)."""
    a = j - win
    if a < 1 or not np.isfinite(b.obv[j]) or not np.isfinite(b.obv[a]) or b.c[a] <= 0:
        return None
    pr = float(b.c[j] / b.c[a] - 1.0)
    ob = float(b.obv[j] - b.obv[a])
    if abs(pr) < 0.01:
        return 50.0
    if pr > 0:
        return 100.0 if ob > 0 else 0.0
    return 75.0 if ob > 0 else 25.0


def assess(b, j: int, index_close=None) -> dict:
    out = {"score": None, "parts": {}, "coverage": 0.0, "missing": [], "detail": {}}
    if b is None or j is None or j < MIN_BARS:
        out["missing"] = ["history"]
        return out
    d = {}
    wp = weekly_parts(b, j)
    if wp is None:
        out["missing"].append("weekly")
        weekly = None
    else:
        weekly = wp["score"]
        out["parts"]["weekly"] = weekly
        d["weekly"] = {k: v for k, v in wp.items() if k != "score"}
    if weekly is not None:
        du = daily_up(b, j)
        out["parts"]["mtf"] = mtf_score(weekly, du)
        d["daily_up"] = du
    bt = beta(b, j, index_close)
    if bt is None:
        out["missing"].append("beta")
    else:
        out["parts"]["beta"] = beta_score(bt)
        d["beta"] = round(bt, 2)
    ob = obv_agreement(b, j)
    d["obv_agreement"] = ob                              # always reported; counted only at OBV weight > 0
    if ob is not None and W["obv"] > 0:
        out["parts"]["obv"] = ob
    w = sum(W[k] for k in out["parts"])
    out["weights"] = {k: W[k] for k in out["parts"]}
    out["coverage"] = round(w / sum(v for v in W.values() if v > 0), 3) if w > 0 else 0.0
    out["score"] = float(sum(W[k] * v for k, v in out["parts"].items()) / w) if w > 0 else None
    out["detail"] = d
    return out


def layer_price_action(ctx, sym, i, horizon) -> LayerResult:
    """The funnel layer: registered in surge_report.LAYER_FNS only when SURGE_V3_L10 resolves to `on`."""
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    ix = getattr(getattr(ctx, "data", None), "index_close", None)
    a = assess(b, j, ix)
    if a["score"] is None:
        return LayerResult("price_action", reason="no price-action input for the symbol on this day", missing=["price_action"] + a["missing"])
    return LayerResult("price_action", score=a["score"], reason=f"weekly {a['parts'].get('weekly')}, mtf {a['parts'].get('mtf')}", missing=a["missing"],
                       detail={"parts": {k: round(v, 1) for k, v in a["parts"].items()}, "coverage": a["coverage"], **a["detail"]})

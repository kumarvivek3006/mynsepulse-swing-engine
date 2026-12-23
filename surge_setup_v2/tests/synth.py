"""Synthetic bars for the v2 tests: a smooth rising background plus explicit pattern bars, run through the engine's own feature builder."""
from __future__ import annotations
import math, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import e2_features as F


def background(n=320, start=60.0, end=100.0, amp=0.6, period=14, vol=1e6, rng=1.0):
    """Rising trend with a gentle cycle (pivots exist) and ~`rng` daily ranges."""
    out = []
    g = (end / start) ** (1 / (n - 1))
    for k in range(n):
        mid = start * g ** k + amp * math.sin(2 * math.pi * k / period)
        o, c = mid - 0.15, mid + 0.15
        out.append((o, max(o, c) + rng / 2, min(o, c) - rng / 2, c, vol))
    return out


def bars(rows, sym="TEST", start="2020-01-01"):
    d = pd.bdate_range(start, periods=len(rows))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"]); df["trade_date"] = d.date
    return F.compute_features(sym, df)


def flat(n, lvl, rng=1.0, vol=1e6, drift=0.0):
    return [(lvl + drift * k - 0.1, lvl + drift * k + rng / 2, lvl + drift * k - rng / 2, lvl + drift * k + 0.1, vol) for k in range(n)]


def mask_future(rows, t):
    """The same rows cut at bar t (bar t+1 onward removed)."""
    return rows[:t + 1]

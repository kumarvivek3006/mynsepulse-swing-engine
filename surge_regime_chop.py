"""
surge_regime_chop.py — R-119 item 7 (owner's order of 22 Dec 2026): a CHOPPINESS TERM for the swing regime label. SURGE_REGIME_CHOP = off | shadow | on, DEFAULT OFF (own variable; not the master).

The R-115 diagnosis found the regime score (index trend, breadth, VIX, sector participation, A/D; e2_regime) almost never reaches risk_off and does not see sideways, whipsawing markets: an index that crosses its 50-day average
every week scores like a calm trend. The term below measures how directional the Nifty 500 has been:
  er20      Kaufman efficiency ratio over 20 sessions = |close - close[-20]| / sum |daily change| (1 = a straight line, near 0 = noise)
  crosses   number of closes through the 50-day average in the last 40 sessions
  chop      0-100 trend clarity = 0.6 x ramp(er20, 0.10 -> 0.45) + 0.4 x (100 - ramp(crosses, 0 -> 4)); LOW = choppy
shadow: the layer's detail carries chop and `raw_with_chop` = (raw x 100 + chop x W) / (100 + W), W = SURGE_REGIME_CHOP_W (default 15, the weight of the sector or A/D component); the live score, state and size do not move.
on: the layer uses raw_with_chop (state, size multiplier and tilt follow it). It is the swing report's regime only: the position engine's frame (e2_regime.regime_frame) is NOT changed. Never raises; no index, or fewer than
60 sessions: the raw score stands. Every number is a hand-set design value, tested on the 8-year replay (research_21dec/r119_regime_chop.py), not fitted.
"""
from __future__ import annotations

import logging
import os

import numpy as np
import pandas as pd

log = logging.getLogger("surge.regime_chop")
ER_WIN, MA_WIN, CROSS_WIN = 20, 50, 40
ER_LO, ER_HI, CROSS_HI = 0.10, 0.45, 4.0


def mode() -> str:
    v = (os.environ.get("SURGE_REGIME_CHOP", "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("SURGE_REGIME_CHOP=%r is not off|shadow|on; using off", v)
        return "off"
    return v


def weight() -> float:
    try:
        w = float(os.environ.get("SURGE_REGIME_CHOP_W", "15"))
        if w != w or w < 0 or w > 100:
            raise ValueError(w)
        return w
    except ValueError:
        log.error("SURGE_REGIME_CHOP_W is not a number from 0 to 100; using 15")
        return 15.0


def _ramp(x, lo, hi):
    return np.clip((x - lo) / (hi - lo), 0.0, 1.0) * 100.0


def chop_frame(index_close: pd.Series) -> pd.DataFrame:
    """er20, crosses, chop (0-100, low = choppy) per date; every value on date d uses data <= d."""
    c = pd.Series(index_close).astype(float)
    er = (c - c.shift(ER_WIN)).abs() / c.diff().abs().rolling(ER_WIN).sum().replace(0, np.nan)
    ma = c.rolling(MA_WIN).mean()
    above = (c > ma).where(ma.notna())
    flips = above.diff().abs().fillna(0.0)
    crosses = flips.rolling(CROSS_WIN, min_periods=CROSS_WIN // 2).sum()
    chop = 0.6 * _ramp(er, ER_LO, ER_HI) + 0.4 * (100.0 - _ramp(crosses, 0.0, CROSS_HI))
    chop = chop.where(er.notna() & crosses.notna())
    return pd.DataFrame({"er20": er, "crosses": crosses, "chop": chop})


def with_chop(raw: float, chop: float | None, w: float | None = None) -> float:
    """(raw x 100 + chop x w) / (100 + w); unknown chop leaves raw."""
    w = weight() if w is None else w
    if chop is None or chop != chop or raw is None or raw != raw:
        return raw
    return float((raw * 100.0 + float(chop) * w) / (100.0 + w))


def for_ctx(ctx):
    """The chop frame aligned to ctx.panels.cal (position i = calendar day i), built once per ctx from the Nifty 500 (else the index series the panels were built on). None when there is no index."""
    k = ("regime_chop",)
    if k not in ctx.cache:
        fr = None
        try:
            ic = getattr(ctx.data, "index_close", None)
            if ic is not None and len(ic) >= 60:
                fr = chop_frame(pd.Series(ic).reindex(pd.DatetimeIndex(ctx.panels.cal)).ffill()).reset_index(drop=True)
        except Exception as exc:                                                        # noqa: BLE001
            log.error("SURGE|REGIME_CHOP|ERROR %s: %s", type(exc).__name__, str(exc)[:160])
        ctx.cache[k] = fr
    return ctx.cache[k]

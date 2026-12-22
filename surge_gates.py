"""
surge_gates.py — R-134 SEQUENTIAL GATES (owner's file of 23 Dec 2026, 00:53 IST). The signal is not a weighted average: regime -> sector -> structure -> setup -> weekly -> timing -> reward-to-risk, each binary, any fail = no trade.
RESEARCH MODULE: not imported by the live report, no switch, no table. Rules and thresholds: research_21dec/r134_prereg_23dec.md (fixed before the first run). Everything at bar j uses bars <= j only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import surge_detectors as D
import surge_taxonomy as TX

PRECEDENCE = ("spring", "event", "breakout", "cup_handle", "high_tight_flag", "flag_pennant", "pullback", "pocket_pivot")
SPEC = {**D.SPEC, "cup_handle": {"natural_horizon": 120, "order_valid": 0, "time_stop": 40}, "high_tight_flag": {"natural_horizon": 60, "order_valid": 0, "time_stop": 30}, "flag_pennant": {"natural_horizon": 60, "order_valid": 0, "time_stop": 30}}
CLOSE_ENTRY = ("breakout", "cup_handle", "high_tight_flag", "flag_pennant")                       # confirmed by the close over the pivot, bought at the next open
VOL_X, RR_MIN = 1.5, 2.0


def _rising(x, n=20):
    return x > x.shift(n)


class Gates:
    """Gates 1, 2 and 5 and the RS line for every (day, symbol) of the panels, computed once; 3, 4, 6 and 7 per symbol and bar."""

    def __init__(self, ctx, sector_gate: bool = True):
        P, d = ctx.panels, ctx.data
        self.ctx, self.sector_gate = ctx, sector_gate
        c = P.close
        ix = d.index_close.reindex(c.index).ffill()
        ma200 = c.rolling(200, min_periods=200).mean()
        has = ma200.notna()
        breadth = 100.0 * ((c > ma200) & has).sum(axis=1) / has.sum(axis=1).replace(0, np.nan)
        vix = d.vix.reindex(c.index).ffill()
        vp = vix.rolling(252, min_periods=200).rank(pct=True) * 100.0
        i200 = ix.rolling(200, min_periods=200).mean()
        self.regime_parts = pd.DataFrame({"vix_pct_lt70": vp < 70, "index_over_rising_200": (ix > i200) & _rising(i200), "breadth_gt50": breadth > 50})
        self.g1 = self.regime_parts.all(axis=1).to_numpy()
        comp = P.sector_comp
        s200, ma50 = comp.rolling(200, min_periods=200).mean(), c.rolling(50, min_periods=50).mean()
        srank = (comp / comp.shift(63) - 1.0).rank(axis=1, pct=True) * 100.0
        sb = pd.DataFrame({s: (c[m] > ma50[m]).sum(axis=1) / ma50[m].notna().sum(axis=1).replace(0, np.nan) for s in comp.columns for m in [[x for x in c.columns if P.sector_of.get(x) == s]]})
        ok = (srank >= 60) & (sb > 0.5) & (comp > s200) & _rising(s200)
        self.g2 = {s: ok[s].to_numpy() for s in comp.columns}
        w = c.resample("W-FRI").last()
        wi = ix.resample("W-FRI").last()
        w20 = w.rolling(20, min_periods=20).mean()
        wk = (w > w20) & _rising(w20, 4) & (w / w.shift(13) - 1.0).gt(wi / wi.shift(13) - 1.0, axis=0)
        wk = wk[wk.index <= c.index[-1]]                                                                 # a week's label is its Friday: usable from that day's close on, never before
        self.g5 = {s: a for s, a in zip(wk.columns, wk.reindex(c.index, method="ffill").fillna(False).to_numpy(bool).T)}
        rl = c.div(ix, axis=0)
        near = (rl >= 0.95 * rl.rolling(252, min_periods=200).max()).to_numpy()
        up = _rising(rl).to_numpy()
        self.rs_near = {s: near[:, k] for k, s in enumerate(c.columns)}
        self.rs_up = {s: up[:, k] for k, s in enumerate(c.columns)}
        self.row = {np.datetime64(x.date(), "D"): k for k, x in enumerate(c.index)}

    def regime(self, i): return bool(self.g1[i])

    def sector(self, s, i, setup=None):
        if not self.sector_gate or setup == "spring":
            return True
        g = self.g2.get(self.ctx.panels.sector_of.get(s))
        return bool(g is not None and g[i])

    def weekly(self, s, i): return bool(self.g5[s][i])

    def structure(self, s, b, j, i, setup=None):
        if setup == "spring":
            st, early = TX.stage(b, j)
            return bool((st == 1 or (st == 2 and early)) and self.rs_up[s][i])
        if not (np.isfinite(b.sma200[j]) and b.c[j] > b.sma200[j] and b.sma200_up[j] and self.rs_near[s][i]) or TX.stage(b, j)[0] != 2:
            return False
        lows = b.l[b.pivots_before("low", 5, j, lo=max(0, j - 120))][-3:]
        return bool(len(lows) == 3 and lows[0] < lows[1] < lows[2])


def _struct(fn, b, j):
    """A detector's candidate with its STRUCTURAL first target (no 1.5R floor)."""
    keep, D.RR_FLOOR = D.RR_FLOOR, 0.0
    try:
        return fn(b, j)
    finally:
        D.RR_FLOOR = keep


def patterns(b) -> dict:
    """{bar: (setup, pivot, stop, structural target)} of the close-confirmed base patterns the detectors module does not hold."""
    import e2_det_bases as BA
    out = {}
    for name in ("flag_pennant", "high_tight_flag", "cup_handle"):                                      # later names win on the same bar: the precedence order
        for c in getattr(BA, name)(b, {}, 252, b.n):
            j, m = c.idx, c.meta
            height = c.pivot * m["cup_depth"] / 100.0 if name == "cup_handle" else float(np.max(b.h[j - m["flag_len"] - 1:j])) * (1.0 - 1.0 / (1.0 + m["pole_gain"]))
            out[j] = (name, c.pivot, c.stop - 0.5 * float(b.atr14[j]), c.pivot + height)
    return out


def setups_at(b, j, pats: dict, armed: dict) -> list[dict]:
    """Gates 4 and 6: every setup whose signal bar is j, on volume. `armed` caches the breakout order known at the close of a bar."""
    v20 = b.vavg20[j]
    if not (np.isfinite(v20) and v20 > 0 and b.v[j] >= VOL_X * v20 and np.isfinite(b.atr14[j])):
        return []
    out, c = [], float(b.c[j])
    for name in ("spring", "event", "pullback", "pocket_pivot"):
        x = _struct(D.FN[name], b, j)
        if x is not None:
            out.append({"setup": name, "entry": x["entry"], "stop": x["stop"], "target": x["t1"], "max_fill": x.get("max_fill")})
    for k in range(j - 1, j - 4, -1):                                                                   # the breakout order armed in the last 3 sessions
        if k not in armed:
            armed[k] = _struct(D.breakout, b, k)
        a = armed[k]
        if a is not None:
            if c > a["pivot"] and all(b.c[m] <= a["pivot"] for m in range(k, j)):
                out.append({"setup": "breakout", "entry": c, "stop": a["stop"], "target": a["pivot"] + (a["pivot"] - a["base_low"]), "max_fill": None})
            break
    if j in pats:
        n, _pv, st, tg = pats[j]
        out.append({"setup": n, "entry": c, "stop": st, "target": tg, "max_fill": None})
    out = [x for x in out if 0 < x["stop"] < x["entry"]]
    for x in out:
        x["rr"] = (x["target"] - x["entry"]) / (x["entry"] - x["stop"])
    return sorted(out, key=lambda x: PRECEDENCE.index(x["setup"]))

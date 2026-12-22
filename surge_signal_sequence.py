"""
surge_signal_sequence.py — R-138 STATE x TRIGGER x CRITICAL CONFIRMATIONS (owner's file of 23 Dec 2026, 02:46 IST). Rules: research_21dec/r138_prereg_23dec.md.
`events(b, ctx_info)` returns every CORE event of a symbol (the bare trigger) with its state, every critical and soft confirmation as pass / fail, its levels and its invalidation.
A core event whose criticals all pass FIRES; one that fails any is "same setup, not picked". Research module: not imported by the live report.
"""
from __future__ import annotations

import numpy as np

import surge_state_machine as SM
from e2_core import ema
from surge_l11 import poc

STOP_ATR = {"breakout": 1.5, "pullback": 0.75, "pocket_pivot": 0.5, "episodic_pivot": 0.5, "flag": 0.5, "cup_handle": 0.5, "spring": 1.0, "reclaim200": 1.0}
HOLD = {"breakout": (40, 120), "pullback": (30, 60), "pocket_pivot": (30, 60), "episodic_pivot": (20, 20), "flag": (30, 60), "cup_handle": (40, 120), "spring": (60, 250), "reclaim200": (60, 250)}
SIZE = {1: 0.5, 2: 1.0, 3: 0.5}


def _ok(*x):
    return all(v is not None and np.isfinite(v) for v in x)


def _round_in(lo, hi):
    step = 10.0 ** np.floor(np.log10(lo)) / 2.0
    k = np.ceil(lo / step) * step
    if k <= lo:
        k += step
    return k <= hi


def _ev(trig, b, j, first, stop, mm, inval, crit, soft, **info):
    if not (_ok(stop, b.atr14[j]) and stop > 0):
        return None
    return {"trigger": trig, "j": j, "state": SM.state_before(b, first), "stop": float(stop), "mm": None if mm is None else float(mm), "inval": inval, "crit": crit, "soft": soft, "info": info}


def events(b, X) -> list[dict]:
    """X: callables of the shared market data for this symbol: X.weekly(j), X.regime(j), X.sector(j), X.rs(j), X.rsline_near(j). Bars up to each event bar only (the episodic pivot uses the session after the gap as its signal bar)."""
    if b.n < 300:
        return []
    if not hasattr(b, "_e10"):
        b._e10, b._e50 = ema(b.c, 10), ema(b.c, 50)
    SM.states(b)
    out = []
    piv_lo = {}
    for j in range(252, b.n):
        if not (_ok(b.atr14[j], b.vavg20[j], b.vavg50[j]) and b.vavg20[j] > 0):
            continue
        atr, c, vr = float(b.atr14[j]), float(b.c[j]), float(b.v[j] / b.vavg20[j])
        top8 = b.close_pos[j] > 0.875
        W, G = X.weekly(j), X.regime(j)
        soft0 = {"rs80": (X.rs(j) or 0) >= 80, "vol2x": vr >= 2.0, "clv75": bool(top8), "rsline": X.rsline_near(j)}
        # ---- S2 breakout
        a = j - 120
        p = a + int(np.argmax(b.h[a:j]))
        pv = float(b.h[p])
        if j - p >= 15 and c > pv and np.all(b.c[p + 1:j] <= pv):
            blo = float(np.min(b.l[p:j]))
            depth = 1 - blo / pv
            dry = float(np.mean(b.v[j - 10:j]) / np.mean(b.v[j - 60:j - 10])) if np.mean(b.v[j - 60:j - 10]) > 0 else np.inf
            hs = [float(b.h[k]) for k in b.pivots_before("high", 5, j, lo=j - 252)]
            pc = poc(b, j - 1)
            res = any(pv < x <= 1.03 * pv for x in hs) or (pc is not None and pv < pc <= 1.03 * pv) or _round_in(pv, 1.03 * pv)
            lows = b.l[[k for k in b.pivots_before("low", 5, j, lo=p)]] if len(b.pivots_before("low", 5, j, lo=p)) else []
            e = _ev("breakout", b, j, j, blo - 1.5 * atr, pv + (pv - blo), ("below", pv, 2),
                    {"depth_le_20": depth <= 0.20, "dryup_le_0.8": dry <= 0.8, "close_top_quarter": b.close_pos[j] > 0.75, "volume_1.5x": vr >= 1.5, "within_3pct_of_pivot": c <= 1.03 * pv,
                     "no_resistance_3pct": not res, "sector": X.sector(j), "weekly": W, "regime": G},
                    {**soft0, "base_gt25": j - p > 25, "rising_base_lows": len(lows) >= 2 and bool(np.all(np.diff(lows[-3:]) > 0))}, pivot=pv, base_len=j - p, depth=depth)
            if e: out.append(e)
        # ---- S2 pocket pivot
        if c > b.c[j - 1]:
            ks = np.arange(j - 10, j)
            dn = ks[b.c[ks] < b.c[ks - 1]]
            if len(dn) and b.v[j] > float(np.max(b.v[dn])):
                t40, l40 = float(np.max(b.h[j - 39:j + 1])), float(np.min(b.l[j - 39:j + 1]))
                loc = (_ok(b.high52[j]) and c >= 0.97 * b.high52[j]) or ((t40 - l40) / float(np.mean(b.c[j - 39:j + 1])) <= 0.20 and c >= 0.97 * t40)
                e = _ev("pocket_pivot", b, j, j, float(b.l[j]) - 0.5 * atr, t40 + (t40 - l40), ("below", float(b.l[j]), 1),
                        {"location": bool(loc), "close_top_quarter": b.close_pos[j] > 0.75, "above_10ema_or_50ema": c > b._e10[j] or c > b._e50[j], "weekly": W, "regime": G}, dict(soft0))
                if e: out.append(e)
        # ---- S2 / S3 pullback
        if c > b.ema20[j] and b.c[j - 1] <= b.ema20[j - 1]:
            pk = j - 20 + int(np.argmax(b.h[j - 20:j - 2]))
            hi = float(b.h[pk]); sw = float(np.min(b.l[pk - 60:pk + 1])); lo = float(np.min(b.l[pk:j + 1]))
            retr = (hi - lo) / (hi - sw) if hi > sw else np.nan
            sl = b.pivots_before("low", 5, pk, lo=pk - 120)
            up = _ok(b.sma50[j], b.sma200[j], b.sma50[j - 20], b.sma200[j - 20]) and c > b.sma50[j] > b.sma200[j] and b.sma50[j] > b.sma50[j - 20] and b.sma200[j] > b.sma200[j - 20] and bool(np.all(b.sma50[j - 19:j + 1] > b.sma200[j - 19:j + 1]))
            pvol = float(np.mean(b.v[pk:j])) / b.vavg50[j] if j > pk else 1.0
            e = _ev("pullback", b, j, j, lo - 0.75 * atr, lo + (hi - sw), ("below_or_ema50", lo, 1),
                    {"uptrend_20_sessions": bool(up), "prior_advance": (hi - sw) / sw >= 0.08 or hi - sw >= 3 * atr, "depth": bool(_ok(retr) and (0.38 <= retr <= 0.62 or 1.5 <= (hi - lo) / atr <= 3.0)),
                     "reclaim_volume_1.2x": vr >= 1.2, "low_above_prior_swing_low": (not len(sl)) or lo > float(b.l[sl[-1]]), "weekly": W, "regime": G},
                    {**soft0, "retr_45_55": bool(_ok(retr) and 0.45 <= retr <= 0.55), "pullback_dryup": pvol < 0.6, "above_prior_high": c > b.h[j - 1]}, swing_high=hi, pullback_low=lo, retr=retr)
            if e: out.append(e)
        # ---- S2 episodic pivot (signal = the session after the gap day g)
        g = j - 1
        if _ok(b.gap_pct[g], b.vavg20[g]) and b.vavg20[g] > 0 and b.gap_pct[g] > 4 and b.v[g] >= 5 * b.vavg20[g]:
            e = _ev("episodic_pivot", b, j, g, float(b.l[g]) - 0.5 * float(b.atr14[g]), None, ("below", float(b.l[g]), 1),
                    {"gap_day_close_top_half": b.close_pos[g] >= 0.5, "gap_not_filled": b.l[j] > b.c[g - 1], "weekly": X.weekly(g), "regime": X.regime(g)}, dict(soft0), gap_pct=float(b.gap_pct[g]))
            if e: out.append(e)
        # ---- S2 flag
        t = j - 15 + int(np.argmax(b.h[j - 15:j - 4]))
        fh = float(b.h[t])
        if fh >= float(np.max(b.h[t - 20:j])) and c > fh and np.all(b.c[t + 1:j] <= fh):
            pl = float(np.min(b.l[t - 20:t + 1])); pole = fh - pl; fl = float(np.min(b.l[t + 1:j]))
            if pole >= atr:
                pvm = float(np.mean(b.v[t - 20:t + 1]))
                e = _ev("flag", b, j, j, fl - 0.5 * atr, fh + pole, ("below", fl, 1),
                        {"pole_2atr": pole >= 2 * atr, "flag_depth_25_50": 0.25 <= (fh - fl) / pole <= 0.50, "flag_dryup": pvm > 0 and float(np.mean(b.v[t + 1:j])) <= 0.8 * pvm, "volume_1.5x": vr >= 1.5, "weekly": W, "regime": G},
                        dict(soft0), pole_atr=pole / atr)
                if e: out.append(e)
        # ---- S2 cup with handle
        for hl in range(5, 16):
            hs = j - hl
            hh = float(b.h[hs])
            if hs - 260 < 0 or hh < float(np.max(b.h[hs:j])) or not c > hh or not np.all(b.c[hs + 1:j] <= hh):
                continue
            q = hs - 260 + int(np.argmax(b.h[hs - 260:hs - 29]))
            lr = float(b.h[q])
            if not (0.90 * lr <= hh <= 1.05 * lr) or float(np.max(b.h[q + 1:hs])) > max(lr, hh):
                continue
            cl = float(np.min(b.l[q:hs + 1])); dep = (lr - cl) / lr
            if not 0.15 <= dep <= 0.60:
                continue
            hlo = float(np.min(b.l[hs:j]))
            e = _ev("cup_handle", b, j, j, hlo - 0.5 * atr, hh + (lr - cl), ("below", hlo, 1),
                    {"cup_depth_38_50": 0.38 <= dep <= 0.50, "handle_lt_half_cup": (hh - hlo) < 0.5 * (lr - cl), "handle_dryup": float(np.mean(b.v[hs:j])) <= 0.8 * float(b.vavg50[hs]), "volume_2x": vr >= 2.0, "weekly": W, "regime": G},
                    dict(soft0), cup_depth=dep, handle_len=hl)
            if e: out.append(e)
            break
        # ---- S1 200-day reclaim
        if _ok(b.sma200[j], b.sma200[j - 1]) and c > b.sma200[j] and b.c[j - 1] <= b.sma200[j - 1]:
            h40, l40 = float(np.max(b.h[j - 40:j])), float(np.min(b.l[j - 40:j]))
            e = _ev("reclaim200", b, j, j, l40 - 1.0 * atr, h40 + (h40 - l40), ("below", l40 - 1.0 * atr, 1),
                    {"prior_base_30pct": (h40 - l40) / float(np.mean(b.c[j - 40:j])) <= 0.30, "volume_1.5x": vr >= 1.5}, dict(soft0))
            if e: out.append(e)
        # ---- S1 spring: j = the last-point-of-support bar
        for r in range(j - 1, j - 11, -1):
            if r < 260:
                break
            if not c > b.h[r] or np.any(b.c[r + 1:j] > b.h[r]):
                continue
            hit = None
            for u in range(r, r - 6, -1):
                sup = float(np.min(b.l[u - 40:u]))
                if b.l[u] < sup and b.c[r] > sup and np.all(b.c[u:r] <= sup):
                    hit = (u, sup)
                    break
            if hit is None:
                break
            u, sup = hit
            slo = float(np.min(b.l[u:r + 1]))
            if float(np.min(b.l[r + 1:j + 1])) <= slo:
                break
            h40 = float(np.max(b.h[u - 40:u])); au = float(b.atr14[u]) if _ok(b.atr14[u]) else atr
            vu = float(b.v[u] / b.vavg20[u]) if _ok(b.vavg20[u]) and b.vavg20[u] > 0 else 1.0
            e = _ev("spring", b, j, u, slo - 1.0 * atr, h40 + (h40 - sup), ("below", sup - 1.0 * atr, 1),
                    {"prior_base_30pct": (h40 - sup) / float(np.mean(b.c[u - 40:u])) <= 0.30, "undercut_le_1.5atr": sup - slo <= 1.5 * au, "volume_signature": vu >= 2.0 or vu <= 0.8,
                     "reclaim_within_3": r - u <= 3, "ma200_not_steep_down": _ok(b.sma200[j], b.sma200[j - 20]) and b.sma200[j] / b.sma200[j - 20] - 1 >= -0.02}, dict(soft0), undercut_atr=(sup - slo) / au)
            if e: out.append(e)
            break
    return out


def size(e) -> float:
    s = e["soft"]
    return SIZE.get(e["state"], 0.0) * (0.5 + 0.5 * (sum(map(bool, s.values())) / len(s) if s else 0))

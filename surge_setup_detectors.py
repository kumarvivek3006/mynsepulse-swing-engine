# DIAGNOSTIC / REDUNDANT (owner's directive of 23 Dec 2026, R-157): the R-142 detectors are kept as a diagnostic reference only. The active setup code is surge_setup_v2/. Not imported by the live path.
"""
surge_setup_detectors.py — R-142 THE SEVEN SETUPS (owner's order of 23 Dec 2026, verbatim in research_21dec/r142_order_23dec.txt; resolutions in r142_prereg_23dec.md).
detect(b, t, piv, ctx) for each setup returns, when bar t is the setup's trigger bar (its CORE fired), a dict with every critical gate (pass / fail), the soft confirmations,
the organic levels (trigger, stop, T1 candidate, leg for the 1.272 extension, invalidation) and the pivot bars used; None otherwise. Every value reads bars <= t only. Research module.
"""
from __future__ import annotations

import numpy as np

SPEC = {"BOS_RETEST": dict(h=60, base=0.5, cool=10, valid=3), "ORDER_BLOCK": dict(h=120, base=1.0, cool=15, valid=3), "LIQUIDITY_SWEEP": dict(h=40, base=0.5, cool=10, valid=3),
        "FVG_FILL": dict(h=60, base=0.5, cool=10, valid=3), "PULLBACK": dict(h=60, base=1.0, cool=15, valid=3), "BO_PULLBACK": dict(h=120, base=1.0, cool=15, valid=3), "WYCKOFF_ACC": dict(h=250, base=0.5, cool=30, valid=5)}
ORDER = ("PULLBACK", "BO_PULLBACK", "BOS_RETEST", "ORDER_BLOCK", "WYCKOFF_ACC", "LIQUIDITY_SWEEP", "FVG_FILL")          # Section 4 tie-break
CANDLES = {"BOS_RETEST": ("engulfing", "hammer", "morning_star", "piercing", "strong"), "ORDER_BLOCK": ("engulfing", "hammer", "strong"), "LIQUIDITY_SWEEP": ("engulfing", "hammer", "morning_star", "piercing"),
           "FVG_FILL": ("engulfing", "hammer", "strong"), "PULLBACK": ("engulfing", "hammer", "strong"), "BO_PULLBACK": ("engulfing", "hammer", "morning_star", "strong"),
           "WYCKOFF_ACC": ("engulfing", "hammer", "morning_star", "piercing", "strong")}


def ok(*x):
    return all(v is not None and np.isfinite(v) for v in x)


def body(b, t):
    return abs(float(b.c[t]) - float(b.o[t]))


def avgbody(b, t):
    return float(np.mean(np.abs(b.c[t - 20:t] - b.o[t - 20:t])))


def cpos(b, t):
    r = float(b.h[t] - b.l[t])
    return (float(b.c[t]) - float(b.l[t])) / r if r > 0 else 0.5


def vx(b, t):
    return float(b.v[t] / b.vavg20[t]) if ok(b.vavg20[t]) and b.vavg20[t] > 0 else 0.0


def candles(b, t) -> set:
    """Section 0.5 candle patterns on bar t."""
    o, c, h, l, atr, ab = float(b.o[t]), float(b.c[t]), float(b.h[t]), float(b.l[t]), float(b.atr14[t]), avgbody(b, t)
    o1, c1 = float(b.o[t - 1]), float(b.c[t - 1])
    bd, lw, uw = abs(c - o), min(o, c) - l, h - max(o, c)
    out = set()
    if c > o and c1 < o1 and o <= c1 and c >= o1 and bd >= 0.5 * ab and abs(c1 - o1) >= 0.5 * ab: out.add("engulfing")
    if bd > 0 and lw >= 2.0 * bd and uw <= 0.5 * bd and cpos(b, t) >= 0.7: out.add("hammer")
    o2, c2 = float(b.o[t - 2]), float(b.c[t - 2])
    if c2 < o2 and o2 - c2 >= 1.0 * atr and abs(c1 - o1) <= 0.3 * (o2 - c2) and c > o and c > (o2 + c2) / 2: out.add("morning_star")
    if c > o and o < c1 and c1 < o1 and c > (o1 + c1) / 2: out.add("piercing")
    if bd >= 1.0 * atr and c > o and cpos(b, t) >= 0.7: out.add("strong")
    return out


def fib_near(anchor_lo, anchor_hi, levels, atr) -> float | None:
    """The first level within 0.5 ATR of the anchor (a price or a zone [lo, hi]), else None."""
    for x in levels:
        if anchor_lo - 0.5 * atr <= x <= anchor_hi + 0.5 * atr:
            return float(x)
    return None


def retr(L, H, rs):
    return [H - r * (H - L) for r in rs]


def ext(L, H, es):
    return [L + e * (H - L) for e in es]


def _out(name, b, t, core_info, crit, soft, trigger, stop, t1, leg, inval, pivots_used, fib):
    cd = candles(b, t)
    crit = {**crit, "rsi_zone": ok(b.rsi14[t]) and 50 < b.rsi14[t] <= 75, "candle_pattern": bool(cd & set(CANDLES[name])), "fib_confluence": fib is not None}
    return {"setup": name, "t": t, "crit": crit, "soft": soft, "trigger": float(trigger), "stop": float(stop), "t1": None if t1 is None else float(t1), "leg": leg, "inval": float(inval),
            "pivots": pivots_used, "fib": fib, "candle": sorted(cd & set(CANDLES[name])), "rsi": float(b.rsi14[t]) if ok(b.rsi14[t]) else None, **core_info}


def _soft_common(b, t, ctx, fib, anchor):
    atr = float(b.atr14[t])
    return {"rs80": (ctx.rs(t) or 0) >= 80, "vol2x": vx(b, t) >= 2.0, "close_top25": cpos(b, t) >= 0.75, "fib_exact": fib is not None and abs(fib - anchor) <= 0.25 * atr}


def bos_retest(b, t, P, ctx):
    atr = float(b.atr14[t])
    for bo in range(t - 3, t - 16, -1):
        sh = P.last("swing", "high", bo)
        if sh is None: continue
        S = float(b.h[sh])
        if not (b.c[bo] > S and b.c[bo - 1] <= S): continue
        lows = [k for k in range(bo + 3, t + 1) if b.l[k] <= S * 1.01]
        if not lows or lows[0] != t: return None
        pl = P.last("swing", "low", bo, before=sh)
        PL = float(b.l[pl]) if pl is not None else float(np.min(b.l[sh - 30:sh]))
        pl2 = P.last("swing", "low", bo, before=pl) if pl is not None else None
        ph2 = P.last("swing", "high", bo, before=sh)
        legs = retr(PL, S, (0.382, 0.5, 0.618)) + (ext(float(b.l[pl2]), float(b.h[ph2]), (1.272, 1.618)) if (pl2 is not None and ph2 is not None and pl2 < ph2) else [])
        fib = fib_near(S, S, legs, atr)
        prior_low = P.last("swing", "low", bo)
        crit = {"prior_swing_high_exists": sh + 5 >= bo - 30, "bos_volume": vx(b, bo) >= 1.2, "bos_close_quality": cpos(b, bo) >= 0.7, "bos_not_extended": b.c[bo] <= 1.05 * S,
                "retest_holds": b.l[t] <= S and b.c[t] > S, "no_close_below": b.c[t] > S - 0.5 * atr, "no_structure_failure": prior_low is None or bool(np.all(b.c[bo:t + 1] >= b.l[prior_low])),
                "no_panic_volume": not (b.c[t] < b.o[t] and vx(b, t) > 1.5)}
        nxt = [k for k in P.usable("swing", "high", t) if b.h[k] > b.h[t] * 1.0025]
        soft = {**_soft_common(b, t, ctx, fib, S), "retest_quiet": vx(b, t) < 0.7, "retest_fast": t - bo <= 5 + 3, "ema20_near": abs(float(b.ema20[t]) - S) <= atr}
        return _out("BOS_RETEST", b, t, {"anchor": S, "bo": bo}, crit, soft, b.h[t] * 1.0025, b.l[t] - 0.5 * atr, (float(b.h[nxt[-1]]) if nxt else None), (PL, S), b.l[t] - 0.5 * atr, [int(sh), int(bo)], fib)
    return None


def order_block(b, t, P, ctx):
    atr = float(b.atr14[t])
    for B in range(t - 4, t - 21, -1):
        if not (b.o[B] > b.c[B]): continue
        ih = float(np.max(b.h[B + 1:B + 4]))
        if ih < b.h[B] + atr: continue
        lo_, hi_ = float(b.l[B]), float(b.h[B])
        ret = [k for k in range(B + 4, min(B + 20, t) + 1) if b.l[k] <= hi_]
        if not ret or ret[0] != t or not b.c[t] > lo_ - 0.5 * atr: continue
        st = P.last("swing", "low", t, before=B)
        start = float(b.l[st]) if st is not None else lo_
        legs = retr(lo_, ih, (0.5, 0.618)) + retr(start, ih, (0.5, 0.618))
        fib = fib_near(lo_, hi_, legs, atr)
        crit = {"impulse_exists": ih - lo_ >= 2.0 * atr, "ob_is_last_down": b.c[B + 1] > b.o[B + 1], "ob_body_valid": body(b, B) >= 0.5 * avgbody(b, B), "ob_volume": vx(b, B) >= 1.2,
                "displacement_confirmed": bool(np.any(b.h[B + 1:B + 4] - b.l[B + 1:B + 4] >= 1.2 * atr)), "ob_holds": b.c[t] > lo_ - 0.5 * atr, "reaction_close_quality": cpos(b, t) >= 0.7,
                "reaction_volume": vx(b, t) < 0.7 or vx(b, t) >= 1.2, "no_impulse_failure": bool(np.all(b.c[B:t + 1] >= start))}
        nxt = [k for k in P.usable("swing", "high", t) if b.h[k] > ih]
        soft = {**_soft_common(b, t, ctx, fib, (lo_ + hi_) / 2), "big_impulse": ih - lo_ >= 3 * atr, "quiet_retest": vx(b, t) < 0.6, "ma_aligned": lo_ - atr <= float(b.ema20[t]) <= hi_ + atr}
        t1 = float(b.h[nxt[0]]) if nxt else ih + (ih - lo_)
        return _out("ORDER_BLOCK", b, t, {"anchor": (lo_ + hi_) / 2, "ob": B}, crit, soft, b.h[t] * 1.0025, lo_ - 0.5 * atr, t1, (start, ih), lo_ - 0.5 * atr, [int(B)] + ([int(st)] if st is not None else []), fib)
    return None


def liquidity_sweep(b, t, P, ctx):
    atr = float(b.atr14[t])
    for s in range(t, t - 4, -1):
        sl = P.last("swing", "low", s)
        if sl is None or sl + 5 < s - 20: continue
        L = float(b.l[sl])
        if not (b.l[s] < L) or np.any(b.l[sl + 6:s] < L): continue
        rec = [k for k in range(s, min(s + 3, t) + 1) if b.c[k] > L]
        if not rec or rec[0] != t: return None
        ph = P.last("swing", "high", s); pl = P.last("swing", "low", s, before=ph) if ph is not None else None
        legs = (retr(float(b.l[pl]), float(b.h[ph]), (0.5, 0.618, 0.786)) if pl is not None and ph is not None and pl < ph else [])
        fib = fib_near(float(b.l[s]), float(b.l[s]), legs, atr)
        crit = {"sweep_depth": b.l[s] >= L - 1.5 * atr, "reclaim_close_quality": cpos(b, t) >= 0.7, "sweep_volume": vx(b, s) >= 1.5 or vx(b, s) < 0.7, "reclaim_volume": vx(b, t) >= 1.2,
                "sweep_low_holds": bool(np.all(b.l[s + 1:t + 1] >= b.l[s])) if t > s else True}
        nxt = [k for k in P.usable("swing", "high", t) if b.h[k] > b.h[t] * 1.0025]
        soft = {**_soft_common(b, t, ctx, fib, float(b.l[s])), "single_bar": s == t, "strong_reclaim": body(b, t) >= 1.2 * avgbody(b, t)}
        soft["rs80"] = (ctx.rs(t) or 0) >= 70
        return _out("LIQUIDITY_SWEEP", b, t, {"anchor": float(b.l[s]), "sweep": s}, crit, soft, b.h[t] * 1.0025, b.l[s] - 0.5 * atr, (float(b.h[nxt[-1]]) if nxt else None),
                    ((float(b.l[pl]), float(b.h[ph])) if pl is not None and ph is not None else None), b.l[s] - 0.5 * atr, [int(sl)], fib)
    return None


def fvg_fill(b, t, P, ctx):
    atr = float(b.atr14[t])
    for i in range(t - 3, t - 24, -1):
        if not (b.l[i + 2] > b.h[i] and b.c[i + 1] > b.o[i + 1]) or i + 2 >= t: continue
        lo_, hi_ = float(b.h[i]), float(b.l[i + 2]); mid = lo_ + 0.5 * (hi_ - lo_)
        fills = [k for k in range(i + 3, min(i + 22, t) + 1) if b.l[k] <= mid]
        if not fills: continue
        f = fills[0]
        if t not in (f, f + 1) or not (b.c[t] > b.o[t]) or (t == f + 1 and b.c[f] > b.o[f]): continue
        st = P.last("swing", "low", t, before=i + 1)
        L = float(b.l[st]) if st is not None else float(b.l[i]); H = float(np.max(b.h[i:f]))
        fib = fib_near(lo_, hi_, retr(L, H, (0.5, 0.618)), atr)
        cd = candles(b, t)
        crit = {"fvg_recent": f - (i + 2) <= 20, "bar2_quality": body(b, i + 1) >= atr and cpos(b, i + 1) >= 0.75 and vx(b, i + 1) >= 1.5, "fvg_holds": b.c[f] > lo_ - 0.5 * atr,
                "continuation_bar": cpos(b, t) >= 0.7 or bool(cd & {"engulfing", "hammer"}), "bounce_volume": vx(b, t) >= 1.2, "impulse_structure_intact": bool(np.all(b.c[i:t + 1] >= b.l[i]))}
        nxt = [k for k in P.usable("swing", "high", t) if b.h[k] > b.h[t] * 1.0025]
        soft = {**_soft_common(b, t, ctx, fib, mid), "above_mid": b.c[t] > mid}
        return _out("FVG_FILL", b, t, {"anchor": mid, "fvg": i}, crit, soft, b.h[t] * 1.0025, lo_ - 0.5 * atr, (float(b.h[nxt[-1]]) if nxt else H + (H - L)), (L, H), lo_ - 0.5 * atr, [int(i)] + ([int(st)] if st is not None else []), fib)
    return None


def pullback(b, t, P, ctx):
    atr = float(b.atr14[t])
    pl = t - 10 + int(np.argmin(b.l[t - 10:t]))
    if not (b.l[pl] <= b.ema20[pl] or b.c[pl] < b.ema20[pl]): return None
    lvl = lambda k: max(float(b.ema20[k]), float(b.h[pl]))
    if not b.c[t] > lvl(t) or any(b.c[k] > lvl(k) for k in range(pl + 1, t)): return None
    sh = P.last("swing", "high", t, before=pl)
    if sh is None: return None
    sl = P.last("swing", "low", t, before=sh)
    if sl is None: return None
    SH, SL, PLo = float(b.h[sh]), float(b.l[sl]), float(b.l[pl])
    stack = lambda k: b.c[k] > b.ema20[k] > b.sma50[k] > b.sma200[k]
    rising = b.ema20[pl] > b.ema20[pl - 20] and b.sma50[pl] > b.sma50[pl - 20] and b.sma200[pl] > b.sma200[pl - 20]
    rr_ = (SH - PLo) / (SH - SL) if SH > SL else np.nan
    fib = fib_near(PLo, PLo, retr(SL, SH, (0.382, 0.5, 0.618)), atr)
    crit = {"strong_uptrend": bool(rising and all(stack(k) for k in range(max(sh - 20, 0), sh))), "prior_advance": (SH - SL) / SL >= 0.08 or SH - SL >= 3 * atr,
            "pullback_depth": bool(ok(rr_) and (0.38 <= rr_ <= 0.62 or 1.5 <= (SH - PLo) / atr <= 3.0)), "volume_dryup": int(np.sum(b.v[sh + 1:t] < 0.8 * b.vavg20[sh + 1:t])) >= 2,
            "rsi_reset": bool(np.any((b.rsi14[sh:t] >= 40) & (b.rsi14[sh:t] <= 55))), "higher_low": PLo > SL, "reclaim_quality": cpos(b, t) >= 0.7 and vx(b, t) >= 1.2}
    soft = {**_soft_common(b, t, ctx, fib, PLo), "depth_50": ok(rr_) and 0.45 <= rr_ <= 0.55, "duration_3_10": 3 <= t - sh <= 10, "above_prior_high": b.c[t] > b.h[t - 1], "touched_50": PLo <= b.sma50[pl] + 0.25 * atr}
    return _out("PULLBACK", b, t, {"anchor": PLo, "pl": pl}, crit, soft, b.h[t] * 1.0025, PLo - 0.5 * atr, SH, (SL, SH), PLo - 0.5 * atr, [int(sh), int(sl)], fib)


def bo_pullback(b, t, P, ctx):
    atr = float(b.atr14[t])
    for tp in range(t - 1, t - 6, -1):
        for bo in range(tp - 1, tp - 16, -1):
            a = bo - 120
            if a < 0: return None
            p = a + int(np.argmax(b.h[a:bo])); pv = float(b.h[p])
            if bo - p < 15 or not (b.c[bo] > pv and np.all(b.c[p + 1:bo] <= pv)): continue
            touch = [k for k in range(bo + 1, min(bo + 16, t + 1)) if b.l[k] <= pv * 1.01]
            if not touch or touch[0] != tp: return None
            rec = [k for k in range(tp + 1, t + 1) if b.c[k] > pv * 1.0025 or b.c[k] > b.h[tp]]
            if not rec or rec[0] != t: return None
            blo = float(np.min(b.l[p:bo]))
            fib = fib_near(float(b.l[tp]), float(b.l[tp]), retr(blo, float(b.h[bo]), (0.382, 0.5, 0.618)), atr)
            d1, d0 = float(np.mean(b.v[bo - 10:bo])), float(np.mean(b.v[bo - 60:bo - 10]))
            crit = {"base_exists": 1 - blo / pv <= 0.20 and pv - blo <= 3.0 * atr, "base_dryup": d0 > 0 and d1 < 0.8 * d0, "breakout_bar": vx(b, bo) >= 1.5,
                    "breakout_quality": cpos(b, bo) >= 0.75 and b.c[bo] <= 1.03 * pv, "pivot_holds": b.c[tp] > pv - 0.5 * atr, "pullback_quality": cpos(b, tp) >= 0.7 or "hammer" in candles(b, tp),
                    "pullback_volume": vx(b, tp) < 0.8}
            soft = {**_soft_common(b, t, ctx, fib, float(b.l[tp])), "base_gt25": bo - p > 25, "bo_vol2x": vx(b, bo) >= 2.0, "pb_2_7": 2 <= tp - bo <= 7}
            return _out("BO_PULLBACK", b, t, {"anchor": pv, "bo": bo}, crit, soft, b.h[t] * 1.0025, pv - 0.5 * atr, pv + (pv - blo), (blo, pv), pv - 0.5 * atr, [int(p), int(bo)], fib)
    return None


def wyckoff_events(b, P) -> dict:
    """{LPS bar: info} for every spring -> reclaim -> SOS -> LPS sequence of the symbol (each step reads only bars up to it)."""
    out = {}
    for sp in range(260, b.n):
        sc_lo = float(np.min(b.l[sp - 20:sp]))
        if not b.l[sp] < sc_lo: continue
        rc = [k for k in range(sp + 1, min(sp + 3, b.n - 1) + 1) if b.c[k] > sc_lo]
        if not rc: continue
        rc = rc[0]; scb = sp - 20 + int(np.argmin(b.l[sp - 20:sp]))
        if sp - 1 < scb + 3: continue
        ar = float(np.max(b.h[scb + 3:sp]))
        sos = next((k for k in range(rc + 1, min(rc + 30, b.n - 1) + 1) if b.c[k] > ar), None)
        if sos is None: continue
        lps = next((k for k in range(sos + 10, min(sos + 20, b.n - 1) + 1) if b.c[k] > ar and b.l[k] > b.l[sp]), None)
        if lps is not None and lps not in out:
            out[lps] = dict(sp=sp, sc_lo=sc_lo, scb=scb, rc=rc, ar=ar, sos=sos)
    return out


def wyckoff(b, t, P, ctx, W):
    w = W.get(t)
    if w is None: return None
    atr = float(b.atr14[t]); sp, rc, sos, ar = w["sp"], w["rc"], w["sos"], w["ar"]
    a = float(b.atr14[sp]) if ok(b.atr14[sp]) else atr
    rng = float(np.max(b.h[sp - 20:sp]) - np.min(b.l[sp - 20:sp]))
    top = float(np.max(b.h[sp - 60:sp]))
    fib = fib_near(float(b.l[t]), float(b.l[t]), retr(float(b.l[sp]), float(np.max(b.h[sp:t])), (0.5, 0.618)), atr)
    crit = {"base_exists": rng / float(np.mean(b.c[sp - 20:sp])) <= 0.20 or rng <= 4 * a, "spring_event": b.l[sp] >= w["sc_lo"] - 1.5 * a, "spring_volume": vx(b, sp) >= 1.5 or vx(b, sp) < 0.7,
            "reclaim_quality": cpos(b, rc) >= 0.7 and vx(b, rc) >= 1.2, "sos_event": vx(b, sos) >= 1.5, "lps_event": vx(b, t) < 0.7,
            "trend_context": ok(b.sma200[t], b.sma200[t - 20]) and b.sma200[t] / b.sma200[t - 20] - 1 >= -0.005}
    soft = {**_soft_common(b, t, ctx, fib, float(b.l[t])), "base_gt30": True, "sos_vol2x": vx(b, sos) >= 2.0}
    return _out("WYCKOFF_ACC", b, t, {"anchor": ar, "spring": sp}, crit, soft, b.h[t] * 1.0025, b.l[sp] - 1.0 * atr, (top if top > b.h[t] else None), (float(b.l[sp]), top), b.l[sp] - 1.0 * atr, [int(sp), int(sos)], fib)


SETUPS = {"BOS_RETEST": bos_retest, "ORDER_BLOCK": order_block, "LIQUIDITY_SWEEP": liquidity_sweep, "FVG_FILL": fvg_fill, "PULLBACK": pullback, "BO_PULLBACK": bo_pullback}

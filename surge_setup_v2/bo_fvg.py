"""SETUP BO_FVG (R-184, owner 25 Dec 2026 02:29 IST: "drop standalone FVG structure and combine it with Breakout Pullback. Also, keep one breakout pullback as
standalone structure"): a breakout pullback whose breakout leg left a fair-value gap.

  1. A tight base (the breakout-pullback base rule: 15-40 sessions, <= 20 % deep, <= 3 ATR range, volume dry-up) breaks out: the first close above its high (the pivot),
     on volume >= 1.5x with a close in the top quarter of the bar, within the last 15 sessions.
  2. The breakout leg leaves a strict 3-bar bullish fair-value gap whose middle bar is the breakout bar or the bar after it (a strong bar: body >= 1 ATR, close in the top
     quarter; bar 1's high below bar 3's low). Without a gap the breakout is the standalone BO_PULLBACK's, not this one.
  3. Price comes back and fills at least half of the gap while no close falls below min(gap bottom, pivot) - 0.5 ATR (the invalidation).
  4. On the fill bar or the next one a continuation bar closes strong (top 30 % of its range, an engulfing or a hammer) above the invalidation: ARMED, buy-stop above it.
     Stop = min(gap bottom, pivot) - 0.5 ATR. T1 = measured move (pivot + base height). Like the other smart-money setups it fills on a 15-minute close at or above the
     buy-stop (watchlist_flow.LTF_SETUPS).
Replay before this went in (R-183, research_21dec/r183_bofvg_and_late_retest_replay.py, >= Rs 50 crore, live levels v2, ladder exit, 0.5 % cost): 125 signals, 9 fills with the
close fill in seven years, +0.37R [-0.72, +1.72]; rare and not distinguishable from zero. The owner chose it over the standalone FVG fill (2024-26 -0.15R, 161 fills).
"""
from __future__ import annotations
from .definitions import fin, close_top, vol_ratio, engulfing, hammer, armed, forming
from .bo_pullback import base_before

NAME = "BO_FVG"
LOOKBACK = 15


def breakout_gap(b, k: int):
    """The fair-value gap of the breakout leg starting at breakout bar k: (bar 3 index, gap bottom = bar 1 high, gap top = bar 3 low) or None. Middle bar k or k + 1."""
    for b2 in (k, k + 1):
        b1, j = b2 - 1, b2 + 1
        if j >= b.n:
            continue
        a2 = b.atr14[b2]
        if fin(a2) and a2 > 0 and b.h[b1] < b.l[j] and b.c[b2] > b.o[b2] and (b.c[b2] - b.o[b2]) >= 1.0 * a2 and close_top(b, b2, 0.25):
            return j, float(b.h[b1]), float(b.l[j])
    return None


def evaluate_v2(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has BO_FVG; review R-189): the same breakout and gap, then the shared pullback-and-turn step: zone top = the gap's 50 % fill,
    invalidation = the lower of the gap bottom and the pivot - 0.5 ATR (close basis), a reversal bar within 5 sessions of the fill whose close holds that
    level - 0.25 ATR; stop under the pullback low - 0.5 ATR."""
    from . import retest as RT
    from .bo_pullback import breakouts
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for k, pivot, blo, n, vr in breakouts(b, t, RT.HORIZON):
        gap = breakout_gap(b, k)
        if gap is None or gap[0] > t:
            continue
        j, glo, ghi = gap
        ak = float(b.atr14[k]); half = glo + 0.5 * (ghi - glo); floor = min(glo, pivot)
        if j == t:
            return None
        r = RT.run(b, t, k, floor, ak, top=half, min_pull_atr=0.0, start=j + 1)
        if r["state"] in ("dead", "new_structure", "expired", "stale"):
            continue
        if r["state"] == "done":
            return None
        common = dict(zone=(glo, ghi), pivot=pivot, fvg_bar=j, breakout_bar=k, base_low=blo, rt_t1=pivot + (pivot - blo), **RT.forming_fields(r))
        if r["state"] == "wait_zone":
            return forming(NAME, t, f"a pullback into the breakout gap {glo:.2f}-{ghi:.2f} (50 % fill at {half:.2f}) holding above {r['inv']:.2f}", **common)
        if r["state"] == "wait_rev":
            return forming(NAME, t, f"a reversal candle in the breakout gap (pullback low {r['pull_low']:.2f}) holding above {r['inv']:.2f}", **common)
        checks = {"trigger": True, "volume": bool(vr >= 1.5), "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True, "breakout_volume_ratio": vr,
                  "pullback_volume_ratio": r["pull_vol"], "reversal": r["rev"], "base_len": n, "gap": [round(glo, 2), round(ghi, 2)]}
        return armed(NAME, b, t, r["stop"], pivot + (pivot - blo), "measured move (pivot + base height)", (blo, r["H"]), r["inv"], checks, half,
                     zone=(glo, ghi), pivot=pivot, fvg_bar=j, breakout_bar=k, fill_bar=r["z"], reversal=r["rev"], stop_basis="the pullback low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    """Breakouts are read oldest first within the last LOOKBACK sessions: after a real breakout, the base rule can also accept a window that contains the
    breakout bar itself (a "base" whose high is the breakout bar's high), and reading newest first would stop on that false breakout."""
    from .unified import fix_on
    if fix_on(NAME):
        return evaluate_v2(b, t, P, x)
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for k in range(max(61, t - LOOKBACK), t):
        base = base_before(b, k)
        if base is None:
            continue
        pivot, blo, n = base
        if not (b.c[k] > pivot and b.c[k - 1] <= pivot):                              # k = the first close above the base high
            continue
        vr = vol_ratio(b, k)
        if not (vr is not None and vr >= 1.5 and close_top(b, k, 0.25)):
            continue                                                                   # not a volume breakout
        gap = breakout_gap(b, k)
        if gap is None or gap[0] > t:
            continue                                                                   # no gap in the breakout leg: the standalone BO_PULLBACK's case
        j, glo, ghi = gap
        inv = min(glo, pivot) - 0.5 * float(atr)
        if any(b.c[q] < inv for q in range(k + 1, t)):
            continue                                                                   # the breakout failed before the fill
        half = glo + 0.5 * (ghi - glo)
        fills = [q for q in range(j + 1, t + 1) if b.l[q] <= half]
        if not fills:
            if j == t:
                return None
            return forming(NAME, t, f"a pullback into the breakout gap {glo:.2f}-{ghi:.2f} (50 % fill at {half:.2f}) holding above {inv:.2f}",
                           zone=(glo, ghi), pivot=pivot, fvg_bar=j, breakout_bar=k, base_low=blo)
        tf = fills[0]
        if t not in (tf, tf + 1):
            return None                                                                # the fill came and went without a continuation bar
        cont = bool(close_top(b, t, 0.30) or engulfing(b, t) or hammer(b, t))
        if not cont or not b.c[t] > inv:
            return None
        rv = vol_ratio(b, t)
        checks = {"trigger": True, "volume": bool(vr >= 1.5), "close_quality": close_top(b, t, 0.30), "candle": cont, "hold": bool(b.c[t] > inv),
                  "breakout_volume_ratio": vr, "retest_volume_ratio": rv, "base_len": n, "gap": [round(glo, 2), round(ghi, 2)]}
        H = float(max(b.h[k:t + 1]))
        return armed(NAME, b, t, inv, pivot + (pivot - blo), "measured move (pivot + base height)", (blo, H), inv, checks, half,
                     zone=(glo, ghi), pivot=pivot, fvg_bar=j, breakout_bar=k, fill_bar=tf, stop_basis="the lower of the gap bottom and the pivot - 0.5 ATR")
    return None

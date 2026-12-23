"""SETUP 4 FVG_FILL: a strict 3-bar bullish fair-value gap on a strong bar is filled at least halfway and a continuation bar closes strong."""
from __future__ import annotations
from .definitions import fin, close_top, vol_ratio, armed, forming, engulfing, hammer, nearest_pivot_high_above

NAME = "FVG_FILL"


def find_fvg(b, t: int):
    """Most recent gap with bar3 in t-20..t-1: (bar3 index j, gap_lo = bar1.high, gap_hi = bar3.low) or None."""
    for j in range(t - 1, max(22, t - 20) - 1, -1):
        b1, b2 = j - 2, j - 1
        atr = b.atr14[b2]
        if not fin(atr) or atr <= 0:
            continue
        if b.h[b1] < b.l[j] and b.c[b2] > b.o[b2] and (b.c[b2] - b.o[b2]) >= 1.0 * atr and close_top(b, b2, 0.25):
            return j, float(b.h[b1]), float(b.l[j])
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    f = find_fvg(b, t)
    if f is None:
        return None
    j, glo, ghi = f
    inv = glo - 0.5 * float(atr)
    if any(b.c[k] < inv for k in range(j + 1, t)):
        return None
    half = glo + 0.5 * (ghi - glo)
    fills = [k for k in range(j + 1, t + 1) if b.l[k] <= half]
    if not fills:
        return forming(NAME, t, f"a 50 % fill of the gap {glo:.2f}-{ghi:.2f} (to {half:.2f})", zone=(glo, ghi), fvg_bar=j)
    tf = fills[0]
    if t not in (tf, tf + 1):
        return None
    vr = vol_ratio(b, j - 1)
    cont = bool(close_top(b, t, 0.30) or engulfing(b, t) or hammer(b, t))
    checks = {"trigger": True, "volume": bool(vr is not None and vr >= 1.5), "close_quality": close_top(b, t, 0.30), "candle": cont, "hold": bool(b.c[t] > inv), "bar2_volume_ratio": vr}
    L, H = float(b.l[j - 2]), float(max(b.h[j:t + 1]))
    t1 = nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025)
    if t1 is None and H > b.h[t] * 1.0025:
        t1, name = H, "measured move (gap leg high)"
    else:
        name = "prior swing high"
    return armed(NAME, b, t, inv, t1, name, (L, H), inv, checks, half, zone=(glo, ghi), fvg_bar=j, fill_bar=tf)

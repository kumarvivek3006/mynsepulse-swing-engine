"""SETUP 5 PULLBACK (in a strong trend): after an advance of at least 8 % or 3 ATR, price pulls back to the 20 EMA on drying volume with an RSI reset, and a reversal candle prints there."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio50, armed, forming, engulfing, hammer, strong_close, nearest_pivot_high_above, morning_star, piercing

NAME = "PULLBACK"
ZONE_ATR = 0.5                         # "somewhat close": within half a day's range of the support level
FIB_RETRACE = (0.382, 0.5, 0.618)
MAX_RETRACE = 0.786                    # deeper than this is a failed trend, not a pullback
MIN_PULLBACK_ATR = 1.0                 # at least one ATR off the high, or it is noise


def evaluate(b, t: int, P, x=None) -> dict | None:
    from .unified import pullback_zone_mode                                              # the switch is read in unified (this module stays pure)
    mode = pullback_zone_mode()
    from .unified import fix_on
    if fix_on(NAME):                                                                     # R-190: the owner's support set (SUPPORT_FAMILIES), distinct-family confluence
        return evaluate_zone(b, t, P, x, dict(V2, fix=True))
    if mode == "on":
        return evaluate_zone(b, t, P, x)
    if mode == "v2":
        return evaluate_zone(b, t, P, x, V2)
    atr = b.atr14[t]
    if not fin(atr, b.ema20[t]) or atr <= 0 or t < 240:
        return None
    hb = int(t - 20 + np.argmax(b.h[t - 20:t + 1]))                                        # the recent swing high, last 20 sessions
    if hb >= t:
        return None
    k = hb
    stack = all(fin(b.ema20[q], b.sma50[q], b.sma200[q]) and b.ema20[q] > b.sma50[q] > b.sma200[q] for q in range(k - 19, k + 1)) and b.sma50[k] > b.sma50[k - 20] and b.sma200[k] > b.sma200[k - 20]
    if not stack:
        return None
    lo = P.last("swing", "low", t, before=hb)
    if lo is None:
        return None
    L, H = float(b.l[lo]), float(b.h[hb])
    if not (H / L - 1.0 >= 0.08 or H - L >= 3.0 * atr):
        return None
    touched = [q for q in range(hb + 1, t + 1) if b.l[q] <= b.ema20[q] or b.c[q] < b.ema20[q]]
    if not touched:
        return forming(NAME, t, f"a pullback to the 20 EMA ({b.ema20[t]:.2f})", swing_high=H)
    if not (b.l[t] <= b.ema20[t] * 1.005):
        return None
    depth = (H - b.l[t]) / (H - L) if H > L else 0.0
    depth_atr = (H - b.l[t]) / atr
    pb = range(hb + 1, t + 1)
    rmin = float(np.nanmin(b.rsi14[hb + 1:t + 1]))
    dry = sum(1 for q in pb if (vr := vol_ratio50(b, q)) is not None and vr < 0.8)
    c3 = bool(hammer(b, t) or engulfing(b, t) or strong_close(b, t, atr))
    checks = {"trigger": bool((0.38 <= depth <= 0.62 or 1.5 <= depth_atr <= 3.0) and 40.0 <= rmin <= 55.0), "volume": bool(dry >= 2), "close_quality": close_top(b, t, 0.30),
              "candle": c3, "hold": bool(b.c[t] >= b.ema20[t] - 0.5 * atr), "depth": round(float(depth), 3), "depth_atr": round(float(depth_atr), 2), "rsi_reset_min": round(rmin, 1), "dry_days": dry}
    return armed(NAME, b, t, b.l[t] - 0.5 * atr, nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025) or (H if H > b.h[t] * 1.0025 else None), "prior 5-5 pivot high", (L, H),
                 b.l[t] - 0.5 * atr, checks, float(b.l[t]), swing_high=H)


# ----------------------------------------------------------------------------------------------------------------------------------------------
# R-165 (owner, 24 Dec 2026 00:47 IST): "is pullback only validated when the price touches 20 EMA? 1. Price doesn't exactly touch 20 EMA but somewhat close
# to that, forms a reversal pattern and gets back into trend continuation. 2. Price touches the support level (I prefer fib pivot points), forms a reversal
# candle like hammer and trend continues with next strong candle." Fib pivot points: weekly and monthly (owner 00:53 IST).
# A support ZONE replaces the exact 20-EMA touch. Supports (point in time, all computed from bars <= t):
#   the 20 EMA; the 50-day average; the 38.2 / 50 / 61.8 % retracements of the advance (real swing low -> the recent high);
#   Fibonacci pivot points P / S1 / S2 of the previous completed WEEK and MONTH (P = (H + L + C) / 3; S1 = P - 0.382 (H - L); S2 = P - 0.618 (H - L));
#   the old breakout level (the last confirmed swing high before the advance that price broke above: resistance turned support).
# The reversal bar (or the bar before it) reaches within 0.5 ATR of a support and the close holds above it - 0.5 ATR. A reversal pattern is REQUIRED (hammer,
# bullish engulfing, piercing line, morning star, inside-bar break, strong bullish close). Entry: buy-stop above the reversal bar's high (the next strong
# candle confirms). Stop: under the lower of the reversal low and the support, - 0.5 ATR. Two or more supports in the zone = confluence (a conviction tilt).
# ----------------------------------------------------------------------------------------------------------------------------------------------
def _period_key(d, period: str):
    days = d.astype("datetime64[D]")
    if period == "week":
        return days - ((days.astype("int64") + 3) % 7).astype("timedelta64[D]")            # the Monday of the week (1970-01-01 was a Thursday)
    return days.astype("datetime64[M]")


def fib_pivots(b, t: int, period: str, full: bool = False) -> dict | None:
    """Fibonacci pivot points of the previous COMPLETED week or month before bar t (never the period bar t sits in)."""
    if t < 1:
        return None
    key = _period_key(b.date[:t + 1], period)
    prev = key[key < key[t]]
    if not len(prev):
        return None
    sel = np.where(key == prev.max())[0]
    H, L, C = float(np.max(b.h[sel])), float(np.min(b.l[sel])), float(b.c[sel[-1]])
    if not (fin(H, L, C) and H > L):
        return None
    pp = (H + L + C) / 3.0
    r = H - L
    out = {"P": pp, "S1": pp - 0.382 * r, "S2": pp - 0.618 * r}
    if full:                                                                             # R-166: in an uptrend the prior period's R levels are support too (ETERNAL 22 Dec: monthly R2)
        out.update({"S3": pp - r, "R1": pp + 0.382 * r, "R2": pp + 0.618 * r, "R3": pp + r})
    return out


def inside_break(b, t: int) -> bool:
    """Bar t-1 inside bar t-2, and bar t closes above bar t-1's high."""
    return bool(t >= 2 and b.h[t - 1] <= b.h[t - 2] and b.l[t - 1] >= b.l[t - 2] and b.c[t] > b.h[t - 1] and b.c[t] > b.o[t])


def reversal(b, t: int, atr: float) -> str | None:
    for nm, ok in (("bullish_engulfing", engulfing(b, t)), ("hammer", hammer(b, t)), ("morning_star", morning_star(b, t, atr)), ("piercing_line", piercing(b, t)),
                   ("inside_bar_break", inside_break(b, t)), ("strong_bullish_close", strong_close(b, t, atr))):
        if ok:
            return nm
    return None


def rejection(b, t: int) -> bool:
    """R-166 (owner 24 Dec 02:04 IST, ETERNAL 22 Dec): a rejection candle at support that is not a textbook hammer - lower wick >= 1.5x the body and >= 40 % of
    the range, close in the upper half of the range."""
    rng = float(b.h[t] - b.l[t])
    body = abs(float(b.c[t] - b.o[t])); lower = float(min(b.o[t], b.c[t]) - b.l[t])
    return bool(rng > 0 and lower >= 1.5 * body and lower >= 0.4 * rng and (b.c[t] - b.l[t]) / rng >= 0.5)


def family(name: str) -> str:
    """R-190: the support family of a support name - confluence counts distinct families, not levels."""
    for f in ("weekly Fib pivot", "monthly Fib pivot"):
        if name.startswith(f.split(" Fib")[0]) and "Fib pivot" in name:
            return f
    return name


def supports(b, t: int, P, L: float, H: float, lo_bar: int, hb: int, full: bool = False, pivots: str = "both", fix: bool = False) -> list[tuple[float, str]]:
    """fix (R-190, review R-189: 15 supports covered 94 % of the leg): the owner's set only - the 20 EMA, the weekly and monthly Fib pivots, the old breakout level;
    the 50-day average and the Fib retracements are left out."""
    out: list[tuple[float, str]] = []
    if fin(b.ema20[t]):
        out.append((float(b.ema20[t]), "20 EMA"))
    if not fix:
        if fin(b.sma50[t]):
            out.append((float(b.sma50[t]), "50-day average"))
        for f in FIB_RETRACE:
            out.append((H - f * (H - L), f"{100 * f:.1f} % retracement"))
    for per, nm in ((("month", "monthly"),) if pivots == "monthly" else (("week", "weekly"), ("month", "monthly"))):
        fp = fib_pivots(b, t, per, full)
        if fp:
            out.extend((v, f"{nm} Fib pivot {k}") for k, v in fp.items())
    olds = [int(k) for k in P.usable("swing", "high", hb) if lo_bar < k < hb and b.h[k] < H]
    if olds:
        k = olds[-1]
        if any(b.c[q] > b.h[k] for q in range(k + 1, hb + 1)):
            out.append((float(b.h[k]), "old breakout level"))
    return [(v, n) for v, n in out if fin(v) and L < v < H]


V1 = {"levels": "v1", "touch": "loose", "rejection": False, "confirm": False, "pivots": "both"}           # R-165 as shipped (SURGE_PULLBACK_ZONE=on)
# R-166 (SURGE_PULLBACK_ZONE=v2; owner 24 Dec 02:07 IST "yes please" to the replay of four changes): pivot R1-R3 and S3 as supports; the touched-and-held test;
# a rejection candle (not a textbook hammer) counts, but needs the next candle to confirm it; a textbook reversal is entered on its own break.
V2 = {"levels": "v2", "touch": "tight", "rejection": True, "confirm": "rejection_only"}


def evaluate_zone(b, t: int, P, x=None, opts: dict | None = None) -> dict | None:
    """opts (R-166): levels v1 (pivot P/S1/S2) | v2 (+ S3, R1-R3); touch loose (low at or under the level + 0.5 ATR, close above level - 0.5 ATR) | tight (low
    within +/- 0.5 ATR of the level, close above it; the named support is the level nearest the low); rejection: also accept a rejection candle; confirm: the
    reversal candle is bar t-1 and bar t confirms it (closes above its high), entry above bar t (the 'wait for the next candle' style, for the replay)."""
    o = dict(V1, **(opts or {}))
    if o["confirm"] == "rejection_only":                                                 # textbook reversal: enter on its break; a rejection candle needs the next candle
        own = evaluate_zone(b, t, P, x, dict(o, confirm=False, rejection=False))
        if own and own.get("stage") == "ARMED":
            return own
        conf = evaluate_zone(b, t, P, x, dict(o, confirm=True, rejection=True))
        if conf and conf.get("reversal") == "rejection_candle":
            return conf
        return own
    if o["confirm"]:
        if t < 1:
            return None
        prev = evaluate_zone(b, t - 1, P, x, dict(o, confirm=False))
        if not prev or prev.get("stage") != "ARMED" or not (b.c[t] > b.h[t - 1] and b.c[t] > b.o[t]):
            return None
        atr_t = float(b.atr14[t])
        return armed(NAME, b, t, prev["stop"], prev["t1_struct"], prev["t1_name"], prev["leg"], prev["stop"], prev["checks"], prev.get("fib_anchor") or float(b.l[t - 1]),
                     swing_high=prev.get("swing_high"), variant="zone_confirm", confluence=prev.get("confluence"), zone_support=prev.get("zone_support"),
                     zone_name=prev.get("zone_name"), reversal=prev.get("reversal"), stop_basis=prev.get("stop_basis"), support_levels=prev.get("support_levels")) if atr_t > 0 else None
    atr = b.atr14[t]
    if not fin(atr, b.ema20[t]) or atr <= 0 or t < 240:
        return None
    atr = float(atr)
    hb = int(t - 20 + np.argmax(b.h[t - 20:t + 1]))
    if hb >= t:
        return None
    k = hb
    stack = all(fin(b.ema20[q], b.sma50[q], b.sma200[q]) and b.ema20[q] > b.sma50[q] > b.sma200[q] for q in range(k - 19, k + 1)) and b.sma50[k] > b.sma50[k - 20] and b.sma200[k] > b.sma200[k - 20]
    if not stack:
        return None
    lo = P.last("swing", "low", t, before=hb)
    if lo is None:
        return None
    L, H = float(b.l[lo]), float(b.h[hb])
    if not (H / L - 1.0 >= 0.08 or H - L >= 3.0 * atr):
        return None
    sup = supports(b, t, P, L, H, int(lo), hb, o["levels"] == "v2", o["pivots"], bool(o.get("fix")))
    low2 = float(min(b.l[t - 1], b.l[t])) if t - 1 > hb else float(b.l[t])               # a two-bar reversal (engulfing, piercing) may hold its low on bar t-1
    depth = (H - low2) / (H - L) if H > L else 0.0
    depth_atr = (H - low2) / atr
    if depth > MAX_RETRACE:
        return None
    if o["touch"] == "tight":                                                            # touched and held: the low within half an ATR of the level, the close above it
        hits = sorted(((v, n) for v, n in sup if abs(low2 - v) <= ZONE_ATR * atr and b.c[t] > v), key=lambda z: abs(low2 - z[0]))
    else:
        hits = sorted(((v, n) for v, n in sup if low2 <= v + ZONE_ATR * atr and b.c[t] >= v - ZONE_ATR * atr), key=lambda z: -z[0])
    below = sorted(((v, n) for v, n in sup if v < b.c[t]), key=lambda z: -z[0])
    if not hits or depth_atr < MIN_PULLBACK_ATR:
        if below and depth_atr < MIN_PULLBACK_ATR + 2.0:
            v, n = below[0]
            return forming(NAME, t, f"a pullback into a support zone (nearest: {n} {v:.2f})", swing_high=H, variant="zone", zone_support=round(v, 4), zone_name=n)
        return None
    rev = reversal(b, t, atr)
    if rev is None and o["rejection"] and rejection(b, t):
        rev = "rejection_candle"
    if rev is None:
        v, n = hits[0]
        return forming(NAME, t, f"a reversal candle at the support zone ({n} {v:.2f})", swing_high=H, variant="zone", zone_support=round(v, 4), zone_name=n)
    zone_lo = min(v for v, _n in hits)
    stop = min(low2, zone_lo) - 0.5 * atr
    pb = range(hb + 1, t + 1)
    rmin = float(np.nanmin(b.rsi14[hb + 1:t + 1]))
    dry = sum(1 for q in pb if (vr := vol_ratio50(b, q)) is not None and vr < 0.8)
    names = [n for _v, n in hits]
    nconf = len({family(n) for n in names}) if o.get("fix") else len(names)
    checks = {"trigger": bool(40.0 <= rmin <= 55.0), "volume": bool(dry >= 2), "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True,
              "depth": round(float(depth), 3), "depth_atr": round(float(depth_atr), 2), "rsi_reset_min": round(rmin, 1), "dry_days": dry, "reversal": rev,
              "supports": names, "confluence": nconf}
    t1 = nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025) or (H if H > b.h[t] * 1.0025 else None)
    return armed(NAME, b, t, stop, t1, "prior 5-5 pivot high", (L, H), stop, checks, float(zone_lo), swing_high=H, variant="zone_v3" if o.get("fix") else ("zone" if o == V1 else "zone_v2"), confluence=nconf,
                 zone_support=round(float(hits[0][0]), 4), zone_name=hits[0][1], reversal=rev, support_levels=[[n, round(float(v), 2)] for v, n in hits],
                 stop_basis="the lower of the reversal low and the support zone - 0.5 ATR")

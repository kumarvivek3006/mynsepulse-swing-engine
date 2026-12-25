"""SETUP 7 WYCKOFF_ACC: selling climax (SC), automatic rally (AR), spring below SC with a reclaim, sign of strength (SOS) above AR, and a low-volume last point of support (LPS)."""
from __future__ import annotations
import numpy as np
from .definitions import fin, close_top, vol_ratio, candle, armed, forming
from . import unified as U

NAME = "WYCKOFF_ACC"
LPS_BASIS = "last point of support low - 1.0 ATR"                                   # R-187 (SURGE_WYCKOFF_STOP=lps, read in unified)


def events(b, t: int):
    """The latest SOS within t-20..t-1 with its structure: dict or None. Uses bars <= t only."""
    for k in range(t - 1, max(80, t - 20) - 1, -1):
        vk = vol_ratio(b, k)
        if vk is None or vk < 1.5:
            continue
        for s in range(k - 1, max(60, k - 30) - 1, -1):
            c0 = int(s - 20 + np.argmin(b.l[s - 20:s]))                                 # SC = lowest low of the 20 bars before the spring
            sc = float(b.l[c0])
            atr = b.atr14[s]
            if not fin(atr) or atr <= 0 or not (sc - 1.5 * atr <= b.l[s] < sc):
                continue
            vs = vol_ratio(b, s)
            if vs is None or not (vs >= 1.5 or vs < 0.7):
                continue
            if c0 + 1 >= s:
                continue
            ar = float(np.max(b.h[c0 + 1:s]))
            hi, lo = float(np.max(b.h[s - 20:s])), float(np.min(b.l[s - 20:s]))
            if not ((hi - lo) / hi <= 0.20 or (hi - lo) <= 4.0 * atr):
                continue
            rec = [q for q in range(s + 1, min(s + 3, k - 1) + 1) if b.c[q] > sc]
            if not rec or not b.c[k] > ar or any(b.c[q] > ar for q in range(rec[0], k)):
                continue
            st = any(abs(b.l[q] - sc) <= atr for q in range(c0 + 2, s)) if s - c0 > 2 else False
            return {"sc": sc, "sc_bar": c0, "ar": ar, "spring": float(b.l[s]), "spring_bar": s, "reclaim_bar": rec[0], "sos_bar": k, "st": bool(st), "spring_vol": vs, "sos_vol": vk}
    return None


RANGE_MIN = 30          # R-190: a trading range of at least 30 sessions from the selling climax to the sign of strength
RANGE_MAX = 150
DECLINE = 0.20          # the decline into the selling climax: the 60 sessions before it reached at least 20 % above its low
MAX_DEPTH = 0.35


def range_v2(b, k: int) -> dict | None:
    """R-190: the accumulation behind a sign of strength at bar k, from bars <= k only (textbook, review R-188 section 3):
    SC  = the lowest low of k-150 .. k-30, after a decline of at least 20 % (60 sessions), with a climax (>= 2x volume or a >= 2 ATR bar) within 2 bars of it;
    AR  = the highest high of the 20 sessions after the SC: the creek (the range's last swing high);
    range: at least 30 sessions SC -> SOS, depth (creek - SC) / creek <= 35 %, no low under SC - 1.5 ATR after the AR, no close above the creek before the SOS;
    Phase C: a spring (a low under the SC, at most 1.5 ATR, reclaimed by a close within 3 bars) or, without one, a secondary test (a low within 1 ATR above the
    SC on below-average volume in the last two thirds of the range);
    SOS = bar k: the first close above the creek, on >= 1.5x volume, closing in the top 30 % of its range."""
    if k < 220:
        return None
    a = b.atr14[k]
    vk = vol_ratio(b, k)
    if not fin(a) or a <= 0 or vk is None or vk < 1.5 or not close_top(b, k, 0.30):
        return None
    lo0, hi0 = max(70, k - RANGE_MAX), k - RANGE_MIN
    if hi0 - lo0 < 5:
        return None
    c0 = int(lo0 + np.argmin(b.l[lo0:hi0]))
    sc = float(b.l[c0])
    if c0 < 61 or float(np.max(b.h[c0 - 60:c0])) < (1.0 + DECLINE) * sc:
        return None
    if not any((vol_ratio(b, j) or 0.0) >= 2.0 or (fin(b.atr14[j]) and b.h[j] - b.l[j] >= 2.0 * b.atr14[j]) for j in range(c0 - 2, c0 + 1)):
        return None
    a_end = min(c0 + 21, k)
    if a_end <= c0 + 1:
        return None
    ar_bar = int(c0 + 1 + np.argmax(b.h[c0 + 1:a_end]))
    creek = float(b.h[ar_bar])
    if not b.c[k] > creek or (creek - sc) / creek > MAX_DEPTH:
        return None
    if any(b.c[q] > creek for q in range(ar_bar + 1, k)):
        return None
    if float(np.min(b.l[ar_bar:k])) < sc - 1.5 * float(a):
        return None
    spring = None
    for s in range(ar_bar + 1, k):
        if b.l[s] < sc and fin(b.atr14[s]) and b.l[s] >= sc - 1.5 * b.atr14[s] and any(b.c[q] > sc for q in range(s, min(s + 4, k))):
            spring = s
    st = None
    if spring is None:
        third = ar_bar + (k - ar_bar) // 3
        sts = [q for q in range(third, k) if fin(b.atr14[q]) and sc <= b.l[q] <= sc + b.atr14[q] and (vol_ratio(b, q) or 9.0) < 1.0]
        st = sts[-1] if sts else None
    if spring is None and st is None:
        return None
    return {"sc": sc, "sc_bar": c0, "ar": creek, "ar_bar": ar_bar, "creek": creek, "sos_bar": k, "sos_vol": vk, "range_len": k - c0,
            "spring": float(b.l[spring]) if spring is not None else None, "spring_bar": spring, "st_bar": st, "phase_c": "spring" if spring is not None else "secondary_test"}


def evaluate_v2(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has WYCKOFF_ACC; review R-188): the textbook range (range_v2), the SOS through the creek, then the last point of support as the
    shared pullback-and-turn step with the creek as the broken level: zone = creek - 0.5 ATR to the higher of the creek and the rising 20 EMA + 0.25 ATR, a
    pullback of at least 1 ATR, a reversal bar within 5 sessions. Stop: the LPS (pullback) low - 0.5 ATR - the owner's 'last swing high (the creek) or the
    20 EMA', taken where price actually held. Target: the creek + the range height (the cause) as a projection; the ladder trails the markup."""
    from . import retest as RT
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0 or t < 240:
        return None
    for k in range(t - 1, max(220, t - RT.HORIZON) - 1, -1):
        if not (b.c[k] > float(np.max(b.c[k - 20:k])) and (vol_ratio(b, k) or 0.0) >= 1.5):
            continue                                                                     # cheap screen before the range read
        w = range_v2(b, k)
        if w is None:
            continue
        creek, sc = w["creek"], w["sc"]; ak = float(b.atr14[k])
        r = RT.run(b, t, k, creek, ak, min_pull_atr=1.0)
        if r["state"] in ("dead", "new_structure", "expired", "stale", "done"):
            return None
        t1 = creek + (creek - sc)
        if r["state"] in ("wait_zone", "wait_rev"):
            what = "a low-volume pullback (last point of support) into" if r["state"] == "wait_zone" else "a reversal candle (last point of support) in"
            return forming(NAME, t, f"{what} the zone {r['inv']:.2f}-{r['zone_top']:.2f} above the creek {creek:.2f}", **w, rt_t1=t1, **RT.forming_fields(r))
        checks = {"trigger": True, "volume": r["dry"], "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True, "lps_volume_ratio": r["pull_vol"],
                  "reversal": r["rev"], "phase_c": w["phase_c"], "range_len": w["range_len"]}
        return armed(NAME, b, t, r["stop"], t1, "range height above the creek (measured move)", (sc, creek), r["inv"], checks, creek, **w, reversal=r["rev"],
                     rt_zone=(round(r["inv"], 4), round(float(r["zone_top"]), 4)), stop_basis="the last point of support (pullback) low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    if U.fix_on(NAME):
        return evaluate_v2(b, t, P, x)
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0 or t < 120:
        return None
    w = events(b, t)
    if w is None:
        return None
    k = w["sos_bar"]
    if t < k + 10:
        return forming(NAME, t, f"a low-volume last point of support between sessions {k + 10 - t} and {k + 20 - t} from now", **w,
                       **({"stop_basis": LPS_BASIS} if U.wyckoff_lps_stop() else {}))
    if t > k + 20:
        return None
    if any(b.l[q] <= w["spring"] for q in range(k + 1, t + 1)):
        return None
    vr = vol_ratio(b, t)
    checks = {"trigger": bool(b.l[t] > w["spring"] and b.c[t] > w["ar"]), "volume": bool(vr is not None and vr < 0.7), "close_quality": close_top(b, t, 0.30),
              "candle": candle(b, t, atr) is not None, "hold": bool(b.c[t] > w["ar"]), "lps_volume_ratio": vr}
    if U.wyckoff_lps_stop():                                                         # R-187: under the last point of support
        stop = float(b.l[t]) - 1.0 * float(atr)
        return armed(NAME, b, t, stop, None, "entry + 2R (base top is below entry)", (w["sc"], w["ar"]), stop, checks, float(b.l[t]), **w, stop_basis=LPS_BASIS)
    stop = w["spring"] - 1.0 * float(atr)
    return armed(NAME, b, t, stop, None, "entry + 2R (base top is below entry)", (w["sc"], w["ar"]), stop, checks, float(b.l[t]), **w)

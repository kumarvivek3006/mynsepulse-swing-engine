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


def evaluate(b, t: int, P, x=None) -> dict | None:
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

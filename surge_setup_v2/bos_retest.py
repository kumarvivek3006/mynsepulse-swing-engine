"""SETUP 1 BOS_RETEST: a confirmed 5-5 swing high is broken by a strong close on volume, then retested and held."""
from __future__ import annotations
from .definitions import fin, close_top, vol_ratio, candle, armed, forming, nearest_pivot_high_above

NAME = "BOS_RETEST"


def evaluate(b, t: int, P, x=None) -> dict | None:
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    B = P.last("swing", "high", t)
    if B is None or P.confirmed_at("swing", B) < t - 30:
        return None
    sh = float(b.h[B])
    bos = [k for k in range(max(B + 6, t - 5), t + 1) if b.c[k] > sh]                    # the break: first close above the swing high, within the last 5 sessions
    if not bos:
        return None
    k = bos[0]
    if k == t:
        return forming(NAME, t, f"retest of the broken swing high {sh:.2f} (break today)", level=sh)
    if any(b.l[j] <= sh * 1.01 and b.c[j] > sh for j in range(k + 1, t)):                 # an earlier retest already armed this break
        return None
    vr = vol_ratio(b, k)
    bos_ok = bool(vr is not None and vr >= 1.2 and close_top(b, k, 0.30) and fin(b.sma50[k]) and b.c[k] > b.sma50[k])
    touch = bool(b.l[t] <= sh * 1.01)
    if not touch:
        return forming(NAME, t, f"retest of {sh:.2f} (low within 1 % and a close above)", level=sh, break_bar=k)
    lo = P.last("swing", "low", t, before=k)
    L = float(b.l[lo]) if lo is not None else float(min(b.l[max(0, k - 20):k]))
    H = float(max(b.h[k:t + 1]))
    checks = {"trigger": bool(b.c[t] > sh), "volume": bos_ok, "close_quality": close_top(b, t, 0.30), "candle": candle(b, t, atr) is not None, "hold": bool(b.c[t] > sh),
              "bos_volume_ratio": vr}
    return armed(NAME, b, t, b.l[t] - 0.5 * atr, nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025), "next 5-5 pivot high", (L, H), b.l[t] - 0.5 * atr, checks, sh,
                 level=sh, break_bar=k)

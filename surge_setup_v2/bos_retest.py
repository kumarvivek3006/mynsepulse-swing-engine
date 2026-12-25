"""SETUP 1 BOS_RETEST: a confirmed 5-5 swing high is broken by a strong close on volume, then retested and held."""
from __future__ import annotations
from .definitions import fin, close_top, vol_ratio, candle, armed, forming, nearest_pivot_high_above

NAME = "BOS_RETEST"


def evaluate_v2(b, t: int, P, x=None) -> dict | None:
    """R-190 (SURGE_SETUP_FIX has BOS_RETEST; review R-189): the most recent confirmed 5-5 swing high whose FIRST close above it (after confirmation) came
    within the read window, then the shared pullback-and-turn step: zone = level - 0.5 ATR to the higher of the level and the rising 20 EMA + 0.25 ATR,
    any depth of pullback, a reversal bar within 5 sessions of the touch closing at or above level - 0.25 ATR; stop under the pullback low - 0.5 ATR."""
    from . import retest as RT
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0:
        return None
    for B in reversed([int(q) for q in P.usable("swing", "high", t) if q >= t - RT.HORIZON - 40]):
        sh = float(b.h[B])
        k = next((q for q in range(B + 1, t + 1) if b.c[q] > sh), None)
        if k is None:
            continue                                                                     # not broken yet: an older, higher swing high may frame the structure
        if k < P.confirmed_at("swing", B) + 1:
            return None                                                                  # closed above before the pivot was confirmed: not a 5-5 swing high break
        vr = vol_ratio(b, k)
        bos_ok = bool(vr is not None and vr >= 1.2 and close_top(b, k, 0.30) and fin(b.sma50[k]) and b.c[k] > b.sma50[k])
        if k == t:
            return forming(NAME, t, f"retest of the broken swing high {sh:.2f} (break today)", level=sh, break_bar=k)
        ak = float(b.atr14[k])
        r = RT.run(b, t, k, sh, ak, min_pull_atr=0.0)
        if r["state"] in ("dead", "new_structure", "expired", "stale", "done"):
            return None
        if r["state"] in ("wait_zone", "wait_rev"):
            what = "a pullback into" if r["state"] == "wait_zone" else "a reversal candle in"
            return forming(NAME, t, f"{what} the retest zone {r['inv']:.2f}-{r['zone_top']:.2f} of the broken swing high {sh:.2f}", level=sh, break_bar=k, **RT.forming_fields(r))
        lo = P.last("swing", "low", t, before=k)
        L = float(b.l[lo]) if lo is not None else float(min(b.l[max(0, k - 20):k]))
        checks = {"trigger": True, "volume": bos_ok, "close_quality": close_top(b, t, 0.30), "candle": True, "hold": True, "bos_volume_ratio": vr,
                  "pullback_volume_ratio": r["pull_vol"], "reversal": r["rev"]}
        return armed(NAME, b, t, r["stop"], nearest_pivot_high_above(b, P, t, b.h[t] * 1.0025), "next 5-5 pivot high", (L, r["H"]), r["inv"], checks, sh,
                     level=sh, break_bar=k, reversal=r["rev"], rt_zone=(round(r["inv"], 4), round(float(r["zone_top"]), 4)), stop_basis="the pullback low - 0.5 ATR")
    return None


def evaluate(b, t: int, P, x=None) -> dict | None:
    from .unified import fix_on
    if fix_on(NAME):
        return evaluate_v2(b, t, P, x)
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

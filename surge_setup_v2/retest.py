"""R-190 (owner approved 25 Dec 2026 16:56 IST, review R-188 / R-189): the shared pullback-and-turn step.

A level was broken at bar k (a base pivot, a swing high, the Wyckoff creek, an order block, a breakout gap). This step reads what price did after it, using
bars <= t only:

  zone        top    = the setup's zone top: for a broken level, the higher of the level and the RISING 20 EMA, + 0.25 ATR (the 'near the 20 EMA or the
                       support' of the owner's method); an order block uses its high, a breakout gap its 50 % fill
              bottom = the invalidation level - 0.5 ATR: a CLOSE under it kills the structure
  pullback    price reaches the zone top, at least `min_pull_atr` ATR off the post-break high (0 for setups whose zone is right at the level)
  new high    after a dip of at least 1 ATR off the high that did not reach the zone, a close above that high is a new structure: this one is dead (owner,
              25 Dec 2026: "if price makes a new higher high without retesting, the old structure is invalid")
  turn        within MAX_WAIT sessions of the first zone touch, a reversal bar (bullish engulfing, hammer, morning star, piercing line, strong bullish close,
              or a two-bar reversal: a green close above the prior bar's high) whose close holds the hold level - hold_atr ATR. It may be the touch bar
  levels      entry = the reversal bar's high + 0.25 % (definitions.armed); stop = the lowest low from the touch to the reversal - 0.5 ATR (under the real
              pullback low, not a fixed line: the R-188 / R-189 shake-out finding)
  volume      `dry`: the pullback bars (from the post-break high to the turn) average under 0.9x their 20-session volume

Pure: numpy and the package only. Returns a dict with state in: wait_zone | wait_rev | armed (the turn is bar t) | done (the turn came before t) |
dead (a close under the bottom) | new_structure | expired (no turn within MAX_WAIT) | stale (more than HORIZON sessions after the break)."""
from __future__ import annotations
import numpy as np
from .definitions import fin, candle, vol_ratio

INV_ATR = 0.5            # zone bottom: the invalidation level - 0.5 ATR (close basis)
TOP_ATR = 0.25           # zone top: level (or rising 20 EMA) + 0.25 ATR
HOLD_ATR = 0.25          # the reversal close holds the hold level - 0.25 ATR
STOP_ATR = 0.5           # stop: the pullback low - 0.5 ATR
MAX_WAIT = 5             # sessions from the first zone touch to the reversal
NEW_HIGH_DIP_ATR = 1.0   # a dip this deep that missed the zone, then a close above the high = a new structure
HORIZON = 60             # sessions after the break that a structure is read for (the scan window; the new-high and close rules end most earlier)
DRY = 0.9


def reversal_bar(b, q: int) -> str | None:
    a = b.atr14[q]
    if q < 2 or not fin(a) or a <= 0:
        return None
    nm = candle(b, q, float(a))
    if nm:
        return nm
    if b.c[q] > b.h[q - 1] and b.c[q] > b.o[q]:
        return "two_bar_reversal"
    return None


def ema_top(b, q: int, level: float, atr: float) -> float:
    """The higher of the level and the 20 EMA when the EMA is rising (above its value 5 sessions earlier), + 0.25 ATR."""
    e = b.ema20[q]
    up = bool(q >= 5 and fin(e, b.ema20[q - 5]) and e > b.ema20[q - 5])
    return float(max(level, e) if up else level) + TOP_ATR * atr


def run(b, t: int, k: int, level: float, atr: float, top=None, min_pull_atr: float = 1.0, inv_level: float | None = None, hold_level: float | None = None,
        hold_atr: float = HOLD_ATR, start: int | None = None, touch_by: int | None = None) -> dict:
    """`top`: a number (fixed zone top) or None (ema_top of the level). `start`: the first bar that may touch (default k + 1). `touch_by`: the last bar that
    may make the first touch (default none)."""
    inv = float(level if inv_level is None else inv_level) - INV_ATR * atr
    hold = float(level if hold_level is None else hold_level) - hold_atr * atr
    base = {"inv": inv, "level": float(level), "k": k}
    if t - k > HORIZON:
        return {**base, "state": "stale"}
    s0 = k + 1 if start is None else start
    H = float(np.max(b.h[k:s0])) if s0 > k else float(b.h[k])
    hb = int(k + np.argmax(b.h[k:s0])) if s0 > k else k
    dip_high = None                                                                      # the high a >= 1 ATR dip came off without reaching the zone
    z = None
    zt = None
    for q in range(s0, t + 1):
        zt = float(top) if top is not None else ema_top(b, q, float(level), atr)
        if b.c[q] < inv:
            return {**base, "state": "dead", "bar": q, "zone_top": zt}
        if z is None:
            if dip_high is not None and b.c[q] > dip_high:
                return {**base, "state": "new_structure", "bar": q, "zone_top": zt}
            if b.l[q] <= zt and (H - b.l[q]) >= min_pull_atr * atr:
                if touch_by is not None and q > touch_by:
                    return {**base, "state": "stale", "zone_top": zt}
                z = q
            else:
                if H - b.l[q] >= NEW_HIGH_DIP_ATR * atr and dip_high is None:
                    dip_high = H
                if b.h[q] > H:
                    H, hb = float(b.h[q]), q
                continue
        if q - z > MAX_WAIT:
            return {**base, "state": "expired", "z": z, "zone_top": zt}
        rev = reversal_bar(b, q)
        if rev is not None and b.c[q] >= hold:
            aq = float(b.atr14[q])
            low = float(np.min(b.l[z:q + 1]))
            pb = range(hb + 1, q + 1)
            vrs = [v for v in (vol_ratio(b, j) for j in pb) if v is not None]
            out = {**base, "z": z, "q": q, "rev": rev, "pull_low": low, "stop": low - STOP_ATR * aq, "H": H, "zone_top": zt,
                   "dry": bool(vrs and float(np.mean(vrs)) < DRY), "pull_vol": round(float(np.mean(vrs)), 3) if vrs else None}
            return {**out, "state": "armed" if q == t else "done"}
    if z is None:
        return {**base, "state": "wait_zone", "zone_top": zt, "H": H}
    return {**base, "state": "wait_rev", "z": z, "zone_top": zt, "H": H, "pull_low": float(np.min(b.l[z:t + 1]))}


def forming_fields(r: dict) -> dict:
    """The fields a FORMING row carries for the projection (projection._zone, R-190 branch)."""
    return {"rt_zone": (round(r["inv"], 4), round(float(r["zone_top"]), 4)), "rt_level": round(r["level"], 4),
            "rt_low": None if r.get("pull_low") is None else round(float(r["pull_low"]), 4), "rt_state": r["state"]}

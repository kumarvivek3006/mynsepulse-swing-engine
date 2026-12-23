"""R-163 (SURGE_UNIFIED=on): Surge exits = the Swing Desk's tracked R-ladder (surge_trades.py), one definition for the tracker AND the card text (audit E1, E2).

  no partial exit: T1 / T2 are reference levels (R-135: half at 1.5R cost 0.165R a trade [-0.253, -0.080]).
  rungs (a rung is reached when a bar's HIGH touches entry + rung x R; the new stop applies from the NEXT bar; the stop never loosens):
    +2R   stop to entry + 0.5R
    +3R   trail the higher of the last confirmed swing low (3 bars each side, last 30 sessions, below the close) and the 20-day EMA
    +5R   trail the 10-day EMA
    +10R  trail the 5-day EMA
    +20R  trail the 30-week average (150 sessions)
  stop hit: a bar OPENING at or below the stop exits at the open; else a bar whose LOW touches it exits at the stop.
  time stop: at the horizon's session count, only a trade that never reached +2R AND closes below +1R exits (at the close).
  fill day: the fill bar's own order of entry and low is unknowable; a fill bar CLOSING below the stop exits at that close (audit F4), otherwise exits start next bar.
  net R: gross R minus a 0.5 % round-trip cost of the entry, in R (the R-148 / R-151 cost).
"""
from __future__ import annotations

import numpy as np

COST_FRAC = 0.005
LADDER = ((2.0, "stop to entry + 0.5R"), (3.0, "trail the higher of the last swing low and the 20-day EMA"), (5.0, "trail the 10-day EMA"),
          (10.0, "trail the 5-day EMA"), (20.0, "trail the 30-week average"))


def plan_text(time_stop: int) -> str:
    rungs = "; ".join(f"+{r:g}R {a}" for r, a in LADDER)
    return (f"No partial exit: T1 / T2 are reference levels. {rungs}; the stop never loosens. "
            f"Time stop: after {time_stop} sessions only if the trade never reached +2R and closes below +1R.")


def _ema(c: np.ndarray, k: int, n: int) -> float | None:
    if k + 1 < n:
        return None
    a = 2.0 / (n + 1)
    lo = max(0, k - 4 * n)
    e = float(c[lo])
    for x in c[lo + 1:k + 1]:
        e = a * float(x) + (1 - a) * e
    return e


def _swing_low(b, k: int, look: int = 30, n: int = 3) -> float | None:
    best = None
    for j in range(max(n, k - look), k - n + 1):
        w = b.l[j - n:j + n + 1]
        if b.l[j] == np.min(w) and j + n <= k and b.l[j] < b.c[k]:
            best = float(b.l[j])
    return best


def ladder_stop(b, k: int, entry: float, R: float, rung: float, stop: float) -> float:
    """The stop in force after bar k for the rung reached (never below `stop`)."""
    new = stop
    if rung >= 20 and k >= 149:
        new = max(new, float(np.mean(b.c[k - 149:k + 1])))
    elif rung >= 10:
        e = _ema(b.c, k, 5); new = max(new, e) if e is not None else new
    elif rung >= 5:
        e = _ema(b.c, k, 10); new = max(new, e) if e is not None else new
    elif rung >= 3:
        e20 = _ema(b.c, k, 20); sl = _swing_low(b, k)
        ref = max(x for x in (e20, sl) if x is not None) if (e20 is not None or sl is not None) else None
        new = max(new, ref) if ref is not None else new
    if rung >= 2:
        new = max(new, entry + 0.5 * R)
    return new


def net_r(gross_r: float, entry: float, R: float) -> float:
    return round(gross_r - COST_FRAC * entry / R, 4) if R > 0 else gross_r


def step(row: dict, b, k: int) -> dict:
    """One bar k after the fill for an open FIRED row. Returns the changes (state CLOSED with exit fields, or the updated stop / rung / sessions)."""
    e = float(row["fill_price"]); s0 = float(row["stop0"]); R = e - s0
    stop = float(row.get("stop_now") or s0)
    rung = float((row.get("detail_rung") if row.get("detail_rung") is not None else row.get("rung")) or 0.0)
    held = int(row.get("sessions_held") or 0) + 1
    o, h, l, c = float(b.o[k]), float(b.h[k]), float(b.l[k]), float(b.c[k])
    max_r = max(float(row.get("max_r") or 0.0), (h - e) / R if R > 0 else 0.0)
    def close(px, why):
        g = round((px - e) / R, 4)
        return {"state": "CLOSED", "exit_price": round(px, 4), "exit_reason": why, "sessions_held": held, "realized_r": g, "net_r": net_r(g, e, R), "max_r": round(max_r, 4), "rung": rung}
    if o <= stop:
        return close(o, "stop_gap" if rung == 0 else "trail_gap")
    if l <= stop:
        return close(stop, "stop" if rung == 0 else "trail")
    ch = {"sessions_held": held, "max_r": round(max_r, 4)}
    if row.get("t1") and h >= float(row["t1"]) and not row.get("t1_hit"):
        ch["t1_hit"] = True
    if row.get("t2") and h >= float(row["t2"]) and not row.get("t2_hit"):
        ch["t2_hit"] = True
    reached = max([r for r, _a in LADDER if R > 0 and h >= e + r * R] or [0.0])
    rung = max(rung, reached)
    new_stop = ladder_stop(b, k, e, R, rung, stop)
    ch.update({"rung": rung, "stop_now": round(new_stop, 4)})
    if held >= int(row["horizon"]) and max_r < 2.0 and c < e + 1.0 * R:
        out = close(c, "time_stop"); out.update({"rung": rung}); return out
    return ch


def fill_day(row: dict, b, k: int) -> dict | None:
    """The fill bar: a close below the stop exits at that close; else nothing."""
    e = float(row["fill_price"]); s0 = float(row["stop0"]); R = e - s0
    if float(b.c[k]) < s0:
        g = round((float(b.c[k]) - e) / R, 4)
        return {"state": "CLOSED", "exit_price": round(float(b.c[k]), 4), "exit_reason": "stop_fill_day_close", "sessions_held": 0, "realized_r": g, "net_r": net_r(g, e, R), "max_r": 0.0, "rung": 0.0}
    return None

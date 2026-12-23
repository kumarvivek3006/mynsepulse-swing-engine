"""FORMING -> ARMED -> FIRED -> CLOSED, or ARMED -> EXPIRED / INVALIDATED; REJECTED. Pure transitions on one new daily bar.
Fill: a buy-stop at `entry`. Open at or above entry -> filled at the open (gap); else high at or above entry -> filled at entry. The owner's text says "next bar low <= entry";
for a buy-stop placed above the close that is read as the bar trading up through the entry (the trigger monitor rule is LTP >= entry, the same thing intraday).
Exits after the fill: structural stop; half off at T1 and the stop to entry; after T2 the rest trails at the highest high since T2 minus 2 ATR; time stop at the horizon.
There is NO early-exit rule (no "close back inside the base", no "close below the 20 EMA") (R-130)."""
from __future__ import annotations

FORMING, ARMED, FIRED, CLOSED, EXPIRED, INVALIDATED, REJECTED = "FORMING", "ARMED", "FIRED", "CLOSED", "EXPIRED", "INVALIDATED", "REJECTED"
TRIAGE = {FORMING: "WATCHLIST", ARMED: "ARMED WATCHLIST", FIRED: "READY TO ENTER", REJECTED: "WATCHLIST (rejected)", EXPIRED: None, INVALIDATED: "SKIPPED", CLOSED: "CLOSED"}


def step_armed(row: dict, o: float, h: float, l: float, c: float) -> dict:
    """One new bar for an ARMED row. Returns the changes."""
    e = row["entry"]
    if o >= e:
        return {"state": FIRED, "fill_price": round(o, 4), "fill_kind": "gap_open"}
    if h >= e:
        return {"state": FIRED, "fill_price": round(e, 4), "fill_kind": "buy_stop"}
    if c < row["inval"]:
        return {"state": INVALIDATED, "reason": "close below the invalidation level"}
    waited = int(row.get("sessions_waited") or 0) + 1
    if waited >= int(row["valid"]):
        return {"state": EXPIRED, "sessions_waited": waited, "reason": f"no fill in {waited} sessions"}
    return {"sessions_waited": waited}


def step_fired(row: dict, o: float, h: float, l: float, c: float, atr: float | None) -> dict:
    """One new bar for an open FIRED row (bars after the fill bar)."""
    e, R = row["fill_price"], row["fill_price"] - row["stop0"]
    stop = row.get("stop_now", row["stop0"])
    held = int(row.get("sessions_held") or 0) + 1
    t1_hit, t2_hit = bool(row.get("t1_hit")), bool(row.get("t2_hit"))
    banked = float(row.get("banked_r") or 0.0)
    hh = max(float(row.get("high_since_t2") or 0.0), h) if t2_hit else None
    if l <= stop:
        px = min(o, stop)
        part = 0.5 if t1_hit else 1.0
        return {"state": CLOSED, "exit_price": round(px, 4), "exit_reason": "trail" if t2_hit else ("breakeven_stop" if t1_hit else "stop"), "sessions_held": held,
                "realized_r": round(banked + part * (px - e) / R, 4)}
    ch = {"sessions_held": held}
    if not t1_hit and h >= row["t1"]:
        t1_hit, banked, stop = True, banked + 0.5 * (row["t1"] - e) / R, max(stop, e)
        ch.update({"t1_hit": True, "banked_r": round(banked, 4), "stop_now": stop})
    if t1_hit and not t2_hit and row.get("t2") is not None and h >= row["t2"]:
        t2_hit, hh = True, h
        ch.update({"t2_hit": True})
    if t2_hit and atr:
        hh = max(hh or h, h)
        stop = max(stop, hh - 2.0 * atr)
        ch.update({"high_since_t2": hh, "stop_now": round(stop, 4)})
    if held >= int(row["horizon"]):
        part = 0.5 if t1_hit else 1.0
        ch.update({"state": CLOSED, "exit_price": round(c, 4), "exit_reason": "time_stop", "realized_r": round(banked + part * (c - e) / R, 4)})
    return ch

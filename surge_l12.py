"""
surge_l12.py — LAYER 12 COMPLETION (Phase 1 item 2; owner's orders of 12 Dec 2026, 03:06 and 03:23 IST).

What the live monitor does at 79e24f4 and what this adds. Pure functions; no I/O; nothing here runs unless SURGE_V3_L12 (or the master SURGE_V3_PHASE1) is shadow or on.

  1. VOLUME ENFORCED AT THE TRIGGER (owner, 03:23 IST: "Volume ENFORCED, not recorded. A trigger without volume confirmation is NOT TRIGGERED, reason logged.")
        pullback / breakout (pivot buy-stop, base-high, reclaim, armed buy-stop):  >= 1.5 x the 20-day average volume
        Event gap (episodic_pivot, gap_and_go):                                     >= 5.0 x the 20-day average volume
     The 20-day average is of the completed sessions ending at the report bar. A monitor poll sees the volume traded SO FAR TODAY, which a whole-day average cannot be compared with
     (live, `volume_ratio` reads low by construction until the close). The check therefore PROJECTS: projected ratio = day volume / (avg20 x f), f = the share of a normal day's volume
     expected to have traded by the poll time. f comes from the hand-set U-shaped curve PROFILE below. THAT CURVE IS AN INVENTED PARAMETER, not measured from this universe (no intraday
     history exists to fit it); it is flagged in the report and env-overridable. Before f reaches MIN_FRAC the volume cannot be read at all, and the trigger waits (NOT TRIGGERED:
     too_early_for_volume_read); the next 15-minute poll asks again. An unknown volume (no quote volume, no 20 sessions of history) is NOT confirmed (volume_unavailable), never assumed.
     14 Dec 2026 (owner's order of 11:09 IST): the curve is a 26-point 15-minute table (`VOLUME_U_CURVE_TABLE`; the same values as the 12 Dec knots), `pace_ratio` is reported in every verdict, a row deferred ONLY for volume is `pending` (paused, not expired) until it confirms or
     `VOLUME_HARD_DEADLINE` (15:30 IST, the close; the owner first said 10:30 and corrected it the same morning because a 10:30 cutoff would kill valid COFORGE-class setups: retry all day, expire at the close as `volume_never_confirmed`), and the next poll asks again. `setup_expired` is a separate rule (age in sessions under the trigger) and is NOT cured by volume: it is computed alongside, never caused by, the volume reason.
     The end-of-day confirmation is `eod_volume_confirmed` (the completed bar's relvol20 against the same threshold), used by the harness and the report, not by the monitor.
  2. VALIDITY WINDOWS for every trigger type (the monitor had one only for ARMED, `ARM_EXPIRY_SESSIONS` = 5). Stateless: the age of a setup is the number of consecutive sessions, ending at the
     report bar, whose close stayed under the trigger level and within NEAR_PCT (5%) of it; plus the sessions elapsed since the report. A setup older than its window has EXPIRED and does not
     fire. Hand-set windows (flagged): armed 5 (the existing value), break_base_high 10, reclaim_200ma 10, pullback_20ema 8, legacy_52w_breakout 8. Holidays are not subtracted
     (weekday count), so the age can read one session high around a holiday.
  3. NO TRIGGER WITHOUT LEVELS: a fire whose levels are missing, out of order (stop < entry < T1 <= T2 fails) or over the risk cap at the new entry is NOT TRIGGERED, on all three paths:
     pivot buy-stop and pullback reclaim (the monitor, `poll`) and the Event gap (`event_pick_check`; e2_publish.build_row already refuses missing / out-of-order levels in live).
     In live at 79e24f4 `poll` writes the fired row with null stop / T1 / T2 into surge_state (state READY); the card-level `merge` refuses to promote it, but the row stays. Under `on` it is not written.
  4. STRUCTURE-VALID FIELD: the last close still within BAND_PCT of the trigger (the setup has not collapsed).
Shadow computes everything and writes `SURGE|V3|L12|{json}` lines only; the monitor's output, the surge_state rows and the report are untouched. `on` skips the insert and logs the reason.
"""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime, time

import numpy as np


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


OPEN, CLOSE = time(9, 15), time(15, 30)
log = logging.getLogger("surge.l12")


def _env_float(names: tuple[str, ...], d: float) -> float:
    """The first of `names` that is set. A value that is not a positive number is a loud ERROR and the default is used (never a silent change of threshold)."""
    for n in names:
        raw = os.environ.get(n)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            v = float(raw)
            if math.isfinite(v) and v > 0:
                return v
        except ValueError:
            pass
        log.error("%s=%r is not a positive number; using the default %s", n, raw, d)
        return d
    return d


def _env_bool(name: str, d: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return d
    v = str(raw).strip().lower()
    if v in ("1", "true", "on", "yes"):
        return True
    if v in ("0", "false", "off", "no"):
        return False
    log.error("%s=%r is not true/false; using the default %s", name, raw, d)
    return d


def _env_clock(name: str, d: time) -> time:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return d
    try:
        hh, mm = str(raw).strip().split(":")
        t = time(int(hh), int(mm))
        if OPEN <= t <= CLOSE:
            return t
    except ValueError:
        pass
    log.error("%s=%r is not an HH:MM inside the session; using the default %s", name, raw, d.strftime("%H:%M"))
    return d


VOL_X = _env_float(("VOLUME_PACE_THRESHOLD", "SURGE_V3_L12_VOL_X"), 1.5)                 # pullback / breakout: owner, 12 Dec 03:23 IST (pace threshold since 14 Dec)
EVENT_VOL_X = _env_float(("VOLUME_PACE_THRESHOLD_EVENT", "SURGE_V3_L12_EVENT_VOL_X"), 5.0)  # Event gap: owner, 12 Dec 03:23 IST
BAND_PCT = _f("SURGE_V3_L12_BAND_PCT", "15")             # HAND-SET: STRUCTURE: today's close must be within this % under the trigger or the setup has collapsed
NEAR_PCT = _f("SURGE_V3_L12_NEAR_PCT", "5")              # HAND-SET: AGE: sessions in a row with the close under the trigger and within this % of it (the stock has been "at" the level)
MIN_FRAC = _f("SURGE_V3_L12_MIN_FRAC", "0.10")           # HAND-SET: volume is not read before ~10% of a normal day's volume could have traded (about 09:35)
WINDOWS = {"armed_buystop": int(_f("SURGE_V3_L12_WIN_ARMED", "5")), "break_base_high": int(_f("SURGE_V3_L12_WIN_BASE", "10")), "reclaim_200ma": int(_f("SURGE_V3_L12_WIN_RECLAIM", "10")),
           "pullback_20ema": int(_f("SURGE_V3_L12_WIN_PULLBACK", "8")), "legacy_52w_breakout": int(_f("SURGE_V3_L12_WIN_LEGACY", "8"))}      # HAND-SET except armed (existing)
DEFAULT_WINDOW = 8
SESSION_MIN = 375
# cumulative share of a day's volume at each 15-minute mark since 09:15 (26 points, 09:15 .. 15:30): HAND-SET U-shape (heavy open, quiet midday, heavier close). NOT MEASURED.
# 14 Dec: the former knot list PROFILE ((0, 0.0), (15, 0.08), (30, 0.14), (60, 0.24), (120, 0.40), (180, 0.54), (240, 0.66), (300, 0.79), (345, 0.89), (375, 1.0)) written out as a 15-minute
# table so Phase 2 can recalibrate it from measured volume without touching code (VOLUME_U_CURVE_TABLE). Every former knot is a table point, so the values are unchanged.
STEP_MIN = 15
PROFILE = _PROFILE = ((0, 0.0), (15, 0.08), (30, 0.14), (60, 0.24), (120, 0.40), (180, 0.54), (240, 0.66), (300, 0.79), (345, 0.89), (375, 1.0))


def _from_knots(knots) -> tuple[float, ...]:
    out = []
    for m in range(0, SESSION_MIN + 1, STEP_MIN):
        for (m0, f0), (m1, f1) in zip(knots, knots[1:]):
            if m0 <= m <= m1:
                out.append(round(f0 + (f1 - f0) * (m - m0) / (m1 - m0), 4))
                break
    return tuple(out)


DEFAULT_U_CURVE = _from_knots(_PROFILE)
N_POINTS = SESSION_MIN // STEP_MIN + 1


def parse_u_curve(raw: str | None) -> tuple[float, ...]:
    """VOLUME_U_CURVE_TABLE: 26 comma-separated cumulative fractions (09:15, 09:30 ... 15:30), starting 0, ending 1, never decreasing. Anything else is a loud ERROR and the default table is used."""
    if raw is None or str(raw).strip() == "":
        return DEFAULT_U_CURVE
    try:
        vals = tuple(float(x) for x in str(raw).split(","))
        ok = len(vals) == N_POINTS and vals[0] == 0.0 and abs(vals[-1] - 1.0) < 1e-9 and all(b >= a for a, b in zip(vals, vals[1:])) and all(math.isfinite(v) for v in vals)
    except ValueError:
        ok = False
    if not ok:
        log.error("VOLUME_U_CURVE_TABLE is not %d non-decreasing fractions from 0 to 1; using the default table", N_POINTS)
        return DEFAULT_U_CURVE
    return vals


U_CURVE = parse_u_curve(os.environ.get("VOLUME_U_CURVE_TABLE"))
VALIDITY_PAUSE_ON_VOLUME = _env_bool("VALIDITY_PAUSE_ON_VOLUME", True)          # owner, 14 Dec: a row deferred ONLY by volume is paused (not expired) until it confirms or VOLUME_HARD_DEADLINE
VOLUME_HARD_DEADLINE = _env_clock("VOLUME_HARD_DEADLINE", time(15, 30))        # owner, 14 Dec (corrected 11:25 IST: the first order said 10:30, which would have killed valid COFORGE-class setups): all-day retry, expire at the close
VOLUME_REASONS = ("too_early_for_volume_read", "volume_pending")                # plus volume_below_*; none of these is a technical failure


# ---------------------------------------------------------------------------------------------- volume
def day_fraction(now: datetime) -> float:
    """The share of a normal day's volume expected to have traded by `now` (IST wall clock), from the 15-minute U_CURVE table (linear inside a bucket); 0 before the open, 1 after the close."""
    t = now.time()
    if t <= OPEN:
        return 0.0
    if t >= CLOSE:
        return 1.0
    m = (t.hour * 60 + t.minute + t.second / 60.0) - (OPEN.hour * 60 + OPEN.minute)
    k = min(int(m // STEP_MIN), N_POINTS - 2)
    f0, f1 = U_CURVE[k], U_CURVE[k + 1]
    return f0 + (f1 - f0) * (m - k * STEP_MIN) / STEP_MIN


def avg20(b, j) -> float | None:
    if b is None or j is None or j < 19:
        return None
    a = float(np.mean(b.v[j - 19:j + 1]))
    return a if np.isfinite(a) and a > 0 else None


def threshold_for(kind: str) -> float:
    return EVENT_VOL_X if kind == "event_gap" else VOL_X


def is_volume_reason(r: str | None) -> bool:
    return bool(r) and (r in VOLUME_REASONS or str(r).startswith("volume_below_"))


def volume_check(kind: str, day_volume, b, j, now: datetime) -> dict:
    """{confirmed, pace_ratio, ratio_projected, ratio_raw, threshold, fraction, reason, pending}. confirmed is False for every unreadable case: an unconfirmed trigger is NOT TRIGGERED.
    pace_ratio = day volume / (20-day average x the U-curve fraction at `now`): the volume traded so far against what a normal day has traded by now. It is reported whenever the fraction is above
    zero; it only DECIDES from MIN_FRAC on (before that `too_early_for_volume_read`, the next 15-minute poll asks again). `pending` is True while the row is deferred only for volume and still
    before VOLUME_HARD_DEADLINE; a row still unconfirmed at the deadline reads `volume_never_confirmed`."""
    thr = threshold_for(kind)
    out = {"confirmed": False, "pace_ratio": None, "ratio_projected": None, "ratio_raw": None, "threshold": thr, "fraction": None, "reason": None, "pending": False}
    a = avg20(b, j)
    if day_volume is None or not np.isfinite(float(day_volume)) or a is None:
        out["reason"] = "volume_unavailable"
        return out
    fr = day_fraction(now)
    out["fraction"] = round(fr, 3)
    out["ratio_raw"] = round(float(day_volume) / a, 3)
    if fr > 0:
        out["pace_ratio"] = round(float(day_volume) / (a * fr), 3)
    if fr < MIN_FRAC:
        out["reason"] = "too_early_for_volume_read"
    else:
        out["ratio_projected"] = out["pace_ratio"]
        out["confirmed"] = bool(out["ratio_projected"] >= thr)
        if not out["confirmed"]:
            out["reason"] = f"volume_below_{thr:g}x"
    if out["confirmed"] or out["reason"] is None:
        return out
    if VALIDITY_PAUSE_ON_VOLUME:
        if now.time() >= VOLUME_HARD_DEADLINE:
            out["reason"] = "volume_never_confirmed"
        else:
            out["pending"] = True
    return out


def eod_volume_confirmed(kind: str, b, i) -> bool | None:
    """End-of-day confirmation on a COMPLETED bar i: relvol20 against the threshold. None when it cannot be computed."""
    if b is None or i is None or i < 20:
        return None
    a = float(np.mean(b.v[i - 20:i]))
    if not (np.isfinite(a) and a > 0 and np.isfinite(b.v[i])):
        return None
    return bool(float(b.v[i]) / a >= threshold_for(kind))


# ---------------------------------------------------------------------------------------------- validity and structure
def window_for(trigger_type: str | None, kind: str | None = None) -> int:
    if kind == "armed_buystop":
        return WINDOWS["armed_buystop"]
    return WINDOWS.get(trigger_type or "", DEFAULT_WINDOW)


def setup_age(b, j, trigger_price: float, near_pct: float = NEAR_PCT) -> int:
    """Consecutive sessions ending at bar j whose close was at or under the trigger and within near_pct of it: how long the stock has been sitting at the level (0 when today's close is outside the
    band). A slow grind up into the level counts as old, which is right: a setup that has been "about to break" for months is stale."""
    if b is None or j is None or trigger_price is None or trigger_price <= 0:
        return 0
    lo = trigger_price * (1.0 - near_pct / 100.0)
    n = 0
    k = int(j)
    while k >= 0 and lo <= float(b.c[k]) <= trigger_price:
        n += 1
        k -= 1
    return n


def sessions_since(as_of, today) -> int:
    return int(np.busday_count(np.datetime64(str(as_of)[:10]), np.datetime64(str(today)[:10])))


def validity(item: dict, b, j, as_of, today) -> dict:
    """{valid, age, window, structure_valid, trigger_type}. age = the report-bar age + the sessions elapsed since the report."""
    row = item.get("row") or {}
    tt = row.get("trigger_type")
    win = window_for(tt, item.get("kind"))
    tp = float(item["trigger_price"])
    age_j = setup_age(b, j, tp)
    age = age_j + sessions_since(as_of, today)
    structure = bool(b is not None and j is not None and tp * (1.0 - BAND_PCT / 100.0) <= float(b.c[j]) <= tp * 1.0)
    return {"valid": bool(structure and age <= win), "age": int(age), "age_at_report": int(age_j), "window": int(win), "structure_valid": structure, "trigger_type": tt or ("armed_buystop" if item.get("kind") == "armed_buystop" else "legacy_52w_breakout")}


# ---------------------------------------------------------------------------------------------- levels
def _fin(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def levels_check(entry, stop, t1, t2=None) -> tuple[bool, str | None]:
    """(ok, reason): finite, positive, stop < entry < T1, and T2 (when given) above T1."""
    e, s, a, c = _fin(entry), _fin(stop), _fin(t1), _fin(t2)
    if e is None or s is None or a is None or e <= 0 or s <= 0:
        return False, "no_levels"
    if not s < e < a:
        return False, "levels_out_of_order"
    if t2 is not None and (c is None or c <= a):
        return False, "levels_out_of_order"
    return True, None


def fire_verdict(item: dict, decision: dict, pack: dict | None, note: str | None, b, j, day_volume, now: datetime, as_of, today) -> dict:
    """The Layer 12 verdict on a fire the live monitor would write: {triggered, reasons[], volume, validity, levels}. `pack`/`note` are fire_levels' result."""
    kind = "pullback" if decision.get("leg") == "pullback_reclaim" else "breakout"
    reasons = []
    lv = (pack or {}).get("lv") or {}
    if pack is None:
        lok, lwhy = False, "no_levels"
    else:
        lok, lwhy = levels_check(decision.get("entry"), lv.get("stop_price"), lv.get("t1_price"), lv.get("t2_price"))
        if lok and note:
            lok, lwhy = False, "risk_cap"
    if not lok:
        reasons.append(lwhy)
    vol = volume_check(kind, day_volume, b, j, now)
    if not vol["confirmed"]:
        reasons.append(vol["reason"])
    val = validity(item, b, j, as_of, today) if b is not None else {"valid": False, "age": None, "window": None, "structure_valid": False, "trigger_type": None}
    if not val["structure_valid"]:
        reasons.append("structure_invalid")
    elif not val["valid"]:
        reasons.append("setup_expired")
    only_volume = bool(reasons) and all(is_volume_reason(r) or r == "volume_never_confirmed" for r in reasons)
    return {"triggered": not reasons, "reasons": reasons, "kind": kind, "volume": vol, "validity": val, "levels": {"ok": lok, "why": lwhy, "note": note},
            "deferred_only_by_volume": only_volume and bool(vol.get("pending")), "validity_paused": bool(vol.get("pending")) and only_volume}


# ---------------------------------------------------------------------------------------------- the Event gap path
def event_pick_check(pick: dict, b=None) -> dict:
    """The same two rules for an Event Desk pick (episodic_pivot / gap_and_go): valid levels, and gap-day volume >= EVENT_VOL_X x the 20-day average.
    `b` = the symbol's Bars ending on the signal day (e2_live.scan has them); without it only the pick's own 50-day `relvol` (episodic_pivot) is known and the 20-day basis is reported unavailable.
    The gap day is the signal day for episodic_pivot and signal day - days_held - 1 for gap_and_go. Returns {ok, reasons[], levels, volume}."""
    plan = pick.get("plan") or {}
    lok, lwhy = levels_check(plan.get("entry_ref"), plan.get("stop"), plan.get("t1"), plan.get("t2"))
    meta = pick.get("meta") or {}
    vol = {"threshold": EVENT_VOL_X, "relvol50_meta": meta.get("relvol"), "relvol20": None, "gap_index": None, "confirmed": False, "reason": None}
    if b is not None:
        i = b.n - 1
        g = i - int(meta.get("days_held", -1)) - 1 if pick.get("detector") == "gap_and_go" and meta.get("days_held") is not None else i
        vol["gap_index"] = int(g)
        r20 = _fin(b.relvol20[g]) if 0 <= g < b.n else None
        vol["relvol20"] = None if r20 is None else round(r20, 3)
        if r20 is None:
            vol["reason"] = "volume_unavailable"
        else:
            vol["confirmed"] = bool(r20 >= EVENT_VOL_X)
            vol["reason"] = None if vol["confirmed"] else f"volume_below_{EVENT_VOL_X:g}x"
    else:
        vol["reason"] = "volume_unavailable"
    reasons = ([] if lok else [lwhy]) + ([] if vol["confirmed"] else [vol["reason"]])
    return {"ok": not reasons, "reasons": reasons, "levels": {"ok": lok, "why": lwhy}, "volume": vol, "symbol": pick.get("symbol"), "detector": pick.get("detector")}

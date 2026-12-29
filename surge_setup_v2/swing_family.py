"""R-163: the Swing Desk's candidates on the Surge Desk, re-built with the remediated structure (SURGE_UNIFIED=on only).

Source: the Swing Desk's own nightly report (engine_settings key `surge_report`, written by surge_report.py at 19:30 IST and after each restart). It is READ, never written:
the Swing Desk keeps operating exactly as it is. Every Swing row of the near and medium horizons (ready, watchlist, background) brings its symbol, its layer scores
(relative strength, price action, accumulation, technical, smart money), its stage, its relative-strength percentile, its sector and its thesis. The Surge Desk then
re-identifies the structure from the bars (audit R1, R2, S1, S2, T1-T3):

  base      unified.find_base: the pivot is a confirmed swing high (equal highs count), the base runs from it to today (intact) or to the breakout bar;
            at least 10 sessions, at most 35 % deep.
  entry     intact base within 5 % of the pivot: ARMED buy-stop at pivot + 0.25 % (valid 5 sessions); further away: FORMING with probable levels.
            Broken in the last 5 sessions: ARMED buy-stop at today's high + 0.25 % when that is within 3 % of the pivot; else LATE: FORMING, waiting for a
            retest of the pivot zone (pivot - 0.5 ATR to pivot) - no entry is offered above it.
  stop      the base's last contraction low (last internal swing low inside the base) - 0.25 ATR - 1.0 ATR (the validated wider stop, R-94). Never an ATR cap:
            when it is further than the horizon's limit the row is rejected "structure too far" (Tier 0).
  targets   structural only (unified.levels): swing highs, the 52-week high, the base's measured move (pivot + base depth).
  horizon   near 40 sessions, medium 130 (the Swing Desk's time stops); a symbol on both horizons is taken once, near first.
"""
from __future__ import annotations

import logging

import numpy as np

from .definitions import fin, ENTRY_BUFFER, CHASE_MAX, candle, close_top
from . import unified as U

log = logging.getLogger("surge.setup_v2.swing")
NAME = "SW_BASE_BREAKOUT"
HORIZON = {"near": 40, "medium": 130}
VALID = 5
NEAR_PIVOT = 0.95
NEAR_PIVOT_FIX = 0.97      # R-190 (SURGE_SETUP_FIX has SW_BASE_BREAKOUT; audit F1): the chase limit is 3 %, so arming 3-5 % below the pivot only filed rows as Skipped
VOL_CONFIRM = 1.4          # R-190 (review R-189): the breakout day's volume over the 50-day average; fills on >= 1.4x made +0.106R vs +0.023R in the R-189 proxy
MIN_RR = 1.5


def load_report(conn) -> dict | None:
    with conn.cursor() as cur:
        cur.execute("select value from engine_settings where key = 'surge_report'")
        r = cur.fetchone()
    return r[0] if r else None


def swing_rows(report: dict | None) -> dict:
    """symbol -> (horizon, row) over near then medium; ready, watchlist and background rows."""
    out: dict = {}
    if not report:
        return out
    for hn in ("near", "medium"):
        hv = (report.get("horizons") or {}).get(hn) or {}
        for sec in ("ready", "watchlist", "background"):
            for row in hv.get(sec) or []:
                s = row.get("symbol")
                if s and s not in out:
                    out[s] = (hn, sec, row)
    return out


def layer_scores(row: dict) -> dict:
    lb = row.get("layer_breakdown") or {}
    out = {}
    for k in ("rs", "price_action", "accumulation", "technical", "smart_money", "sector", "fundamental"):
        v = (lb.get(k) or {}).get("score")
        if v is not None:
            out[k] = float(v)
    return out


def candidate(b, t: int, P, hn: str, row: dict) -> dict:
    """One Swing-family candidate on bar t (FORMING / ARMED / REJECTED before the decision tree)."""
    h = HORIZON[hn]
    atr = float(b.atr14[t]) if fin(b.atr14[t]) else None
    base_info = {"family": "swing", "swing_horizon": hn, "swing_tier": row.get("tier"), "swing_score": row.get("score"), "swing_thesis": row.get("key_thesis"),
                 "swing_triage": (row.get("triage") or {}).get("state"), "horizon": h, "valid": VALID}
    if atr is None or atr <= 0:
        return {"setup": NAME, "stage": "REJECTED", "t": t, "reasons": ["nan_atr"], **base_info}
    base = U.find_base(b, P, t)
    if base is None:
        return {"setup": NAME, "stage": "REJECTED", "t": t, "reasons": ["no_valid_base_from_swing_points"], **base_info}
    piv, c = base["pivot"], float(b.c[t])
    stop = base["last_low"] - (U.STRUCT_BUFFER_ATR + U.VALIDATED_EXTRA_ATR) * atr
    stop_basis = f"base contraction low {base['last_low']:.2f} - {U.STRUCT_BUFFER_ATR + U.VALIDATED_EXTRA_ATR:g} ATR (structure + validated buffer)"
    bo = base["breakout_bar"]
    relvol_bo = float(b.relvol[bo]) if bo is not None and fin(b.relvol[bo]) else None
    checks = {"base_quality": bool(base["depth"] <= 0.35 and (base["tightening"] or (base["dry_up"] is not None and base["dry_up"] <= 0.8))),
              "volume": bool(relvol_bo is not None and relvol_bo >= 1.5) if bo is not None else bool(base["dry_up"] is not None and base["dry_up"] <= 0.9),
              "candle": candle(b, t, atr) is not None, "close_quality": close_top(b, t, 0.30), "hold": bool(c > base["last_low"]),
              "breakout_relvol": relvol_bo, "base_depth": base["depth"], "base_length": base["length"], "tightening": base["tightening"], "dry_up": base["dry_up"]}
    common = {"setup": NAME, "t": t, "atr": atr, "close": c, "stop": float(stop), "stop_basis": stop_basis, "inval": float(base["last_low"]), "leg": (base["base_low"], piv),
              "t1_struct": base["measured_move"], "t1_name": "measured move of the base", "checks": checks, "base": base, "candle": candle(b, t, atr), **base_info}
    zone = (round(piv - 0.5 * atr, 2), round(piv, 2))
    fix = U.fix_on(NAME)                                                                 # R-190: arm within 3 % (audit F1) and confirm on a daily close with volume
    near = NEAR_PIVOT_FIX if fix else NEAR_PIVOT
    if fix:
        common["fill_rule"] = (f"volume pace: price at or above the buy-stop (within 3 %) while today's volume so far is at least {VOL_CONFIRM:g}x the 50-day average "
                               "scaled to the time of day (15-minute check, R-192); else a daily close at or above it on that volume")
        va = float(np.mean(b.v[max(0, t - 49):t + 1]))
        if np.isfinite(va) and va > 0:
            common["vol_avg50"] = round(va, 1)
    if base["status"] == "intact":
        entry = round(piv * ENTRY_BUFFER, 4)
        if c >= near * piv:
            return {**common, "stage": "ARMED", "setup_bar": t, "entry": entry}
        return {**common, "stage": "FORMING", "entry_probable": entry, "waiting": f"price within {100 * (1 - near):.0f} % of the base pivot {piv:.2f} (now {100 * (1 - c / piv):.1f} % below)", "zone": zone}
    ent = round(float(b.h[t]) * ENTRY_BUFFER, 4)
    if ent <= piv * CHASE_MAX:
        return {**common, "stage": "ARMED", "setup_bar": t, "entry": ent}
    return {**common, "stage": "FORMING", "late": True, "entry_probable": round(piv * ENTRY_BUFFER, 4), "zone": zone,
            "waiting": f"LATE: the pivot {piv:.2f} broke {t - bo} session(s) ago and price is {100 * (c / piv - 1):.1f} % above it; wait for a retest of {zone[0]:.2f}-{zone[1]:.2f}"}


def finish(cand: dict, b, t: int, P, info: dict) -> dict:
    """Levels and the decision tree for a Swing-family candidate (ARMED: final; FORMING: probable levels)."""
    entry = cand.get("entry") if cand["stage"] == "ARMED" else cand.get("entry_probable")
    if entry is None or cand["stage"] == "REJECTED":
        return cand
    pool, proj = U.target_pools(b, P, t, entry, [(cand["t1_struct"], cand["t1_name"])], leg=cand["leg"])  # R-165: off = structural_levels(...) exactly
    lv = U.levels(entry, cand["stop"], cand["horizon"], MIN_RR, pool, cand["leg"], proj, U.zone_gap(b, t))
    R = entry - cand["stop"]
    cand["no_overhead"] = (not any(entry < p <= entry + R for p, _l in pool)) if R > 0 else None
    rsi = float(b.rsi14[t]) if fin(b.rsi14[t]) else None
    dec = U.decide(cand, info, rsi, cand["horizon"])
    cand.update({"decision": dec, "conviction": dec["conviction"], "size_r": None, "soft_score": None, "promoters": {}, "gates": {}})
    if cand["stage"] == "FORMING":
        pj = {"projected": True, "probable": True, "entry": entry, "stop": round(cand["stop"], 4), "atr": cand["atr"],
              "basis": "probable: buy-stop at the pivot + 0.25 % once price is within 5 % of it" if not cand.get("late") else "probable: buy-stop at the pivot + 0.25 % after a retest of the pivot zone"}
        if "reject" in lv:
            pj.update({"t1": lv.get("t1"), "t2": None, "rr": lv.get("rr"), "risk_pct": lv.get("risk_pct"), "t1_rule": lv.get("t1_rule"), "note": lv["reject"]})
        else:
            pj.update({k: lv.get(k) for k in ("t1", "t2", "rr", "risk_pct", "t1_rule", "t2_rule", "open_air")})
            if lv.get("t1_projection"):
                pj["t1_projection"] = True
        cand["proj"] = pj
        if dec["tier0_fails"]:                                                           # R-163: a hard-gate failure on a forming row is Skipped too
            cand.update({"stage": "REJECTED", "reasons": list(dec["tier0_fails"])})
        return cand
    reasons = list(dec["decision_reasons"])
    if "reject" in lv:
        reasons.append(lv["reject"])
    if entry > cand["close"] * CHASE_MAX:
        reasons.append("t0_chase_entry_over_3pct_above_close")
    cand.update({k: v for k, v in lv.items() if k != "reject"})
    if reasons:
        cand.update({"stage": "REJECTED", "reasons": reasons})
    return cand

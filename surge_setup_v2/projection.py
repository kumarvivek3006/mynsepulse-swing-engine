"""R-162 (owner, 23 Dec 2026 20:05 IST: "we also should have the entry, target and SL on cards as it's there on SWING desk").

A FORMING setup has no setup bar yet, so it has no real levels. This module projects them: it assumes the setup bar forms AT the zone the setup is waiting for,
with its low on the zone and a range of SETUP_BAR_RANGE_ATR x ATR, and then applies each setup's OWN stop rule and the shared R:R rule (gates.levels) to that bar.
The projection is display only: it is never stored as an entry, never arms anything and never feeds the state machine. The real levels are set by the real setup bar.

Per setup (the zone low `zl` the setup bar is assumed to touch, and the stop rule copied from the setup module):
  BOS_RETEST       zl = broken swing high                        stop = zl - 0.5 ATR             (module: retest bar low - 0.5 ATR)
  ORDER_BLOCK      zl = block high                               stop = block low - 0.5 ATR      (module: same)
  LIQUIDITY_SWEEP  zl = swept low (the reclaim close)            stop = sweep low - 0.5 ATR      (module: same)
  FVG_FILL         zl = 50 % of the gap                          stop = gap low - 0.5 ATR        (module: same)
  PULLBACK         zl = 20 EMA today                             stop = zl - 0.5 ATR             (module: setup bar low - 0.5 ATR)
  BO_PULLBACK      zl = breakout pivot                           stop = pivot - 0.5 ATR          (module: same)
  BO_FVG           zl = 50 % of the breakout gap                 stop = min(gap low, pivot) - 0.5 ATR (module: same); T1 = measured move
  WYCKOFF_ACC      zl = today's low (the last point of support)  stop = spring - 1 ATR           (module: same); T1 = entry + 2R
                   R-187 SURGE_WYCKOFF_STOP=lps: stop = zl - 1 ATR (module: LPS bar low - 1 ATR)
T1: the setup's structural target where the module has one that does not need the setup bar (order block prior swing high or measured move, pullback swing high,
Wyckoff 2R), else the next 5-5 pivot high above the projected entry; gates.levels then applies the minimum R:R and T2 exactly as for an armed setup.
"""
from __future__ import annotations
from .definitions import fin, ENTRY_BUFFER, nearest_pivot_high_above, resistances_above
from .gates import levels

SETUP_BAR_RANGE_ATR = 0.75           # assumed setup-bar range: a typical reversal day at a support zone is a little under one ATR


def _zone(name: str, c: dict, b, t: int, atr: float):
    """(zone low the setup bar touches, stop, structural T1 or None, leg) or None when the zone is unknown."""
    if c.get("rt_zone"):                                                                 # R-190: rows from the shared pullback-and-turn step (SURGE_SETUP_FIX)
        inv, top = (float(x) for x in c["rt_zone"])
        low = c.get("rt_low")
        zl = float(low) if fin(low) else top                                             # the reversal bar forms at the pullback low, else at the zone top
        stop = (float(low) if fin(low) else (float(c["rt_level"]) if fin(c.get("rt_level")) else top)) - 0.5 * atr
        if fin(c.get("rt_floor")):
            stop = min(stop, float(c["rt_floor"]))                                       # an order block keeps its stop under the block
        t1 = float(c["rt_t1"]) if fin(c.get("rt_t1")) else None
        lo = c.get("base_low") if fin(c.get("base_low")) else (c.get("sc") if fin(c.get("sc")) else None)
        return zl, stop, t1, (float(lo) if lo is not None else None, None)
    if name == "BOS_RETEST" and fin(c.get("level")):
        z = float(c["level"]); return z, z - 0.5 * atr, None, (None, None)
    if name == "ORDER_BLOCK" and c.get("zone"):
        lo, hi = (float(x) for x in c["zone"]); return hi, lo - 0.5 * atr, None, (lo, None)
    if name == "LIQUIDITY_SWEEP" and fin(c.get("level")):
        s = c.get("sweep_bar"); low = float(min(b.l[s:t + 1])) if isinstance(s, int) else float(c["level"])
        return float(c["level"]), low - 0.5 * atr, None, (low, None)
    if name == "FVG_FILL" and c.get("zone"):
        glo, ghi = (float(x) for x in c["zone"]); return (glo + ghi) / 2.0, glo - 0.5 * atr, None, (None, None)
    if name == "PULLBACK" and str(c.get("variant") or "").startswith("zone") and fin(c.get("zone_support")):   # R-165: the support zone, not only the 20 EMA
        z = float(c["zone_support"]); H = c.get("swing_high"); return z, z - 0.5 * atr, (float(H) if fin(H) else None), (None, float(H) if fin(H) else None)
    if name == "PULLBACK" and fin(b.ema20[t]):
        z = float(b.ema20[t]); H = c.get("swing_high"); return z, z - 0.5 * atr, (float(H) if fin(H) else None), (None, float(H) if fin(H) else None)
    if name == "BO_FVG" and c.get("zone") and fin(c.get("pivot")):                        # R-184: the bar is assumed at the 50 % fill; stop = min(gap bottom, pivot) - 0.5 ATR
        glo, ghi = (float(x) for x in c["zone"]); p = float(c["pivot"]); bl = c.get("base_low")
        return (glo + ghi) / 2.0, min(glo, p) - 0.5 * atr, (p + (p - float(bl)) if fin(bl) else None), ((float(bl) if fin(bl) else None), None)
    if name == "BO_PULLBACK" and fin(c.get("pivot")):
        z = float(c["pivot"]); return z, z - 0.5 * atr, None, (None, None)
    if name == "WYCKOFF_ACC" and fin(c.get("spring")):
        from .unified import wyckoff_lps_stop                                             # R-187: SURGE_WYCKOFF_STOP=lps -> the assumed LPS bar's low (zl) - 1 ATR
        return float(b.l[t]), (float(b.l[t]) if wyckoff_lps_stop() else float(c["spring"])) - 1.0 * atr, None, (float(c["sc"]) if fin(c.get("sc")) else None, float(c["ar"]) if fin(c.get("ar")) else None)
    return None


def project(name: str, c: dict, b, t: int, P) -> dict | None:
    """Projected entry / stop / T1 / T2 for a FORMING candidate, or None when it cannot be projected. Never raises."""
    try:
        atr = float(b.atr14[t])
        if not (fin(atr) and atr > 0):
            return None
        z = _zone(name, c, b, t, atr)
        if z is None:
            return None
        zl, stop, t1s, leg = z
        entry = round((zl + SETUP_BAR_RANGE_ATR * atr) * ENTRY_BUFFER, 4)
        if not (fin(entry) and fin(stop) and entry > stop):
            return None
        R = entry - stop
        if name == "WYCKOFF_ACC" and not c.get("rt_zone"):
            t1s = entry + 2.0 * R
        elif t1s is None or t1s <= entry:
            t1s = nearest_pivot_high_above(b, P, t, entry)
        from . import unified as U
        if U.on():                                                                       # R-163: probable levels from structure only (no R floors, no 2R Wyckoff target)
            if name == "WYCKOFF_ACC" and not c.get("rt_zone"):
                t1s = None
            own = [(t1s, (c.get("t1_name") if U.targets_v2() else None) or "setup structural target")] if t1s is not None and t1s > entry else []
            from .definitions import SPEC as _SPEC
            _pool, _proj = U.target_pools(b, P, t, entry, own, leg=leg)                           # R-165: off = structural_levels(...) exactly
            lv = U.levels(entry, stop, _SPEC[name]["h"], _SPEC[name]["min_rr"], _pool, leg, _proj, U.zone_gap(b, t))
            lv.setdefault("t1", lv.get("t1")); lv.setdefault("t2", lv.get("t2"))
            out = {"projected": True, "probable": True, "entry": entry, "stop": round(float(stop), 4), "zone_low": round(zl, 4), "atr": atr,
                   "basis": f"probable: the setup bar forming at {zl:.2f} with a {SETUP_BAR_RANGE_ATR} ATR range; final levels are set by that bar"}
            if "reject" in lv:
                out.update({"t1": lv.get("t1"), "t2": None, "rr": lv.get("rr"), "risk_pct": lv.get("risk_pct", round(100 * R / entry, 3)), "t1_rule": lv.get("t1_rule"), "note": lv["reject"]})
            else:
                out.update({"t1": lv.get("t1"), "t2": lv.get("t2"), "rr": lv.get("rr"), "risk_pct": lv.get("risk_pct"), "t1_rule": lv.get("t1_rule"), "t2_rule": lv.get("t2_rule"),
                            "open_air": lv.get("open_air"), **({"t1_projection": True} if lv.get("t1_projection") else {})})
            return out
        lv = levels(name, entry, stop, t1s, resistances_above(b, P, t, entry), leg)
        out = {"projected": True, "entry": entry, "stop": round(float(stop), 4), "zone_low": round(zl, 4), "atr": atr,
               "basis": f"assumes the setup bar forms at {zl:.2f} with a {SETUP_BAR_RANGE_ATR} ATR range; final levels are set by that bar"}
        if "reject" in lv:
            out.update({"t1": None, "t2": None, "rr": lv.get("rr"), "risk_pct": round(100 * R / entry, 3), "t1_rule": None, "note": lv["reject"]})
        else:
            out.update({k: lv[k] for k in ("t1", "t2", "rr", "risk_pct", "t1_rule")})
        return out
    except Exception:                                                                    # noqa: BLE001 - a projection never blocks the scan
        return None

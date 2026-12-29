"""Daily scan across the seven setups for one symbol on its last bar: detect, gate, level, size. Pure given the per-symbol context `info`."""
from __future__ import annotations
from . import bos_retest, order_block, liquidity_sweep, fvg_fill, pullback, bo_pullback, wyckoff_acc, bo_fvg
from .definitions import fin, resistances_above, SPEC
from .gates import classify, levels, chase_ok, size
from .pivot_detector import Pivots
from .projection import project
from . import unified as U

MODULES = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, fvg_fill, pullback, bo_pullback, wyckoff_acc, bo_fvg)}
SWITCH_KEY = {"BOS_RETEST": "BOS_RETEST", "ORDER_BLOCK": "ORDER_BLOCK", "LIQUIDITY_SWEEP": "LIQUIDITY_SWEEP", "FVG_FILL": "FVG_FILL", "PULLBACK": "PULLBACK", "BO_PULLBACK": "BO_PULLBACK", "WYCKOFF_ACC": "WYCKOFF", "BO_FVG": "BO_FVG", "SW_BASE_BREAKOUT": "SWING"}


def scan_symbol(b, t: int, info: dict, setups, P=None) -> list[dict]:
    """Candidates on bar t: FORMING (waiting text), ARMED (gates passed, levels and size), or REJECTED (reasons). A NaN input never drops a row silently."""
    P = P or Pivots(b)
    out = []
    nan = [k for k, a in (("open", b.o), ("high", b.h), ("low", b.l), ("close", b.c), ("volume", b.v), ("atr", b.atr14)) if not fin(a[t])]
    if nan:                                                                            # a NaN input is a visible REJECTED row per setup, never a silent drop
        return [{"setup": name, "stage": "REJECTED", "t": t, "reasons": [f"nan_{k}" for k in nan]} for name in setups if name in MODULES]
    for name in setups:
        if name not in MODULES:
            continue                                                                     # the Swing family is built by swing_family, not here
        try:
            cand = MODULES[name].evaluate(b, t, P, info)
        except Exception as e:                                                         # noqa: BLE001
            out.append({"setup": name, "stage": "REJECTED", "t": t, "reasons": [f"error_{type(e).__name__}"]})
            continue
        if cand is None:
            continue
        if cand["stage"] == "FORMING":
            pj = project(name, cand, b, t, P)                                          # R-162: display-only projected levels at the zone; never an entry
            if pj is not None:
                cand["proj"] = pj
            if U.on():                                                                   # R-163 (owner 24 Dec 00:03 IST): the tree runs on forming rows too; a hard-gate failure is Skipped
                dec = U.decide(cand, info, float(b.rsi14[t]) if fin(b.rsi14[t]) else None, SPEC[name]["h"])
                cand.update({"family": "setup", "decision": dec, "conviction": dec["conviction"], "size_r": None, "horizon": SPEC[name]["h"]})
                if dec["tier0_fails"]:
                    cand.update({"stage": "REJECTED", "reasons": list(dec["tier0_fails"])})
            out.append(cand)
            continue
        bad = [k for k in ("entry", "stop", "atr", "close") if not fin(cand.get(k))]
        if bad or not fin(b.v[t]):
            out.append({**cand, "stage": "REJECTED", "reasons": [f"nan_{k}" for k in bad] + ([] if fin(b.v[t]) else ["nan_volume"])})
            continue
        if U.on():
            out.append(_unified_armed(name, cand, b, t, info, P))
            continue
        if name == "WYCKOFF_ACC" and cand["t1_struct"] is None:
            cand["t1_struct"] = cand["entry"] + 2.0 * (cand["entry"] - cand["stop"])
        res = resistances_above(b, P, t, cand["entry"])
        R = cand["entry"] - cand["stop"]
        cand["no_overhead"] = not any(cand["entry"] < r <= cand["entry"] + R for r in res) if R > 0 else None
        g = classify(cand, {**info, "rsi": float(b.rsi14[t]) if fin(b.rsi14[t]) else None})
        lv = levels(name, cand["entry"], cand["stop"], cand["t1_struct"], res, cand["leg"])
        reasons = list(g["reasons"])
        if "reject" in lv:
            reasons.append(lv["reject"])
        if not chase_ok(cand["entry"], cand["close"]):
            reasons.append("chase_guard_entry_over_3pct")
        if info.get("liquid") is False:
            reasons.append("illiquid")
        cand.update({"gates": g["values"], "promoters": g["promoters"], "soft_score": g["soft_score"], "size_r": size(name, g["soft_score"]), **{k: v for k, v in lv.items() if k != "reject"},
                     "horizon": SPEC[name]["h"], "valid": SPEC[name]["valid"]})
        if reasons:
            cand.update({"stage": "REJECTED", "reasons": reasons})
        out.append(cand)
    return out


def _unified_armed(name: str, cand: dict, b, t: int, info: dict, P) -> dict:
    """R-163 (SURGE_UNIFIED=on): structural levels only, the three-tier tree, conviction. Sizing is the user's: size_r is None."""
    h = SPEC[name]["h"]
    own = [(cand["t1_struct"], cand.get("t1_name") or "setup structural target")] if cand.get("t1_struct") is not None else []
    pool, proj = U.target_pools(b, P, t, cand["entry"], own, leg=cand.get("leg"))                              # R-165: off = structural_levels(...) exactly
    R = cand["entry"] - cand["stop"]
    cand["no_overhead"] = (not any(cand["entry"] < p <= cand["entry"] + R for p, _l in pool)) if R > 0 else None
    rsi = float(b.rsi14[t]) if fin(b.rsi14[t]) else None
    lv = U.levels(cand["entry"], cand["stop"], h, SPEC[name]["min_rr"], pool, cand.get("leg"), proj, U.zone_gap(b, t))
    dec = U.decide(cand, info, rsi, h)
    reasons = list(dec["decision_reasons"])
    if "reject" in lv:
        reasons.append(lv["reject"])
    if not chase_ok(cand["entry"], cand["close"]):
        reasons.append("t0_chase_entry_over_3pct_above_close")
    cand.update({"family": "setup", "decision": dec, "conviction": dec["conviction"], "soft_score": None, "size_r": None, "promoters": {}, "gates": {},
                 **{k: v for k, v in lv.items() if k != "reject"}, "horizon": h, "valid": SPEC[name]["valid"], "stop_basis": cand.get("stop_basis") or "setup structure - 0.5 ATR"})
    if reasons:
        cand.update({"stage": "REJECTED", "reasons": reasons})
    return cand

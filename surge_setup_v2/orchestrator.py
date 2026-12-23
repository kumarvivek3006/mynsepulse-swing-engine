"""Daily scan across the seven setups for one symbol on its last bar: detect, gate, level, size. Pure given the per-symbol context `info`."""
from __future__ import annotations
from . import bos_retest, order_block, liquidity_sweep, fvg_fill, pullback, bo_pullback, wyckoff_acc
from .definitions import fin, resistances_above, SPEC
from .gates import classify, levels, chase_ok, size
from .pivot_detector import Pivots
from .projection import project

MODULES = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, fvg_fill, pullback, bo_pullback, wyckoff_acc)}
SWITCH_KEY = {"BOS_RETEST": "BOS_RETEST", "ORDER_BLOCK": "ORDER_BLOCK", "LIQUIDITY_SWEEP": "LIQUIDITY_SWEEP", "FVG_FILL": "FVG_FILL", "PULLBACK": "PULLBACK", "BO_PULLBACK": "BO_PULLBACK", "WYCKOFF_ACC": "WYCKOFF"}


def scan_symbol(b, t: int, info: dict, setups, P=None) -> list[dict]:
    """Candidates on bar t: FORMING (waiting text), ARMED (gates passed, levels and size), or REJECTED (reasons). A NaN input never drops a row silently."""
    P = P or Pivots(b)
    out = []
    nan = [k for k, a in (("open", b.o), ("high", b.h), ("low", b.l), ("close", b.c), ("volume", b.v), ("atr", b.atr14)) if not fin(a[t])]
    if nan:                                                                            # a NaN input is a visible REJECTED row per setup, never a silent drop
        return [{"setup": name, "stage": "REJECTED", "t": t, "reasons": [f"nan_{k}" for k in nan]} for name in setups]
    for name in setups:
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
            out.append(cand)
            continue
        bad = [k for k in ("entry", "stop", "atr", "close") if not fin(cand.get(k))]
        if bad or not fin(b.v[t]):
            out.append({**cand, "stage": "REJECTED", "reasons": [f"nan_{k}" for k in bad] + ([] if fin(b.v[t]) else ["nan_volume"])})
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

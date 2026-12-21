"""
surge_taglv.py — R-119 item 5 (owner's order of 22 Dec 2026): SETUP TAGS DRIVE THE STOP AND TARGETS OF THE ROW. SURGE_TAG_LEVELS = off | shadow | on, DEFAULT OFF (own variable only; not the master).

The taxonomy (surge_taxonomy.py) already computes, for every row, the stop and targets of the setup the row IS (A breakout, B pullback, C Wyckoff / Stage 1-2 reversal, D event gap, E pocket pivot), but they were only recorded beside
Layer 13's. This module can make them the row's levels:
  stop    the tag's structural support minus its ATR buffer, buffers as the owner specified: A 1.5, B 0.75, C 1.0 (spring low), D 0.5, E 0.5 (env SURGE_TAGLV_BUF_A..E). The taxonomy's own defaults (B 0.5, C 0.5) stay
          untouched, so its fields in the row do not move; the difference is applied here.
  T1 / T2 the tag's structural targets (nearest resistance, then the Fibonacci extension); a tag T1 that is missing or not above the entry falls back to Layer 13's targets; a T2 not above T1 falls back to Layer 13's, then to T1 + half the T1 distance.
  entry   the row's own entry, unchanged. A tag whose stop is not under the entry leaves the row on Layer 13's levels (counted, never guessed); a tag with no structural T1 (a stock at new highs) sets the stop and the targets stay Layer 13's (`targets_from: l13`).
  risk    a stop over the horizon's risk cap is a SIZE-DOWN (factor = cap / risk), as the live Trend stop: the row is surfaced, never rejected for width.
shadow: the row gains `tag_levels_shadow` (the tag, both sets of levels, the deltas); nothing else moves. on: the row's stop, targets, risk, R:R, trail ladder and basis text are the tag's; `v3c_live` carries the size-down
(`source: tag_levels`); a row this module handles skips the Trend widening of SURGE_V3C_STOP (the tag stop replaces it). SURGE_TAGLV_TAGS = the letters allowed (default A,B,C,D,E): E (pocket pivot) FAILED in the 8-year test (-0.059R), so
the owner can leave it out. Never raises: an error leaves the row on Layer 13's levels.
"""
from __future__ import annotations

import logging
import os

import surge_taxonomy as TX

log = logging.getLogger("surge.taglv")
TAG_BUF = {k: float(os.environ.get(f"SURGE_TAGLV_BUF_{k}", d)) for k, d in (("A", "1.5"), ("B", "0.75"), ("C", "1.0"), ("D", "0.5"), ("E", "0.5"))}
COUNT: dict = {}


def mode() -> str:
    v = (os.environ.get("SURGE_TAG_LEVELS", "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("SURGE_TAG_LEVELS=%r is not off|shadow|on; using off", v)
        return "off"
    return v


def allowed() -> set:
    return {x.strip().upper() for x in (os.environ.get("SURGE_TAGLV_TAGS", "A,B,C,D,E") or "").split(",") if x.strip()}


def _r(x, nd=2):
    return None if x is None else round(float(x), nd)


def apply(lv: dict | None, b, j: int, hn: str, caps: dict, stg, early: bool, rs_pct):
    """(levels, info). info None when the row has no usable tag (or lv is incomplete); info['applied'] is what `on` does with it. Never raises."""
    if lv is None or any(lv.get(x) is None for x in ("entry_price", "stop_price", "t1_price", "t2_price")):
        return lv, None
    try:
        a = TX.assess(b, j, hn, caps, stg, early, rs_pct)
        ok = allowed()
        cand = [t for t in a["tags"] if t["arch"] in ok and t["levels"] is not None]
        if not cand:
            COUNT["no_tag"] = COUNT.get("no_tag", 0) + 1
            return lv, None
        t = cand[0]                                                                    # tags arrive in precedence order
        arch, L = t["arch"], t["levels"]
        entry, atr = float(lv["entry_price"]), float(b.atr14[j])
        stop = TX._tick(float(L["stop"]) + (TX.BUF_ATR[arch] - TAG_BUF[arch]) * atr)
        if not (0 < stop < entry):
            COUNT["invalid"] = COUNT.get("invalid", 0) + 1
            return lv, None
        t1 = float(L["t1"]) if L.get("t1") is not None else None
        tgt_src = "tag"
        if t1 is None or not t1 > entry:                                               # no structural resistance above (a stock at new highs): the tag still sets the stop; the targets stay Layer 13's
            t1, tgt_src = float(lv["t1_price"]), "l13"
            if not t1 > entry:
                COUNT["invalid"] = COUNT.get("invalid", 0) + 1
                return lv, None
            COUNT["targets_l13"] = COUNT.get("targets_l13", 0) + 1
        t2 = float(L["t2"]) if tgt_src == "tag" and L.get("t2") is not None and float(L["t2"]) > t1 else (float(lv["t2_price"]) if float(lv["t2_price"]) > t1 else t1 + 0.5 * (t1 - entry))
        d = TX._tick(entry - stop)
        if d <= 0:
            COUNT["invalid"] = COUNT.get("invalid", 0) + 1
            return lv, None
        out = dict(lv)
        out.update(stop_price=stop, t1_price=TX._tick(t1), t2_price=TX._tick(t2), risk_pct=_r(100.0 * d / entry), rr_to_t1=_r((t1 - entry) / d), rr_to_t2=_r((t2 - entry) / d), stop_distance=_r(d),
                   stop_atr=_r(d / atr), stop_basis=f"{t['tag']} tag: {L.get('stop_basis')} (buffer {TAG_BUF[arch]:g} ATR)", t1_basis=(L.get("t1_basis") if tgt_src == "tag" else None) or lv.get("t1_basis"))
        if lv.get("trail_ladder") is not None:
            import surge_layer13 as L13
            lad = L13.trail_ladder(b, j, entry, d, hn)
            out.update(trail_ladder=lad["steps"], trail_refs=lad["refs"], time_stop_sessions=lad["time_stop_sessions"], trail_plan_text=lad["text"])
        cap = (caps or {}).get(hn)
        risk = float(out["risk_pct"])
        factor = 1.0 if cap is None or risk <= 0 else min(1.0, float(cap) / risk)
        info = {"source": "tag_levels", "tag": t["tag"], "arch": arch, "buffer_atr": TAG_BUF[arch], "k_atr": 0.0, "desk": None, "l13_stop": lv["stop_price"], "l13_t1": lv["t1_price"], "l13_t2": lv["t2_price"],
                "l13_risk_pct": lv.get("risk_pct"), "stop": out["stop_price"], "t1": out["t1_price"], "t2": out["t2_price"], "risk_pct": out["risk_pct"], "live_cap": cap,
                "over_live_cap": bool(cap is not None and risk > float(cap)), "l13_over_cap": bool(cap is not None and lv.get("risk_pct") is not None and float(lv["risk_pct"]) > float(cap)),
                "sizedown_factor": _r(factor, 3), "notional_x": _r(float(lv["risk_pct"]) / risk, 3) if risk > 0 and lv.get("risk_pct") else None, "targets_from": tgt_src, "n_tags": a["n_tags"], "applied": mode() == "on"}
        COUNT["tagged"] = COUNT.get("tagged", 0) + 1
        return out, info
    except Exception as exc:                                                            # noqa: BLE001
        COUNT["error"] = COUNT.get("error", 0) + 1
        log.error("SURGE|TAGLV|ERROR %s: %s", type(exc).__name__, str(exc)[:160])
        return lv, None

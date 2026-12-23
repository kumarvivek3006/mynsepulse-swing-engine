"""
Card rows (owner, 23 Dec 2026 18:42 IST: "UI and cards on surge should have same format and all the details as it is for SWING desk"): every v2 candidate and trade is also
emitted in the Swing Desk's own row shapes (SurgeRow for a setup card, SurgeTrade for a trade card), so the UI renders it with the Swing Desk's card components unchanged.
Fields v2 has no counterpart for (the 14-layer breakdown, conviction coverage, exhaustion) are left empty, never invented. Pure: numpy only.
"""
from __future__ import annotations

from .definitions import SPEC, fin

LABEL = {"BOS_RETEST": "BOS retest", "ORDER_BLOCK": "Order block", "LIQUIDITY_SWEEP": "Liquidity sweep", "FVG_FILL": "FVG fill", "PULLBACK": "Pullback in a strong trend",
         "BO_PULLBACK": "Breakout pullback", "WYCKOFF_ACC": "Wyckoff accumulation"}
STOP_BASIS = {"BOS_RETEST": "retest bar low - 0.5 ATR", "ORDER_BLOCK": "order block low - 0.5 ATR", "LIQUIDITY_SWEEP": "sweep low - 0.5 ATR", "FVG_FILL": "gap bottom (bar 1 high) - 0.5 ATR",
              "PULLBACK": "pullback bar low - 0.5 ATR", "BO_PULLBACK": "breakout pivot - 0.5 ATR", "WYCKOFF_ACC": "spring low - 1.0 ATR"}
THESIS = {"BOS_RETEST": "A confirmed 5-5 swing high broke on volume and the retest held above it.", "ORDER_BLOCK": "Price returned into the last down bar before a displacement impulse and reacted.",
          "LIQUIDITY_SWEEP": "A confirmed swing low was swept and reclaimed within three bars.", "FVG_FILL": "A strong-bar fair-value gap was filled halfway and a continuation bar closed strong.",
          "PULLBACK": "After a strong advance, price pulled back to the 20 EMA on drying volume with an RSI reset and a reversal candle.",
          "BO_PULLBACK": "A tight base broke out on volume; the pivot retest held on low volume.", "WYCKOFF_ACC": "Selling climax, automatic rally, spring and reclaim, sign of strength, then a low-volume last point of support."}


def horizon(setup: str) -> str:
    h = SPEC[setup]["h"]
    return "near" if h <= 40 else "medium" if h <= 60 else "long"


def tier(promoters_passed: int | None) -> str | None:
    if promoters_passed is None:
        return None
    return "A" if promoters_passed >= 6 else "B" if promoters_passed >= 4 else "C"


def _r(x, n=2):
    return None if x is None or not fin(x) else round(float(x), n)


def surge_row(c: dict, b, t: int, info: dict, sector: str | None) -> dict:
    """A SurgeRow-shaped dict for one v2 candidate (FORMING / ARMED / REJECTED)."""
    setup, stage_ = c["setup"], c["stage"]
    armed_ = stage_ == "ARMED"
    gates = {k: bool(v) for k, v in (c.get("gates") or {}).items() if v is not None}
    promo = c.get("promoters") or {}
    e, s = c.get("entry"), c.get("stop")
    t1, t2 = c.get("t1"), c.get("t2")
    pj = c.get("proj") if stage_ == "FORMING" and isinstance(c.get("proj"), dict) else None    # R-162: projected levels for a FORMING setup (display only)
    if pj is not None:
        e, s, t1, t2 = pj.get("entry"), pj.get("stop"), pj.get("t1"), pj.get("t2")
        c = {**c, "atr": pj.get("atr"), "rr": pj.get("rr"), "risk_pct": pj.get("risk_pct"), "t1_rule": pj.get("t1_rule")}
    R = (e - s) if (e is not None and s is not None) else None
    hi52 = float(max(b.h[max(0, t - 251):t + 1])); lo52 = float(min(b.l[max(0, t - 251):t + 1]))
    hi20, lo20 = float(max(b.h[max(0, t - 19):t + 1])), float(min(b.l[max(0, t - 19):t + 1]))
    close = float(b.c[t])
    extras = [x for x in (c.get("candle") and f"candle: {c['candle'].replace('_', ' ')}", c.get("fib") and f"Fib {c['fib']} confluence") if x]
    return {
        "symbol": c.get("symbol"), "horizon": horizon(setup), "status": "watchlist", "trigger_status": "pending", "fill_status": None, "fill_estimate": None,
        "trigger_date": None, "breakout_date": None, "fill_date": None, "trigger_price": e, "fill_price_estimate": e, "estimated_fill": e,
        "trigger_label": "Buy-stop" if armed_ else ("Projected buy-stop" if pj is not None else None), "levels_projected": pj is not None,
        "projection_basis": pj.get("basis") if pj is not None else None, "fill_label": None, "risk_pct_cap_violated": None, "risk_cap_pct": None,
        "stop_distance": _r(R), "stop_atr": _r(R / c["atr"]) if (R is not None and c.get("atr")) else None,
        "t1_pct": _r(100 * (t1 / e - 1)) if (t1 and e) else None, "t2_pct": _r(100 * (t2 / e - 1)) if (t2 and e) else None,
        "score": _r(100 * (c.get("soft_score") or 0) / 1.25, 0) if c.get("soft_score") is not None else None, "tier": tier(sum(1 for v in promo.values() if v)) if promo else None,
        "size_multiple": c.get("size_r"), "coverage_pct": None, "missing_layers": [],
        "sector_name": sector, "sector_rank": None, "sector_n": None, "stage": info.get("stage"), "days_in_stage": None, "days_in_stage_capped": None,
        "key_thesis": " ".join([LABEL[setup] + ":", THESIS[setup]] + ([f"({', '.join(extras)})"] if extras else [])),
        "trigger_condition": (f"Buy-stop at {e:.2f} (setup bar high + 0.25 %), valid {c.get('valid', SPEC[setup]['valid'])} sessions" if armed_ and e else
                              (c.get("waiting") and (f"Waiting for {c['waiting']}" + (f". Projected levels: {pj['basis']}" + (f" (projected {pj['note'].replace('_', ' ')})" if pj.get('note') else "") if pj is not None else ""))) or ("Rejected: " + ", ".join(r.replace('_', ' ') for r in c.get("reasons") or []))),
        "entry_price": e, "stop_price": s, "t1_price": t1, "t2_price": t2, "risk_pct": c.get("risk_pct"), "rr_to_t1": c.get("rr"),
        "rr_to_t2": _r((t2 - e) / R) if (t2 and e and R) else None, "atr14": _r(c.get("atr") or b.atr14[t]), "stop_basis": STOP_BASIS[setup],
        "trail_plan": f"Half off at T1 and the stop to entry; after T2 the rest trails at the highest high since T2 - 2 ATR; time stop {SPEC[setup]['h']} sessions",
        "last_close": _r(close), "levels_method": "projected" if pj is not None else "structural", "t1_basis": (c.get("t1_rule") or c.get("t1_name")), "t2_basis": "1.272 extension of the setup leg, else entry + 2R",
        "resistance_below_t1": [], "time_stop_sessions": SPEC[setup]["h"],
        "breakout_pivot": _r(c.get("level") or c.get("pivot")), "sessions_since_breakout": None, "extension_pct": _r(100 * (e / close - 1)) if e else None,
        "setup_state": "armed" if armed_ else ("forming" if stage_ == "FORMING" else "rejected"), "arming_criteria_met": sum(gates.values()) if gates else None,
        "arming_criteria_total": len(gates) if gates else None, "arming_criteria_detail": gates, "arming_values": None,
        "arm_order_price": e if armed_ else None, "arm_expiry_sessions": c.get("valid") if armed_ else None, "pullback_retest_zone": list(c["zone"]) if c.get("zone") else None,
        "distance_to_pivot_pct": None, "exhaustion_pass": None, "exhaustion_reasons": [], "exhaustion_score": None, "rsi_14": _r(b.rsi14[t], 1),
        "extension_50ema_pct": _r(100 * (close / b.sma50[t] - 1)) if fin(b.sma50[t]) else None, "extension_200ema_pct": _r(100 * (close / b.sma200[t] - 1)) if fin(b.sma200[t]) else None,
        "consecutive_up_days": None, "gain_10sessions_pct": _r(100 * (close / b.c[t - 10] - 1)) if t >= 10 else None, "volume_climax_detected": None, "divergence_detected": None,
        "range_position_52w": _r((close - lo52) / (hi52 - lo52), 3) if hi52 > lo52 else None, "range_position_20d": _r((close - lo20) / (hi20 - lo20), 3) if hi20 > lo20 else None,
        "range_position_60d": None, "distance_from_52w_low_pct": _r(100 * (close / lo52 - 1)) if lo52 > 0 else None, "distance_from_52w_high_pct": _r(100 * (close / hi52 - 1)) if hi52 > 0 else None,
        "setup_archetype": LABEL[setup], "range_label": None, "range_size_multiplier": None,
        "size_note": f"{SPEC[setup]['base']}R base x soft score {c.get('soft_score')} ({sum(1 for v in promo.values() if v)} promoters)" if c.get("soft_score") is not None else None,
        "exhaustion_excluded_reason": ", ".join(r.replace("_", " ") for r in c.get("reasons") or []) if stage_ == "REJECTED" else None,
        "exclusion_kind": "setup_v2_gate" if stage_ == "REJECTED" else None, "layer_breakdown": {},
        "triage": {"badge": None, "state": "core", "reason": None, "reasons": [], "distance_to_trigger_pct": _r(100 * (e / close - 1)) if e else None},
    }


EXIT = {"stop": "stopped", "breakeven_stop": "stopped", "trail": "stopped", "time_stop": "time_stop"}


def surge_trade(st: dict, row: dict | None) -> dict:
    """A SurgeTrade-shaped dict for one FIRED / CLOSED v2 state row; `row` is the stored SurgeRow of the setup."""
    e, s0 = st.get("fill_price") or st.get("entry"), st.get("stop0")
    R = (e - s0) if (e is not None and s0 is not None) else None
    h = st.get("horizon")
    held = st.get("sessions_held") or 0
    closed = st.get("state") == "CLOSED"
    return {
        "id": f"v2:{st['symbol']}:{st['setup']}:{st.get('setup_date')}", "origin": "auto", "badge": "algorithmic", "symbol": st["symbol"],
        "horizon": (row or {}).get("horizon"), "state": "CLOSED" if closed else "ACTIVE", "entry_date": st.get("fill_date"), "entry_price": e,
        "initial_stop": s0, "current_stop": st.get("stop_now") or s0, "current_t1": st.get("t1"), "current_t2": st.get("t2"), "initial_t1": st.get("t1"), "initial_t2": st.get("t2"),
        "r_unit": _r(R), "rung": None, "t1_hit": bool(st.get("t1_hit")), "t2_hit": bool(st.get("t2_hit")), "sessions": held, "time_stop_sessions": h,
        "last_bar_date": st.get("as_of"), "last_close": None, "r_now": None, "mfe_r": None, "mae_r": None,
        "exit_date": st.get("exit_date"), "exit_price": st.get("exit_price"), "exit_reason": EXIT.get(st.get("exit_reason") or "") if closed else None,
        "closed_r": st.get("realized_r"), "events": [], "trail_history": None, "quantity": None, "risk_rupees": None, "pnl_rupees": None,
        "time_stop": {"sessions": held, "limit": h, "remaining": (h - held) if h else None, "rule_met_to_stay": None, "text": None},
        "risk_pct": _r(100 * R / e) if (R and e) else None, "rr_to_t1": _r((st["t1"] - e) / R) if (R and st.get("t1")) else None,
        "rr_to_t2": _r((st["t2"] - e) / R) if (R and st.get("t2")) else None,
        "target_status": {"t1_hit": bool(st.get("t1_hit")), "t2_hit": bool(st.get("t2_hit")), "extended": None, "text": None},
        "close_reason": (st.get("exit_reason") or "").replace("_", " ") or None, "close_text": None, "as_of": st.get("as_of"),
        "setup_source": "setup v2 (display only: place orders yourself)", "setup": row,
    }

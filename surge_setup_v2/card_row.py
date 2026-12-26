"""
Card rows (owner, 23 Dec 2026 18:42 IST: "UI and cards on surge should have same format and all the details as it is for SWING desk"): every v2 candidate and trade is also
emitted in the Swing Desk's own row shapes (SurgeRow for a setup card, SurgeTrade for a trade card), so the UI renders it with the Swing Desk's card components unchanged.
Fields v2 has no counterpart for (the 14-layer breakdown, conviction coverage, exhaustion) are left empty, never invented. Pure: numpy only.
"""
from __future__ import annotations

from .definitions import SPEC, fin

LABEL = {"BOS_RETEST": "BOS retest", "ORDER_BLOCK": "Order block", "LIQUIDITY_SWEEP": "Liquidity sweep", "FVG_FILL": "FVG fill", "PULLBACK": "Pullback in a strong trend",
         "BO_PULLBACK": "Breakout pullback", "WYCKOFF_ACC": "Wyckoff accumulation", "SW_BASE_BREAKOUT": "Swing base breakout", "BO_FVG": "Breakout + FVG pullback"}
WATCH_NOTE = ("Watch only: this setup is off the trade desk (owner, 26 Dec 2026) - it lost money in every replay (R-182 / R-187 / R-190); shown for reference, "
              "never traded")
STOP_BASIS = {"BOS_RETEST": "retest bar low - 0.5 ATR", "ORDER_BLOCK": "order block low - 0.5 ATR", "LIQUIDITY_SWEEP": "sweep low - 0.5 ATR", "FVG_FILL": "gap bottom (bar 1 high) - 0.5 ATR",
              "PULLBACK": "pullback bar low - 0.5 ATR", "BO_PULLBACK": "breakout pivot - 0.5 ATR", "WYCKOFF_ACC": "spring low - 1.0 ATR",
              "SW_BASE_BREAKOUT": "base contraction low - 1.25 ATR", "BO_FVG": "the lower of the gap bottom and the pivot - 0.5 ATR"}
THESIS = {"BOS_RETEST": "A confirmed 5-5 swing high broke on volume and the retest held above it.", "ORDER_BLOCK": "Price returned into the last down bar before a displacement impulse and reacted.",
          "LIQUIDITY_SWEEP": "A confirmed swing low was swept and reclaimed within three bars.", "FVG_FILL": "A strong-bar fair-value gap was filled halfway and a continuation bar closed strong.",
          "PULLBACK": "After a strong advance, price pulled back to the 20 EMA on drying volume with an RSI reset and a reversal candle.",
          "BO_PULLBACK": "A tight base broke out on volume; the pivot retest held on low volume.", "WYCKOFF_ACC": "Selling climax, automatic rally, spring and reclaim, sign of strength, then a low-volume last point of support.",
          "SW_BASE_BREAKOUT": "A Swing Desk candidate with a base built from real swing points; buy-stop at the base pivot.",
          "BO_FVG": "A tight base broke out on volume, the breakout leg left a fair-value gap, price filled half the gap and held, and a continuation bar closed strong."}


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
    row = {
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
    from . import unified as _U
    if _U.on():
        return unified(row, c, b, t, info)
    return row


STRUCTURE = {
    "SW_BASE_BREAKOUT": "Base breakout (Swing Desk structure): a consolidation framed by a confirmed swing high (the pivot), at least 10 sessions long and at most 35 % deep; buy-stop just above the pivot; stop under the base's last contraction low with the validated buffer; target the base's measured move or the next real resistance.",
    "BOS_RETEST": "Break of structure and retest: a confirmed swing high broke on volume, price came back to it and held above; a 15-minute close above the buy-stop confirms the entry.",
    "ORDER_BLOCK": "Order block: the last down bar before a displacement impulse that broke the prior swing high; price returns into that bar's range and reacts; 15-minute confirmation.",
    "LIQUIDITY_SWEEP": "Liquidity sweep: price dips under a confirmed swing low (taking the stops there) and reclaims it within three bars; 15-minute confirmation.",
    "FVG_FILL": "Fair-value gap fill: a strong bar left a gap between bar 1's high and bar 3's low; price fills at least half of it and a continuation bar closes strong; 15-minute confirmation.",
    "PULLBACK": "Pullback in a strong trend: after an advance, price pulls back to the 20-day EMA on drying volume and turns up with a reversal candle.",
    "BO_PULLBACK": "Breakout pullback: a tight base broke out on volume and the pivot retest held on low volume.",
    "BO_FVG": "Breakout + FVG pullback: a tight base broke out on volume and the breakout leg left a fair-value gap (bar 1's high below bar 3's low); price fills at least half of the gap without closing below the lower of the gap bottom and the pivot - 0.5 ATR, and a continuation bar closes strong; buy-stop above it, 15-minute confirmation.",
    "WYCKOFF_ACC": "Wyckoff accumulation: selling climax, automatic rally, a spring under the range and its reclaim, a sign of strength, then a low-volume last point of support.",
}


def unified(row: dict, c: dict, b, t: int, info: dict) -> dict:
    """R-163 (SURGE_UNIFIED=on): the card carries the decision tree, structural levels only, the real exit rule, conviction and the Swing Desk's layer scores."""
    from . import exits as X, unified as U
    dec = c.get("decision") or {}
    h = int(c.get("horizon") or SPEC[c["setup"]]["h"])
    pj = c.get("proj") if c.get("stage") == "FORMING" and isinstance(c.get("proj"), dict) else None
    open_air = bool((pj or c).get("open_air"))
    t1_proj = bool((pj or c).get("t1_projection"))                                         # R-165: open air with a reference projection as T1
    co = dec.get("core") or {}
    conv = c.get("conviction")
    tier_ = None if conv is None else ("A" if conv >= 70 else "B" if conv >= 55 else "C")
    reasons = [r.replace("_", " ") for r in (c.get("reasons") or [])]
    thesis = row["key_thesis"]
    if c.get("family") == "swing":
        bs = c.get("base") or {}
        thesis = (f"{LABEL['SW_BASE_BREAKOUT']}: {c.get('swing_thesis') or 'Swing Desk candidate'}. Base {bs.get('length')} sessions, {100 * (bs.get('depth') or 0):.0f} % deep, "
                  f"pivot {bs.get('pivot', 0):.2f}{', tightening' if bs.get('tightening') else ''}" + (f", volume dry-up {bs.get('dry_up'):.2f}x" if bs.get('dry_up') is not None else "") + ".")
    if str(c.get("variant") or "").startswith("zone") and c.get("zone_name"):                                 # R-165: the support-zone pullback says which support and which candle
        thesis = (f"{LABEL['PULLBACK']} (support zone): price came within 0.5 ATR of the {c['zone_name']} ({c.get('zone_support'):.2f})"
                  + (f" with a {str(c['reversal']).replace('_', ' ')}" if c.get("reversal") else ", waiting for a reversal candle")
                  + (f"; supports in the zone: {', '.join((c.get('checks') or {}).get('supports') or [])}" if (c.get("checks") or {}).get("supports") else "") + ".")
    warn = dec.get("warnings") or []
    tilt_txt = "; ".join(dec.get("tilts") or [])
    t1b = (pj or c).get("t1_rule") or c.get("t1_name")
    # The Swing Desk's state for this row (owner 24 Dec 00:03 IST: signals only under the Swing sub-categories)
    close = float(b.c[t])
    ent = (pj or {}).get("entry") if pj is not None else c.get("entry")
    near_trigger = bool(ent and close > 0 and abs(ent / close - 1.0) <= 0.05)
    # R-165 fix: a FORMING setup row has no setup bar yet, so its setup-quality and volume checks cannot pass (they are judged on that bar) and its core
    # could never reach 3 of 4 - no setup row could ever be on the Core Watchlist (23 Dec scan: 0 of 116). For those rows the core is the two checks that
    # exist before the bar: trend AND relative strength. Swing-family rows have their base and volume already and keep 3 of 4.
    _it = co.get("items") or {}
    core_ready = bool(co.get("ok") or (c.get("stage") == "FORMING" and c.get("family") != "swing" and _it.get("trend") and _it.get("relative_strength")))
    if c.get("stage") == "REJECTED":
        desk = "skipped"
    elif c.get("stage") == "ARMED":
        desk = "armed"
    elif c.get("late"):
        desk = "late"
    elif core_ready and not c.get("weak") and near_trigger:
        desk = "watchlist"
    else:
        desk = "watch_only"
    # R-168 (owner, 24 Dec 03:16-03:29 IST, SYRMA in both Ready and Core Watchlist): a forming / late row goes to Core Watchlist or Ready only when its probable
    # levels pass the same risk and R:R rules an armed row must pass (23 Dec: 52 of 57 Core Watchlist rows and 4 of 4 Late rows already failed them). Otherwise
    # 0R watch-only with the reason. When the level that failed it is the 52-week high and the trend is up, the card says "Breakout watch" with that high:
    # the pullback has too little room, the trade is the break of the high (open air after it, R-165).
    desk_note, breakout_level = None, None
    lv_fail = pj.get("note") if pj is not None else None
    if desk in ("watchlist", "late") and lv_fail in ("risk_over_limit_structure_too_far", "rr_below_min_structural", "bad_levels"):
        desk = "watch_only"
        _rr = pj.get("rr")
        if lv_fail == "rr_below_min_structural" and "52-week high" in str(pj.get("t1_rule") or "") and (co.get("items") or {}).get("trend") and fin(pj.get("t1")):
            breakout_level = round(float(pj["t1"]), 2)
            desk_note = (f"Breakout watch: wait for a close above the 52-week high {breakout_level:.2f}"
                         + (f" (the pullback has only {_rr:.1f}R to it)" if fin(_rr) else ""))
        elif lv_fail == "rr_below_min_structural":
            desk_note = f"0R: R:R below the minimum to the first resistance{f' ({_rr:.1f}R)' if fin(_rr) else ''}" + (f", {pj.get('t1_rule')}" if pj.get("t1_rule") else "")
        elif lv_fail == "risk_over_limit_structure_too_far":
            desk_note = f"0R: stop too far, risk {pj.get('risk_pct'):.1f} % over the limit (structure too far)" if fin(pj.get("risk_pct")) else "0R: stop too far (structure too far)"
        else:
            desk_note = "0R: levels could not be set"
    if c.get("watch_setup") and desk != "skipped":                                     # R-191: the setup runs in watch_only mode (owner, 26 Dec 2026)
        desk = "watch_only"
        desk_note = WATCH_NOTE
    sinfo = STRUCTURE.get(c["setup"], "")
    if str(c.get("variant") or "").startswith("zone"):
        sinfo = ("Pullback in a strong trend, support-zone version: after an advance, price pulls back into a support zone (20 EMA, 50-day average, 38.2-61.8 % "
                 "retracement, weekly or monthly Fib pivot P / S1 / S2, or the old breakout level), comes within 0.5 ATR of it, holds, and prints a reversal candle; "
                 "the buy-stop above that candle's high is the confirmation.")
    lb = {f"Structure: {LABEL.get(c['setup'], c['setup'])}": {"score": None, "note": sinfo + (f" This stock: {thesis}" if thesis else ""), "missing": []},
          "Decision tree": {"score": conv, "note": ("Tier 0 passed" if not dec.get("tier0_fails") else "Tier 0 failed: " + ", ".join(x.replace("t0_", "").replace("_", " ") for x in dec["tier0_fails"]))
                            + (f"; core {co.get('passed')} of 4 (" + ", ".join(f"{'✓' if v else '✗'} {k.replace('_', ' ')}" for k, v in (co.get('items') or {}).items()) + ")" if co else "")
                            + (f"; tilts: {tilt_txt}" if tilt_txt else "") + ("; WEAK: bottom third of today's rows" if c.get("weak") else "") + (f"; {'; '.join(warn)}" if warn else ""), "missing": []},
          "Levels": {"score": None, "note": f"stop: {c.get('stop_basis') or STOP_BASIS.get(c['setup'])}; T1: {'open air, trail only' if open_air and not t1_proj else t1b}" + (f"; T2: {(pj or c).get('t2_rule')}" if (pj or c).get('t2_rule') else "")
                     + ("; probable levels: the setup bar has not formed yet" if pj is not None else "") + (f"; {desk_note}" if desk_note else ""), "missing": []},
          "Exit": {"score": None, "note": X.plan_text(h), "missing": []}}
    lb.update({k: {"score": v, "note": "Swing Desk layer score" if c.get("family") == "swing" or (info.get("layer_scores") or {}).get(k) is not None else "proxy", "missing": []}
               for k, v in (dec.get("composite_inputs") or {}).items()})
    # R-182 (owner, 25 Dec 00:11-00:23 IST: "do not see any mention of other set ups besides pullback and breakout"; "pull back to 20 EMA and the support level/range
    # will be better"): every row names its setup for the card front, carries the 20 EMA, and a zone pullback carries the supports it touched (name, level) and their range.
    zl = [x for x in (c.get("support_levels") or []) if isinstance(x, (list, tuple)) and len(x) == 2 and fin(x[1])]
    if not zl and str(c.get("variant") or "").startswith("zone") and c.get("zone_name") and fin(c.get("zone_support")):
        zl = [[c["zone_name"], round(float(c["zone_support"]), 2)]]
    _atr = float(b.atr14[t]) if fin(b.atr14[t]) else None
    zr = ([round(min(v for _n, v in zl) - 0.5 * _atr, 2), round(max(v for _n, v in zl) + 0.5 * _atr, 2)] if zl and _atr else None)
    row.update({
        "setup_id": c["setup"], "setup_label": "Pullback" if c["setup"] == "PULLBACK" else LABEL.get(c["setup"], c["setup"]),
        "ema20": _r(b.ema20[t]) if hasattr(b, "ema20") else None, **({"support_levels": [[str(n), float(v)] for n, v in zl], "support_range": zr} if zl else {}), **({"reversal": str(c["reversal"])} if c.get("reversal") else {}),
        "desk_state": desk, **({"desk_note": desk_note} if desk_note else {}), **({"breakout_watch": breakout_level} if breakout_level is not None else {}), "setup_state": {"armed": "armed", "late": "late", "watchlist": "watchlist", "watch_only": "watchlist", "skipped": "rejected"}[desk],
        "horizon": "near" if h <= 40 else "medium" if h <= 130 else "long", "time_stop_sessions": h,
        "trigger_label": "Buy-stop" if c.get("stage") == "ARMED" else ("Probable buy-stop" if pj is not None else None),
        "levels_projected": pj is not None, "levels_method": "probable (setup bar not formed yet)" if pj is not None else "structural",
        "score": conv, "tier": tier_, "actionable_tier": tier_, "size_note": None, "coverage_pct": None,
        "stop_basis": c.get("stop_basis") or STOP_BASIS.get(c["setup"]),
        "t1_basis": "open air: no structural level above, trail only" if open_air and not t1_proj else t1b, "t2_basis": (pj or c).get("t2_rule"),
        "trail_plan": X.plan_text(h),
        "key_thesis": thesis + (f" Conviction {conv:.0f} (composite {dec.get('composite')}; tilts: {tilt_txt})." if conv is not None else "") + (" WEAK: bottom third of today's rows." if c.get("weak") else ""),
        "arming_criteria_detail": co.get("items") or {}, "arming_criteria_met": co.get("passed"), "arming_criteria_total": 4 if co else None,
        "exhaustion_reasons": warn, "exhaustion_excluded_reason": ", ".join(reasons) if c.get("stage") == "REJECTED" else None,
        "exclusion_kind": "surge_tier_0" if any(r.startswith("t0_") for r in (c.get("reasons") or [])) else ("surge_core" if c.get("stage") == "REJECTED" else None),
        "layer_breakdown": lb, "size_multiple": 0 if desk == "watch_only" else None,
        "surge_unified": {"family": c.get("family"), "tier0_fails": dec.get("tier0_fails"), "core": co, "tilts": dec.get("tilts"), "tilt_points": dec.get("tilt_points"),
                          "composite": dec.get("composite"), "conviction": conv, "weak": bool(c.get("weak")), "warnings": warn, "open_air": open_air, "probable": pj is not None, **({"t1_projection": True} if t1_proj else {}),
                          "sue_decile": info.get("sue_decile"), "late": bool(c.get("late")), **({"breakout_watch": breakout_level} if breakout_level is not None else {}), "swing_tier": c.get("swing_tier"), "swing_horizon": c.get("swing_horizon"), "desk_state": desk},
    })
    if warn and c.get("stage") != "REJECTED":
        row["trigger_condition"] = (row.get("trigger_condition") or "") + " | " + "; ".join(warn)
    if desk_note:
        row["trigger_condition"] = desk_note + (" | " + row["trigger_condition"] if row.get("trigger_condition") else "")
    if pj is not None and row.get("trigger_condition"):
        row["trigger_condition"] = row["trigger_condition"].replace("Projected levels:", "Probable levels:")
    return row


EXIT = {"stop": "stopped", "breakeven_stop": "stopped", "trail": "stopped", "time_stop": "time_stop", "stop_gap": "stopped", "trail_gap": "stopped", "stop_fill_day_close": "stopped"}


def surge_trade(st: dict, row: dict | None) -> dict:
    """A SurgeTrade-shaped dict for one FIRED / CLOSED v2 state row; `row` is the stored SurgeRow of the setup."""
    e, s0 = st.get("fill_price") or st.get("entry"), st.get("stop0")
    R = (e - s0) if (e is not None and s0 is not None) else None
    h = st.get("horizon")
    held = st.get("sessions_held") or 0
    closed = st.get("state") == "CLOSED"
    return {
        "id": f"v2:{st['symbol']}:{st['setup']}:{st.get('setup_date')}", "origin": "auto", "badge": "algorithmic", "symbol": st["symbol"],
        "setup_id": st["setup"], "setup_label": "Pullback" if st["setup"] == "PULLBACK" else LABEL.get(st["setup"], st["setup"]),                 # R-182
        "horizon": (row or {}).get("horizon"), "state": "CLOSED" if closed else "ACTIVE", "entry_date": st.get("fill_date"), "entry_price": e,
        "initial_stop": s0, "current_stop": st.get("stop_now") or s0, "current_t1": st.get("t1"), "current_t2": st.get("t2"), "initial_t1": st.get("t1"), "initial_t2": st.get("t2"),
        "r_unit": _r(R), "rung": st.get("rung"), "t1_hit": bool(st.get("t1_hit")), "t2_hit": bool(st.get("t2_hit")), "sessions": held, "time_stop_sessions": h,
        "last_bar_date": st.get("as_of"), "last_close": None, "r_now": None, "mfe_r": st.get("max_r"), "mae_r": None,
        "exit_date": st.get("exit_date"), "exit_price": st.get("exit_price"), "exit_reason": EXIT.get(st.get("exit_reason") or "") if closed else None,
        "closed_r": st.get("net_r") if st.get("net_r") is not None else st.get("realized_r"), "closed_r_gross": st.get("realized_r"), "closed_r_net": st.get("net_r"),
        "events": [], "trail_history": None, "quantity": None, "risk_rupees": None, "pnl_rupees": None,
        "time_stop": {"sessions": held, "limit": h, "remaining": (h - held) if h else None, "rule_met_to_stay": None, "text": None},
        "risk_pct": _r(100 * R / e) if (R and e) else None, "rr_to_t1": _r((st["t1"] - e) / R) if (R and st.get("t1")) else None,
        "rr_to_t2": _r((st["t2"] - e) / R) if (R and st.get("t2")) else None,
        "target_status": {"t1_hit": bool(st.get("t1_hit")), "t2_hit": bool(st.get("t2_hit")), "extended": None, "text": None},
        "close_reason": (st.get("exit_reason") or "").replace("_", " ") or None, "close_text": None, "as_of": st.get("as_of"),
        "setup_source": "setup v2 (display only: place orders yourself)", "setup": row,
    }

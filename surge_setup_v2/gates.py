"""Gate / promoter matrix (owner's file of 23 Dec 2026, Section E), the universal red-flag and event gates, the R:R extension rule and the size formula. Pure."""
from __future__ import annotations
from .definitions import SPEC, MAX_RISK_FRAC, CHASE_MAX, extension

CONTINUATION = ("BOS_RETEST", "ORDER_BLOCK", "FVG_FILL", "PULLBACK", "BO_PULLBACK", "BO_FVG")
G, PR = "GATE", "PROMOTER"


def role(setup: str, factor: str) -> str:
    """GATE or PROMOTER for one factor of one setup, exactly as the matrix reads."""
    if factor in ("stage4", "rsi", "candle", "close_quality", "volume", "trigger", "hold"):
        return G
    if factor in ("sector", "fib", "rs", "ma_slopes", "chart_pattern", "no_overhead"):
        return PR
    if factor == "regime":
        return PR if setup == "LIQUIDITY_SWEEP" else G
    if factor == "structure":                                                          # Stage 2 required; LIQUIDITY_SWEEP promoter; WYCKOFF Stage 1 or 2 (gate)
        return PR if setup == "LIQUIDITY_SWEEP" else G
    if factor == "mtf":
        if setup in ("ORDER_BLOCK", "PULLBACK", "BO_PULLBACK", "WYCKOFF_ACC"):
            return G
        return PR                                                                      # BOS_RETEST, FVG_FILL, LIQUIDITY_SWEEP
    if factor == "fundamentals":
        return G if setup == "WYCKOFF_ACC" else PR
    raise KeyError(factor)


FACTORS = ("regime", "structure", "stage4", "mtf", "rsi", "candle", "close_quality", "volume", "trigger", "hold", "sector", "fib", "rs", "ma_slopes", "chart_pattern", "fundamentals", "no_overhead")


def factor_values(cand: dict, info: dict) -> dict:
    """True / False / None (no data) per factor for one ARMED candidate. `info` is the orchestrator's per-symbol context."""
    setup, ch, st = cand["setup"], cand["checks"], info.get("stage")
    structure = (st in (1, 2)) if setup == "WYCKOFF_ACC" else (st == 2)
    return {
        "regime": info.get("regime"), "structure": None if st is None else structure, "stage4": None if st is None else st != 4, "mtf": info.get("weekly_up"),
        "rsi": None if info.get("rsi") is None else 50.0 <= info["rsi"] <= 75.0,
        "candle": ch.get("candle"), "close_quality": ch.get("close_quality"), "volume": ch.get("volume"), "trigger": ch.get("trigger"), "hold": ch.get("hold"),
        "sector": info.get("sector_strong"), "fib": cand.get("fib") is not None, "rs": None if info.get("rs_pct") is None else info["rs_pct"] >= 70.0,
        "ma_slopes": info.get("ma_slopes"), "chart_pattern": info.get("chart_pattern"), "fundamentals": info.get("fund_quality"), "no_overhead": cand.get("no_overhead"),
    }


def red_flags(info: dict) -> list[str]:
    """Universal red-flag gate: a flag rejects only when its data exist and confirm it."""
    out = []
    f = info.get("red_flags") or {}
    for k in ("earnings_decline_and_leverage", "pledge_over_10", "promoter_cut_over_2", "weak_roce_leverage", "corporate_action_30d", "asm_gsm"):
        if f.get(k) is True:
            out.append(f"red_flag_{k}")
    return out


def classify(cand: dict, info: dict) -> dict:
    """Gates (any False or missing gate input rejects) and promoters (each True adds 0.05 to the soft score). Returns reasons, promoters, soft_score, values."""
    setup = cand["setup"]
    vals = factor_values(cand, info)
    reasons, promo = [], {}
    for fct in FACTORS:
        v = vals[fct]
        if role(setup, fct) == G:
            if v is not True:
                if fct == "structure" and info.get("stage") == 1 and setup != "WYCKOFF_ACC":
                    reasons.append("structure_stage_1_not_allowed")
                elif fct == "stage4" and v is False:
                    reasons.append("structure_stage_4")
                else:
                    reasons.append(f"{fct}_failed" if v is False else f"{fct}_no_data")
        else:
            promo[fct] = bool(v)
    reasons += red_flags(info)
    if info.get("event_block"):
        reasons.append(info["event_block"])
    n = sum(promo.values())
    return {"reasons": reasons, "promoters": promo, "promoters_passed": n, "soft_score": round(min(1.25, 0.75 + 0.05 * n), 4), "values": vals}


def levels(setup: str, entry: float, stop: float, t1_struct: float | None, resist: list[float], leg: tuple) -> dict:
    """R:R rule: structural T1 if it meets the minimum; else the next resistance above it (never past one); with no resistance above, entry + 1.5R."""
    R = entry - stop
    if not R > 0:
        return {"reject": "bad_levels"}
    if R / entry > MAX_RISK_FRAC:
        return {"reject": "risk_too_wide"}
    m = SPEC[setup]["min_rr"]
    t1 = t1_struct if (t1_struct is not None and t1_struct > entry) else None
    if t1 is not None and (t1 - entry) / R >= m:
        name = "structural"
    else:
        above = [r for r in sorted(resist) if r > (t1 if t1 is not None else entry)]
        if above:
            nxt = above[0]
            if (nxt - entry) / R >= m:
                t1, name = nxt, "next resistance"
            else:
                return {"reject": "rr_below_min", "rr": round((nxt - entry) / R, 3)}
        else:
            t1, name = entry + 1.5 * R, "1.5R floor (no resistance above)"
    rr = (t1 - entry) / R
    L, H = leg
    t2 = None
    if setup == "WYCKOFF_ACC" and L is not None and H is not None and H > L:
        mm = H + (H - L)
        t2 = mm if mm > t1 else (entry + 2 * R if entry + 2 * R > t1 else None)
    else:
        ext = extension(L, H, 1.272) if (L is not None and H is not None and H > L) else None
        t2 = ext if (ext is not None and ext > t1) else (entry + 2 * R if entry + 2 * R > t1 else None)
    return {"t1": round(t1, 4), "t1_rule": name, "rr": round(rr, 3), "t2": None if t2 is None else round(t2, 4), "risk_pct": round(100 * R / entry, 3)}


def chase_ok(entry: float, close: float) -> bool:
    return entry <= close * CHASE_MAX


def size(setup: str, soft_score: float) -> float:
    return round(SPEC[setup]["base"] * soft_score, 4)

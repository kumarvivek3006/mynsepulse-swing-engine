"""
surge_p0_size.py — D2 SHADOW: sizing v2 (owner's determination D2 v2, accepted 11 Dec 2026 21:57 IST; code authorised the same minute, local branch, no push).

SHADOW ONLY. Computes, beside every live-surfaced row and every D1-converted shadow row, the position size the v2 formula would give, and WRITES LOG LINES ONLY. No live consumer reads it; the live
`size_multiple`, `range_size_multiplier` and `regime_size_mult` are unchanged and logged beside it.

    size_v2 = min(1.0R, max(0.25R, 1.0R x Quality_conf x Sector_mult x Regime_mult x Integrity_conf x Portfolio_mult))

  Quality_conf   fundamentals / quality only. Start 1.0, halve once for thin history (fewer than 8 published quarters) and once for each failed check (promoter drop, pledge above 25%, negative 3-year
                 cash flow on long, the decline penalty); floor 0.25; no quarterly results at all = 0.25. (1.0 / 0.5 / 0.25. Thin history with one failed check = 0.25, my reading of the D2 buckets.)
  Sector_mult    0.5 + 0.5 x the sector's 3-month RS rank score / 100 (continuous 0.5-1.0); a stock whose universe RS percentile is above 80 takes 1.0 (full override, owner's decision 2).
  Regime_mult    linear ramp of the 0-100 regime score, 0.5 at 25 or below, 1.0 at 75 or above (primary); the same ramp to 60 is logged as a sensitivity variant (owner's decision 3).
  Integrity_conf price, corporate-action and delivery data only (1.0 / 0.5 / 0.25 for 0 / 1 / 2+ flags). Fundamentals thinness never touches it.
  Portfolio_mult 1.0 until D3 (logged `not_wired (D3)`).

Four sizes are logged for every row: `size_v2` (primary), `size_v2_range` (primary x the live range multiplier, floor applied once; owner's decision 1: log both, do not pick), `size_v2_r60` (regime ramp
25 / 60) and `size_v2_q1` (Quality_conf forced to 1.0: does quality do any sizing work or is it a uniform halving; owner's decision 4). `live_equiv` = size_multiple x range_size_multiplier x
regime_size_mult is MY construction of a comparator (the live engine never multiplies its three numbers); rows live sizes at 0.0 (Tier C, exhaustion-excluded) are not comparable and say so.

    SURGE|SIZE|{json}           one line per row per horizon per day (every factor and its reason, the raw product, floor_binding, the four sizes, the live comparators)
    SURGE|P0|SIZESUMMARY|{json} per horizon: the distribution of each factor and of the final sizes, how often the floor binds, constant factors named

SURGE_P0_SIZINGV2  shadow (default) | off. `off` runs no sizing code. In both modes the live report JSON is byte-identical to 79e24f4. A failure is logged (`SURGE|P0|ERROR`) and never reaches the live report.
No state, table or migration; rollback = the switch to off. Factor definitions, anchors and bucket thresholds are env values with these defaults; none is backtested.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter

import numpy as np

import surge_core as S

log = logging.getLogger("surge.p0.size")
MODE = os.environ.get("SURGE_P0_SIZINGV2", "shadow").strip().lower()
if MODE not in ("off", "shadow"):
    log.error("SURGE_P0_SIZINGV2=%r is not off|shadow; using off", MODE)
    MODE = "off"

QUARTERS_FULL = int(os.environ.get("SURGE_P0_QUARTERS", "8"))
FLOOR_R = float(os.environ.get("SURGE_P0_FLOOR_R", "0.25"))
CAP_R = 1.0
REGIME_LO = float(os.environ.get("SURGE_P0_REGIME_LO", "25"))
REGIME_HI = float(os.environ.get("SURGE_P0_REGIME_HI", "75"))
REGIME_HI_ALT = float(os.environ.get("SURGE_P0_REGIME_HI_ALT", "60"))
RS_OVERRIDE = float(os.environ.get("SURGE_P0_RS_OVERRIDE", "80"))
NEUTRAL = 0.75                                                                      # an unknown sector / regime input sizes at the middle of the 0.5-1.0 range, and is flagged
JUMP_PCT = float(os.environ.get("SURGE_P0_JUMP_PCT", "35"))                         # a one-day close move beyond this in the last 20 bars = a suspected unadjusted jump (no raw close to confirm)
FLAG_WINDOW = 20
LOG_PREFIX = S.LOG_PREFIX
SIZE_KEYS = ("size_v2", "size_v2_range", "size_v2_r60", "size_v2_q1")


def enabled() -> bool:
    return MODE == "shadow"


# ---------------------------------------------------------------------------------------------- pure factor functions (unit tested)
def ramp(x, lo: float, hi: float):
    """0.5 at or below lo, 1.0 at or above hi, linear between; None when x is unknown."""
    if x is None or not np.isfinite(x):
        return None
    return float(0.5 + 0.5 * min(1.0, max(0.0, (x - lo) / (hi - lo))))


def quality_conf(quarters: int | None, failed: int, no_results: bool = False) -> tuple[float, dict]:
    """Quality_conf and its separate reasons. `quarters` = published quarters as of the day; `failed` = failed quality checks (soft ones) plus the decline penalty."""
    if no_results or quarters is None or quarters <= 0:
        return 0.25, {"thin": None, "failed": failed, "no_quarterly_results": True}
    thin = quarters < QUARTERS_FULL
    return float(max(0.25, 0.5 ** (failed + (1 if thin else 0)))), {"thin": bool(thin), "quarters": int(quarters), "failed": int(failed), "no_quarterly_results": False}


def sector_mult(rank_score, rs_universe) -> tuple[float, dict]:
    ov = rs_universe is not None and np.isfinite(rs_universe) and rs_universe > RS_OVERRIDE
    if ov:
        return 1.0, {"rank_score": rank_score, "rs_universe": float(rs_universe), "rs_override": True}
    if rank_score is None or not np.isfinite(rank_score):
        return NEUTRAL, {"rank_score": None, "rs_universe": None if rs_universe is None else float(rs_universe), "rs_override": False, "flag": "sector_unknown"}
    return float(0.5 + 0.5 * rank_score / 100.0), {"rank_score": float(rank_score), "rs_universe": None if rs_universe is None else float(rs_universe), "rs_override": False}


def regime_mult(raw, scored: bool, hi: float = REGIME_HI) -> tuple[float, dict]:
    """Regime_mult on the 0-100 regime score. `scored` False = the regime layer's coverage was below its minimum (it returns no score): neutral, flagged."""
    r = ramp(raw, REGIME_LO, hi) if scored else None
    if r is None:
        return NEUTRAL, {"raw": None if raw is None else float(raw), "flag": "regime_unscored"}
    return r, {"raw": float(raw)}


def integrity_flags(b, j: int, deliv) -> list[str]:
    """Price / corporate-action / delivery flags on the last FLAG_WINDOW bars (the as-of bar itself is a D1 hard zero, not a flag here)."""
    flags = []
    if deliv is None or not np.isfinite(deliv[j]):
        flags.append("delivery_missing")
    lo = max(1, j - FLAG_WINDOW)
    if np.any(~(b.v[lo:j] > 0)):
        flags.append("zero_volume_last_20")
    stale = any(np.all(b.c[k - 3:k + 1] == b.c[k]) for k in range(max(3, j - FLAG_WINDOW), j))
    if stale:
        flags.append("stale_close_last_20")
    c = b.c[lo - 1:j]
    if len(c) > 1 and np.all(np.isfinite(c)) and np.all(c[:-1] > 0) and np.any(np.abs(c[1:] / c[:-1] - 1.0) * 100.0 > JUMP_PCT):
        flags.append("suspected_unadjusted_jump")
    return flags


def integrity_conf(flags: list[str]) -> float:
    return 1.0 if not flags else 0.5 if len(flags) == 1 else 0.25


def combine(q: float, sec: float, reg: float, integ: float, port: float = 1.0, range_mult: float | None = None) -> dict:
    """The raw product, the clamped size and whether the floor raised it."""
    raw = q * sec * reg * integ * port * (1.0 if range_mult is None else range_mult)
    size = min(CAP_R, max(FLOOR_R, raw))
    return {"raw": round(raw, 4), "size": round(size, 4), "floor_binding": bool(raw < FLOOR_R)}


# ---------------------------------------------------------------------------------------------- the shadow pass
def shadow_horizon(ctx, hn: str, i: int, as_of, cand: dict, rows: list, removed: list, d1_recs: list) -> list[dict]:
    """Size every live row (kept and exhaustion-removed) and every D1-converted row. Returns the records (for tests); never raises, never touches a live object."""
    if not enabled():
        return []
    try:
        return _shadow_horizon(ctx, hn, i, as_of, cand, rows, removed, d1_recs)
    except Exception:                                                              # noqa: BLE001
        log.exception("%sP0|ERROR sizing shadow failed for %s; the live report is unaffected", LOG_PREFIX, hn)
        return []


def _inputs(ctx, res, b, j, sym, i, day, quality_fails: int):
    """The five factors' raw inputs for one symbol."""
    fa = ctx.fund.get(sym)
    n_q = len(fa.upto(day)) if fa is not None else 0
    dec = bool((res["fundamental"].detail or {}).get("declining_penalty")) if "fundamental" in res else False
    q, qr = quality_conf(n_q, quality_fails + (1 if dec else 0), no_results=(fa is None or n_q == 0))
    qr["decline_penalty"] = dec
    sd = (res["sector"].detail or {}) if "sector" in res else {}
    rs = ((res["rs"].detail or {}).get("parts") or {}).get("universe") if "rs" in res else None
    sec, sr = sector_mult(sd.get("rank_score"), rs)
    rg = res["regime"]
    raw, scored = (rg.detail or {}).get("raw"), rg.score is not None
    reg, rr = regime_mult(raw, scored)
    reg60, _ = regime_mult(raw, scored, REGIME_HI_ALT)
    fl = integrity_flags(b, j, ctx.deliv(sym))
    return {"q": q, "q_reason": qr, "sec": sec, "sec_reason": sr, "reg": reg, "reg_reason": rr, "reg60": reg60, "integ": integrity_conf(fl), "integ_flags": fl,
            "regime_step_live": (rg.detail or {}).get("state")}


def _size_row(ctx, hn, i, day, d, s, res, b, j, live: dict, range_mult, quality_fails: int, extra: dict) -> dict:
    f = _inputs(ctx, res, b, j, s, i, day, quality_fails)
    prim = combine(f["q"], f["sec"], f["reg"], f["integ"])
    rng = combine(f["q"], f["sec"], f["reg"], f["integ"], range_mult=range_mult if range_mult is not None else 1.0)
    r60 = combine(f["q"], f["sec"], f["reg60"], f["integ"])
    q1 = combine(1.0, f["sec"], f["reg"], f["integ"])
    lv = None
    if live.get("size_multiple") not in (None, 0.0) and live.get("range_size_multiplier") not in (None, 0.0) and live.get("regime_size_mult") is not None:
        lv = round(live["size_multiple"] * live["range_size_multiplier"] * live["regime_size_mult"], 4)
    rec = {"d": d, "h": hn, "s": s, **extra, "quality_conf": f["q"], "quality_reason": f["q_reason"], "sector_mult": round(f["sec"], 4), "sector_reason": f["sec_reason"],
           "regime_mult": round(f["reg"], 4), "regime_mult_r60": round(f["reg60"], 4), "regime_reason": f["reg_reason"], "regime_step_live": f["regime_step_live"],
           "integrity_conf": f["integ"], "integrity_flags": f["integ_flags"], "corp_action": "corp_action_unverified", "portfolio_mult": 1.0, "portfolio_note": "not_wired (D3)",
           "range_mult": range_mult, "raw": prim["raw"], "floor_binding": prim["floor_binding"],
           "size_v2": prim["size"], "size_v2_range": rng["size"], "size_v2_r60": r60["size"], "size_v2_q1": q1["size"],
           "floor_binding_variants": {"range": rng["floor_binding"], "r60": r60["floor_binding"], "q1": q1["floor_binding"]},
           "live": {"size_multiple": live.get("size_multiple"), "range_size_multiplier": live.get("range_size_multiplier"), "regime_size_mult": live.get("regime_size_mult")},
           "live_equiv": lv, "live_equiv_note": None if lv is not None else "not comparable: live size 0.0 (Tier C or exhaustion-excluded) or not surfaced"}
    return rec


def _shadow_horizon(ctx, hn, i, as_of, cand, rows, removed, d1_recs) -> list[dict]:
    import surge_report as SR
    d, day = str(as_of), ctx.day(i)
    out: list[dict] = []
    seen = set()
    for kind, lst in (("surfaced", rows), ("exhausted", removed)):
        for r in lst:
            s = r["symbol"]
            if s not in cand or s in seen:
                continue
            seen.add(s)
            res, _sc, _cv, _st, b, j = cand[s]
            rm = r.get("range_size_multiplier")
            live = {"size_multiple": r.get("size_multiple"), "range_size_multiplier": rm, "regime_size_mult": r.get("regime_size_mult")}
            try:
                out.append(_size_row(ctx, hn, i, day, d, s, res, b, j, live, rm if kind == "surfaced" else None, 0, {"kind": kind, "tier": r.get("tier"), "status": r.get("status"), "band": r.get("range_band")}))
            except Exception:                                                      # noqa: BLE001
                log.exception("%sP0|ERROR sizing failed for %s %s", LOG_PREFIX, hn, s)
    for rec in d1_recs:
        inp = rec.get("_in")
        if rec.get("shadow") != "converted" or inp is None or rec["s"] in seen:
            continue
        res, b, j, qf = inp
        seen.add(rec["s"])
        rm = None
        if rec.get("range_position_pct") is not None:
            import surge_trigger_types as TT
            rm = 1.0 if rec.get("setup_state") == "armed" else TT.size_multiplier(rec["range_position_pct"])
        extra = {"kind": "d1_converted", "mechanisms": rec["conversions"], "stage_value": rec["stage_value"], "stage_path": rec["stage_path"], "band": rec.get("range_band"),
                 "core_provisional": [0.25, 0.5] if "stage_graduate_to_core" in rec["conversions"] else None, "d1_size_r": rec["size_r"]}
        try:
            out.append(_size_row(ctx, hn, i, day, d, rec["s"], res, b, j, {"size_multiple": None, "range_size_multiplier": rm, "regime_size_mult": res["regime"].size_mult}, rm, qf, extra))
        except Exception:                                                          # noqa: BLE001
            log.exception("%sP0|ERROR sizing failed for %s %s", LOG_PREFIX, hn, rec["s"])
    for rec in out:
        log.info("%sSIZE|%s", LOG_PREFIX, json.dumps(rec, separators=(",", ":"), default=str))
    log.info("%sP0|SIZESUMMARY|%s", LOG_PREFIX, json.dumps(_summary(hn, d, out), separators=(",", ":"), default=str))
    return out


def _summary(hn, d, recs) -> dict:
    n = len(recs)

    def dist(key, rnd=2):
        return dict(Counter(round(r[key], rnd) for r in recs))
    const = [k for k in ("quality_conf", "sector_mult", "regime_mult", "integrity_conf") if n and len({round(r[k], 4) for r in recs}) == 1]
    return {"d": d, "h": hn, "rows": n, "by_kind": dict(Counter(r["kind"] for r in recs)), "quality_conf": dist("quality_conf"), "integrity_conf": dist("integrity_conf"),
            "sector_mult_buckets": dict(Counter(round(r["sector_mult"] * 4) / 4 for r in recs)), "regime_mult_buckets": dict(Counter(round(r["regime_mult"] * 4) / 4 for r in recs)),
            "rs_override": sum(1 for r in recs if r["sector_reason"].get("rs_override")), "floor_binding": sum(1 for r in recs if r["floor_binding"]),
            "size_v2": {k: v for k, v in sorted(Counter(round(r["size_v2"], 2) for r in recs).items())}, "constant_factors": const,
            "quality_reasons": dict(Counter(("no_results" if r["quality_reason"].get("no_quarterly_results") else "thin" if r["quality_reason"].get("thin") else "full") + (f"+{r['quality_reason']['failed']}failed" if r["quality_reason"].get("failed") else "") for r in recs)),
            "integrity_flags": dict(Counter(x for r in recs for x in r["integrity_flags"])), "live_equiv_comparable": sum(1 for r in recs if r["live_equiv"] is not None),
            "mean_size_v2": round(float(np.mean([r["size_v2"] for r in recs])), 4) if n else None,
            "mean_live_equiv": round(float(np.mean([r["live_equiv"] for r in recs if r["live_equiv"] is not None])), 4) if any(r["live_equiv"] is not None for r in recs) else None}

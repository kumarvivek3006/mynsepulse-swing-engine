"""
surge_p0.py — D1 SHADOW: the hard-zero list and the live eliminations (owner's determination D1 v5, accepted 11 Dec 2026 21:54 IST; code authorised 21:57 IST, local branch, no push).

SHADOW ONLY. Nothing here changes a live number. The live report (surge_report.compute) runs exactly as at 79e24f4; when SURGE_P0_HARDZERO=shadow it also drops one passive note per symbol
(Ledger) at every place the live funnel dismisses or surfaces a symbol, and after each horizon this module re-reads those notes and WRITES LOG LINES ONLY:

  SURGE|HARDZERO|{json}   one line per hard zero (rule, symbol, horizon, value) and one `rule_status` line per horizon for the rules that cannot be evaluated (no feed)
  SURGE|CONVERT|{json}    one line per conversion (from rule, to, size before / after); a row that several conversions touch gets one line each
  SURGE|DISMISS|{json}    one line per symbol per horizon that the live report did NOT surface: live exit code and value, stage_value, stage_path, the shadow outcome
  SURGE|SURFACED|{json}   one line per symbol per horizon the live report surfaced (stage fields, tier, live size, shadow size)
  SURGE|P0|SUMMARY|{json} per horizon: counts by live exit, stage_value x stage_path, restored candidates by mechanism / overlap, the pre-existing watchlist, range-band distribution of
                          restored versus pre-existing, uncapped counts (MAX_ROWS is a live DISPLAY cap only), and the completeness check against the live counters

The hard-zero list (D1 v5, section 2) is liquidity (median 20-day turnover under Rs 5 crore), untradeable surveillance (T2T / BE, 100% margin: not modelled, the feed is not loaded, status
`inactive`), missing or unadjusted price data (high < low, zero volume, close unchanged for 4 bars, no bar on the as-of day, under 250 bars) and corporate-action corruption (no feed: `inactive`).
Everything else converts (below the percentile cut, not actionable, Tier C, plain ASM/GSM, soft quality failures, Stage 1 on near / medium -> Core-provisional shadow tag). The Core desk is ARCHIVED:
`stage_graduate_to_core` is a shadow tag and a size, never a live route. Stage 3 and Stage 4 stay setup-validity rejects (`no_setup_stage_3` / `no_setup_stage_4`).

SURGE_P0_HARDZERO  shadow (default) | off. `off` runs no shadow code at all. In both modes the live report JSON is byte-identical to 79e24f4 (test_surge_p0.py proves it).
A failure inside the shadow is logged (`SURGE|P0|ERROR`) and never reaches the live report. No state, table or migration; rollback = set the switch to off.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter

import numpy as np

import surge_core as S
import surge_coverage as CV

log = logging.getLogger("surge.p0")
import surge_v3 as V3

MODE = V3.log_only(V3.resolve("hardzero"))               # off | shadow. Follows SURGE_V3_PHASE1 unless SURGE_P0_HARDZERO is set; D1 has no live effect, so `on` runs as shadow

FLOOR_R = float(os.environ.get("SURGE_P0_FLOOR_R", "0.25"))                       # D1: converted rows take this size; D2 computes the product and applies the floor once
CORE_PROVISIONAL_R = (0.25, 0.5)                                                  # both computed for Stage 1 graduates (D1 v5, section 3); D2 chooses
STALE_CLOSE_BARS = int(os.environ.get("SURGE_P0_STALE_BARS", "4"))                # a close unchanged over 4 consecutive bars = "stale over 3 sessions"
LOG_PREFIX = S.LOG_PREFIX
RESTORE_MECHANISMS = ("below_tier_cut", "not_actionable", "stage_graduate_to_core", "thin_coverage->coverage_mult")
BANDS = ("0-30", "30-70", "70-90", "90-98", "98-100", "unknown")
RULE_STATUS = {"surveillance_t2t_be": "inactive: only ASM/GSM rows are loaded (e2_backtest.py:110); T2T, BE, 100% margin and the 5% band are not read",
               "corporate_action": "inactive: no corporate-action feed (a suspected unadjusted jump needs the raw close)", "broker_reject": "not modelled: live execution only"}


def enabled() -> bool:
    return MODE == "shadow"


# ---------------------------------------------------------------------------------------------- the ledger (passive notes from the live loop)
class Ledger:
    """One horizon's first-exit notes: symbol -> {"code": ..., extras}. Read-only references to the live loop's own objects."""

    def __init__(self, hn: str):
        self.hn = hn
        self.items: dict[str, dict] = {}


def new_ledger(hn: str) -> Ledger | None:
    return Ledger(hn) if enabled() else None


def note(led: Ledger | None, sym: str, code: str, **kw) -> None:
    """No-op unless the switch is on. A symbol gets exactly one terminal note per horizon."""
    if led is not None:
        led.items[sym] = {"code": code, **kw}


# ---------------------------------------------------------------------------------------------- pure helpers (unit tested)
def price_flags(b, j: int) -> list[str]:
    """Hard-zero price-data flags on bar j: high below low, no volume, a close unchanged over STALE_CLOSE_BARS bars, or a non-finite close."""
    flags = []
    if not np.isfinite(b.c[j]) or b.c[j] <= 0:
        flags.append("bad_close")
    if np.isfinite(b.h[j]) and np.isfinite(b.l[j]) and b.h[j] < b.l[j]:
        flags.append("high_below_low")
    if not (np.isfinite(b.v[j]) and b.v[j] > 0):
        flags.append("zero_volume")
    if j >= STALE_CLOSE_BARS - 1:
        w = b.c[j - STALE_CLOSE_BARS + 1:j + 1]
        if np.all(np.isfinite(w)) and np.all(w == w[0]):
            flags.append("stale_close")
    return flags


def quality_split(reason: str) -> dict:
    """Split the quality gate's reason string (reasons joined by '; ') into the D1 classes: liquidity = hard zero; ASM/GSM = surveillance discount (0.25R); the rest = soft (Quality_conf)."""
    fails = [f.strip() for f in (reason or "").split(";") if f.strip()]
    liq = [f for f in fails if f.startswith("median turnover")]
    surv = [f for f in fails if "ASM/GSM" in f]
    soft = [f for f in fails if f not in liq and f not in surv]
    return {"liquidity": liq, "surveillance": surv, "soft": soft}


def stage_path(hn: str, st, stage_ok: dict) -> str | None:
    """pass / graduate (Stage 1 on near and medium, to Core as Archetype C: SHADOW tag only) / no_setup_3 / no_setup_4. None when the stage is unknown."""
    if st is None:
        return None
    if st in stage_ok[hn]:
        return "pass"
    if st == 1:
        return "graduate"
    return "no_setup_3" if st == 3 else "no_setup_4" if st == 4 else None


def would_tier(score, cand_scores) -> str | None:
    """Where a shadow-only row's score would fall among the live candidates (percentile cut of the tiers); None = below the cut."""
    if score is None or not cand_scores:
        return None
    n = len(cand_scores) + 1
    frac = (1 + sum(1 for x in cand_scores if x > score)) / n
    return next((t for t, cut, _m in S.TIER_CUTS if frac <= cut + 1e-12), None)


def _j(x) -> str:
    return json.dumps(x, separators=(",", ":"), default=str)


def _emit(kind: str, d: dict) -> None:
    log.info("%s%s|%s", LOG_PREFIX, kind, _j(d))


def _rn(x, nd=2):
    try:
        return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- the shadow pass
def shadow_horizon(ctx, hn: str, i: int, as_of, led: Ledger | None, cand: dict, tiers: dict, final_syms: set, counts: dict) -> list[dict]:
    """Re-read one horizon's ledger and write the shadow log lines. Returns the shadow records (for tests); never raises, never touches a live object."""
    if led is None or not enabled():
        return []
    try:
        return _shadow_horizon(ctx, hn, i, as_of, led, cand, tiers, final_syms, counts)
    except Exception:                                                              # noqa: BLE001
        log.exception("%sP0|ERROR shadow pass failed for %s; the live report is unaffected", LOG_PREFIX, hn)
        return []


def _rest_of_funnel(SR, ctx, s, i, hn, res):
    """The layers after the quality gate for a symbol the live funnel stopped at the gate (shadow only). Never mutates `res`."""
    out = dict(res)
    for name in S.LAYERS:
        if name in out:
            continue
        fn = SR.LAYER_FNS.get(name)
        out[name] = fn(ctx, s, i, hn) if fn is not None else S.LayerResult(name, reason="not implemented", missing=["layer_not_built"])
    return out


def _pipeline(SR, ctx, P, s, hn, i, as_of, res, score, cov, st, b, j, conv: list, cand_scores: list, core: bool) -> dict:
    """The shadow row for a converted symbol: classify (a not_actionable row is kept as a watchlist row with its distance and RS flag), the range-band trigger, the levels, the risk cap, the
    exhaustion flag. Pure reads of the live helpers."""
    rs_hist = P.rs_pct[s].to_numpy(float)[max(0, i - SR.RS_HIGH_WINDOW):i + 1] if s in P.rs_pct.columns else None
    trig = SR.classify(b, j, rs_hist)
    conv = list(conv)
    if trig["status"] == "not_actionable":
        if "not_actionable" not in conv:
            conv.append("not_actionable")
        h52 = b.high52[j]
        trig = {"status": "watchlist", "near_high": False, "rs_6m_high": False, "failed_breakout": False, "shadow_not_actionable": True,
                "pct_below_52w_high": _rn((1.0 - b.c[j] / h52) * 100.0) if np.isfinite(h52) and h52 > 0 else None}
    arm = SR.AR.assess(b, j, trig, rs_hist, res["sector"].detail.get("rank"), (res["regime"].detail or {}).get("state")) if SR.ARM_MODE == "on" else None
    armed = arm is not None and arm["setup_state"] == "armed"
    entry = float(b.c[j]) if trig["status"] == "ready" else arm["arm_order_price"] if armed else float(b.high52[j])
    exh = SR.EX.assess(b, j, hn) if SR.EXH_MODE != "off" else {}
    rng = SR.RG.assess(b, j)
    ttype, tprice = ("armed_buystop" if armed else "legacy_52w_breakout"), None
    if SR.TT_MODE != "off" and trig["status"] == "watchlist" and not armed:
        tt = SR.TT.select_trigger_type(b, j, rng["range_position_52w"], SR.READY_VOL)
        if SR.TT_MODE == "on" and tt["trigger_price"] is not None:
            entry, ttype, tprice = tt["trigger_price"], tt["trigger_type"], tt["trigger_price"]
    elif trig["status"] == "ready":
        ttype = "ready"
    band = SR.TT.range_band(rng["range_position_52w"]) or "unknown"
    lv, lvi = SR.levels_for(b, j, entry, hn, trig)
    validity = None
    if lv is None:
        validity = "levels_unavailable"
    elif lv["risk_pct"] > SR.RISK_CAP[hn]:
        validity = "risk_pct_exceeds_cap"
    rec = {"conversions": conv, "status": trig["status"], "setup_state": (arm or {}).get("setup_state"), "range_band": band, "range_position_pct": _rn(rng["range_position_52w"]),
           "trigger_type": ttype, "trigger_price": _rn(tprice if tprice is not None else (entry if trig["status"] != "ready" else None)), "entry": _rn(entry),
           "stop": _rn(lv["stop_price"]) if lv else None, "t1": _rn(lv["t1_price"]) if lv else None, "risk_pct": lv["risk_pct"] if lv else None, "rr_to_t1": lv["rr_to_t1"] if lv else None,
           "levels_method": lvi["method"], "exhaustion_pass": exh.get("exhaustion_pass"), "exhaustion_would_block_live": bool(SR.EXH_MODE == "on" and exh.get("exhaustion_pass") is False),
           "validity": validity, "pct_below_52w_high": trig.get("pct_below_52w_high"), "score": _rn(score, 1), "coverage_pct": _rn(100 * cov, 1),
           "would_be_tier": would_tier(score, cand_scores)}
    if validity is None:
        rec["size_r"] = list(CORE_PROVISIONAL_R) if core else FLOOR_R
        rec["size_label"] = "Core-provisional shadow tag (no live Core route)" if core else "WATCHLIST / floor size"
    else:
        rec["size_r"], rec["size_label"] = None, f"no trade: {validity}"
    return rec


def _one(SR, LA, ctx, P, hn, i, d, s, it, cand, final_syms, cov_excl=frozenset()) -> dict:
    """One symbol's shadow record for one horizon (and the log lines it owes). Reads live objects, mutates none."""
    code = it["code"]
    if s in cand:
        res, score, cov, st, b, j = cand[s]
    else:
        res, score, cov, st, b, j = it.get("res"), it.get("score"), it.get("cov"), it.get("st"), it.get("b"), it.get("j")
    live_exit = code if code != "surfaced" else ("surfaced" if s in final_syms else "exhausted")
    rec = {"d": d, "h": hn, "s": s, "live_exit": live_exit, "stage_value": st, "stage_path": stage_path(hn, st, SR.STAGE_OK), "hard_zero": [], "conversions": [], "shadow": None,
           "size_r": None, "size_label": None, "validity": None}
    hz: list[tuple[str, object]] = []
    if code == "no_history":
        hz.append(("price_data", "under_250_bars"))
    elif code == "no_bar_on_as_of_day":
        hz.append(("price_data", "no_bar_on_as_of_day"))
    elif b is not None and j is not None:
        flags = price_flags(b, j)
        if flags:
            hz.append(("price_data", ",".join(flags)))
    conv: list[str] = []
    cont = core = False                                                              # carry on into the shadow pipeline / tag as a Core-provisional graduate
    shadow = None
    if code in ("no_history", "no_bar_on_as_of_day"):
        shadow = "hard_zero"
    elif code == "failed_quality":
        q = quality_split(res["quality"].reason)
        rec["quality_fails"] = {k: v for k, v in q.items() if v}
        if q["liquidity"]:
            hz.append(("liquidity", res["quality"].detail.get("turnover20_cr")))
            try:
                lay = LA.layer_stage(ctx, s, i, hn)
                st = lay.detail.get("stage") if lay.score is not None else None
            except Exception:                                                        # noqa: BLE001
                st = None
        else:
            res = _rest_of_funnel(SR, ctx, s, i, hn, res)
            score, cov, _m = S.conviction(res, hn, "additive")
            st = res["stage"].detail.get("stage")
            conv += (["quality_soft_fail->Quality_conf"] if q["soft"] else []) + (["surveillance_discount"] if q["surveillance"] else [])
            cont = True
    elif code == "thin_coverage":
        # owner, 12 Dec 12:09 IST: thin_coverage is an elimination the first D1 pass missed; it becomes a SIZING modifier (coverage_mult 0.25 / 0.5 / 1.0), never a block. A row with no score at all stays unscored.
        st = res["stage"].detail.get("stage") if res is not None and res.get("stage") is not None else None
        if score is None or res is None:
            shadow = "unscored"
        else:
            cont = True
            conv.append("thin_coverage->coverage_mult")
    elif code == "stage_unknown":
        shadow = "unscored"
    elif code == "failed_stage":
        cont = rec["stage_path"] == "graduate"
        if not cont:
            shadow = {"no_setup_3": "no_setup_stage_3", "no_setup_4": "no_setup_stage_4"}.get(rec["stage_path"], "stage_unknown")
    elif code in ("below_tier_cut", "not_actionable"):
        cont = True
        conv.append(code)
    elif code in ("levels_unavailable", "risk_pct_exceeds_cap"):
        shadow = f"validity_{code}"
    rec["stage_value"], rec["stage_path"] = st, stage_path(hn, st, SR.STAGE_OK)
    if code == "surfaced":
        row = it["row"]
        rec["stage_value"], rec["stage_path"] = row.get("stage"), stage_path(hn, row.get("stage"), SR.STAGE_OK)
        rec.update({"tier": row.get("tier"), "live_size_multiple": row.get("size_multiple"), "status": row.get("status"), "setup_state": row.get("setup_state"), "score": row.get("score"),
                    "range_band": SR.TT.range_band(row.get("range_position_52w")) or "unknown"})
        if live_exit == "surfaced" and row.get("size_multiple") == 0.0:
            conv.append("tier_c_floor")
        if live_exit == "exhausted":
            conv.append("exhaustion_block->warning_only")
        shadow = "pre_existing" if live_exit == "surfaced" else "converted"
        if conv:
            rec["size_r"], rec["size_label"] = FLOOR_R, ("C: floor size 0.25R, watchlist" if "tier_c_floor" in conv else "live_excluded_exhaustion: would-size at the floor (shadow only; live block stays until D7)")
    elif cont and not hz:
        if score is None or cov is None or (cov < S.MIN_COVERAGE and "thin_coverage->coverage_mult" not in conv) or st is None:
            shadow = "unscored"
        else:
            sp = rec["stage_path"]
            if sp == "graduate":
                conv.append("stage_graduate_to_core")
                core = True
            if sp in ("pass", "graduate"):
                others = [v[1] for k, v in cand.items() if k != s]
                pl = _pipeline(SR, ctx, P, s, hn, i, None, res, score, cov, st, b, j, conv, others, core)
                rec.update(pl)
                conv = pl["conversions"]
                shadow = "converted" if pl["validity"] is None else f"validity_{pl['validity']}"
            else:
                shadow = f"no_setup_stage_{3 if sp == 'no_setup_3' else 4}"
    rec["conversions"] = conv
    rec["shadow"] = shadow
    if res is not None:
        try:                                                                          # coverage_v2 / coverage_mult on every row with layer results (log only)
            rec.update(CV.describe(res, hn, cov_excl))
        except Exception:                                                              # noqa: BLE001
            log.exception("%sP0|ERROR coverage fields failed for %s %s", LOG_PREFIX, hn, s)
    if rec.get("shadow") == "converted" and "thin_coverage->coverage_mult" in conv and rec.get("size_label"):
        rec["size_label"] = f"{rec['size_label']}; coverage_mult {rec.get('coverage_mult')} (thin coverage is a sizing modifier, not a block)"
    if hz:
        rec["shadow"], rec["size_r"], rec["size_label"] = "hard_zero", 0.0, "hard zero: " + ",".join(r for r, _v in hz)
        rec["conversions"] = []
    rec["hard_zero"] = [r for r, _v in hz]
    if res is not None and b is not None and j is not None:
        rec["_in"] = (res, b, j, len((rec.get("quality_fails") or {}).get("soft", [])))      # for the D2 sizing shadow; never logged
    for rule, val in hz:
        _emit("HARDZERO", {"d": d, "h": hn, "s": s, "rule": rule, "value": val, "live_exit": live_exit})
    if rec["shadow"] == "converted" or (live_exit == "surfaced" and rec["conversions"]):
        for cname in rec["conversions"]:
            before = 0.0 if cname in ("tier_c_floor", "exhaustion_block->warning_only") else "not_surfaced"
            _emit("CONVERT", {"d": d, "h": hn, "s": s, "from": cname, "to": rec["size_label"], "size_before": before, "size_after": rec["size_r"], "floor_binding": "pending_D2",
                              "stage_value": rec["stage_value"], "stage_path": rec["stage_path"], "band": rec.get("range_band"), "all": rec["conversions"],
                              "coverage_v2": rec.get("coverage_v2"), "coverage_mult": rec.get("coverage_mult")})
    if live_exit == "surfaced":
        _emit("SURFACED", {k: rec.get(k) for k in ("d", "h", "s", "stage_value", "stage_path", "tier", "live_size_multiple", "status", "range_band", "size_r", "conversions", "hard_zero", "coverage_v2", "coverage_mult")})
    else:
        lvv = {"score": rec.get("score") if rec.get("score") is not None else (_rn(score, 1) if score is not None else None), "coverage_pct": _rn(100 * cov, 1) if cov is not None else None}
        if code == "failed_quality" and res is not None and "quality" in res:
            lvv["quality"] = res["quality"].reason[:160]
        _emit("DISMISS", {"d": d, "h": hn, "s": s, "live_exit": live_exit, "live_value": lvv, "stage_value": rec["stage_value"], "stage_path": rec["stage_path"], "shadow": rec["shadow"],
                          "mechanisms": rec["conversions"], "hard_zero": rec["hard_zero"], "size_r": rec["size_r"], "validity": rec.get("validity"), "band": rec.get("range_band"),
                          "status": rec.get("status"), "trigger_type": rec.get("trigger_type"), "trigger_price": rec.get("trigger_price"), "stop": rec.get("stop"), "t1": rec.get("t1"),
                          "risk_pct": rec.get("risk_pct"), "would_tier": rec.get("would_be_tier"), "exh_pass": rec.get("exhaustion_pass"),
                          "coverage_v2": rec.get("coverage_v2"), "coverage_mult": rec.get("coverage_mult")})
    return rec


def _shadow_horizon(ctx, hn, i, as_of, led, cand, tiers, final_syms, counts) -> list[dict]:
    import surge_report as SR
    import surge_layers_a as LA
    P = ctx.panels
    d = str(as_of)
    recs: list[dict] = []
    surfaced = [cand[x][0] for x in final_syms if x in cand]                       # the scan's surfaced rows: the population the discrimination check is measured on
    cov_stats = CV.layer_stats(surfaced, hn)
    cov_excl = frozenset(CV.non_discriminating(cov_stats))
    for s, it in led.items.items():
        try:
            recs.append(_one(SR, LA, ctx, P, hn, i, d, s, it, cand, final_syms, cov_excl))
        except Exception:                                                          # noqa: BLE001 - one bad symbol must not cost the horizon its other ~500 lines
            log.exception("%sP0|ERROR shadow record failed for %s %s", LOG_PREFIX, hn, s)
            live_exit = it["code"] if it["code"] != "surfaced" else ("surfaced" if s in final_syms else "exhausted")
            rec = {"d": d, "h": hn, "s": s, "live_exit": live_exit, "stage_value": None, "stage_path": None, "hard_zero": [], "conversions": [], "shadow": "error", "size_r": None,
                   "size_label": None, "validity": None}
            _emit("DISMISS", {"d": d, "h": hn, "s": s, "live_exit": live_exit, "shadow": "error", "stage_value": None, "stage_path": None, "mechanisms": [], "hard_zero": [], "size_r": None})
            recs.append(rec)
    skipped_q = sorted(x for x in (getattr(ctx, "quarantined", None) or ()) if x not in led.items)          # data_integrity quarantined symbols: skipped by the report before the ledger sees them
    _emit("P0|SUMMARY", _summary(SR, hn, d, recs, counts, skipped_q))
    _emit("P0|COVERAGE", {"d": d, "h": hn, "n_surfaced": len(surfaced), "layer_stats": cov_stats, "non_discriminating": sorted(cov_excl), "std_min": CV.STD_MIN, "std_exempt": list(CV.EXEMPT),
                          "weight_sum": sum(w[hn] for w in S.WEIGHTS.values()),
                          "coverage_mult_dist": dict(Counter(str(r.get("coverage_mult")) for r in recs if r.get("coverage_mult") is not None)),
                          "surfaced_mult_dist": dict(Counter(str(r.get("coverage_mult")) for r in recs if r["live_exit"] in ("surfaced", "exhausted") and r.get("coverage_mult") is not None)),
                          "thin_converted": sum(1 for r in recs if "thin_coverage->coverage_mult" in r["conversions"] and r["shadow"] == "converted")})
    return recs


def _summary(SR, hn, d, recs, counts, skipped_q=()) -> dict:
    """Counts only (forward E[R] is measured by the replay and the forward shadow from the log lines)."""
    live_exit = Counter(r["live_exit"] for r in recs)
    expected = {"no_history": counts["no_history"], "no_bar_on_as_of_day": counts["no_bar_on_as_of_day"], "failed_quality": counts["failed_quality"], "thin_coverage": counts["thin_coverage"],
                "stage_unknown": counts["stage_unknown"], "failed_stage": counts["failed_stage"], "below_tier_cut": counts["below_tier_cut"], "not_actionable": counts["not_actionable"],
                "levels_unavailable": counts["levels_unavailable"], "risk_pct_exceeds_cap": counts["risk_pct_exceeds_cap"], "surfaced": counts["ready"] + counts["watchlist"],
                "exhausted": counts["skipped_exhausted"]}
    got = {k: live_exit.get(k, 0) for k in expected}
    mism = {k: [expected[k], got[k]] for k in expected if expected[k] != got[k]}
    skipped_q = list(skipped_q or ())
    complete = not mism and sum(live_exit.values()) + len(skipped_q) == counts["universe"]       # quarantined symbols are in the universe but never reach the ledger: named, counted, not a mismatch
    if not complete:
        log.error("%sP0|MISMATCH %s %s shadow ledger differs from the live counters: %s (total %s of %s; quarantined and skipped before the ledger: %s)", LOG_PREFIX, hn, d, mism,
                  sum(live_exit.values()) + len(skipped_q), counts["universe"], ",".join(skipped_q) or "none")
    restored = [r for r in recs if r["live_exit"] in ("below_tier_cut", "not_actionable", "failed_stage", "thin_coverage") and r["shadow"] == "converted" and r["validity"] is None]
    q_conv = [r for r in recs if r["live_exit"] == "failed_quality" and r["shadow"] == "converted"]
    pre = [r for r in recs if r["live_exit"] == "surfaced"]
    by_mech = Counter("+".join(sorted(m for m in r["conversions"] if m in RESTORE_MECHANISMS)) for r in restored)
    band_r, band_p = Counter(r.get("range_band") or "unknown" for r in restored), Counter(r.get("range_band") or "unknown" for r in pre)
    sm = Counter(f"{r['stage_value']}/{r['stage_path']}" for r in recs if r["stage_value"] is not None or r["stage_path"] is not None)
    return {"d": d, "h": hn, "universe": counts["universe"], "live_exit": dict(live_exit), "complete": complete, "mismatch": mism, **({"quarantined_skipped": skipped_q} if skipped_q else {}), "stage_value_path": dict(sm),
            "hard_zero": dict(Counter(x for r in recs for x in r["hard_zero"])), "restored_valid": len(restored), "restored_by_mechanism": dict(by_mech),
            "restored_invalid": dict(Counter(r["validity"] for r in recs if r["live_exit"] in ("below_tier_cut", "not_actionable", "failed_stage", "thin_coverage") and r["validity"])),
            "quality_converted_valid": len(q_conv), "pre_existing": len(pre), "band_restored": {k: band_r.get(k, 0) for k in BANDS}, "band_pre_existing": {k: band_p.get(k, 0) for k in BANDS},
            "conversions": dict(Counter(c for r in recs for c in r["conversions"])), "shadow_outcomes": dict(Counter(r["shadow"] for r in recs)),
            "live_rows_uncapped": {"ready": counts["ready"], "watchlist": counts["watchlist"]}, "display_cap_MAX_ROWS": SR.MAX_ROWS, "shadow_rows_uncapped": len(restored) + len(q_conv) + len(pre),
            "rule_status": RULE_STATUS}

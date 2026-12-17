"""
surge_v3c.py — "v3 COMPLETE": the evidence-based logic gaps of the 17 Dec 2026 Phase 2 diagnosis, bridged in SHADOW (owner's order of 17 Dec 17:25 IST).

MASTER SWITCH  SURGE_V3C = off | shadow   (default off).  `on` is REFUSED: it is logged at ERROR and treated as shadow.  There are two live effects in this module, each only by its own explicit switch, never
implied by the master: SURGE_V3C_CARD=on (item k, the card text) and SURGE_V3C_STOP=on (item a, owner's order of 17 Dec 22:07 IST: the wider stop and the cap fix, TREND DESK ONLY, see `live_stop`).
Sub-switches (each off | shadow; unset follows the master):
    a  SURGE_V3C_STOP    structural stop + a wider ATR buffer per desk (Event / Trend / Core); the cap reject becomes a size-down (or a raised cap): both outcomes are recorded.  off | shadow | on:
                         `on` applies it LIVE to Trend-desk rows only (Layer 13 stop - SURGE_V3C_STOP_K_TREND x ATR, the ladder re-based on the new R, no cap reject but a size-down)
    b  SURGE_V3C_REGIME  the regime playbook: risk-on breakout + pullback full; neutral pullback / reclaim only at 0.5-0.75R; risk-off cash (0.25R recorded as the alternative)
    c  SURGE_V3C_STAGE   stage-specific behaviour: Stage 1 small + wait for the 200-day reclaim; early Stage 2 full; late Stage 2 pullback, tighter targets, no chase; Stage 3 / 4 no long
    d  SURGE_V3C_ARCH    the setup tag drives the levels: A breakout, B pullback, C Wyckoff, D event gap, E pocket pivot, each with its own stop buffer and targets
    e  SURGE_V3C_L6      Layer 6 with OBV divergence and shakeout at weight 0 (diagnostic: both stay computed and logged)
    f  SURGE_V3C_ALLOC   conviction allocation: top third 1.0R, middle 0.5R, bottom 0.25R (a watchlist row 0 until it triggers)
    g  SURGE_V3C_ARM     ARMED re-defined: 7 of 8 criteria with pivot proximity and RS percentile >= 80 (the eight stay scored); a continuous arming score is logged for the calibration
    h  SURGE_V3C_CONF    confluence at 5 / 10 / 15 conviction points
    i  SURGE_V3C_VSA     the VSA upthrust entry-defer (D7)
    j  SURGE_V3C_FEAT    features: up / down volume ratio, closing strength, volume point of control, VCP, multi-timeframe agreement, delivery value z-score. Diagnostics: never a gate
    k  SURGE_V3C_CARD    the card text says half at T1 (the primary policy until D-SQ-2 is approved), not T2.  off (default) | shadow (text recorded) | on (rewrites the live text; owner's order only)
Nothing here is a gate on the live report.  The live rows are untouched under off and shadow: the only outputs are `SURGE|V3C|...` log lines and the module's collector (for the offline replay).
Every threshold is a hand-set default, env-overridable, NOT fitted; the validation of v3 as a whole (placebo control, per desk / regime / tier / year, cluster-robust CI) decides what stays.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import math
import os

import numpy as np

log = logging.getLogger("surge.v3c")
LOG_PREFIX = "SURGE|V3C|"
MASTER_ENV = "SURGE_V3C"
ITEMS = {"stop": "a", "regime": "b", "stage": "c", "arch": "d", "l6": "e", "alloc": "f", "arm": "g", "conf": "h", "vsa": "i", "feat": "j", "card": "k"}
ENV = {k: f"SURGE_V3C_{k.upper()}" for k in ITEMS}


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


def _ok(*xs) -> bool:
    return all(x is not None and isinstance(x, (int, float, np.floating, np.integer)) and math.isfinite(float(x)) for x in xs)


def _tick(x: float) -> float:
    return round(round(float(x) / 0.05) * 0.05, 2)


def _r(x, nd=2):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), nd)


# ---------------------------------------------------------------------------------------------- switches
def _clean(name: str, raw, allow_on: bool = False) -> str:
    v = (raw or "").strip().lower()
    if v in ("off", "shadow"):
        return v
    if v == "on" and allow_on:
        return "on"
    if v == "":
        return ""
    log.error("%s=%r is not %s; using %s", name, raw, "off|shadow|on" if allow_on else "off|shadow", "shadow (on is refused: v3 has no live switch yet)" if v == "on" else "off")
    return "shadow" if v == "on" else "off"


def master(env=None) -> str:
    env = os.environ if env is None else env
    return _clean(MASTER_ENV, env.get(MASTER_ENV)) or "off"


def modes(env=None) -> dict:
    """item -> off | shadow (card: also on). An unset sub-switch follows the master; the card text is never switched on by the master."""
    env = os.environ if env is None else env
    m = master(env)
    out = {}
    for k, name in ENV.items():
        v = _clean(name, env.get(name), allow_on=(k in ("card", "stop")))
        if k == "card":
            out[k] = v or ("shadow" if m == "shadow" else "off")
        else:
            out[k] = v or m                                                              # `on` is only ever an explicit sub-switch value (card, stop); an unset one follows the master (off | shadow)
    return out


def any_active(m: dict | None = None) -> bool:
    m = modes() if m is None else m
    return any(v != "off" for v in m.values())


# ---------------------------------------------------------------------------------------------- parameters (hand-set, env-overridable, not fitted)
DESK_OF_ARCH = {"D": "event", "A": "trend", "B": "trend", "E": "trend", "C": "core"}
STOP_K = {"event": _f("SURGE_V3C_STOP_K_EVENT", "1.0"), "trend": _f("SURGE_V3C_STOP_K_TREND", "1.0"), "core": _f("SURGE_V3C_STOP_K_CORE", "1.0")}     # ATR beyond Layer 13's structural stop; calibrated per desk in the replay
CAP_RAISED = {"event": _f("SURGE_V3C_CAP_EVENT", "10"), "trend": _f("SURGE_V3C_CAP_TREND", "12"), "core": _f("SURGE_V3C_CAP_CORE", "15")}              # the "raise" option, % of the entry
SIZE_FLOOR_R = _f("SURGE_V3C_FLOOR_R", "0.25")
# 1d: the archetype stop buffers (ATR) the owner specified on 17 Dec; surge_taxonomy keeps its own (0.5 on B / C) for the archived router, the shift is applied here
ARCH_BUF = {"A": _f("SURGE_V3C_BUF_A", "1.5"), "B": _f("SURGE_V3C_BUF_B", "0.75"), "C": _f("SURGE_V3C_BUF_C", "1.0"), "D": _f("SURGE_V3C_BUF_D", "0.5"), "E": _f("SURGE_V3C_BUF_E", "0.5")}
STOP_COMBINE = os.environ.get("SURGE_V3C_STOP_COMBINE", "tag").strip().lower()       # tag (the tag's stop where there is one, else Layer 13 - k ATR) | wider (the lower of the two) | l13 (Layer 13 - k ATR only)
# 1b regime playbook multipliers by setup class
REGIME_MULT = {"risk_on": {"breakout": 1.0, "pullback": 1.0, "reclaim": 1.0},
               "neutral": {"breakout": 0.0, "pullback": _f("SURGE_V3C_NEUTRAL_PULLBACK", "0.75"), "reclaim": _f("SURGE_V3C_NEUTRAL_RECLAIM", "0.5")},
               "risk_off": {"breakout": 0.0, "pullback": _f("SURGE_V3C_RISKOFF_R", "0.0"), "reclaim": _f("SURGE_V3C_RISKOFF_R", "0.0")}}
RISKOFF_ALT_R = _f("SURGE_V3C_RISKOFF_ALT_R", "0.25")
CLASS_OF_ARCH = {"A": "breakout", "D": "breakout", "B": "pullback", "E": "reclaim", "C": "reclaim"}
# 1c stage rules
STAGE1_SMALL_R = _f("SURGE_V3C_STAGE1_R", "0.25")
STAGE1_RECLAIMED_R = _f("SURGE_V3C_STAGE1_RECLAIMED_R", "0.5")
LATE_CHASE_EXT_PCT = _f("SURGE_V3C_LATE_CHASE_EXT", "5")        # a late Stage 2 breakout more than this far over its pivot is not chased
LATE_BREAKOUT_R = _f("SURGE_V3C_LATE_BREAKOUT_R", "0.5")
LATE_TARGET_SCALE = _f("SURGE_V3C_LATE_TARGET_SCALE", "0.75")  # a late Stage 2 target is this share of the distance to the full target
# 1f allocation
ALLOC_R = (_f("SURGE_V3C_ALLOC_TOP", "1.0"), _f("SURGE_V3C_ALLOC_MID", "0.5"), _f("SURGE_V3C_ALLOC_LOW", "0.25"))
# 1g arming
ARM_MIN = int(_f("SURGE_V3C_ARM_MIN", "7"))
ARM_RS_MIN = _f("SURGE_V3C_ARM_RS", "80")
# 1h confluence weights
CONF_WEIGHTS = (5.0, 10.0, 15.0)
# 1i VSA upthrust
UT_LOOK = int(_f("SURGE_V3C_UT_LOOK", "3"))
UT_HIGH_WIN = int(_f("SURGE_V3C_UT_HIGH_WIN", "20"))
UT_CLOSE_POS = _f("SURGE_V3C_UT_CLOSE_POS", "0.25")
UT_VOL_X = _f("SURGE_V3C_UT_VOL_X", "2.0")
UT_REARM_MAX = int(_f("SURGE_V3C_UT_REARM_MAX", "20"))

CARD_OLD = "At T2 sell half and extend the target to the next resistance while the trend holds."
CARD_NEW = "At T1 sell half (primary policy until D-SQ-2 is approved), stop on the rest to breakeven, and extend the target to the next resistance while the trend holds."


# ---------------------------------------------------------------------------------------------- the collector (the offline replay reads it; the live report never does)
COLLECT: dict = {}


def begin() -> None:
    COLLECT.clear()
    LIVE_COUNT.clear()


def _put(rec: dict) -> None:
    COLLECT[(rec["horizon"], rec["symbol"], rec.get("kind", "row"))] = rec


# ---------------------------------------------------------------------------------------------- 1i  VSA upthrust
def upthrust_on(b, k: int) -> bool:
    """A true VSA upthrust on bar k: a new UT_HIGH_WIN-session high, a close in the bottom UT_CLOSE_POS of the day's range, volume above UT_VOL_X x the prior 50-day average."""
    if k < max(UT_HIGH_WIN, 51) or not _ok(b.relvol[k]):
        return False
    rng = float(b.h[k] - b.l[k])
    if rng <= 0:
        return False
    new_high = float(b.h[k]) >= float(np.max(b.h[k - UT_HIGH_WIN:k + 1]))
    pos = (float(b.c[k]) - float(b.l[k])) / rng
    return bool(new_high and pos <= UT_CLOSE_POS and float(b.relvol[k]) > UT_VOL_X)


def upthrust_recent(b, j: int, look: int = UT_LOOK):
    """Age in sessions of the latest upthrust within the last `look` sessions up to bar j, else None."""
    for a in range(0, look):
        if j - a >= 0 and upthrust_on(b, j - a):
            return a
    return None


def vsa_defer(b, j: int) -> dict:
    """The shadow defer: an upthrust in the last UT_LOOK sessions keeps the candidate in WATCHING. `rearm` (the first later session with no upthrust in its last UT_LOOK, within UT_REARM_MAX) uses bars
    AFTER j: it is the offline replay's measurement, never available at the report time (None then)."""
    age = upthrust_recent(b, j)
    out = {"deferred": age is not None, "upthrust_age": age, "rearm_sessions": None}
    if age is not None:
        for k in range(1, UT_REARM_MAX + 1):
            if j + k >= b.n:
                break
            if upthrust_recent(b, j + k) is None:
                out["rearm_sessions"] = k
                break
    return out


# ---------------------------------------------------------------------------------------------- 1j  features (diagnostics)
def vcp(b, j: int, look: int = 70):
    """Volatility contraction pattern: successive pullbacks (swing high -> next swing low) over the last `look` sessions getting shallower, with volume drying up. {n, depths_pct, contracting, vol_dry}
    or None when fewer than 2 pullbacks exist."""
    lo = max(0, j - look)
    hi_idx = [i for i in b.pivots_before("high", 3, j, lo)]
    lo_idx = [i for i in b.pivots_before("low", 3, j, lo)]
    legs = []
    for h in hi_idx:
        nxt = [i for i in lo_idx if i > h]
        if not nxt:
            continue
        l_ = nxt[0]
        if b.h[h] > 0:
            legs.append((h, l_, 100.0 * (float(b.h[h]) - float(b.l[l_])) / float(b.h[h])))
    legs = legs[-4:]
    if len(legs) < 2:
        return None
    depths = [d for _, _, d in legs]
    contracting = bool(all(depths[i] < depths[i - 1] for i in range(1, len(depths))))
    v_early = float(np.mean(b.v[legs[0][0]:legs[0][1] + 1]))
    v_late = float(np.mean(b.v[legs[-1][0]:legs[-1][1] + 1]))
    return {"n": len(legs), "depths_pct": [round(d, 1) for d in depths], "contracting": contracting, "vol_dry": bool(v_early > 0 and v_late < v_early)}


def delivery_value_z(b, dv, j: int):
    """z of the 10-session mean delivered VALUE (delivery % x volume x close) against the 60 sessions before, with the price context (location in the 60-session range, change over 10 sessions).
    None without data."""
    if dv is None or j < 70:
        return None
    pct = np.asarray(dv, float)
    val = pct / 100.0 * b.v * b.c
    rec, pri = val[j - 9:j + 1], val[j - 69:j - 9]
    if np.isnan(rec).sum() > 4 or np.isnan(pri).sum() > 25 or np.isnan(rec).all() or np.isnan(pri).all():
        return None
    sd = float(np.nanstd(pri))
    if sd <= 0:
        return None
    z = float((np.nanmean(rec) - np.nanmean(pri)) / sd)
    lo, hi = float(b.l[j - 59:j + 1].min()), float(b.h[j - 59:j + 1].max())
    loc = (float(b.c[j]) - lo) / (hi - lo) if hi > lo else 0.5
    chg = 100.0 * (float(b.c[j]) / float(b.c[j - 10]) - 1.0)
    return {"z": round(z, 2), "loc": round(loc, 2), "chg10_pct": round(chg, 1), "accumulating": bool(z >= 0.5 and loc <= 0.5), "distributing": bool(z >= 1.0 and loc >= 0.85 and chg < 3.0)}


def features(b, j: int, dv=None, index_close=None) -> dict:
    import surge_coil as COIL
    import surge_l10 as L10
    out = {}
    for name, fn in (("updown_vol", lambda: COIL.up_down_volume(b, j)), ("clv20", lambda: COIL.clv_mean(b, j, 20)), ("poc", lambda: COIL.poc_reading(b, j)), ("vcp", lambda: vcp(b, j)),
                     ("delivery_value", lambda: delivery_value_z(b, dv, j))):
        try:
            out[name] = fn()
        except Exception as exc:                                                    # noqa: BLE001
            out[name] = None
            out.setdefault("errors", []).append(f"{name}: {type(exc).__name__}")
    try:
        wp = L10.weekly_parts(b, j)
        du = L10.daily_up(b, j)
        out["mtf"] = None if wp is None else {"weekly": wp["score"], "daily_up": bool(du), "agreement": L10.mtf_score(wp["score"], du)}
    except Exception as exc:                                                        # noqa: BLE001
        out["mtf"] = None
        out.setdefault("errors", []).append(f"mtf: {type(exc).__name__}")
    return out


# ---------------------------------------------------------------------------------------------- 1e  Layer 6 with OBV divergence and shakeout at weight zero
def l6_shadow(res: dict, b, j: int, dv=None) -> dict | None:
    """Layer 6 recomputed from the live parts plus the COILING ingredients, OBV divergence and shakeout carried at weight 0 (both still computed and reported).
    {live, v3, delta, parts, obv_divergence, shakeout, conviction_delta_pts: None - the caller adds it}. None when the layer did not score."""
    import surge_coil as COIL
    import surge_layers_a as LA
    acc = res.get("accumulation")
    if acc is None or acc.score is None:
        return None
    parts = dict((acc.detail or {}).get("parts") or {})
    newp, rd = COIL.ingredient_parts(b, j, dv)
    parts.update({k: v for k, v in newp.items() if k != "shakeout"})
    obv = COIL.obv_reading(b, j)
    wmap = dict(COIL.ACC2_W)
    wmap["shakeout"] = 0                                                              # carried, not counted
    w = {k: wmap[k] for k in parts if wmap.get(k, 0) > 0}
    if not w:
        return None
    v3 = sum(w[k] * parts[k] for k in w) / sum(w.values())
    return {"live": round(float(acc.score), 1), "v3": round(float(v3), 1), "delta": round(float(v3 - acc.score), 1), "parts": {k: round(float(v), 1) for k, v in parts.items()},
            "obv_divergence": None if obv is None else obv.get("divergence"), "shakeout": rd.get("shakeout"), "weights": w}


def conviction_with_l6(res: dict, hn: str, new_score: float) -> float | None:
    import surge_core as S
    try:
        res2 = dict(res)
        res2["accumulation"] = dataclasses.replace(res["accumulation"], score=float(new_score))
        s, _cov, _m = S.conviction(res2, hn, "additive")
        return None if s is None else float(s)
    except Exception:                                                                 # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------- 1b / 1c  the regime and stage rules
def setup_class(tag_arch: str | None, trigger_type: str | None) -> str:
    if tag_arch in CLASS_OF_ARCH:
        return CLASS_OF_ARCH[tag_arch]
    t = (trigger_type or "").lower()
    return "pullback" if "pullback" in t else "breakout"


def regime_rule(state: str | None, klass: str) -> dict:
    """{mult, alt_mult, state}: the playbook size of this class in this regime. An unknown state is not a rule: mult 1.0 and flagged."""
    if state not in REGIME_MULT:
        return {"state": state, "mult": 1.0, "alt_mult": 1.0, "unknown": True}
    m = REGIME_MULT[state][klass]
    alt = RISKOFF_ALT_R if (state == "risk_off" and klass in ("pullback", "reclaim")) else m
    return {"state": state, "mult": m, "alt_mult": alt, "unknown": False}


def stage_rule(stage: int | None, early: bool, tag_arch: str | None, klass: str, b, j: int, ext_pct: float | None) -> dict:
    """{mult, target_scale, behaviour, wait_200ma}: what the stage lets this setup do. Stage 3 / 4: no long. Stage 1: Wyckoff spring / pocket pivot (archetype C / E) only, small, bigger once the close is over the
    200-day average. Early Stage 2: full. Late Stage 2: pullbacks full, a breakout not chased (size 0 beyond LATE_CHASE_EXT_PCT over the pivot, else LATE_BREAKOUT_R), targets scaled."""
    if stage in (3, 4):
        return {"mult": 0.0, "target_scale": 1.0, "behaviour": f"stage_{stage}_no_long", "wait_200ma": False}
    if stage == 1:
        reclaimed = bool(_ok(b.sma200[j]) and float(b.c[j]) > float(b.sma200[j]))
        if tag_arch not in ("C", "E"):
            return {"mult": 0.0, "target_scale": 1.0, "behaviour": "stage_1_needs_spring_or_pocket_pivot", "wait_200ma": not reclaimed}
        return {"mult": STAGE1_RECLAIMED_R if reclaimed else STAGE1_SMALL_R, "target_scale": 1.0, "behaviour": "stage_1_" + ("200ma_reclaimed" if reclaimed else "small_wait_200ma_reclaim"), "wait_200ma": not reclaimed}
    if stage == 2 and early:
        return {"mult": 1.0, "target_scale": 1.0, "behaviour": "early_stage_2_full", "wait_200ma": False}
    if stage == 2:
        if klass == "breakout":
            chase = ext_pct is not None and ext_pct > LATE_CHASE_EXT_PCT
            return {"mult": 0.0 if chase else LATE_BREAKOUT_R, "target_scale": LATE_TARGET_SCALE, "behaviour": "late_stage_2_breakout_" + ("no_chase" if chase else "reduced"), "wait_200ma": False}
        return {"mult": 1.0, "target_scale": LATE_TARGET_SCALE, "behaviour": "late_stage_2_pullback_tighter_targets", "wait_200ma": False}
    return {"mult": 1.0, "target_scale": 1.0, "behaviour": "stage_unknown", "wait_200ma": False}


# ---------------------------------------------------------------------------------------------- 1a / 1d  levels
def _arch_shift(arch: str, atr: float) -> float:
    """ATR shift to take a taxonomy stop (built with its own BUF_ATR) to the owner's 17 Dec buffer: stop_new = stop_old + (old - new) x ATR."""
    import surge_taxonomy as TX
    return (TX.BUF_ATR[arch] - ARCH_BUF[arch]) * atr


def plan_v3(row: dict, b, j: int, desk: str | None, tag: dict | None, m: dict) -> dict:
    """The v3 levels of one row. 1a: Layer 13's stop - STOP_K[desk] x ATR (risk in R held by a smaller notional). 1d: when the row has a setup tag, the tag's own entry / stop / targets
    (stop buffers ARCH_BUF), else Layer 13's with 1a's buffer. Returns the levels, the source and the cap comparison. Nothing is written to the row."""
    atr = float(b.atr14[j])
    entry = float(row["entry_price"])
    l13_stop, l13_t1, l13_t2 = float(row["stop_price"]), row.get("t1_price"), row.get("t2_price")
    live_risk = 100.0 * (entry - l13_stop) / entry
    d = desk or "trend"
    out = {"desk": d, "atr": _r(atr), "entry": _tick(entry), "live_stop": _tick(l13_stop), "live_risk_pct": _r(live_risk), "stop_k_atr": STOP_K[d]}
    stop_1a = _tick(l13_stop - STOP_K[d] * atr) if m.get("stop") != "off" else None
    stop_tag = t1 = t2 = e_tag = None
    src = "l13"
    if m.get("arch") != "off" and tag is not None and tag.get("levels") is not None:
        lv = tag["levels"]
        arch = tag["arch"]
        stop_tag = _tick(lv["stop"] + _arch_shift(arch, atr))
        e_tag, t1, t2 = float(tag["ref"]), lv.get("t1"), lv.get("t2")
        out.update(tag=tag["tag"], arch=arch, tag_ref=_tick(e_tag), tag_stop_basis=lv.get("stop_basis"), tag_buf_atr=ARCH_BUF[arch], tag_actionable=lv.get("actionable"))
    out["stop_1a"], out["stop_tag"] = stop_1a, stop_tag                                 # both candidates are always recorded: the replay chooses the combination (tag | wider | l13)
    stop, e = None, entry
    if stop_tag is not None and STOP_COMBINE == "tag":
        stop, src, e = stop_tag, "tag:" + tag["tag"], e_tag
    elif stop_tag is not None and STOP_COMBINE == "wider" and stop_1a is not None:
        stop, src, e = min(stop_tag, stop_1a), "wider:" + tag["tag"], entry
        t1, t2 = (t1, t2) if t1 else (None, None)
    elif stop_1a is not None:
        stop, src = stop_1a, "l13+k_atr"
        t1, t2 = l13_t1, l13_t2
    if stop is None:
        stop, src, t1, t2 = _tick(l13_stop), "l13", l13_t1, l13_t2
    if t1 is None or float(t1) <= e:                                                   # a tag with no usable T1 (a desk that exits on the trail) keeps Layer 13's T1 beside it, flagged
        out["t1_from"] = "l13" if l13_t1 else None
        t1 = l13_t1 if l13_t1 and float(l13_t1) > e else None
        t2 = l13_t2 if (t2 is None or (t1 and float(t2) <= float(t1))) and l13_t2 else t2
    out.update(source=src, v3_entry=_tick(e), v3_stop=_tick(stop), v3_t1=None if t1 is None else _tick(t1), v3_t2=None if t2 is None else _tick(t2))
    risk = 100.0 * (e - stop) / e if e > stop else None
    out["v3_risk_pct"] = _r(risk)
    out["rr_t1"] = None if (t1 is None or risk is None) else _r((float(t1) - e) / (e - stop))
    out["notional_x"] = None if risk is None or risk <= 0 else _r(live_risk / risk, 3)         # the position (notional) that holds 1R against the live stop, when the stop is this much wider
    return out


def cap_outcomes(plan: dict, hn: str, caps: dict) -> dict:
    """Live cap, the wider stop against it, the size-down factor, and the raised cap per desk: both options recorded so the report can state the rejects each one avoids."""
    cap = caps.get(hn)
    risk = plan.get("v3_risk_pct")
    raised = CAP_RAISED.get(plan.get("desk"), 12.0)
    if risk is None or cap is None:
        return {"live_cap": cap, "over_live_cap": None}
    return {"live_cap": cap, "over_live_cap": bool(risk > cap), "sizedown_factor": _r(min(1.0, cap / risk), 3), "raised_cap": raised, "over_raised_cap": bool(risk > raised)}


# ---------------------------------------------------------------------------------------------- 1a LIVE (owner's order of 17 Dec 22:07 IST, SURGE_V3C_STOP=on, Trend desk only)
LIVE_COUNT: dict = {}


def live_desk(b, j: int, hn: str, caps: dict, stg, early: bool, rs_pct) -> str:
    """The desk of a row, exactly as `annotate` reads it: the primary setup tag's archetype (A / B / E Trend, D Event, C Core); an untagged row is Trend (the 8,408 of 8,425 replayed trades)."""
    import surge_taxonomy as TX
    try:
        tax = TX.assess(b, j, hn, caps, stg, early, rs_pct)
    except Exception as exc:                                                            # noqa: BLE001
        _err("taxonomy_live", "?", hn, exc)
        return "trend"
    tag = None if not tax or not tax["tags"] else tax["tags"][0]
    return DESK_OF_ARCH.get(None if tag is None else tag["arch"]) or "trend"


def widen_levels(lv: dict, b, j: int, hn: str, k: float) -> dict | None:
    """The row's levels with the stop `k` ATR lower, as the replay did it (`variants`, k1.0): entry, T1 and T2 unchanged; the risk, R:R and the ladder rungs (which are multiples of R = entry - stop) re-based on the
    new distance. The basis text carries no 'ATR' (surge_legs reads that word as 'a cap-derived stop'). None when the widened stop is not a valid level."""
    atr = float(b.atr14[j])
    entry, stop0 = float(lv["entry_price"]), float(lv["stop_price"])
    t1, t2 = float(lv["t1_price"]), float(lv["t2_price"])
    stop = _tick(stop0 - k * atr)
    d = _tick(entry - stop)
    if not (atr > 0 and stop > 0 and d > 0 and stop < stop0):
        return None
    out = dict(lv)
    out.update(stop_price=stop, risk_pct=_r(100.0 * d / entry), rr_to_t1=_r((t1 - entry) / d), rr_to_t2=_r((t2 - entry) / d), stop_distance=_r(d), stop_atr=_r(d / atr),
               stop_basis=f"{lv.get('stop_basis')} - {k:g} x buffer (v3c)")
    if lv.get("trail_ladder") is not None:                                                # a structural (Layer 13) row: the ladder is built from R
        import surge_layer13 as L13
        lad = L13.trail_ladder(b, j, entry, d, hn)
        out.update(trail_ladder=lad["steps"], trail_refs=lad["refs"], time_stop_sessions=lad["time_stop_sessions"], trail_plan_text=lad["text"])
    return out


def live_stop(lv: dict | None, b, j: int, hn: str, caps: dict, stg, early: bool, rs_pct, m: dict | None = None) -> tuple[dict | None, dict | None]:
    """SURGE_V3C_STOP=on. (levels, info). Trend-desk rows only: the Layer 13 stop - STOP_K['trend'] x ATR (k = 1.0, the validated value); the live cap reject becomes a size-down (info['sizedown_factor'] =
    min(1, live cap / new risk), applied to the row's size by `live_size`). A row of another desk, or one whose widened stop is invalid, is returned unchanged with info None. Never raises."""
    m = modes() if m is None else m
    if m.get("stop") != "on" or lv is None or any(lv.get(x) is None for x in ("entry_price", "stop_price", "t1_price", "t2_price")):
        return lv, None
    try:
        desk = live_desk(b, j, hn, caps, stg, early, rs_pct)
        if desk != "trend":
            LIVE_COUNT["other_desk"] = LIVE_COUNT.get("other_desk", 0) + 1
            return lv, None
        k = STOP_K["trend"]
        new = widen_levels(lv, b, j, hn, k)
        if new is None:
            LIVE_COUNT["invalid"] = LIVE_COUNT.get("invalid", 0) + 1
            return lv, None
        cap = caps.get(hn)
        risk = float(new["risk_pct"])
        factor = 1.0 if cap is None or risk <= 0 else min(1.0, float(cap) / risk)
        info = {"k_atr": k, "desk": desk, "l13_stop": lv["stop_price"], "l13_risk_pct": lv.get("risk_pct"), "stop": new["stop_price"], "risk_pct": new["risk_pct"], "live_cap": cap,
                "over_live_cap": bool(cap is not None and risk > float(cap)), "l13_over_cap": bool(cap is not None and lv.get("risk_pct") is not None and float(lv["risk_pct"]) > float(cap)),
                "sizedown_factor": _r(factor, 3), "notional_x": _r(float(lv["risk_pct"]) / risk, 3) if risk > 0 and lv.get("risk_pct") else None}
        LIVE_COUNT["applied"] = LIVE_COUNT.get("applied", 0) + 1
        return new, info
    except Exception as exc:                                                            # noqa: BLE001
        _err("live_stop", "?", hn, exc)
        LIVE_COUNT["error"] = LIVE_COUNT.get("error", 0) + 1
        return lv, None


def live_size(mult, info: dict | None):
    """The row's R multiple after the cap size-down: mult x factor, but never taken under the floor (SIZE_FLOOR_R) by this step, and never raised."""
    if info is None or mult is None or not _ok(mult) or float(mult) <= 0:
        return mult
    f = info.get("sizedown_factor")
    if f is None or f >= 1.0:
        return mult
    new = float(mult) * float(f)
    if new < SIZE_FLOOR_R:
        new = min(float(mult), SIZE_FLOOR_R)
    return round(new, 3)


# ---------------------------------------------------------------------------------------------- the per-row annotation
def annotate(row: dict, res: dict, ctx, i: int, hn: str, b, j: int, entry: float, stg, early: bool, rs_pct, caps: dict, live_reject: bool = False, m: dict | None = None) -> dict | None:
    """The v3 shadow record of one surfaced row (or of a row the live risk cap rejected, `live_reject`). Logged compactly and collected; the row is never changed (except card = on)."""
    m = modes() if m is None else m
    if not any_active(m):
        return None
    sym = row["symbol"]
    rec: dict = {"kind": "reject" if live_reject else "row", "symbol": sym, "horizon": hn, "status": row.get("status"), "score": row.get("score"), "tier": row.get("tier"),
                 "live_size_r": row.get("size_multiple"), "stage": stg, "early_stage2": bool(early), "trigger_type": row.get("trigger_type")}
    import surge_taxonomy as TX
    tax = None
    try:
        tax = TX.assess(b, j, hn, caps, stg, early, rs_pct)
    except Exception as exc:                                                            # noqa: BLE001
        _err("taxonomy", sym, hn, exc)
    tag = None if not tax or not tax["tags"] else tax["tags"][0]
    rec["tags"] = [] if not tax else [t["tag"] for t in tax["tags"]]
    rec["primary_tag"] = None if tag is None else tag["tag"]
    arch = None if tag is None else tag["arch"]
    desk = DESK_OF_ARCH.get(arch)
    klass = setup_class(arch, row.get("trigger_type"))
    rec["desk"], rec["class"] = desk or "trend", klass
    if desk == "event" and earn_tag_on():                                                # shadow only: what an Event-desk row is (earnings / other / untagged), for the monthly report
        try:
            gd = _d(b.date[j])
            et = earnings_tag(sym, gd, _d(b.date[j - 1]) if j > 0 else None)
            rec["earnings_tag"] = {**et, "gap_day": gd.isoformat()}
        except Exception as exc:                                                        # noqa: BLE001
            _err("earn_tag", sym, hn, exc)
    try:                                                                                 # 1a + 1d levels and the cap
        if row.get("stop_price") is not None and row.get("entry_price") is not None and (m["stop"] != "off" or m["arch"] != "off"):
            base_row = row
            if row.get("v3c_live"):                                                         # the live stop is already applied to the row: the shadow plan starts from the Layer 13 stop, as validated
                base_row = {**row, "stop_price": row["v3c_live"]["l13_stop"], "risk_pct": row["v3c_live"]["l13_risk_pct"]}
            plan = plan_v3(base_row, b, j, desk, tag, m)
            rec["plan"] = plan
            if m["stop"] != "off":
                rec["cap"] = cap_outcomes(plan, hn, caps)
    except Exception as exc:                                                            # noqa: BLE001
        _err("levels", sym, hn, exc)
    reg_state = ((res.get("regime").detail or {}).get("state") if res.get("regime") is not None else None)
    ext = row.get("extension_pct")
    try:
        if m["regime"] != "off":
            rec["regime"] = regime_rule(reg_state, klass)
        if m["stage"] != "off":
            sr = stage_rule(stg, bool(early), arch, klass, b, j, ext if _ok(ext) else None)
            rec["stage_rule"] = sr
            if sr["target_scale"] != 1.0 and rec.get("plan") and rec["plan"].get("v3_t1") is not None:                          # late Stage 2: tighter targets, shown beside the full ones
                e = rec["plan"]["v3_entry"]
                rec["plan"]["t1_stage_scaled"] = _tick(e + sr["target_scale"] * (rec["plan"]["v3_t1"] - e))
    except Exception as exc:                                                            # noqa: BLE001
        _err("regime_stage", sym, hn, exc)
    dv = None
    try:
        dv = ctx.deliv(sym)
    except Exception:                                                                    # noqa: BLE001
        dv = None
    try:
        if m["l6"] != "off":
            l6 = l6_shadow(res, b, j, dv)
            if l6 is not None:
                c0, c1 = conviction_with_l6(res, hn, l6["live"]), conviction_with_l6(res, hn, l6["v3"])
                l6["conviction_delta_pts"] = None if c0 is None or c1 is None else _r(c1 - c0, 2)
                rec["l6"] = l6
    except Exception as exc:                                                            # noqa: BLE001
        _err("l6", sym, hn, exc)
    try:
        if m["arm"] != "off" and row.get("arming_criteria_detail"):
            det = row["arming_criteria_detail"]
            met = int(sum(bool(v) for v in det.values()))
            rsp = (row.get("arming_values") or {}).get("rs_percentile")
            armed = bool(det.get("pivot_proximity") and met >= ARM_MIN and _ok(rsp) and rsp >= ARM_RS_MIN)
            rec["arm"] = {"live_state": row.get("setup_state"), "met": met, "rs_percentile": rsp, "armed_v3": armed, "score": _r(met + (float(rsp) / 100.0 if _ok(rsp) else 0.0), 2),
                          "failed": [k for k, v in det.items() if not v]}
    except Exception as exc:                                                            # noqa: BLE001
        _err("arm", sym, hn, exc)
    try:
        if m["conf"] != "off" or m["feat"] != "off":
            import surge_confluence as C
            import surge_l10 as L10
            import surge_l11 as L11
            ix = getattr(getattr(ctx, "data", None), "index_close", None)
            l10 = L10.assess(b, j, ix)
            l11 = L11.assess(b, j, entry)
            vr = float(b.relvol20[j]) if _ok(b.relvol20[j]) else None
            con = C.assess(C.readings(res, row, {"parts": l10["parts"]}, {"parts": l11["parts"]}, tax, vr))
            if m["conf"] != "off":
                rec["conf"] = {"score": con.get("score"), "n_agree": con["n_agree"], "n_known": con["n_known"], "adjusted": {str(int(w)): C.adjusted(row.get("score"), con.get("score"), w) for w in CONF_WEIGHTS}}
    except Exception as exc:                                                            # noqa: BLE001
        _err("conf", sym, hn, exc)
    try:
        if m["feat"] != "off":
            rec["features"] = features(b, j, dv, getattr(getattr(ctx, "data", None), "index_close", None))
    except Exception as exc:                                                            # noqa: BLE001
        _err("feat", sym, hn, exc)
    try:
        if m["vsa"] != "off":
            rec["vsa"] = vsa_defer(b, j)
    except Exception as exc:                                                            # noqa: BLE001
        _err("vsa", sym, hn, exc)
    try:
        if m["card"] != "off":
            txt = (row.get("trail_plan") or "")
            rec["card_text"] = txt.replace(CARD_OLD, CARD_NEW) if CARD_OLD in txt else None
            if m["card"] == "on" and rec["card_text"]:                                    # the only live effect in this module: an explicit order of the owner's, never implied by the master
                row["trail_plan"] = rec["card_text"]
                if isinstance(row.get("trail_plan_text"), str):
                    row["trail_plan_text"] = rec["card_text"]
    except Exception as exc:                                                            # noqa: BLE001
        _err("card", sym, hn, exc)
    _put(rec)
    return rec


def _err(what: str, sym: str, hn: str, exc: Exception) -> None:
    log.error("%sERROR|%s %s/%s %s: %s", LOG_PREFIX, what, sym, hn, type(exc).__name__, str(exc)[:200])


# ---------------------------------------------------------------------------------------------- the live stop's daily monitor (owner's week-1 monitoring plan)
# ---------------------------------------------------------------------------------------------- earnings tag on the Event desk (owner ruling 5, R-99; SHADOW ONLY, reported monthly)
EVENT_TAG_TABLE = "surge_event_tag"
EVENT_TAG_DDL = f"""
create table if not exists {EVENT_TAG_TABLE} (
    as_of date not null, symbol text not null, horizon text not null, earnings_tag text not null, event_date date, gap_day date not null,
    status text, score real, entry_price real, stop_price real, created_at timestamptz not null default now(), primary key (as_of, symbol, horizon));
alter table {EVENT_TAG_TABLE} enable row level security;"""
EVENT_DATES: dict = {}                                                                   # symbol -> {"results": [date], "other": [date]}; loaded once per report by load_events


def earn_tag_on() -> bool:
    """SURGE_V3C_EARNTAG (on | off, default on): the tag is only ever computed while the master is shadow, and only for Event-desk rows. It changes nothing on a row."""
    return (os.environ.get("SURGE_V3C_EARNTAG", "on") or "on").strip().lower() != "off"


def load_events(conn) -> int:
    """results / other board-event dates of the last 60 days per symbol from events_calendar. Never raises (an empty map = every Event row is untagged-unknown)."""
    EVENT_DATES.clear()
    if conn is None or not earn_tag_on() or not any_active():
        return 0
    try:
        with conn.cursor() as cur:
            cur.execute("select symbol, event_date, event_type from events_calendar where event_date >= current_date - 60")
            n = 0
            for sym, d, et in cur.fetchall():
                EVENT_DATES.setdefault(sym, {"results": [], "other": []})["results" if et == "results" else "other"].append(d)
                n += 1
        return n
    except Exception as exc:                                                            # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                                # noqa: BLE001
            pass
        log.error("%sERROR|events not loaded for the earnings tag: %s: %s", LOG_PREFIX, type(exc).__name__, str(exc)[:200])
        return 0


def earnings_tag(sym: str, gap_day, prev_day) -> dict:
    """The study's rule: `earnings` = a results event dated on the gap day or the trading day before it; `other` = no results event but another board event within 3 calendar days; else `untagged`.
    `unknown` when the symbol has no event rows at all in the window (the calendar may simply not cover it) - reported separately, never counted as untagged."""
    ev = EVENT_DATES.get(sym)
    if not ev:
        return {"tag": "unknown", "event_date": None}
    for d in ev["results"]:
        if d == gap_day or d == prev_day:
            return {"tag": "earnings", "event_date": d.isoformat()}
    for d in ev["other"]:
        if abs((d - gap_day).days) <= 3:
            return {"tag": "other", "event_date": d.isoformat()}
    return {"tag": "untagged", "event_date": None}


def _d(x):
    try:
        return x.astype("datetime64[D]").astype(object)
    except AttributeError:
        return x


def persist_event_tags(conn, out: dict) -> int:
    """One row per (as_of, symbol, horizon) for every surfaced Event-desk row of this report, self-creating. Never raises into the report."""
    rows = [(k, r) for k, r in COLLECT.items() if k[2] == "row" and r.get("earnings_tag")]
    if not rows:                                                                        # a day with no Event-desk row is a result, not a failure: say so, so the log can tell the two apart
        if earn_tag_on() and any_active():
            log.info("%sEARN|SUMMARY|%s", LOG_PREFIX, json.dumps({"as_of": out.get("as_of"), "event_desk_rows_tagged": 0, "symbols_with_events_loaded": len(EVENT_DATES)}, separators=(",", ":")))
        return 0
    n = 0
    for k, r in rows:
        et = r["earnings_tag"]
        log.info("%sEARN|%s", LOG_PREFIX, json.dumps({"symbol": r["symbol"], "horizon": r["horizon"], "tag": et["tag"], "event_date": et["event_date"], "gap_day": et["gap_day"], "status": r.get("status")}, separators=(",", ":")))
    try:
        if conn is not None and out.get("as_of"):
            with conn.cursor() as cur:
                cur.execute(EVENT_TAG_DDL)
                for k, r in rows:
                    et = r["earnings_tag"]
                    pl = r.get("plan") or {}
                    cur.execute(f"""insert into {EVENT_TAG_TABLE} (as_of, symbol, horizon, earnings_tag, event_date, gap_day, status, score, entry_price, stop_price) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                    on conflict (as_of, symbol, horizon) do update set earnings_tag = excluded.earnings_tag, event_date = excluded.event_date, gap_day = excluded.gap_day, status = excluded.status,
                                    score = excluded.score, entry_price = excluded.entry_price, stop_price = excluded.stop_price, created_at = now()""",
                                (out["as_of"], r["symbol"], r["horizon"], et["tag"], et["event_date"], et["gap_day"], r.get("status"), r.get("score"), pl.get("v3_entry"), pl.get("v3_stop")))
                    n += 1
            conn.commit()
    except Exception as exc:                                                            # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                                # noqa: BLE001
            pass
        log.error("%sERROR|event tags not stored: %s: %s", LOG_PREFIX, type(exc).__name__, str(exc)[:200])
    return n


MON_TABLE = "surge_v3c_monitor"
MON_DDL = f"""
create table if not exists {MON_TABLE} (
    as_of      date not null,
    horizon    text not null,
    stats      jsonb not null,
    created_at timestamptz not null default now(),
    primary key (as_of, horizon)
);
alter table {MON_TABLE} enable row level security;
"""


def live_stats(out: dict) -> dict:
    """Per horizon, from the rows the report finally lists (ready, Core watchlist, background): how many carry the live stop, the risk distance before / after, the cap rejects avoided (rows the Layer 13 stop
    would have had rejected today), the size-down, the notional ratio, and the heat (sum of the R multiples). Pure."""
    res = {}
    for hn, h in (out.get("horizons") or {}).items():
        rows = [("ready", r) for r in (h.get("ready") or [])] + [("watchlist", r) for r in (h.get("watchlist") or [])] + [("background", r) for r in (h.get("background") or [])]
        live = [(t, r) for t, r in rows if r.get("v3c_live")]

        def med(xs):
            xs = [float(x) for x in xs if x is not None]
            return _r(float(np.median(xs)), 2) if xs else None
        L = [r["v3c_live"] for _, r in live]
        res[hn] = {"rows": len(rows), "live_rows": len(live), "not_trend_or_invalid": len(rows) - len(live), "ready": sum(1 for t, _ in rows if t == "ready"), "ready_live": sum(1 for t, _ in live if t == "ready"),
                   "median_risk_pct_l13": med([x.get("l13_risk_pct") for x in L]), "median_risk_pct_live": med([x.get("risk_pct") for x in L]), "median_notional_x": med([x.get("notional_x") for x in L]),
                   "cap_rejects_avoided": sum(1 for x in L if x.get("l13_over_cap")), "over_live_cap_sized_down": sum(1 for x in L if x.get("over_live_cap")),
                   "mean_sizedown_factor": _r(float(np.mean([x["sizedown_factor"] for x in L])), 3) if L else None,
                   "heat_r_ready": _r(sum(float(r.get("size_multiple") or 0) for t, r in rows if t == "ready"), 2), "heat_r_all": _r(sum(float(r.get("size_multiple") or 0) for _, r in rows), 2),
                   "heat_r_ready_before_sizedown": _r(sum(float((r.get("v3c_live") or {}).get("size_before") or r.get("size_multiple") or 0) for t, r in rows if t == "ready"), 2)}
    res["_counts"] = dict(LIVE_COUNT)
    return res


def live_monitor(conn, out: dict) -> dict | None:
    """Log `SURGE|V3C|LIVE|{...}` and keep one row per (as_of, horizon) in surge_v3c_monitor (self-creating), only while SURGE_V3C_STOP=on. Never raises into the report."""
    if modes().get("stop") != "on":
        return None
    st = live_stats(out)
    log.info("%sLIVE|%s", LOG_PREFIX, json.dumps({"as_of": out.get("as_of"), **st}, sort_keys=True, separators=(",", ":"), default=str))
    try:
        if conn is not None and out.get("as_of"):
            with conn.cursor() as cur:
                cur.execute(MON_DDL)
                for hn, v in st.items():
                    if hn.startswith("_"):
                        continue
                    cur.execute(f"insert into {MON_TABLE} (as_of, horizon, stats) values (%s,%s,%s) on conflict (as_of, horizon) do update set stats = excluded.stats, created_at = now()", (out["as_of"], hn, json.dumps(v)))
            conn.commit()
    except Exception as exc:                                                            # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                                # noqa: BLE001
            pass
        log.error("%sERROR|live monitor not stored: %s: %s", LOG_PREFIX, type(exc).__name__, str(exc)[:200])
    return st


# ---------------------------------------------------------------------------------------------- the day's batch step: allocation, final size, the summary line
def _thirds(n: int, rank: int) -> int:
    """0 top third, 1 middle, 2 bottom (rank 0 = the best)."""
    return min(2, (3 * rank) // max(n, 1))


def finish(out: dict, m: dict | None = None) -> dict | None:
    """After the report: conviction thirds (1f), the final v3 size per row (alloc x regime x stage x the cap size-down, floored), the day's summary. Never touches `out`."""
    m = modes() if m is None else m
    if not any_active(m) or not COLLECT:
        return None
    if out.get("horizons"):                                                              # keep only the rows the report finally lists (a row later skipped as exhausted / invalid is not a v3 row)
        final = {(hn, r["symbol"]) for hn, h in out["horizons"].items() for r in (h.get("ready") or []) + (h.get("watchlist") or [])}
        for key in [k for k in COLLECT if k[2] == "row" and (k[0], k[1]) not in final]:
            del COLLECT[key]
    rows_by_h: dict = {}
    for (hn, sym, kind), rec in COLLECT.items():
        if kind == "row":
            rows_by_h.setdefault(hn, []).append(rec)
    summ: dict = {"rows": 0, "rejects_rescued": 0}
    for hn, recs in rows_by_h.items():
        ranked = sorted(recs, key=lambda r: -(r.get("score") or 0.0))
        n = len(ranked)
        for rank, r in enumerate(ranked):
            third = _thirds(n, rank)
            if m["alloc"] != "off":
                a = ALLOC_R[third]
                r["alloc"] = {"third": third + 1, "rank": rank + 1, "n": n, "r": 0.0 if r.get("status") == "watchlist" and third == 2 else a, "base_r": a}
            size = (r["alloc"]["r"] if "alloc" in r else 1.0)
            for key, f in (("regime", lambda z: z["mult"]), ("stage_rule", lambda z: z["mult"])):
                if key in r:
                    size *= f(r[key])
            if "cap" in r and r["cap"].get("sizedown_factor") is not None:
                size *= r["cap"]["sizedown_factor"]
            r["v3_size_r"] = 0.0 if size <= 0 else _r(max(size, SIZE_FLOOR_R), 3)
            r["v3_size_r_alt_riskoff"] = None
            if "regime" in r and r["regime"].get("state") == "risk_off" and r["regime"]["alt_mult"] != r["regime"]["mult"]:
                s2 = (r["alloc"]["r"] if "alloc" in r else 1.0) * r["regime"]["alt_mult"] * (r["stage_rule"]["mult"] if "stage_rule" in r else 1.0)
                r["v3_size_r_alt_riskoff"] = 0.0 if s2 <= 0 else _r(max(s2, SIZE_FLOOR_R), 3)
            if m["conf"] != "off" and "conf" in r:
                adj = {w: v for w, v in r["conf"]["adjusted"].items()}
                r["conf"]["rank_by"] = {w: sum(1 for x in ranked if (x.get("conf") or {}).get("adjusted", {}).get(w, -1) > (v or 0)) + 1 for w, v in adj.items() if v is not None}
            summ["rows"] += 1
    rej = [r for (hn, s, k), r in COLLECT.items() if k == "reject"]
    summ["rejects_rescued"] = len(rej)
    allr = [r for (hn, s, k), r in COLLECT.items() if k == "row"] + rej
    cp = [r["cap"] for r in allr if r.get("cap") and r["cap"].get("over_live_cap") is not None]
    summ["cap"] = {"n": len(cp), "over_live_cap": sum(1 for c in cp if c["over_live_cap"]), "over_raised_cap": sum(1 for c in cp if c.get("over_raised_cap"))}
    summ["by_regime"] = _count(allr, lambda r: (r.get("regime") or {}).get("state"))
    summ["by_stage_behaviour"] = _count(allr, lambda r: (r.get("stage_rule") or {}).get("behaviour"))
    summ["by_tag"] = _count(allr, lambda r: r.get("primary_tag"))
    summ["size_zero"] = sum(1 for r in allr if r.get("v3_size_r") == 0.0)
    summ["armed_v3"] = sum(1 for r in allr if (r.get("arm") or {}).get("armed_v3"))
    summ["vsa_deferred"] = sum(1 for r in allr if (r.get("vsa") or {}).get("deferred"))
    summ["modes"] = {k: v for k, v in m.items() if v != "off"}
    log.info("%sSUMMARY|%s", LOG_PREFIX, json.dumps(summ, sort_keys=True, separators=(",", ":"), default=str))
    if os.environ.get("SURGE_V3C_LOG_ROWS", "on").strip().lower() != "off":
        for r in allr:
            log.info("%sROW|%s", LOG_PREFIX, json.dumps(compact(r), sort_keys=True, separators=(",", ":"), default=str))
    return summ


def _count(recs, key) -> dict:
    d: dict = {}
    for r in recs:
        k = key(r)
        if k is not None:
            d[k] = d.get(k, 0) + 1
    return d


def compact(r: dict) -> dict:
    """The one-line shape of a record for the log (the collector keeps the full record)."""
    p = r.get("plan") or {}
    return {"s": r["symbol"], "h": r["horizon"], "k": r["kind"], "tag": r.get("primary_tag"), "desk": r.get("desk"), "src": p.get("source"), "e": p.get("v3_entry"), "stop": p.get("v3_stop"),
            "t1": p.get("v3_t1"), "t2": p.get("v3_t2"), "risk": p.get("v3_risk_pct"), "live_risk": p.get("live_risk_pct"), "nx": p.get("notional_x"), "reg": (r.get("regime") or {}).get("state"),
            "stg": (r.get("stage_rule") or {}).get("behaviour"), "third": (r.get("alloc") or {}).get("third"), "size": r.get("v3_size_r"), "live_size": r.get("live_size_r"),
            "armed": (r.get("arm") or {}).get("armed_v3"), "vsa": (r.get("vsa") or {}).get("deferred"), "l6d": (r.get("l6") or {}).get("delta")}

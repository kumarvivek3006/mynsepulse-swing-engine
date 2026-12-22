"""
surge_report.py — SURGE OPPORTUNITIES production report (owner's order of 6 Dec 2026, 11:51 IST). "What passes the available layers right now?" — as opposed to
surge_study.py, which asks "does each layer predict forward returns?" and is untouched.

Runs layers 1-9 on the latest stored daily bar (end of day, stored tables only: no live quotes, no Upstox token) for each of the three horizons, scores the funnel with the
contract's conviction (weighted mean renormalised over the layers that scored, coverage reported), assigns tiers, then applies the PHASE 1 simplified entry / stop / target
rules until layers 12-13 exist. Layers 10-13 are not built: price_action and entry_refinement carry weight but have no score (coverage says so); entry_timing and risk_trail are
replaced by the Phase 1 rules below and flagged as such on every candidate.

Eligibility after the quality gate (stated, not hidden): coverage >= SURGE_MIN_COVERAGE; Weinstein stage 2 for near and medium, stage 1 or 2 for long (the stage layer's own
stated horizon rule); top half of the day's candidates by conviction (the contract's tiers A/B/C). Trigger status (Phase 1 entry):
  ready          a close above the prior 52-week high on volume > 1.5x the 50-day average inside the last 5 sessions, and price still at or above that level
  watchlist      price within 3% of the 52-week high, or the relative-strength rank at a 6-month high, no breakout yet
  not_actionable everything else that passed layers 1-9 (counted only), and anything whose risk would exceed 8%
Phase 1 levels: stop = the closer of the lowest low of the last N bars and entry - N x ATR14 (by horizon); T1 / T2 = entry + 2 / 3 x the stop distance. Layer 13 (surge_layer13.py, SURGE_L13_MODE off | shadow | on, default on, 6 Dec 14:28 IST)
replaces them with structural levels (stop under the breakout pivot / swing low, targets measured to resistance, R-ladder trail); Phase 1 stays beside them on every row and is the fallback, counted.

Output: JSON in engine_settings (key surge_report) and `SURGE|REPORT|` log lines. Writes nothing else; publishes nothing; no signal row, no whitelist.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import numpy as np

import surge_core as S
import surge_arming as AR
import surge_exhaustion as EX
import surge_range as RG
import surge_trigger_types as TT
import surge_layer13 as L13
import surge_layers_a as LA
import surge_p0_size as SZ                                                          # D2 shadow (SURGE_P0_SIZINGV2): log lines only
import surge_v3 as V3
import surge_taglv as TL                                                           # R-119 item 5: setup tags drive the row's stop / targets (SURGE_TAG_LEVELS off | shadow | on; default off)
import surge_v3_hooks as V3H
import surge_v3c as V3C                                                             # v3 COMPLETE (17 Dec): the diagnosed logic gaps in SHADOW (SURGE_V3C off | shadow; default off = the report without this module)
import surge_levels as LV                                                          # Item 9a: original vs current levels (SURGE_V3_LEVELS; off = 2c5b677)
import surge_shadow_store  # noqa: F401  (installs the capture handler only when SURGE_P0_PERSIST=on)
import surge_p0 as P0                                                              # D1 shadow (SURGE_P0_HARDZERO): passive notes and log lines only, no live effect
import surge_coil as COIL                                                           # COILING state + richer accumulation ingredients (SURGE_V3_COILING: off | shadow | on; unset = shadow when the master is on)
import surge_triage as TRI                                                          # R-75..78: Core / Background / Skipped (SURGE_TRIAGE: off | shadow | on; off = the report without this module)
import surge_legs as LEGS                                                           # R-72: pre-entry validity per trigger leg (SURGE_INVALID_GATE: off | shadow | on; off = the report without this module)
import surge_rework as RW                                                           # R-125 conviction rework (SURGE_REWORK: off | shadow | on; default off = the report without this module)
import surge_r125 as R25                                                            # R-125 sequence-gap fixes: regime sizing, exhaustion deferral, actionable tier (each off | shadow | on; default off = the report without this module)
import surge_tags_v2 as TV2                                                           # R-127 setup tags v2 (SURGE_TAGS_V2: off | shadow; default off = the report without this module)
import surge_d1_live as D1L                                                         # D1-LIVE conversions (SURGE_P0_D1_LIVE and per-conversion switches; all OFF by default; owner's approval needed to switch)

log = logging.getLogger("surge.report")
KEY = "surge_report"
LOG_PREFIX = S.LOG_PREFIX + "REPORT|"

def layer_technical_gated(ctx, sym, i, horizon):
    """Layer 9 with the exhaustion gate's three hard triggers applied (owner's order of 6 Dec 16:17 IST): RSI above the horizon limit, price over-extended, or a bearish RSI divergence
    -> technical score 0. A wrapper, so LA.layer_technical (and the layer study that calls it) is untouched. The original score stays in detail.score_before_exhaustion."""
    r = LA.layer_technical(ctx, sym, i, horizon)
    if EXH_MODE != "on" or r.score is None:
        return r
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    trig = EX.assess(b, j, horizon)["layer9_triggers"]
    if not trig:
        return r
    return dataclasses.replace(r, score=0.0, reason=f"exhausted ({', '.join(trig)}): " + r.reason, detail={**r.detail, "exhaustion_zeroed": trig, "score_before_exhaustion": round(float(r.score), 1)})


LAYER_FNS = {"regime": LA.layer_regime, "sector": LA.layer_sector, "fundamental": LA.layer_fundamental, "quality": LA.layer_quality, "rs": LA.layer_rs,
             "accumulation": LA.layer_accumulation, "smart_money": LA.layer_smart_money, "stage": LA.layer_stage, "technical": layer_technical_gated}
BUILT = list(LAYER_FNS)
SCORERS = [n for n in BUILT if n != "quality"]


def apply_v3_modes() -> dict:
    """Phase 1 (SURGE_V3_PHASE1): register Layers 10 / 11 in the funnel ONLY when their component resolves to `on` (shadow and off leave the nine live layers exactly as they were). Called at import and
    at the start of every compute(), so a switch flipped between runs (tests, the shadow-vs-live diff) takes effect. Returns the component modes."""
    global BUILT, SCORERS
    m = V3H.modes()
    for name, comp, mod, fn in (("price_action", "l10", "surge_l10", "layer_price_action"), ("entry_refinement", "l11", "surge_l11", "layer_entry_refinement")):
        if m[comp] == "on":
            LAYER_FNS[name] = getattr(__import__(mod), fn)
        else:
            LAYER_FNS.pop(name, None)
    for name, comp, fn in (("pattern", "patterns", "layer_pattern"), ("volfeat", "volfeat", "layer_volfeat")):       # R-119 optional layers: only by their OWN switch (never the master)
        if V3.resolve(comp) == "on":
            import surge_patterns as SPAT
            LAYER_FNS[name] = getattr(SPAT, fn)
        else:
            LAYER_FNS.pop(name, None)
    if V3.resolve("fundpit") == "on":                                                                                   # R-119 item 2: Layer 3 from point-in-time filings (own switch only; default off keeps layer_fundamental)
        import fundamentals_pit as FP
        LAYER_FNS["fundamental"] = FP.layer_fundamental_pit
    else:
        LAYER_FNS["fundamental"] = LA.layer_fundamental
    BUILT = list(LAYER_FNS)
    SCORERS = [n for n in BUILT if n != "quality"]
    return m


apply_v3_modes()

READY_VOL = float(os.environ.get("SURGE_READY_VOL", "1.5"))
READY_LOOK = int(os.environ.get("SURGE_READY_LOOK", "5"))
NEAR_HIGH_PCT = float(os.environ.get("SURGE_WATCH_NEAR_HIGH_PCT", "3.0"))
RS_HIGH_WINDOW = int(os.environ.get("SURGE_WATCH_RS_WINDOW", "126"))
SWING_LOOK = int(os.environ.get("SURGE_STOP_SWING_BARS", "5"))
# Horizon-specific stop width and risk cap (owner's order of 6 Dec 12:29 IST, replacing the single 2.5 ATR / 8% / T1 = 2 ATR rule). Targets are multiples of the stop distance, so every
# card is at least 2:1 to T1 by construction.
STOP_ATR = {"near": float(os.environ.get("SURGE_STOP_ATR_NEAR", "1.5")), "medium": float(os.environ.get("SURGE_STOP_ATR_MEDIUM", "2.0")), "long": float(os.environ.get("SURGE_STOP_ATR_LONG", "2.5"))}
RISK_CAP = {"near": float(os.environ.get("SURGE_RISK_CAP_NEAR", "6")), "medium": float(os.environ.get("SURGE_RISK_CAP_MEDIUM", "7")), "long": float(os.environ.get("SURGE_RISK_CAP_LONG", "8"))}
T1_R = float(os.environ.get("SURGE_T1_R", "2"))
T2_R = float(os.environ.get("SURGE_T2_R", "3"))
CAP_REJECTS_MAX = 120
# Layer 13 (risk and auto-trail, owner's order of 6 Dec 14:28 IST): off = Phase 1 mechanical levels only; shadow = Phase 1 levels on the row, structural ones beside them under `l13`; on = structural levels
# on the row (Phase 1 beside them under `phase1_levels`). A symbol layer 13 cannot level falls back to Phase 1 and is counted (counts.l13_fallback), never silently.
L13_MODE = os.environ.get("SURGE_L13_MODE", "on").strip().lower()
if L13_MODE not in ("off", "shadow", "on"):
    log.error("SURGE_L13_MODE=%r is not off|shadow|on; using off", L13_MODE)
    L13_MODE = "off"
# Arming sub-layer (owner's order of 6 Dec 14:57 IST): sorts every surfaced candidate into armed / watching / watchlist (not broken out) or fresh / late (broken out). Additive row fields only; `status` stays
# ready / watchlist. An ARMED row's entry is its buy-stop, pivot + 0.25%, and its stop and targets are computed from that entry. off = no classification, entries as before.
ARM_MODE = os.environ.get("SURGE_ARM_MODE", "on").strip().lower()
if ARM_MODE not in ("on", "off"):
    log.error("SURGE_ARM_MODE=%r is not on|off; using off", ARM_MODE)
    ARM_MODE = "off"
# Exhaustion gate (sub-layer 10.5, owner's order of 6 Dec 16:17 IST): on = hard block (a fresh or armed candidate that fails it leaves READY / ARMED and is listed under skipped_exhausted; layer 9 technical score
# is zeroed on RSI / extension / divergence); shadow = the fields on every row, nothing blocked, nothing zeroed; off = nothing. The thresholds are the order's, not calibrated (surge_exhaustion.py).
EXH_MODE = os.environ.get("SURGE_EXH_MODE", "on").strip().lower()
if EXH_MODE not in ("on", "shadow", "off"):
    log.error("SURGE_EXH_MODE=%r is not on|shadow|off; using off", EXH_MODE)
    EXH_MODE = "off"
# Range-aware triggers and the hard exhaustion block (owner's order of 7 Dec 2026, evening; surge_trigger_types.py): on = an un-broken candidate gets the trigger that fits its 52-week range position
# (reclaim 200MA / break of base high / pullback to 20EMA; 95-100 has none) with entry, stop and targets recomputed from it, and any READY / LATE / ARMED / WATCHING / WATCHLIST row that fails the exhaustion
# gate (while SURGE_EXH_MODE=on) moves to EXCLUDED with its reasons; shadow = the fields only, nothing moved; off = the funnel as before.
TT_MODE = TT.MODE
if TT_MODE not in ("on", "shadow", "off"):
    log.error("SURGE_TRIGTYPE_MODE=%r is not on|shadow|off; using off", TT_MODE)
    TT_MODE = "off"
STAGE_OK = {"near": (2,), "medium": (2,), "long": (1, 2)}
TRAIL_PLAN = "At +2R move to breakeven+0.5R; at +3R trail 20EMA; at +5R trail 10EMA"
MAX_ROWS = int(os.environ.get("SURGE_REPORT_MAX_ROWS", "100"))            # per horizon and status (60 until 12 Dec 19:40 IST, raised to 100 by the owner, R-46); the counts are always complete
STALE_DAYS = 4


def _r(x, nd=2):
    try:
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _ordinal(x: float) -> str:
    n = int(round(x))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


# ---------------------------------------------------------------------------------------------- Phase 1 entry / levels (pure; unit tested)
def classify(b, j: int, rs_hist=None) -> dict:
    """Trigger status on bar j. rs_hist: the symbol's relative-strength percentile over the last RS_HIGH_WINDOW+1 sessions ending at j (or None)."""
    breakout = None
    for k in range(max(1, j - READY_LOOK + 1), j + 1):
        prior_high, rv = b.high52[k - 1], b.relvol[k]
        if np.isnan(prior_high) or np.isnan(rv):
            continue
        if b.c[k] > prior_high and rv > READY_VOL:
            breakout = {"bar": k, "pivot": float(prior_high), "relvol": float(rv)}          # the latest qualifying bar wins
    if breakout is not None and b.c[j] >= breakout["pivot"]:
        return {"status": "ready", **breakout, "sessions_ago": j - breakout["bar"]}
    h52 = b.high52[j]
    near = bool(not np.isnan(h52) and h52 > 0 and b.c[j] >= (1.0 - NEAR_HIGH_PCT / 100.0) * h52)
    rs_high = False
    if rs_hist is not None:
        x = np.asarray(rs_hist, float)
        if np.isfinite(x).sum() >= RS_HIGH_WINDOW // 2 and np.isfinite(x[-1]):
            rs_high = bool(x[-1] >= np.nanmax(x))
    if near or rs_high:
        return {"status": "watchlist", "near_high": near, "rs_6m_high": rs_high, "pct_below_52w_high": _r((1.0 - b.c[j] / h52) * 100.0) if not np.isnan(h52) and h52 > 0 else None,
                "failed_breakout": breakout is not None}
    return {"status": "not_actionable"}


def levels(b, j: int, entry: float, horizon: str = "long") -> dict | None:
    """Stop / targets from the entry. Stop = the closer of the lowest low of the last SWING_LOOK bars and entry - STOP_ATR[horizon] x ATR14; T1 / T2 = entry + 2 / 3 x the stop distance.
    None when ATR is unavailable or the stop would not sit below the entry."""
    atr = b.atr14[j]
    if np.isnan(atr) or atr <= 0 or entry <= 0:
        return None
    mult = STOP_ATR[horizon]
    swing = float(np.min(b.l[max(0, j - SWING_LOOK + 1):j + 1]))
    atr_stop = entry - mult * atr
    stop = max(swing, atr_stop) if swing < entry else atr_stop                    # "whichever is closer" to the entry
    if stop >= entry:
        return None
    basis = f"{SWING_LOOK}-bar low" if (swing < entry and swing >= atr_stop) else f"{mult:g} x ATR"
    entry, stop = _tick(entry), _tick(stop)
    d = _tick(entry - stop)                                                       # stop_d, a whole number of ticks
    if d <= 0:
        return None
    t1, t2 = _tick(entry + T1_R * d), _tick(entry + T2_R * d)
    return {"entry_price": entry, "stop_price": stop, "t1_price": t1, "t2_price": t2, "risk_pct": _r(100.0 * d / entry), "rr_to_t1": _r((t1 - entry) / d), "rr_to_t2": _r((t2 - entry) / d),
            "stop_distance": _r(d), "stop_atr": _r(d / atr), "t1_pct": _r(100.0 * (t1 - entry) / entry), "t2_pct": _r(100.0 * (t2 - entry) / entry), "atr14": _r(atr), "stop_basis": basis}


def levels_for(b, j: int, entry: float, hn: str, trig: dict) -> tuple[dict | None, dict]:
    """The levels a row carries under the current layer-13 mode, plus a small report (method, phase1 levels, structural levels, fallback reason). None when Phase 1 has no levels (no ATR / stop)."""
    p1 = levels(b, j, entry, hn)
    info = {"method": "phase1_mechanical", "phase1": p1, "l13": None, "fallback": None}
    if p1 is None or L13_MODE == "off":
        return p1, info
    try:
        l13 = L13.risk_and_trail(b, j, entry, hn, trig, STOP_ATR[hn])
    except Exception as exc:                                                       # noqa: BLE001
        log.exception("layer 13 failed for a candidate; Phase 1 levels used")
        l13, info["fallback"] = None, f"error: {type(exc).__name__}"
    info["l13"] = l13
    if l13 is None:
        info["fallback"] = info["fallback"] or "no_structural_levels"
        return p1, info
    if L13_MODE == "on":
        info["method"] = "structural"
        return l13, info
    return p1, info


def late_entry_fields(trig: dict, lv: dict) -> dict:
    """Display-only age of a ready setup (owner's review of 6 Dec): the broken level, sessions since the breakout bar, and how far the entry sits above that level. Nothing here gates anything."""
    if trig.get("status") != "ready" or trig.get("pivot") is None:
        return {"breakout_pivot": None, "sessions_since_breakout": None, "extension_pct": None}
    return {"breakout_pivot": _r(trig["pivot"]), "sessions_since_breakout": int(trig["sessions_ago"]), "extension_pct": _r(100.0 * (lv["entry_price"] / trig["pivot"] - 1.0))}


def late_card(b, j: int, trig: dict, lv: dict, zone, hn: str, tf: dict) -> tuple[dict, str, dict]:
    """A LATE row (SURGE_V3_LATE, owner's order of 15 Dec 01:24 IST, the MINDACORP case) must never offer a fill. The engine used to emit `Trigger confirmed: <day> close. Fill at: <next day> open (estimate)` for every
    row whose status is `ready`, LATE ones included, next to the card's own "Late entry ... wait for a pullback". Here a LATE row says what it is: the breakout level, where the close is against it, and the pullback
    zone, with NO estimated fill. `late_plan` (additive) carries the levels that apply IF price pulls back to the zone: entry at the zone's upper edge (a retest of the broken level), the funnel's own levels_for at that
    entry. The row's own entry / stop / T1 / T2 are untouched (they are the breakout-day levels; Item 9a). Returns (trigger/fill fields, trigger text, extra row fields)."""
    pivot, close = float(trig["pivot"]), float(b.c[j])
    ext = 100.0 * (close / pivot - 1.0)
    age = int(trig.get("sessions_ago") or 0)
    lo, hi = float(zone[0]), float(zone[1])
    when = "today" if age == 0 else f"{age} session(s) ago"
    text = (f"No entry at this price: the 52-week high {_px(pivot)} broke {when} on {float(trig['relvol']):.1f}x volume and the close {_px(close)} is {ext:+.1f}% above it. "
            f"Wait for a pullback to {_px(lo)} to {_px(hi)}, or skip. No fill at the open is offered.")
    out = dict(tf)
    out.update(fill_status="elapsed", fill_estimate="elapsed", estimated_fill=None, fill_price_estimate=None, fill_date=None,
               trigger_label=f"Broke the 52-week high of ₹{_px(pivot)} ({ext:+.1f}% above it at the close): not an entry",
               fill_label=f"No fill offered: wait for a pullback to ₹{_px(lo)} to ₹{_px(hi)}, or skip")
    plan = {"zone": [_r(lo), _r(hi)], "breakout_level": _r(pivot), "close": _r(close), "extension_pct": _r(ext), "sessions_since_breakout": age, "entry_if_pullback": _r(hi), "stop": None, "t1": None, "t2": None,
            "risk_pct": None, "rr_to_t1": None, "within_risk_cap": None, "note": "applies only if price pulls back to the zone; skip if it does not"}
    try:
        lv2, _ = levels_for(b, j, hi, hn, trig)
        if lv2 is not None:
            plan.update(stop=_r(lv2["stop_price"]), t1=_r(lv2["t1_price"]), t2=_r(lv2["t2_price"]), risk_pct=_r(lv2["risk_pct"]), rr_to_t1=_r(lv2.get("rr_to_t1")), within_risk_cap=bool(lv2["risk_pct"] <= RISK_CAP[hn]))
    except Exception:                                                                    # noqa: BLE001
        log.exception("late plan levels failed")
    return out, text, {"late_plan": plan}


def breakout_day(b, j: int, trig: dict, hn: str) -> dict | None:
    """Item 9a: the levels a READY row carried on its BREAKOUT day. The funnel's own code run on the breakout bar k: classify at k, entry = that bar's close (what the card showed that evening), levels_for at k.
    Nothing after bar k is read (test_surge_levels proves it). None when the breakout is today (nothing to re-base), the bar cannot be classified ready again, or there are no levels."""
    k = int(trig["bar"])
    if k >= j:
        return None
    trig0 = classify(b, k)
    if trig0.get("status") != "ready":
        return None
    entry0 = float(b.c[k])
    lv0, lvi0 = levels_for(b, k, entry0, hn, trig0)
    if lv0 is None:
        return None
    day = lambda i: date.fromisoformat(str(np.datetime_as_string(b.date[i], unit="D")))               # noqa: E731
    return {"k": k, "entry": entry0, "lv": lv0, "lvi": lvi0, "trig": trig0, "date": day(k), "fill": day(k + 1) if k + 1 <= j else None}


def next_session(d, is_holiday=None):
    """The next weekday after d that is not a full market closure (is_holiday(date) -> bool, optional). An estimate: it cannot know an unscheduled closure."""
    n = d + timedelta(days=1)
    for _ in range(21):
        if n.weekday() < 5 and not (is_holiday and is_holiday(n)):
            return n
        n += timedelta(days=1)
    return n


def _dm(d) -> str:
    return f"{d.day} {d:%b}"


def _px(x) -> str:
    return f"{x:,.2f}"


def trigger_text(trig: dict, lv: dict, as_of=None, fill=None) -> str:
    if trig["status"] == "ready":
        return (f"Trigger confirmed: {_dm(as_of)} close. Fill at: {_dm(fill)} open (estimate). Broke the 52-week high of {_px(trig['pivot'])} on {trig['relvol']:.1f}x volume "
                f"{trig['sessions_ago']} session(s) ago; hold above {_px(trig['pivot'])}")
    return f"Breakout above {_px(lv['entry_price'])} (52-week high) on at least {READY_VOL:.1f}x the 50-day average volume"


def trigger_fields(trig: dict, lv: dict, b, j: int, as_of, fill) -> dict:
    """Trigger / fill labelling (owner's order of 6 Dec 12:29 IST). Ready: the trigger is confirmed by the as-of close; the fill is the next session's open, estimated at that close
    (the real open can gap). Watchlist: nothing has triggered yet."""
    if trig["status"] == "ready":
        px = lv["entry_price"]
        return {"trigger_status": "confirmed", "fill_status": "next_open", "trigger_date": str(as_of), "breakout_date": str(np.datetime_as_string(b.date[trig["bar"]], unit="D")),
                "trigger_price": px, "estimated_fill": px, "fill_estimate": "next_open", "fill_price_estimate": px, "fill_date": str(fill),
                "trigger_label": f"Trigger: ₹{_px(px)} ({_dm(as_of)} close)", "fill_label": f"Fill: ₹{_px(px)} at {_dm(fill)} open (est.)"}
    return {"trigger_status": "pending", "fill_status": "on_trigger", "trigger_date": None, "breakout_date": None, "trigger_price": lv["entry_price"], "estimated_fill": None, "fill_estimate": "on_trigger", "fill_price_estimate": None, "fill_date": None,
            "trigger_label": f"Trigger: above ₹{_px(lv['entry_price'])} (52-week high) on volume", "fill_label": "Fill: next open after the trigger (not yet triggered)"}


def days_in_stage(b, j: int, stage: int, cap: int = 260) -> tuple[int, bool]:
    """Consecutive sessions ending at j on the same Weinstein stage. (n, capped): capped means the history ran out (or hit the cap), so the true figure is at least n."""
    n = 0
    for k in range(j, -1, -1):
        st, _ = LA.stage_of(b, k)
        if st is None:
            return n, True
        if st != stage:
            return n, False
        n += 1
        if n >= cap:
            return n, True
    return n, True


# ---------------------------------------------------------------------------------------------- thesis and breakdown
def _thesis_part(name: str, r: S.LayerResult) -> str | None:
    d = r.detail or {}
    if name == "stage":
        return "early Stage 2 (crossed in the last 40 sessions)" if d.get("early_stage2") else f"Stage {d.get('stage')} base" if d.get("stage") else None
    if name == "sector":
        return f"sector {d.get('sector')} rank {d.get('rank')}/{d.get('n_sectors')}" if d.get("rank") else None
    if name == "fundamental":
        m = d.get("metrics") or {}
        bits = [f"{lbl} {v * 100:+.0f}% YoY" for lbl, v in (("revenue", m.get("rev_yoy")), ("PAT", m.get("pat_yoy"))) if v is not None]
        return ", ".join(bits) if bits else None
    if name == "rs":
        p = d.get("parts") or {}
        bits = [f"RS {_ordinal(p['universe'])} percentile"] if "universe" in p else []
        if d.get("pct_of_52w_high") is not None:
            bits.append(f"{d['pct_of_52w_high'] * 100:.0f}% of the 52-week high")
        return ", ".join(bits) or None
    if name == "accumulation":
        return "accumulation signs in the base"
    if name == "smart_money":
        return "delivery / institutional buying"
    if name == "technical":
        return "technical structure intact"
    return None


def key_thesis(res: dict[str, S.LayerResult], trig: dict) -> str:
    ranked = sorted(((n, r) for n, r in res.items() if n in SCORERS and n != "regime" and r.score is not None and r.score >= 60), key=lambda t: -t[1].score)
    parts = [p for p in (_thesis_part(n, r) for n, r in ranked[:4]) if p]
    head = "breakout on volume" if trig["status"] == "ready" else "setting up near the high"
    return "; ".join(parts + [head]) if parts else head


def breakdown(res: dict[str, S.LayerResult], score: float, cov: float, l13_mode: str | None = None) -> dict:
    out = {}
    for n in S.LAYERS:
        r = res.get(n)
        if n in ("price_action", "entry_refinement") and (r is None or r.score is None):
            out[n] = {"status": "not_built", "score": None}
        elif n == "risk_trail" and (L13_MODE if l13_mode is None else l13_mode) == "on":
            out[n] = {"status": "built", "note": "structural stop, resistance targets, R-ladder trail; not backtested"}
        elif n == "risk_trail" and (L13_MODE if l13_mode is None else l13_mode) == "shadow":
            out[n] = {"status": "shadow", "note": "structural levels recorded beside the Phase 1 levels"}
        elif n in ("entry_timing", "risk_trail"):
            out[n] = {"status": "phase1_simplified"}
        elif n == "conviction":
            out[n] = {"score": _r(score, 1), "coverage_pct": _r(100 * cov, 1)}
        elif n == "quality":
            out[n] = {"passed": True, "note": (r.reason or "")[:90], "unchecked": list(r.missing)[:6]}
        elif r is not None:
            out[n] = {"score": _r(r.score, 1), "note": (r.reason or "")[:90], "missing": list(r.missing)[:6]}
    for n in S.OPT_LAYERS:                                                                # R-119 optional layers: present only when registered (switch on)
        r = res.get(n)
        if r is not None:
            out[n] = {"score": _r(r.score, 1), "note": (r.reason or "")[:90], "missing": list(r.missing)[:6]}
    return out


def l9_impact(cand: dict, tiers: dict, hn: str) -> dict:
    """What zeroing layer 9 on exhaustion did to this horizon's candidates: how many were zeroed, how many changed tier, how many fell below the tier cut. The pre-gate score is the technical
    score the layer produced before the gate; everything else is unchanged."""
    z = {s: v for s, v in cand.items() if v[0]["technical"].detail.get("exhaustion_zeroed")}
    if not z:
        return {"l9_exhaustion_zeroed": 0, "l9_tier_changed": 0, "l9_fell_below_cut": 0}
    pre = {s: v[1] for s, v in cand.items()}
    for s, (res, _score, _cov, _st, _b, _j) in z.items():
        orig = dataclasses.replace(res["technical"], score=res["technical"].detail["score_before_exhaustion"])
        pre[s] = S.conviction({**res, "technical": orig}, hn, "additive")[0]
    pt = S.assign_tiers(pre)
    return {"l9_exhaustion_zeroed": len(z), "l9_tier_changed": sum(1 for s in cand if pt[s][0] != tiers[s][0]),
            "l9_fell_below_cut": sum(1 for s in cand if pt[s][0] is not None and tiers[s][0] is None)}


def exhaustion_counts(rows: list, skipped: list) -> dict:
    """Exhaustion pass / fail by setup state over every surfaced row (kept rows and the ones the gate removed), and the reasons that fired."""
    allr = rows + skipped
    out = {"exh_pass": sum(1 for r in allr if r.get("exhaustion_pass") is True), "exh_fail": sum(1 for r in allr if r.get("exhaustion_pass") is False)}
    for st in AR.STATES:
        sel = [r for r in allr if r.get("setup_state") == st]
        out[f"exh_fail_{st}"] = sum(1 for r in sel if r.get("exhaustion_pass") is False)
        out[f"exh_pass_{st}"] = sum(1 for r in sel if r.get("exhaustion_pass") is True)
    out["exh_triggers"] = dict(Counter(t for r in allr for t in (r.get("exhaustion_triggers") or [])))
    return out


# ---------------------------------------------------------------------------------------------- COILING (surge_coil.py)
def _coil_eval(ctx, P, i: int, s: str, res: dict, b, j: int, st):
    """(assessment, trigger) of an un-broken candidate, or None for a breakout / on any error (COILING can never fail the report)."""
    try:
        rs_hist = P.rs_pct[s].to_numpy(float)[max(0, i - RS_HIGH_WINDOW):i + 1] if s in P.rs_pct.columns else None
        trig = classify(b, j, rs_hist)
        if trig["status"] == "ready":
            return None
        m = AR.measure(b, j, rs_hist, res["sector"].detail.get("rank"), (res["regime"].detail or {}).get("state"))
        return COIL.assess(b, j, st, bool((res["stage"].detail or {}).get("early_stage2")), m, rs_hist, ctx.deliv(s)), trig
    except Exception:                                                                # noqa: BLE001
        log.exception("SURGE|V3|ERROR|coil %s", s)
        return None


# ---------------------------------------------------------------------------------------------- the report
def compute(ctx, horizons=S.HORIZONS, prog=None, is_holiday=None) -> dict:
    v3m = apply_v3_modes()                                                              # Phase 1 component modes (all off = 79e24f4)
    v3_any = V3H.any_active(v3m)
    v3c_m = V3C.modes()                                                                 # v3 complete: item modes (all off = the report without this module; shadow never changes a row)
    v3c_on = V3C.any_active(v3c_m)
    V3C.begin()
    lv_on = LV.mode() == "on"                                                           # Item 9a: LATE rows keep the breakout-day levels (off = 2c5b677)
    d1m = D1L.modes()                                                                   # D1-LIVE: which eliminations become modifiers (all False = the report without this module)
    d1_any = any(d1m.values())
    inv_mode, inv_cap = LEGS.mode(), LEGS.cap_invalid()                                  # R-72 (owner 15 Dec 03:36 IST): a pre-trigger row whose every leg is at or below its stop is INVALIDATED
    d1_legs = D1L.warn_legs() if d1m["rsi"] else ()
    coil_m = COIL.mode()                                                                 # COILING: off | shadow (logs only) | on (admits and annotates rows)
    coil_on = coil_m == "on"
    P = ctx.panels
    i = len(P.cal) - 1
    as_of = ctx.day(i)
    fill = next_session(as_of, is_holiday)
    syms = list(P.close.columns)
    l13_on = L13_MODE == "on"
    n_act = len(BUILT) + 1 + (1 if l13_on else 0)
    out = {"as_of": str(as_of), "universe": len(syms), "layers_active": len(BUILT) + 1 + (1 if l13_on else 0), "layers_total": len(S.LAYERS), "layers_built": BUILT + (["risk_trail"] if l13_on else []) + ["conviction"],
           "layers_not_built": [n for n in ("price_action", "entry_refinement") if n not in LAYER_FNS] + ["entry_timing"] + ([] if l13_on else ["risk_trail"]), "l13_mode": L13_MODE, "arm_mode": ARM_MODE, "exh_mode": EXH_MODE, "tt_mode": TT_MODE,
           "coverage_banner": (f"Initial scan: {n_act} of 14 layers active. Stop, targets and trail come from layer 13 (structural, not yet backtested); entry uses simplified Phase 1 logic. Refines as layers 10-12 ship." if l13_on
                               else f"Initial scan: {n_act} of 14 layers active. Entry/stop/target use simplified Phase 1 logic. Refines as layers 10-13 ship."),
           "phase1_rules": {"ready": f"close above prior 52w high on volume > {READY_VOL}x the 50d average within the last {READY_LOOK} sessions, still above that level",
                            "watchlist": f"within {NEAR_HIGH_PCT}% of the 52w high, or RS at a {RS_HIGH_WINDOW // 21}-month high",
                            "stop": f"closer of the lowest low of the last {SWING_LOOK} bars and entry - N x ATR14 (N by horizon)", "stop_atr": STOP_ATR,
                            "t1": f"entry + {T1_R:g} x stop distance", "t2": f"entry + {T2_R:g} x stop distance",
                            "layer13": {"mode": L13_MODE, "stop": f"below the breakout pivot / swing low and the {SWING_LOOK}-bar low, {L13.STOP_BUFFER_ATR:g} ATR buffer, capped at N x ATR, floor {L13.MIN_STOP_ATR:g} ATR",
                                        "t1": f"first resistance paying >= {L13.T1_MIN_R:g}R (max {L13.T1_MAX_R:g}R)", "t2": f"next resistance paying >= {L13.T2_MIN_R:g}R (max {L13.T2_MAX_R:g}R)",
                                        "fallback": "mechanical multiples, labelled", "not_backtested": True}, "max_risk_pct": RISK_CAP, "stage": {h: list(v) for h, v in STAGE_OK.items()},
                            "fill": "trigger confirmed on the as-of close; fill estimated at the next session's open"},
           "horizons": {}}
    for hn in horizons:
        c = Counter()
        gate_reasons = Counter()
        cand = {}
        led = None if (d1_any or coil_on) else P0.new_ledger(hn)                                    # None unless SURGE_P0_HARDZERO=shadow (and no D1-live conversion on); every P0.note below is then a no-op
        d1c, d1_stage = Counter(), {}
        r25_range_acc = []                                                               # R-125 gap 4: (size before, range multiplier, band) per surfaced row
        r25_regime_acc = []                                                              # R-125: (size before, regime multiplier, state) per surfaced row, for the shadow log line
        coil_stage, coil_cache, coil_log, coil_assessed = {}, {}, [], 0

        def coil_get(s_, res_, b_, j_, st_):
            if s_ not in coil_cache:
                coil_cache[s_] = _coil_eval(ctx, P, i, s_, res_, b_, j_, st_) if coil_m != "off" else None
            return coil_cache[s_]
        for si, s in enumerate(syms):
            b, j = ctx.bars(s), ctx.bi(s, i)
            if b is None or j is None or j < 250:
                c["no_history"] += 1
                P0.note(led, s, "no_history", b=b, j=j)
                continue
            if b.date[j] != np.datetime64(as_of, "D"):
                c["no_bar_on_as_of_day"] += 1
                P0.note(led, s, "no_bar_on_as_of_day", b=b, j=j)
                continue
            if s in ctx.quarantined:                                                    # data_integrity.live_apply (Phase 1 on): a corporate action left an unadjusted or broken price window; no signal on it
                c["data_quarantined"] += 1
                continue
            res, gate = S.run_funnel(LAYER_FNS, ctx, s, i, hn)
            if gate:
                c["failed_quality"] += 1
                gate_reasons[gate.split(";")[0][:70]] += 1
                P0.note(led, s, "failed_quality", res=res, b=b, j=j)
                continue
            score, cov, missing = S.conviction(res, hn, "additive")
            if RW.mode() == "on":                                                       # R-125: the reworked conviction REPLACES the live one (only after the shadow verification and the owner's flip rule)
                rw_parts = {"rs": getattr(res.get("rs"), "score", None), "price_action": getattr(res.get("price_action"), "score", None), "accumulation": getattr(res.get("accumulation"), "score", None),
                            "technical": RW.layer_technical_v2(ctx, s, i, hn).score}
                score, cov = RW.conviction(rw_parts, hn)
            if score is None or cov < S.MIN_COVERAGE:
                c["thin_coverage"] += 1
                P0.note(led, s, "thin_coverage", res=res, score=score, cov=cov, b=b, j=j)
                continue
            st = res["stage"].detail.get("stage")
            if st is None:
                c["stage_unknown"] += 1
                P0.note(led, s, "stage_unknown", res=res, score=score, cov=cov, b=b, j=j)
                continue
            if st not in STAGE_OK[hn] and d1m["stage"] and D1L.stage_converts(st, hn):    # D1-LIVE: Stage 1 on near / medium is kept as a labelled floor-size watchlist row (Stage 3 / 4 still rejected)
                d1_stage[s] = True
                d1c["stage_admitted"] += 1
            elif st not in STAGE_OK[hn]:
                admitted = False
                if st == 1 and coil_m != "off" and hn in D1L.GRADUATE_HORIZONS:           # COILING: a Stage 1 base is assessed; Stage 3 / 4 stay setup-validity rejects
                    ce = coil_get(s, res, b, j, st)
                    coil_assessed += 1
                    if ce is not None and ce[0]["ok"]:
                        coil_log.append({"symbol": s, "score": ce[0]["score"], "dist": ce[0]["values"]["distance_to_pivot_pct"], "via": "stage_1", "stage": st, "atr20": ce[0].get("atr20")})
                        if coil_on:
                            coil_stage[s] = ce[0]
                            admitted = True
                if not admitted:
                    c["failed_stage"] += 1
                    P0.note(led, s, "failed_stage", res=res, score=score, cov=cov, st=st, b=b, j=j)
                    continue
            cand[s] = (res, score, cov, st, b, j)
        grad_ = {**d1_stage, **coil_stage}
        tiers = S.assign_tiers({s: v[1] for s, v in cand.items() if s not in grad_})      # D1-LIVE: the tier cuts are percentiles of the pool, so the pool is the live one: a graduate never moves another row's tier
        pool_ = {s: v[1] for s, v in cand.items() if s not in grad_}
        for s in grad_:                                                                  # each graduate is tiered as if it alone joined the live pool
            tiers[s] = S.assign_tiers({**pool_, s: cand[s][1]})[s]
        if v3_any:                                                                       # Phase 1 shadow: what Layers 10 / 11 would do to conviction and tiers (log only)
            try:
                V3H.shadow_conviction(cand, ctx, i, hn, tiers, v3m)
            except Exception:                                                            # noqa: BLE001
                log.exception("SURGE|V3|ERROR|shadow_conviction %s", hn)
        opt_sh = {}                                                                      # R-119 SHADOW: the optional layers computed beside the live conviction; rows gain `v3_opt_shadow`, nothing live changes
        if "shadow" in (V3.resolve("patterns"), V3.resolve("volfeat"), V3.resolve("fundpit")):
            try:
                import surge_patterns as SPAT
                import fundamentals_pit as FP
                for s_, (res_, score_, cov_, st_, b_, j_) in cand.items():
                    ex, over = {}, {}
                    for nm, comp, fn in (("pattern", "patterns", SPAT.layer_pattern), ("volfeat", "volfeat", SPAT.layer_volfeat)):
                        if V3.resolve(comp) == "shadow" and nm not in res_:
                            ex[nm] = fn(ctx, s_, i, hn)
                    if V3.resolve("fundpit") == "shadow":
                        ex["fundamental_pit"] = over["fundamental"] = FP.layer_fundamental_pit(ctx, s_, i, hn)
                    if ex:
                        sc2, cov2, _m2 = S.conviction({**res_, **{k: v for k, v in ex.items() if k != "fundamental_pit"}, **over}, hn, "additive")
                        opt_sh[s_] = {"score_live": _r(score_, 1), "score_with": _r(sc2, 1), "coverage_with": _r(100 * cov2, 1),
                                      **{n_: {"score": _r(r_.score, 1), "note": (r_.reason or "")[:90], "detail": r_.detail} for n_, r_ in ex.items()}}
            except Exception:                                                            # noqa: BLE001
                log.exception("SURGE|V3|ERROR|opt_shadow %s", hn)
        l9 = l9_impact(cand, tiers, hn)
        rows, nact, no_lv, rejects = [], 0, 0, []
        for s, (res, score, cov, st, b, j) in cand.items():
            tier, mult = tiers[s]
            conv, mult_before, would_be = [], mult, None
            coil_a, coil_via = coil_stage.get(s), (["stage_1"] if s in coil_stage else [])
            rs_hist = P.rs_pct[s].to_numpy(float)[max(0, i - RS_HIGH_WINDOW):i + 1] if s in P.rs_pct.columns else None
            trig = classify(b, j, rs_hist)
            if tier is None:
                if d1m["tier"]:                                                          # D1-LIVE: kept, Tier C, floor size, labelled below the cut
                    conv.append("below_tier_cut")
                    tier, mult = "C", 0.0
                    d1c["below_tier_cut"] += 1
                else:
                    ce = coil_get(s, res, b, j, st) if trig["status"] != "ready" else None
                    coil_assessed += ce is not None
                    if ce is not None and ce[0]["ok"]:                                   # COILING: kept regardless of the conviction cut (Tier C label, provisional coil size)
                        coil_log.append({"symbol": s, "score": ce[0]["score"], "dist": ce[0]["values"]["distance_to_pivot_pct"], "via": "below_tier_cut", "stage": st, "atr20": ce[0].get("atr20")})
                        if coil_on:
                            coil_a = ce[0]
                            coil_via.append("below_tier_cut")
                            tier, mult = "C", 0.0
                    if tier is None:
                        c["below_tier_cut"] += 1
                        P0.note(led, s, "below_tier_cut")
                        continue
            if trig["status"] == "not_actionable":
                if d1m["notact"]:                                                        # D1-LIVE: kept as a WATCHLIST row with its distance below the high
                    conv.append("not_actionable")
                    trig = D1L.convert_not_actionable(b, j)
                    d1c["not_actionable"] += 1
                else:
                    ce = coil_get(s, res, b, j, st)
                    coil_assessed += ce is not None
                    kept = False
                    if ce is not None and ce[0]["ok"]:                                   # COILING: an un-broken base under its pivot is kept as a WATCHLIST row with its distance below the high
                        coil_log.append({"symbol": s, "score": ce[0]["score"], "dist": ce[0]["values"]["distance_to_pivot_pct"], "via": "not_actionable", "stage": st, "atr20": ce[0].get("atr20")})
                        if coil_on:
                            coil_a = ce[0]
                            coil_via.append("not_actionable")
                            trig = D1L.convert_not_actionable(b, j)
                            kept = True
                    if not kept:
                        nact += 1
                        P0.note(led, s, "not_actionable")
                        continue
            if coil_on and coil_a is None and trig["status"] == "watchlist":             # an ordinary WATCHLIST row that is also COILING: annotated, its size and place are its own
                ce = coil_get(s, res, b, j, st)
                if ce is not None and ce[0]["ok"]:
                    coil_a = ce[0]
            if d1_stage.get(s):
                conv.append("stage_graduate_to_core")
                d1c["stage_graduate"] += 1
            arm = AR.assess(b, j, trig, rs_hist, res["sector"].detail.get("rank"), (res["regime"].detail or {}).get("state")) if ARM_MODE == "on" else None
            armed = arm is not None and arm["setup_state"] == "armed"
            entry = float(b.c[j]) if trig["status"] == "ready" else arm["arm_order_price"] if armed else float(b.high52[j])
            exh = EX.assess(b, j, hn) if EXH_MODE != "off" else {}
            warned = None
            if d1_legs and EXH_MODE == "on":                                             # D1-LIVE: a gate that failed ONLY on the warn legs (default: RSI) passes with a warning
                exh, was_warned = D1L.exhaustion_warn(exh, d1_legs)
                if was_warned:
                    warned = exh["exhaustion_warning_legs"]
                    d1c["rsi_warning"] += 1
            rng_f = RG.assess(b, j)
            tt, tt_on, exh_fail = None, False, EXH_MODE == "on" and exh.get("exhaustion_pass") is False
            if TT_MODE != "off" and trig["status"] == "watchlist" and not armed:                # ARMED is exempt from the range bands: it keeps its own buy-stop
                tt = TT.select_trigger_type(b, j, rng_f["range_position_52w"], READY_VOL)
                tt_on = TT_MODE == "on" and not exh_fail and tt["trigger_price"] is not None
                if tt_on:
                    entry = tt["trigger_price"]                                              # the entry is the trigger of the fitted type; levels below are computed from it
            rb = breakout_day(b, j, trig, hn) if (lv_on and trig["status"] == "ready" and trig.get("sessions_ago", 0) > 0) else None      # Item 9a: a LATE row keeps its breakout-day entry and levels
            if rb is not None:
                entry, lv, lvi = rb["entry"], rb["lv"], rb["lvi"]
            else:
                lv, lvi = levels_for(b, j, entry, hn, trig)
            if lv is None:
                no_lv += 1
                P0.note(led, s, "levels_unavailable")
                continue
            if lvi["fallback"]:
                c["l13_fallback"] += 1
            v3c_live = None
            tl_shadow, tag_applied = None, False
            if TL.mode() != "off":                                                       # R-119 item 5: the setup tag's own stop / targets (SURGE_TAG_LEVELS off | shadow | on; default off)
                lv_t, tl_info = TL.apply(lv, b, j, hn, RISK_CAP, st, bool(res["stage"].detail.get("early_stage2")), (res["rs"].detail.get("parts") or {}).get("universe"))
                if tl_info is not None:
                    if TL.mode() == "on":
                        lv, v3c_live, tag_applied = lv_t, {**tl_info, "size_before": None}, True
                    else:
                        tl_shadow = tl_info
            if v3c_m["stop"] == "on" and not tag_applied:                                # SURGE_V3C_STOP=on (owner 17 Dec 22:07 IST): Trend-desk rows take Layer 13 stop - k ATR; the cap reject becomes a size-down
                lv_before = lv
                lv, v3c_live = V3C.live_stop(lv, b, j, hn, RISK_CAP, st, bool(res["stage"].detail.get("early_stage2")), (res["rs"].detail.get("parts") or {}).get("universe"), v3c_m)
                if v3c_live is not None:
                    v3c_live["size_before"] = None
            if v3c_on and v3c_live is None and lv["risk_pct"] > RISK_CAP[hn]:                                  # v3 shadow: the row the live cap rejects, with its v3 plan (the size-down / raised cap counterfactual)
                try:
                    V3C.annotate({"symbol": s, "status": trig["status"], "score": _r(score, 1), "tier": tier, "entry_price": lv["entry_price"], "stop_price": lv["stop_price"], "t1_price": lv.get("t1_price"),
                                  "t2_price": lv.get("t2_price"), "trigger_type": (tt or {}).get("trigger_group") if tt_on else None}, res, ctx, i, hn, b, j, entry, st, bool(res["stage"].detail.get("early_stage2")),
                                 (res["rs"].detail.get("parts") or {}).get("universe"), RISK_CAP, live_reject=True, m=v3c_m)
                except Exception:                                                        # noqa: BLE001
                    log.exception("SURGE|V3C|ERROR|reject %s/%s", s, hn)
            if v3c_live is None and lv["risk_pct"] > RISK_CAP[hn]:
                rejects.append({"symbol": s, "horizon": hn, "status": trig["status"], "reason": "risk_pct_exceeds_cap", "risk_pct_cap_violated": True, "risk_pct": lv["risk_pct"], "cap_pct": RISK_CAP[hn],
                                "stop_basis": lv["stop_basis"], "stop_atr": lv["stop_atr"], "atr14": lv["atr14"], "entry_price": lv["entry_price"], "score": _r(score, 1), "tier": tier,
                                "would_pass_at": [h2 for h2 in S.HORIZONS if h2 != hn and (lv2 := levels_for(b, j, entry, h2, trig)[0]) is not None and lv2["risk_pct"] <= RISK_CAP[h2] and
                                                  st in STAGE_OK[h2]]})
                P0.note(led, s, "risk_pct_exceeds_cap")
                continue
            dis, capped = days_in_stage(b, j, st)
            sec = res["sector"].detail
            tf = trigger_fields(trig, lv, b, j, rb["date"] if rb else as_of, rb["fill"] if rb else fill)
            tc = trigger_text(trig, lv, rb["date"] if rb else as_of, rb["fill"] if rb else fill)
            if rb is not None:
                tf.update(fill_status="elapsed", fill_estimate="elapsed", fill_label=f"Entry: ₹{_px(lv['entry_price'])} ({_dm(rb['date'])} close); last close ₹{_px(b.c[j])} ({100.0 * (float(b.c[j]) / lv['entry_price'] - 1.0):+.1f}%)")
            late_f = {}
            if arm is not None and arm.get("setup_state") == "late" and trig["status"] == "ready" and arm.get("pullback_retest_zone") and V3.resolve("late") == "on":
                tf, tc, late_f = late_card(b, j, trig, lv, arm["pullback_retest_zone"], hn, tf)
            tt_f = {}
            if tt is not None:
                tt_f = {"trigger_type": tt["trigger_type"] if tt_on else "legacy_52w_breakout", "trigger_group": tt["trigger_group"] if tt_on else "legacy_52w_breakout",
                        "range_band": tt["range_band"], "range_position_pct": rng_f["range_position_52w"], "range_size_multiplier": tt["range_size_multiplier"], "size_note": tt["size_note"], "range_exempt": False,
                        "trigger_monitor": tt["trigger_monitor"] if tt_on else True, "alt_trigger_price": tt["alt_trigger_price"] if tt_on else None, "pullback_zone": tt["pullback_zone"] if tt_on else None,
                        "trigger_basis": tt["trigger_basis"] if tt_on else None}
                if TT_MODE == "shadow":
                    tt_f = {"tt_shadow": {"trigger_type": tt["trigger_type"], "trigger_price": tt["trigger_price"], "range_band": tt["range_band"], "range_size_multiplier": tt["range_size_multiplier"],
                                          "would_exclude_exhausted": bool(exh_fail)}}
            elif TT_MODE == "on":
                tt_f = TT.armed_fields(rng_f["range_position_52w"]) if armed else TT.ready_fields(rng_f["range_position_52w"])
            if tt_on:
                tf.update(trigger_price=lv["entry_price"], trigger_label=tt["trigger_label"], fill_label="Fill: on trigger (not yet triggered)")
                tc = tt["trigger_condition"]
            elif armed:
                pv = float(b.high52[j])
                tf.update(trigger_label=f"Buy-stop: ₹{_px(lv['entry_price'])} (pivot ₹{_px(pv)} + {AR.ARM_BUFFER * 100:.2f}%), valid {AR.ARM_EXPIRY_SESSIONS} sessions", fill_label="Fill: on trigger, at the stop price or the open if it gaps above (not yet triggered)")
                tc = f"ARMED: coiling under {_px(pv)}, {arm['arming_criteria_met']}/{arm['arming_criteria_total']} criteria. Place a buy-stop at {_px(lv['entry_price'])} before the open; do not enter at market"
            if TT_MODE == "on" and tt is None and not armed and tt_f.get("size_note"):                  # a READY / LATE row: stays as it is, with the range's size note
                tc = f"{tc} | {tt_f['size_note']}"
            lifted = bool(not conv and d1m["tier"] and tier == "C" and mult < D1L.FLOOR_R)
            if conv or lifted:                                                           # D1-LIVE: converted rows and Tier C rows take the 0.25R floor
                mult = D1L.floor_size(mult)
                d1c["tier_c_lifted"] += lifted
            if coil_a is not None and (coil_via or conv):                                # COILING-admitted (or D1-converted and COILING) rows: the provisional coil size, never below the floor
                mult = max(mult, coil_a["size"])
            if v3c_live is not None:                                                     # SURGE_V3C_STOP=on: the cap size-down (the row is surfaced, never rejected, when its wider stop is over the live cap)
                v3c_live["size_before"] = mult
                mult = V3C.live_size(mult, v3c_live)
            if TV2.mode() == "shadow":                                                   # R-127: setup tags v2 beside the live tag; nothing on the row moves
                try:
                    TV2.buffer(as_of, s, hn, "armed" if armed else trig["status"], tier, TV2.assess(b, j, None, False, None))
                except Exception:                                                        # noqa: BLE001
                    log.exception("%stags v2 shadow failed for %s", LOG_PREFIX, s)
            r25_dec = None
            r25_size_in, r25_rng_applied, r25_rng_mult = mult, False, None
            if R25.mode("range_sizing") != "off":                                        # R-125 gap 4: the range band's multiplier is shown on the card but was only applied to a D1-converted row's natural size
                r25_rng_mult = 1.0 if armed else TT.size_multiplier(rng_f.get("range_position_52w"))
                r25_rng_new, r25_rng_dec = R25.range_apply(mult, r25_rng_mult, bool(conv), bool(armed), D1L.FLOOR_R)
                r25_range_acc.append((mult, r25_rng_mult, TT.range_band(rng_f.get("range_position_52w")) or "unknown"))
                if R25.mode("range_sizing") == "shadow":
                    R25.buffer_range({"as_of": str(as_of), "symbol": s, "horizon": hn, "tier": tier, "converted": bool(conv), "armed": bool(armed),
                                      "range_band": TT.range_band(rng_f.get("range_position_52w")) or "unknown", "range_mult": r25_rng_mult, "size_without_range": mult,
                                      "size_with_range": r25_rng_new, "regime_mult": _r(res["regime"].size_mult, 2)})
                if R25.mode("range_sizing") == "on" and r25_rng_dec is not None:
                    mult, r25_rng_applied = r25_rng_new, True
            if R25.mode("regime_sizing") != "off":                                       # R-125 gap 1: the regime multiplier was logged but never applied to the size
                r25_new, r25_dec = R25.regime_apply(mult, res["regime"].size_mult, bool(conv), D1L.FLOOR_R)
                r25_regime_acc.append((mult, res["regime"].size_mult, (res["regime"].detail or {}).get("state")))
                if R25.mode("regime_sizing") == "on":
                    mult = r25_new
                else:
                    r25_dec = None
            rows.append({"symbol": s, "horizon": hn, "score": _r(score, 1), "tier": tier, "size_multiple": mult, "coverage_pct": _r(100 * cov, 1),
                         "missing_layers": missing, "sector_name": sec.get("sector"), "sector_rank": sec.get("rank"), "sector_n": sec.get("n_sectors"), "stage": st,
                         "days_in_stage": dis, "days_in_stage_capped": capped, "key_thesis": key_thesis(res, trig), "trigger_condition": tc, **lv, **tf, **late_f, **late_entry_fields(trig, {**lv, "entry_price": float(b.c[j])} if rb is not None else lv), **({"levels_basis": "breakout_day", "breakout_close": _r(rb["entry"])} if rb is not None else {}), "status": trig["status"], **(arm or {}), **exh, **rng_f, "exhaustion_excluded_reason": None, **tt_f,
                         "levels_method": lvi["method"], **({"phase1_levels": {k: lvi["phase1"][k] for k in ("stop_price", "t1_price", "t2_price", "risk_pct", "rr_to_t1", "stop_basis")}} if lvi["method"] == "structural" else {}),
                         **({"l13": {k: v for k, v in lvi["l13"].items() if k not in ("entry_price",)}} if L13_MODE == "shadow" and lvi["l13"] else {}), "l13_fallback": lvi["fallback"],
                         "risk_pct_cap_violated": False, "risk_cap_pct": RISK_CAP[hn], **({"v3c_live": v3c_live} if v3c_live is not None else {}),
                         "trigger": {k: (_r(v, 3) if isinstance(v, float) else v) for k, v in trig.items() if k != "bar"}, "trail_plan": lv.get("trail_plan_text") if lvi["method"] == "structural" else TRAIL_PLAN,
                         "last_close": _r(b.c[j]), "layer_breakdown": breakdown(res, score, cov), "regime_size_mult": _r(res["regime"].size_mult, 2),
                         **({"v3_opt_shadow": opt_sh[s]} if s in opt_sh else {}), **({"tag_levels_shadow": tl_shadow} if tl_shadow is not None else {}),
                         **D1L.row_fields(conv, tier, mult_before, mult, st, warned, would_be, lifted),
                         **(COIL.row_fields(coil_a, coil_via + [x for x in conv if x not in coil_via]) if coil_on and coil_a is not None else {})})
            if r25_dec is not None:
                rows[-1]["size_decomposition"] = r25_dec
            if r25_dec is not None or r25_rng_applied or (conv and (R25.mode("range_sizing") == "on" or R25.mode("regime_sizing") == "on")):
                try:                                                                     # the card's size breakdown (R-125 part F): tier x cap size-down x range x regime = effective size
                    sdf = (v3c_live or {}).get("sizedown_factor")
                    rows[-1]["size_decomposition"] = {**(r25_dec or {}), **R25.decomposition(
                        mult_before, sdf, (tt_f.get("range_size_multiplier") if conv else r25_rng_mult), TT.range_band(rng_f.get("range_position_52w")),
                        _r(res["regime"].size_mult, 2), rows[-1]["size_multiple"], {"range": r25_rng_applied or bool(conv), "regime": r25_dec is not None or bool(conv)}, converted=bool(conv))}
                except Exception:                                                        # noqa: BLE001
                    log.exception("SURGE|R125|ERROR|size_decomposition %s/%s", s, hn)
            if conv:                                                                     # D1-LIVE sizing (owner's ruling 15 Dec 03:20 IST): a converted pre-trigger WATCHLIST row is sized at the floor, its natural size is `on_trigger_size`
                D1L.cap_pre_trigger(rows[-1], mult_before, coil_a["size"] if (coil_a is not None and (coil_via or conv)) else None)
                if v3c_live is not None and rows[-1].get("on_trigger_size") is not None:       # SURGE_V3C_STOP=on: the natural (on-trigger) size takes the same cap size-down
                    rows[-1]["on_trigger_size"] = V3C.live_size(rows[-1]["on_trigger_size"], v3c_live)
            if inv_mode != "off" and trig["status"] == "watchlist":                      # R-72: each trigger leg carries its own levels and is checked against the close
                try:
                    close_j = float(b.c[j])
                    first = "armed_buystop" if armed else (tt["trigger_group"] if tt_on and tt["trigger_group"] != "pullback_20ema" else "pivot_break" if tt_on else "legacy_52w_breakout")
                    leg_cap = RISK_CAP[hn] if v3c_live is None else 1e9                    # SURGE_V3C_STOP=on: no cap invalidation (a size-down instead)
                    legs = [LEGS.make_leg(first, lv, close_j, leg_cap, inv_cap)]
                    if tt_on and tt.get("pullback_zone"):
                        lv_pb, _ = levels_for(b, j, float(tt["pullback_zone"]["reclaim"]), hn, trig)
                        if v3c_live is not None and lv_pb is not None:
                            lv_pb = V3C.widen_levels(lv_pb, b, j, hn, v3c_live["k_atr"]) or lv_pb
                        legs.append(LEGS.make_leg("pullback_reclaim", lv_pb, close_j, leg_cap, inv_cap))
                    if inv_mode == "on":
                        LEGS.apply(rows[-1], legs)
                    elif not any(g["valid"] for g in legs):
                        log.info("SURGE|INVALID|SHADOW|%s", json.dumps({"symbol": s, "h": hn, "kind": legs[0]["invalid_kind"], "legs": [LEGS.public(g) for g in legs]}, sort_keys=True, separators=(",", ":"), default=str))
                except Exception:                                                        # noqa: BLE001
                    log.exception("SURGE|INVALID|ERROR|%s/%s", s, hn)
            P0.note(led, s, "surfaced", row=rows[-1])
            if v3_any:                                                                   # Phase 1: per-row components (log only in shadow; additive v3_* fields under `on`)
                try:
                    V3H.annotate(rows[-1], res, ctx, i, hn, b, j, entry, st, bool(res["stage"].detail.get("early_stage2")), (res["rs"].detail.get("parts") or {}).get("universe"), v3m)
                except Exception:                                                        # noqa: BLE001
                    log.exception("SURGE|V3|ERROR|annotate %s/%s", s, hn)
            if v3c_on:                                                                   # v3 complete (shadow): the v3 record of this row; the row is not changed (only SURGE_V3C_CARD=on rewrites its text)
                try:
                    V3C.annotate(rows[-1], res, ctx, i, hn, b, j, entry, st, bool(res["stage"].detail.get("early_stage2")), (res["rs"].detail.get("parts") or {}).get("universe"), RISK_CAP, m=v3c_m)
                except Exception:                                                        # noqa: BLE001
                    log.exception("SURGE|V3C|ERROR|annotate %s/%s", s, hn)
            if prog and len(rows) % 20 == 0:
                prog(f"{hn}: {len(rows)} rows")
        band_counts = Counter(TT.range_band(r.get("range_position_52w")) or "unknown" for r in rows if r["status"] == "watchlist")      # every un-broken row that survived the risk cap, before any exclusion
        band_counts_all = Counter(TT.range_band(r.get("range_position_52w")) or "unknown" for r in rows)                                 # READY / LATE / ARMED / WATCHING together, before any exclusion
        excluded = []
        defer_m, deferred_syms = R25.mode("exh_defer"), []                               # R-125 gap 2: off = the hard block below; shadow = the hard block plus a log line; on = a deferral instead (the row stays WATCHING)
        if TT_MODE == "on":                                                              # the hard block: any state; EXHAUSTION is the only reason (the range never excludes)
            kept = []
            for r in rows:
                ex = TT.exclusion(r, EXH_MODE == "on")
                if ex and defer_m == "on":
                    kept.append(R25.defer_row(r, ex))
                    deferred_syms.append(r["symbol"])
                    continue
                if ex and defer_m == "shadow":
                    deferred_syms.append(r["symbol"])
                (excluded.append(TT.apply_exclusion(r, ex)) if ex else kept.append(r))
            rows = kept
            skipped = list(excluded)
        else:                                                                            # as before: only a fresh or armed row that fails the gate leaves
            skipped = [r for r in rows if EXH_MODE == "on" and not r.get("exhaustion_pass", True) and (r.get("setup_state") in ("fresh", "armed") or (r.get("setup_state") is None and r["status"] == "ready"))]
            if skipped:
                sk = {id(r) for r in skipped}
                if defer_m == "on":
                    rows = [R25.defer_row(r, {"exclusion_reason": "; ".join(r.get("exhaustion_reasons") or ["failed the exhaustion gate"])}) if id(r) in sk else r for r in rows]
                    deferred_syms = [r["symbol"] for r in skipped]
                    skipped = []
                else:
                    if defer_m == "shadow":
                        deferred_syms = [r["symbol"] for r in skipped]
                    rows = [r for r in rows if id(r) not in sk]
        invalidated = []
        if inv_mode == "on":                                                             # R-72: a row with no valid leg leaves WATCHLIST for EXCLUDED (kind `invalidated`), with its reason, logged per symbol
            keep = []
            for r in rows:
                (invalidated.append(LEGS.as_excluded(r)) if r.get("invalidated") else keep.append(r))
            rows = keep
            (excluded if TT_MODE == "on" else skipped).extend(invalidated)
            for r in invalidated:
                log.info("SURGE|INVALID|%s", json.dumps({"as_of": str(as_of), "symbol": r["symbol"], "h": hn, "kind": r["invalid_kind"], "reason": r["invalid_reason"], "converted": r.get("d1_converted") or [],
                                                         "close": r.get("last_close")}, sort_keys=True, separators=(",", ":"), default=str))
        if d1_any:                                                                       # D1-LIVE (R-46, owner 12 Dec): converted rows are NOT sorted last: one order by conviction within the section, the `d1_converted` field is the CONVERTED badge
            rows.sort(key=lambda r: (-(r["status"] == "ready"), -(r.get("setup_state") == "armed"), -r["score"]))
        else:
            rows.sort(key=lambda r: (-(r["status"] == "ready"), -(r.get("setup_state") == "armed"), -r["score"]))
        if coil_on:                                                                      # COILING rows sit with the armed ones, ahead of the conviction order (a coiling stock is the point of the state)
            rows.sort(key=lambda r: (-(r["status"] == "ready"), -(r.get("setup_state") == "armed"), -bool(r.get("v3_coiling")), -r["score"]))
        skipped.sort(key=lambda r: -r["score"])
        excluded.sort(key=lambda r: -r["score"])
        if R25.mode("range_sizing") == "shadow" and r25_range_acc:
            R25.log_shadow("RANGESIZE", hn, {"n": len(r25_range_acc), "size_before": round(sum(m for m, _, _ in r25_range_acc), 3),
                                             "size_after": round(sum(R25.range_apply(m, rm_, False, False, D1L.FLOOR_R)[0] for m, rm_, _ in r25_range_acc), 3),
                                             "bands": dict(Counter(b_ for _, _, b_ in r25_range_acc))})
        if R25.mode("regime_sizing") == "shadow" and r25_regime_acc:                       # R-125 shadow log lines (no row byte changes)
            R25.log_shadow("REGSIZE", hn, {"n": len(r25_regime_acc), "size_before": round(sum(m for m, _, _ in r25_regime_acc), 3),
                                           "size_after": round(sum(R25.regime_apply(m, rm, False, D1L.FLOOR_R)[0] for m, rm, _ in r25_regime_acc), 3),
                                           "states": dict(Counter(st_ for _, _, st_ in r25_regime_acc))})
        if defer_m != "off":
            R25.log_shadow("EXHDEFER", hn, {"mode": defer_m, "n": len(deferred_syms), "symbols": deferred_syms[:40]})
        at_m = R25.mode("actionable_tier")
        if at_m != "off":                                                                # R-125 gap 3: the tier among the rows that can still become a trade
            at_map, at_n = R25.actionable_tiers(rows)
            if at_m == "on":
                for r in rows:
                    r["actionable_tier"], r["actionable_n"] = at_map.get(id(r)), at_n
            else:
                R25.log_shadow("ACTTIER", hn, {"n_actionable": at_n, "conviction_rows": len(rows), "cross": dict(Counter(f"{r.get('tier')}>{at_map.get(id(r))}" for r in rows if id(r) in at_map))})
        counts = {"universe": len(syms), "no_history": c["no_history"], "no_bar_on_as_of_day": c["no_bar_on_as_of_day"], "failed_quality": c["failed_quality"],
                  "quality_reasons": dict(gate_reasons.most_common(6)), "thin_coverage": c["thin_coverage"], "stage_unknown": c["stage_unknown"], "failed_stage": c["failed_stage"],
                  "below_tier_cut": c["below_tier_cut"], "passed_layers_1_9": len(cand) - c["below_tier_cut"], "not_actionable": nact, "risk_pct_exceeds_cap": len(rejects), "risk_too_wide": len(rejects), "levels_unavailable": no_lv, "l13_fallback": c["l13_fallback"],
                  "ready": sum(r["status"] == "ready" for r in rows), "watchlist": sum(r["status"] == "watchlist" for r in rows),
                  **{f"setup_{st}": sum(r.get("setup_state") == st for r in rows) for st in AR.STATES},
                  "skipped_exhausted": len(skipped), **exhaustion_counts(rows, excluded if TT_MODE == "on" else skipped), **l9,
                  "excluded": len(excluded), "excluded_exhausted": len(skipped) if TT_MODE == "on" else 0,
                  "range_band_counts": {k: band_counts.get(k, 0) for k in (*TT.BANDS, "unknown")}, "range_band_counts_all": {k: band_counts_all.get(k, 0) for k in (*TT.BANDS, "unknown")},
                  "range_size_multipliers": dict(TT.SIZE),
                  "size_reduced": sum(1 for r in rows if (r.get("range_size_multiplier") or 1.0) < 1.0), "armed_exempt": sum(1 for r in rows if r.get("range_exempt")),
                  "trigger_type_counts": dict(Counter(r.get("trigger_group") for r in rows if r["status"] == "watchlist" and r.get("trigger_group")))}
        if defer_m == "on":                                                              # R-125: only present when the deferral is on, so an off / shadow run is the same bytes
            counts["exhaustion_deferred"] = len(deferred_syms)
        if at_m == "on":
            counts["actionable_tier"] = {"n": at_n, "by_tier": dict(Counter(r.get("actionable_tier") for r in rows if "actionable_tier" in r and r.get("actionable_tier")))}
        if inv_mode == "on":                                                             # only present when the gate is on, so an off run is the same bytes
            counts["invalidated"] = {"rows": len(invalidated), "by_kind": dict(Counter(r["invalid_kind"] for r in invalidated)), "cap_counts_as_invalid": inv_cap,
                                     "converted": sum(1 for r in invalidated if r.get("d1_converted")), "far_from_trigger": sum(1 for r in rows if r.get("far_from_trigger"))}
            log.info("SURGE|INVALID|SUMMARY|%s", json.dumps({"h": hn, "valid_watchlist": counts["watchlist"], **counts["invalidated"]}, sort_keys=True, separators=(",", ":")))
        if coil_m != "off":                                                              # COILING: one log line per horizon (shadow and on); the counts key only when it is on, so shadow and off keep the same bytes
            COIL.log_shadow(hn, coil_assessed, coil_log)
        if coil_on:
            counts["coiling"] = {"min_score": COIL.COIL_MIN, "max_dist_pct": COIL.COIL_MAX_DIST, "assessed": coil_assessed, "rows": sum(1 for r in rows if r.get("v3_coiling")),
                                 "admitted": sum(1 for r in rows if r.get("v3_coil_admitted_via")), "via": dict(Counter(v for r in rows for v in (r.get("v3_coil_admitted_via") or [])))}
        if d1_any:                                                                       # only present when a D1-live conversion is on, so an off run is the same bytes
            counts["d1_live"] = {"switches": [k for k, v in d1m.items() if v], "warn_legs": list(d1_legs), **{k: d1c.get(k, 0) for k in ("below_tier_cut", "not_actionable", "stage_admitted", "stage_graduate", "tier_c_lifted", "rsi_warning")},
                                 "rows_converted": sum(1 for r in rows if r.get("d1_converted")) + sum(1 for r in excluded if r.get("d1_converted"))}
            log.info("SURGE|D1LIVE|SUMMARY|%s", json.dumps({"h": hn, **counts["d1_live"]}, sort_keys=True, separators=(",", ":")))
        if c["data_quarantined"]:                                                        # only present when something was skipped, so an off / empty run is the same bytes as 79e24f4
            counts["data_quarantined"] = c["data_quarantined"]
        ready = [r for r in rows if r["status"] == "ready"][:MAX_ROWS]
        watch_all = [r for r in rows if r["status"] == "watchlist"]
        watch_groups = None
        if TT_MODE == "on":
            watch_all, watch_groups = TT.group_watchlist(watch_all)
        watch = watch_all[:MAX_ROWS]
        covs = [r["coverage_pct"] for r in rows]
        out["horizons"][hn] = {"span": S.HORIZON_SPAN[hn], "counts": counts, "ready": ready, "watchlist": watch, "skipped_exhausted": skipped[:MAX_ROWS],
                               **({"excluded": excluded[:MAX_ROWS], "watch_groups": watch_groups} if TT_MODE == "on" else {}),
                               "coverage_pct_range": [min(covs), max(covs)] if covs else None, "rejected_by_risk_cap": rejects[:CAP_REJECTS_MAX],
                               "rejection_line": rejection_line(counts)}
        if v3_any and v3m.get("weighting", "off") != "off":                                                   # non-discriminating layers at weight 0 in a shadow conviction: log only
            try:
                V3H.shadow_weighting(ctx, hn, i, cand, rows, tiers, v3m)
            except Exception:                                                                 # noqa: BLE001
                log.exception("SURGE|V3|ERROR|shadow_weighting %s", hn)
        if RW.mode() == "shadow":                                                         # R-125: the reworked conviction beside the live one, logged and buffered (nothing in the report changes)
            try:
                RW.shadow_horizon(ctx, hn, i, as_of, {s_: v for s_, v in cand.items() if s_ not in grad_}, tiers, {r["symbol"]: r for r in rows}, S.assign_tiers)
            except Exception:                                                            # noqa: BLE001
                log.exception("SURGE|R125|REWORK|ERROR shadow %s", hn)
        d1_recs = P0.shadow_horizon(ctx, hn, i, as_of, led, cand, tiers, {r["symbol"] for r in rows}, counts)    # shadow log lines only; never raises, never touches `out`
        SZ.shadow_horizon(ctx, hn, i, as_of, cand, rows, skipped, d1_recs)                              # D2 sizing v2 shadow (SURGE_P0_SIZINGV2): log lines only
    if v3c_on:                                                                           # v3 complete: conviction thirds, the final v3 size, the day's summary line (log only)
        try:
            V3C.finish(out, v3c_m)
        except Exception:                                                                # noqa: BLE001
            log.exception("SURGE|V3C|ERROR|finish")
    out["summary"] = summary(out)
    return out


def rejection_line(c: dict) -> str:
    return (f"{c['failed_quality']} failed quality, {c['failed_stage']} failed stage, {c['thin_coverage'] + c['stage_unknown'] + c['no_history'] + c['no_bar_on_as_of_day']} lacked data, "
            f"{c['below_tier_cut']} below the conviction cut, {c['passed_layers_1_9']} passed layers 1-9 — {c['ready']} ready, {c['watchlist']} watchlist, "
            f"{c['not_actionable']} not actionable, {c['risk_pct_exceeds_cap']} over the horizon risk cap, {c['levels_unavailable']} without usable levels")


def summary(out: dict) -> dict:
    ready, watch, na = set(), set(), 0
    covs = []
    for hn, h in out["horizons"].items():
        ready |= {r["symbol"] for r in h["ready"]}
        watch |= {r["symbol"] for r in h["watchlist"]}
        na += h["counts"]["not_actionable"]
        if h["coverage_pct_range"]:
            covs += h["coverage_pct_range"]
    return {"ready_rows": sum(h["counts"]["ready"] for h in out["horizons"].values()), "watchlist_rows": sum(h["counts"]["watchlist"] for h in out["horizons"].values()),
            "not_actionable_rows": na, "ready_symbols": len(ready), "watchlist_symbols": len(watch - ready),
            "coverage_pct_range": [min(covs), max(covs)] if covs else None}


def render(out: dict) -> str:
    L = [f"as of {out.get('as_of')} close · {out.get('universe')} symbols · layers active {out.get('layers_active')}/{out.get('layers_total')} · state {out.get('state')} · "
         f"{out.get('runtime_sec')}s"]
    if out.get("error"):
        L.append(f"ERROR {out['error']}")
    for hn, h in (out.get("horizons") or {}).items():
        L.append(f"[{hn} · {h['span']}] {h['rejection_line']}" + (f" · layer 13 fell back to Phase 1 on {h['counts'].get('l13_fallback')} candidate(s)" if h["counts"].get("l13_fallback") else ""))
        if h["coverage_pct_range"]:
            L.append(f"  coverage {h['coverage_pct_range'][0]}-{h['coverage_pct_range'][1]}%")
        rr = [r["rr_to_t1"] for r in h["ready"] + h["watchlist"] if r.get("rr_to_t1") is not None]
        if rr:
            st, t1p = sorted(r["stop_atr"] for r in h["ready"] + h["watchlist"] if r.get("stop_atr") is not None), sorted(r["t1_pct"] for r in h["ready"] + h["watchlist"] if r.get("t1_pct") is not None)
            L.append(f"  R:R to T1 over {len(rr)} rows: at 2.0 {sum(1.999 <= x < 2.25 for x in rr)}, at 2.5 {sum(2.25 <= x < 2.75 for x in rr)}, at 3.0+ {sum(x >= 2.75 for x in rr)}, below 2 {sum(x < 1.999 for x in rr)}; "
                     f"stop {st[0]}/{st[len(st) // 2]}/{st[-1]} ATR (min/median/max); T1 {t1p[0]}/{t1p[len(t1p) // 2]}/{t1p[-1]}% from entry")
        for x in h.get("rejected_by_risk_cap") or []:
            L.append(f"  RISK-CAP REJECT {x['symbol']:12} {x['status']:9} risk {x['risk_pct']}% > cap {x['cap_pct']}% ({x['stop_basis']}, stop {x['stop_atr']} ATR, ATR {x['atr14']}, entry {x['entry_price']}) tier {x['tier']} score {x['score']}; would pass at: {', '.join(x['would_pass_at']) or 'none'}")
        c = h["counts"]
        if c.get("setup_armed") is not None:
            un = [r for r in h["watchlist"] if r.get("arming_criteria_detail")]
            rates = ", ".join(f"{k} {sum(r['arming_criteria_detail'][k] for r in un)}" for k in AR.CRITERIA) if un else "none"
            def spread(key, src="arming_values"):
                xs = sorted(r[src][key] for r in un if r.get(src) and r[src].get(key) is not None)
                return f"{key} {xs[0]}/{xs[len(xs) // 2]}/{xs[-1]}" if xs else f"{key} n/a"
            L.append("  arming values among un-broken rows (min/median/max): " + ", ".join(spread(k) for k in ("distance_to_pivot_pct", "volume_ratio", "atr_pct_rank", "close_range_pct", "rs_percentile")) +
                     f" | thresholds: <= {AR.PROX_PCT}% / < {AR.VOL_DRY} / <= {AR.ATR_PCTL_MAX} / <= {AR.TIGHT_PCT}% / at 6-month high")
            L.append(f"  setup states: {c['setup_armed']} armed, {c['setup_watching']} watching, {c['setup_watchlist']} watchlist, {c['setup_fresh']} fresh, {c['setup_late']} late | "
                     f"criteria true among the {len(un)} un-broken rows: {rates}")
        if c.get("exh_pass") is not None:
            st_txt = ", ".join(f"{st} {c.get(f'exh_pass_{st}', 0)} pass / {c.get(f'exh_fail_{st}', 0)} fail" for st in AR.STATES)
            L.append(f"  exhaustion gate ({out.get('exh_mode')}): {c['exh_pass']} pass, {c['exh_fail']} fail over {c['exh_pass'] + c['exh_fail']} surfaced rows | by state: {st_txt} | triggers fired: {c.get('exh_triggers')} | "
                     f"{c.get('skipped_exhausted', 0)} fresh/armed removed from READY/ARMED | layer 9 zeroed on {c.get('l9_exhaustion_zeroed', 0)} candidate(s): {c.get('l9_tier_changed', 0)} changed tier, {c.get('l9_fell_below_cut', 0)} fell below the tier cut")
        if c.get("range_band_counts") is not None and out.get("tt_mode") != "off":
            bc = c["range_band_counts"]
            ba = c.get("range_band_counts_all") or {}
            L.append(f"  trigger types ({out.get('tt_mode')}): un-broken rows by 52w range band (size) " + ", ".join(f"{k} {bc.get(k, 0)} ({TT.SIZE.get(k, '-')}R)" for k in TT.BANDS) + f", unknown {bc.get('unknown', 0)}" +
                     f" | all surfaced rows by band " + ", ".join(f"{k} {ba.get(k, 0)}" for k in (*TT.BANDS, 'unknown')) +
                     f" | watchlist by trigger group {c.get('trigger_type_counts')} | size reduced on {c.get('size_reduced', 0)}, ARMED exempt {c.get('armed_exempt', 0)} | excluded {c.get('excluded', 0)} (all exhaustion: range never excludes)")
        for r in (h.get("excluded") or [])[:40]:
            L.append(f"  EXCLUDED {r['symbol']:12} was {r['status']}/{r.get('setup_state')} tier {r['tier']} score {r['score']} range {r.get('range_position_52w')}% | exhausted: {r['exhaustion_excluded_reason']}")
        for g, syms in (h.get("watch_groups") or {}).items():
            L.append(f"  WATCH GROUP {TT.GROUP_LABEL.get(g, g)}: {', '.join(syms[:30])}")
        for r in [r for r in h["watchlist"] if r.get("trigger_type") not in (None, "legacy_52w_breakout")][:60]:
            L.append(f"  WATCH TRIGGER {r['symbol']:12} range {r.get('range_position_52w')}% ({r.get('range_band')}) {r['trigger_type']} {r.get('range_size_multiplier')}R price {r.get('trigger_price')} | {r['trigger_condition']}")
        for r in (h.get("skipped_exhausted") or [])[:10]:
            L.append(f"  SKIPPED: EXHAUSTED {r['symbol']:12} {r.get('setup_state')} tier {r['tier']} score {r['score']} | {'; '.join(r.get('exhaustion_reasons') or [])}")
        for r in [r for r in h["ready"] if r.get("setup_state") == "late"][:15]:
            L.append(f"  LATE exhaustion {r['symbol']:12} {'PASS' if r.get('exhaustion_pass') else 'FAIL'} score {r.get('exhaustion_score')} RSI {r.get('rsi_14')} ext50 {r.get('extension_50ema_pct')}% ext200 {r.get('extension_200ema_pct')}% "
                     f"range52 {r.get('range_position_52w')} | {'; '.join(r.get('exhaustion_reasons') or []) or 'clean'}")
        shown = h["ready"][:15] + [r for r in h["watchlist"] if r.get("setup_state") == "armed"][:10] + [r for r in h["watchlist"] if r.get("setup_state") != "armed"][:3]
        for r in shown:
            arm_txt = f" | {r['setup_state'].upper()} {r['arming_criteria_met']}/8" + (f" arm order {r['arm_order_price']}" if r.get("arm_order_price") else "") + (f" retest {r['pullback_retest_zone']}" if r.get("pullback_retest_zone") else "") + \
                      (f" failing {[k for k, v in r['arming_criteria_detail'].items() if not v]}" if r.get("setup_state") in ("watching",) else "") if r.get("setup_state") else ""
            L.append(f"  {r['status'].upper():9} {r['symbol']:12} tier {r['tier']} score {r['score']} cov {r['coverage_pct']}% entry {r['entry_price']} stop {r['stop_price']} "
                     f"({r['risk_pct']}%) T1 {r['t1_price']} T2 {r['t2_price']} rr1 {r['rr_to_t1']} | {r.get('levels_method')}: stop {r.get('stop_basis')}, T1 {r.get('t1_basis', 'mechanical')}, T2 {r.get('t2_basis', 'mechanical')}"
                     f"{'' if r.get('sessions_since_breakout') is None else f' | breakout {r['sessions_since_breakout']} session(s) ago, entry +{r.get('extension_pct')}% over the pivot'}{arm_txt} | {r['key_thesis']}")
    L.append(f"summary {json.dumps(out.get('summary'))}")
    return "\n".join(L)


def log_markdown(md: str) -> int:
    n = 0
    for line in md.splitlines():
        for i in range(0, max(len(line), 1), 1400):
            log.info("%s%s", LOG_PREFIX, line[i:i + 1400])
            n += 1
    return n


def run(conn=None, trigger: str = "manual") -> dict:
    from ingest import connect
    import surge_data as SD
    own = conn is None
    conn = conn or connect()
    t0 = time.time()
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "End-of-day report on stored data. Not a trade signal."}
    try:
        ctx = SD.build_ctx(conn)
        try:                                                                           # Event-desk earnings tag (shadow): results / board-event dates for the report's rows
            V3C.load_events(conn)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|V3C|ERROR|load events")

        def is_holiday(d):                                                             # the fill date is an estimate: a failed calendar lookup falls back to weekdays only
            try:
                import market_calendar as MC
                return MC.is_trading_holiday(conn, d)
            except Exception:                                                          # noqa: BLE001
                conn.rollback()
                return False
        out.update(compute(ctx, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m), is_holiday=is_holiday))
        if R25.mode("range_sizing") == "shadow":
            R25.flush_range(conn)                                                         # R-125: range-band shadow comparison into swing.surge_range_shadow (never raises)
        try:                                                                           # R-131: parallel setup detectors (SURGE_DET_*: off | shadow); own table and log only, never touches `out`
            import surge_detectors as DET
            if DET.active():
                DET.run_shadow(ctx, conn)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|DET|ERROR (the report is unaffected)")
        try:                                                                           # R-135: the sequential-gate shadow engine (SURGE_GATES off | shadow); own tables and log only, never touches the report
            import surge_gates as SG
            if SG.mode() == "shadow":
                SG.run_shadow(ctx, conn)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|GATES|ERROR (the report is unaffected)")
        if TV2.mode() == "shadow":
            TV2.flush(conn)                                                               # R-127: setup tags v2 shadow into swing.surge_tags_v2_shadow (never raises)
        import surge_acc_v2 as AV2
        if AV2.mode() == "shadow":
            AV2.flush(conn)                                                               # R-128: accumulation / smart-money v2 shadow into swing.surge_accv2_shadow (never raises)
        if RW.mode() == "shadow":
            RW.flush(conn)                                                               # R-125: the buffered shadow records into swing.surge_rework_shadow (never raises)
        try:                                                                           # 79e24f4 comparator: only when Phase 1 is `on`; logs what 79e24f4 would have surfaced, never touches `out`
            import surge_v3_cmp as CMP
            if CMP.active():
                CMP.compare_report(ctx, out, prog=lambda m: log.info("%scmp progress %s", LOG_PREFIX, m), is_holiday=is_holiday)
        except Exception:                                                              # noqa: BLE001
            log.exception("79e24f4 comparator failed (the report is unaffected)")
        try:                                                                           # Item 9a: original_* / current_* fields, intraday locks, the daily history (SURGE_V3_LEVELS); never able to fail the report
            LV.annotate_report(conn, out)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|LEVELS|ERROR annotate (the report is stored without the level annotations)")
        try:                                                                           # 17 Dec (owner): WEAK_CONVICTION, the bottom third of the conviction ranking (SURGE_WEAK_CONV off | shadow | on); never able to fail the report
            import surge_weak as WK
            WK.apply(out)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|WEAK|ERROR (the report is stored without the weak-conviction marks)")
        try:                                                                           # R-130 (owner, 23 Dec): near / medium converted rows other than Stage 1 alone are 0R watch-only (SURGE_D1_SPLIT off | shadow | on)
            import surge_d1_split as DS
            DS.apply(out)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|D1SPLIT|ERROR (converted rows after the failure keep their D1 size)")
        if TRI.mode() != "off":                                                        # the three tiers (owner 15 Dec 04:12 IST); never able to fail the report: on an error the report is stored with every row in `watchlist`
            try:
                TRI.apply(conn, out)
                if TRI.mode() == "on":
                    out["summary"] = summary(out)
            except Exception:                                                          # noqa: BLE001
                conn.rollback()
                log.exception("SURGE|TRIAGE|ERROR (the report is stored without the three tiers)")
        try:                                                                           # SURGE_V3C_STOP=on: the live stop's daily monitor (log + surge_v3c_monitor); never able to fail the report
            V3C.live_monitor(conn, out)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|V3C|ERROR|live monitor")
        try:                                                                           # Event-desk earnings tag rows (shadow only); never able to fail the report
            V3C.persist_event_tags(conn, out)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|V3C|ERROR|event tags")
        last = ctx.day(len(ctx.panels.cal) - 1)
        out["stale"] = (datetime.now(timezone.utc).date() - last).days > STALE_DAYS
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge report failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge report")
    try:
        log_markdown(render(out))
    finally:
        try:                                                                           # shadow rows (SURGE_P0_PERSIST=on): written AFTER the report is stored, add-only, never able to fail it
            import surge_shadow_store as SSS
            if SSS.ON:
                log.info("%sshadow rows %s", LOG_PREFIX, SSS.flush(conn, source="surge_report"))
        except Exception:                                                              # noqa: BLE001
            log.exception("surge_shadow_rows flush failed (the report is unaffected)")
        if own:
            conn.close()
    return out


def read_latest(conn) -> dict | None:
    with conn.cursor() as cur:
        cur.execute("select value, updated_at from engine_settings where key = %s", (KEY,))
        r = cur.fetchone()
    if not r:
        return None
    v = r[0] if isinstance(r[0], dict) else json.loads(r[0])
    v["stored_at"] = str(r[1])
    return v

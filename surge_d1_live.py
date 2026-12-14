"""
surge_d1_live.py — D1-LIVE: the live-path conversions of the D1 v5 determination (owner's order of 12 Dec 2026, 19:11 IST). Built locally; not pushed; OFF by default. NO LIVE SWITCH WITHOUT THE OWNER'S APPROVAL.

D1 v5 (shadow, `surge_p0.py`) logged what the live funnel would keep if its eliminations became size / entry-timing modifiers. This module is the same set of conversions, in the live report
(`surge_report.compute`), each behind its own switch:

  tier    SURGE_P0_D1_TIER     `below_tier_cut` (no tier) rows are KEPT, tier "C", size floor 0.25R, `below_cut: true`, `would_be_tier: null`; Tier C rows (size 0.0 today) are lifted to the 0.25R floor
  notact  SURGE_P0_D1_NOTACT   `not_actionable` rows (3% below the 52-week high and no 6-month RS high) are KEPT as WATCHLIST rows, floor 0.25R, `d1_converted: ["not_actionable"]`, with their distance below the high
  stage   SURGE_P0_D1_STAGE    `failed_stage` Stage 1 on NEAR and MEDIUM (long already passes Stage 1) is KEPT as a WATCHLIST row tagged `stage_path: "graduate"`, floor 0.25R. Stage 3 and Stage 4 stay
                               setup-validity rejects (`failed_stage`, counted). THE CORE DESK IS ARCHIVED: a graduate is a labelled, floor-sized watchlist row on the existing range-band trigger, not a Core route.
  rsi     SURGE_P0_D1_RSI      the exhaustion gate's legs named in SURGE_P0_D1_WARN_LEGS (default `rsi,extension` per R-42: RSI above 75 / 80, price too far above the 50-day EMA) stop EXCLUDING and become a warning (`exhaustion_warning`) when they are the ONLY
                               failing legs. Any other failing leg (up_streak, parabolic, climax, divergence) still excludes. `exhaustion_pass` stays true on a warned row.

  SURGE_P0_D1_LIVE = off | on, default OFF. It does NOT follow the Phase 1 master. A sub-switch that is not set follows SURGE_P0_D1_LIVE; one that is set overrides it. An invalid value is off, at ERROR.
  With every switch off the report is byte-identical to the report without this module (the golden hash). With a conversion on, every row that was surfaced before is unchanged except its place in the order and the
  Tier C floor; the rows added are the converted ones, placed by conviction like every other row (R-46: no sort-last, display cap 100), each carrying `d1_converted` (the UI's CONVERTED badge).
  While any conversion is on, the D1 / D2 shadow ledger is not kept (its "restored" sets would no longer be restored); a `SURGE|D1LIVE|SUMMARY` line per horizon says what was converted.
Writes nothing but the report rows and log lines. No table, no migration. Rollback: set SURGE_P0_D1_LIVE=off.
"""
from __future__ import annotations

import logging
import re
import os

import numpy as np

log = logging.getLogger("surge.d1live")
MASTER = "SURGE_P0_D1_LIVE"
NAMES = ("tier", "notact", "stage", "rsi")
ENV = {"tier": "SURGE_P0_D1_TIER", "notact": "SURGE_P0_D1_NOTACT", "stage": "SURGE_P0_D1_STAGE", "rsi": "SURGE_P0_D1_RSI"}
FLOOR_R = float(os.environ.get("SURGE_P0_FLOOR_R", "0.25"))
EXH_LEGS = ("rsi", "extension", "up_streak", "parabolic", "climax", "divergence")
GRADUATE_HORIZONS = ("near", "medium")


def _onoff(name: str, raw) -> str | None:
    if raw is None or str(raw).strip() == "":
        return None
    v = str(raw).strip().lower()
    if v not in ("off", "on"):
        log.error("%s=%r is not off|on; using off", name, raw)
        return "off"
    return v


def modes(env=None) -> dict:
    """{tier, notact, stage, rsi: bool}. All False by default."""
    env = os.environ if env is None else env
    m = _onoff(MASTER, env.get(MASTER)) or "off"
    out = {}
    for k in NAMES:
        own = _onoff(ENV[k], env.get(ENV[k]))
        out[k] = (own if own is not None else m) == "on"
    return out


DEFAULT_WARN_LEGS = "rsi,extension"                                            # R-42 (owner, 12 Dec 19:40 IST): rsi AND extension; divergence and volume climax stay blocks


def warn_legs(env=None) -> tuple:
    """The exhaustion legs that become warnings (default `rsi,extension`; up_streak, parabolic, climax and divergence stay blocks). An unknown leg name is logged at ERROR and ignored."""
    env = os.environ if env is None else env
    raw = (env.get("SURGE_P0_D1_WARN_LEGS") or DEFAULT_WARN_LEGS)
    legs = tuple(x.strip().lower() for x in raw.split(",") if x.strip())
    bad = [x for x in legs if x not in EXH_LEGS]
    if bad:
        log.error("SURGE_P0_D1_WARN_LEGS has unknown legs %s (known: %s); ignored", bad, ",".join(EXH_LEGS))
    return tuple(x for x in legs if x in EXH_LEGS)


def stage_converts(st, hn: str) -> bool:
    """Stage 1 on near and medium only. Stage 3 / 4 stay setup-validity rejects; Stage 2 passes today; long already passes Stage 1."""
    return st == 1 and hn in GRADUATE_HORIZONS


def convert_not_actionable(b, j) -> dict:
    """The trigger dict of a not_actionable row kept as a WATCHLIST row (the same shape surge_p0's shadow pipeline builds), with its distance below the 52-week high."""
    h52 = b.high52[j]
    pct = round(float((1.0 - b.c[j] / h52) * 100.0), 2) if np.isfinite(h52) and h52 > 0 else None
    return {"status": "watchlist", "near_high": False, "rs_6m_high": False, "failed_breakout": False, "converted_not_actionable": True, "pct_below_52w_high": pct}


def floor_size(mult: float) -> float:
    return max(float(mult), FLOOR_R)


def tier_label(conv: list, tier: str) -> str:
    if "below_tier_cut" in conv:
        return f"{tier}: below the conviction cut, floor size {FLOOR_R:g}R, watchlist"
    return f"{tier}: floor size {FLOOR_R:g}R, watchlist"


PRE_TRIGGER_NOTE = "converted WATCHLIST - pre-trigger; full size on trigger"
_RANGE_COND = re.compile(r"\s*\|\s*[\d.]+R size: .*$")                         # the range band's own size sentence (surge_trigger_types.size_note)
_RANGE_LABEL = re.compile(r"\s+—\s+[\d.]+R$")                                  # the " — 0.75R" suffix of a pullback trigger label


def cap_pre_trigger(row: dict, mult_before: float, coil_size: float | None = None) -> dict:
    """Owner's ruling of 15 Dec 03:20 IST: a CONVERTED row that is still a pre-trigger WATCHLIST row (not_actionable, below_tier_cut, Stage 1) carries an EFFECTIVE size of the floor (0.25R), never the
    tier's natural size (the contradiction was 'A: floor size 0.25R' beside size_multiple 1.0). The natural size (tier x range x regime, never below the floor) is kept as `on_trigger_size` and
    comes back when the row triggers, becomes READY or ARMED (those rows never reach this function). A COILING size (0.25 / 0.5R) may lift the effective size, never above 0.5R. Edits `row` in place
    and returns it; a row that is not converted, or not a plain WATCHLIST row, is returned untouched."""
    if not row.get("d1_converted") or row.get("status") != "watchlist" or row.get("setup_state") == "armed":
        return row
    rm = row.get("range_size_multiplier")
    rg = row.get("regime_size_mult")
    natural = max(float(mult_before) * (float(rm) if rm is not None else 1.0) * (float(rg) if rg is not None else 1.0), FLOOR_R)
    eff = FLOOR_R if coil_size is None else min(max(FLOOR_R, float(coil_size)), 0.5)
    natural = round(max(natural, eff), 4)
    tier = row.get("tier")
    row.update({"size_multiple": eff, "size_effective_r": eff, "size_state": "pre_trigger_cap", "on_trigger_size": natural, "size_before_cap": row.get("size_multiple"),
                "floor_binding": True,
                "size_note": f"Pre-trigger size {eff:g}R ({PRE_TRIGGER_NOTE}). On trigger: {natural:g}R (tier x range x regime; Tier C stays at the {FLOOR_R:g}R floor)."})
    row["tier_label"] = (f"{tier}: below the conviction cut, {eff:g}R ({PRE_TRIGGER_NOTE}: {natural:g}R)" if "below_tier_cut" in row["d1_converted"]
                         else f"{tier}: {eff:g}R ({PRE_TRIGGER_NOTE}: {natural:g}R)")
    suffix = f"{eff:g}R now, {natural:g}R on trigger"                                  # owner's R-72 (bug 3): ONE size on the card; the range multiplier strings are replaced, never shown beside it
    tc, tl = row.get("trigger_condition"), row.get("trigger_label")
    if tc:
        row["trigger_condition"] = f"{_RANGE_COND.sub('', tc)} | Size: {suffix}"
    if tl:
        row["trigger_label"] = f"{_RANGE_LABEL.sub('', tl)} — {suffix}"
    return row


def exhaustion_warn(exh: dict, legs: tuple) -> tuple[dict, bool]:
    """(exh', warned). When the exhaustion gate failed ONLY on legs in `legs`, the row passes with `exhaustion_warning` (the gate's own reasons for those legs). Anything else is returned unchanged."""
    if not exh or exh.get("exhaustion_pass") is not False:
        return exh, False
    trig = list(exh.get("exhaustion_triggers") or [])
    if not trig or any(t not in legs for t in trig):
        return exh, False
    out = dict(exh)
    out["exhaustion_warning"] = list(exh.get("exhaustion_reasons") or [])
    out["exhaustion_warning_legs"] = trig
    out["exhaustion_pass"] = True
    out["exhaustion_reasons"] = []
    return out, True


def row_fields(conv: list, tier: str, mult_before: float, size: float, stage: int | None, warned_legs: list | None, would_be_tier, lifted: bool = False) -> dict:
    """The fields a converted, floor-lifted or warned row carries beyond the live row. Empty for an untouched row."""
    out = {}
    if lifted:
        out.update({"tier_label": tier_label([], tier), "size_before_floor": mult_before, "size_floor_r": FLOOR_R, "floor_binding": True})
    if conv:
        out.update({"d1_converted": list(conv), "tier_label": tier_label(conv, tier), "size_before_floor": mult_before, "size_floor_r": FLOOR_R, "floor_binding": size > mult_before + 1e-12})
        if "below_tier_cut" in conv:
            out.update({"below_cut": True, "would_be_tier": would_be_tier})
        if "stage_graduate_to_core" in conv:
            out.update({"stage_path": "graduate", "stage_value": stage})
    if warned_legs:
        out["exhaustion_warning_legs"] = list(warned_legs)
    return out

"""
surge_trigger_types.py — RANGE-AWARE TRIGGER SELECTION, RANGE AS A SIZE INPUT, and the HARD EXHAUSTION BLOCK
(owner's order of 7 Dec 2026 evening, REVISED at 20:35 IST: "range becomes a SIZE input, not a gate; exhaustion is the only hard block").

The funnel gave every un-broken candidate one trigger, "break above the 52-week high", wherever the stock sat in its range. This module picks the trigger that fits where the stock is, and lets the
range position scale the position size. PURE: bars + the funnel's own numbers in, a dict out; no database, no scoring, no change to layers 1-9, 13, the arming criteria or the exhaustion thresholds.

Band (52-week range position, 0-100)   trigger_type        trigger (what the card and the intraday monitor use)                                   size
  0-30      reversal                    reclaim_200ma       the 200-day average while the close is below it, else the prior swing high (SWING_LOOK)   1.00R
  30-70     continuation                break_base_high     the base high: highest high of the last BASE_LOOK sessions (NOT the 52-week high)         1.00R
  70-90     continuation                pullback_20ema      pullback to the 20EMA and a reclaim OR break of the recent pivot (PIVOT_LOOK)              0.75R
  90-98     late-range                  pullback_20ema      the same two legs                                                                          0.50R
  98-100    top of the range            pullback_20ema      the same two legs                                                                          0.25R
  ARMED (any range)                     armed_buystop       buy-stop at the pivot +0.25% (the arming sub-layer's own order); exempt from the bands     1.00R
  EXHAUSTED (any range)                 no_trigger          EXCLUDED with the gate's reasons                                                           0
  (range unknown: the old 52-week-high breakout is kept, trigger_type legacy_52w_breakout; nothing is dropped for missing data.)

READY / LATE rows are not range-gated: they keep their state and carry the band's size multiplier (and a size note below 1.0R). The only thing that removes a row is the exhaustion gate.

Bands, the size multipliers, the lookbacks (40 / 60 / 20 sessions), the 0.25 ATR reclaim buffer and the 1.5x volume wording are hand-set design values, not fitted or backtested.

Hard exhaustion block: a row (READY, LATE, ARMED, WATCHING or WATCHLIST) that fails the exhaustion gate cannot hold any of those states: it goes to EXCLUDED with the gate's reasons
(exhaustion_excluded_reason). The gate's thresholds are unchanged. Nothing is dropped silently: every excluded row keeps its fields, with exclusion_kind / exclusion_reason / trigger_type "no_trigger".

SURGE_TRIGTYPE_MODE  on (default) | shadow (compute the fields and counts, move nothing, change no trigger) | off (the funnel exactly as before this module).
"""
from __future__ import annotations

import os

import numpy as np

MODE = os.environ.get("SURGE_TRIGTYPE_MODE", "on").strip().lower()
BASE_LOOK = int(os.environ.get("SURGE_TT_BASE_LOOK", "40"))
SWING_LOOK = int(os.environ.get("SURGE_TT_SWING_LOOK", "60"))
PIVOT_LOOK = int(os.environ.get("SURGE_TT_PIVOT_LOOK", "20"))
RECLAIM_ATR = float(os.environ.get("SURGE_TT_RECLAIM_ATR", "0.25"))
BANDS = ("0-30", "30-70", "70-90", "90-98", "98-100")
SIZE = {"0-30": 1.0, "30-70": 1.0, "70-90": 0.75, "90-98": 0.5, "98-100": 0.25}              # the order's size multipliers (R fraction by range band)
TYPES = ("reclaim_200ma", "break_base_high", "pullback_20ema", "armed_buystop", "no_trigger")
GROUP_ORDER = ("armed_buystop", "reclaim_200ma", "break_base_high", "pullback_20ema", "legacy_52w_breakout")
GROUP_LABEL = {"armed_buystop": "ARMED — buy-stop at the pivot", "reclaim_200ma": "Reclaim of 200MA", "break_base_high": "Break of base high",
               "pullback_20ema": "Pullback to 20EMA OR break of recent pivot", "legacy_52w_breakout": "52-week-high breakout (range unknown)"}


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _px(x) -> str:
    return f"{x:,.2f}"


def range_band(pct) -> str | None:
    """The order's band of a 52-week range position (0-100). Edges: 30, 70, 90 and 98 belong to the band above them."""
    if pct is None or not np.isfinite(pct):
        return None
    if pct < 30:
        return "0-30"
    if pct < 70:
        return "30-70"
    if pct < 90:
        return "70-90"
    if pct < 98:
        return "90-98"
    return "98-100"


def size_multiplier(pct) -> float | None:
    """The R-fraction the range position allows (1.0 / 1.0 / 0.75 / 0.5 / 0.25); None when the range is unknown."""
    return SIZE.get(range_band(pct))


def size_note(pct) -> str | None:
    m = size_multiplier(pct)
    if m is None or m >= 1.0:
        return None
    return f"{m:g}R size: {pct:.0f}% of the 52-week range ({range_band(pct)} band) — range scales the size, it does not block the trade"


def size_fields(pct) -> dict:
    """The size fields every surfaced row carries (READY, LATE, WATCHING, ARMED excepted: see armed_fields)."""
    return {"range_band": range_band(pct), "range_size_multiplier": size_multiplier(pct), "size_note": size_note(pct), "range_exempt": False}


def armed_fields(pct) -> dict:
    """ARMED is exempt from the range bands: it keeps its buy-stop and a full 1.0R at any range (the arming criteria already require the coil, the volume dry-up and the RS)."""
    return {"trigger_type": "armed_buystop", "trigger_group": "armed_buystop", "range_band": range_band(pct), "range_position_pct": pct, "range_size_multiplier": 1.0, "size_note": None,
            "range_exempt": True, "trigger_monitor": True}


def ready_fields(pct) -> dict:
    """A READY / LATE row (already broken out): no range gate, the band's size multiplier and note, nothing for the monitor to watch."""
    return {"trigger_type": "breakout_confirmed", "trigger_group": "ready", "range_position_pct": pct, "trigger_monitor": False, **size_fields(pct)}


def _hi(b, j: int, n: int) -> float | None:
    lo = j - n + 1
    if lo < 0:
        return None
    v = float(np.max(b.h[lo:j + 1]))
    return v if np.isfinite(v) and v > 0 else None


def select_trigger_type(b, j: int, range_pct, ready_vol: float = 1.5) -> dict:
    """The trigger for an UN-BROKEN, NON-ARMED candidate at bar j. Returns:
      trigger_type, trigger_group, range_band, range_size_multiplier, size_note, trigger_price, alt_trigger_price, trigger_condition, trigger_label, trigger_monitor (can the intraday monitor watch it),
      pullback_zone {ema20, reclaim} or None, trigger_basis (what the price is), and `unavailable` when an input was missing and the legacy trigger is kept.
    Nothing here blocks a trade: the range changes the size, never the existence of the trigger."""
    band = range_band(range_pct)
    c = float(b.c[j])
    atr = float(b.atr14[j]) if np.isfinite(b.atr14[j]) else None
    out = {"trigger_type": "legacy_52w_breakout", "trigger_group": "legacy_52w_breakout", "range_band": band, "range_size_multiplier": size_multiplier(range_pct), "size_note": size_note(range_pct),
           "range_exempt": False, "trigger_price": None, "alt_trigger_price": None, "trigger_condition": None, "trigger_label": None, "trigger_monitor": True, "pullback_zone": None,
           "trigger_basis": None, "unavailable": None}
    vol = f"volume {ready_vol:.1f}x+"
    sz = f" | {out['size_note']}" if out["size_note"] else ""

    def done(**kw):
        out.update(kw)
        return out

    if band is None:
        return done(unavailable="range_position_unknown")
    if band == "0-30":
        ma = float(b.sma200[j]) if np.isfinite(b.sma200[j]) else None
        swing = _hi(b, j, SWING_LOOK)
        if ma is not None and c < ma:
            alt = _tick(swing) if swing and swing > ma else None
            txt = f"Reclaim of 200MA at ₹{_px(_tick(ma))} on {vol}" + (f" OR reclaim of prior swing high at ₹{_px(alt)}" if alt else "")
            return done(trigger_type="reclaim_200ma", trigger_group="reclaim_200ma", trigger_price=_tick(ma), alt_trigger_price=alt, trigger_basis="200-day average", trigger_condition=txt,
                        trigger_label=f"Trigger: reclaim 200MA ₹{_px(_tick(ma))} on volume" + (f" (or swing high ₹{_px(alt)})" if alt else ""))
        if swing:
            txt = f"Reclaim of prior swing high at ₹{_px(_tick(swing))} on {vol}" + (" (200MA already reclaimed)" if ma is not None else "")
            return done(trigger_type="reclaim_200ma", trigger_group="reclaim_200ma", trigger_price=_tick(swing), trigger_basis=f"{SWING_LOOK}-session swing high", trigger_condition=txt,
                        trigger_label=f"Trigger: reclaim swing high ₹{_px(_tick(swing))} on volume")
        return done(unavailable="no_200ma_or_swing_high")
    if band == "30-70":
        base = _hi(b, j, BASE_LOOK)
        if base is None:
            return done(unavailable="no_base_high")
        return done(trigger_type="break_base_high", trigger_group="break_base_high", trigger_price=_tick(base), trigger_basis=f"{BASE_LOOK}-session base high",
                    trigger_condition=f"Break of base high at ₹{_px(_tick(base))} on {vol} average", trigger_label=f"Trigger: break of base high ₹{_px(_tick(base))} on volume")
    ema20 = float(b.ema20[j]) if np.isfinite(b.ema20[j]) else None
    if ema20 is None or atr is None:
        return done(unavailable="no_20ema_or_atr")
    zone = {"ema20": _tick(ema20), "reclaim": _tick(ema20 + RECLAIM_ATR * atr)}
    pivot = _hi(b, j, PIVOT_LOOK)
    if pivot is None:
        return done(unavailable="no_recent_pivot")
    m = out["range_size_multiplier"]
    return done(trigger_type="pullback_20ema", trigger_group="pullback_20ema", trigger_price=_tick(pivot), alt_trigger_price=zone["reclaim"], pullback_zone=zone, trigger_basis=f"{PIVOT_LOOK}-session pivot",
                trigger_condition=f"Pullback to 20EMA at ₹{_px(zone['ema20'])} with volume dry-up, reclaim ₹{_px(zone['reclaim'])} OR break of recent pivot at ₹{_px(_tick(pivot))}{sz}",
                trigger_label=f"Trigger: pullback to 20EMA ₹{_px(zone['ema20'])} (reclaim ₹{_px(zone['reclaim'])}) or break of pivot ₹{_px(_tick(pivot))}" + (f" — {m:g}R" if m < 1.0 else ""))


def exclusion(row: dict, exh_block: bool) -> dict | None:
    """Why a row is EXCLUDED, or None. Exhaustion is the ONLY reason (the gate's own reasons, verbatim). exh_block: the hard exhaustion block is on. The range never excludes."""
    if not (exh_block and row.get("exhaustion_pass") is False):
        return None
    reasons = list(row.get("exhaustion_reasons") or ["failed the exhaustion gate"])
    reason = "; ".join(reasons)
    sym = row.get("symbol", "")
    return {"exclusion_kind": "exhausted", "exclusion_kinds": ["exhausted"], "exclusion_reason": reason, "exhaustion_excluded_reason": reason,
            "exclusion_note": f"{sym} — exhausted ({reason}). Do not trade. Wait for a pullback to the 20EMA or for the exhaustion flags to clear."}


def apply_exclusion(row: dict, ex: dict) -> dict:
    """The row as it is listed under EXCLUDED: the trigger removed, the reason attached, size 0, everything else kept (nothing is dropped silently)."""
    out = {**row, **ex, "excluded": True, "trigger_type": "no_trigger", "trigger_group": "excluded", "trigger_monitor": False, "trigger_status": "excluded", "trigger_price": None,
           "trigger_label": f"Excluded — {ex['exclusion_reason']}", "fill_label": "No entry: excluded", "trigger_condition": ex["exclusion_note"], "pullback_zone": row.get("pullback_zone"),
           "range_size_multiplier": 0.0, "size_note": "size 0: excluded (exhausted)"}
    return out


def group_watchlist(rows: list) -> tuple[list, dict]:
    """The watchlist ordered by trigger group (the order's WATCHING grouping), score within a group, and {group: [symbols]} for the response."""
    rank = {g: i for i, g in enumerate(GROUP_ORDER)}
    ordered = sorted(rows, key=lambda r: (rank.get(r.get("trigger_group"), len(rank)), -(r.get("score") or 0)))
    groups: dict = {}
    for r in ordered:
        groups.setdefault(r.get("trigger_group") or "legacy_52w_breakout", []).append(r.get("symbol"))
    return ordered, groups

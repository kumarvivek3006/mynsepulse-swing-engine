"""
surge_trigger_types.py — RANGE-AWARE TRIGGER SELECTION and the HARD EXHAUSTION BLOCK (owner's order of 7 Dec 2026, evening).

The funnel gave every un-broken candidate one trigger, "break above the 52-week high", wherever the stock sat in its range (the ACUTAAS card: 99% of the range, 15% over the 50-day average,
yet told to wait for a 52-week-high breakout). This module picks the trigger that fits where the stock is. PURE: bars + the funnel's own numbers in, a dict out; no database, no scoring,
no change to layers 1-9, 13, the arming criteria or the exhaustion thresholds.

Band (52-week range position, 0-100)   trigger_type        trigger price (what the card and the intraday monitor use)
  0-30      reversal                    reclaim_200ma       the 200-day average while the close is below it, else the prior swing high (highest high of the last SWING_LOOK sessions)
  30-70     continuation                break_base_high     the base high: highest high of the last BASE_LOOK sessions (NOT the 52-week high)
  70-90     continuation                pullback_20ema      the recent pivot (highest high of the last PIVOT_LOOK sessions) = the "break of recent pivot" leg; the pullback leg (20EMA, and a
                                                            reclaim level 0.25 ATR above it) is carried in pullback_zone
  90-95     cautious                    pullback_20ema      the 20EMA reclaim level; PULLBACK ONLY, no fresh-breakout entry; the intraday monitor does not watch it (trigger_monitor false)
  95-100    BLOCKED                     no_trigger          none: the row moves to EXCLUDED with its reason
  (range unknown: the old 52-week-high breakout is kept, trigger_type legacy_52w_breakout; nothing is dropped for missing data.)

Bands are the order's; the lookbacks (40 / 60 / 20 sessions), the 0.25 ATR reclaim buffer and the 1.5x volume wording are hand-set design values, not fitted or backtested.

Hard exhaustion block: a row (READY, LATE, ARMED, WATCHING or WATCHLIST) that fails the exhaustion gate cannot hold any of those states: it goes to EXCLUDED with the gate's reasons. The gate's
thresholds are unchanged; only what a failure DOES changes. Nothing is dropped silently: every excluded row keeps its fields, with exclusion_kind / exclusion_reason / trigger_type "no_trigger".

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
BANDS = ("0-30", "30-70", "70-90", "90-95", "95-100")
TYPES = ("reclaim_200ma", "break_base_high", "pullback_20ema", "no_trigger")
GROUP_ORDER = ("reclaim_200ma", "break_base_high", "pullback_20ema", "cautious_pullback_only", "legacy_52w_breakout")
GROUP_LABEL = {"reclaim_200ma": "Reclaim of 200MA", "break_base_high": "Break of base high", "pullback_20ema": "Pullback to 20EMA (or break of recent pivot)",
               "cautious_pullback_only": "Cautious — pullback only", "legacy_52w_breakout": "52-week-high breakout (range unknown)"}


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _px(x) -> str:
    return f"{x:,.2f}"


def range_band(pct) -> str | None:
    """The order's band of a 52-week range position (0-100). Edges: 30, 70, 90 and 95 belong to the band above them."""
    if pct is None or not np.isfinite(pct):
        return None
    if pct < 30:
        return "0-30"
    if pct < 70:
        return "30-70"
    if pct < 90:
        return "70-90"
    if pct < 95:
        return "90-95"
    return "95-100"


def _hi(b, j: int, n: int) -> float | None:
    lo = j - n + 1
    if lo < 0:
        return None
    v = float(np.max(b.h[lo:j + 1]))
    return v if np.isfinite(v) and v > 0 else None


def select_trigger_type(b, j: int, range_pct, ready_vol: float = 1.5) -> dict:
    """The trigger for an UN-BROKEN candidate at bar j. Returns:
      trigger_type, trigger_group, range_band, trigger_price (None when blocked), alt_trigger_price, trigger_condition, trigger_label, trigger_monitor (can a cross-above poll watch it),
      blocked, cautious, pullback_zone {ema20, reclaim} or None, trigger_basis (what the price is), and `unavailable` when an input was missing and the legacy trigger is kept."""
    band = range_band(range_pct)
    c = float(b.c[j])
    atr = float(b.atr14[j]) if np.isfinite(b.atr14[j]) else None
    out = {"trigger_type": "legacy_52w_breakout", "trigger_group": "legacy_52w_breakout", "range_band": band, "trigger_price": None, "alt_trigger_price": None, "trigger_condition": None,
           "trigger_label": None, "trigger_monitor": True, "blocked": False, "cautious": False, "pullback_zone": None, "trigger_basis": None, "unavailable": None}
    vol = f"volume {ready_vol:.1f}x+"

    def done(**kw):
        out.update(kw)
        return out

    if band is None:
        return done(unavailable="range_position_unknown")
    if band == "95-100":
        return done(trigger_type="no_trigger", trigger_group="no_trigger", blocked=True, trigger_monitor=False, trigger_condition="No trigger: at the top of the 52-week range (exhaustion risk). Do not chase",
                    trigger_label="No trigger — excluded: at the range high")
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
    if band == "70-90":
        pivot = _hi(b, j, PIVOT_LOOK)
        if pivot is None:
            return done(unavailable="no_recent_pivot")
        return done(trigger_type="pullback_20ema", trigger_group="pullback_20ema", trigger_price=_tick(pivot), alt_trigger_price=zone["reclaim"], pullback_zone=zone, trigger_basis=f"{PIVOT_LOOK}-session pivot",
                    trigger_condition=f"Pullback to 20EMA at ₹{_px(zone['ema20'])} with volume dry-up, reclaim ₹{_px(zone['reclaim'])} OR break of recent pivot at ₹{_px(_tick(pivot))}",
                    trigger_label=f"Trigger: pullback to 20EMA ₹{_px(zone['ema20'])} (reclaim ₹{_px(zone['reclaim'])}) or break of pivot ₹{_px(_tick(pivot))}")
    return done(trigger_type="pullback_20ema", trigger_group="cautious_pullback_only", trigger_price=zone["reclaim"], pullback_zone=zone, trigger_basis="20EMA reclaim", cautious=True, trigger_monitor=False,
                trigger_condition=f"Pullback to 20EMA only — do not buy a fresh breakout at this range. Watch for a pullback to ₹{_px(zone['ema20'])} and a reclaim above ₹{_px(zone['reclaim'])}",
                trigger_label=f"Cautious: pullback to 20EMA ₹{_px(zone['ema20'])}, reclaim ₹{_px(zone['reclaim'])} only — no breakout entry")


def exclusion(row: dict, exh_block: bool) -> dict | None:
    """Why a row is EXCLUDED, or None. exhaustion first (the gate's own reasons), then the range block (an un-broken row flagged range_blocked: 95-100). exh_block: the hard exhaustion block is on."""
    reasons, kinds = [], []
    if exh_block and row.get("exhaustion_pass") is False:
        kinds.append("exhausted")
        reasons += list(row.get("exhaustion_reasons") or ["failed the exhaustion gate"])
    if row.get("range_blocked"):
        kinds.append("range_blocked")
        reasons.append(f"at {row.get('range_position_52w')}% of the 52-week range (95-100: no trigger)")
    if not kinds:
        return None
    kind = "exhausted" if "exhausted" in kinds else "range_blocked"
    sym = row.get("symbol", "")
    where = "exhausted, at range high" if len(kinds) == 2 else "exhausted" if kind == "exhausted" else "at range high, no trigger"
    return {"exclusion_kind": kind, "exclusion_kinds": kinds, "exclusion_reason": "; ".join(reasons),
            "exclusion_note": f"{sym} — {where}. Do not trade. Wait for a pullback to the 20EMA or for the range position to fall back into 30-70%."}


def apply_exclusion(row: dict, ex: dict) -> dict:
    """The row as it is listed under EXCLUDED: the trigger removed, the reason attached, everything else kept (nothing is dropped silently)."""
    out = {**row, **ex, "excluded": True, "trigger_type": "no_trigger", "trigger_group": "excluded", "trigger_monitor": False, "trigger_status": "excluded", "trigger_price": None,
           "trigger_label": f"Excluded — {ex['exclusion_reason']}", "fill_label": "No entry: excluded", "trigger_condition": ex["exclusion_note"], "pullback_zone": row.get("pullback_zone")}
    return out


def group_watchlist(rows: list) -> tuple[list, dict]:
    """The watchlist ordered by trigger group (the order's WATCHING grouping), score within a group, and {group: [symbols]} for the response."""
    rank = {g: i for i, g in enumerate(GROUP_ORDER)}
    ordered = sorted(rows, key=lambda r: (rank.get(r.get("trigger_group"), len(rank)), -(r.get("score") or 0)))
    groups: dict = {}
    for r in ordered:
        groups.setdefault(r.get("trigger_group") or "legacy_52w_breakout", []).append(r.get("symbol"))
    return ordered, groups

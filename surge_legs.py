"""
surge_legs.py — pre-entry validity and per-leg levels (owner's order R-72, 15 Dec 2026 03:36 IST: SOLARINDS / PAYTM / EMCURE).

WHAT WENT WRONG. A pullback-type WATCHLIST row has two ways to trigger: a break of the recent pivot, and a reclaim of the 20EMA. The row carried ONE entry / stop / T1 / T2, computed for the pivot leg
(entry = the pivot, stop = the closer of the 5-bar low and entry - k x ATR). When the pivot sits more than k x ATR above today's close, that stop is above the close, and above the reclaim price the card also
shows: "reclaim 19,841.50, stop 19,893.55". D1's `not_actionable` conversion keeps exactly those rows (3 to 25% under the high), so it made the defect visible. Nothing re-checked a converted row against the
current price.

THE RULE (R-72). Every pre-trigger WATCHLIST / ARMED row is checked leg by leg against the CLOSE:
  - a leg is the entry the row would be taken at (pivot break, 20EMA reclaim, base-high break, 200MA reclaim, the ARMED buy-stop) with ITS OWN stop / T1 / T2 (levels_for at that leg's entry);
  - a leg is INVALID when its levels are not in order (stop < entry < T1 < T2), when the close is at or below its stop, or when its risk exceeds the horizon cap;
  - a row with at least one valid leg stays on the WATCHLIST and shows the levels of its first valid leg (the other leg is named as invalid); a row with NO valid leg is INVALIDATED and moves to the
    EXCLUDED list with `exclusion_kind: "invalidated"` and the reason (the UI already shows an excluded row under SKIPPED: INVALIDATED, with the reason line). It is re-surfaced only when a later report
    finds a valid leg again (every report starts from the candidates, nothing is remembered).
  - the stop of a leg can be an ATR-cap artefact (entry - k x ATR, not a chart level) or a structural level. `invalid_kind` says which: `stop_above_close_cap` (the entry is more than k ATR above the
    close, structure intact) or `stop_above_close_structure` (the close is under the swing low). SURGE_INVALID_CAP=off keeps the cap-derived ones as valid rows tagged `far_from_trigger`.

SWITCHES. SURGE_INVALID_GATE = off (default, the report is byte-identical) | shadow (logs what it would do, changes nothing) | on. SURGE_INVALID_CAP = on (default, as ordered) | off.
"""
from __future__ import annotations

import os

LEVEL_KEYS = ("entry_price", "stop_price", "t1_price", "t2_price", "risk_pct", "rr_to_t1", "rr_to_t2", "stop_distance", "stop_atr", "t1_pct", "t2_pct", "atr14", "stop_basis", "t1_basis", "t2_basis",
              "resistance_below_t1", "trail_ladder", "trail_refs", "time_stop_sessions", "trail_plan_text", "levels_method")
LABELS = {"pivot_break": "Pivot break", "pullback_reclaim": "20EMA reclaim", "break_base_high": "Base-high break", "reclaim_200ma": "Reclaim", "armed_buystop": "ARMED buy-stop",
          "legacy_52w_breakout": "52-week-high break"}


def mode(env=None) -> str:
    v = str((env if env is not None else os.environ).get("SURGE_INVALID_GATE", "off")).strip().lower()
    return v if v in ("shadow", "on") else "off"


def cap_invalid(env=None) -> bool:
    return str((env if env is not None else os.environ).get("SURGE_INVALID_CAP", "on")).strip().lower() != "off"


def _px(x) -> str:
    return f"{x:,.2f}"


def stop_kind(basis) -> str:
    """`cap` when the stop is entry - k x ATR (a risk construct, not a chart level), else `structure` (a swing low / base low)."""
    return "cap" if basis and "ATR" in str(basis) else "structure"


def make_leg(name: str, lv: dict | None, close: float, risk_cap: float, count_cap: bool = True) -> dict:
    """One leg, with its validity against the close. `_lv` (the full level dict) rides along for `apply` and is dropped before the row is stored."""
    out = {"leg": name, "label": LABELS.get(name, name), "valid": False, "invalid_kind": None, "invalid_reason": None, "far_from_trigger": False, "_lv": lv}
    if lv is None:
        out.update(invalid_kind="no_levels", invalid_reason="no usable levels at this entry")
        return out
    e, s, t1, t2 = (float(lv[k]) for k in ("entry_price", "stop_price", "t1_price", "t2_price"))
    sk = stop_kind(lv.get("stop_basis"))
    out.update({"entry": e, "stop": s, "t1": t1, "t2": t2, "risk_pct": lv.get("risk_pct"), "rr_to_t1": lv.get("rr_to_t1"), "rr_to_t2": lv.get("rr_to_t2"), "stop_basis": lv.get("stop_basis"), "stop_kind": sk})
    if not (s < e < t1 < t2):
        out.update(invalid_kind="levels_out_of_order", invalid_reason=f"levels out of order (stop {_px(s)}, entry {_px(e)}, T1 {_px(t1)}, T2 {_px(t2)})")
    elif close <= s:
        if sk == "cap" and not count_cap:
            out.update(valid=True, far_from_trigger=True)
        else:
            out.update(invalid_kind="stop_above_close_cap" if sk == "cap" else "stop_above_close_structure",
                       invalid_reason=(f"last close {_px(close)} is at or below the stop {_px(s)}" + (f" ({lv.get('stop_basis')}: the entry {_px(e)} is more than the stop distance above the close)" if sk == "cap"
                                                                                                    else " (the close is under the structural low)")))
    elif lv.get("risk_pct") is not None and float(lv["risk_pct"]) > float(risk_cap):
        out.update(invalid_kind="risk_over_cap", invalid_reason=f"risk {lv['risk_pct']}% is over the {risk_cap:g}% horizon cap")
    else:
        out["valid"] = True
    return out


def public(leg: dict) -> dict:
    return {k: v for k, v in leg.items() if k != "_lv"}


def leg_text(leg: dict) -> str:
    if leg["valid"]:
        return (f"{leg['label']}: entry ₹{_px(leg['entry'])}, stop ₹{_px(leg['stop'])}, T1 ₹{_px(leg['t1'])}, T2 ₹{_px(leg['t2'])} (risk {leg['risk_pct']}%, R:R {leg['rr_to_t1']} / {leg['rr_to_t2']})"
                + (" — far from the trigger" if leg.get("far_from_trigger") else ""))
    return f"{leg['label']}: INVALID, {leg['invalid_reason']}"


def apply(row: dict, legs: list[dict]) -> dict:
    """Edits `row` in place: `trigger_legs` (the legs, without the internal level dicts), the first valid leg's levels as the row's own, the legs spelled out in `trigger_condition`; or, with no valid leg,
    `invalidated` / `invalid_kind` / `invalid_reason` for the caller to move the row. Returns the row."""
    row["trigger_legs"] = [public(g) for g in legs]
    ok = [i for i, g in enumerate(legs) if g["valid"]]
    if not ok:
        row.update({"invalidated": True, "invalid_kind": legs[0]["invalid_kind"] if len({g["invalid_kind"] for g in legs}) == 1 else "no_valid_leg",
                    "invalid_reason": "; ".join(f"{g['label']}: {g['invalid_reason']}" for g in legs)})
        return row
    near = [i for i in ok if not legs[i].get("far_from_trigger")]
    first = near[0] if near else ok[0]                                            # R-75: a leg that is really live beats one that is only valid because SURGE_INVALID_CAP=off lets its cap-derived stop sit above the close
    row["trigger_leg_shown"] = legs[first]["leg"]
    if first != 0:                                                                 # the first leg is not the one shown: the row shows the levels of the leg that is
        lv = legs[first]["_lv"]
        row.update({k: lv[k] for k in LEVEL_KEYS if k in lv})
        row["trail_plan"] = lv.get("trail_plan_text") or row.get("trail_plan")
    if len(legs) > 1:
        row["trigger_condition"] = f"{row.get('trigger_condition') or ''} | Levels per leg — " + " ; ".join(leg_text(g) for g in legs)
        if row.get("trigger_label"):
            row["trigger_label"] = f"{row['trigger_label']} · levels shown: {legs[first]['label']}" + ("" if all(g["valid"] for g in legs) else f" ({', '.join(g['label'] for g in legs if not g['valid'])} invalid)")
    if legs[first].get("far_from_trigger"):
        row["far_from_trigger"] = True
        row["trigger_condition"] = (f"{row.get('trigger_condition') or ''} | FAR FROM TRIGGER: the entry is more than the stop distance above the last close; the stop shown is the risk level that applies after the trigger "
                                    f"fires, not a level the price is above today")
    return row


def as_excluded(row: dict) -> dict:
    """The row as it is listed under EXCLUDED: INVALIDATED, the reason attached, size 0, the trigger removed (nothing is dropped silently; the legs stay on the row)."""
    reason = row["invalid_reason"]
    sym = row.get("symbol", "")
    return {**row, "excluded": True, "exclusion_kind": "invalidated", "exclusion_kinds": ["invalidated"], "exclusion_reason": reason, "exhaustion_excluded_reason": reason,
            "exclusion_note": f"{sym} — setup invalidated before entry ({reason}). Not a trade; it comes back only if a later report finds a valid leg.",
            "trigger_type": "no_trigger", "trigger_group": "invalidated", "trigger_monitor": False, "trigger_status": "invalidated", "trigger_price": None, "alt_trigger_price": None,
            "trigger_label": f"Invalidated — {reason}", "fill_label": "No entry: invalidated", "trigger_condition": f"{sym} — setup invalidated before entry ({reason}).",
            "range_size_multiplier": 0.0, "size_multiple": 0.0, "size_effective_r": 0.0, "size_note": "size 0: invalidated"}

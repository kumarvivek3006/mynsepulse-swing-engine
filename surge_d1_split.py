"""
surge_d1_split.py — R-130, THE D1 SIZE SPLIT (owner's answers of 23 Dec 2026, 00:16 IST). SURGE_D1_SPLIT = off (default) | shadow | on.

A D1 conversion keeps a row the funnel used to eliminate and gives it the 0.25R floor whatever the reason. The replay (claude/stage1_validation_21dec.md, spread over matched random stocks) says the reasons differ:
  Stage 1 ALONE (`stage_graduate_to_core` and nothing else)    +0.562R [+0.143, +1.045], n = 170: the only positive conversion -> stays at its live size (0.25R floor)
  below_tier_cut, not_actionable, the two together, or Stage 1 WITH either of them: -0.08R to -0.20R; all converted rows -0.102R, n = 43,683 -> size 0, watch-only
Evidence limits, kept on purpose: 170 trades, post hoc, neither half significant alone; the confirmation half of all converted rows is about zero (-0.020R).

SCOPE  near and medium only (SURGE_D1_SPLIT_HORIZONS, default `near,medium`), the horizons the replay covers. LONG converted rows keep their D1 size until there is long evidence.
WHAT MOVES under `on`: size_multiple, on_trigger_size and size_effective_r become 0.0 on the split rows, BEFORE AND AFTER THE TRIGGER (previous values under `*_before_split`), `d1_split` says why, the size texts say watch-only and an
`actionable_tier` is cleared (a watch-only row is not actionable). The row stays where it was: same list, score, tier, levels, triage place. A size-0 row opens no tracking trade (surge_trades' existing rule), so its forward sample stops.
NOT TOUCHED: natural rows, Tier C rows lifted to the floor without a conversion, RSI / extension warnings (not a conversion), open trades (sized at entry).
Runs after WEAK_CONVICTION, so that ranking is unchanged; a row already at 0 there keeps its own reason and is counted apart.
LOG  SURGE|D1SPLIT|SUMMARY|{h, mode, converted, zeroed, kept, sized_before, sized_after, by_type} per horizon.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter

log = logging.getLogger("surge.d1split")
STAGE1 = "stage_graduate_to_core"
SIZE_KEYS = ("size_multiple", "on_trigger_size", "size_effective_r")
NOTE = "size 0: watch-only (D1 conversion: {why}). No trade is opened, before or after the trigger."


def mode(env=None) -> str:
    v = str((os.environ if env is None else env).get("SURGE_D1_SPLIT", "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("SURGE_D1_SPLIT=%r is not off|shadow|on; using off", v)
        return "off"
    return v


def horizons(env=None) -> set:
    v = str((os.environ if env is None else env).get("SURGE_D1_SPLIT_HORIZONS", "near,medium"))
    return {x.strip().lower() for x in v.split(",") if x.strip()}


def watch_only(conv) -> bool:
    """True when a row's conversions put it at 0R: any conversion set other than exactly {Stage 1}."""
    return bool(conv) and set(conv) != {STAGE1}


def _zero(r: dict, why: str) -> None:
    for k in SIZE_KEYS:
        if r.get(k) is not None:
            r[f"{k}_before_split"] = r[k]
            r[k] = 0.0
    r["d1_split"] = {"size_r": 0.0, "why": why}
    r["size_note"] = NOTE.format(why=why)
    r["size_state"] = "d1_split_watch_only"
    if r.get("tier") is not None:
        r["tier_label"] = f"{r['tier']}: 0R watch-only (D1: {why})"
    for k, sep in (("trigger_condition", " | Size: "), ("trigger_label", " — ")):       # cap_pre_trigger's own size suffix ("0.25R now, 0.75R on trigger") must not survive beside a zero
        t = r.get(k)
        if t:
            head, s, tail = t.rpartition(sep)
            r[k] = f"{head if s and tail.endswith('R on trigger') else t}{sep}0R, watch-only"
    if isinstance(r.get("size_decomposition"), dict):
        d = r["size_decomposition"]
        r["size_decomposition"] = {**d, "size_after": 0.0, "formula": f"{d.get('formula') or 'D1 size'}, then 0R (D1 split, watch-only)"}
    if r.get("actionable_tier") is not None:
        r["actionable_tier_before_split"] = r["actionable_tier"]
        r["actionable_tier"] = None


def apply(out: dict, m: str | None = None) -> dict:
    """Edits the report's rows in place under `on`; returns {horizon: counts}. The caller guards it."""
    m = m or mode()
    res: dict = {}
    if m == "off":
        return res
    allowed = horizons()
    for hn, h in (out.get("horizons") or {}).items():
        rows = list(h.get("ready") or []) + list(h.get("watchlist") or [])
        before = sum(1 for r in rows if (r.get("size_multiple") or 0) > 0)
        in_scope = hn in allowed
        types, zeroed, already, kept = {}, 0, 0, 0
        for r in rows:
            conv = r.get("d1_converted")
            if not conv:
                continue
            why = "+".join(sorted(conv))
            hit = in_scope and watch_only(conv)
            t = types.setdefault(why, Counter())
            t["rows"] += 1
            if not hit:
                kept += 1
                t["kept"] += 1
            elif not ((r.get("size_multiple") or 0) > 0 or (r.get("on_trigger_size") or 0) > 0):
                already += 1                                                            # weak conviction, invalidated or deferred: its own reason stands
                t["already_zero"] += 1
            else:
                zeroed += 1
                t["zeroed"] += 1
                if m == "on":
                    _zero(r, why)
        c = {"h": hn, "mode": m, "in_scope": in_scope, "rows": len(rows), "converted": sum(t["rows"] for t in types.values()), "zeroed": zeroed, "already_zero": already, "kept": kept,
             "sized_before": before, "sized_after": before - sum(1 for r in rows if "size_multiple_before_split" in r and r["size_multiple_before_split"] > 0) if m == "on" else before,
             "by_type": {k: dict(v) for k, v in sorted(types.items())}}
        done, c["excluded_zeroed"] = {id(r) for r in rows}, 0                            # exhausted / excluded rows carry sizes too: they must not show a size the split takes away
        for lst in ("excluded", "skipped_exhausted"):
            for r in h.get(lst) or []:
                if not isinstance(r, dict) or id(r) in done:
                    continue
                done.add(id(r))
                if in_scope and watch_only(r.get("d1_converted")) and ((r.get("size_multiple") or 0) > 0 or (r.get("on_trigger_size") or 0) > 0):
                    c["excluded_zeroed"] += 1
                    if m == "on":
                        _zero(r, "+".join(sorted(r["d1_converted"])))
        res[hn] = c
        if m == "on":
            h.setdefault("counts", {})["d1_split"] = {k: v for k, v in c.items() if k not in ("h", "mode")}
        log.info("SURGE|D1SPLIT|SUMMARY|%s", json.dumps(c, sort_keys=True, separators=(",", ":")))
    return res

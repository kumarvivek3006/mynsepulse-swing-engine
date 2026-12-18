"""
surge_weak.py — WEAK_CONVICTION: the bottom third of the conviction ranking is Background / WATCHLIST only and is never sized for entry (owner's ruling of 17 Dec 2026 22:07 IST, item 2).

WHY. The 17 Dec placebo study (claude/day2_selection_and_regime_tests_17dec.md): the v2 conviction score does not pick winners at the top (top third +0.037R over matched random stocks, top decile -0.015R, nothing significant),
but its BOTTOM THIRD earns -0.114R [-0.209, -0.027] LESS than a matched random stock. The score works as an exclusion, not as an inclusion.

THE RULE. Per horizon, every row of the report (READY / LATE and WATCHLIST rows together) is ranked by its conviction score, best first; the bottom third of that ranking (rank r of n, r >= ceil(2n/3), the same thirds as
surge_v3c's allocation: `min(2, 3 * rank // n)` == 2) is WEAK_CONVICTION. Fewer than three rows: none. The thirds are of TODAY's rows, as the replay measured them.
  * the row keeps `weak_conviction` {third 3, rank, n, score} and `conviction_flag: "WEAK_CONVICTION"` (the badge; a filter on the field);
  * its size is 0: `size_multiple` and `on_trigger_size` become 0.0, the previous values are kept under `*_before_weak`;
  * a WATCHLIST row never reaches Core, even when it passes ARMED / WATCHING / proximity (surge_triage.decide reads the field): it goes to Background at once (no 3-session hysteresis), badge WEAK_CONVICTION;
  * a READY / LATE row stays on the READY list (an action row is always shown; nothing is deleted) with size 0 and the flag.
NOTHING IS ELIMINATED: the row is scanned, scored, logged and visible (Background pool, filter). A row whose conviction later rises out of the bottom third is a normal row again the next report.
Converted D1 rows are ranked with everyone else: those in the bottom third go to Background, not Core (the owner's note), which the counts report.

SWITCH  SURGE_WEAK_CONV = off (default; the report is byte-identical) | shadow (counts logged, rows unchanged) | on.
LOGS    SURGE|WEAK|SUMMARY|{h, rows, bottom_third, ready, watchlist, d1_converted, tiers, ...} per horizon.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter

log = logging.getLogger("surge.weak")
FLAG = "WEAK_CONVICTION"
TEXT = ("Bottom third of today's conviction ranking: on the 17 Dec 2026 replay these rows earned 0.114R less than matched random stocks. "
        "Background / WATCHLIST only, not sized for entry. Kept visible, not deleted.")


def mode(env=None) -> str:
    v = str((env if env is not None else os.environ).get("SURGE_WEAK_CONV", "off")).strip().lower()
    return v if v in ("shadow", "on") else "off"


def horizons(env=None) -> set:
    """The horizons the exclusion may ZERO. Owner's ruling of 18 Dec 2026 (R-105): only where it was validated, near and medium; the CSV replay produces no long-horizon rows, so long is suspended (rows pass through at their D1 size) until validated. SURGE_WEAK_HORIZONS (comma list) widens or narrows it."""
    v = str((env if env is not None else os.environ).get("SURGE_WEAK_HORIZONS", "near,medium"))
    return {x.strip().lower() for x in v.split(",") if x.strip()}


def third(n: int, rank: int) -> int:
    """0 top, 1 middle, 2 bottom (rank 0 = the best). The same as surge_v3c._thirds."""
    return min(2, (3 * rank) // max(n, 1))


def apply(out: dict, m: str | None = None) -> dict:
    """Marks (and under `on` zeroes) the bottom-third rows of every horizon in place; returns {horizon: counts}. Never raises into the caller's report (the caller wraps it)."""
    m = m or mode()
    res: dict = {}
    if m == "off":
        return res
    allowed = horizons()
    for hn, h in (out.get("horizons") or {}).items():
        rows = [("ready", r) for r in (h.get("ready") or [])] + [("watchlist", r) for r in (h.get("watchlist") or [])]
        n = len(rows)
        ranked = sorted(rows, key=lambda x: (-(x[1].get("score") if x[1].get("score") is not None else -1e9), str(x[1].get("symbol"))))
        bottom = [(rank, t, r) for rank, (t, r) in enumerate(ranked) if third(n, rank) == 2]
        cut = bottom[0][2].get("score") if bottom else None
        conv = [r for _, _, r in bottom if r.get("d1_converted")]
        c = {"h": hn, "mode": m, "rows": n, "bottom_third": len(bottom), "ready": sum(1 for _, t, _ in bottom if t == "ready"), "watchlist": sum(1 for _, t, _ in bottom if t == "watchlist"),
             "d1_converted": len(conv), "tiers": dict(Counter(str(r.get("tier")) for _, _, r in bottom)), "setup_states": dict(Counter(str(r.get("setup_state")) for _, _, r in bottom)),
             "rank_cut_score": cut, "armed_or_watching_in_bottom": sum(1 for _, _, r in bottom if r.get("setup_state") in ("armed", "watching"))}
        act = hn in allowed
        c["suspended"] = (m == "on" and not act)
        if m == "on" and act:
            for rank, t, r in bottom:
                r["weak_conviction"] = {"third": 3, "rank": rank + 1, "n": n, "score": r.get("score"), "text": TEXT}
                r["conviction_flag"] = FLAG
                for k in ("size_multiple", "on_trigger_size", "size_effective_r"):
                    if r.get(k) is not None:
                        r[f"{k}_before_weak"] = r[k]
                        r[k] = 0.0
                r["size_note"] = f"size 0: {FLAG} (bottom third of today's conviction ranking)"
                if r.get("trigger_condition"):
                    r["trigger_condition"] = f"{FLAG}: not sized for entry. {r['trigger_condition']}"
            h.setdefault("counts", {})["weak_conviction"] = len(bottom)
        res[hn] = c
        log.info("SURGE|WEAK|SUMMARY|%s", json.dumps(c, sort_keys=True, separators=(",", ":"), default=str))
    if m == "on":
        out["weak_conviction"] = {"mode": m, "horizons": {hn: {k: v for k, v in c.items() if k in ("rows", "bottom_third", "ready", "watchlist", "d1_converted", "suspended")} for hn, c in res.items()}}
    return res

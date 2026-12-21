"""
surge_v3_diff.py — the shadow-vs-live diff for Phase 1 (item 8; offline, imports nothing live except the report builder it is handed).

diff_reports(live, other) compares two Surge report dicts (the same market, two switch settings) row by row on (symbol, horizon):
  identical     the JSON of `other` equals `live` exactly (what SHADOW must give)
  per horizon   rows only in live / only in other / in both; for rows in both: which keys differ (and whether every difference is an additive v3_* key, or conviction-derived: score, tier,
                size_multiple, coverage_pct, missing_layers, layer_breakdown, key_thesis), whether stop / T1 / T2 / entry / trigger levels are unchanged (they must be: Phase 1 adds fields, it does not
                move levels), and the tier changes (live tier -> other tier) and the mean conviction delta
  top-level     the keys that differ outside `horizons` (layers_active, layers_not_built, banner...)
Used by test_surge_v3_whole.py on a fixed 50-symbol synthetic sample; the same function runs on a real day's pair of reports once the replay machinery exists.
"""
from __future__ import annotations

import json
from collections import Counter

CONVICTION_KEYS = {"score", "tier", "size_multiple", "coverage_pct", "missing_layers", "layer_breakdown", "key_thesis"}
ADDITIVE_KEYS = {"confluence_weight", "confluence_adjusted", "confluence_shadow"}                      # additive fields of the confluence wiring (12 Dec), beside the v3_* ones
# The LATE card copy (SURGE_V3_LATE, owner's order of 15 Dec 01:24 IST): a LATE row says "no fill, wait for a pullback" instead of "Trigger confirmed ... Fill at", plus the additive `late_plan`. Display only: no level,
# tier, score or size moves (the levels check above still holds). Allowed to differ from 79e24f4 on a LATE row, and only there.
LATE_DISPLAY_KEYS = {"late_plan", "trigger_condition", "trigger_label", "fill_label", "fill_status", "fill_estimate", "estimated_fill", "fill_price_estimate", "fill_date"}
LEVEL_KEYS = ("entry_price", "stop_price", "t1_price", "t2_price", "trigger_price", "risk_pct")


def _rows(rep: dict, hn: str) -> dict:
    h = (rep.get("horizons") or {}).get(hn) or {}
    out = {}
    for kind in ("ready", "watchlist"):
        for r in h.get(kind) or []:
            out[(r.get("symbol"), hn)] = {**r, "_list": kind}
    return out


def diff_reports(live: dict, other: dict) -> dict:
    res = {"identical": json.dumps(live, default=str, sort_keys=True) == json.dumps(other, default=str, sort_keys=True), "top_level_diff": {}, "horizons": {}}
    for k in sorted(set(live) | set(other)):
        if k == "horizons":
            continue
        if json.dumps(live.get(k), default=str, sort_keys=True) != json.dumps(other.get(k), default=str, sort_keys=True):
            res["top_level_diff"][k] = {"live": live.get(k), "other": other.get(k)} if len(json.dumps(live.get(k), default=str)) < 300 else "differs"
    for hn in sorted(set((live.get("horizons") or {})) | set((other.get("horizons") or {}))):
        a, b = _rows(live, hn), _rows(other, hn)
        both = sorted(set(a) & set(b))
        keydiff, level_moved, tiers, deltas, other_only_keys = Counter(), [], Counter(), [], Counter()
        for k in both:
            ra, rb = a[k], b[k]
            for kk in sorted(set(ra) | set(rb)):
                if json.dumps(ra.get(kk), default=str, sort_keys=True) != json.dumps(rb.get(kk), default=str, sort_keys=True):
                    if kk in LATE_DISPLAY_KEYS and rb.get("setup_state") == "late" and ra.get("setup_state") == "late":      # the LATE card copy: allowed on a LATE row, nowhere else
                        continue
                    keydiff[kk] += 1
            if any(ra.get(x) != rb.get(x) for x in LEVEL_KEYS):
                level_moved.append(k[0])
            if ra.get("tier") != rb.get("tier"):
                tiers[f"{ra.get('tier')}->{rb.get('tier')}"] += 1
            if isinstance(ra.get("score"), (int, float)) and isinstance(rb.get("score"), (int, float)):
                deltas.append(rb["score"] - ra["score"])
            for kk in rb:
                if kk not in ra:
                    other_only_keys[kk] += 1
        unexplained = sorted(kk for kk in keydiff if kk not in CONVICTION_KEYS and not kk.startswith("v3_") and kk not in ADDITIVE_KEYS and kk != "_list")
        res["horizons"][hn] = {"rows_live": len(a), "rows_other": len(b), "in_both": len(both), "only_live": sorted(s for s, _ in set(a) - set(b)), "only_other": sorted(s for s, _ in set(b) - set(a)),
                               "keys_differing": dict(keydiff), "new_keys": dict(other_only_keys), "unexplained_key_diffs": unexplained, "levels_moved": level_moved, "tier_changes": dict(tiers),
                               "mean_score_delta": None if not deltas else round(sum(deltas) / len(deltas), 3), "max_abs_score_delta": None if not deltas else round(max(abs(x) for x in deltas), 3)}
    return res


def markdown(d: dict, title: str) -> str:
    out = [f"**{title}**", f"- byte-identical: {d['identical']}"]
    for k, v in d["top_level_diff"].items():
        out.append(f"- top-level `{k}` differs: {v}")
    for hn, h in d["horizons"].items():
        out.append(f"- {hn}: live {h['rows_live']} rows, other {h['rows_other']}, in both {h['in_both']}, only live {len(h['only_live'])}, only other {len(h['only_other'])}; tier changes {h['tier_changes'] or 'none'}; "
                   f"levels moved {len(h['levels_moved'])}; mean score delta {h['mean_score_delta']}; unexplained key diffs {h['unexplained_key_diffs'] or 'none'}; new keys {h['new_keys'] or 'none'}")
    return "\n".join(out)

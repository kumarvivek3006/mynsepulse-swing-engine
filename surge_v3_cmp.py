"""
surge_v3_cmp.py — the 79e24f4 COMPARATOR (owner's order of 12 Dec 2026, 16:25 IST): once Phase 1 is `on`, every report, every trigger poll and every Event scan also logs what 79e24f4 WOULD HAVE
PUBLISHED on the same rows, so the 20-session forward clock gives an honest head-to-head.

  REPORT   after the `on` report is computed, the SAME ctx is computed again with every Phase 1 switch forced off (and D1 / D2 shadow muted so their lines are not logged twice): that is the 79e24f4 report,
           byte for byte (a test pins its hash). Logged: SURGE|CMP|REPORT|  one line per horizon (the symbols 79e24f4 surfaced, the symbols Phase 1 surfaces, who was dropped / added, tier / score / level moves)
           and SURGE|CMP|REPORTSUM|  one line per run. The `on` report JSON is not touched.
  TRIGGER  SURGE|CMP|TRIGGER|  a fire Layer 12 held back (volume not confirmed, validity window, fire without levels): the READY row 79e24f4 would have written, with its levels (null when they failed)
  EVENT    SURGE|CMP|EVENT|    an Event pick Layer 12 did not publish: the pick 79e24f4 would have published
Lines are captured into surge_shadow_rows when SURGE_P0_PERSIST=on, so 20 sessions can be compared. Nothing here reads them back into the live path.
Switch: SURGE_V3_CMP = off | on (default: on exactly when some Phase 1 component is `on`; it is a no-op when the master is off or shadow, so off is 79e24f4 byte for byte).
"""
from __future__ import annotations

import json
import logging
import os

import surge_v3 as V3

log = logging.getLogger("surge.v3.cmp")
PREFIX = "SURGE|CMP|"
LEVEL_KEYS = ("entry_price", "stop_price", "t1_price", "t2_price")
ROW_KEYS = ("symbol", "tier", "score", "status", "trigger_status", "size_multiple", "risk_pct", "entry_price", "stop_price", "t1_price", "t2_price")


def emit(kind: str, payload: dict) -> None:
    log.info("%s%s|%s", PREFIX, kind, json.dumps(payload, default=str, separators=(",", ":"), sort_keys=True))


def active(env=None) -> bool:
    """Run the comparator when Phase 1 has a live effect (any component `on`) and SURGE_V3_CMP is not off."""
    env = os.environ if env is None else env
    raw = (env.get("SURGE_V3_CMP") or "").strip().lower()
    if raw == "off":
        return False
    return any(V3.resolve(c, env) == "on" for c in V3.COMPONENTS)


def _rows(out: dict, hn: str) -> dict:
    h = out["horizons"][hn]
    return {r["symbol"]: r for r in list(h.get("ready", [])) + list(h.get("watchlist", []))}


def _slim(r: dict, where: str) -> dict:
    d = {k: r.get(k) for k in ROW_KEYS}
    d["list"] = where
    return d


def diff_horizon(off_out: dict, on_out: dict, hn: str) -> dict:
    a, b = _rows(off_out, hn), _rows(on_out, hn)
    h_off, h_on = off_out["horizons"][hn], on_out["horizons"][hn]
    ready_off, ready_on = {r["symbol"] for r in h_off.get("ready", [])}, {r["symbol"] for r in h_on.get("ready", [])}
    moved, changed = [], []
    for s in sorted(set(a) & set(b)):
        lv = {k: (a[s].get(k), b[s].get(k)) for k in LEVEL_KEYS if a[s].get(k) != b[s].get(k)}
        ch = {k: (a[s].get(k), b[s].get(k)) for k in ("tier", "score", "status", "trigger_status", "size_multiple") if a[s].get(k) != b[s].get(k)}
        if lv:
            moved.append({"symbol": s, **lv})
        if ch:
            changed.append({"symbol": s, **ch})
    return {"h": hn, "n_79e24f4": len(a), "n_phase1": len(b), "ready_79e24f4": sorted(ready_off), "ready_phase1": sorted(ready_on),
            "dropped_by_phase1": [_slim(a[s], "ready" if s in ready_off else "watchlist") for s in sorted(set(a) - set(b))],
            "added_by_phase1": [_slim(b[s], "ready" if s in ready_on else "watchlist") for s in sorted(set(b) - set(a))],
            "levels_moved": moved, "tier_score_status_changed": changed}


def compare_report(ctx, on_out: dict, prog=None, is_holiday=None) -> dict | None:
    """Compute the 79e24f4 report on the same ctx and log the head-to-head. Returns the summary; never raises into the caller (a comparator failure logs ERROR and leaves the `on` report as it is)."""
    import surge_p0 as P0
    import surge_p0_size as SZ
    import surge_report as R
    keys = ["SURGE_V3_PHASE1"] + list(V3.COMPONENTS.values())
    saved_env = {k: os.environ.get(k) for k in keys}
    saved_modes = (P0.MODE, SZ.MODE)
    try:
        for k in keys:
            os.environ.pop(k, None)
        P0.MODE, SZ.MODE = "off", "off"                                   # the comparator pass must not log D1 / D2 shadow lines a second time
        kw = {}
        if is_holiday is not None:
            kw["is_holiday"] = is_holiday
        off_out = R.compute(ctx, prog=prog, **kw)
    except Exception as exc:                                               # noqa: BLE001
        log.error("%sERROR comparator pass failed: %s: %s", PREFIX, type(exc).__name__, str(exc)[:200])
        return None
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        P0.MODE, SZ.MODE = saved_modes
        R.apply_v3_modes()                                                 # the registry goes back to what the switches say
    tot = {"dropped": 0, "added": 0, "ready_dropped": 0, "ready_added": 0, "levels_moved": 0, "tier_changed": 0}
    d = str(on_out.get("as_of"))
    for hn in on_out["horizons"]:
        if hn not in off_out["horizons"]:
            continue
        x = diff_horizon(off_out, on_out, hn)
        x["d"] = d
        emit("REPORT", x)
        tot["dropped"] += len(x["dropped_by_phase1"])
        tot["added"] += len(x["added_by_phase1"])
        tot["ready_dropped"] += len(set(x["ready_79e24f4"]) - set(x["ready_phase1"]))
        tot["ready_added"] += len(set(x["ready_phase1"]) - set(x["ready_79e24f4"]))
        tot["levels_moved"] += len(x["levels_moved"])
        tot["tier_changed"] += sum(1 for c in x["tier_score_status_changed"] if "tier" in c)
    emit("REPORTSUM", {"d": d, **tot, "modes": {c: V3.resolve(c) for c in V3.COMPONENTS}})
    return {"off_out": off_out, **tot}


def trigger_blocked(blocked: list[dict], fires: dict | None = None) -> None:
    """Layer 12 held these fires back: 79e24f4 would have written a READY row for each. `blocked` = the monitor's l12_blocked entries; `fires` = {(symbol, horizon): the READY record 79e24f4 would have inserted}."""
    for b in blocked:
        rec = (fires or {}).get((b["symbol"], b["horizon"])) or {}
        emit("TRIGGER", {"s": b["symbol"], "h": b["horizon"], "leg": b.get("leg"), "reasons": b.get("reasons"), "would_have_published": "READY",
                         "entry": rec.get("entry_price"), "stop": rec.get("stop_price"), "t1": rec.get("t1_price"), "t2": rec.get("t2_price"), "trigger_price": rec.get("trigger_price"),
                         "levels_failed": rec.get("note")})


def event_blocked(rows: list[dict], reasons: list) -> None:
    """Layer 12 did not publish these Event picks: 79e24f4 would have."""
    for r, why in zip(rows, reasons):
        emit("EVENT", {"s": r.get("symbol"), "detector": r.get("detector"), "score": r.get("score"), "reasons": why, "would_have_published": True,
                       **{k: r.get(k) for k in ("entry", "stop", "t1", "t2", "gap_pct") if k in r}})

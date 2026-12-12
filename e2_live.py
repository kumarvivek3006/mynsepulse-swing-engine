"""
e2_live.py — the nightly SHADOW scan: the same features, the same 20 detectors, the same gates,
scoring and trade rules as the validation run, applied to the latest completed session.

SHADOW means it records and does not publish: nothing here writes to `signals` and the live
strategy engine does not read any of it. Every candidate is appended to a forward log, and each
night the older entries are played forward with the same trade manager, so the forward record
accumulates per detector on real, unseen sessions.

Stored (engine_settings, no schema change needed):
  engine2_shadow_latest   the latest COMPLETED session's candidates, plans and hypothetical book
                          (written by the premarket and postclose scans)
  engine2_intraday_latest the latest forming-bar scan (provisional: never enters the forward log)
  engine2_shadow_log      every candidate of the last ~90 sessions with its outcome once known

scan(conn, mode) is the one implementation behind all three scheduled scans (premarket,
intraday, postclose) and the manual shadow route; shadow_scan(conn) is kept as the postclose alias.
"""
from __future__ import annotations

import json
import logging
import math
import os
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

import e2_backtest as BT
import e2_manage as MG
import e2_portfolio as PF
import e2_scorer as SC
import e2_sector as SE
from e2_core import Candidate
from e2_detectors import DETECTORS as DETECTOR_NAMES, detect_all
import e2_swing_shadow as SW
from e2_features import compute_features

log = logging.getLogger("engine2.live")
LATEST_KEY, LOG_KEY = "engine2_shadow_latest", "engine2_shadow_log"
INTRADAY_KEY = "engine2_intraday_latest"
LOG_KEEP_DAYS, LOG_MAX = 150, 8000
EQUITY = float(os.environ.get("E2_SHADOW_EQUITY", "1000000"))
LIVE_LOOKBACK = 40
# Detectors that are SHADOWED: scored, logged with outcomes in the forward log, shown in the candidate views - but never selected into the
# book and so never published to signals. (7 Nov: pocket_pivot, until the exits are redesigned.)
SHADOW_DETECTORS = {d.strip() for d in os.environ.get("E2_SHADOW_DETECTORS", "pocket_pivot").split(",") if d.strip()}
# Publishing whitelist (7 Nov owner order): when set, ONLY these detectors can be selected into the book and published; every other detector
# still runs, is scored, and is logged in the forward log, but is shadowed. Empty = no whitelist.
PUBLISH_DETECTORS = {d.strip() for d in os.environ.get("E2_PUBLISH_DETECTORS", "").split(",") if d.strip()}


def is_shadow(detector: str) -> bool:
    if detector in SW.SWING_DETECTORS:                          # swing candidates (18 Nov): shadow-only, whatever the environment says
        return True
    return detector in SHADOW_DETECTORS or (bool(PUBLISH_DETECTORS) and detector not in PUBLISH_DETECTORS)


def _get(conn, key):
    with conn.cursor() as cur:
        cur.execute("select value, updated_at from engine_settings where key = %s", (key,))
        r = cur.fetchone()
    return (r[0], r[1]) if r else (None, None)


def put(conn, key, value) -> None:
    with conn.cursor() as cur:
        cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                    "on conflict (key) do update set value = excluded.value, updated_at = now()",
                    (key, json.dumps(value, default=str)))
    conn.commit()


def plan_for(b, c: Candidate, regime_mult: float) -> dict | None:
    """Entry is a market order on the next open; the reference price is the signal close."""
    entry = float(b.c[c.idx]) * (1 + MG.SLIP)
    if c.stop >= entry:
        return None
    stop, floored = MG.initial_stop(b, c, entry)
    R = entry - stop
    if R <= 0:
        return None
    risk_frac = R / entry
    risk_amt = EQUITY * 0.01 * regime_mult
    value = min(risk_amt / risk_frac, 0.20 * EQUITY)
    return {"entry_ref": round(entry, 2), "stop": round(stop, 2), "risk_pct": round(100 * risk_frac, 2),
            "t1": round(entry + MG.T1_R * R, 2), "t1_exit_pct": int(100 * MG.T1_FRAC),
            "t2": round(entry + MG.T2_R * R, 2), "t2_exit_pct": int(100 * MG.T2_FRAC),
            "trail": "last 25%: looser of 20EMA and highest close - 2xATR, never below break-even",
            "after_t1": "stop to break-even", "time_stop": f"bar {MG.TIME_STOP_BARS}: exit if T1 not hit and close < entry + 1R",
            "shares": int(math.floor(value / entry)), "position_value": round(value, 0), "stop_raised_to_1atr": floored}


def shadow_scan(conn) -> dict:
    return scan(conn, "postclose")


def _l12_event(picks: list, bars_cache: dict, as_of: str):
    """Layer 12 on the Event Desk path (surge_l12.event_pick_check): valid levels and gap-day volume >= 5x the 20-day average, for the Event gap detectors (episodic_pivot, gap_and_go) that are not shadowed.
    SURGE_V3_L12 off: nothing runs (None). shadow: every check is LOGGED (`SURGE|V3|L12|`), nothing changes (None). on: returns the blocked rows so the caller drops them from the picks.
    Per-pick isolation: an error inside the check is logged and, under `on`, blocks that pick (loud, never a pass); under shadow it changes nothing."""
    import surge_v3 as V3
    mode = V3.resolve("l12")
    if mode == "off":
        return None
    import surge_l12 as L12
    blocked_rows, blocked_reasons = [], []
    for r in picks:
        if r.get("detector") not in ("episodic_pivot", "gap_and_go") or r.get("shadow"):
            continue
        try:
            v = L12.event_pick_check(r, bars_cache.get(r["symbol"]))
        except Exception as exc:                                 # noqa: BLE001
            log.exception("layer 12 event check for %s/%s failed", r.get("symbol"), r.get("detector"))
            v = {"ok": False, "reasons": ["l12_error"], "error": f"{type(exc).__name__}: {exc}"[:120], "symbol": r.get("symbol"), "detector": r.get("detector")}
        V3.emit("L12", {"mode": mode, "path": "event_gap", "as_of": as_of, **v})
        if mode == "on" and not v["ok"]:
            blocked_rows.append(r)
            blocked_reasons.append(v["reasons"])
    return {"blocked_rows": blocked_rows, "blocked_reasons": blocked_reasons} if mode == "on" else None


def scan(conn, mode: str = "postclose", data=None, extra: dict | None = None) -> dict:
    """
    One scan of the whole universe: every detector on every symbol, hard gates, scoring, the
    hypothetical book. `data` may be supplied by the caller (the intraday scan passes data that
    already carries today's forming bar); otherwise it is loaded from the database.
    mode: 'premarket' | 'postclose' (completed session -> forward log) | 'intraday' (provisional).
    """
    provisional = mode == "intraday"
    data = data if data is not None else BT.load_from_db(conn, window_bars=60)
    pn = BT.build_panels(data)
    last = pn.cal[-1]
    last64 = np.datetime64(last, "D")
    row = len(pn.cal) - 1
    regime = {k: (float(v) if isinstance(v, (int, float, np.integer, np.floating)) else str(v)) for k, v in pn.regime.iloc[-1].items()
              if k in ("score", "state", "size_mult", "max_positions", "index", "breadth", "vix", "sector", "ad", "dispersion")}
    mult, max_pos = float(pn.regime["size_mult"].iat[-1]), int(pn.regime["max_positions"].iat[-1])
    state = str(pn.regime["state"].iat[-1])
    surv_active = data.coverage.get("surveillance", {}).get("snapshot_days", 0) >= 30
    # The UI's regime panel reads market_regime (breadth as a % of the universe above its own 50-day
    # average, index close, VIX). Computed here from the same panel the scan used, so the publisher
    # writes real figures rather than the regime's 0-100 component scores.
    ma50 = pn.close.rolling(50).mean().iloc[-1]
    ok50 = ma50.notna()
    market = {"breadth_above_50dma": round(float((pn.close.iloc[-1][ok50] > ma50[ok50]).mean() * 100), 2) if ok50.any() else None,
              "nifty_close": float(data.index_close.iloc[-1]) if data.index_close is not None and len(data.index_close) else None,
              "vix": float(data.vix.iloc[-1]) if data.vix is not None and len(data.vix) else None,
              "vix_date": str(data.vix.index[-1])[:10] if data.vix is not None and len(data.vix) else None}

    rows, gated, stale, short = [], Counter(), 0, 0
    by_det = Counter()
    gated_det, stale_names = Counter(), []                      # record-only: which detector lost candidates at which gate / which symbols were stale
    swing_seen, swing_gated = [], []                            # record-only (26 Nov): the swing shadow candidates of this scan and the ones a gate removed, by symbol
    det_errors, det_error_msgs = Counter(), {}                  # a detector that throws is a visible line, never a hole
    bars_cache = {}
    for sym, df in sorted(data.frames.items()):
        b = compute_features(sym, df)
        if b is None:
            short += 1
            continue
        bars_cache[sym] = b
        if b.date[-1] != last64:
            stale += 1
            stale_names.append(f"{sym}(last bar {str(b.date[-1])[:10]})")
            continue
        cs, errs = detect_all(b, lo=b.n - LIVE_LOOKBACK)          # a window, so the 3-bar cooldown sees yesterday's duplicates
        for name, msg in errs:
            det_errors[name] += 1
            det_error_msgs.setdefault(name, msg[:200])
        cs = [c for c in cs if c.idx == b.n - 1]
        cs = cs + [c for c in SW.detect(b, lo=b.n - 1) if c.idx == b.n - 1]     # shadow-only swing candidates; they never reach the book
        for c in cs:
            by_det[c.detector] += 1
            g = BT.gate(b, c, data.surveillance.get(sym), surv_active)
            if c.detector in SW.SWING_DETECTORS:
                swing_seen.append(f"{sym}:{c.detector}")
                if g:
                    sv = data.surveillance.get(sym)
                    swing_gated.append(f"{sym}:{c.detector}:{g}" + (f" (flagged on {len(sv)} snapshot(s), latest {str(sv[-1])[:10]})" if g == "surveillance" and sv is not None and len(sv) else ""))
            if g:
                gated[g] += 1
                gated_det[(c.detector, g)] += 1
                continue
            sec = pn.sector_of.get(sym)
            c.sector = sec
            rs = pn.rs_pct.iat[row, pn.rs_pct.columns.get_loc(sym)] if sym in pn.rs_pct.columns else np.nan
            rk = pn.sector_rank.iat[row, pn.sector_rank.columns.get_loc(sec)] if sec in pn.sector_rank.columns else np.nan
            frac = SC.components(b, c, rs, SE.sector_points(rk, int(pn.sector_rank.iloc[row].notna().sum())), state)
            c.score_parts, c.score = frac, SC.total_for(frac, c.detector)
            plan = plan_for(b, c, mult)
            if plan is None:
                gated["no_valid_stop"] += 1
                gated_det[(c.detector, "no_valid_stop")] += 1
                continue
            ev = data.events.get(sym)
            nxt = None
            if ev is not None and len(ev):
                k = np.searchsorted(ev, last64, side="left")
                nxt = str(ev[k]) if k < len(ev) else None
            rows.append({"symbol": sym, "detector": c.detector, "family": c.family, "signal_date": str(last.date()),
                         "score": round(c.score, 1), "quality": round(c.quality, 1), "pivot": round(c.pivot, 2),
                         "sector": sec, "rs_percentile": None if np.isnan(rs) else round(float(rs), 1),
                         "components": {k: round(float(v), 3) for k, v in frac.items() if not k.startswith("_")},
                         "points": SC.points_for(frac, c.detector),   # what each component added under the weights in force (detector or spec)
                         "catalyst_source": frac["_catalyst_source"], "next_results": nxt, "plan": plan, "meta": c.meta})
    log.info("swing shadow [%s %s]: %d candidate(s) %s | gated %s | surveillance list %d symbol(s)", mode, str(last.date()), len(swing_seen),
             swing_seen[:20], swing_gated[:20], sum(1 for v in data.surveillance.values() if len(v)))
    for r_ in rows:
        r_["shadow"] = is_shadow(r_["detector"])
    rows.sort(key=lambda r: (r["shadow"], -r["score"]))             # shadowed detectors rank after every publishable candidate
    for i_, r_ in enumerate(rows, 1):
        r_["rank"] = i_                                         # position in the score ranking, before any cap is applied

    # hypothetical book from an empty portfolio, using the same caps as the portfolio layer
    sel, rej, heat, sec_n = [], Counter(), 0.0, Counter()
    ret = pn.returns
    for r in rows:
        if r["shadow"]:
            rej["shadow_detector"] += 1; r["selected"] = False; r["why_not"] = "shadow_detector"; continue
        if len(sel) >= max_pos:
            rej["max_positions"] += 1; r["selected"] = False; r["why_not"] = "max_positions"; continue
        if heat + mult > 6.0 + 1e-9:
            rej["heat_cap"] += 1; r["selected"] = False; r["why_not"] = "heat_cap"; continue
        if r["sector"] is not None and sec_n[r["sector"]] >= 2:
            rej["sector_cap"] += 1; r["selected"] = False; r["why_not"] = "sector_cap"; continue
        if r["symbol"] in {s["symbol"] for s in sel}:
            rej["already_picked"] += 1; r["selected"] = False; r["why_not"] = "already_picked"; continue
        bad = False
        for s in sel:
            a, o = ret[r["symbol"]].iloc[-60:], ret[s["symbol"]].iloc[-60:]
            m = a.notna() & o.notna()
            if m.sum() >= 30 and np.corrcoef(a[m], o[m])[0, 1] > 0.7:
                bad = True
                break
        if bad:
            rej["correlation"] += 1; r["selected"] = False; r["why_not"] = "correlation"; continue
        r["selected"] = True
        sel.append(r); heat += mult
        if r["sector"] is not None:
            sec_n[r["sector"]] += 1

    # ---- record-only: what happened to each detector's candidates (no decision reads any of this) ------------
    rank_by_det, sel_scores = {}, []
    try:                                                         # record-only: it must never be able to fail a scan
        sel_by_det = Counter(r["detector"] for r in rows if r.get("selected"))
        for dn in sorted(by_det):
            mine = [r for r in rows if r["detector"] == dn]      # already in score order
            rank_by_det[dn] = {"raw": int(by_det[dn]), "ranked": len(mine), "selected": int(sel_by_det.get(dn, 0)),
                               "best_score": mine[0]["score"] if mine else None, "best_rank": mine[0]["rank"] if mine else None,
                               "gated": {g: int(n) for (d_, g), n in gated_det.items() if d_ == dn},
                               "not_selected": dict(Counter(r.get("why_not") for r in mine if not r.get("selected")))}
        sel_scores = [r["score"] for r in rows if r.get("selected")]
    except Exception:                                            # noqa: BLE001
        log.exception("per-detector ranking record failed (scan unaffected)")

    # ---- forward log: add today's, resolve older ----------------------------------------
    # A forming bar is provisional (partial volume, partial range): it must never enter the forward
    # record that is later scored against real outcomes.
    log_val, _ = _get(conn, LOG_KEY)
    flog = list(log_val or [])
    if provisional:
        flog = []
    have = {(e["s"], e["d"], e["dt"]) for e in flog}
    for r in ([] if provisional else rows):
        key = (r["symbol"], r["detector"], r["signal_date"])
        if key not in have:
            flog.append({"s": r["symbol"], "d": r["detector"], "dt": r["signal_date"], "sc": r["score"], "q": r["quality"],
                         "pv": r["pivot"], "st": r["plan"]["stop"], "sec": r["sector"], "sel": bool(r["selected"]), "fam": r["family"],
                         "rk": r["rank"], "wn": r.get("why_not"),
                         "cp": [r["points"][k] for k in SC.COMPONENTS], "cs": (r.get("catalyst_source") or "?")[:1],
                         **({"x": "swing_shadow"} if r["detector"] in SW.SWING_DETECTORS else {})})
    resolved = 0
    cutoff = (last - pd.Timedelta(days=LOG_KEEP_DAYS)).strftime("%Y-%m-%d")
    for e in flog:
        if "r" in e or e["dt"] >= str(last.date()):
            continue
        b = bars_cache.get(e["s"])
        if b is None:
            continue
        i = int(np.searchsorted(b.date, np.datetime64(e["dt"], "D")))
        if i >= b.n or str(b.date[i]) != e["dt"]:
            continue
        cand = Candidate(e["s"], e["d"], i, b.date[i], e["pv"], e["st"], e["q"], e["fam"])
        tr = MG.simulate(b, cand, data.events.get(e["s"]))
        if tr.skipped:
            e["r"], e["skip"] = None, tr.skipped
            resolved += 1
        elif not tr.open_at_end:
            e["r"], e["bars"], e["reason"] = round(tr.r, 3), tr.bars, tr.reason
            resolved += 1
    flog = [e for e in flog if e["dt"] >= cutoff][-LOG_MAX:]
    if not provisional:
        put(conn, LOG_KEY, flog)

    picks_out = [r for r in rows if r["selected"]]
    l12_event = _l12_event(picks_out, bars_cache, str(last.date()))
    if l12_event is not None:                                    # SURGE_V3_L12=on only: an Event pick without valid levels or the 5x gap volume is NOT PUBLISHED
        picks_out = [r for r in picks_out if r not in l12_event["blocked_rows"]]
        try:                                                                      # comparator: the picks 79e24f4 would have published
            import surge_v3_cmp as CMP
            CMP.event_blocked(l12_event["blocked_rows"], l12_event["blocked_reasons"])
        except Exception:                                                         # noqa: BLE001
            log.exception("comparator (event) failed")

    lag = (pd.Timestamp.now(tz="Asia/Kolkata").normalize().tz_localize(None) - last.normalize()).days
    out = {"as_of": str(last.date()), "as_of_lag_days": int(lag), "generated_at": pd.Timestamp.now("UTC").isoformat(timespec="seconds"),
           "mode": "shadow", "scan_mode": mode, "scoring": SC.scoring_mode(), "provisional": provisional,
           "regime": regime, "market": market, "universe_symbols": len(data.frames), "universe": (data.coverage or {}).get("universe"),
           "stale_symbols": stale, "stale_symbol_list": stale_names[:60], "symbols_too_short": short, "detectors_run": len(DETECTOR_NAMES),
           "detector_errors": dict(det_errors), "detector_error_samples": det_error_msgs,
           "candidates_raw_by_detector": dict(by_det), "gated": dict(gated),
           "gated_by_detector": {f"{d_}|{g}": int(n) for (d_, g), n in sorted(gated_det.items())},
           "rank_by_detector": rank_by_det, "selected_scores": sel_scores, "cutoff_score": min(sel_scores) if sel_scores else None,
           "candidates": len(rows), "selected": len(sel), "not_selected_reasons": dict(rej),
           "picks": picks_out, "all_candidates": rows[:150],
           "forward_log": forward_summary(flog) if not provisional else None, "log_resolved_this_run": resolved,
           "shadow_detectors": sorted(SHADOW_DETECTORS), "publish_only": sorted(PUBLISH_DETECTORS),
           "note": "Shadow mode: recorded only. Nothing here is published to signals."}
    if l12_event is not None:
        out["v3_l12_event_blocked"] = [{"symbol": r["symbol"], "detector": r["detector"], "reasons": r_} for r, r_ in zip(l12_event["blocked_rows"], l12_event["blocked_reasons"])]
    if extra:
        out.update(extra)
    put(conn, INTRADAY_KEY if provisional else LATEST_KEY, out)
    return out


def forward_summary(flog: list[dict]) -> dict:
    sw_closed = [e for e in flog if e.get("x") == "swing_shadow" and e.get("r") is not None]
    flog = [e for e in flog if e.get("x") != "swing_shadow"]            # the position engine's forward summary excludes the swing shadow rows
    closed = [e for e in flog if e.get("r") is not None]
    by = defaultdict(list)
    for e in closed:
        by[e["d"]].append(e["r"])
    def agg(v):
        a = np.array(v)
        return {"n": len(a), "avg_r": round(float(a.mean()), 3), "win_rate_pct": round(100 * float((a > 0).mean()), 1)}
    return {"entries": len(flog), "closed": len(closed), "open_or_unresolved": len(flog) - len(closed),
            "overall": agg([e["r"] for e in closed]) if closed else None,
            "selected_only": agg([e["r"] for e in closed if e.get("sel")]) if any(e.get("sel") for e in closed) else None,
            "by_detector": {k: agg(v) for k, v in sorted(by.items())},
            "swing_shadow": ({"closed": len(sw_closed), "note": "R under the POSITION engine's exits - the swing exits are not designed; use the forward-return test (E2_FWD) for 1/3/5 sessions",
                              "by_detector": {d: agg([e["r"] for e in sw_closed if e["d"] == d]) for d in sorted({e["d"] for e in sw_closed})}} if sw_closed else None)}

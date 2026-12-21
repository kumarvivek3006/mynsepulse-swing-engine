"""
surge_r117_replay.py — R-117 PART 2: THE 8-YEAR REPLAY ON THE COMPLETE DESIGNED STACK (owner's order of 21 Dec 2026 23:56 IST). Research only: nothing live imports this module.

The 17 Dec validation and the 18 Dec bottom-third replays ran with SURGE_V3_PHASE1 unset (off): Layers 10 and 11 were 'not built' on every row, Layer 12 ran 'phase1_simplified'. This module runs the SAME
production report code, the SAME CSV data, the SAME exit policy, costs and matched placebo controls, with the LIVE switch set (PHASE1 on = L10 / L11 / L12 completion / taxonomy / late; D1 live; triage; invalidation gate)
and SURGE_V3C=shadow (items a-k recorded). Every surfaced row keeps: all layer scores (conviction inputs), coverage, the v3c features (item j), the setup tags, the v2 plan trade, the v3 and wider variants and the matched controls.
Entry mechanics stay at the live rule on DAILY bars (Part 3 tests the intraday sequence separately). Data limits unchanged: no quarterly results (fundamental layer empty), delivery from Sep 2023, survivor-only universe of 533.
"""
from __future__ import annotations

import os
import pickle
import sys
import time

os.environ.update({"SURGE_V3_PHASE1": "on", "SURGE_P0_D1_LIVE": "on", "SURGE_P0_D1_NOTACT": "on", "SURGE_P0_D1_TIER": "on", "SURGE_P0_D1_STAGE": "on", "SURGE_P0_D1_RSI": "on", "SURGE_P0_D1_WARN_LEGS": "rsi,extension",
                   "SURGE_TRIAGE": "on", "SURGE_INVALID_GATE": "on", "SURGE_INVALID_CAP": "off", "SURGE_REPORT_MAX_ROWS": "250"})
import numpy as np                                                                  # noqa: E402

import surge_v3c_replay as RP                                                       # noqa: E402  (sets SURGE_V3C=shadow, SURGE_V3_LEVELS=off as the original replay did)
import surge_harness as H                                                           # noqa: E402
import surge_report as R                                                            # noqa: E402
import surge_sq_study as SQ                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3_minibt as MB                                                        # noqa: E402
import surge_v3c as V                                                               # noqa: E402
import e2_features as F                                                             # noqa: E402

KEEP_VARIANTS = ("v3", "wider")


def _layers(row: dict) -> dict:
    lb = row.get("layer_breakdown") or {}
    return {n: (v.get("score") if isinstance(v, dict) else None) for n, v in lb.items()}


def process_day(cx, full_bars: dict, industry: dict, cost) -> list:
    V.begin()
    out = R.compute(cx)
    as_of = out["as_of"]
    day = str(as_of)[:10]
    recs_v3 = dict(V.COLLECT)
    rows = {(hn, r["symbol"]): r for hn, hz in out["horizons"].items() for r in hz["ready"] + hz["watchlist"]}
    surfaced = {s for (_hn, s) in rows}
    attrs = RP.universe_attrs(full_bars, industry, as_of)
    pol = H.SurgeL13Policy.variant("A")
    recs = []
    for (hn, sym), row in rows.items():
        b = full_bars.get(sym)
        v3r = recs_v3.get((hn, sym, "row"))
        if b is None:
            continue
        try:
            sg0 = H.signal_from_row(row, b, as_of, hn)
            if sg0 is None:
                continue
            j = sg0.idx
            atr = float(b.atr14[j])
            conv = row.get("d1_converted")
            rec = {"day": day, "symbol": sym, "horizon": hn, "status": row.get("status"), "tier": row.get("tier"), "score": row.get("score"), "setup_state": row.get("setup_state"), "stage": row.get("stage"),
                   "trigger_type": row.get("trigger_type"), "setup_archetype": row.get("setup_archetype"), "d1_converted": list(conv) if conv else None, "exh_warn": row.get("exhaustion_warning_legs"),
                   "liq_cr": sg0.liq_cr, "atr_pct": float(b.atr_pct[j]), "ind": industry.get(sym), "live_size_r": row.get("size_multiple"), "cov": row.get("coverage_pct"), "missing": row.get("missing_layers"),
                   "layers": _layers(row), "dist_hi": row.get("distance_from_52w_high_pct"), "j": j}
            sh_ = {k: row.get(k) for k in ("v3_opt_shadow", "tag_levels_shadow", "confluence_shadow") if row.get(k) is not None}      # R-119 shadow fields (present only when their switches are shadow / set)
            if sh_:
                rec["shadow"] = sh_
            if v3r is not None:
                rec["v3"] = {k: v3r.get(k) for k in ("primary_tag", "tags", "desk", "class", "plan", "cap", "regime", "stage_rule", "alloc", "v3_size_r", "l6", "arm", "conf", "features")}
            e0 = min(b.n - 1, j + 20)
            rec["fwd20"] = float(b.c[e0] / b.c[j] - 1.0) if e0 > j else None
            tr0 = H.simulate(b, SQ.memo_levels(sg0), pol, cost)
            rec["base"] = SQ.pack(tr0)
            rec["var"], rec["var_levels"] = {}, {}
            if v3r is not None:
                fns = RP.variants(v3r, atr)
                for name in KEEP_VARIANTS:
                    sg = RP.signal_with(row, b, as_of, hn, fns[name])
                    tr = H.simulate(b, sg, pol, cost)
                    rec["var"][name] = SQ.pack(tr)
                    if not tr.skipped:
                        rec["var_levels"][name] = {k: tr.levels.get(k) for k in ("stop", "t1", "t2", "ts")}
            rec["ctrl2"] = []
            tb = rec["base"]
            if tb[2] and tr0.levels.get("t1") and tb[10] > tb[11] and np.isfinite(atr) and atr > 0:
                d0 = tb[10] - tb[11]
                pc0 = RP.pick_controls(attrs, surfaced, sym, day)
                if pc0:
                    for cs in pc0[:-1]:
                        rec["ctrl2"].append((cs, RP.control_trade(full_bars[cs], attrs[cs]["j"], as_of, hn, d0 / atr, (tr0.levels["t1"] - tb[10]) / d0, (tr0.levels["t2"] - tb[10]) / d0, tr0.levels.get("ts"), cost)))
            t = rec["var"].get("v3")
            lv = rec["var_levels"].get("v3")
            rec["ctrl"] = []
            if t and t[2] and lv and lv.get("t1") and lv.get("stop") and t[10] > t[11] and np.isfinite(atr) and atr > 0:
                d = t[10] - t[11]
                m_atr, r1, r2 = d / atr, (lv["t1"] - t[10]) / d, (lv["t2"] - t[10]) / d
                pc = RP.pick_controls(attrs, surfaced, sym, day)
                if pc:
                    for cs in pc[:-1]:
                        rec["ctrl"].append((cs, RP.control_trade(full_bars[cs], attrs[cs]["j"], as_of, hn, m_atr, r1, r2, lv.get("ts"), cost)))
        except Exception as exc:                                                    # noqa: BLE001
            rec = {"error": f"{type(exc).__name__}: {exc}", "symbol": sym, "day": day, "horizon": hn}
        recs.append(rec)
    return recs


def collect_chunk(ctx_dir: str, dates: list, out_path: str, progress_every: int = 10) -> int:
    ctx = CV.load_ctx(ctx_dir)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    industry = dict(getattr(ctx.data, "industry", {}) or {})
    cost = H.IndianDelivery("owner")
    recs, t0 = [], time.time()
    for di, d in enumerate(dates):
        recs += process_day(MB.ctx_at(ctx, d), full_bars, industry, cost)
        if (di + 1) % progress_every == 0:
            print(f"[{os.path.basename(out_path)}] {di + 1}/{len(dates)} dates, {len(recs)} rows, {time.time() - t0:.0f}s", flush=True)
            with open(out_path + ".part", "wb") as f:
                pickle.dump(recs, f)
    with open(out_path, "wb") as f:
        pickle.dump(recs, f)
    return len(recs)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--start", default="2019-12-02")
    ap.add_argument("--end", default="2026-12-14")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    ds = SQ.report_dates(a.dir, a.start, a.end, a.stride)[a.part::a.parts]
    if a.limit:
        ds = ds[:a.limit]
    print("dates", len(ds), flush=True)
    print("rows", collect_chunk(a.dir, ds, a.out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

"""
surge_d1_third_replay.py — THE BOTTOM-THIRD REPLAY WITH D1 ON (owner's order of 18 Dec 2026 11:20 IST, flag 1). Research only: NOTHING live imports this module; it reads CSV exports and writes pickles.

The validation behind the live WEAK_CONVICTION exclusion (-0.114R, bottom third of the v2 plan, `surge_v3c_replay.py`) was run with the D1 conversions OFF, i.e. on the pre-D1 rows. Live, the exclusion acts on READY + WATCHLIST rows that include the D1-converted rows
(below_tier_cut, not_actionable, Stage 1 floor rows, exhaustion warnings). This module re-runs the SAME production report code, the same data, the same dates and the same exit policy and costs as the original replay with ONLY the D1 switches turned on
(and SURGE_REPORT_MAX_ROWS at its live value so the converted rows are not cut), and keeps for every surfaced row: the score, the D1 conversion tags, the v2 plan trade (`base`) and its matched placebo controls (`ctrl2`, the same matching as the original).
Only the v2 geometry is simulated (the replay of 17 Dec also simulated ten variants and the v3 plan; the question here is the live plan). The analysis (`analyze_d1_third.py`) reports the bottom-third spread separately for natural rows, converted rows and combined.
"""
from __future__ import annotations

import os
import pickle
import sys
import time

os.environ.update({"SURGE_P0_D1_LIVE": "on", "SURGE_P0_D1_NOTACT": "on", "SURGE_P0_D1_TIER": "on", "SURGE_P0_D1_STAGE": "on", "SURGE_P0_D1_RSI": "on", "SURGE_P0_D1_WARN_LEGS": "rsi,extension", "SURGE_REPORT_MAX_ROWS": "250"})
import numpy as np                                                                  # noqa: E402

import surge_v3c_replay as RP                                                       # noqa: E402  (sets SURGE_V3C=shadow and SURGE_V3_LEVELS=off exactly as the original replay did)
import surge_harness as H                                                           # noqa: E402
import surge_report as R                                                            # noqa: E402
import surge_sq_study as SQ                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3_minibt as MB                                                        # noqa: E402
import surge_v3c as V                                                               # noqa: E402
import e2_features as F                                                             # noqa: E402


def process_day(cx, full_bars: dict, industry: dict, cost) -> list:
    V.begin()
    out = R.compute(cx)
    as_of = out["as_of"]
    day = str(as_of)[:10]
    rows = {(hn, r["symbol"]): r for hn, hz in out["horizons"].items() for r in hz["ready"] + hz["watchlist"]}
    surfaced = {s for (_hn, s) in rows}
    attrs = RP.universe_attrs(full_bars, industry, as_of)
    pol = H.SurgeL13Policy.variant("A")
    recs = []
    for (hn, sym), row in rows.items():
        b = full_bars.get(sym)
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
                   "d1_converted": list(conv) if conv else None, "tier_label": row.get("tier_label"), "exh_warn": row.get("exhaustion_warning_legs"), "live_size_r": row.get("size_multiple"), "j": j}
            tr0 = H.simulate(b, SQ.memo_levels(sg0), pol, cost)
            rec["base"] = SQ.pack(tr0)
            rec["ctrl2"] = []
            tb = rec["base"]
            if tb[2] and tr0.levels.get("t1") and tb[10] > tb[11] and np.isfinite(atr) and atr > 0:
                d0 = tb[10] - tb[11]
                pc0 = RP.pick_controls(attrs, surfaced, sym, day)
                if pc0:
                    for cs in pc0[:-1]:
                        rec["ctrl2"].append((cs, RP.control_trade(full_bars[cs], attrs[cs]["j"], as_of, hn, d0 / atr, (tr0.levels["t1"] - tb[10]) / d0, (tr0.levels["t2"] - tb[10]) / d0, tr0.levels.get("ts"), cost)))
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

"""
r123_ic_capture.py — R-123 (IC-derivation order, 22 Dec 2026): capture the PRE-TIER-CUT candidate pool with every layer's score and the forward returns. Research only: nothing live imports this module.

The R-117 baseline replay kept only SURFACED rows (post tier cut), which is the wrong set for deriving weights: the tier cut is downstream of conviction. This capture runs the SAME production report code on the SAME CSV data and the SAME
switch set as the baseline (PHASE1 on = layers 10 / 11 / 12 completion), but records every symbol that PASSED THE QUALITY GATE in `S.run_funnel`, whatever happens afterwards (stage rule, coverage floor, tier cut). Each row carries the stage
the stage layer found, so the analysis can restrict to the live-eligible pool (stage rule met) or use the wider pool (needed to give the stage layer an IC at all). Production code is NOT modified: `run_funnel` is wrapped to record, and
`assign_tiers` is wrapped to stop the report right after the candidate pool of a horizon is built (nothing after the tier cut is needed).

Forward return = close[j + h] / close[j] - 1 from the as-of close j, h = 20 / 120 / 500 sessions for near / medium / long (the owner's horizons), None where the data ends first. No costs: an IC measures the signal, not the trade.
Layer detail: numeric scalars of each layer's `detail` are kept (flattened `layer.key`), so the rework list can name the sub-feature behind a negative IC.
"""
from __future__ import annotations

import os
import pickle
import sys
import time

os.environ.setdefault("SURGE_MIN_COVERAGE", "0")                                    # the coverage floor is a downstream rule: record the rows it would drop (flagged by `cov`)
import surge_r117_replay as M                                                       # noqa: E402  (sets the baseline switch set; imports the production modules)
import surge_core as S                                                              # noqa: E402
import surge_report as R                                                            # noqa: E402
import surge_sq_study as SQ                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3_minibt as MB                                                        # noqa: E402
import surge_v3c as V                                                               # noqa: E402
import e2_features as F                                                             # noqa: E402

HOR = {"near": 20, "medium": 120, "long": 500}
STAGE_OK = {"near": (2,), "medium": (2,), "long": (1, 2)}


class _Stop(Exception):
    pass


def _flat(res) -> dict:
    out = {}
    for ln, r in res.items():
        d = getattr(r, "detail", None) or {}
        for k, v in d.items():
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)) and v == v:
                out[f"{ln}.{k}"] = round(float(v), 4)
    return out


def capture_day(cx, full_bars, industry, day: str, keep_detail: bool = True) -> list:
    recs = []
    orig_funnel, orig_tiers = S.run_funnel, S.assign_tiers
    cur = {}

    def funnel(layer_fns, ctx, sym, i, horizon):
        res, gate = orig_funnel(layer_fns, ctx, sym, i, horizon)
        if gate is None and cur.get("hn") == horizon:
            b = ctx.bars(sym)
            j = ctx.bi(sym, i)
            if b is not None and j is not None and j >= 250:
                st = res["stage"].detail.get("stage") if "stage" in res else None
                score, cov, _m = S.conviction(res, horizon, "additive")
                fw = {}
                for h in set(HOR.values()):
                    e = j + h
                    fw[h] = float(full_bars[sym].c[e] / full_bars[sym].c[j] - 1.0) if (sym in full_bars and e < full_bars[sym].n) else None
                rec = {"day": day, "symbol": sym, "horizon": horizon, "ind": industry.get(sym), "j": j, "stage": st, "conv": score, "cov": cov,
                       "layers": {n: (r.score if r.score is not None else None) for n, r in res.items() if n not in ("risk_trail", "conviction", "entry_timing")},
                       "fwd": fw[HOR[horizon]], "fwd20": fw[20], "fwd120": fw[120], "fwd500": fw[500]}
                if keep_detail and horizon == "near":                                   # the layer details are the same across horizons (only regime tilt / stage differ): kept once, on the near row
                    rec["detail"] = _flat(res)
                recs.append(rec)
        return res, gate

    def tiers(scores):
        raise _Stop()

    S.run_funnel, S.assign_tiers = funnel, tiers
    R.S.run_funnel, R.S.assign_tiers = funnel, tiers                                # same module object; explicit for clarity
    try:
        for hn in S.HORIZONS:
            cur["hn"] = hn
            V.begin()
            try:
                R.compute(cx, horizons=(hn,))
            except _Stop:
                pass
    finally:
        S.run_funnel, S.assign_tiers = orig_funnel, orig_tiers
    return recs


def collect(ctx_dir: str, dates: list, out_path: str, keep_detail: bool = True, every: int = 10) -> int:
    ctx = CV.load_ctx(ctx_dir)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    industry = dict(getattr(ctx.data, "industry", {}) or {})
    recs, t0 = [], time.time()
    for di, d in enumerate(dates):
        recs += capture_day(MB.ctx_at(ctx, d), full_bars, industry, d, keep_detail)
        if (di + 1) % every == 0 or di + 1 == len(dates):
            print(f"[{os.path.basename(out_path)}] {di + 1}/{len(dates)} dates, {len(recs)} rows, {time.time() - t0:.0f}s", flush=True)
            with open(out_path + ".part", "wb") as f:
                pickle.dump(recs, f, protocol=4)
    with open(out_path, "wb") as f:
        pickle.dump(recs, f, protocol=4)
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
    ap.add_argument("--no-detail", action="store_true")
    a = ap.parse_args(argv)
    ds = SQ.report_dates(a.dir, a.start, a.end, a.stride)[a.part::a.parts]
    if a.limit:
        ds = ds[:a.limit]
    print("dates", len(ds), flush=True)
    print("rows", collect(a.dir, ds, a.out, not a.no_detail), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

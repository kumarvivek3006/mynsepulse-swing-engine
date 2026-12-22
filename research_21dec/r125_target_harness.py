"""
r125_target_harness.py — R-125 EXIT-VARIANT HARNESS: improved TARGET calculation (owner's approval 22 Dec 2026, section C). RESEARCH ONLY: nothing live imports this module; no live target changes.

Same production report code, same CSV data, same exit policy (variant A: 50% at T1, the rest trailed), costs and entry mechanics as the R-117 replay (surge_r117_replay.py; the switch set is imported from it).
The STOP is held at the live Trend stop (the 'wider' variant: Layer 13 stop - k ATR) so only the TARGETS change. Every variant is simulated on the SAME rows and the SAME fills (paired).

Variants (T1, T2 = targets; R = entry - stop):
  base          Layer 13's T1 / T2 (first resistance paying 2R-4R; next level 3R-6R)
  swing_cap     T1 = the lowest confirmed swing high (5-bar pivots, last 130 sessions) at or above entry + 1.0R when it sits below Layer 13's T1 (cap BEFORE the 2R floor); T2 = Layer 13's T1
  poc_cap       the same with the volume-profile levels of the last 120 sessions (value-area high and point of control, 30 price bins on typical price weighted by volume)
  swing_poc_cap the lowest of the swing highs and the volume-profile levels (>= entry + 1.0R, below Layer 13's T1)
  near_1.5R     near horizon only: T1 = entry + 1.5R, T2 = Layer 13's T1; medium / long unchanged
  measured      T1 = entry + the 40-session range (clamped 1R-4R), T2 = entry + 1.618 x that range (clamped T1 + 0.5R .. 6R)
  pattern       T1 / T2 from the best chart pattern confirmed in the last 5 sessions: pivot + the pattern's depth (depth_pct or pole_gain), 1.618 x depth; rows without a pattern keep the base
  fib_1.272     T1 = entry + 1.272 x the last impulse leg (pivot-high minus the 20-session low), T2 = 1.618 x the leg (clamps as measured)
  fixed_1.5_3   T1 = 1.5R, T2 = 3R           fixed_1_2   T1 = 1R, T2 = 2R          fixed_2_4  T1 = 2R, T2 = 4R
  atr_3_5       T1 = entry + 3 ATR, T2 = entry + 5 ATR
  combo         swing_poc_cap, and near T1 = min(that, 1.5R)

Honest limits (same as the replay): in-sample, price only, survivor-biased universe of 533, a bull-run sample, daily-bar fills. A variant that wins here is a candidate for the forward shadow, never a live change.
"""
from __future__ import annotations

import os
import pickle
import sys
import time

import surge_r117_replay as M                                                      # noqa: F401  (sets the switch set, imports the production modules)
import numpy as np                                                                 # noqa: E402
import surge_harness as H                                                          # noqa: E402
import surge_report as R                                                           # noqa: E402
import surge_sq_study as SQ                                                        # noqa: E402
import surge_v3_csv as CV                                                          # noqa: E402
import surge_v3_minibt as MB                                                       # noqa: E402
import surge_v3c as V                                                              # noqa: E402
import surge_v3c_replay as RP                                                      # noqa: E402
import e2_features as F                                                            # noqa: E402

SW_LOOK, VP_LOOK, VP_BINS = 130, 120, 30


def swing_highs(b, j: int) -> list[float]:
    idx = b.pivots_before("high", 5, j, max(0, j - SW_LOOK))
    return [float(b.h[k]) for k in idx if k <= j]


def vp_levels(b, j: int) -> list[float]:
    lo = max(0, j - VP_LOOK + 1)
    h, l, c, v = b.h[lo:j + 1], b.l[lo:j + 1], b.c[lo:j + 1], b.v[lo:j + 1]
    if len(h) < 40 or not np.isfinite(h).all():
        return []
    pmin, pmax = float(np.min(l)), float(np.max(h))
    if pmax <= pmin:
        return []
    edges = np.linspace(pmin, pmax, VP_BINS + 1)
    tp = (h + l + c) / 3.0
    prof, _ = np.histogram(tp, bins=edges, weights=v)
    if prof.sum() <= 0:
        return []
    poc = int(np.argmax(prof))
    tot, acc, lo_i, hi_i = prof.sum(), prof[poc], poc, poc                      # the 70 % value area grown around the POC
    while acc < 0.7 * tot and (lo_i > 0 or hi_i < VP_BINS - 1):
        up = prof[hi_i + 1] if hi_i < VP_BINS - 1 else -1.0
        dn = prof[lo_i - 1] if lo_i > 0 else -1.0
        if up >= dn:
            hi_i += 1
            acc += up
        else:
            lo_i -= 1
            acc += dn
    return [float(edges[hi_i + 1]), float(0.5 * (edges[poc] + edges[poc + 1]))]    # value-area high, point of control


def make_variants(b, j: int, hn: str, atr: float, pat: dict | None) -> dict:
    sh, vl = swing_highs(b, j), vp_levels(b, j)

    def lvl(e, lv, R_, cands, floor_r=1.0):
        c = [x for x in cands if x >= e + floor_r * R_ and x < lv["t1"]]
        return min(c) if c else None

    def fn_cap(cands_fn, near_cap=False):
        def f(e, lv):
            R_ = e - lv["stop"]
            if R_ <= 0:
                return lv
            t1 = lvl(e, lv, R_, cands_fn())
            if near_cap and hn == "near":
                t1 = min(t1, e + 1.5 * R_) if t1 is not None else e + 1.5 * R_
            if t1 is None:
                return lv
            return {**lv, "t1": t1, "t2": max(lv["t1"], t1 + 0.5 * R_)}
        return f

    def fixed(a, c_):
        def f(e, lv):
            R_ = e - lv["stop"]
            return lv if R_ <= 0 else {**lv, "t1": e + a * R_, "t2": e + c_ * R_}
        return f

    def clamp_move(e, lv, h_, m1, m2):
        R_ = e - lv["stop"]
        if R_ <= 0 or not np.isfinite(h_) or h_ <= 0:
            return lv
        t1 = e + min(max(m1 * h_, 1.0 * R_), 4.0 * R_)
        t2 = e + min(max(m2 * h_, (t1 - e) + 0.5 * R_), 6.0 * R_)
        return {**lv, "t1": t1, "t2": t2}

    lo40, hi40 = float(np.min(b.l[max(0, j - 39):j + 1])), float(np.max(b.h[max(0, j - 39):j + 1]))
    lo20 = float(np.min(b.l[max(0, j - 19):j + 1]))
    leg = hi40 - lo20

    def pattern(e, lv):
        if not pat:
            return lv
        best = pat["items"][0]
        d = best.get("depth") or {}
        pct = d.get("depth_pct") or d.get("pole_gain") or d.get("cup_depth")
        if not pct or not best.get("pivot"):
            return lv
        h_ = float(best["pivot"]) * float(pct) / 100.0
        return clamp_move(e, lv, h_, 1.0, 1.618)

    def near15(e, lv):
        R_ = e - lv["stop"]
        if hn != "near" or R_ <= 0:
            return lv
        return {**lv, "t1": e + 1.5 * R_, "t2": max(lv["t1"], e + 2.0 * R_)}

    def atr35(e, lv):
        return lv if atr is None or not np.isfinite(atr) or atr <= 0 else {**lv, "t1": e + 3 * atr, "t2": e + 5 * atr}

    return {
        "base": None,
        "swing_cap": fn_cap(lambda: sh),
        "poc_cap": fn_cap(lambda: vl),
        "swing_poc_cap": fn_cap(lambda: sh + vl),
        "near_1.5R": near15,
        "measured": lambda e, lv: clamp_move(e, lv, hi40 - lo40, 1.0, 1.618),
        "pattern": pattern,
        "fib_1.272": lambda e, lv: clamp_move(e, lv, leg, 1.272, 1.618),
        "fixed_1.5_3": fixed(1.5, 3.0), "fixed_1_2": fixed(1.0, 2.0), "fixed_2_4": fixed(2.0, 4.0),
        "atr_3_5": atr35,
        "combo": fn_cap(lambda: sh + vl, near_cap=True),
    }


def process_day(cx, full_bars: dict, cost) -> list:
    V.begin()
    out = R.compute(cx)
    as_of = out["as_of"]
    day = str(as_of)[:10]
    recs_v3 = dict(V.COLLECT)
    pol = H.SurgeL13Policy.variant("A")
    recs = []
    for hn, hz in out["horizons"].items():
        for row in hz["ready"]:
            sym = row["symbol"]
            b = full_bars.get(sym)
            v3r = recs_v3.get((hn, sym, "row"))
            if b is None or v3r is None:
                continue
            try:
                sg0 = H.signal_from_row(row, b, as_of, hn)
                if sg0 is None:
                    continue
                j = sg0.idx
                atr = float(b.atr14[j])
                wider = RP.variants(v3r, atr)["wider"]
                try:
                    import surge_patterns as SPT
                    pat = SPT.pattern_detail(b, j)
                except Exception:                                                  # noqa: BLE001
                    pat = None
                rec = {"day": day, "symbol": sym, "horizon": hn, "tier": row.get("tier"), "score": row.get("score"), "has_pattern": bool(pat), "res": {}}
                for name, tw in make_variants(b, j, hn, atr, pat).items():
                    fn = wider if tw is None else (lambda e, lv, _w=wider, _t=tw: _t(e, _w(e, lv)))
                    sg = RP.signal_with(row, b, as_of, hn, fn)
                    tr = H.simulate(b, sg, pol, cost)
                    t2 = int(any(x[3] == "T2" for x in tr.exits)) if not tr.skipped else 0
                    rec["res"][name] = SQ.pack(tr) + (t2,)
                recs.append(rec)
            except Exception as exc:                                               # noqa: BLE001
                recs.append({"error": f"{type(exc).__name__}: {exc}", "symbol": sym, "day": day, "horizon": hn})
    return recs


def collect(ctx_dir: str, dates: list, out_path: str, progress_every: int = 5) -> int:
    ctx = CV.load_ctx(ctx_dir)
    prior = []
    if os.path.exists(out_path + ".part"):                                          # resume: the records already collected, and the report days they cover (the last day is redone)
        prior = pickle.load(open(out_path + ".part", "rb"))
        done = sorted({r["day"] for r in prior})
        if done:
            last = done[-1]
            prior = [r for r in prior if r["day"] != last]
            dates = [d for d in dates if str(d)[:10] >= last]
            print(f"resume: {len(prior)} rows kept, {len(dates)} dates left", flush=True)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    cost = H.IndianDelivery("owner")
    recs, t0 = list(prior), time.time()
    for di, d in enumerate(dates):
        recs += process_day(MB.ctx_at(ctx, d), full_bars, cost)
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
    ap.add_argument("--stride", type=int, default=9)
    ap.add_argument("--start", default="2019-12-02")
    ap.add_argument("--end", default="2026-12-14")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    ds = SQ.report_dates(a.dir, a.start, a.end, a.stride)[a.part::a.parts]
    if a.limit:
        ds = ds[:a.limit]
    print("dates", len(ds), flush=True)
    print("rows", collect(a.dir, ds, a.out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

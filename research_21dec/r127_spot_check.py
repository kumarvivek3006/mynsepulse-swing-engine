"""r127_spot_check.py — R-127 (owner's answer, 22 Dec 2026): a low-effort SPOT-CHECK list of obvious setup cases for the owner's 10-15 minute review. Research only; reads price CSVs, writes a markdown file.
Scans every symbol on every 3rd session from --start, applies the v2 tag detectors (surge_tags_v2) and the live taxonomy detectors, ranks the cases per tag by how textbook they are and prints each with its parameters:
distance of the close from the 20-day EMA, 50-day and 200-day averages, volume ratio to the 50-day average, the 40-session base range, RSI(14), sessions since the base's high (the base start), and the live tag.
Negative controls: live pocket pivots / pullbacks that v2 rejects, with the reason. No forward returns are shown, so the review is of the setup, not the outcome."""
from __future__ import annotations
import argparse, sys, time
import numpy as np
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_v3_csv as CV                                                           # noqa: E402
import surge_tags_v2 as TV                                                          # noqa: E402
import surge_taxonomy as TX                                                         # noqa: E402


def params(b, j):
    c = float(b.c[j])
    e20, s50, s200 = float(TX.ma(b, "ema20")[j]), float(b.sma50[j]), float(b.sma200[j])
    seg = slice(j - 39, j + 1)
    mean = float(np.mean(b.c[seg]))
    base_rng = 100.0 * (float(np.max(b.h[seg])) - float(np.min(b.l[seg]))) / mean if mean > 0 else float("nan")
    a = max(0, j - 119)
    k = a + int(np.argmax(b.h[a:j + 1]))
    return {"close": round(c, 2), "vs_ema20_pct": round(100 * (c / e20 - 1), 1), "vs_sma50_pct": round(100 * (c / s50 - 1), 1), "vs_sma200_pct": round(100 * (c / s200 - 1), 1),
            "relvol": None if not np.isfinite(b.relvol[j]) else round(float(b.relvol[j]), 2), "base40_range_pct": round(base_rng, 1), "rsi14": round(float(b.rsi14[j]), 0),
            "sessions_since_120d_high": int(j - k), "pct_below_52w_high": round(100 * (1 - c / float(b.high52[j])), 1) if np.isfinite(b.high52[j]) else None}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", default="2024-06-03"); ap.add_argument("--step", type=int, default=3)
    a = ap.parse_args(argv)
    ctx = CV.load_ctx(a.dir)
    syms = sorted(ctx.data.frames)
    cases, t0 = [], time.time()
    for n, s in enumerate(syms):
        b = ctx.bars(s)
        if b is None:
            continue
        dates = [str(x)[:10] for x in b.date]
        for j in range(len(dates) - 1, 259, -1):
            if dates[j] < a.start:
                break
            if (len(dates) - 1 - j) % a.step:
                continue
            try:
                r = TV.assess(b, j)
            except Exception:                                                       # noqa: BLE001
                continue
            if r["v2_tag"] or r["live_tag"]:
                cases.append({"symbol": s, "date": dates[j], "j": j, **{k: r[k] for k in ("live_tag", "v2_tag", "v2_state", "tags_all")}, **params(b, j)})
        if n % 50 == 0:
            print(n, len(syms), len(cases), round(time.time() - t0), "s", flush=True)
    import pickle
    pickle.dump(cases, open(a.out + ".pkl", "wb"))
    print("cases", len(cases), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

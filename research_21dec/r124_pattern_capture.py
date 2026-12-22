"""r124_pattern_capture.py — R-124 item 10: pattern (and volume-feature) scores for the PRE-tier-cut pool, to measure their IC on the right set. Research only.
Reads the near rows of the R-123 capture (near_recs.pkl) for the symbols of each report day, scores them with the production `surge_patterns` functions on the as-of bars (no look-ahead), and stores
(day, symbol, pattern score, best detector, number of detectors, volfeat score). Every `--every`-th report day of the capture's date list."""
from __future__ import annotations
import argparse, os, pickle, sys, time
import surge_r117_replay as M                                                       # noqa: F401  (switch set; production imports)
import surge_report as R                                                            # noqa: E402
import surge_sq_study as SQ                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3_minibt as MB                                                        # noqa: E402
import surge_patterns as SP                                                         # noqa: E402


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--part", type=int, default=0); ap.add_argument("--parts", type=int, default=1)
    ap.add_argument("--every", type=int, default=2); ap.add_argument("--near", default="/home/claude/r124/near_recs.pkl")
    a = ap.parse_args(argv)
    near = pickle.load(open(a.near, "rb"))
    by_day = {}
    for r in near:
        by_day.setdefault(r["day"], []).append(r["symbol"])
    dates = SQ.report_dates(a.dir, "2019-12-02", "2026-12-14", 3)
    dates = dates[::a.every][a.part::a.parts]
    ctx = CV.load_ctx(a.dir)
    out, t0 = [], time.time()
    for di, d in enumerate(dates):
        syms = by_day.get(d)
        if not syms:
            continue
        cx = MB.ctx_at(ctx, d)
        i = len(cx.panels.cal) - 1
        for s in syms:
            try:
                lp = SP.layer_pattern(cx, s, i, "near")
                lv = SP.layer_volfeat(cx, s, i, "near")
            except Exception as e:                                                  # noqa: BLE001
                out.append({"day": d, "symbol": s, "error": repr(e)[:80]}); continue
            det = lp.detail or {}
            out.append({"day": d, "symbol": s, "pattern": lp.score, "best": det.get("best"), "n_det": det.get("n_detectors"),
                        "top_age": det["items"][0]["age"] if det.get("items") else None, "volfeat": lv.score})
        if (di + 1) % 5 == 0:
            print(f"[{os.path.basename(a.out)}] {di + 1}/{len(dates)} dates, {len(out)} rows, {time.time() - t0:.0f}s", flush=True)
            pickle.dump(out, open(a.out + ".part", "wb"))
    pickle.dump(out, open(a.out, "wb")); print("rows", len(out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

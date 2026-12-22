"""r128_acc_capture.py — R-128: accumulation and smart-money layer scores under the live rules and under SURGE_ACC_V2=on, for the PRE-tier-cut pool, to measure the IC change from the fix. Research only.
Same pool, dates and look-ahead discipline as r124_pattern_capture.py: production layer functions on the as-of bars; `surge_acc_v2.force` switches the rules inside one process."""
from __future__ import annotations
import argparse, os, pickle, sys, time
import surge_r117_replay as M                                                       # noqa: F401  (switch set; production imports)
import surge_layers_a as LA                                                         # noqa: E402
import surge_acc_v2 as AV2                                                          # noqa: E402
import surge_sq_study as SQ                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3_minibt as MB                                                        # noqa: E402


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
    dates = SQ.report_dates(a.dir, "2019-12-02", "2026-12-14", 3)[::a.every][a.part::a.parts]
    ctx = CV.load_ctx(a.dir)
    out, t0 = [], time.time()
    for di, d in enumerate(dates):
        syms = by_day.get(d)
        if not syms:
            continue
        cx = MB.ctx_at(ctx, d)
        i = len(cx.panels.cal) - 1
        for s in syms:
            rec = {"day": d, "symbol": s}
            try:
                for tag, m in (("live", "off"), ("v2", "on")):
                    AV2.force(m)
                    ac = LA.layer_accumulation(cx, s, i, "near")
                    sm = LA.layer_smart_money(cx, s, i, "near")
                    rec[f"acc_{tag}"], rec[f"sm_{tag}"] = ac.score, sm.score
                    if tag == "live":
                        rec["acc_parts"] = (ac.detail or {}).get("parts")
            except Exception as e:                                                  # noqa: BLE001
                rec["error"] = repr(e)[:80]
            finally:
                AV2.force(None)
            out.append(rec)
        if (di + 1) % 5 == 0:
            print(f"[{os.path.basename(a.out)}] {di + 1}/{len(dates)} dates, {len(out)} rows, {time.time() - t0:.0f}s", flush=True)
            pickle.dump(out, open(a.out + ".part", "wb"))
    pickle.dump(out, open(a.out, "wb")); print("rows", len(out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

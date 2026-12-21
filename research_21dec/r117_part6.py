"""r117_part6.py — R-117 Part 6: run ALL 20 e2 pattern/setup detectors (the library the swing funnel never imported) on every symbol's full history and test 'a detector confirmed within the last 5 sessions of the report day' as a FEATURE on the complete-stack replay rows (v3 plan, matched random), alone and inside the conviction ranking. Research only.
Usage: python3 -I r117_part6.py CSVDIR COMPLETE.pkl... """
import sys
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import numpy as np                                                                  # noqa: E402
from collections import Counter, defaultdict                                        # noqa: E402
import e2_features as F                                                             # noqa: E402
import e2_detectors as D                                                            # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import r117_common as C                                                             # noqa: E402

FAM = {"base_breakout": ("vcp", "flat_base", "base_on_base", "cup_handle", "ascending_base", "flag_pennant", "asc_triangle", "sym_triangle", "desc_triangle", "high_tight_flag"),
       "reversal_base": ("double_bottom", "rounding_bottom", "inverse_hs", "undercut_reclaim"),
       "momentum": ("pocket_pivot", "pullback_ema", "breakout_retest", "momentum_burst"),
       "event": ("gap_and_go", "episodic_pivot")}
LOOK = 5


def main(directory, paths):
    recs = C.load(paths)
    ctx = CV.load_ctx(directory)
    cand = defaultdict(list)                       # symbol -> [(date_str, idx, detector)]
    for s, df in ctx.data.frames.items():
        b = F.compute_features(s, df)
        if b is None:
            continue
        cs, _err = D.detect_all(b)
        cand[s] = [(str(c.date)[:10], int(c.idx), c.detector) for c in cs]
    byd = {s: sorted(v, key=lambda x: x[1]) for s, v in cand.items()}
    out = []
    P = out.append
    for r in recs:
        j, hit = r["j"], set()
        for _d, idx, det in byd.get(r["symbol"], ()):
            if j - LOOK < idx <= j:
                hit.add(det)
        r["_pat"] = hit
        r["_fam"] = {f for f, ds in FAM.items() if hit & set(ds)}
    t3 = C.thirds(recs)
    for i, r in enumerate(recs):
        r["_third"] = t3.get(i)
    P("# R-117 Part 6 — pattern detectors as features on the complete-stack replay (v3 plan, matched random)\n")
    P(f"{len(recs)} rows; rows with any detector confirmed in the last {LOOK} sessions: {sum(1 for r in recs if r['_pat'])} ({100 * sum(1 for r in recs if r['_pat']) / len(recs):.1f}%).\n")
    P("## 1. By family: pattern present vs absent (spread vs matched random)\n\n| family | present | absent | present, selection half | present, confirmation half |\n|---|---|---|---|---|")
    for f in FAM:
        a = C.trade_rows(recs, "v3", lambda r, f=f: f in r["_fam"])
        b = C.trade_rows(recs, "v3", lambda r, f=f: f not in r["_fam"])
        P(f"| {f} | {C.cell(a)} | {C.cell(b)} | {C.cell([x for x in a if C.half(x['day']) == 'sel'])} | {C.cell([x for x in a if C.half(x['day']) == 'conf'])} |")
    P("\n## 2. By detector (n >= 30 filled)\n\n| detector | present: spread | halves (sel / conf) |\n|---|---|---|")
    for det in sorted({d for r in recs for d in r["_pat"]}):
        a = C.trade_rows(recs, "v3", lambda r, det=det: det in r["_pat"])
        if len(a) < 30:
            P(f"| {det} | n={len(a)} (<30) | |")
            continue
        P(f"| {det} | {C.cell(a)} | {C.cell([x for x in a if C.half(x['day']) == 'sel'])} / {C.cell([x for x in a if C.half(x['day']) == 'conf'])} |")
    P("\n## 3. Inside the conviction ranking: any pattern x third (does the sequence add to conviction?)\n\n| third | pattern present | pattern absent |\n|---|---|---|")
    for th, lab in ((1, "top"), (2, "middle"), (3, "bottom")):
        a = C.trade_rows(recs, "v3", lambda r, th=th: r["_third"] == th and bool(r["_pat"]))
        b = C.trade_rows(recs, "v3", lambda r, th=th: r["_third"] == th and not r["_pat"])
        P(f"| {lab} | {C.cell(a)} | {C.cell(b)} |")
    P("\n## 4. Base-breakout family x READY status\n\n| cut | spread |\n|---|---|")
    for lab, f in (("ready + base-breakout pattern", lambda r: r.get("status") == "ready" and "base_breakout" in r["_fam"]), ("ready, no pattern", lambda r: r.get("status") == "ready" and not r["_fam"]),
                   ("watchlist + pattern", lambda r: r.get("status") == "watchlist" and bool(r["_fam"])), ("watchlist, no pattern", lambda r: r.get("status") == "watchlist" and not r["_fam"])):
        P(f"| {lab} | {C.cell(C.trade_rows(recs, 'v3', f))} |")
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])

"""R-115 item 3: Stage 1 alone (stage_graduate_to_core) vs matched random and vs the other D1 conversions.
Run: python3 -I stage1.py out.md  (pickles: /home/claude/d1third/g0_*, g2_* ; /home/claude/d1third_g1/g1_*)"""
import sys, glob
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/sq/v3c")
import numpy as np
import analyze_d1_third as D
import analyze_v3c as A
sets = {"g0+g2 (the earlier grids)": sorted(glob.glob("/home/claude/d1third/g[02]_p*.pkl")),
        "g1 (new, independent dates)": sorted(glob.glob("/home/claude/d1third_g1/g1_p*.pkl"))}
sets["all three pooled"] = sum(sets.values(), [])
out = []; P = out.append
P("# Stage 1 alone, D1-on replay validation (R-115 item 3)\n")
P("Stage 1 = the D1 conversion `stage_graduate_to_core` (a below-tier row graduated into the core desk), taken exactly as the live D1 does. Spread = trade R minus the mean R of its own matched placebo controls (same day, industry, ATR and turnover quintile, same stop and targets, next-open entry, same exit and costs), as in every earlier replay. Duplicates (symbol, entry bar, horizon) are counted once. CI = month-block bootstrap. Halves: selection to 2023-06-30, confirmation from 2023-08-01.\n")
def rowsfor(recs, f):
    return D.spread_rows(recs, lambda i, r: f(r))
def fmt_raw(rows):
    return f"{np.mean([x[1] for x in rows]):+.3f}" if rows else "n/a"
for name, paths in sets.items():
    recs = D.load(paths); days = {r["day"] for r in recs}
    st = lambda r: "stage_graduate_to_core" in (r.get("d1_converted") or []) and len(r.get("d1_converted") or []) == 1
    stany = lambda r: "stage_graduate_to_core" in (r.get("d1_converted") or [])
    P(f"## {name}: {len(recs)} surfaced rows, {len(days)} report days ({recs[0]['day']} .. {recs[-1]['day']})\n")
    P("| cohort | filled n | E[R] raw | spread vs matched random, CI | selection half | confirmation half |\n|---|---|---|---|---|---|")
    types = sorted({D.conv_type(r) for r in recs if r.get("d1_converted")})
    for lab, f in [("**Stage 1 alone** (only stage_graduate_to_core)", st), ("Stage 1 in any combination", stany)] + [(f"conversion: {t}", (lambda r, t=t: D.conv_type(r) == t)) for t in types if t != "stage_graduate_to_core"] + [("all converted rows", lambda r: bool(r.get("d1_converted"))), ("natural rows", lambda r: not r.get("d1_converted"))]:
        rows = rowsfor(recs, f); s, c = D.halves(rows)
        P(f"| {lab} | {len(rows)} | {fmt_raw(rows)} | {D.cell(rows)} | {s} | {c} |")
    P("")
    P("Stage 1 alone by horizon and by year:\n\n| slice | filled n | E[R] raw | spread vs random, CI |\n|---|---|---|---|")
    rows = rowsfor(recs, st)
    for hn in sorted({r["horizon"] for r in recs}):
        x = rowsfor(recs, lambda r, hn=hn: st(r) and r["horizon"] == hn); P(f"| horizon {hn} | {len(x)} | {fmt_raw(x)} | {D.cell(x)} |")
    for y in sorted({d[:4] for d, *_ in rows}):
        x = [t for t in rows if t[0][:4] == y]; P(f"| {y} | {len(x)} | {fmt_raw(x)} | {D.cell(x)} |")
    n_syms = len({(r["symbol"]) for r in recs if st(r)}); n_days = len({r["day"] for r in recs if st(r)})
    P(f"\nDistinct symbols {n_syms}, distinct report days {n_days} among the surfaced Stage 1 rows.\n")
open(sys.argv[1], "w").write("\n".join(out)); print("\n".join(out))

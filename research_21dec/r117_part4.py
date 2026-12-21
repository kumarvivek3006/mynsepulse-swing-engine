"""r117_part4.py — R-117 Part 4 / R-122 clarification A: per-layer ABLATION on the complete-stack BASELINE replay (research only; NOT the definitive test). Conviction is recomputed from the stored per-row layer scores (r117_common.conv, the
live additive weighted mean) with one layer dropped at a time; rows are re-ranked in thirds within day x horizon; the question is whether the ranking's top-minus-bottom spread (filled v2-plan trades vs matched random) changes.
L10 = `technical`, L11 = `entry_refinement` (the layers the original 8-year replay did not have). Usage: python3 -I r117_part4.py OUT.md COMPLETE.pkl..."""
import sys
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import numpy as np
import r117_common as C
recs = C.load(sys.argv[2:])
rows = C.trade_rows(recs)
idx = {id(r): i for i, r in enumerate(recs)}
LAYERS = list(C.W)
VARIANTS = [("full conviction (as stored layer scores)", ()), ("without L10 (technical) and L11 (entry_refinement)", ("technical", "entry_refinement")), ("without L10 only", ("technical",)), ("without L11 only", ("entry_refinement",))]
VARIANTS += [(f"without {k}", (k,)) for k in LAYERS if k not in ("technical", "entry_refinement")]
VARIANTS += [("only regime + sector + rs + stage (the price-only core)", tuple(k for k in LAYERS if k not in ("regime", "sector", "rs", "stage")))]
out = []; P = out.append
P("# R-117 Part 4 / R-122 A: per-layer ablation on the BASELINE replay (research only; NOT the definitive test)\n")
P(f"{len(recs)} surfaced rows, {len(rows)} filled v2-plan trades with matched controls. Conviction is recomputed from the stored layer scores; the surfaced set is the one the baseline run produced (a layer cannot change WHICH rows surface here, only their ranking). Fundamentals are missing on every row in this replay (weights 5 / 25 / 35 absent), so a `without fundamental` line equals the baseline.\n")
P("| variant | top third | middle | bottom third | top - bottom (mean, 95% CI) | top-third overlap with full | Spearman vs full |\n|---|---|---|---|---|---|---|")
base_rank = None
base_score = None
for name, skip in VARIANTS:
    sc = [C.conv(r["layers"], r["horizon"], skip=skip) for r in recs]
    th = C.thirds(recs, score=lambda r, _s=dict((id(r), s) for r, s in zip(recs, sc)): _s[id(r)] if _s[id(r)] is not None else -1)
    cells, top = {}, []
    for t in (1, 2, 3):
        z = [x for x in rows if th.get(idx[id(x["rec"])]) == t]
        cells[t] = z
    d = [x["spread"] for x in cells[1]]
    # top minus bottom: difference of means with month-block bootstrap on the stacked sample (top +, bottom -)
    stack = [x["spread"] for x in cells[1]] + [-x["spread"] for x in cells[3]]
    blocks = [x["day"][:7] for x in cells[1]] + [x["day"][:7] for x in cells[3]]
    nt, nb = len(cells[1]), len(cells[3])
    dm = (np.mean([x["spread"] for x in cells[1]]) - np.mean([x["spread"] for x in cells[3]])) if nt and nb else float("nan")
    # CI: bootstrap months jointly
    ms = sorted({x["day"][:7] for x in cells[1] + cells[3]})
    rng = np.random.default_rng(5)
    bt = {m: [x["spread"] for x in cells[1] if x["day"][:7] == m] for m in ms}
    bb = {m: [x["spread"] for x in cells[3] if x["day"][:7] == m] for m in ms}
    ds = []
    for _ in range(600):
        pick = rng.integers(0, len(ms), len(ms))
        a = [v for i in pick for v in bt[ms[i]]]
        b_ = [v for i in pick for v in bb[ms[i]]]
        if a and b_:
            ds.append(np.mean(a) - np.mean(b_))
    lo, hi = (np.percentile(ds, 2.5), np.percentile(ds, 97.5)) if ds else (float("nan"), float("nan"))
    topset = {i for i, t in th.items() if t == 1}
    sv = np.array([s if s is not None else np.nan for s in sc], float)
    if base_rank is None:
        base_rank, base_top, base_sv = True, topset, sv
    ok = ~np.isnan(sv) & ~np.isnan(base_sv)
    from scipy.stats import spearmanr
    rho = spearmanr(sv[ok], base_sv[ok])[0] if ok.sum() > 10 else float("nan")
    ov = len(topset & base_top) / max(1, len(base_top))
    P(f"| {name} | {C.cell(cells[1])} | {C.cell(cells[2])} | {C.cell(cells[3])} | {dm:+.3f} [{lo:+.3f}, {hi:+.3f}] | {ov:.0%} | {rho:.3f} |")
P("\nReading rule: a layer earns its place only if dropping it moves top-minus-bottom down with a CI that excludes the full line's value; a layer whose removal leaves the ranking essentially unchanged (overlap and Spearman near 1) carries no information in this baseline. Every cell is a spread vs matched random controls (negative = worse than random).")
open(sys.argv[1], "w").write("\n".join(out) + "\n"); print("\n".join(out))

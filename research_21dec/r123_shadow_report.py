"""r123_shadow_report.py — read the R-119 shadow-switches replay (stride 9, 2 parts): what the optional layers would do to conviction. Research only; SHADOW run on SURFACED rows, not the definitive test."""
import pickle, sys, collections
import numpy as np
from scipy.stats import spearmanr

recs = []
for p in sys.argv[1:]:
    recs += [r for r in pickle.load(open(p, "rb")) if "error" not in r and r.get("shadow")]
print(f"# Shadow-switches replay (patterns, volume features, tag levels, confluence 5/10/15) — SHADOW, surfaced rows only\n\n{len(recs):,} surfaced rows, {len({r['day'] for r in recs})} report days (every 9th session).\n")
V = lambda r: r["shadow"]["v3_opt_shadow"]
# 1. patterns
det = collections.defaultdict(list); best = collections.Counter(); nsc = 0; pat, live, with_ = [], [], []
for r in recs:
    o = V(r); p = o.get("pattern")
    if p and p.get("score") is not None:
        nsc += 1; pat.append(p["score"]); live.append(o["score_live"]); with_.append(o["score_with"])
        its = (p.get("detail") or {}).get("items") or []
        for it in its: det[it["detector"]].append(it["score"])
        if its: best[p["detail"].get("best")] += 1
print("## Patterns (SURGE_V3_PATTERNS=shadow)\n")
print(f"Pattern layer scored on {nsc:,} of {len(recs):,} surfaced rows ({100*nsc/len(recs):.1f}%).  corr(pattern score, live conviction) = {spearmanr(pat, live)[0]:+.3f};  corr(conviction with pattern, live conviction) = {spearmanr(with_, live)[0]:+.3f};  mean change {np.mean(np.array(with_)-np.array(live)):+.2f} (sd {np.std(np.array(with_)-np.array(live)):.2f}).\n")
print("| detector | rows where it fired | mean item score | rows where it is the best |\n|---|---|---|---|")
for k, v in sorted(det.items(), key=lambda kv: -len(kv[1])):
    print(f"| {k} | {len(v):,} | {np.mean(v):.1f} | {best.get(k,0):,} |")
print(f"\nDetectors that never fired on a surfaced row: see the 20-detector list in `e2_detectors`; fired here: {len(det)}.\n")
# 2. volfeat
vs, vl = [], []
for r in recs:
    o = V(r); v = o.get("volfeat")
    if v and v.get("score") is not None:
        vs.append(v["score"]); vl.append(o["score_live"])
print("## Volume features (SURGE_V3_VOLFEAT=shadow)\n")
print(f"Scored on {len(vs):,} rows ({100*len(vs)/len(recs):.1f}%); corr(volfeat score, live conviction) = {spearmanr(vs, vl)[0]:+.3f}.\n")
# 3. outcome value inside the surfaced set (v3 geometry net R of filled trades)
def netr(r):
    t = (r.get("var") or {}).get("v3")
    return t[0] if t and t[2] else None
by = collections.defaultdict(list)
for r in recs:
    by[(r["day"], r["horizon"])].append(r)
def top_third_R(key, label):
    xs, ov = [], []
    for k, rows in by.items():
        rows = [x for x in rows if key(x) is not None]
        if len(rows) < 9: continue
        o = sorted(rows, key=lambda x: -key(x))[: len(rows)//3]
        xs += [netr(x) for x in o if netr(x) is not None]
    return np.mean(xs) if xs else np.nan, len(xs)
print("## Does adding the optional layers re-rank toward better trades? (net R of filled v3-geometry trades, top third of each day-horizon set)\n")
print("| ranking | mean net R | n |\n|---|---|---|")
for lab, key in (("live conviction", lambda x: V(x)["score_live"]), ("with patterns + volume features", lambda x: V(x)["score_with"]),
                 ("confluence w=5", lambda x: x["shadow"]["confluence_shadow"].get("5")), ("confluence w=10", lambda x: x["shadow"]["confluence_shadow"].get("10")), ("confluence w=15", lambda x: x["shadow"]["confluence_shadow"].get("15"))):
    m, n = top_third_R(key, lab)
    print(f"| {lab} | {m:+.3f} | {n:,} |")
allr = [netr(r) for r in recs if netr(r) is not None]
print(f"| (all surfaced filled rows) | {np.mean(allr):+.3f} | {len(allr):,} |\n")
print("Overlap of the top third (live vs with-optional-layers): " + f"{np.mean([len(set(id(x) for x in sorted(rows,key=lambda x:-V(x)['score_live'])[:len(rows)//3]) & set(id(x) for x in sorted(rows,key=lambda x:-V(x)['score_with'])[:len(rows)//3]))/max(1,len(rows)//3) for rows in by.values() if len(rows)>=9]):.0%}\n")
# 4. tag levels
tl = [r["shadow"]["tag_levels_shadow"] for r in recs if r["shadow"].get("tag_levels_shadow")]
print("## Tag levels (SURGE_TAG_LEVELS=shadow)\n")
if tl:
    rp = np.array([t["risk_pct"] / t["l13_risk_pct"] for t in tl if t.get("l13_risk_pct")])
    print(f"{len(tl):,} rows carry a tag-level plan ({100*len(tl)/len(recs):.1f}% of surfaced). Tag stop risk / Layer 13 risk: median {np.median(rp):.2f}x (p10 {np.percentile(rp,10):.2f}, p90 {np.percentile(rp,90):.2f}); over the live cap {sum(1 for t in tl if t.get('over_live_cap'))}, size-down factor < 1 on {sum(1 for t in tl if (t.get('sizedown_factor') or 1) < 1)}, targets from Layer 13 on {sum(1 for t in tl if t.get('targets_from')=='l13')}.")
    print("\nOutcome comparison of tag levels vs Layer 13 needs a re-simulation of each trade on its own levels: it belongs to the Step 3 replay and is not claimed here.\n")

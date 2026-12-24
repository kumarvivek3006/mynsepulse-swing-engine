import pickle, glob, numpy as np, pandas as pd
A, L = [], []
for f in sorted(glob.glob("/home/claude/r183/out_*.pkl")):
    o = pickle.load(open(f, "rb")); A += o["A"]; L += o["L"]
def boot(x, n=2000):
    x = np.asarray(x, float)
    if len(x) < 5: return "n<5"
    r = np.random.default_rng(1); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(n)]
    return f"[{np.percentile(m, 2.5):+.2f}, {np.percentile(m, 97.5):+.2f}]"
def line(lab, g):
    f = g[g.net_r.notna()].copy()
    if not len(f): return f"| {lab} | {len(g)} | 0 | | | | | {g.rejected.value_counts().head(2).to_dict()} |"
    f["y"] = f.date.str[:4].astype(int); ex = f[f.y != 2023].net_r; rc = f[f.y >= 2024].net_r
    rj = g[g.net_r.isna()].rejected.value_counts().head(2).to_dict() if "rejected" in g else {}
    return f"| {lab} | {len(g)} | {len(f)} | {f.net_r.mean():+.3f} {boot(f.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) | {100*(f.net_r>0).mean():.0f} | {rj} |"
a = pd.DataFrame(A); a = a[a.get("fill").notna()] if "fill" in a else a
print("## (a) BO_FVG combination\n| variant | signals | fills | mean net R [95% CI] | ex-2023 | 2024-26 (n) | win % | top rejections |\n|---|---|---|---|---|---|---|---|")
for (v, fm), g in a.groupby(["var", "fill"]): print(line(f"{v} / fill {fm}", g))
l = pd.DataFrame(L); l2 = l[l.entry_rule.notna()]
print(f"\nLATE events: {l.symbol.count() - len(l2) + len(l2)//6}; no retest within 10 sessions: {(l.rejected == 'no_retest').sum()}; with a retest: {len(l2)//6}")
print("\n## (b) LATE retest of the base breakout\n| entry / stop | signals | fills | mean net R [95% CI] | ex-2023 | 2024-26 (n) | win % | top rejections |\n|---|---|---|---|---|---|---|---|")
for (e, s), g in l2.groupby(["entry_rule", "stop_rule"]): print(line(f"{e} / {s} (median risk {g.risk.median():.1f} %)", g))

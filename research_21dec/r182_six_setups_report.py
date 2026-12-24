import pickle, glob, numpy as np, pandas as pd
o = []
for f in sorted(glob.glob("/home/claude/r182/out_*.pkl")): o += pickle.load(open(f, "rb"))
d = pd.DataFrame(o)
def boot(x, n=2000):
    x = np.asarray(x, float)
    if len(x) < 5: return "n<5"
    r = np.random.default_rng(1); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(n)]
    return f"[{np.percentile(m, 2.5):+.2f}, {np.percentile(m, 97.5):+.2f}]"
print("| Setup | Armed | Filled | Mean net R [95 % CI] | Ex-2023 | 2024-26 (n) | Win % | Top rejection |\n|---|---|---|---|---|---|---|---|")
for s, g in d.groupby("setup"):
    f = g[g.net_r.notna()].copy(); f["y"] = f.date.str[:4].astype(int)
    rj = g[g.net_r.isna()].rejected.value_counts()
    ex = f[f.y != 2023].net_r; rc = f[f.y >= 2024].net_r
    print(f"| {s} | {len(g)} | {len(f)} | {f.net_r.mean():+.3f} {boot(f.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) | {100*(f.net_r>0).mean():.0f} | {rj.index[0]} {rj.iloc[0]} |")
f = d[d.net_r.notna()].copy(); f["y"] = f.date.str[:4].astype(int)
print(f"| all six | {len(d)} | {len(f)} | {f.net_r.mean():+.3f} {boot(f.net_r)} | {f[f.y!=2023].net_r.mean():+.3f} | {f[f.y>=2024].net_r.mean():+.3f} ({(f.y>=2024).sum()}) | {100*(f.net_r>0).mean():.0f} | |")
print("\nby year (mean net R, n):")
for s, g in f.groupby("setup"):
    print(s, " ".join(f"{y}:{v.mean():+.2f}({len(v)})" for y, v in g.groupby("y").net_r))

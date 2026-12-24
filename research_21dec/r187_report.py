import pickle, glob, numpy as np, pandas as pd
o = []
for f in sorted(glob.glob("/home/claude/r187/out_*.pkl")): o += pickle.load(open(f, "rb"))
d = pd.DataFrame(o)
def boot(x, n=2000):
    x = np.asarray(x, float)
    if len(x) < 5: return "n<5"
    r = np.random.default_rng(1); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(n)]
    return f"[{np.percentile(m, 2.5):+.2f}, {np.percentile(m, 97.5):+.2f}]"
print("| Setup | Version | Armed | Fills | Mean net R [95 % CI] | Ex-2023 | 2024-26 (n) | Win % | Total R | Median risk of fills | Rejections |\n|---|---|---|---|---|---|---|---|---|---|---|")
for (s, v), g in d.groupby(["setup", "variant"]):
    f = g[g.net_r.notna()].copy(); f["y"] = f.date.str[:4].astype(int)
    rj = g[g.net_r.isna()].rejected.value_counts(normalize=True)
    ex = f[f.y != 2023].net_r; rc = f[f.y >= 2024].net_r
    rjs = ", ".join(f"{k} {100*x:.0f} %" for k, x in rj.items())
    print(f"| {s} | {v} | {len(g)} | {len(f)} | {f.net_r.mean():+.3f} {boot(f.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) | {100*(f.net_r>0).mean():.0f} | {f.net_r.sum():+.1f} | {f.risk_pct.median():.1f} % | {rjs} |")
print("\nby year (mean net R, n):")
for (s, v), g in d[d.net_r.notna()].assign(y=lambda x: x.date.str[:4]).groupby(["setup", "variant"]):
    print(s, v, " ".join(f"{y}:{x.mean():+.2f}({len(x)})" for y, x in g.groupby("y").net_r))
# overlap: same signal in both versions
for s in d.setup.unique():
    a = d[(d.setup == s) & (d.variant == "off")]; b = d[(d.setup == s) & (d.variant == "new")]
    ka, kb = set(zip(a.symbol, a.date)), set(zip(b.symbol, b.date))
    print(f"{s}: armed in both {len(ka & kb)}, only off {len(ka - kb)}, only new {len(kb - ka)}")
    fo = a[a.net_r.notna()]; fn = b[b.net_r.notna()]
    so, sn = set(zip(fo.symbol, fo.date)), set(zip(fn.symbol, fn.date))
    only_o = fo[[k not in sn for k in zip(fo.symbol, fo.date)]].net_r; only_n = fn[[k not in so for k in zip(fn.symbol, fn.date)]].net_r
    print(f"   fills only off: {len(only_o)} mean {only_o.mean():+.3f}; fills only new: {len(only_n)} mean {only_n.mean():+.3f}")

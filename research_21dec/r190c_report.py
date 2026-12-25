import pickle, glob, numpy as np, pandas as pd
o = []
for f in sorted(glob.glob("/home/claude/r190/c_*.pkl")): o += pickle.load(open(f, "rb"))
d = pd.DataFrame(o); d["y"] = d.date.str[:4].astype(int)
print("errors:", d.rejected.fillna("").str.startswith("error").sum())
def boot(x, n=2000):
    x = np.asarray(x, float)
    if len(x) < 5: return "n<5"
    r = np.random.default_rng(1); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(n)]
    return f"[{np.percentile(m, 2.5):+.2f}, {np.percentile(m, 97.5):+.2f}]"
order = ["SW_BASE_BREAKOUT", "PULLBACK", "BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "BO_PULLBACK", "BO_FVG", "WYCKOFF_ACC"]
print("| Setup | Version | Armed | Fills | Mean net R [95 % CI] | Ex-2023 | 2024-26 (n) | Win % | Total R | Median risk | Top rejections |\n|---|---|---|---|---|---|---|---|---|---|---|")
for s in order:
    for v in (("off", "fix", "f1", "pace") if s == "SW_BASE_BREAKOUT" else ("off", "fix")):
        g = d[(d.setup == s) & (d.variant == v)]
        f = g[g.net_r.notna()]
        rj = g[g.net_r.isna()].rejected.value_counts(normalize=True).head(3)
        ex = f[f.y != 2023].net_r; rc = f[f.y >= 2024].net_r
        print(f"| {s} | {v} | {len(g)} | {len(f)} | {f.net_r.mean():+.3f} {boot(f.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) | {100*(f.net_r>0).mean():.0f} | {f.net_r.sum():+.1f} | {f.risk_pct.median():.1f} % | {', '.join(f'{k} {100*x:.0f} %' for k, x in rj.items())} |")
print("\nby year (mean net R, fills):")
for s in order:
    for v in (("off", "fix", "f1", "pace") if s == "SW_BASE_BREAKOUT" else ("off", "fix")):
        f = d[(d.setup == s) & (d.variant == v) & d.net_r.notna()]
        print(f"{s:17s} {v:3s}", " ".join(f"{y}:{x.mean():+.2f}({len(x)})" for y, x in f.groupby("y").net_r))
print("\nfixed, by reversal type (mean net R, fills):")
f = d[(d.variant == "fix") & d.net_r.notna() & d.reversal.notna()]
print(f.groupby(["setup", "reversal"]).net_r.agg(["mean", "count"]).round(3).to_string())

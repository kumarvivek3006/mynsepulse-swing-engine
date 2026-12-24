import pickle, glob, numpy as np, pandas as pd
exec(open("research_21dec/r181_liquidity_bands.py").read().split("def report")[0])
df["rk"] = df.groupby("trade_date")["tv20"].rank(ascending=False)
rkmap = df.set_index(["symbol", "trade_date"])["rk"]
def rep(name, d):
    d = d[d.net_r.notna()].copy(); d["rk"] = [rkmap.get((s, dt), np.nan) for s, dt in zip(d.symbol, d.date)]; d["y"] = d.date.str[:4].astype(int)
    print(f"\n## {name} (by daily traded-value rank)\n| rank | fills | mean net R [95% CI] | ex-2023 | 2024-26 (n) |\n|---|---|---|---|---|")
    for lab, m in (("top 275", d.rk <= 275), ("rank 276-390", (d.rk > 275) & (d.rk <= 390)), ("top 390", d.rk <= 390)):
        x = d[m]; ex = x[x.y != 2023].net_r; rc = x[x.y >= 2024].net_r
        print(f"| {lab} | {len(x)} | {x.net_r.mean():+.3f} {boot(x.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) |")
rep("Base breakout", load("/home/claude/r177/out_*.pkl"))
pv = load("/home/claude/r165/v3_*.pkl"); rep("Zone pullback v2", pv[pv.variant == "F_hybrid"])

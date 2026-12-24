"""R-181: liquidity-band analysis of existing replays (base breakout R-177, zone pullback R-166 v3) with the LIVE liquidity measure: 20-day MEDIAN traded value (Rs crore) at the signal date."""
import pickle, glob, numpy as np, pandas as pd
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv")
df["tv"] = df.adj_close * df.volume / 1e7
df = df.sort_values(["symbol", "trade_date"])
df["tv20"] = df.groupby("symbol")["tv"].transform(lambda s: s.rolling(20).median())
tvmap = df.set_index(["symbol", "trade_date"])["tv20"]
def load(pat):
    o = []
    for f in sorted(glob.glob(pat)): o += pickle.load(open(f, "rb"))
    return pd.DataFrame(o)
def boot(x, n=2000, seed=1):
    x = np.asarray(x, float)
    if len(x) < 5: return (np.nan, np.nan)
    r = np.random.default_rng(seed); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(n)]
    return round(np.percentile(m, 2.5), 3), round(np.percentile(m, 97.5), 3)
def report(name, d):
    d = d[d.net_r.notna()].copy()
    d["tv20"] = [tvmap.get((s, dt), np.nan) for s, dt in zip(d.symbol, d.date)]
    d["y"] = d.date.str[:4].astype(int)
    bands = [("≥ ₹50 cr", d.tv20 >= 50), ("₹20-50 cr", (d.tv20 >= 20) & (d.tv20 < 50)), ("₹10-20 cr", (d.tv20 >= 10) & (d.tv20 < 20)), ("< ₹10 cr", d.tv20 < 10),
             ("≥ ₹20 cr (proposed)", d.tv20 >= 20)]
    print(f"\n## {name}\n| band | fills | mean net R [95% CI] | ex-2023 | 2024-26 (n) | win % |\n|---|---|---|---|---|---|")
    for lab, m in bands:
        x = d[m]
        if not len(x): print(f"| {lab} | 0 | | | | |"); continue
        ex = x[x.y != 2023].net_r; rc = x[x.y >= 2024].net_r
        print(f"| {lab} | {len(x)} | {x.net_r.mean():+.3f} {boot(x.net_r)} | {ex.mean():+.3f} | {rc.mean():+.3f} ({len(rc)}) | {100*(x.net_r>0).mean():.0f} |")
bb = load("/home/claude/r177/out_*.pkl")
report("Swing base breakout (R-177 harness: every stock, near horizon, levels v2, ladder exit, 0.5 % cost)", bb)
pv = load("/home/claude/r165/v3_*.pkl")
for v, g in pv.groupby("variant"):
    gg = g[g.net_r.notna()]
    pass
report("Support-zone pullback v2 (R-166 shipped variant, every stock, levels v2, ladder exit, 0.5 % cost)", pv[pv.variant == "F_hybrid"])

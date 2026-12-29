"""R-201 analysis of r201_targets_replay.py output: target reach by source, the proposed T1-T3, and the exit variants (paired, month-clustered bootstrap)."""
import pickle, numpy as np, pandas as pd, collections, sys
rows = pickle.load(open("/home/claude/r201/t_0.pkl", "rb")) + pickle.load(open("/home/claude/r201/t_1.pkl", "rb"))
df = pd.DataFrame(rows); df["year"] = df.date.str[:4].astype(int); df["month"] = df.date.str[:7]
rng = np.random.default_rng(7)
def ci(diff, groups, n=2000):
    g = pd.Series(diff).groupby(groups.values); keys = list(g.groups); sums = g.sum(); cnts = g.count()
    bs = []
    for _ in range(n):
        pick = rng.choice(len(keys), len(keys)); s = sums.iloc[pick].sum(); c = cnts.iloc[pick].sum(); bs.append(s / c)
    return np.percentile(bs, [2.5, 97.5])
print(f"trades {len(df)}, symbols {df.symbol.nunique()}, {df.date.min()} to {df.date.max()}")
print(df.groupby("setup").agg(n=("net_r", "size"), mean=("net_r", "mean"), open_air=("open_air", "mean")).round(3).to_string())
print(f"all: mean net R {df.net_r.mean():+.3f}; open air share {df.open_air.mean():.1%}")
# blank today: open air with no base measured move projection
df["has_base"] = df.cand.apply(lambda c: "base_mm" in c)
blank = df.open_air & ~df.has_base
print(f"\nblank target today (open air, no base projection): {blank.sum()} of {len(df)} ({blank.mean():.1%})")
print(blank.groupby(df.setup).mean().round(3).to_string())
# reach by source
print("\nTarget source: available % | median distance R | reached before the ladder exit % | median sessions to reach")
src = ["supply_t1", "base_mm", "leg_high", "ext_1272", "ext_1618", "ext_2618", "abcd", "wk_R1", "wk_R2", "wk_R3", "mo_R1", "mo_R2", "mo_R3"]
tab = []
for s in src:
    av = df.cand.apply(lambda c: s in c); sub = df[av]
    if not len(sub): continue
    dist = sub.cand.apply(lambda c: c[s]); rc = sub.reach.apply(lambda r: r.get(s))
    hit = rc.notna()
    tab.append((s, f"{av.mean():.0%}", f"{dist.median():.2f}", f"{hit.mean():.0%}", f"{rc[hit].median():.0f}" if hit.any() else "-", len(sub)))
print(pd.DataFrame(tab, columns=["source", "avail", "med_R", "reached", "med_sess", "n"]).to_string(index=False))
# reach by distance bucket (all sources pooled) - calibration
print("\nReach by distance (all candidate targets pooled):")
pts = [(v, r.get(k) is not None) for c, r in zip(df.cand, df.reach) for k, v in c.items()]
p = pd.DataFrame(pts, columns=["R", "hit"]); p["bucket"] = pd.cut(p.R, [0, 0.5, 1, 1.5, 2, 3, 5, 10, 1e9])
print(p.groupby("bucket", observed=True).hit.agg(["size", "mean"]).round(3).to_string())
# proposed T1-T3
print("\nProposed ladder (supply first, else projections >= 0.5R apart):")
for T in ("T1", "T2", "T3"):
    has = df.prop.apply(lambda d: T in d); sub = df[has]
    dist = sub.prop.apply(lambda d: d[T][2]); hit = sub.prop.apply(lambda d: d[T][3] is not None)
    print(f"  {T}: available {has.mean():.1%} (open air {has[df.open_air].mean():.1%}), median {dist.median():.2f}R, reached {hit.mean():.1%}")
    src_c = collections.Counter(d[T][0] for d in sub.prop); print("     sources:", dict(src_c.most_common(6)))
anyt = df.prop.apply(lambda d: "T1" in d)
print(f"  rows with at least T1 under the proposal: {anyt.mean():.1%}; among today's blank rows: {anyt[blank].mean():.1%}")
# exit variants
print("\nExit variants (paired on the same fills; 95 % CI month-clustered):")
for v in ("p33", "be1", "be15"):
    for lab, m in (("all", df.index == df.index), ("open air", df.open_air), ("ex-2023", df.year != 2023), ("2024-26", df.year >= 2024)):
        sub = df[m]; d = sub[v] - sub.net_r; lo, hi = ci(d.values, sub.month)
        print(f"  {v:5s} {lab:9s} n={len(sub):4d} base {sub.net_r.mean():+.3f} variant {sub[v].mean():+.3f} diff {d.mean():+.3f} [{lo:+.3f}, {hi:+.3f}]")
for v in ("be1", "be15"):
    print(f"  {v}: trades whose result changed {(df[v] != df.net_r).mean():.1%}")
print("\nby setup, base vs be1 / be15 / p33:")
print(df.groupby("setup")[["net_r", "be1", "be15", "p33"]].mean().round(3).to_string())
# how often a trade reached +1R / +1.5R but fell back to the initial stop
gb = df[(df.max_r >= 1.0) & (df.exit.isin(["stop", "stop_gap", "fill_day"]))]
print(f"\nreached >= +1R then exited at the initial stop: {len(gb)} ({len(gb) / len(df):.1%}); >= +1.5R: {((df.max_r >= 1.5) & df.exit.isin(['stop', 'stop_gap'])).sum()}")
print("exit reasons:", df.exit.value_counts().to_dict())
print("median R as % of price:", round(df.R_pct.median(), 2))
# variant ladder: T1 >= 1R (supply T1 kept as-is when present, as it gates R:R), next targets >= 1R apart
print("\nLadder with a 1R floor and 1R spacing (from the same candidates):")
def lad(c, floor=1.0, gap=1.0):
    out = []
    if "supply_t1" in c: out.append(("supply_t1", c["supply_t1"]))
    for nm, v in sorted(((k, v) for k, v in c.items() if k != "supply_t1"), key=lambda kv: kv[1]):
        if v < floor: continue
        if out and v < out[-1][1] + gap: continue
        out.append((nm, v))
        if len(out) == 3: break
    return out
L = [lad(c) for c in df.cand]
for i, T in enumerate(("T1", "T2", "T3")):
    has = [len(l) > i for l in L]; hs = pd.Series(has)
    d = [l[i][1] for l in L if len(l) > i]; h = [r.get(l[i][0]) is not None for l, r in zip(L, df.reach) if len(l) > i]
    srcs = collections.Counter(l[i][0] for l in L if len(l) > i)
    print(f"  {T}: available {hs.mean():.1%} (today's blank rows {hs[blank.values].mean():.1%}), median {np.median(d):.2f}R, reached {np.mean(h):.1%}; sources {dict(srcs.most_common(5))}")
for lab, m in (("2024-26", df.year >= 2024), ("open air", df.open_air)):
    Ls = [l for l, k in zip(L, m) if k]; Rs = df.reach[m]
    for i, T in enumerate(("T1", "T2", "T3")):
        h = [r.get(l[i][0]) is not None for l, r in zip(Ls, Rs) if len(l) > i]
        print(f"     {lab} {T} reached {np.mean(h):.1%} (n {len(h)})")

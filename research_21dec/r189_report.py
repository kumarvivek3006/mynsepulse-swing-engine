import pickle, numpy as np, pandas as pd
o = {}
for p in (0, 1):
    x = pickle.load(open(f"diag_{p}.pkl", "rb"))
    for k, v in x.items(): o.setdefault(k, []).extend(v)
D = {k: pd.DataFrame(v) for k, v in o.items()}
def m(x):
    x = pd.Series(x).dropna()
    if len(x) < 5: return f"n={len(x)}"
    r = np.random.default_rng(1); bs = [x.sample(len(x), replace=True, random_state=int(r.integers(1e9))).mean() for _ in range(400)]
    rc = None
    return f"{x.mean():+.3f} [{np.percentile(bs,2.5):+.2f},{np.percentile(bs,97.5):+.2f}] n={len(x)}"
def m2(df, col):
    x = df[[col, "y"]].dropna(); return f"{m(x[col])} | 2024-26 {x[x.y>=2024][col].mean():+.3f} (n={(x.y>=2024).sum()})"
b = D["bos"]; print("=== BOS: qualifying breaks", len(b))
print(" failed before any retest:", f"{100*b.failed.mean():.0f} %")
td = b.touch_day.dropna(); print(" first ATR-zone touch day after break: p25/50/75", np.percentile(td,[25,50,75]), "| touch after day 5 (live misses):", f"{100*(td>5).mean():.0f} % of touched")
print(" live first-touch within 5 days and 1 %:", f"{100*b.touch_1pct_live.mean():.0f} % of breaks")
c = b[b.touch_1pct_live]
print(" live touch bar: reversal", f"{100*c.cur_rev.mean():.0f} %", "close above level", f"{100*c.cur_close_above.mean():.0f} %", "lower low next 3", f"{100*c.cur_lower.mean():.0f} %")
print(" proxy live (first touch):", m2(b, "cur_R")); print(" proxy alt (ATR zone, 20 d, reversal, stop under pullback low):", m2(b, "alt_R"))
ob = D["ob"]; print("\n=== ORDER BLOCK returns", len(ob))
for col in ["rev", "red", "fvg", "imp_vol15", "ob_vol12", "deeper_mid", "through"]: print(f" {col}: {100*ob[col].mean():.0f} %")
print(" risk p25/50/75", np.percentile(ob.risk,[25,50,75]).round(1))
print(" proxy live:", m2(ob, "cur_R")); print(" proxy alt (reversal inside block):", m2(ob, "alt_R"))
for col in ["fvg", "imp_vol15", "ob_vol12", "rev"]:
    print(f"  live by {col}: yes {m(ob[ob[col]].cur_R)} | no {m(ob[~ob[col]].cur_R)}")
sw = D["sw"]; print("\n=== SWEEP armed", len(sw))
for col in ["stage2", "above_rising50", "equal_lows", "low40", "mss_within5"]:
    s = sw[col].dropna().astype(bool); print(f" {col}: {100*s.mean():.0f} %  live R yes {m(sw[sw[col]==True].cur_R)} | no {m(sw[sw[col]==False].cur_R)}")
print(" proxy live:", m2(sw, "cur_R")); print(" proxy alt (enter on structure shift):", m2(sw, "mss_R"))
x = sw[sw.above_rising50 == True]; print(" live, uptrend only:", m2(x, "cur_R"))
pb = D["pb"]; print("\n=== ZONE PULLBACK armed", len(pb))
print(" supports in the leg p25/50/75", np.percentile(pb.n_sup,[25,50,75]), "| share of the leg within 0.5 ATR of some support p25/50/75", np.percentile(pb.coverage.dropna(),[25,50,75]).round(2))
print(" proxy live:", m2(pb, "cur_R"))
for lo, hi in [(1,1),(2,2),(3,99)]:
    print(f"  confluence {lo}-{hi}: {m(pb[(pb.confluence>=lo)&(pb.confluence<=hi)].cur_R)}")
for cq in [0.6, 0.8]:
    print(f"  coverage <{cq}: {m(pb[pb.coverage<cq].cur_R)} | >= {m(pb[pb.coverage>=cq].cur_R)}")
print(pb.groupby("reversal").cur_R.agg(["mean","count"]).round(3))
f = D["fvgf"]; print("\n=== BREAKOUT + FVG funnel: volume breakouts of a tight base", len(f), "| with an FVG in the breakout leg", int(f.gap.sum()),
    "| price came back into the gap", int(f.entered_gap.fillna(False).sum()), "| reached the 50 % fill", int(f.fill50.fillna(False).sum()))
s = D["sbb"]; print("\n=== SWING BASE BREAKOUT armed candidates", len(s), " intact", (s.status=="intact").sum(), " broken", (s.status=="broken").sum())
print(" prior advance before the base p25/50/75", np.percentile(s.prior_adv.dropna(),[25,50,75]).round(2), "| < 20 %:", f"{100*(s.prior_adv<0.20).mean():.0f} %")
print(" handle (last contraction) high below the pivot, ATR p25/50/75", np.percentile(s.handle_below_piv_atr.dropna(),[25,50,75]).round(2))
print(" risk p25/50/75", np.percentile(s.risk,[25,50,75]).round(1), "| risk > 8 %:", f"{100*(s.risk>8).mean():.0f} %", "| > 12 %:", f"{100*(s.risk>12).mean():.0f} %")
print(" proxy live:", m2(s, "cur_R"))
print("  prior advance >= 25 %:", m(s[s.prior_adv>=0.25].cur_R), "| < 25 %:", m(s[s.prior_adv<0.25].cur_R))
print("  breakout-day volume >= 1.4x:", m(s[s.bo_vol>=1.4].cur_R), "| < 1.4x:", m(s[s.bo_vol<1.4].cur_R))
print("  tightening:", m(s[s.tight==True].cur_R), "| not:", m(s[s.tight==False].cur_R))
print("  risk <= 8 %:", m(s[s.risk<=8].cur_R), "| > 8 %:", m(s[s.risk>8].cur_R))
print("  intact:", m(s[s.status=="intact"].cur_R), "| broken (late fresh):", m(s[s.status=="broken"].cur_R))
print("  depth <= 15 %:", m(s[s.depth<=0.15].cur_R), "| 15-35 %:", m(s[s.depth>0.15].cur_R))

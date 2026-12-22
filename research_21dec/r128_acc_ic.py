"""r128_acc_ic.py — IC of the accumulation and smart-money layers under the live rules vs SURGE_ACC_V2=on, on the pre-tier-cut pool (R-128). Research only. Usage: python3 r128_acc_ic.py acc_p0.pkl acc_p1.pkl"""
import pickle, sys
import numpy as np
from scipy.stats import rankdata
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import r123_ic_derive as X                                                        # noqa: E402

rec = []
for p in sys.argv[1:]:
    rec += [r for r in pickle.load(open(p, "rb")) if "error" not in r]
near = {(r["day"], r["symbol"]): r for r in pickle.load(open("/home/claude/r124/near_recs.pkl", "rb"))}
rec.sort(key=lambda r: (r["day"], r["symbol"]))
rows = [(r, near[(r["day"], r["symbol"])]) for r in rec if (r["day"], r["symbol"]) in near]
days = np.array([r["day"] for r, _ in rows])
stage = np.array([-1 if n["stage"] is None else n["stage"] for _, n in rows])
sc = lambda k: np.array([np.nan if r.get(k) is None else r[k] for r, _ in rows], float)           # noqa: E731
fw = {"near": np.array([np.nan if n["fwd20"] is None else n["fwd20"] for _, n in rows]), "medium": np.array([np.nan if n["fwd120"] is None else n["fwd120"] for _, n in rows]),
      "long": np.array([np.nan if n["fwd500"] is None else n["fwd500"] for _, n in rows])}
elig = {"near": stage == 2, "medium": stage == 2, "long": np.isin(stage, (1, 2))}
groups = X.day_groups({"day": days})
half = {h: {d: X.half_of(d, h) for d in np.unique(days)} for h in X.HOR}


def ic_series(v, h):
    out = {}
    for d, i, j in groups:
        m = elig[h][i:j] & ~np.isnan(fw[h][i:j]) & ~np.isnan(v[i:j])
        if m.sum() < 30 or np.nanstd(v[i:j][m]) == 0:
            continue
        out[d] = float(np.corrcoef(rankdata(X.wins(v[i:j][m])), rankdata(X.wins(fw[h][i:j][m])))[0, 1])
    return out


def row(name, v, h):
    s = ic_series(v, h); ds = sorted(s)
    S = X.summ([s[d] for d in ds], h); se = X.summ([s[d] for d in ds if half[h][d] == "sel"], h); co = X.summ([s[d] for d in ds if half[h][d] == "conf"], h)
    return f"| {name} | {h} | {X.f3(S['mean'], 4)} | {X.f3(S['t_nw'], 2)} | {X.f3(se['mean'], 4)} | {X.f3(co['mean'], 4)} | {S['n']} |"


print(f"# Accumulation and smart-money IC, live rules vs SURGE_ACC_V2 (R-128)\n\n{len(rows):,} (day, symbol) rows, {len(set(days))} report days (every 6th session), pre-tier-cut pool, forward return 20 / 120 / 500 sessions, stage-eligible as in R-123. In-sample, price-only, survivor-biased, a bull-run sample.\n")
print("| signal | horizon | IC mean | t_NW | sel IC | conf IC | days |\n|---|---|---|---|---|---|---|")
for nm, k in (("accumulation live", "acc_live"), ("accumulation v2", "acc_v2"), ("smart money live", "sm_live"), ("smart money v2", "sm_v2")):
    for h in X.HOR:
        print(row(nm, sc(k), h))
print("\n## Score distribution (all rows, scored only)\n\n| signal | n | mean | p10 | median | p90 | share at 0 | share within 2 of 33 |\n|---|---|---|---|---|---|---|---|")
for nm, k in (("accumulation live", "acc_live"), ("accumulation v2", "acc_v2"), ("smart money live", "sm_live"), ("smart money v2", "sm_v2")):
    v = sc(k); v = v[~np.isnan(v)]
    print(f"| {nm} | {len(v):,} | {v.mean():.1f} | {np.percentile(v, 10):.1f} | {np.median(v):.1f} | {np.percentile(v, 90):.1f} | {100 * np.mean(v == 0):.1f} % | {100 * np.mean(np.abs(v - 33.3) < 2):.1f} % |")

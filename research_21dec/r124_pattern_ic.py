"""r124_pattern_ic.py — IC of the pattern score and the volume-feature score on the PRE-tier-cut pool (R-124 item 10). Research only.
Inputs: pat_p*.pkl (r124_pattern_capture.py), near_recs.pkl (R-123 capture, near rows with layers + forward returns), derived.pkl (R-123 weights). Prints markdown."""
import pickle, sys
import numpy as np
from scipy.stats import rankdata
sys.path.insert(0, ".")
import r123_ic_derive as X                                                        # noqa: E402

pat = []
for p in sys.argv[1:]:
    pat += [r for r in pickle.load(open(p, "rb")) if "error" not in r]
near = {(r["day"], r["symbol"]): r for r in pickle.load(open("/home/claude/r124/near_recs.pkl", "rb"))}
der = pickle.load(open("/home/claude/r123/derived.pkl", "rb"))
pat.sort(key=lambda r: (r["day"], r["symbol"]))
rows = [(r, near[(r["day"], r["symbol"])]) for r in pat if (r["day"], r["symbol"]) in near]
print(f"# Pattern and volume-feature IC on the pre-tier-cut pool (R-124 item 10)\n\n{len(rows):,} (day, symbol) rows over {len({r['day'] for r, _ in rows})} report days (every 6th session); pool = quality-passed, live-eligible by horizon.\n")
days = np.array([r["day"] for r, _ in rows])
stage = np.array([-1 if n["stage"] is None else n["stage"] for _, n in rows])
sc = lambda k: np.array([np.nan if r.get(k) is None else r[k] for r, _ in rows], float)           # noqa: E731
patt, vf = sc("pattern"), sc("volfeat")
present = np.where(np.isnan(patt), 0.0, 1.0)
fw = {"near": np.array([np.nan if n["fwd20"] is None else n["fwd20"] for _, n in rows]), "medium": np.array([np.nan if n["fwd120"] is None else n["fwd120"] for _, n in rows]),
      "long": np.array([np.nan if n["fwd500"] is None else n["fwd500"] for _, n in rows])}
elig = {"near": stage == 2, "medium": stage == 2, "long": np.isin(stage, (1, 2))}
LAY = X.LAY
Xl = np.array([[np.nan if n["layers"].get(l) is None else n["layers"][l] for l in LAY] for _, n in rows], float)
groups = X.day_groups({"day": days})
half = {h: {d: X.half_of(d, h) for d in np.unique(days)} for h in X.HOR}

def ic_series(v, h, resid_on=None):
    out = {}
    for d, i, j in groups:
        m = elig[h][i:j] & ~np.isnan(fw[h][i:j]) & ~np.isnan(v[i:j])
        if resid_on is not None: m &= ~np.isnan(resid_on[i:j])
        if m.sum() < 30 or np.nanstd(v[i:j][m]) == 0: continue
        a, y = rankdata(X.wins(v[i:j][m])), rankdata(X.wins(fw[h][i:j][m]))
        if resid_on is not None:
            b = rankdata(resid_on[i:j][m]); a = a - np.polyval(np.polyfit(b, a, 1), b)
            if a.std() == 0: continue
        out[d] = float(np.corrcoef(a, y)[0, 1])
    return out
def row(name, v, h, resid_on=None):
    s = ic_series(v, h, resid_on); ds = sorted(s)
    S = X.summ([s[d] for d in ds], h); se = X.summ([s[d] for d in ds if half[h][d] == "sel"], h); co = X.summ([s[d] for d in ds if half[h][d] == "conf"], h)
    return f"| {name} | {h} | {X.f3(S['mean'],4)} | {X.f3(S['t_nw'],2)} | {X.f3(S['t_eff'],2)} | {X.f3(se['mean'],4)} | {X.f3(co['mean'],4)} | {S['n']} |"
print("| signal | horizon | IC mean | t_NW | t_eff | sel IC | conf IC | days |\n|---|---|---|---|---|---|---|---|")
for h in X.HOR:
    print(row("pattern score (scored rows only)", patt, h))
for h in X.HOR:
    print(row("pattern present (0/1)", present, h))
for h in X.HOR:
    print(row("volume-feature score", vf, h))
w = {h: der[h]["A"] for h in X.HOR}
def comp(h):
    W = np.array([w[h].get(l, 0.0) for l in LAY]); have = ~np.isnan(Xl)
    num = np.where(have, Xl, 0) @ W; den = have @ W
    return np.where(den > 0, num / np.where(den > 0, den, 1), np.nan)
print("\nIncremental: IC after removing the derived-A composite (partial IC)\n")
print("| signal | horizon | partial IC | t_NW | sel | conf | days |\n|---|---|---|---|---|---|---|")
for h in X.HOR:
    c = comp(h)
    for nm, v in (("pattern score", patt), ("volume-feature score", vf)):
        s = ic_series(v, h, resid_on=c); ds = sorted(s)
        S = X.summ([s[d] for d in ds], h); se = X.summ([s[d] for d in ds if half[h][d] == "sel"], h); co = X.summ([s[d] for d in ds if half[h][d] == "conf"], h)
        print(f"| {nm} | {h} | {X.f3(S['mean'],4)} | {X.f3(S['t_nw'],2)} | {X.f3(se['mean'],4)} | {X.f3(co['mean'],4)} | {S['n']} |")
print("\nBy best detector (medium forward return, day-demeaned mean, pooled; rows where it is the best pattern):\n")
best = np.array([r.get("best") or "" for r, _ in rows]); import collections
h = "medium"; acc = collections.defaultdict(list)
for d, i, j in groups:
    m = elig[h][i:j] & ~np.isnan(fw[h][i:j])
    if m.sum() < 30: continue
    y = X.wins(fw[h][i:j][m]); y = y - y.mean(); b = best[i:j][m]
    for k in np.unique(b):
        if k: acc[k].append((y[b == k].sum(), (b == k).sum()))
print("| detector | rows | excess 120-session return |\n|---|---|---|")
for k, a in sorted(acc.items(), key=lambda kv: -sum(x[1] for x in kv[1])):
    n = sum(x[1] for x in a); print(f"| {k} | {n:,} | {sum(x[0] for x in a)/n*100:+.2f}% |")

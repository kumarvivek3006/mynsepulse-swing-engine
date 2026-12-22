"""r131_det_report.py det.pkl — per-detector replay table (markdown). CI = month-block bootstrap. Selection half before 1 Aug 2023, confirmation half after (as in the earlier studies)."""
import pickle, sys
from collections import Counter
import numpy as np
T = pickle.load(open(sys.argv[1], "rb")); RNG = np.random.default_rng(7); SPLIT = "2023-08-01"


def ci(x, mo):
    x = np.asarray(x, float)
    if len(x) < 2: return "n<2"
    k, inv = np.unique(mo, return_inverse=True)
    s, n = np.bincount(inv, weights=x), np.bincount(inv).astype(float)
    ix = RNG.integers(0, len(k), (4000, len(k))); m = s[ix].sum(1) / n[ix].sum(1)
    return f"{x.mean():+.3f} [{np.percentile(m, 2.5):+.3f}, {np.percentile(m, 97.5):+.3f}]" + (" (n<100)" if len(x) < 100 else "")


def spread(ts, kind):
    ts = [t for t in ts if t[f"ctl_{kind}"] is not None]
    return ci([t["r"] - t[f"ctl_{kind}"] for t in ts], [t["day"][:7] for t in ts])


print("| detector | entry | n | E[R] net | vs random | vs same-trend | sel half vs trend | conf half vs trend | win % | T1 % | T2 % | median MFE | median risk % | median hold |\n|" + "---|" * 14)
for d in sorted({t["det"] for t in T}):
    for v in ("touch", "confirm"):
        ts = [t for t in T if t["det"] == d and t["ver"] == v]
        if not ts: continue
        a, b = [t for t in ts if t["day"] < SPLIT], [t for t in ts if t["day"] >= SPLIT]
        f = lambda k: 100 * np.mean([t[k] for t in ts])
        print(f"| {d} | {v} | {len(ts):,} | {ci([t['r'] for t in ts], [t['day'][:7] for t in ts])} | {spread(ts, 'random')} | {spread(ts, 'stage2')} | {spread(a, 'stage2')} | {spread(b, 'stage2')} | {100 * np.mean([t['r'] > 0 for t in ts]):.0f} | {f('t1'):.0f} | {f('t2'):.0f} | {np.median([t['mfe'] for t in ts]):.2f}R | {np.median([t['risk_pct'] for t in ts]):.1f} | {np.median([t['hold'] for t in ts]):.0f} |")
print("\n| detector | entry | exits |\n|---|---|---|")
for d in sorted({t["det"] for t in T}):
    for v in ("touch", "confirm"):
        ts = [t for t in T if t["det"] == d and t["ver"] == v]
        if ts: print(f"| {d} | {v} | " + ", ".join(f"{k} {100 * n / len(ts):.0f} %" for k, n in Counter(t["exit"] for t in ts).most_common()) + " |")
print("\n| detector (touch) | feature | rank IC with R minus same-trend control, selection | confirmation |\n|---|---|---|---|")
from scipy.stats import spearmanr
for d in sorted({t["det"] for t in T}):
    ts = [t for t in T if t["det"] == d and t["ver"] == "touch" and t["ctl_stage2"] is not None]
    for f in ["confidence"] + sorted({k for t in ts for k in t["feats"]}):
        o = []
        for h in ([t for t in ts if t["day"] < SPLIT], [t for t in ts if t["day"] >= SPLIT]):
            h = [t for t in h if f == "confidence" or f in t["feats"]]
            x = [t["conf"] if f == "confidence" else t["feats"][f] for t in h]
            rho, p = spearmanr(x, [t["r"] - t["ctl_stage2"] for t in h]); o.append(f"{rho:+.3f} (p {p:.2f}, n {len(h):,})")
        print(f"| {d} | {f} | {o[0]} | {o[1]} |")

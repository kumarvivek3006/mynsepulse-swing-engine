"""r125_target_report.py — report of the R-125 target harness (research only). python3 r125_target_report.py out.md full_p0.pkl full_p1.pkl
Per variant and horizon: n filled, T1 hit %, average net R (after costs), median, average bars held, % stopped; the PAIRED difference to base (same rows, same fills) with a day-clustered bootstrap 95 % interval,
and the share of rows whose targets the variant actually changed (net R differs from base)."""
import pickle
import sys
import numpy as np

out, files = sys.argv[1], sys.argv[2:]
recs = [r for f in files for r in pickle.load(open(f, "rb")) if "res" in r]
names = list(recs[0]["res"])
rng = np.random.default_rng(125)
L = [f"# R-125 target harness: {len(recs)} READY rows (tiers A-C), {len({r['day'] for r in recs})} report days, stop = live wider Trend stop, exit policy variant A (50 % at T1, rest trailed)", ""]
L.append("Paired on the same rows and fills. In-sample, price-only, survivor-biased universe, bull-run sample, daily-bar fills. Net R after costs. T2 is not an exit under variant A.")
for hz in ("all", "near", "medium", "long"):
    rows = [r for r in recs if hz == "all" or r["horizon"] == hz]
    if not rows:
        continue
    days = sorted({r["day"] for r in rows})
    by_day = {d: [r for r in rows if r["day"] == d] for d in days}
    L += ["", f"## {hz} (n = {len(rows)})", "", "| variant | filled | changed % | T1 hit % | loss <= -0.8R % | avg bars | avg net R | median | delta vs base (95 % CI) |", "|---|---|---|---|---|---|---|---|---|"]
    base = np.array([r["res"]["base"][0] if r["res"]["base"][2] else np.nan for r in rows])
    for nm in names:
        x = np.array([r["res"][nm][0] if r["res"][nm][2] else np.nan for r in rows])
        ok = ~np.isnan(x) & ~np.isnan(base)
        f = [r["res"][nm] for r in rows if r["res"][nm][2]]
        if not f:
            continue
        t1 = 100 * np.mean([a[9] for a in f]); stp = 100 * np.mean([a[0] <= -0.8 for a in f]); bars = np.mean([a[4] for a in f])
        chg = 100 * np.mean(np.abs(x[ok] - base[ok]) > 1e-9) if ok.any() else 0.0
        d = x - base
        ci = ""
        if nm != "base" and ok.sum() > 30:
            dm = {dd: np.nanmean([d[i] for i, r in enumerate(rows) if r["day"] == dd and ok[i]]) if any(ok[i] for i, r in enumerate(rows) if r["day"] == dd) else np.nan for dd in days}
            arr = np.array([v for v in dm.values() if not np.isnan(v)])
            bs = [np.mean(rng.choice(arr, len(arr))) for _ in range(1500)]
            ci = f"{np.nanmean(d[ok]):+.3f} [{np.percentile(bs, 2.5):+.3f}, {np.percentile(bs, 97.5):+.3f}]"
        L.append(f"| {nm} | {len(f)} | {chg:.0f} | {t1:.1f} | {stp:.1f} | {bars:.1f} | {np.nanmean(x):+.3f} | {np.nanmedian(x):+.3f} | {ci} |")
open(out, "w").write("\n".join(L) + "\n")
print("\n".join(L[:30]))

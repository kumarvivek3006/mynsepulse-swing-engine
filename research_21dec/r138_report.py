"""r138_report.py state.pkl — verdict tables for the state-machine test (markdown)."""
import pickle, sys
import numpy as np
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_state_machine as SM
Z = pickle.load(open(sys.argv[1], "rb")); T = Z["T"]; RNG = np.random.default_rng(7); SPLIT = "2023-08-01"; YEARS = [str(y) for y in range(2020, 2027)]
CELLS = ["S1 spring", "S1 reclaim200", "S2 breakout", "S2 pocket_pivot", "S2 pullback", "S2 episodic_pivot", "S2 flag", "S2 cup_handle", "S3 pullback"]


def boot_mean(x, mo, n=4000):
    x = np.asarray(x, float); k, inv = np.unique(mo, return_inverse=True); s, c = np.bincount(inv, weights=x), np.bincount(inv).astype(float)
    ix = RNG.integers(0, len(k), (n, len(k))); return s[ix].sum(1) / c[ix].sum(1)
def boot_diff(a, ma, b, mb, n=4000):
    ms = {m: i for i, m in enumerate(sorted(set(ma) | set(mb)))}
    ga = (np.bincount([ms[m] for m in ma], a, len(ms)), np.bincount([ms[m] for m in ma], minlength=len(ms)))
    gb = (np.bincount([ms[m] for m in mb], b, len(ms)), np.bincount([ms[m] for m in mb], minlength=len(ms)))
    ix = RNG.integers(0, len(ms), (n, len(ms))); return ga[0][ix].sum(1) / np.maximum(ga[1][ix].sum(1), 1e-9) - gb[0][ix].sum(1) / np.maximum(gb[1][ix].sum(1), 1e-9)
def fmt(m, d): return f"{m:+.3f} [{np.percentile(d, 2.5):+.3f}, {np.percentile(d, 97.5):+.3f}]"


def stats(P, N, v):
    """P picked, N not picked; v = primary | structural. -> dict of spreads with (mean, boot, p) and halves / years."""
    R = lambda t: t[v]["r"]
    out, halves, ps = {}, {}, []
    for k in ("matched", "trend", "sector"):
        u = [t for t in P if t.get(f"{k}_{v}") is not None]
        x = [R(t) - t[f"{k}_{v}"] for t in u]; mo = [t["day"][:7] for t in u]
        if len(x) < 10: out[k] = None; ps.append(1.0); continue
        d = boot_mean(x, mo); out[k] = (np.mean(x), d); ps.append(float(np.mean(d <= 0)))
        halves[k] = [np.mean([R(t) - t[f"{k}_{v}"] for t in u if (t["day"] < SPLIT) == h] or [np.nan]) for h in (True, False)]
    if len(P) >= 10 and len(N) >= 10:
        a, b = [R(t) for t in P], [R(t) for t in N]; d = boot_diff(a, [t["day"][:7] for t in P], b, [t["day"][:7] for t in N])
        out["not_picked"] = (np.mean(a) - np.mean(b), d); ps.append(float(np.mean(d <= 0)))
        halves["not_picked"] = [np.mean([R(t) for t in P if (t["day"] < SPLIT) == h] or [np.nan]) - np.mean([R(t) for t in N if (t["day"] < SPLIT) == h] or [np.nan]) for h in (True, False)]
    else: out["not_picked"] = None; ps.append(1.0)
    yp = 0
    for y in YEARS:
        u = [t for t in P if t["day"][:4] == y]
        if u and np.nanmean([np.mean([R(t) - t[f"{k}_{v}"] for t in u if t.get(f"{k}_{v}") is not None] or [np.nan]) for k in ("matched", "trend", "sector")]) > 0: yp += 1
    return out, halves, yp, max(ps)


rows = {}
for v in ("primary", "structural"):
    for c in CELLS:
        P = [t for t in T if t["cell"] == c and t["stream"] == "pick"]; N = [t for t in T if t["cell"] == c and t["stream"] == "not"]
        rows[(c, v)] = (P, N, *stats(P, N, v))
# Benjamini-Hochberg on the primary rule
pv = sorted([(rows[(c, "primary")][5], c) for c in CELLS]); m = len(pv); q = {}
prev = 1.0
for i in range(m - 1, -1, -1):
    prev = min(prev, pv[i][0] * m / (i + 1)); q[pv[i][1]] = prev

st = Z["state_table"]; tot = st[1:].sum()
print("## State table (liquid stock-days, every 5th session)\n\n| state | share of stock-days | next 60 sessions, mean / median return |\n|---|---|---|")
for k in (2, 3, 1, 6, 4, 5):
    n, mu, md = Z["fwd60"][k]; print(f"| {SM.NAMES[k]} | {100 * st[k] / tot:.1f} % | {100 * mu:+.1f} % / {100 * md:+.1f} % |")
for v, title in (("primary", "Primary exits (invalidations as ordered)"), ("structural", "Alternate: structural stop only (R-133)")):
    print(f"\n## {title}\n\n| cell | fired | not picked | E[R] net | vs matched | vs same trend | vs same sector | vs same setup not picked | halves (m / t / s / np) | years up of 7 | " + ("BH q | " if v == "primary" else "") + "verdict |\n|" + "---|" * (12 if v == "primary" else 11))
    for c in CELLS:
        P, N, S, H, yp, p = rows[(c, v)]
        if len(P) < 10:
            print(f"| {c} | {len(P)} | {len(N):,} |" + " |" * (8 if v == "primary" else 7) + " unmeasurable |"); continue
        e = fmt(np.mean([t[v]["r"] for t in P]), boot_mean([t[v]["r"] for t in P], [t["day"][:7] for t in P]))
        f = lambda k: "n<10" if S.get(k) is None else fmt(*S[k])
        hv = " ; ".join(f"{H[k][0]:+.2f}/{H[k][1]:+.2f}" if k in H else "—" for k in ("matched", "trend", "sector", "not_picked"))
        ok = len(P) >= 100 and all(S.get(k) is not None and np.percentile(S[k][1], 2.5) > 0 for k in ("matched", "trend", "sector", "not_picked")) and all(k in H and min(H[k]) > 0 for k in ("matched", "trend", "sector", "not_picked")) and yp >= 5 and (v != "primary" or q[c] <= 0.10)
        verdict = "unmeasurable" if len(P) < 100 else "PASS" if ok else "fail"
        print(f"| {c} | {len(P):,} | {len(N):,} | {e} | {f('matched')} | {f('trend')} | {f('sector')} | {f('not_picked')} | {hv} | {yp} | " + (f"{q[c]:.2f} | " if v == "primary" else "") + f"{verdict} |")
print("\n## Same setup, picked vs not picked, and what each critical adds (primary exits, raw net R)\n\nLoad-bearing = events failing ONLY this critical do worse than the picked ones.\n\n| cell | critical | fail only this one: n, E[R] | picked minus fail-only-this [95 %] | pass vs fail overall |\n|---|---|---|---|---|")
for c in CELLS:
    A = [t for t in T if t["cell"] == c]; P = [t for t in A if t["stream"] == "pick"]
    if not A: continue
    for k in A[0]["crit"]:
        F = [t for t in A if not t["crit"][k] and all(x for kk, x in t["crit"].items() if kk != k)]
        pa, fa = [t["r"] for t in A if t["crit"][k]], [t["r"] for t in A if not t["crit"][k]]
        ov = f"{np.mean(pa):+.2f} (n {len(pa):,}) vs {np.mean(fa):+.2f} (n {len(fa):,})" if pa and fa else "—"
        if len(F) >= 10 and len(P) >= 10:
            d = boot_diff([t["r"] for t in P], [t["day"][:7] for t in P], [t["r"] for t in F], [t["day"][:7] for t in F]); dd = fmt(np.mean([t["r"] for t in P]) - np.mean([t["r"] for t in F]), d)
        else: dd = "too few"
        print(f"| {c} | {k} | {len(F)}, {np.mean([t['r'] for t in F]):+.2f} |" .replace("nan", "—") + f" {dd} | {ov} |" if F else f"| {c} | {k} | 0 | — | {ov} |")
print("\n## Size-weighted result of the fired trades (soft confirmations; primary exits)\n\n| cell | fired | E[R] per trade | size-weighted E[R] | mean size |\n|---|---|---|---|---|")
for c in CELLS:
    P = [t for t in T if t["cell"] == c and t["stream"] == "pick"]
    if P: w = np.array([t["size"] for t in P]); r = np.array([t["r"] for t in P]); print(f"| {c} | {len(P)} | {r.mean():+.3f} | {(w * r).sum() / w.sum():+.3f} | {w.mean():.2f} |")
print("\n## State-only control (stocks in the cell's state that day, no trigger; primary exits)\n\n| cell | fired minus state-only [95 %] |\n|---|---|")
for c in CELLS:
    P = [t for t in T if t["cell"] == c and t["stream"] == "pick" and t.get("state_primary") is not None]
    if len(P) >= 10: x = [t["r"] - t["state_primary"] for t in P]; print(f"| {c} | {fmt(np.mean(x), boot_mean(x, [t['day'][:7] for t in P]))} (n {len(P)}) |")
    else: print(f"| {c} | n={len(P)} |")

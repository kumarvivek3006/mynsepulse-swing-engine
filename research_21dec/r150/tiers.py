"""r150 tiers.py sue_fix_dir out.md — SUE per size tier on the stored R-137 records (r150_prereg_23dec.md)."""
import sys, numpy as np, pandas as pd
WD, OUT = sys.argv[1], sys.argv[2]
rng = np.random.default_rng(150)
z = np.load(WD + "/out/panel.npz", allow_pickle=True); AO, AC, TO, SG = z["AO"], z["AC"], z["TO"], z["SG"]; dates = z["dates"].astype(str)
T, N = AC.shape
tov20 = pd.DataFrame(TO).rolling(20, min_periods=10).median().to_numpy()
rank = pd.DataFrame(tov20).rank(axis=1, ascending=False, method="first").to_numpy()        # 1 = most traded that day
CUT = [(1, 100, "T1 large"), (101, 250, "T2 mid"), (251, 500, "T3 small"), (501, 750, "T4 micro"), (751, 10**6, "T5 rest")]
COST = {"T1 large": 0.0043, "T2 mid": 0.0075, "T3 small": 0.0125, "T4 micro": 0.0225, "T5 rest": 0.03}
def tier(k, e):
    r = rank[e - 1, k]
    if not np.isfinite(r): return None
    return next(n for a, b, n in CUT if a <= r <= b)
def bs(x, m):
    x = np.asarray(x, float); m = np.asarray(m)
    if len(x) < 3: return None
    keys, inv = np.unique(m, return_inverse=True); num = np.bincount(inv, weights=x); den = np.bincount(inv).astype(float)
    idx = rng.integers(0, len(keys), (2000, len(keys))); mm = num[idx].sum(1) / np.maximum(den[idx].sum(1), 1e-12)
    return float(x.mean()), float(np.percentile(mm, 2.5)), float(np.percentile(mm, 97.5))
def f(s): return "—" if s is None else f"{100*s[0]:+.2f}% [{100*s[1]:+.2f}, {100*s[2]:+.2f}]"
R = pd.read_csv(WD + "/out/records_spec.csv"); C = pd.read_csv(WD + "/out/records_common.csv")
for D in (R, C): D["tier"] = [tier(k, e) for k, e in zip(D.k, D.e)]; D["mo"] = D.ent.str[:7]
L = []; P = L.append
S = R[R.dec_sue == 10]
P("# R-150 SUE per size tier (survivor-free, corrected prices, filings 2020 to Apr 2025; tiers = point-in-time traded-value rank, proxy for index membership)\n")
P("Event counts per tier (60-session records): " + ", ".join(f"{t}: {int(((S.tier == t) & (S.H == 60)).sum())}" for _, _, t in CUT) + "\n")
for H in (60, 120, 250):
    P(f"\n## {H} sessions\n\n| Tier | n | net E[R] after tier cost | excess vs matched | excess vs momentum-matched | first half excess | second half excess |\n|---|---|---|---|---|---|---|")
    for _, _, t in CUT:
        s = S[(S.H == H) & (S.tier == t)]
        net = bs(s.gross - COST[t], s.mo)
        c = s[np.isfinite(s.c_gross)]; ex = bs(c.gross - c.c_gross, c.mo)
        m = s[np.isfinite(s.m_gross)]; exm = bs(m.gross - m.m_gross, m.mo)
        h1 = c[c.ent < "2023-08-01"]; h2 = c[c.ent >= "2023-08-01"]
        P(f"| {t} | {len(s)} | {f(net)} | {f(ex)} (n={len(c)}) | {f(exm)} (n={len(m)}) | {f(bs(h1.gross - h1.c_gross, h1.mo))} | {f(bs(h2.gross - h2.c_gross, h2.mo))} |")
P("\n## Year stability, 120 sessions, excess vs matched\n\n| Tier | " + " | ".join(str(y) for y in range(2020, 2026)) + " |\n|---|" + "---|" * 6)
for _, _, t in CUT:
    c = S[(S.H == 120) & (S.tier == t) & np.isfinite(S.c_gross)]
    P(f"| {t} | " + " | ".join((f"{100*(g.gross - g.c_gross).mean():+.1f}% ({len(g)})" if len(g) else "—") for y in range(2020, 2026) for g in [c[c.ent.str[:4] == str(y)]]) + " |")
P("\n## Reaction proxy head-to-head at common entry (excess vs matched)\n\n| Tier | H | SUE D10 | reaction D10 | SUE D10 among reaction D4-D7 |\n|---|---|---|---|---|")
for _, _, t in CUT:
    for H in (60, 120):
        c = C[(C.H == H) & (C.tier == t) & np.isfinite(C.c_gross)]
        a = c[c.dec_sue == 10]; b = c[c.dec_ar == 10]; n = c[(c.dec_sue == 10) & c.dec_ar.between(4, 7)]
        P(f"| {t} | {H} | {f(bs(a.gross - a.c_gross, a.mo))} (n={len(a)}) | {f(bs(b.gross - b.c_gross, b.mo))} (n={len(b)}) | {f(bs(n.gross - n.c_gross, n.mo))} (n={len(n)}) |")
# stop variant: close below -8% -> next open, paired vs no stop
P("\n## Close-below -8% stop, paired vs no stop (D10 events, gross)\n\n| Tier | H | no stop | -8% stop | stop minus no stop | stopped share |\n|---|---|---|---|---|---|")
for _, _, t in CUT:
    for H in (60, 120):
        s = S[(S.H == H) & (S.tier == t)]
        a, b, hit = [], [], []
        for k, e, g in zip(s.k, s.e, s.gross):
            o0 = AO[e, k]; seg = SG[e, k]; x = None
            for j in range(e, min(e + H, T - 1)):
                if SG[j, k] != seg or not np.isfinite(AC[j, k]): break
                if AC[j, k] <= 0.92 * o0:
                    if np.isfinite(AO[j + 1, k]) and SG[j + 1, k] == seg: x = AO[j + 1, k] / o0 - 1
                    else: x = AC[j, k] / o0 - 1
                    break
            a.append(g); b.append(g if x is None else x); hit.append(x is not None)
        if not a: continue
        mo = s.mo.to_numpy()
        P(f"| {t} | {H} | {f(bs(a, mo))} | {f(bs(b, mo))} | {f(bs(np.array(b) - np.array(a), mo))} | {100*np.mean(hit):.0f}% |")
open(OUT, "w").write("\n".join(L)); print("\n".join(L))

"""Day 2 of the owner's 17 Dec 19:25 plan: (7) top conviction vs matched random, (8) regime gating replay. Research only, reads the replay pickles."""
import sys, pickle
import numpy as np
from collections import defaultdict
import analyze_v3c as A

PK = ["g0_p0.pkl", "g0_p1.pkl", "g2_p0.pkl", "g2_p1.pkl"]
recs = A.load(PK)
out = []
P = out.append

# ---- v2 thirds by plain score within (day, horizon)
grp = defaultdict(list)
for i, r in enumerate(recs):
    grp[(r["day"], r["horizon"])].append(i)
v2third = {}
for k, idx in grp.items():
    idx = sorted(idx, key=lambda i: -(recs[i].get("score") or 0))
    n = len(idx)
    for rank, i in enumerate(idx):
        v2third[i] = 1 if rank < n / 3 else (2 if rank < 2 * n / 3 else 3)
scores = np.array([r.get("score") or 0 for r in recs])
q90 = float(np.percentile(scores, 90)); q80 = float(np.percentile(scores, 80))


def spread_rows(geom, cohort):
    """unique filled trades of a geometry with their matched-control mean; cohort(i, r) -> bool"""
    seen, rows = set(), []
    for i, r in enumerate(recs):
        t = r["var"]["v3"] if geom == "v3" else r["base"]
        ctr = r.get("ctrl") if geom == "v3" else r.get("ctrl2")
        if t is None or not t[2] or not ctr or not cohort(i, r):
            continue
        k = (r["symbol"], t[5])
        if k in seen:
            continue
        cs = [p[0] for _s, p in ctr if p and p[2]]
        if not cs:
            continue
        seen.add(k)
        rows.append((r["day"], float(t[0]), float(np.mean(cs)), len(cs)))
    return rows


def line(rows):
    if not rows:
        return "| n=0 |"
    bl = [A.month(d) for d, *_ in rows]
    tr = A.bs([x[1] for x in rows], bl); co = A.bs([x[2] for x in rows], bl); df = A.bs([x[1] - x[2] for x in rows], bl)
    return f"{A.fmt(tr)} | {co['mean']:+.3f} | **{A.fmt(df)}**"


def halves(rows):
    s = [x for x in rows if A.half(x[0]) == "sel"]; c = [x for x in rows if A.half(x[0]) == "conf"]
    f = lambda z: "n=0" if not z else A.fmt(A.bs([x[1] - x[2] for x in z], [A.month(x[0]) for x in z]))
    return f(s), f(c)


P("# Day 2: (7) top conviction vs matched random, (8) regime gating replay\n")
P(f"Replay: 584 report days (two grids), {len(recs)} surfaced rows, 2019-12-27 .. 2026-12-14. Matched controls: same date, industry, ATR quintile, turnover quintile, 2 each, same stop distance in ATR, same T1/T2 in R, same exit policy and costs, next-open entry. Month-block bootstrap CIs, n<100 inconclusive. Score decile cut: top 10% = score >= {q90:.1f}, top 20% >= {q80:.1f} (pooled over all surfaced rows).\n")
P("## 7. Top conviction vs matched random (the spread = trade R minus the mean of its own controls)\n")
for geom, label in (("v3", "v3 plan (v3 stops, v3 conviction thirds incl. Layer 6 v3)"), ("v2", "v2 live plan (live stops, plain score thirds within day and horizon)")):
    P(f"### {label}\n")
    P("| cohort | trades: E[R], CI, n | controls E[R] | **spread vs random, CI** | selection half | confirmation half |")
    P("|---|---|---|---|---|---|")
    cohorts = [("all rows", lambda i, r: True)]
    if geom == "v3":
        cohorts += [("top third", lambda i, r: (r["v3"].get("alloc") or {}).get("third") == 1), ("middle third", lambda i, r: (r["v3"].get("alloc") or {}).get("third") == 2), ("bottom third", lambda i, r: (r["v3"].get("alloc") or {}).get("third") == 3)]
    else:
        cohorts += [("top third", lambda i, r: v2third[i] == 1), ("middle third", lambda i, r: v2third[i] == 2), ("bottom third", lambda i, r: v2third[i] == 3)]
    cohorts += [("top 20% by score", lambda i, r: (r.get("score") or 0) >= q80), ("top decile by score", lambda i, r: (r.get("score") or 0) >= q90), ("tier A", lambda i, r: r.get("tier") == "A")]
    store = {}
    for nm, f in cohorts:
        rows = spread_rows(geom, f); store[nm] = rows
        s, c = halves(rows)
        P(f"| {nm} | {line(rows)} | {s} | {c} |")
    P("")
    P(f"Top third per year ({geom}):\n")
    P("| year | n | spread vs random, CI |"); P("|---|---|---|")
    rows = store["top third"]
    for y in range(2020, 2027):
        z = [x for x in rows if x[0][:4] == str(y)]
        P(f"| {y} | {len(z)} | " + ("n=0" if not z else A.fmt(A.bs([x[1] - x[2] for x in z], [A.month(x[0]) for x in z]))) + " |")
    P("")
    t, b = store["top third"], store["bottom third"]
    P(f"Top-third spread minus bottom-third spread ({geom}): " + (f"{np.mean([x[1]-x[2] for x in t]) - np.mean([x[1]-x[2] for x in b]):+.3f} (top n={len(t)}, bottom n={len(b)})\n" if t and b else "n/a\n"))
    ts = A.bs([x[1] - x[2] for x in t], [A.month(x[0]) for x in t]) if t else None
    td = A.bs([x[1] - x[2] for x in store["top decile by score"]], [A.month(x[0]) for x in store["top decile by score"]]) if store["top decile by score"] else None
    P(f"**Verdict input ({geom}): top-third spread {A.fmt(ts) if ts else 'n/a'}; top-decile spread {A.fmt(td) if td else 'n/a'}.**\n")

# ---- 8 regime gating
P("## 8. Regime gating replay: no new trades when the regime is risk-off\n")


def rg(r):
    return ((r["v3"].get("regime") or {}).get("state")) or "unknown"


def size_noreg(r):
    v = r["v3"]; a = (v.get("alloc") or {}).get("r") or 0.0
    m = (v.get("stage_rule") or {}).get("mult"); m = 1.0 if m is None else m
    f = (v.get("cap") or {}).get("sizedown_factor"); f = 1.0 if f is None else f
    s = a * m * f
    return 0.0 if (a * m) == 0 else max(0.25, s)


variants = [
    ("v2 live, ungated", "base", lambda r: r.get("live_size_r") or 1.0),
    ("v2 live, risk-off gated", "base", lambda r: 0.0 if rg(r) == "risk_off" else (r.get("live_size_r") or 1.0)),
    ("v3 plan + v3 sizing, NO regime rule", "v3", size_noreg),
    ("v3 plan + v3 sizing, hard risk-off gate only", "v3", lambda r: 0.0 if rg(r) == "risk_off" else size_noreg(r)),
    ("v3 whole (risk-off 0, neutral breakout 0, neutral pullback 0.75, neutral reclaim 0.5)", "v3", lambda r: r["v3"].get("v3_size_r") or 0.0),
]


def getter(kind):
    return (lambda r: r["base"]) if kind == "base" else (lambda r: r["var"]["v3"])


books = {}
P("| variant | trades (size>0) | E[R] per trade, CI | size-weighted E[R], CI | sum sized R | max DD (sized R) | win | payoff |")
P("|---|---|---|---|---|---|---|---|")
for nm, kind, sf in variants:
    bk = A.Book.build(recs, getter(kind), sf, keep=lambda r, sf=sf: sf(r) > 0)
    books[nm] = bk
    st = bk.stats(w=True)
    P(f"| {nm} | {st['n']} | {A.fmt(st['E'])} | {A.fmt(st['Ew'])} | {st['sum_sized_R']:+.1f} | {st['dd_R']:.1f} | {st['win']:.0%} | {st['payoff']:.2f} |")
P("")
P("### Years 2022 and 2026 specifically (E[R] per trade, CI; sum of sized R in brackets)\n")
P("| variant | " + " | ".join(str(y) for y in range(2020, 2027)) + " |")
P("|---|" + "---|" * 7)
for nm, bk in books.items():
    cells = []
    for y in range(2020, 2027):
        z = [x for x in bk.rows if x["year"] == str(y)]
        if not z:
            cells.append("n=0"); continue
        s = A.bs([x["R"] for x in z], [A.month(x["day"]) for x in z])
        cells.append(f"{s['mean']:+.3f}" + ("" if s["lo"] is None else f" [{s['lo']:+.2f},{s['hi']:+.2f}]") + f" n={len(z)} (Σ{sum(x['R']*x['size'] for x in z):+.1f})")
    P(f"| {nm} | " + " | ".join(cells) + " |")
P("")
P("### Per regime, v2 live ungated and v3 without the regime rule (so the regime cells are not pre-filtered)\n")
for nm in ("v2 live, ungated", "v3 plan + v3 sizing, NO regime rule"):
    bk = books[nm]
    P(f"**{nm}**\n")
    P("| regime | trades | E[R] per trade, CI | sum sized R (contribution) | share of total | max DD (sized R) | win |")
    P("|---|---|---|---|---|---|---|")
    tot = sum(x["R"] * x["size"] for x in bk.rows)
    for g in ("risk_on", "neutral", "risk_off", "unknown"):
        z = [x for x in bk.rows if (x["regime"] or "unknown") == g]
        if not z:
            continue
        sub = A.Book(z); st = sub.stats()
        c = sum(x["R"] * x["size"] for x in z)
        P(f"| {g} | {len(z)} | {A.fmt(st['E'])} | {c:+.1f} | {c / tot:+.0%} | {st['dd_R']:.1f} | {st['win']:.0%} |")
    P("")
P("### Per year x regime (v2 live, E[R] and n)\n")
P("| year | risk_on | neutral | risk_off |"); P("|---|---|---|---|")
bk = books["v2 live, ungated"]
for y in range(2020, 2027):
    cells = []
    for g in ("risk_on", "neutral", "risk_off"):
        z = [x for x in bk.rows if x["year"] == str(y) and x["regime"] == g]
        cells.append("n=0" if not z else f"{np.mean([x['R'] for x in z]):+.3f} n={len(z)}")
    P(f"| {y} | " + " | ".join(cells) + " |")
P("")
P("### Regime share of trades by year (v2 live): how much of 2022 and 2026 was risk-off at all\n")
P("| year | trades | risk-off trades | neutral trades |"); P("|---|---|---|---|")
for y in range(2020, 2027):
    z = [x for x in bk.rows if x["year"] == str(y)]
    P(f"| {y} | {len(z)} | {sum(1 for x in z if x['regime']=='risk_off')} | {sum(1 for x in z if x['regime']=='neutral')} |")
open("day2_results.md", "w").write("\n".join(out))
if __name__ == "__main__": print("\n".join(out))

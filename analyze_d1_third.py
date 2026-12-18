"""
analyze_d1_third.py — analysis of the bottom-third replay with D1 on (owner's order 18 Dec 2026 11:20 IST, flag 1). Research only. Reads the pickles of surge_d1_third_replay.py and prints markdown.

Spread = trade R minus the mean of its own matched placebo controls (same date, industry, ATR and turnover quintile, the v2 stop distance and targets, next-open entry, same exit policy and costs): exactly the v2 spread of the 17 Dec validation. Month-block bootstrap CIs; n < 100 is inconclusive.
Cohorts:
  A  natural rows only (no D1 conversion), thirds by plain score within (day, horizon) among natural rows: the replication of the validation (-0.114R bottom third expected).
  B  COMBINED rows (READY + WATCHLIST incl. converted: what the live exclusion ranks), thirds by plain score within (day, horizon) over all of them. The bottom third of B is split into its natural and its converted members, and the converted members by conversion type.
  C  converted rows only, thirds within the converted rows.
Per horizon, and the two halves of the original design (selection to 2023-06-30, confirmation from 2023-08-01).
"""
import sys
import pickle
from collections import defaultdict

import numpy as np

sys.path.insert(0, "/home/claude/sq/v3c")
import analyze_v3c as A                                                              # noqa: E402


def load(paths):
    recs = []
    for p in paths:
        recs += [r for r in pickle.load(open(p, "rb")) if "error" not in r]
    recs.sort(key=lambda r: (r["day"], r["horizon"], r["symbol"]))
    return recs


def thirds(recs, member):
    """third (1 top, 2 middle, 3 bottom) by plain score within (day, horizon), among the rows for which member(r) is true; the same cut as the original (rank < n/3, rank < 2n/3)."""
    grp = defaultdict(list)
    for i, r in enumerate(recs):
        if member(r):
            grp[(r["day"], r["horizon"])].append(i)
    out = {}
    for _k, idx in grp.items():
        idx = sorted(idx, key=lambda i: -(recs[i].get("score") or 0))
        n = len(idx)
        for rank, i in enumerate(idx):
            out[i] = 1 if rank < n / 3 else (2 if rank < 2 * n / 3 else 3)
    return out


def spread_rows(recs, cohort):
    seen, rows = set(), []
    for i, r in enumerate(recs):
        t, ctr = r["base"], r.get("ctrl2")
        if t is None or not t[2] or not ctr or not cohort(i, r):
            continue
        k = (r["symbol"], t[5], r["horizon"])
        if k in seen:
            continue
        cs = [p[0] for _s, p in ctr if p and p[2]]
        if not cs:
            continue
        seen.add(k)
        rows.append((r["day"], float(t[0]), float(np.mean(cs)), len(cs)))
    return rows


def cell(rows):
    if not rows:
        return "n=0"
    bl = [A.month(d) for d, *_ in rows]
    return A.fmt(A.bs([x[1] - x[2] for x in rows], bl))


def halves(rows):
    f = lambda z: "n=0" if not z else cell(z)
    return f([x for x in rows if A.half(x[0]) == "sel"]), f([x for x in rows if A.half(x[0]) == "conf"])


def conv_type(r):
    c = r.get("d1_converted") or []
    return "+".join(sorted(c)) if c else ("exhaustion_warning" if r.get("exh_warn") else "natural")


def main(paths):
    recs = load(paths)
    horizons = sorted({r["horizon"] for r in recs})
    nat = lambda r: not r.get("d1_converted")
    out = []
    P = out.append
    n_conv = sum(1 for r in recs if not nat(r))
    P(f"# Bottom-third replay with D1 ON\n\n{len(recs)} surfaced rows over {len({r['day'] for r in recs})} report days ({recs[0]['day']} .. {recs[-1]['day']}); natural rows {len(recs) - n_conv}, D1-converted rows {n_conv}. Horizons present: {', '.join(horizons)}.\n")
    tA, tB, tC = thirds(recs, nat), thirds(recs, lambda r: True), thirds(recs, lambda r: not nat(r))
    P("## Counts per horizon (rows surfaced, and rows that filled with matched controls)\n\n| horizon | natural | converted | natural filled | converted filled |\n|---|---|---|---|---|")
    for hn in horizons + ["all"]:
        sel = lambda i, r, hn=hn: hn == "all" or r["horizon"] == hn
        P(f"| {hn} | {sum(1 for i, r in enumerate(recs) if sel(i, r) and nat(r))} | {sum(1 for i, r in enumerate(recs) if sel(i, r) and not nat(r))} | {len(spread_rows(recs, lambda i, r: sel(i, r) and nat(r)))} | {len(spread_rows(recs, lambda i, r: sel(i, r) and not nat(r)))} |")
    P("")
    for title, tmap, memb in (("A. NATURAL rows, thirds among natural rows (the replication of the validation)", tA, nat), ("B. COMBINED rows, thirds over all READY + WATCHLIST rows (what the live exclusion ranks)", tB, lambda r: True),
                              ("C. CONVERTED rows only, thirds among the converted rows", tC, lambda r: not nat(r))):
        P(f"## {title}\n\n| horizon | third | spread vs random, CI, n | selection half | confirmation half |\n|---|---|---|---|---|")
        for hn in horizons + ["all"]:
            for th, lab in ((1, "top"), (2, "middle"), (3, "bottom")):
                rows = spread_rows(recs, lambda i, r, hn=hn, th=th, tmap=tmap, memb=memb: memb(r) and tmap.get(i) == th and (hn == "all" or r["horizon"] == hn))
                s, c = halves(rows)
                P(f"| {hn} | {lab} | {cell(rows)} | {s} | {c} |")
        P("")
    P("## B, bottom third of the combined ranking, split by member (the live exclusion acts on ALL of these)\n\n| horizon | members | spread vs random, CI, n | selection half | confirmation half |\n|---|---|---|---|---|")
    for hn in horizons + ["all"]:
        for lab, f in (("natural", nat), ("converted", lambda r: not nat(r)), ("all (combined)", lambda r: True)):
            rows = spread_rows(recs, lambda i, r, hn=hn, f=f: tB.get(i) == 3 and f(r) and (hn == "all" or r["horizon"] == hn))
            s, c = halves(rows)
            P(f"| {hn} | {lab} | {cell(rows)} | {s} | {c} |")
    P("\n## B, bottom third, converted members by conversion type (all horizons)\n\n| type | spread vs random, CI, n | selection half | confirmation half |\n|---|---|---|---|")
    types = sorted({conv_type(r) for r in recs if not nat(r)})
    for ty in types:
        rows = spread_rows(recs, lambda i, r, ty=ty: tB.get(i) == 3 and conv_type(r) == ty)
        s, c = halves(rows)
        P(f"| {ty} | {cell(rows)} | {s} | {c} |")
    P("\n## All converted rows regardless of third, by conversion type (all horizons)\n\n| type | spread vs random, CI, n |\n|---|---|")
    for ty in types:
        P(f"| {ty} | {cell(spread_rows(recs, lambda i, r, ty=ty: conv_type(r) == ty))} |")
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1:])

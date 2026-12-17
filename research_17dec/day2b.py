"""Day 2 supplement (declared before the run): the engine's own regime label hardly ever says risk-off and the losses of 2022 / 2026 sit in 'risk_on', so the label was not a fair test of 'regime gating'. One independent, standard gate, no tuning:
 G1: the equal-weight index of the 533-symbol universe closes above its own 200-day average on the report day;
 G2: breadth: at least 50% of the universe closes above its own 200-day average on the report day.
Report day = the day the row is surfaced; the trade enters later. Same books and sizes as day2.py."""
import numpy as np, pandas as pd
import analyze_v3c as A
import day2 as D  # reruns day2 (prints); we only need books and recs
recs, books = D.recs, D.books
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_close"])
w = px.pivot(index="trade_date", columns="symbol", values="adj_close").sort_index()
w.index = w.index.astype(str)
ret = w.pct_change(fill_method=None)
ew = (1 + ret.mean(axis=1).fillna(0)).cumprod()
ma = ew.rolling(200).mean()
g1 = (ew > ma) & ma.notna()
above = (w > w.rolling(200).mean())
valid = w.rolling(200).mean().notna()
breadth = above.sum(axis=1) / valid.sum(axis=1).replace(0, np.nan)
g2 = (breadth >= 0.5)
gate1 = g1.to_dict(); gate2 = g2.fillna(False).to_dict()
cover = {y: (np.mean([gate1[d] for d in gate1 if d[:4] == str(y)]), np.mean([bool(gate2[d]) for d in gate2 if d[:4] == str(y)])) for y in range(2020, 2027)}
out = []
P = out.append
P("# Day 2 supplement: an independent market gate (declared before the run)\n")
P("G1 = equal-weight universe index above its 200-day average; G2 = at least 50% of the universe above its own 200-day average. Share of calendar days the gate is ON, by year:\n")
P("| year | G1 on | G2 on |"); P("|---|---|---|")
for y, (a, b) in cover.items():
    P(f"| {y} | {a:.0%} | {b:.0%} |")
P("")
def stats(rows):
    if not rows: return None
    R = np.array([x["R"] for x in rows]); S = np.array([x["size"] for x in rows])
    o = np.argsort([x["day"] + "{:08d}".format(x["eidx"]) for x in rows], kind="stable")
    eq = np.cumsum((R * S)[o]); dd = float(np.max(np.maximum.accumulate(eq) - eq))
    return A.bs(R, [A.month(x["day"]) for x in rows]), float((R * S).sum()), dd
P("| book | gate | trades | E[R] per trade, CI | sum sized R | max DD (sized R) | 2022 E[R] (n, Σ) | 2026 E[R] (n, Σ) |")
P("|---|---|---|---|---|---|---|---|")
for nm in ("v2 live, ungated", "v3 whole (risk-off 0, neutral breakout 0, neutral pullback 0.75, neutral reclaim 0.5)"):
    bk = books[nm]
    for gname, gate in (("none", None), ("G1 index > 200d", gate1), ("G2 breadth >= 50%", gate2)):
        rows = [x for x in bk.rows if gate is None or gate.get(x["day"], False)]
        s, tot, dd = stats(rows)
        def yr(y):
            z = [x for x in rows if x["year"] == str(y)]
            return "n=0" if not z else f"{np.mean([x['R'] for x in z]):+.3f} (n={len(z)}, Σ{sum(x['R']*x['size'] for x in z):+.1f})"
        P(f"| {nm[:30]} | {gname} | {len(rows)} | {A.fmt(s)} | {tot:+.1f} | {dd:.1f} | {yr(2022)} | {yr(2026)} |")
P("")
P("Per year E[R] per trade (n) under the gates, v2 live:\n")
P("| gate | " + " | ".join(str(y) for y in range(2020, 2027)) + " |"); P("|---|" + "---|" * 7)
bk = books["v2 live, ungated"]
for gname, gate in (("none", None), ("G1", gate1), ("G2", gate2)):
    cells = []
    for y in range(2020, 2027):
        z = [x for x in bk.rows if x["year"] == str(y) and (gate is None or gate.get(x["day"], False))]
        cells.append("n=0" if not z else f"{np.mean([x['R'] for x in z]):+.3f} ({len(z)})")
    P(f"| {gname} | " + " | ".join(cells) + " |")
P("")
P("Trades kept vs dropped by G1 (v2 live): E[R] of the trades the gate drops, with CI:\n")
for gname, gate in (("G1", gate1), ("G2", gate2)):
    z = [x for x in bk.rows if not gate.get(x["day"], False)]
    k = [x for x in bk.rows if gate.get(x["day"], False)]
    P(f"- {gname}: dropped {A.fmt(A.bs([x['R'] for x in z], [A.month(x['day']) for x in z]))}; kept {A.fmt(A.bs([x['R'] for x in k], [A.month(x['day']) for x in k]))}")
open("day2b_results.md", "w").write("\n".join(out)); print("\n".join(out))

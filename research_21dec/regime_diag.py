"""R-115 item 4, regime-label diagnosis (research only). Rebuilds the live regime frame (e2_regime.regime_frame) from the CSV export and asks why risk_off (score < 25) is so rare.
Run: python3 -I diag.py <out.md>"""
import sys
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import numpy as np, pandas as pd
import e2_regime as RG, e2_sector as SE
out = []; P = out.append
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_close"])
sy = pd.read_csv("/home/claude/csv_clean/q1_symbols.csv")
W = px.pivot(index="trade_date", columns="symbol", values="adj_close").sort_index(); W.index = pd.to_datetime(W.index)
ix = W["NIFTY500"]; vix = W["INDIAVIX"]
close = W.drop(columns=[c for c in ("NIFTY50", "NIFTY500", "INDIAVIX") if c in W.columns])
ind = dict(zip(sy.symbol, sy.industry)); sec = dict(zip(sy.symbol, sy.sector))
sector_of = {s: SE.sector_of(ind.get(s), sec.get(s)) for s in close.columns}
comp = SE.composites(close, sector_of)
rg = RG.regime_frame(ix, vix, close, comp)
rg = rg[rg.warm]
P("# Regime label diagnosis (R-115 item 4; research only, no live change)\n")
P(f"Frame rebuilt with the live `e2_regime.regime_frame` from the CSV export: {len(rg)} warm sessions {rg.index[0].date()} .. {rg.index[-1].date()}, {close.shape[1]} symbols. Bands: risk_off < 25, neutral 25-60, risk_on >= 60. Weights: index 30, breadth 25, VIX 15, sector 15, A/D 15.\n")
st = rg.state.value_counts(normalize=True) * 100
P("## 1. How often each state occurs (share of sessions)\n"); P("| state | % of sessions |"); P("|---|---|")
for k in ("risk_off", "neutral", "risk_on"): P(f"| {k} | {st.get(k, 0):.1f}% |")
P("\nPer year (% of sessions in risk_off / neutral / risk_on; Nifty 500 return for the year):\n"); P("| year | risk_off | neutral | risk_on | min score | Nifty 500 |"); P("|---|---|---|---|---|---|")
for y, g in rg.groupby(rg.index.year):
    s = g.state.value_counts(normalize=True) * 100
    r = ix[ix.index.year == y]; ret = (r.iloc[-1] / r.iloc[0] - 1) * 100
    P(f"| {y} | {s.get('risk_off', 0):.0f}% | {s.get('neutral', 0):.0f}% | {s.get('risk_on', 0):.0f}% | {g.score.min():.0f} | {ret:+.0f}% |")
P("")
# objective stress markers
dd = ix / ix.cummax() - 1
ma200 = ix.rolling(200).mean()
mk = pd.DataFrame({"dd": dd, "below200": ix < ma200}).reindex(rg.index)
stress = (mk.dd <= -0.10)
P("## 2. Does the label see the stress periods?\n")
P(f"Sessions with the Nifty 500 at least 10% below its running peak: {int(stress.sum())} ({stress.mean() * 100:.0f}% of sessions). Label on those sessions: " + ", ".join(f"{k} {v:.0f}%" for k, v in (rg.state[stress].value_counts(normalize=True) * 100).items()) + ".")
b2 = mk.below200
P(f"Sessions with the index below its 200-day average: {int(b2.sum())} ({b2.mean() * 100:.0f}%). Label there: " + ", ".join(f"{k} {v:.0f}%" for k, v in (rg.state[b2].value_counts(normalize=True) * 100).items()) + ".\n")
P("Mean component value (0-100) by state of the market:\n"); P("| sessions | index | breadth | vix | sector | a/d | score |"); P("|---|---|---|---|---|---|---|")
for nm, m in (("all", pd.Series(True, index=rg.index)), ("index >= 10% below peak", stress), ("index below 200-day average", b2), ("label = risk_off", rg.state == "risk_off")):
    if m.sum(): P(f"| {nm} (n={int(m.sum())}) | " + " | ".join(f"{rg.loc[m, c].mean():.0f}" for c in ("index", "breadth", "vix", "sector", "ad", "score")) + " |")
P("")
P("## 3. Which component keeps the score above 25 in a drawdown\n")
P("In the stress sessions (index >= 10% below peak) the weighted points each component contributes (weight x mean/100), versus the 25 points a risk_off score needs to stay under:\n"); P("| component | weight | mean value | points |"); P("|---|---|---|---|")
tot = 0
for c, w in RG.W.items():
    v = rg.loc[stress, c].mean(); tot += w * v / 100 if True else 0
    P(f"| {c} | {w:.0f} | {v:.0f} | {w * v / 100:.1f} |")
P(f"| total (mean score) | 100 | | {rg.loc[stress, 'score'].mean():.1f} |\n")
P("## 4. Threshold sensitivity (share of sessions at or below a cut, and of the stress sessions caught)\n"); P("| cut | all sessions | stress sessions | below-200-day sessions |"); P("|---|---|---|---|")
for cut in (25, 30, 35, 40, 45, 50):
    P(f"| score < {cut} | {(rg.score < cut).mean() * 100:.1f}% | {(rg.score[stress] < cut).mean() * 100:.0f}% | {(rg.score[b2] < cut).mean() * 100:.0f}% |")
P("")
P("## 5. Percentile view\n"); q = rg.score.quantile([.01, .05, .1, .25, .5, .75, .9]); P("score percentiles: " + ", ".join(f"p{int(k * 100)} {v:.0f}" for k, v in q.items()) + ".")
open(sys.argv[1], "w").write("\n".join(out)); print("\n".join(out))

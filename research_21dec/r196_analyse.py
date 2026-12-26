"""R-196 analysis: per setup x timeframe, from the R196|T| log rows saved locally (one JSON per line or RailQL dump).
Net R = gross R - cost_frac x (fill / R). Costs: 0.5 % (delivery round trip, the daily harness) and 0.1 % (intraday round trip).
Usage: python3 -I r196_analyse.py <file with R196|T| lines> [<more files>]"""
import sys, json, re
import numpy as np, pandas as pd

rows = []
for path in sys.argv[1:]:
    for line in open(path, encoding="utf-8", errors="replace"):
        i = line.find("R196|T|")
        if i < 0:
            continue
        txt = line[i + 7:].strip()
        j = txt.rfind("]]")
        if j < 0:
            continue
        try:
            rows += json.loads(txt[: j + 2])
        except Exception:
            continue
d = pd.DataFrame(rows, columns=["setup", "tf", "symbol", "bar", "gross", "fill_r", "risk_pct", "held", "exit"]).drop_duplicates()
d["year"] = d.bar.str[:4].astype(int)
for c, f in (("net05", 0.005), ("net01", 0.001)):
    d[c] = d.gross - f * d.fill_r
rng = np.random.default_rng(7)


def ci(x):
    if len(x) < 5:
        return (np.nan, np.nan)
    b = rng.choice(x, (2000, len(x))).mean(1)
    return tuple(np.round(np.percentile(b, [2.5, 97.5]), 3))


out = []
for (s, tf), g in sorted(d.groupby(["setup", "tf"])):
    ex = g[g.year != 2023]; rec = g[g.year >= 2024]
    out.append(dict(setup=s, tf=tf, n=len(g), gross=round(g.gross.mean(), 3), net05=round(g.net05.mean(), 3), net01=round(g.net01.mean(), 3),
                    ci01=ci(g.net01.values), ex23_net01=round(ex.net01.mean(), 3), ex23_tot01=round(ex.net01.sum(), 1),
                    r2426_n=len(rec), r2426_net01=round(rec.net01.mean(), 3), r2426_tot01=round(rec.net01.sum(), 1),
                    win=round((g.gross > 0).mean(), 2), held=round(g.held.mean(), 1), risk_pct=round(g.risk_pct.median(), 2),
                    cost_r01=round((0.001 * g.fill_r).mean(), 3), cost_r05=round((0.005 * g.fill_r).mean(), 3)))
t = pd.DataFrame(out)
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
print(f"trades {len(d)}  symbols {d.symbol.nunique()}  years {sorted(d.year.unique())}")
print(t.to_string(index=False))
print("\nexits by timeframe:"); print(pd.crosstab([d.tf], d.exit, normalize="index").round(2).to_string())
print("\nper year net01 (mean R, n):")
print(d.groupby(["tf", "setup", "year"]).net01.agg(["mean", "count"]).round(3).unstack("year").to_string())
t.to_csv(sys.argv[1] + ".table.csv", index=False)

# Realistic cost: a trade that exits in the session it filled pays the intraday round trip (0.1 %); one held overnight pays delivery (0.3 %: STT 0.1 % each side + charges and slippage).
start_slot = pd.to_datetime(d.bar).dt.hour.map({9: 0, 10: 1, 11: 2, 12: 3, 13: 4, 14: 5, 15: 6})
bars_left = np.where(d.tf == "1h", 6 - start_slot, np.where(start_slot == 0, 1, 0))
d["same_day"] = d.held <= bars_left
d["net_real"] = d.gross - np.where(d.same_day, 0.001, 0.003) * d.fill_r
print("\nsame-session share by timeframe:", d.groupby("tf").same_day.mean().round(2).to_dict())
r = d.groupby(["setup", "tf"]).apply(lambda g: pd.Series(dict(n=len(g), net_real=round(g.net_real.mean(), 3), ci=ci(g.net_real.values),
        ex23=round(g[g.year != 2023].net_real.mean(), 3), r2426=round(g[g.year >= 2024].net_real.mean(), 3), tot2426=round(g[g.year >= 2024].net_real.sum(), 1))), include_groups=False)
print(r.to_string())

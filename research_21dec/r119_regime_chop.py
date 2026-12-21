"""r119_regime_chop.py — R-119 item 7 (research only): does a choppiness term make the regime label gate better? Rebuilds the live regime frame (e2_regime) and the chop term (surge_regime_chop) from the CSV export and
cuts the replay's filled trades (spread vs matched random, same-day same-industry controls) by the regime state on the signal day, with and without chop, per half. Run: python3 -I r119_regime_chop.py OUT.md replay.pkl...
The gating test is "skip trades on days the label calls X": it reports kept vs skipped E[R] and spread, so the owner sees whether the label separates good days from bad ones. No live change."""
import sys
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import numpy as np, pandas as pd
import r117_common as C
import e2_regime as RG, e2_sector as SE
import surge_regime_chop as RC

out = []; P = out.append
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_close"])
sy = pd.read_csv("/home/claude/csv_clean/q1_symbols.csv")
Wd = px.pivot(index="trade_date", columns="symbol", values="adj_close").sort_index(); Wd.index = pd.to_datetime(Wd.index)
close = Wd.drop(columns=[c for c in ("NIFTY50", "NIFTY500", "INDIAVIX") if c in Wd.columns])
ind = dict(zip(sy.symbol, sy.industry)); sec = dict(zip(sy.symbol, sy.sector))
comp = SE.composites(close, {s: SE.sector_of(ind.get(s), sec.get(s)) for s in close.columns})
rg = RG.regime_frame(Wd["NIFTY500"], Wd["INDIAVIX"], close, comp)
ch = RC.chop_frame(Wd["NIFTY500"].reindex(rg.index))
rg = rg.join(ch)
rg.index = rg.index.strftime("%Y-%m-%d")
recs = C.load(sys.argv[2:])
rows = C.trade_rows(recs)
for x in rows:
    d = rg.loc[x["day"]] if x["day"] in rg.index else None
    x["raw"] = None if d is None else float(d["score"]); x["chop"] = None if d is None else float(d["chop"])
rows = [x for x in rows if x["raw"] is not None and x["raw"] == x["raw"]]
P("# R-119 item 7: regime choppiness term, retest on the 8-year replay (research only)\n")
P(f"{len(rows)} filled trades with matched controls ({rows[0]['day']}..{rows[-1]['day']}), regime frame rebuilt with the live `e2_regime.regime_frame`; chop = `surge_regime_chop.chop_frame` (efficiency ratio over 20 sessions and 50-day-average crosses over 40; low = choppy).\n")


def line(lab, z):
    if not z:
        return f"| {lab} | n=0 | | | |"
    return f"| {lab} | {len(z)} | {np.mean([x['R'] for x in z]):+.3f} | {C.cell(z)} | " + " / ".join(C.cell([x for x in z if C.half(x['day']) == h]) for h in ("sel", "conf")) + " |"


hdr = "| cut | n | E[R] | spread vs matched random (mean, CI, n) | selection / confirmation spread |\n|---|---|---|---|---|"
P("## 1. Live label (no chop)\n"); P(hdr)
for lab, f in (("risk_off (<25)", lambda x: x["raw"] < 25), ("neutral (25-60)", lambda x: 25 <= x["raw"] < 60), ("risk_on (>=60)", lambda x: x["raw"] >= 60)):
    P(line(lab, [x for x in rows if f(x)]))
P("\n## 2. Chop term alone (low = choppy)\n"); P(hdr)
valid = [x for x in rows if x["chop"] == x["chop"]]
for lab, f in (("chop < 30 (choppy)", lambda x: x["chop"] < 30), ("chop 30-60", lambda x: 30 <= x["chop"] < 60), ("chop >= 60 (directional)", lambda x: x["chop"] >= 60)):
    P(line(lab, [x for x in valid if f(x)]))
P("\n## 3. Label with the chop term (weights 10 / 15 / 25), state counts and E[R] by state\n"); P(hdr)
for w in (10, 15, 25):
    for lab, f in (("risk_off", lambda s: s < 25), ("neutral", lambda s: 25 <= s < 60), ("risk_on", lambda s: s >= 60)):
        z = [x for x in valid if f(RC.with_chop(x["raw"], x["chop"], w))]
        P(line(f"W={w}: {lab}", z))
P("\n## 4. Gating test: skip trades on days a label calls risk-off or choppy (kept vs skipped)\n"); P(hdr)
for lab, skip in (("live: skip risk_off", lambda x: x["raw"] < 25), ("live: skip raw < 40", lambda x: x["raw"] < 40), ("chop: skip chop < 30", lambda x: x["chop"] < 30),
                  ("W=15: skip risk_off", lambda x: RC.with_chop(x["raw"], x["chop"], 15) < 25), ("W=15: skip score < 40", lambda x: RC.with_chop(x["raw"], x["chop"], 15) < 40)):
    P(line(f"{lab} - kept", [x for x in valid if not skip(x)])); P(line(f"{lab} - skipped", [x for x in valid if skip(x)]))
P("\nReading rule: a label gates well only if the skipped set is clearly worse than the kept set in BOTH halves with the CI of the difference clear of zero; a label that leaves the two equal is not a gate (it still sizes). The number of days the label calls risk_off is the first thing to read in section 1.")
open(sys.argv[1], "w").write("\n".join(out) + "\n"); print("\n".join(out)[:3000])

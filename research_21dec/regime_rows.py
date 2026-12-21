import sys, pickle, glob
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import numpy as np, pandas as pd
import e2_regime as RG, e2_sector as SE
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_close"])
sy = pd.read_csv("/home/claude/csv_clean/q1_symbols.csv")
W = px.pivot(index="trade_date", columns="symbol", values="adj_close").sort_index(); W.index = pd.to_datetime(W.index)
close = W.drop(columns=["NIFTY50", "NIFTY500", "INDIAVIX"])
ind = dict(zip(sy.symbol, sy.industry)); sec = dict(zip(sy.symbol, sy.sector))
comp = SE.composites(close, {s: SE.sector_of(ind.get(s), sec.get(s)) for s in close.columns})
rg = RG.regime_frame(W["NIFTY500"], W["INDIAVIX"], close, comp)
state = rg.state.copy(); state.index = state.index.strftime("%Y-%m-%d")
rec = []
for f in sorted(glob.glob("/home/claude/d1third/g*_p*.pkl")):
    rec += [r for r in pickle.load(open(f, "rb")) if "error" not in r]
df = pd.DataFrame([{"day": r["day"], "h": r["horizon"], "R": (r["base"] or {}).get("R") if isinstance(r.get("base"), dict) else None} for r in rec])
df["state"] = df.day.map(state)
days = pd.Series(sorted(df.day.unique())); ds = days.map(state)
print("report days", len(days), "risk_off share of report days %.1f%%" % (100 * (ds == "risk_off").mean()))
print("rows", len(df), df.state.value_counts(normalize=True).mul(100).round(1).to_dict())
rpd = df.groupby(["day", "state"]).size().reset_index(name="n").groupby("state").n.mean()
print("mean rows surfaced per day by state:", rpd.round(0).to_dict())
b = [r["base"] for r in rec if isinstance(r.get("base"), dict)]
print("base keys", sorted(b[0].keys()) if b else None)

sys.path.insert(0, "/home/claude/sq/v3c")
import analyze_v3c as A
seen = set(); rr = []
for r in rec:
    t, ctr = r["base"], r.get("ctrl2")
    if t is None or not t[2] or not ctr: continue
    k = (r["symbol"], t[5], r["horizon"])
    if k in seen: continue
    cs = [p[0] for _s, p in ctr if p and p[2]]
    if not cs: continue
    seen.add(k); rr.append((r["day"], float(t[0]), float(np.mean(cs)), state.get(r["day"]), r["d1_converted"] if not isinstance(r["d1_converted"], (list, tuple)) else bool(r["d1_converted"])))
d = pd.DataFrame(rr, columns=["day", "R", "ctl", "state", "conv"]); d["sp"] = d.R - d.ctl
print("\nfilled unique trades", len(d), d.state.value_counts(normalize=True).mul(100).round(1).to_dict())
print("| regime at the signal day | n | E[R] | spread vs matched random | selection half | confirmation half |")
def f(x): return A.fmt(A.bs(x.sp.to_numpy(), [A.month(a) for a in x.day]))
for stt in ("risk_off", "neutral", "risk_on"):
    x = d[d.state == stt]
    print(f"| {stt} | {len(x)} | {x.R.mean():+.3f} | {f(x)} | {f(x[x.day <= '2023-06-30'])} | {f(x[x.day >= '2023-08-01'])} |")
print("| all |", len(d), "|", f"{d.R.mean():+.3f}", "|", f(d))
print("\nby year, E[R] in risk_off / neutral / risk_on (n):")
for y, g in d.groupby(d.day.str[:4]):
    print(y, {s: (round(g[g.state == s].R.mean(), 3), int((g.state == s).sum())) for s in ("risk_off", "neutral", "risk_on")})

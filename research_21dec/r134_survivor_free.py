"""r134_survivor_free.py csv_dir bhav_dir out.pkl — ROUGH cross-check of the gates on the survivor-free bhavcopy store (opens and closes only).
High / low of a bar = the larger / smaller of open and close, so stops and targets act on opens and closes; ATR = 2.14 x the 20-session mean absolute return (the R-115 calibration). No sector gate or sector match. Delisted names end when their data ends."""
import glob, pickle, sys
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import e2_backtest as BT, e2_features as F, surge_data as SD, surge_v3_csv as CV          # noqa: E402,E401
import r134_gate_test as GT                                                           # noqa: E402

base = CV.load_ctx(sys.argv[1]).data
df = pd.concat(pd.read_csv(f, header=None, names=["s", "ser", "d", "o", "c", "pc", "v"]) for f in sorted(glob.glob(sys.argv[2] + "/px_*.csv")))
for k in ("o", "c", "pc", "v"): df[k] = pd.to_numeric(df[k], errors="coerce")
df = df.dropna(); df = df[(df.pc > 0) & (df.c > 0) & (df.o > 0)].drop_duplicates(["s", "d"]).sort_values(["s", "d"])
frames = {}
for s, g in df.groupby("s", sort=True):
    if len(g) < 320 or s in ("NIFTY500", "NIFTY50"): continue
    d = pd.to_datetime(g.d)
    ret = (g.c / g.pc).to_numpy()
    if d.diff().dt.days.max() > 45:                                                  # a hole in the store (fell under the turnover cut): keep the longest unbroken run
        run = (d.diff().dt.days > 45).cumsum(); keep = run == run.value_counts().idxmax()
        g, d, ret = g[keep], d[keep], ret[keep.to_numpy()]
        if len(g) < 320: continue
    gap = (g.o / g.pc).to_numpy()                                                     # the archive's previous close is NOT adjusted for every bonus / split (RELIANCE Oct 2024): an overnight gap past -30 % / +43 % is one
    ret = np.where((gap < 0.7) | (gap > 1.43), (g.c / g.o).to_numpy(), ret)
    if np.median(np.abs(ret - 1)) < 0.004: continue                                   # liquid funds, gilt and index ETFs: not stocks
    adj = np.cumprod(ret); adj *= g.c.iloc[-1] / adj[-1]; f = adj / g.c.to_numpy(); o = g.o.to_numpy() * f
    frames[s] = pd.DataFrame({"trade_date": d.to_numpy(), "open": o, "high": np.maximum(o, adj), "low": np.minimum(o, adj), "close": adj, "volume": g.v.to_numpy() / f})
import re
frames = {s: f for s, f in frames.items() if not re.search(r"BEES|ETF|LIQUID|GOLD$|^SETF|^MOM\d|^MON100|SILVER", s)}
days = pd.Series(np.concatenate([f.trade_date.to_numpy() for f in frames.values()])).value_counts()
open_days = base.index_close.index.isin(days.index[days > 100])                       # sessions the archive holds (it misses some whole days)
data = BT.Data(frames, base.index_close[open_days], base.index_symbol if hasattr(base, "index_symbol") else "NIFTY500", base.vix, {}, {}, {}, {}, {})
real = F.compute_features
def feats(sym, fr):
    b = real(sym, fr)
    if b is not None:
        r = np.abs(np.r_[np.nan, np.diff(b.c) / b.c[:-1]]); m = pd.Series(r).rolling(20, min_periods=20).mean().to_numpy()
        b.atr14 = 2.14 * m * b.c; b.atr_pct = 214.0 * m; b.atr_contr20 = b.atr14 / np.r_[np.full(20, np.nan), b.atr14[:-20]]
    return b
F.compute_features = feats
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
cur = set(base.frames); print("symbols", len(frames), "not in today's list", len(set(frames) - cur), flush=True)
# No intraday high in the archive: a buy-stop would "fill" at the trigger only on days that CLOSE over it (hindsight). Every setup is bought at the next open instead.
GT.fill = lambda b, j, x: (j + 1, float(b.o[j + 1]), True) if j + 1 < b.n else None
R = GT.run(ctx, sector_gate=False)
for t in R["trades"]: t["current"] = t["symbol"] in cur
pickle.dump(R, open(sys.argv[3], "wb"))

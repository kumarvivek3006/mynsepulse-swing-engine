"""Build the survivor-free adjusted price panel from the bhavcopy store export (swing.bhav_px).
Run: python3 -I prep_panel.py <bhav_dir> <out.npz>
Adjustment: PREVCLOSE in the NSE bhavcopy is exchange-adjusted, so on consecutive sessions the return is c/pc - 1 (split and bonus free).
A hole in a symbol's series (months below the liquidity cut, suspensions) is bridged by the raw close ratio only when it is within +-35%; otherwise the series is cut (new segment)."""
import sys, glob
import numpy as np, pandas as pd

src, out = sys.argv[1], sys.argv[2]
parts = [pd.read_csv(f, header=None, names=["symbol", "series", "date", "o", "c", "pc", "v"]) for f in sorted(glob.glob(src + "/px_*.csv"))]
df = pd.concat(parts, ignore_index=True)
print("rows", len(df))
rank = {"EQ": 0, "BE": 1, "BZ": 2}
df["r"] = df.series.map(rank).fillna(3)
df = df.sort_values(["symbol", "date", "r"]).drop_duplicates(["symbol", "date"], keep="first")
df = df[(df.c > 0) & (df.pc > 0) & (df.o > 0)].copy()
dates = np.array(sorted(df.date.unique()))
didx = {d: i for i, d in enumerate(dates)}
df["g"] = df.date.map(didx)
df = df.sort_values(["symbol", "g"]).reset_index(drop=True)
same = df.symbol.eq(df.symbol.shift(1))
gap = df.g - df.g.shift(1)
cons = same & (gap == 1)
cprev = df.c.shift(1)
f_cons = df.c / df.pc
f_hole = df.c / cprev
hole = same & (gap > 1)
cut = hole & ((f_hole < 0.65) | (f_hole > 1.35))
start = (~same) | cut
f = np.where(cons, f_cons, np.where(hole & ~cut, f_hole, 1.0))
ro = np.where(cons, df.o / df.pc, np.where(hole & ~cut, df.o / cprev, df.o / df.c))
df["f"] = f; df["ro"] = ro
df["seg"] = start.cumsum()
g = df.groupby("seg")
df["cp"] = g["f"].cumprod()
df["c0"] = g["c"].transform("first")
df["ac"] = df.c0 * df.cp
prev_ac = df.groupby("seg")["ac"].shift(1)
df["ao"] = np.where(prev_ac.notna(), prev_ac * df.ro, df.c0 * df.o / df.c)
df["to"] = df.c * df.v / 1e7                                                    # traded value, Rs crore (unadjusted c x v is right on the day)
syms = np.array(sorted(df.symbol.unique())); sidx = {s: i for i, s in enumerate(syms)}
T, N = len(dates), len(syms)
AO = np.full((T, N), np.nan); AC = np.full((T, N), np.nan); TO = np.full((T, N), np.nan); SG = np.full((T, N), -1, dtype=np.int64)
ti = df.g.to_numpy(); si = df.symbol.map(sidx).to_numpy()
AO[ti, si] = df.ao.to_numpy(); AC[ti, si] = df.ac.to_numpy(); TO[ti, si] = df.to.to_numpy(); SG[ti, si] = df.seg.to_numpy()
RAW = np.full((T, N), np.nan); RAW[ti, si] = df.c.to_numpy()
np.savez_compressed(out, dates=dates, syms=syms, AO=AO, AC=AC, TO=TO, SG=SG, RAW=RAW)
dret = df.c / df.pc - 1
print("symbols", N, "dates", T, dates[0], dates[-1], "segments", df.seg.nunique(), "cuts", int(cut.sum()), "holes", int(hole.sum()), "consecutive", int(cons.sum()))
print("rows with |c/pc-1|>25%:", int((dret.abs() > 0.25).sum()), " >50%:", int((dret.abs() > 0.5).sum()))
print("rows per year:", df.groupby(df.date.str[:4]).size().to_dict())

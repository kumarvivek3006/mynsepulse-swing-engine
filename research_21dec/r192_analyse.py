"""R-192 analysis: the engine's 15-minute pace fills (R192|PACE log lines) -> trades on the daily series with the R-190c harness (levels v2, near horizon 40,
ladder exit, 0.5 % cost), vs the plain buy-stop fill on the same signals. Input: /home/claude/r192/pace_log.json (the log messages)."""
import os, sys, json, re, glob
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "SW_BASE_BREAKOUT"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, swing_family as SF
from surge_setup_v2.pivot_detector import Pivots
SH = 40
msgs = []
for f in sorted(glob.glob("/home/claude/r192/pace_log*.txt")):
    for line in open(f):
        m = re.search(r"R192\|PACE\|(\[.*\])", line)
        if m: msgs.extend(json.loads(m.group(1)))
res = {r["sid"]: r for r in msgs}
print("signals in the log:", len(res))
sig = pd.read_csv("/home/claude/r192/r192_pace_signals.csv")
meta = sig.groupby("sid").first().reset_index()
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
def walk(b, k, fill, st, lv):
    R = fill - st
    if R <= 0: return None
    if b.c[k] < st: return X.net_r((float(b.c[k]) - fill) / R, fill, R)
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": SH, "t1": lv.get("t1"), "t2": lv.get("t2")}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED": return ch["net_r"]
    return X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R)
rows = []
for s, g in meta.groupby("symbol"):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True); d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]]); P = Pivots(b); dates = [str(x)[:10] for x in b.date]
    for _, m in g.iterrows():
        r = res.get(int(m.sid))
        if r is None: continue
        t = dates.index(m.signal_date); c = SF.candidate(b, t, P, "near", {})
        entry, stop = float(c["entry"]), float(c["stop"])
        pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
        lv = U.levels(entry, stop, SH, SF.MIN_RR, pool, c.get("leg"), proj)
        out = {"sid": int(m.sid), "symbol": s, "y": int(m.signal_date[:4]), "result": r.get("result"), "missing": bool(r.get("missing_days"))}
        if r.get("result") == "fill":
            out["pace_r"] = walk(b, t + int(r["n"]), float(r["price"]), stop, lv); out["pace_n"] = r["n"]; out["pace_min"] = r["min"]; out["pace_slip"] = float(r["price"]) / entry - 1
        if r.get("plain_n"):
            out["plain_r"] = walk(b, t + int(r["plain_n"]), float(r["plain_price"]), stop, lv)
        # the daily-bar stand-ins on the same signal
        for k in range(t + 1, min(t + 6, b.n)):
            if b.o[k] > entry * 1.03: break
            if b.h[k] >= entry:
                out["daily_r"] = walk(b, k, max(float(b.o[k]), entry), stop, lv)
                va = b.vavg50[k]
                break
        for k in range(t + 1, min(t + 6, b.n)):
            if b.o[k] > entry * 1.03: break
            if b.h[k] >= entry and np.isfinite(b.vavg50[k]) and b.v[k] >= SF.VOL_CONFIRM * b.vavg50[k]:
                out["standin_r"] = walk(b, k, max(float(b.o[k]), entry), stop, lv); break
        rows.append(out)
o = pd.DataFrame(rows)
def boot(x):
    x = np.asarray(pd.Series(x).dropna(), float)
    if len(x) < 5: return f"n={len(x)}"
    r = np.random.default_rng(1); m = [x[r.integers(0, len(x), len(x))].mean() for _ in range(2000)]
    return f"{x.mean():+.3f} [{np.percentile(m, 2.5):+.2f}, {np.percentile(m, 97.5):+.2f}] n={len(x)}"
print("results:", o.result.value_counts().to_dict(), "| signals with a missing 15-minute day:", int(o.missing.sum()))
cov = o[~o.missing]
for name, col in (("buy-stop, daily bars (current live rule)", "daily_r"), ("buy-stop, 15-minute bars (check)", "plain_r"), ("volume pace, 15-minute (R-192 live rule)", "pace_r"), ("daily stand-in (R-190c)", "standin_r")):
    for lab, dd in (("all", o), ("full 15-min coverage", cov)):
        x = dd[col].dropna(); y = dd.loc[x.index, "y"]
        print(f"{name:42s} {lab:20s} {boot(x)}  ex-2023 {x[y != 2023].mean():+.3f}  2024-26 {x[y >= 2024].mean():+.3f} ({(y >= 2024).sum()})  total {x.sum():+.1f}R")
f = o[o.pace_r.notna()]
print("pace fills: day of fill", f.pace_n.value_counts().sort_index().to_dict(), "| median fill time (minutes after midnight)", f.pace_min.median(), "| median price above the buy-stop %.2f %%" % (100 * f.pace_slip.median()))
o.to_csv("/home/claude/r192/analysis.csv", index=False)

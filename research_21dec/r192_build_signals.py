import os, sys, pickle
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "SW_BASE_BREAKOUT"})
import e2_features as F
from surge_setup_v2 import swing_family as SF
from surge_setup_v2.pivot_detector import Pivots
d = pd.DataFrame(pickle.load(open("/home/claude/r190/c_0.pkl", "rb")) + pickle.load(open("/home/claude/r190/c_1.pkl", "rb")))
sw = d[(d.setup == "SW_BASE_BREAKOUT") & (d.variant == "pace")]
sw = sw[sw.rejected.isna() | sw.rejected.isin(["not_triggered", "gap_over_3pct"])][["symbol", "date"]]
print("signals passing the gates:", len(sw))
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
rows = []; sid = 0
for s, g in sw.groupby("symbol"):
    dd = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True); dd["trade_date"] = pd.to_datetime(dd["trade_date"]).dt.date
    b = F.compute_features(s, dd[["trade_date", "open", "high", "low", "close", "volume"]]); P = Pivots(b)
    dates = [str(x)[:10] for x in b.date]
    for dt in g.date:
        t = dates.index(dt); c = SF.candidate(b, t, P, "near", {})
        if c.get("stage") != "ARMED": print("not armed?", s, dt); continue
        sid += 1
        for j, k in enumerate(range(t + 1, min(t + 6, b.n))):
            rows.append({"sid": sid, "symbol": s, "signal_date": dt, "day": dates[k], "n": j + 1, "entry": round(float(c["entry"]), 4), "stop": round(float(c["stop"]), 4),
                         "day_high": round(float(b.h[k]), 4), "day_volume": int(b.v[k]), "avg50": round(float(b.vavg50[k]), 1) if np.isfinite(b.vavg50[k]) else None})
out = pd.DataFrame(rows); out.to_csv("/home/claude/r192/r192_pace_signals.csv", index=False)
print(out.sid.nunique(), "signals,", len(out), "day rows,", out.groupby("symbol").day.apply(lambda x: len({d[:7] for d in x})).sum(), "symbol-months")

"""R-168 replay: a 52-week-high breakout trigger for uptrending stocks just under their 52-week high (the 'Breakout watch' rows).
Arm (bar t): 20 EMA > 50 > 200 for 20 bars, 50 and 200 rising; the 52-week high H was set >= MIN_AGE sessions ago and has held (no close above it since);
close within 3 % under H. Buy-stop H x 1.0025, valid 5 sessions; gap > 3 % above = no entry. Stop: the lowest low since H was set - 0.5 ATR (the consolidation
under the high), else rejected if risk > 10 %. Exit: the R-163 ladder, 0.5 % cost. Variants: base / fill-day close must hold above H (failed-breakout exit) /
tight consolidation only (range since H <= 15 % of H)."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"
import e2_features as F
from surge_setup_v2 import exits as X
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
H_SESS, VALID, COOL, MAXRISK, MIN_AGE = 60, 5, 15, 10.0, 5

def sim(b, t, entry, stop, hold_close_level=None):
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > entry * 1.03:
            return {"rejected": "gap_over_3pct"}
        if b.l[k] < stop:
            return {"rejected": "invalidated_before_fill"}
        if b.h[k] >= entry:
            fill = max(float(b.o[k]), entry); R = fill - stop
            if R <= 0:
                return {"rejected": "bad_R"}
            if b.c[k] < stop or (hold_close_level is not None and b.c[k] < hold_close_level):
                g = (float(b.c[k]) - fill) / R
                return {"net_r": X.net_r(g, fill, R), "exit": "fill_day", "held": 0, "fill_k": k}
            row = {"fill_price": fill, "stop0": stop, "stop_now": stop, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H_SESS}
            for q in range(k + 1, b.n):
                ch = X.step(row, b, q); row.update(ch)
                if ch.get("state") == "CLOSED":
                    return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"], "max_r": ch["max_r"], "fill_k": k}
            g = (float(b.c[b.n - 1]) - fill) / R
            return {"net_r": X.net_r(g, fill, R), "exit": "open_at_end", "held": row["sessions_held"], "fill_k": k}
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300:
        continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try:
        b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception:
        continue
    last = {"base": -999, "hold": -999, "tight": -999}
    for t in range(260, b.n - 1):
        atr = float(b.atr14[t])
        if not (np.isfinite(atr) and atr > 0):
            continue
        if not all(np.isfinite([b.ema20[q], b.sma50[q], b.sma200[q]]).all() and b.ema20[q] > b.sma50[q] > b.sma200[q] for q in range(t - 19, t + 1)):
            continue
        if not (b.sma50[t] > b.sma50[t - 20] and b.sma200[t] > b.sma200[t - 20]):
            continue
        w = b.h[t - 251:t + 1]
        kh = t - 251 + int(np.argmax(w)); H = float(b.h[kh])
        if t - kh < MIN_AGE or np.any(b.c[kh + 1:t + 1] > H) or not (H * 0.97 <= b.c[t] < H):
            continue
        lo = float(np.min(b.l[kh:t + 1])); stop = lo - 0.5 * atr
        entry = H * 1.0025; risk = 100 * (entry - stop) / entry
        tight = (H - lo) / H <= 0.15
        for var in ("base", "hold", "tight"):
            if t - last[var] < COOL or (var == "tight" and not tight):
                continue
            last[var] = t
            if risk > MAXRISK:
                out.append({"symbol": s, "date": str(b.date[t])[:10], "variant": var, "risk_pct": risk, "rejected": "risk_over_limit"}); continue
            r = sim(b, t, entry, stop, H if var == "hold" else None)
            out.append({"symbol": s, "date": str(b.date[t])[:10], "variant": var, "risk_pct": risk, "age": t - kh, "depth": (H - lo) / H, **r})
pickle.dump(out, open(f"/home/claude/r168/out_{part}.pkl", "wb"))
print("done", part, len(out), round(time.time() - t0), flush=True)

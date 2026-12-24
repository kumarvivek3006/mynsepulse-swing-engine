"""R-177 replay: the Swing base breakout found from price on EVERY liquid stock (not only the Swing report's candidates). Same rules as live: unified.find_base,
SURGE_U_TARGETS=v2 levels, min R:R 1.5 to supply, risk <= 10 % (near), buy-stop valid 5 sessions, gap > 3 % = no entry, ladder exit, 0.5 % cost.
Each trade records the stage-2 trend flag and the 6-month return so relative strength can be ranked across symbols afterwards."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import swing_family as SF, unified as U, exits as X
from surge_setup_v2.pivot_detector import Pivots
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
if len(sys.argv) > 3: syms = syms[:int(sys.argv[3])]
H, VALID, COOL, MAXRISK = 40, 5, 10, 10.0

def sim(b, t, entry, stop):
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > entry * 1.03:
            return {"rejected": "gap_over_3pct"}
        if b.h[k] >= entry:
            fill = max(float(b.o[k]), entry); R = fill - stop
            if R <= 0: return {"rejected": "bad_R"}
            if b.c[k] < stop:
                g = (float(b.c[k]) - fill) / R; return {"net_r": X.net_r(g, fill, R), "exit": "fill_day", "fill_k": k}
            row = {"fill_price": fill, "stop0": stop, "stop_now": stop, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H}
            for q in range(k + 1, b.n):
                ch = X.step(row, b, q); row.update(ch)
                if ch.get("state") == "CLOSED":
                    return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"], "max_r": ch["max_r"], "fill_k": k}
            g = (float(b.c[b.n - 1]) - fill) / R
            return {"net_r": X.net_r(g, fill, R), "exit": "open_at_end", "fill_k": k}
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try:
        b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception:
        continue
    P = Pivots(b); last = -999
    tv = (d["close"] * d["volume"]).rolling(20).mean().values / 1e7
    for t in range(260, b.n - 1):
        if t - last < COOL or not (tv[t] >= 10.0): continue
        try:
            c = SF.candidate(b, t, P, "near", {})
        except Exception:
            continue
        if c.get("stage") != "ARMED": continue
        entry, stop = float(c["entry"]), float(c["stop"])
        risk = 100 * (entry - stop) / entry
        last = t
        if risk > MAXRISK:
            out.append({"symbol": s, "date": str(b.date[t])[:10], "rejected": "risk_over_limit"}); continue
        pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
        lv = U.levels(entry, stop, H, SF.MIN_RR, pool, c.get("leg"), proj)
        if "reject" in lv:
            out.append({"symbol": s, "date": str(b.date[t])[:10], "rejected": lv["reject"]}); continue
        st2 = bool(np.isfinite(b.sma200[t]) and b.c[t] > b.sma200[t] and b.sma50[t] > b.sma200[t] and b.sma200[t] > b.sma200[max(0, t - 20)])
        r6 = float(b.c[t] / b.c[t - 126] - 1) if t >= 126 and b.c[t - 126] > 0 else None
        out.append({"symbol": s, "date": str(b.date[t])[:10], "risk_pct": risk, "stage2": st2, "r6": r6, "open_air": lv.get("open_air"), "tv": float(tv[t]), **sim(b, t, entry, stop)})
pickle.dump(out, open(f"/home/claude/r177/out_{part}.pkl", "wb"))
print("done", part, len(out), round(time.time() - t0), flush=True)

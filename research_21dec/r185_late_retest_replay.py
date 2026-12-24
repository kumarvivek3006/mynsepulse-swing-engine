"""R-185 replay: the Swing base breakout family end to end through the live candidate code (swing_family.candidate), SURGE_LATE_RETEST off (R-163, live) vs v2
(structure-based late retest, no time window). Same harness as R-177: >= Rs 50 cr (20-day median), near horizon 40, levels v2 (risk <= 10 %, R:R >= 1.5 to supply,
measured move as a projection), buy-stop valid 5 sessions, gap > 3 % = no entry, chase rule, fill-day stop, ladder exit, 0.5 % cost, cooldown 10 sessions per symbol."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import swing_family as SF, unified as U, exits as X
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import CHASE_MAX
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
H, VALID, COOL = 40, 5, 10

def sim(b, t, entry, stop):
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        if b.h[k] >= entry:
            fill = max(float(b.o[k]), entry); R = fill - stop
            if R <= 0: return {"rejected": "bad_R"}
            if b.c[k] < stop: return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "exit": "fill_day"}
            row = {"fill_price": fill, "stop0": stop, "stop_now": stop, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H}
            for q in range(k + 1, b.n):
                ch = X.step(row, b, q); row.update(ch)
                if ch.get("state") == "CLOSED": return {"net_r": ch["net_r"], "exit": ch["exit_reason"]}
            return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end"}
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    last = {"off": -999, "v2": -999}
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0): continue
        for mode in ("off", "v2"):
            if t - last[mode] < COOL: continue
            os.environ["SURGE_LATE_RETEST"] = mode
            try: c = SF.candidate(b, t, P, "near", {})
            except Exception: continue
            if c.get("stage") != "ARMED": continue
            last[mode] = t
            entry, stop = float(c["entry"]), float(c["stop"])
            rec = {"symbol": s, "date": str(b.date[t])[:10], "mode": mode, "kind": "retest" if c.get("late_retest") else "breakout", "risk": 100 * (entry - stop) / entry}
            if entry > float(c["close"]) * CHASE_MAX: out.append({**rec, "rejected": "chase"}); continue
            pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
            lv = U.levels(entry, stop, H, SF.MIN_RR, pool, c.get("leg"), proj)
            if "reject" in lv: out.append({**rec, "rejected": lv["reject"]}); continue
            out.append({**rec, **sim(b, t, entry, stop)})
    if i % 50 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r185/out_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

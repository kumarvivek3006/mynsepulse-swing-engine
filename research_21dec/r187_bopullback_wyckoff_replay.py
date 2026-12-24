"""R-187 replay (audit F2 / F4, owner approved 25 Dec 04:10 IST): BO_PULLBACK off (newest first) vs SURGE_BO_PULLBACK=v2 (oldest first), WYCKOFF_ACC off (spring - 1 ATR)
vs SURGE_WYCKOFF_STOP=lps (last point of support low - 1 ATR). Same harness as R-182: detectors as live (SURGE_UNIFIED=on), structural levels v2
(U.target_pools + U.levels: risk limit by horizon, R:R to supply), chase rule, buy-stop validity per SPEC, gap > 3 % = no entry, smart-money setups (BOS retest,
order block, liquidity sweep, FVG fill) fill only on a daily close at or above the buy-stop (the live end-of-day rule; live intraday it is the first 15-minute close),
ladder exit (exits.step), 0.5 % cost. Universe: 20-day median traded value >= Rs 50 crore at the signal date. No point-in-time tier-0 / core inputs (applied to none)."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import unified as U, exits as X
from surge_setup_v2 import bo_pullback, wyckoff_acc
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import SPEC
from surge_setup_v2.orchestrator import chase_ok
MOD = {"BO_PULLBACK": bo_pullback, "WYCKOFF_ACC": wyckoff_acc}
VAR = {"off": {"SURGE_BO_PULLBACK": "off", "SURGE_WYCKOFF_STOP": "off"}, "new": {"SURGE_BO_PULLBACK": "v2", "SURGE_WYCKOFF_STOP": "lps"}}
SMART = {"BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "FVG_FILL"}
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]

def trade(name, b, c, P, t):
    H, VALID, MINRR = SPEC[name]["h"], SPEC[name]["valid"], SPEC[name]["min_rr"]
    own = [(c["t1_struct"], c.get("t1_name") or "setup structural target")] if c.get("t1_struct") is not None else []
    pool, proj = U.target_pools(b, P, t, c["entry"], own)
    lv = U.levels(c["entry"], c["stop"], H, MINRR, pool, c.get("leg"), proj)
    if "reject" in lv: return {"rejected": lv["reject"]}
    if not chase_ok(c["entry"], c["close"]): return {"rejected": "chase"}
    e, st = float(c["entry"]), float(c["stop"])
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > e * 1.03: return {"rejected": "gap_over_3pct"}
        if name in SMART:
            if b.c[k] < e: continue
            fill = float(b.c[k])
        else:
            if b.h[k] < e: continue
            fill = max(float(b.o[k]), e)
        R = fill - st
        if R <= 0: return {"rejected": "bad_R"}
        if b.c[k] < st:
            g = (float(b.c[k]) - fill) / R; return {"net_r": X.net_r(g, fill, R), "exit": "fill_day", "open_air": lv.get("open_air")}
        row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
        for q in range(k + 1, b.n):
            ch = X.step(row, b, q); row.update(ch)
            if ch.get("state") == "CLOSED":
                return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"], "max_r": ch["max_r"], "open_air": lv.get("open_air")}
        g = (float(b.c[b.n - 1]) - fill) / R
        return {"net_r": X.net_r(g, fill, R), "exit": "open_at_end", "open_air": lv.get("open_air")}
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try:
        b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception:
        continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    for vn, env in VAR.items():
        os.environ.update(env); last = {k: -999 for k in MOD}
        for t in range(260, b.n - 1):
            if not (tv[t] >= 50.0): continue
            for name, m in MOD.items():
                if t - last[name] < SPEC[name]["cool"]: continue
                c = m.evaluate(b, t, P, None)
                if not c or c.get("stage") != "ARMED": continue
                last[name] = t
                out.append({"variant": vn, "symbol": s, "date": str(b.date[t])[:10], "setup": name, "risk_pct": 100 * (c["entry"] - c["stop"]) / c["entry"], **trade(name, b, c, P, t)})
    if i % 50 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r187/out_{part}.pkl", "wb"))
print("done", part, len(out), round(time.time() - t0), flush=True)

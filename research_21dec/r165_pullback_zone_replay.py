"""R-165 replay: PULLBACK as live today (exact 20-EMA touch) vs the support-zone version, same fills, same structural levels (targets v2), same ladder exit,
0.5 % cost. Data: csv_clean (512 symbols, survivor-only). No regime / core / tier-0 filters (no point-in-time inputs here) - applied equally to both."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import pullback as PB, unified as U, exits as X
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import SPEC

part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv")
df = df.rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
H = SPEC["PULLBACK"]["h"]; VALID = SPEC["PULLBACK"]["valid"]; COOL = SPEC["PULLBACK"]["cool"]; MINRR = SPEC["PULLBACK"]["min_rr"]

def trade(b, c, P, t):
    pool, proj = U.target_pools(b, P, t, c["entry"], [(c["t1_struct"], c["t1_name"])] if c.get("t1_struct") is not None else [])
    lv = U.levels(c["entry"], c["stop"], H, MINRR, pool, c.get("leg"), proj)
    if "reject" in lv:
        return {"rejected": lv["reject"]}
    e = c["entry"]
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > e * 1.03:
            return {"rejected": "gap_over_3pct"}
        if b.h[k] >= e:
            fill = max(float(b.o[k]), e)
            row = {"fill_price": fill, "stop0": c["stop"], "stop_now": c["stop"], "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
            R = fill - c["stop"]
            if R <= 0:
                return {"rejected": "bad_R"}
            if b.c[k] < c["stop"]:
                g = (float(b.c[k]) - fill) / R
                return {"fill_k": k, "net_r": X.net_r(g, fill, R), "gross_r": g, "exit": "fill_day", "open_air": lv.get("open_air"), "held": 0}
            for q in range(k + 1, b.n):
                ch = X.step(row, b, q)
                row.update(ch)
                if ch.get("state") == "CLOSED":
                    return {"fill_k": k, "net_r": ch["net_r"], "gross_r": ch["realized_r"], "exit": ch["exit_reason"], "open_air": lv.get("open_air"), "held": ch["sessions_held"], "max_r": ch["max_r"]}
            g = (float(b.c[b.n - 1]) - fill) / R
            return {"fill_k": k, "net_r": X.net_r(g, fill, R), "gross_r": g, "exit": "open_at_end", "open_air": lv.get("open_air"), "held": row["sessions_held"]}
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300:
        continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try:
        b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception as ex:
        continue
    P = Pivots(b)
    last = {"old": -999, "zone": -999}
    for t in range(240, b.n - 1):
        for var, flag in (("old", "off"), ("zone", "on")):
            if t - last[var] < COOL:
                continue
            os.environ["SURGE_PULLBACK_ZONE"] = flag
            try:
                c = PB.evaluate(b, t, P)
            except Exception:
                c = None
            if not c or c.get("stage") != "ARMED":
                continue
            last[var] = t
            r = trade(b, c, P, t)
            out.append({"symbol": s, "date": str(b.date[t])[:10], "variant": var, "entry": c["entry"], "stop": c["stop"], "risk_pct": 100 * (c["entry"] - c["stop"]) / c["entry"],
                        "reversal": c.get("reversal"), "zone": c.get("zone_name"), "confluence": c.get("confluence"), **r})
    if i % 25 == 0:
        print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r165/out_{part}.pkl", "wb"))
print("done", part, len(out), round(time.time() - t0), flush=True)

"""R-208 (owner, 30 Dec 2026, PHOENIXLTD): should a FORMING BOS retest fire when price reaches its ESTIMATED buy-stop? Same signal set and costs as R-190c.
confirmed  = the live rule: the reversal candle prints, buy-stop = its high + 0.25 %, fill on a daily close at or above it (proxy for the 15-minute close)
est_close  = zone touched, no reversal yet; next session closes at or above the estimated buy-stop: fill at that close, estimated stop
est_touch  = the same, filled the moment the high reaches the estimate
Cooldown per SPEC starts at a triggered or armed signal. Data: csv_clean, survivor-only; no tier-0 / core inputs."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "BOS_RETEST"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, swing_family as SF
from surge_setup_v2 import bos_retest, order_block, liquidity_sweep, pullback, bo_pullback, wyckoff_acc, bo_fvg
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import SPEC, CHASE_MAX
from surge_setup_v2.orchestrator import chase_ok
MOD = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, pullback, bo_pullback, wyckoff_acc, bo_fvg)}
SMART = {"BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "BO_FVG"}
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]

def walk(b, k, fill, st, H, lv):
    R = fill - st
    if R <= 0: return {"rejected": "bad_R"}
    if b.c[k] < st:
        return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "exit": "fill_day"}
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED":
            return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"]}
    return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end"}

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
        return walk(b, k, fill, st, H, lv)
    return {"rejected": "not_triggered"}


from surge_setup_v2 import projection as PJ
M, S = bos_retest, SPEC["BOS_RETEST"]
out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    last = {"confirmed": -999, "est_close": -999, "est_touch": -999}
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0): continue
        try: c = M.evaluate(b, t, P, None)
        except Exception: continue
        if not c: continue
        base = {"symbol": s, "date": str(b.date[t])[:10]}
        if c.get("stage") == "ARMED" and t - last["confirmed"] >= S["cool"]:
            res = trade("BOS_RETEST", b, c, P, t)
            if res.get("rejected") not in {"rr_below_min_structural", "risk_over_limit_structure_too_far", "bad_levels", "chase"}: last["confirmed"] = t
            out.append({**base, "variant": "confirmed", **res})
        if c.get("stage") == "FORMING" and c.get("rt_state") == "wait_rev":
            p = PJ.project("BOS_RETEST", c, b, t, P)
            if not p or p.get("note"): continue
            e, st, k = p["entry"], p["stop"], t + 1
            if b.o[k] > e * 1.03 or b.h[k] < e: continue
            n = None
            try: n = M.evaluate(b, k, P, None)
            except Exception: pass
            conf = bool(n and n.get("stage") == "ARMED")
            for v in ("est_close", "est_touch"):
                if t - last[v] < S["cool"]: continue
                if v == "est_close" and b.c[k] < e: continue
                fill = float(b.c[k]) if v == "est_close" else max(float(b.o[k]), e)
                last[v] = t
                out.append({**base, "variant": v, "confirms": conf, "closed_above": bool(b.c[k] >= e), **walk(b, k, fill, st, S["h"], p)})
pickle.dump(out, open(f"/home/claude/r208/p_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

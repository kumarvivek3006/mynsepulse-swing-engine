"""R-190b (base breakout split): off | f1 (arm within 3 %, buy-stop fill) | pace (f1 + fill on the day high only on a day with >= 1.4x the 50-day volume,
an optimistic stand-in for an intraday volume-pace check) | close (the R-190 fix: daily close >= buy-stop on >= 1.4x volume, fill at the close). R-190 replay (owner approved 25 Dec 2026 16:56 IST): all eight live setups, current rules ("off") vs their R-188 / R-189 fixes (SURGE_SETUP_FIX), on one harness.
Seven setup modules: the R-182 / R-187 harness - detectors as live (SURGE_UNIFIED=on, SURGE_U_TARGETS=v2, SURGE_PULLBACK_ZONE=v2), structural levels v2
(U.target_pools + U.levels: risk limit by horizon, R:R to supply, projections never gate), chase rule, buy-stop validity per SPEC, a gap > 3 % above the buy-stop
= no entry, the smart-money setups (BOS retest, order block, liquidity sweep, Breakout + FVG) fill only on a daily close at or above the buy-stop, ladder exit
(exits.step), 0.5 % cost, cooldown per SPEC after an armed signal. Swing base breakout: the R-177 / R-185 harness (near horizon 40, buy-stop valid 5 sessions,
cooldown 10, levels v2 with the measured move as a projection); its fix fills only on a daily close at or above the buy-stop on >= 1.4x the 50-day volume, at that
close (a close more than 3 % above the buy-stop = no entry). Universe: 20-day median traded value >= Rs 50 crore at the signal date. No point-in-time tier-0 / core
inputs (applied to none, as in every replay). Data: csv_clean 2019-2026, survivor-only."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": ""})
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

SH, SVALID, SCOOL = 40, 5, 10
def trade_sw(b, c, P, t, fix):
    entry, stop = float(c["entry"]), float(c["stop"])
    if entry > float(c["close"]) * CHASE_MAX: return {"rejected": "chase"}
    pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
    lv = U.levels(entry, stop, SH, SF.MIN_RR, pool, c.get("leg"), proj)
    if "reject" in lv: return {"rejected": lv["reject"]}
    for k in range(t + 1, min(t + 1 + SVALID, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        if not fix:
            if b.h[k] >= entry: return walk(b, k, max(float(b.o[k]), entry), stop, SH, lv)
            continue
        va = b.vavg50[k]
        if b.h[k] >= entry and b.c[k] >= entry and np.isfinite(va) and b.v[k] >= SF.VOL_CONFIRM * va:
            if b.c[k] > entry * CHASE_MAX: return {"rejected": "close_over_3pct"}
            return walk(b, k, float(b.c[k]), stop, SH, lv)
    return {"rejected": "not_triggered"}


def trade_sw2(b, c, P, t, mode):
    entry, stop = float(c["entry"]), float(c["stop"])
    if entry > float(c["close"]) * CHASE_MAX: return {"rejected": "chase"}
    pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
    lv = U.levels(entry, stop, SH, SF.MIN_RR, pool, c.get("leg"), proj)
    if "reject" in lv: return {"rejected": lv["reject"]}
    for k in range(t + 1, min(t + 1 + SVALID, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        va = b.vavg50[k]; volok = bool(np.isfinite(va) and b.v[k] >= SF.VOL_CONFIRM * va)
        if mode in ("off", "f1"):
            if b.h[k] >= entry: return walk(b, k, max(float(b.o[k]), entry), stop, SH, lv)
        elif mode == "pace":
            if b.h[k] >= entry and volok: return walk(b, k, max(float(b.o[k]), entry), stop, SH, lv)
        else:
            if b.h[k] >= entry and b.c[k] >= entry and volok:
                if b.c[k] > entry * CHASE_MAX: return {"rejected": "close_over_3pct"}
                return walk(b, k, float(b.c[k]), stop, SH, lv)
    return {"rejected": "not_triggered"}

out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    for vn in ("off", "f1", "pace", "close"):
        os.environ["SURGE_SETUP_FIX"] = "" if vn == "off" else "SW_BASE_BREAKOUT"
        last = -999
        for t in range(260, b.n - 1):
            if not (tv[t] >= 50.0) or t - last < SCOOL: continue
            try: c = SF.candidate(b, t, P, "near", {})
            except Exception: continue
            if c.get("stage") != "ARMED": continue
            last = t
            out.append({"variant": vn, "symbol": s, "date": str(b.date[t])[:10], "setup": "SW_BASE_BREAKOUT", "risk_pct": 100 * (c["entry"] - c["stop"]) / c["entry"], **trade_sw2(b, c, P, t, vn)})
pickle.dump(out, open(f"/home/claude/r190/sw_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

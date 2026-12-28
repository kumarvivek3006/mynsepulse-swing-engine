"""R-198 (owner, 28 Dec 2026 13:57 IST, ICICI Bank chart): "Trend up, price has taken a downturn, took a support close to 20 EMA and now formed a reversal candle
pattern. Review the effectiveness of such reversals with similar pattern if good to take entries when formed."
The live pullback detector (SURGE_PULLBACK_ZONE=v2: 20 EMA > 50 > 200 all rising, an advance of >= 8 % or 3 ATR, a pullback of >= the minimum ATR, the low touching a
support within 0.5 ATR, a reversal candle) on the R-190c harness with the live cooldown: buy-stop above the reversal bar, stop min(reversal low, support) - 0.5 ATR,
structural levels v2, chase rule, gap > 3 % = no entry, ladder exit, 0.5 % cost. Records which supports were touched (20 EMA alone / 20 EMA + others / other
supports only), the reversal type, RSI reset, volume dry-up, depth, and the forward return from the signal close vs the equal-weight liquid universe.
Data: csv_clean Dec 2018 - 16 Dec 2026, survivor-only, liquid (20-day median traded value >= Rs 50 crore). Usage: python3 r198_ema20_reversal.py <part> <nparts>"""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": ""})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, pullback
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import SPEC
from surge_setup_v2.orchestrator import chase_ok

NAME = "PULLBACK"
GATE_REJECTS = {"rr_below_min_structural", "risk_over_limit_structure_too_far", "bad_levels", "chase"}
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]


def walk(b, k, fill, st, H, lv):
    R = fill - st
    if R <= 0: return {"rejected": "bad_R"}
    if b.c[k] < st:
        return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "gross_r": (float(b.c[k]) - fill) / R, "exit": "fill_day", "held": 0, "fill_date": str(b.date[k])[:10]}
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED":
            return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"], "max_r": row.get("max_r"), "fill_date": str(b.date[k])[:10]}
    return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end", "max_r": row.get("max_r"), "fill_date": str(b.date[k])[:10]}


def trade(b, c, P, t, take_all=False):
    H, VALID, MINRR = SPEC[NAME]["h"], SPEC[NAME]["valid"], SPEC[NAME]["min_rr"]
    own = [(c["t1_struct"], c.get("t1_name") or "setup structural target")] if c.get("t1_struct") is not None else []
    pool, proj = U.target_pools(b, P, t, c["entry"], own)
    lv = U.levels(c["entry"], c["stop"], H, 0.0 if take_all else MINRR, pool, c.get("leg"), proj)   # take_all: no R:R minimum (the risk limit still applies)
    if "reject" in lv: return {"rejected": lv["reject"]}
    if not chase_ok(c["entry"], c["close"]): return {"rejected": "chase"}
    e, st = float(c["entry"]), float(c["stop"])
    if os.environ.get("R198_WIDE") == "1":                                               # R-199 check: the stop at least 2 ATR under the entry (the wider of the two)
        st = min(st, e - 2.0 * float(b.atr14[t]))
        if (e - st) / e > 0.12: return {"rejected": "risk_over_limit_structure_too_far"}
    for k in range(t + 1, min(t + 1 + VALID, b.n)):
        if b.o[k] > e * 1.03: return {"rejected": "gap_over_3pct"}
        if b.h[k] < e: continue
        return walk(b, k, max(float(b.o[k]), e), st, H, lv)
    return {"rejected": "not_triggered"}


def _rec(out, vn, s, b, t, c, ck, res):
    fwd = {f"fwd{h}": (float(b.c[t + h]) / float(b.c[t]) - 1.0) if t + h < b.n else np.nan for h in (5, 10, 20, 40)}
    atr = float(b.atr14[t])
    out.append({"variant": vn, "symbol": s, "date": str(b.date[t])[:10], "risk_pct": 100 * (c["entry"] - c["stop"]) / c["entry"], "reversal": c.get("reversal"),
                "supports": [n for n, _v in (c.get("support_levels") or [])], "zone_name": c.get("zone_name"), "rsi_min": ck.get("rsi_reset_min"), "dry": ck.get("dry_days"),
                "depth": ck.get("depth"), "depth_atr": ck.get("depth_atr"), "close_top": ck.get("close_quality"), "rsi_t": float(b.rsi14[t]),
                "ema_gap_atr": (float(b.c[t]) - float(b.ema20[t])) / atr if atr > 0 else np.nan, "vol_ratio_t": float(b.v[t] / b.vavg50[t]) if np.isfinite(b.vavg50[t]) and b.vavg50[t] > 0 else np.nan,
                **fwd, **res})


out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    last = {"live": -999, "take_all": -999}
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0): continue
        if min(t - v for v in last.values()) < SPEC[NAME]["cool"] and all(t - v < SPEC[NAME]["cool"] for v in last.values()): continue
        try: c = pullback.evaluate(b, t, P, None)
        except Exception: continue
        if not c or c.get("stage") != "ARMED": continue
        ck = c.get("checks") or {}
        for vn in ("live", "take_all"):
            if t - last[vn] < SPEC[NAME]["cool"]: continue
            res = trade(b, c, P, t, vn == "take_all")
            if res.get("rejected") not in GATE_REJECTS: last[vn] = t
            _rec(out, vn, s, b, t, c, ck, res)
    if i % 25 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r198/{os.environ.get('R198_OUT', 'p')}_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)


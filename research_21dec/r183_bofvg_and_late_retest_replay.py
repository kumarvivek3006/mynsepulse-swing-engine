"""R-183 replays (owner, 25 Dec 01:18 IST).
(a) BO_FVG: the combination of a breakout pullback and an FVG fill - a tight base breaks out on volume, the breakout leg leaves a bullish fair-value gap, price pulls back
    into the gap (50 % fill) holding above min(gap bottom, pivot) - 0.5 ATR, and a continuation bar closes strong; buy-stop above it; stop min(gap bottom, pivot) - 0.5 ATR;
    T1 measured move. Variant A: gap made by the breakout bar or the next bar. Variant B: gap anywhere from the bar before the breakout to 2 bars after it.
    Fill: buy-stop (high >= entry) and, separately, the smart-money rule (daily close >= entry).
(b) LATE retest of the Swing base breakout: after the pivot broke (LATE), wait up to 10 sessions for a dip into the zone (pivot - 0.5 ATR .. pivot) that holds (close >= zone
    low); entry E1 = buy-stop pivot + 0.25 % (live), E2 = buy-stop above the touch bar + 0.25 %; stop S0 = base contraction low - 1.25 ATR (live), S1 = pivot - 1.25 ATR,
    S2 = touch-bar low - 0.5 ATR. Levels v2 (risk <= 10 %, R:R >= 1.5 to supply), gap > 3 % = no entry, ladder exit, 0.5 % cost. Universe >= Rs 50 cr (20-day median)."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, swing_family as SF, bo_pullback as BP
from surge_setup_v2.definitions import fin, close_top, vol_ratio, engulfing, hammer
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.orchestrator import chase_ok
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]

def bo_fvg(b, t, loose):
    atr = b.atr14[t]
    if not fin(atr) or atr <= 0: return None
    for k in range(t - 1, max(61, t - 15) - 1, -1):
        base = BP.base_before(b, k)
        if base is None: continue
        pivot, blo, n = base
        if not (b.c[k] > pivot and b.c[k - 1] <= pivot): continue
        vr = vol_ratio(b, k)
        if not (vr is not None and vr >= 1.5 and close_top(b, k, 0.25)): return None
        gap = None
        for b2 in ((k - 1, k, k + 1, k + 2) if loose else (k, k + 1)):
            j, b1 = b2 + 1, b2 - 1
            if j > t - 1: continue
            a2 = b.atr14[b2]
            if fin(a2) and a2 > 0 and b.h[b1] < b.l[j] and b.c[b2] > b.o[b2] and (b.c[b2] - b.o[b2]) >= 1.0 * a2 and close_top(b, b2, 0.25):
                gap = (j, float(b.h[b1]), float(b.l[j])); break
        if gap is None: return None
        j, glo, ghi = gap
        inv = min(glo, pivot) - 0.5 * float(atr)
        if any(b.c[q] < inv for q in range(k + 1, t)): return None
        half = glo + 0.5 * (ghi - glo)
        fills = [q for q in range(j + 1, t + 1) if b.l[q] <= half]
        if not fills: return None
        tf = fills[0]
        if t not in (tf, tf + 1): return None
        if not (close_top(b, t, 0.30) or engulfing(b, t) or hammer(b, t)) or b.c[t] <= inv: return None
        H = float(max(b.h[k:t + 1]))
        return {"entry": round(float(b.h[t]) * 1.0025, 4), "stop": inv, "t1_struct": pivot + (pivot - blo), "t1_name": "measured move (pivot + base height)", "leg": (blo, H), "close": float(b.c[t])}
    return None

def run(b, P, t, entry, stop, own, H, minrr, fill_close=False, valid=3, start=None):
    pool, proj = U.target_pools(b, P, t, entry, own)
    lv = U.levels(entry, stop, H, minrr, pool, None, proj)
    if "reject" in lv: return {"rejected": lv["reject"]}
    for k in range((start or t) + 1, min((start or t) + 1 + valid, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        if fill_close:
            if b.c[k] < entry: continue
            fill = float(b.c[k])
        else:
            if b.h[k] < entry: continue
            fill = max(float(b.o[k]), entry)
        R = fill - stop
        if R <= 0: return {"rejected": "bad_R"}
        if b.c[k] < stop: return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "exit": "fill_day"}
        row = {"fill_price": fill, "stop0": stop, "stop_now": stop, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
        for q in range(k + 1, b.n):
            ch = X.step(row, b, q); row.update(ch)
            if ch.get("state") == "CLOSED": return {"net_r": ch["net_r"], "exit": ch["exit_reason"]}
        return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end"}
    return {"rejected": "not_triggered"}

A, L = [], []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b)
    tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    lastA = {"A": -999, "B": -999}; seen_piv = set()
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0): continue
        for var in ("A", "B"):
            if t - lastA[var] < 15: continue
            c = bo_fvg(b, t, var == "B")
            if c is None: continue
            lastA[var] = t
            if not chase_ok(c["entry"], c["close"]): A.append({"symbol": s, "date": str(b.date[t])[:10], "var": var, "rejected": "chase"}); continue
            own = [(c["t1_struct"], c["t1_name"])]
            for fm in ("stop", "close"):
                A.append({"symbol": s, "date": str(b.date[t])[:10], "var": var, "fill": fm, "risk": 100 * (c["entry"] - c["stop"]) / c["entry"], **run(b, P, t, c["entry"], c["stop"], own, 120, 1.5, fm == "close")})
        try: c = SF.candidate(b, t, P, "near", {})
        except Exception: continue
        if not (c.get("stage") == "FORMING" and c.get("late")): continue
        piv = float(c["base"]["pivot"]); key = round(piv, 2)
        if key in seen_piv: continue
        seen_piv.add(key)
        zlo, zhi = c["zone"]; touch = None
        for k in range(t + 1, min(t + 11, b.n - 1)):
            if b.c[k] < zlo: break
            if b.l[k] <= zhi: touch = k; break
        if touch is None: L.append({"symbol": s, "date": str(b.date[t])[:10], "rejected": "no_retest"}); continue
        ak = float(b.atr14[touch]); own = [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else []
        for en, entry in (("E1", round(piv * 1.0025, 4)), ("E2", round(max(float(b.h[touch]), piv) * 1.0025, 4))):
            for sn, stop in (("S0", float(c["stop"])), ("S1", piv - 1.25 * ak), ("S2", float(b.l[touch]) - 0.5 * ak)):
                L.append({"symbol": s, "date": str(b.date[touch])[:10], "entry_rule": en, "stop_rule": sn, "risk": 100 * (entry - stop) / entry,
                          **run(b, P, touch, entry, stop, own, 40, 1.5, False, 5, touch)})
    if i % 50 == 0: print(part, i, len(syms), len(A), len(L), round(time.time() - t0), flush=True)
pickle.dump({"A": A, "L": L}, open(f"/home/claude/r183/out_{part}.pkl", "wb"))
print("done", part, len(A), len(L), round(time.time() - t0), flush=True)

"""R-189 review diagnostics (research only, local price copy, no database): mechanics of BOS retest, order block, liquidity sweep, zone pullback v2,
Breakout + FVG pullback and Swing base breakout. Proxy outcome per signal: buy-stop fill within the setup's validity (gap > 3 % = no entry),
then +2R target or stop within 20 sessions, else the close at day 20, minus 0.5 % cost, in R. The proxy tests the mechanics (entry / stop / confirmation);
it is not the live ladder harness."""
import os, sys, pickle
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2"})
import e2_features as F
from surge_setup_v2 import pullback as PB, order_block as OBm, swing_family as SF, bo_pullback as BP, bo_fvg as BF, unified as U
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import vol_ratio, close_top, candle, fin
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]

def proxy(b, t, entry, stop, valid=3, H=20):
    for k in range(t + 1, min(t + 1 + valid, b.n)):
        if b.o[k] > entry * 1.03: return np.nan
        if b.h[k] >= entry:
            fill = max(float(b.o[k]), entry); R = fill - stop
            if R <= 0: return np.nan
            cost = 0.005 * fill / R
            for j in range(k, min(k + H, b.n)):
                if b.l[j] <= stop: return -1.0 - cost
                if b.h[j] >= fill + 2 * R: return 2.0 - cost
            j = min(k + H, b.n) - 1
            return (b.c[j] - fill) / R - cost
    return np.nan

def rev_bar(b, q):
    a = float(b.atr14[q])
    return bool(candle(b, q, a) is not None or (b.c[q] > b.h[q - 1] and b.c[q] > b.o[q]))

def confirm(b, q0, lo_inv, level_floor, maxwait=5):
    """From the first zone bar q0: the first reversal bar within maxwait bars whose close holds above level_floor; stop = lowest low since q0 - 0.5 ATR."""
    for q in range(q0, min(q0 + maxwait + 1, b.n - 1)):
        if b.c[q] < lo_inv: return None
        if b.c[q] >= level_floor and rev_bar(b, q):
            return q, float(b.h[q]) * 1.0025, float(min(b.l[q0:q + 1])) - 0.5 * float(b.atr14[q])
    return None

out = {"bos": [], "ob": [], "sw": [], "pb": [], "fvgf": [], "sbb": []}
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    yr = lambda t: int(str(b.date[t])[:4])
    # ---------------- BOS retest: every confirmed 5-5 swing high and its first qualifying break
    seen = set()
    for t in range(262, b.n - 26):
        if not tv[t] >= 50: continue
        B = P.last("swing", "high", t)
        if B is None or B in seen or P.confirmed_at("swing", B) < t - 30: continue
        sh = float(b.h[B])
        if not (b.c[t] > sh and all(b.c[j] <= sh for j in range(B + 6, t))) or t < B + 6: continue
        seen.add(B); k = t; a = float(b.atr14[k]); vr = vol_ratio(b, k)
        if not (vr is not None and vr >= 1.2 and close_top(b, k, 0.30) and b.c[k] > b.sma50[k]): continue
        r = {"date": str(b.date[k]), "y": yr(k)}
        cur = next((q for q in range(k + 1, min(k + 6, b.n)) if b.l[q] <= sh * 1.01), None)      # live: first touch within 5 sessions of the break
        z = next((q for q in range(k + 1, min(k + 21, b.n - 1)) if b.l[q] <= sh + 0.5 * a), None)  # ATR zone, 20 sessions
        fail = next((q for q in range(k + 1, min(k + 21, b.n)) if b.c[q] < sh - 0.5 * a), None)
        r.update(touch_day=(z - k) if z else None, touch_1pct_live=cur is not None, failed=fail is not None and (z is None or fail <= z))
        if cur is not None:
            aq = float(b.atr14[cur])
            r.update(cur_rev=rev_bar(b, cur), cur_close_above=bool(b.c[cur] > sh), cur_lower=bool(any(b.l[j] < b.l[cur] for j in range(cur + 1, min(cur + 4, b.n)))),
                     cur_R=proxy(b, cur, float(b.h[cur]) * 1.0025, float(b.l[cur]) - 0.5 * aq))
        if z is not None:
            cf = confirm(b, z, sh - 0.5 * a, sh - 0.25 * a)
            if cf: r.update(alt_R=proxy(b, cf[0], cf[1], cf[2]), alt_risk=100 * (cf[1] - cf[2]) / cf[1])
        out["bos"].append(r)
    # ---------------- Order block: every block with displacement + BOS (live find_ob)
    seenob = set()
    for t in range(262, b.n - 26):
        if not tv[t] >= 50: continue
        f = OBm.find_ob(b, t)
        if f is None or f[0] in seenob: continue
        B, e, ih = f
        prev = [int(k) for k in P.usable("swing", "high", B) if k < B]
        if not prev or not ih > float(b.h[prev[-1]]): continue
        seenob.add(B); lo, hi = float(b.l[B]), float(b.h[B]); a = float(b.atr14[B]); inv = lo - 0.5 * a
        q = next((j for j in range(e + 1, min(B + 21, b.n - 1)) if b.l[j] <= hi), None)
        if q is None: continue
        if any(b.c[j] < inv for j in range(e + 1, q)): continue
        fvg = any(b.l[j + 1] > b.h[j - 1] for j in range(B + 1, e + 1))
        imp_vol = max((vol_ratio(b, j) or 0) for j in range(B + 1, e + 1))
        vrb = vol_ratio(b, B)
        r = {"date": str(b.date[q]), "y": yr(q), "rev": rev_bar(b, q), "red": bool(b.c[q] < b.o[q]), "fvg": fvg, "imp_vol15": imp_vol >= 1.5, "ob_vol12": bool(vrb is not None and vrb >= 1.2),
             "deeper_mid": bool(any(b.l[j] < (lo + hi) / 2 for j in range(q, min(q + 4, b.n)))), "through": bool(any(b.l[j] < lo for j in range(q, min(q + 4, b.n)))),
             "risk": 100 * (b.h[q] * 1.0025 - inv) / (b.h[q] * 1.0025), "cur_R": proxy(b, q, float(b.h[q]) * 1.0025, inv)}
        cf = confirm(b, q, inv, lo)
        if cf: r.update(alt_R=proxy(b, cf[0], cf[1], inv))
        out["ob"].append(r)
    # ---------------- Liquidity sweep: the live module's armed bars
    from surge_setup_v2 import liquidity_sweep as LS
    last = -99
    for t in range(262, b.n - 26):
        if not tv[t] >= 50 or t - last < 10: continue
        c = LS.evaluate(b, t, P)
        if not c or c.get("stage") != "ARMED": continue
        last = t; s_ = c["sweep_bar"]; sl = c["level"]; a = float(b.atr14[t])
        ih = P.last("internal", "high", t, before=s_)
        mss_lvl = float(b.h[ih]) if ih is not None else None
        st2 = bool(fin(b.sma150[t], b.sma150[t - 20]) and b.sma150[t] > b.sma150[t - 20] and b.c[t] > b.sma150[t])
        lows = [int(j) for j in P.usable("swing", "low", t) if j < s_ and j >= s_ - 60]
        equal = sum(1 for j in lows if abs(b.l[j] - sl) <= 0.25 * a) >= 2
        low40 = bool(sl <= float(np.min(b.l[max(0, s_ - 40):s_])) + 1e-9)
        r = {"date": str(b.date[t]), "y": yr(t), "stage2": st2, "above_rising50": bool(b.c[t] > b.sma50[t] and b.sma50[t] > b.sma50[t - 10]), "equal_lows": equal, "low40": low40,
             "risk": 100 * (c["entry"] - c["stop"]) / c["entry"], "cur_R": proxy(b, t, c["entry"], c["stop"])}
        if mss_lvl is not None:
            m = next((q for q in range(t, min(t + 6, b.n - 1)) if b.c[q] > mss_lvl), None)
            r["mss_within5"] = m is not None
            if m is not None: r["mss_R"] = proxy(b, m, float(b.h[m]) * 1.0025, c["stop"])
        out["sw"].append(r)
    # ---------------- Zone pullback v2: the live module's armed bars
    last = -99
    for t in range(262, b.n - 26):
        if not tv[t] >= 50 or t - last < 10: continue
        c = PB.evaluate_zone(b, t, P, None, PB.V2)
        if not c or c.get("stage") != "ARMED": continue
        last = t; a = float(b.atr14[t]); H = c["swing_high"]; L = c["leg"][0]
        sup = PB.supports(b, t, P, L, H, 0, t, True)
        iv = sorted((max(L, v - 0.5 * a), min(H, v + 0.5 * a)) for v, _n in sup)
        cov, cur = 0.0, None
        for x0, x1 in iv:
            if cur is None or x0 > cur[1]:
                if cur: cov += cur[1] - cur[0]
                cur = [x0, x1]
            else: cur[1] = max(cur[1], x1)
        if cur: cov += cur[1] - cur[0]
        out["pb"].append({"date": str(b.date[t]), "y": yr(t), "n_sup": len(sup), "coverage": cov / (H - L) if H > L else np.nan, "confluence": c.get("confluence"),
                          "reversal": c.get("reversal"), "depth": c["checks"]["depth"], "risk": 100 * (c["entry"] - c["stop"]) / c["entry"], "cur_R": proxy(b, t, c["entry"], c["stop"])})
    # ---------------- Breakout + FVG pullback funnel (live helpers)
    hh15 = pd.Series(b.h).rolling(15).max().shift(1).values
    for k in range(262, b.n - 16):
        if not (tv[k] >= 50 and b.c[k] > hh15[k] * 0.98): continue
        vr = vol_ratio(b, k)
        if vr is None or vr < 1.5 or not close_top(b, k, 0.25): continue
        base = BP.base_before(b, k)
        if base is None or not (b.c[k] > base[0] and b.c[k - 1] <= base[0]): continue
        g = BF.breakout_gap(b, k)
        r = {"y": yr(k), "gap": g is not None}
        if g is not None:
            j3, glo, ghi = g; mid = (glo + ghi) / 2
            fill = next((q for q in range(j3 + 1, min(k + 16, b.n)) if b.l[q] <= mid), None)
            r["fill50"] = fill is not None
            r["entered_gap"] = any(b.l[q] <= ghi for q in range(j3 + 1, min(k + 16, b.n)))
        out["fvgf"].append(r)
    # ---------------- Swing base breakout: live candidate, one per pivot
    seenp = set()
    for t in range(262, b.n - 26):
        if not tv[t] >= 50: continue
        c = SF.candidate(b, t, P, "medium", {})
        if c.get("stage") != "ARMED": continue
        bs = c["base"]
        if bs["pivot_bar"] in seenp: continue
        seenp.add(bs["pivot_bar"]); pv = bs["pivot"]; pb_ = bs["pivot_bar"]
        pre = float(np.min(b.l[max(0, pb_ - 126):pb_])) if pb_ > 10 else np.nan
        lows = [int(j) for j in P.usable("internal", "low", t) if pb_ < j <= t]
        hc = float(np.max(b.h[lows[-1]:t + 1])) if lows else np.nan                     # the last contraction's high (handle high)
        fillday = next((q for q in range(t + 1, min(t + 6, b.n)) if b.h[q] >= c["entry"]), None)
        out["sbb"].append({"date": str(b.date[t]), "y": yr(t), "status": bs["status"], "prior_adv": pv / pre - 1 if pre and pre > 0 else np.nan, "depth": bs["depth"],
                           "length": bs["length"], "tight": bs["tightening"], "dry": bs["dry_up"], "close_vs_piv": b.c[t] / pv - 1,
                           "handle_below_piv_atr": (pv - hc) / float(b.atr14[t]) if fin(hc) else np.nan,
                           "risk": 100 * (c["entry"] - c["stop"]) / c["entry"], "bo_vol": float(b.relvol[fillday]) if fillday is not None and fin(b.relvol[fillday]) else np.nan,
                           "cur_R": proxy(b, t, c["entry"], c["stop"], valid=5)})
pickle.dump(out, open(f"/home/claude/r189/diag_{part}.pkl", "wb")); print("done", part, {k: len(v) for k, v in out.items()})

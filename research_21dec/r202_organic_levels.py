"""R-202 (owner, 29 Dec 2026: "I am not in favour of a manufactured target, same with the stop losses. Target should be based on the structure, price action,
technicals ... adopt organic targets / SLs. Perform the research accordingly"). Research only, no live change.

Same harness and signals as R-201 (live rules, live gates, live fills; csv_clean to 28 Dec 2026). No level is chosen, moved or filtered by its R multiple.

A. ORGANIC TARGETS. Per trade, every structural / technical level above the fill (no distance floor, no spacing rule):
   supply: confirmed 5-5 swing highs above the fill (up to five, nearest first), the 52-week high, the all-time high in the data;
   pattern / technical projections: the base measured move (find_base), the setup's own measured move, AB=CD, the 1.272 / 1.618 extensions of the real leg,
   weekly and monthly Fib pivot R1-R3.
   Per level: reached within the setup's horizon, sessions to reach, and the RESPECT TEST: at the first touch, does price turn there?
     rejected = within 10 bars of the touch the low reaches level - 1 ATR before the high reaches level + 1 ATR; broken = the reverse; else undecided.
   Placebo: for every touched real level, a level at a random price between the fill and the highest high of the 60 bars after the fill (so equally touched),
   at least 0.5 ATR from every real level, scored the same way. A real target must be rejected more often than the placebo.

B. ORGANIC STOPS (same fills, one exit rule for all: the organic swing-low trail of C, time stop at the horizon only if the close is below the fill):
   S_live  structure - 0.5 ATR (base breakout: - 1.25 ATR)       [today]
   S_tick  just under the structure low (x 0.999)
   S_q     structure - 0.25 ATR
   S_atr   entry - 2 ATR (a manufactured stop, as the control)
   structure = the live stop + 0.5 ATR (+ 1.25 ATR for the base breakout: its base contraction low), i.e. the setup's own invalidation low.
   Measured in % of price (net of 0.5 % cost), so no stop looks better just by changing the size of R; stop-out rate; shake-outs (stopped, then a close above
   the fill within 10 bars).

C. ORGANIC TRAILING (initial stop = today's):
   T_ladder today's R ladder (rungs at +2 / +3 / +5 / +10 / +20R);
   T_swing3 stop raised to just under each new confirmed 3-3 swing low above it, from the first bar;
   T_swing5 the same with 5-5 swing lows;
   T_ema20  exit at the close of the first daily close under the 20-day EMA once the trade has closed above the fill;
   time stop for the organic trails: at the horizon, exit at the close if it is below the fill.
"""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/eng")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, swing_family as SF
from surge_setup_v2 import bos_retest, order_block, liquidity_sweep, pullback, wyckoff_acc, bo_fvg
from surge_setup_v2.pullback import fib_pivots
from surge_setup_v2.definitions import SPEC, CHASE_MAX, extension
from surge_setup_v2.pivot_detector import Pivots, pivots as raw_pivots
from surge_setup_v2.orchestrator import chase_ok
MOD = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, pullback, wyckoff_acc, bo_fvg)}
SMART = {"BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "BO_FVG"}
GATE_REJECTS = {"rr_below_min_structural", "risk_over_limit_structure_too_far", "bad_levels", "chase"}
SH, SVALID, SCOOL = 40, 5, 10
COST = 0.005
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
rng = np.random.default_rng(part + 11)


def levels_above(b, P, t, c, proj, fill):
    out = []
    sh = [int(j) for j in P.usable("swing", "high", t) if b.h[j] > fill]
    sh = sorted(set(round(float(b.h[j]), 4) for j in sh))[:5]
    out += [("swing_high", p) for p in sh]
    w52 = float(np.max(b.h[max(0, t - 251):t + 1])); ath = float(np.max(b.h[:t + 1]))
    if w52 > fill: out.append(("high_52w", w52))
    if ath > fill and abs(ath - w52) > 1e-9: out.append(("ath", ath))
    for p, l in (proj or []):
        if "measured move of the base" in l: out.append(("base_mm", float(p)))
    if c.get("t1_struct") is not None and "measured" in (c.get("t1_name") or "") and float(c["t1_struct"]) > fill:
        out.append(("setup_mm", float(c["t1_struct"])))
    leg = c.get("leg")
    if leg and leg[0] is not None and leg[1] is not None and leg[1] > leg[0]:
        L, H = float(leg[0]), float(leg[1])
        for e, nm in ((1.272, "ext_1272"), (1.618, "ext_1618")):
            out.append((nm, extension(L, H, e)))
        low10 = float(np.min(b.l[max(0, t - 10):t + 1]))
        if low10 < H: out.append(("abcd", low10 + (H - L)))
    for per, nm in (("week", "wk"), ("month", "mo")):
        fp = fib_pivots(b, t, per, True)
        if fp:
            for r in ("R1", "R2", "R3"): out.append((f"{nm}_{r}", float(fp[r])))
    return [(n, p) for n, p in out if np.isfinite(p) and p > fill]


def respect(b, k, level, atr, look=10):
    """First touch after the fill bar k (within 60 bars); then rejected / broken / undecided within `look` bars."""
    end = min(b.n, k + 61)
    hit = np.where(b.h[k + 1:end] >= level)[0]
    if not len(hit): return None, None
    q = k + 1 + int(hit[0])
    for j in range(q, min(b.n, q + look + 1)):
        up = b.h[j] >= level + atr; dn = b.l[j] <= level - atr
        if j == q: dn = b.c[j] <= level - atr                                            # the touch bar: judge by its close
        if up and not dn: return q - k, "broken"
        if dn: return q - k, "rejected"
    return q - k, "undecided"


def run_exit(b, k, fill, stop0, H, mode, R_live=None):
    """Exit simulation from fill bar k. Returns (pct_net, exit_reason, held, shakeout)."""
    if b.c[k] < stop0:
        return (b.c[k] / fill - 1) - COST, "fill_day", 0, False
    if mode == "ladder":
        row = {"fill_price": fill, "stop0": stop0, "stop_now": stop0, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": None, "t2": None}
        for q in range(k + 1, b.n):
            ch = X.step(row, b, q); row.update(ch)
            if ch.get("state") == "CLOSED":
                px = ch["exit_price"]; sh = ch["exit_reason"] in ("stop", "stop_gap") and bool(np.any(b.c[q + 1:q + 11] > fill))
                return px / fill - 1 - COST, ch["exit_reason"], ch["sessions_held"], sh
        return b.c[-1] / fill - 1 - COST, "open_at_end", b.n - 1 - k, False
    stop = stop0; closed_above = False
    lows3 = raw_pivots(b.l, 3, "low", True); lows5 = raw_pivots(b.l, 5, "low", True)
    for q in range(k + 1, b.n):
        o, h, l, c = b.o[q], b.h[q], b.l[q], b.c[q]
        if o <= stop or l <= stop:
            px = o if o <= stop else stop
            why = "stop" if stop <= stop0 + 1e-9 else "trail"
            sh = why == "stop" and bool(np.any(b.c[q + 1:q + 11] > fill))
            return px / fill - 1 - COST, why, q - k, sh
        if c > fill: closed_above = True
        if mode == "ema20" and closed_above and q > k + 1 and np.isfinite(b.ema20[q]) and c < b.ema20[q]:
            return c / fill - 1 - COST, "ema20_close", q - k, False
        if q - k >= H and c < fill:
            return c / fill - 1 - COST, "time_stop", q - k, False
        if mode in ("swing3", "swing5"):
            arr, n = (lows3, 3) if mode == "swing3" else (lows5, 5)
            conf = arr[(arr + n <= q) & (arr > k)]
            if len(conf):
                cand = float(b.l[conf[-1]]) * 0.999
                if cand > stop: stop = cand
    return b.c[-1] / fill - 1 - COST, "open_at_end", b.n - 1 - k, False


def analyse(name, b, P, t, c, proj, k, fill, stop, H):
    atr = float(b.atr14[t]) if np.isfinite(b.atr14[t]) else 0.0
    if atr <= 0: return None
    lv = levels_above(b, P, t, c, proj, fill)
    tg = []
    for nm, p in lv:
        reach = np.where(b.h[k + 1:min(b.n, k + 1 + H)] >= p)[0]
        sess, res = respect(b, k, p, atr)
        tg.append((nm, (p / fill - 1) * 100, (p - fill) / atr, int(reach[0]) + 1 if len(reach) else None, res))
    # placebo levels
    hh = float(np.max(b.h[k + 1:min(b.n, k + 61)])) if k + 1 < b.n else fill
    pl = []
    reals = [p for _, p in lv]
    for _ in range(sum(1 for x in tg if x[4] is not None)):
        for _try in range(20):
            p = float(rng.uniform(fill, hh)) if hh > fill else None
            if p is None: break
            if all(abs(p - r) >= 0.5 * atr for r in reals):
                pl.append(((p - fill) / atr, respect(b, k, p, atr)[1])); break
    struct = stop + (1.25 if name == "SW_BASE_BREAKOUT" else 0.5) * atr
    stops = {"S_live": stop, "S_tick": struct * 0.999, "S_q": struct - 0.25 * atr, "S_atr": fill - 2 * atr}
    sres = {}
    for sn, sv in stops.items():
        if not (sv < fill):
            sres[sn] = None; continue
        sres[sn] = run_exit(b, k, fill, sv, H, "swing3") + ((fill - sv) / fill * 100,)
    tres = {m: run_exit(b, k, fill, stop, H, m) for m in ("ladder", "swing3", "swing5", "ema20")}
    return {"atr_pct": atr / fill * 100, "risk_pct": (fill - stop) / fill * 100, "targets": tg, "placebo": pl, "stops": sres, "trails": tres}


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
        r = analyse(name, b, P, t, c, proj, k, fill, st, H)
        return r if r else {"rejected": "no_atr"}
    return {"rejected": "not_triggered"}


def trade_sw(b, c, P, t):
    entry, stop = float(c["entry"]), float(c["stop"])
    if entry > float(c["close"]) * CHASE_MAX: return {"rejected": "chase"}
    pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [])
    lv = U.levels(entry, stop, SH, SF.MIN_RR, pool, c.get("leg"), proj)
    if "reject" in lv: return {"rejected": lv["reject"]}
    for k in range(t + 1, min(t + 1 + SVALID, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        va = b.vavg50[k]
        if b.h[k] >= entry and np.isfinite(va) and b.v[k] >= SF.VOL_CONFIRM * va:
            fill = max(float(b.o[k]), entry)
            r = analyse("SW_BASE_BREAKOUT", b, P, t, c, proj, k, fill, stop, SH)
            return r if r else {"rejected": "no_atr"}
    return {"rejected": "not_triggered"}


out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    if not hasattr(b, "ema20"):
        c_ = pd.Series(b.c); b.ema20 = c_.ewm(span=20, adjust=False).mean().values
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    last = {k: -999 for k in list(MOD) + ["SW_BASE_BREAKOUT"]}
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0): continue
        for name, m in MOD.items():
            if t - last[name] < SPEC[name]["cool"]: continue
            try: c = m.evaluate(b, t, P, None)
            except Exception: continue
            if not c or c.get("stage") != "ARMED": continue
            res = trade(name, b, c, P, t)
            if res.get("rejected") not in GATE_REJECTS: last[name] = t
            if "targets" in res:
                out.append({"symbol": s, "date": str(b.date[t])[:10], "setup": name, **res})
        if t - last["SW_BASE_BREAKOUT"] >= SCOOL:
            try: c = SF.candidate(b, t, P, "near", {})
            except Exception: c = {}
            if c.get("stage") == "ARMED":
                res = trade_sw(b, c, P, t)
                if res.get("rejected") not in GATE_REJECTS: last["SW_BASE_BREAKOUT"] = t
                if "targets" in res:
                    out.append({"symbol": s, "date": str(b.date[t])[:10], "setup": "SW_BASE_BREAKOUT", **res})
    if i % 40 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r201/o_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

"""R-201 replay (owner approved 29 Dec 2026 ~10:20 IST, research only, no live change): computed targets for every signal, and the trailing stop.

Harness: the R-190c live-cooldown replay with today's live rules - SURGE_UNIFIED=on, SURGE_U_TARGETS=v2, SURGE_PULLBACK_ZONE=v2,
SURGE_SETUP_FIX=BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT; BO_PULLBACK left out (watch-only live). Seven live setups + the Swing base breakout (pace stand-in: fills on
the day high only on a >= 1.4x 50-day volume day). Levels v2, chase rule, gap > 3 % = no entry, smart-money setups fill on a daily close at or above the buy-stop,
ladder exit (exits.step), 0.5 % cost, universe 20-day median traded value >= Rs 50 crore. Data csv_clean Dec 2018 - 28 Dec 2026 (rebuilt 29 Dec from swing.ohlcv_daily,
adjusted prices), survivor-only.

Per filled trade it records:
  candidate targets (price, only when at least 0.25 ATR above the fill): supply T1 (when not open air), base measured move (projection pool), the setup leg's high,
  its 1.272 / 1.618 / 2.618 extensions, AB=CD (leg length added to the lowest low of the 10 bars to the signal), weekly and monthly Fib pivot R1 / R2 / R3
  (previous completed period, known at the signal bar);
  for each: reached before the live-ladder exit, and sessions to reach;
  the proposed T1 / T2 / T3 (supply first, else the ascending union of the projections, each at least 0.5R above the previous);
  exit variants on the same fill: base (live ladder), p33 (a third sold at the first candidate at or beyond 1.5R, rest on the ladder), be1 (stop to the fill at +1R,
  then the ladder), be15 (stop to the fill at +1.5R, then the ladder).
"""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT", "SURGE_U_ORGANIC": "on"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, swing_family as SF
from surge_setup_v2 import bos_retest, order_block, liquidity_sweep, pullback, wyckoff_acc, bo_fvg
from surge_setup_v2.pullback import fib_pivots
from surge_setup_v2.definitions import SPEC, CHASE_MAX, extension
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.orchestrator import chase_ok
MOD = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, pullback, wyckoff_acc, bo_fvg)}
SMART = {"BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "BO_FVG"}
GATE_REJECTS = {"rr_below_min_structural", "risk_over_limit_structure_too_far", "bad_levels", "chase"}
SH, SVALID, SCOOL = 40, 5, 10
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]


def candidates(b, t, c, lv, proj, fill, atr):
    """R-203: structure only. supply = every confirmed swing high / 52-week high above; base_mm; leg measured move from the pullback low (100 % and Bulkowski's 60 %);
    channel = the line through the last two rising swing lows, drawn parallel through the highest high between / after them, read at the signal bar; pivots."""
    out = {}
    pool = U.structural_levels(b, PIV, t, fill)
    for n, (p, l) in enumerate(pool[:3]): out[f"supply{n+1}"] = float(p)
    for p, l in (proj or []):
        if "measured move" in l and "base_mm" not in out: out["base_mm"] = float(p)
    leg = c.get("leg")
    if leg and leg[0] is not None and leg[1] is not None and leg[1] > leg[0]:
        L, H = float(leg[0]), float(leg[1])
        ks = [k for k in range(max(0, t - 120), t + 1) if abs(b.h[k] - H) <= 1e-6 * H]
        if ks and ks[-1] < t:
            C = float(np.min(b.l[ks[-1] + 1:t + 1]))
            if L < C < H:
                out["leg60"] = C + 0.6 * (H - L); out["leg100"] = C + (H - L); out["leg162"] = C + 1.618 * (H - L)
        out["ext_1272"] = extension(L, H, 1.272); out["ext_1618"] = extension(L, H, 1.618)
    lows = [int(k) for k in PIV.usable("swing", "low", t) if k > t - 150]
    if len(lows) >= 2 and b.l[lows[-1]] > b.l[lows[-2]]:
        a, z = lows[-2], lows[-1]; m = (b.l[z] - b.l[a]) / (z - a)
        off = max(b.h[k] - (b.l[a] + m * (k - a)) for k in range(a, t + 1))
        out["channel"] = float(b.l[a] + m * (t - a) + off)
    for per, nm in (("week", "wk"), ("month", "mo")):
        fp = fib_pivots(b, t, per, True)
        if fp:
            for r in ("R1", "R2", "R3"): out[f"{nm}_{r}"] = float(fp[r])
    floor = fill + 0.25 * atr
    return {k: v for k, v in out.items() if np.isfinite(v) and v >= floor}


def turn(b, k, p, atr, w=60, m=1.5):
    """After the first touch of p within w bars: 1 = fell m ATR under it before going m ATR over it, 0 = the other way, None = never touched / undecided."""
    q = next((x for x in range(k + 1, min(b.n, k + 1 + w)) if b.h[x] >= p), None)
    if q is None: return None
    for x in range(q, min(b.n, q + 40)):
        up, dn = b.h[x] >= p + m * atr, (b.l[x] <= p - m * atr and x > q)
        if up and dn: return None
        if up: return 0
        if dn: return 1
    return None


def ladder(b, k, fill, st, H, be_at=None):
    """The live ladder from fill bar k; be_at: move the stop to the fill once max R reaches it. Returns (net_r, gross_r, exit, held, exit_bar, max_r)."""
    R = fill - st
    if b.c[k] < st:
        g = (float(b.c[k]) - fill) / R
        return X.net_r(g, fill, R), g, "fill_day", 0, k, 0.0
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": None, "t2": None}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED":
            return ch["net_r"], ch["realized_r"], ch["exit_reason"], ch["sessions_held"], q, ch["max_r"]
        if be_at is not None and row["max_r"] >= be_at and row["stop_now"] < fill:
            row["stop_now"] = fill
    g = (float(b.c[b.n - 1]) - fill) / R
    return X.net_r(g, fill, R), g, "open_at_end", row["sessions_held"], b.n - 1, row["max_r"]


def first_reach(b, k, last, price, stop_path_ok=True):
    """First bar after the fill bar (to `last` inclusive) whose high reaches price; None if never."""
    hs = b.h[k + 1:last + 1]
    idx = np.where(hs >= price)[0]
    return int(idx[0]) + 1 if len(idx) else None


def walk(b, k, fill, st, H, lv, cand, t):
    R = fill - st
    if R <= 0:
        return {"rejected": "bad_R"}
    atr = float(b.atr14[t]) if np.isfinite(b.atr14[t]) else 0.0
    base = ladder(b, k, fill, st, H)
    net, gross, ex, held, xb, mx = base
    reach = {}
    for nm, p in cand.items():
        q = first_reach(b, k, xb, p)
        if q is not None and ex in ("stop", "stop_gap", "trail", "trail_gap") and q + k == xb and b.l[xb] <= st:
            q = None                                                                     # same bar as the initial-stop exit: assume the stop came first
        reach[nm] = q
    # proposed ladder: supply first, else ascending projections, each >= 0.5R above the previous
    order = sorted(cand.items(), key=lambda kv: kv[1])
    tl = []
    if "supply1" in cand:
        tl.append(("supply1", cand["supply1"]))
    for nm, p in order:
        if nm == "supply1":
            continue
        if not tl or p >= tl[-1][1] + 0.5 * R:
            if tl and p <= tl[-1][1]:
                continue
            tl.append((nm, p))
        if len(tl) == 3:
            break
    prop = {f"T{i + 1}": (nm, p, (p - fill) / R, reach.get(nm)) for i, (nm, p) in enumerate(tl)}
    # p33: a third at the first candidate at or beyond 1.5R
    far = [(p, nm) for nm, p in cand.items() if p >= fill + 1.5 * R]
    p33 = net
    if far:
        p_, nm_ = min(far)
        if reach.get(nm_) is not None:
            p33 = (2 / 3) * gross + (1 / 3) * (p_ - fill) / R - X.COST_FRAC * fill / R
    be1 = ladder(b, k, fill, st, H, 1.0)[0]
    be15 = ladder(b, k, fill, st, H, 1.5)[0]
    return {"lv": [((float(lv[x]) - fill) / R, 100 * (float(lv[x]) / fill - 1), first_reach(b, k, xb, float(lv[x])), first_reach(b, k, min(b.n - 1, k + H), float(lv[x])), lv.get(x + "_rule")) if lv.get(x) is not None else None for x in ("t1", "t2")], "net_r": net, "gross_r": gross, "exit": ex, "held": held, "max_r": mx, "open_air": bool(lv.get("open_air")), "R_pct": 100 * R / fill,
            "atr_R": atr / R if R > 0 else None, "atr": atr, "fill": fill, "turn": {nm: [turn(b, k, p + d * atr, atr) if p + d * atr > fill + 0.25 * atr else None for d in (0, -1.0, 1.0, -2.0, 2.0)] for nm, p in cand.items()}, "cand": {nm: (p - fill) / R for nm, p in cand.items()}, "reach": reach, "prop": prop,
            "p33": p33, "be1": be1, "be15": be15}


def trade(name, b, c, P, t):
    H, VALID, MINRR = SPEC[name]["h"], SPEC[name]["valid"], SPEC[name]["min_rr"]
    own = [(c["t1_struct"], c.get("t1_name") or "setup structural target")] if c.get("t1_struct") is not None else []
    pool, proj = U.target_pools(b, P, t, c["entry"], own, leg=c.get("leg"))
    lv = U.levels(c["entry"], c["stop"], H, MINRR, pool, c.get("leg"), proj, U.zone_gap(b, t))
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
        atr = float(b.atr14[t]) if np.isfinite(b.atr14[t]) else 0.0
        return walk(b, k, fill, st, H, lv, candidates(b, t, c, lv, proj, fill, atr), t)
    return {"rejected": "not_triggered"}


def trade_sw(b, c, P, t):
    entry, stop = float(c["entry"]), float(c["stop"])
    if entry > float(c["close"]) * CHASE_MAX: return {"rejected": "chase"}
    pool, proj = U.target_pools(b, P, t, entry, [(c.get("t1_struct"), c.get("t1_name"))] if c.get("t1_struct") is not None else [], leg=c.get("leg"))
    lv = U.levels(entry, stop, SH, SF.MIN_RR, pool, c.get("leg"), proj, U.zone_gap(b, t))
    if "reject" in lv: return {"rejected": lv["reject"]}
    for k in range(t + 1, min(t + 1 + SVALID, b.n)):
        if b.o[k] > entry * 1.03: return {"rejected": "gap_over_3pct"}
        va = b.vavg50[k]
        if b.h[k] >= entry and np.isfinite(va) and b.v[k] >= SF.VOL_CONFIRM * va:
            fill = max(float(b.o[k]), entry)
            atr = float(b.atr14[t]) if np.isfinite(b.atr14[t]) else 0.0
            return walk(b, k, fill, stop, SH, lv, candidates(b, t, c, lv, proj, fill, atr), t)
    return {"rejected": "not_triggered"}


out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); PIV = P; tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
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
            if "net_r" in res:
                out.append({"symbol": s, "date": str(b.date[t])[:10], "setup": name, **res})
        if t - last["SW_BASE_BREAKOUT"] >= SCOOL:
            try: c = SF.candidate(b, t, P, "near", {})
            except Exception: c = {}
            if c.get("stage") == "ARMED":
                res = trade_sw(b, c, P, t)
                if res.get("rejected") not in GATE_REJECTS: last["SW_BASE_BREAKOUT"] = t
                if "net_r" in res:
                    out.append({"symbol": s, "date": str(b.date[t])[:10], "setup": "SW_BASE_BREAKOUT", **res})
    if i % 20 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
os.makedirs("/home/claude/r203", exist_ok=True)
pickle.dump(out, open(f"/home/claude/r203/f_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

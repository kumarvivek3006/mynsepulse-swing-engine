"""r134_gate_test.py — the pre-registered sequential-gate test (r134_prereg_23dec.md). Usage: python3 r134_gate_test.py csv_dir out.pkl"""
import pickle, sys, time
from collections import Counter
import numpy as np
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_v3_csv as CV                                                           # noqa: E402
import surge_detectors as D                                                         # noqa: E402
import surge_gates as G                                                             # noqa: E402
import surge_taxonomy as TX                                                         # noqa: E402
from e2_core import ema                                                             # noqa: E402

COST = 0.005
RNG = np.random.default_rng(134)
MIN_J = 252


def simulate(b, k0, e, stop, m1, sp, event, at_open):
    r = e - stop
    t1, t2 = e + m1 * r, (e + 3 * r if m1 < 3 else None)
    if not hasattr(b, "_e10"): b._e10 = ema(b.c, 10)
    tr = b._e10 if event else b.ema20
    end = k0 + sp["natural_horizon"]
    if end > b.n - 2: return None
    pos, got, cur, hit, ext, mfe = 1.0, 0.0, stop, False, False, 0.0
    for k in range(k0, end + 1):
        if b.l[k] <= cur:
            px = min(float(b.o[k]), cur) if (k > k0 or at_open) else cur
            return _r(got + pos * (px - e) / r, e, r, "be_stop" if hit else "stop", k - k0, hit, mfe)
        mfe = max(mfe, (b.h[k] - e) / r)
        if not hit and b.h[k] >= t1 and (k > k0 or at_open):
            hit, pos, cur = True, 0.5, e; got = 0.5 * (max(t1, float(b.o[k])) - e) / r
        if hit and (t2 is None or event or b.h[k] >= t2): ext = True
        c = float(b.c[k])
        why = "trail" if ext and c < tr[k] else "time" if (k - k0 >= sp["time_stop"] and not hit and (c - e) / r < 1.0) else "max_hold" if k == end else None
        if why: return _r(got + pos * (float(b.o[k + 1]) - e) / r, e, r, why, k - k0, hit, mfe)


def _r(x, e, r, why, hold, hit, mfe):
    return {"r": x - COST * e / r, "exit": why, "hold": hold, "t1": hit, "mfe": mfe}


POPS = {"setup_only": (), "+regime": (1,), "+sector": (1, 2), "+structure": (1, 2, 3), "FULL": (1, 2, 3, 5), "no_regime": (2, 3, 5), "no_sector": (1, 3, 5), "no_structure": (1, 2, 5), "no_weekly": (1, 2, 3)}


def fill(b, j, x):
    """(bar, price, at_open) of the entry or None."""
    if x["setup"] in G.CLOSE_ENTRY:
        return (j + 1, float(b.o[j + 1]), True) if j + 1 < b.n else None
    for k in range(j + 1, min(j + G.SPEC[x["setup"]]["order_valid"], b.n - 1) + 1):
        if b.l[k] <= x["stop"] and b.h[k] < x["entry"]: return None                 # broke the stop before filling: cancelled
        if b.h[k] >= x["entry"]:
            e = max(x["entry"], float(b.o[k]))
            return None if x["max_fill"] and e > x["max_fill"] else (k, e, float(b.o[k]) >= x["entry"])
    return None


def run(ctx, sector_gate=True, base_rows=None):
    g = G.Gates(ctx, sector_gate)
    syms = [s for s in ctx.panels.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 300]
    B = {s: ctx.bars(s) for s in syms}
    trades, passes, fires = {}, Counter(), Counter()
    sig_days = {}
    for s in syms:
        b = B[s]; pats = G.patterns(b); armed = {}; busy = {(p, q): -1 for p in POPS for q in ("extend", "strict")}
        for j in range(MIN_J, b.n - 1):
            i = g.row.get(b.date[j])
            if i is None or not (b.turnover20_cr[j] >= D.MIN_TURNOVER_CR): continue
            a1, a2, a5 = g.regime(i), g.sector(s, i), g.weekly(s, i)
            a3 = g.structure(s, b, j, i)
            passes["days"] += 1; passes["g1"] += a1; passes["g2"] += a2; passes["g3"] += a3; passes["g5"] += a5
            passes["c12"] += a1 and a2; passes["c123"] += a1 and a2 and a3; passes["c1235"] += a1 and a2 and a3 and a5
            xs = G.setups_at(b, j, pats, armed)
            passes["g46"] += bool(xs); passes["c_all"] += bool(xs) and a1 and a2 and a3 and a5
            for pop, need in POPS.items():
                for rule in ("extend", "strict"):
                    if j < busy[(pop, rule)]: continue
                    for x in xs:
                        n = x["setup"]
                        if (1 in need and not a1) or (2 in need and not g.sector(s, i, n)) or (3 in need and not (g.structure(s, b, j, i, n) if n == "spring" else a3)) or (5 in need and not a5): continue
                        if rule == "strict" and x["rr"] < G.RR_MIN: continue
                        fires[(pop, rule)] += 1
                        f = fill(b, j, x)
                        if f is None or not f[1] > x["stop"]: continue
                        k0, e, ao = f
                        m1 = max((x["target"] - e) / (e - x["stop"]), G.RR_MIN)
                        key = (s, k0, n)
                        if key not in trades:
                            t = simulate(b, k0, e, x["stop"], m1, G.SPEC[n], n == "event", ao)
                            trades[key] = None if t is None else {**t, "symbol": s, "day": str(b.date[k0]), "setup": n, "m1": m1, "rr": x["rr"], "risk_atr": (e - x["stop"]) / float(b.atr14[j]), "risk_pct": 100 * (e - x["stop"]) / e, "pops": set(), "g1": a1}
                        t = trades[key]
                        if t is None: continue
                        t["pops"].add((pop, rule)); busy[(pop, rule)] = k0 + t["hold"]
                        if pop == "FULL": sig_days.setdefault(t["day"], set()).add(s)
                        break
    T = [t for t in trades.values() if t]
    if base_rows:
        busy = {}
        for r in sorted(base_rows, key=lambda r: (r["day"], -r["size"])):
            b = B.get(r["symbol"])
            if b is None: continue
            j = int(np.searchsorted(b.date, np.datetime64(r["day"])))
            if j >= b.n - 1 or str(b.date[j]) != r["day"] or j < busy.get(r["symbol"], -1): continue
            e = float(b.o[j + 1])
            if not (0 < r["stop"] < e): continue
            sp = {"natural_horizon": 120, "time_stop": 40}
            m1 = max((r["t1"] - e) / (e - r["stop"]), 0.5)
            t = simulate(b, j + 1, e, r["stop"], m1, sp, False, True)
            if t is None: continue
            busy[r["symbol"]] = j + 1 + t["hold"]
            i = g.row.get(b.date[j])
            T.append({**t, "symbol": r["symbol"], "day": str(b.date[j + 1]), "setup": "linear", "m1": m1, "rr": m1, "risk_atr": (e - r["stop"]) / float(b.atr14[j]), "risk_pct": 100 * (e - r["stop"]) / e, "pops": {("LINEAR", "extend")}, "g1": g.regime(i)})
    print("trades", len(T), dict(passes), flush=True)
    byday = {}
    for t in T: byday.setdefault(t["day"], []).append(t)
    IDX = {s: {str(d): j for j, d in enumerate(B[s].date)} for s in syms}
    sec = ctx.panels.sector_of
    for d, ts in sorted(byday.items()):
        pool = []
        for s in syms:
            j = IDX[s].get(d); b = B[s]
            if j is None or j <= MIN_J or not (b.turnover20_cr[j - 1] >= D.MIN_TURNOVER_CR) or not np.isfinite(b.atr_pct[j - 1]): continue
            pool.append((s, j, float(b.atr_pct[j - 1]), float(b.turnover20_cr[j - 1]), bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1])))
        if len(pool) < 30: continue
        at, to = np.array([p[2] for p in pool]), np.array([p[3] for p in pool])
        qa, qt = np.digitize(at, np.quantile(at, (1 / 3, 2 / 3))), np.digitize(to, np.quantile(to, (1 / 3, 2 / 3)))
        pos = {p[0]: n for n, p in enumerate(pool)}
        for t in ts:
            n0 = pos.get(t["symbol"])
            sp = G.SPEC.get(t["setup"], {"natural_horizon": 120, "time_stop": 40})
            for kind in ("matched", "trend", "sector"):
                if kind == "trend": c = [n for n, p in enumerate(pool) if p[4] and p[0] not in sig_days.get(d, ())]
                elif sec.get(t["symbol"]) is None and kind == "sector": c = []
                else:
                    c = [n for n, p in enumerate(pool) if sec.get(p[0]) == sec.get(t["symbol"])]
                    if kind == "matched": c = [n for n in c if n0 is not None and qa[n] == qa[n0] and qt[n] == qt[n0]]
                c = [n for n in c if pool[n][0] != t["symbol"]]
                rs = []
                for q in RNG.permutation(len(c))[:8]:
                    s, j, *_ = pool[c[q]]; b = B[s]; e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e: continue
                    x = simulate(b, j, e, e - r, t["m1"], sp, t["setup"] == "event", True)
                    if x: rs.append(x["r"])
                    if len(rs) == 5: break
                t[kind] = float(np.mean(rs)) if rs else None
    return {"trades": T, "passes": passes, "fires": fires, "regime_days": g.regime_parts.assign(all=g.g1).iloc[MIN_J:].mean().to_dict()}


if __name__ == "__main__":
    t0 = time.time()
    ctx = CV.load_ctx(sys.argv[1])
    rows = []
    for p in ("p0", "p1"):
        for r in pickle.load(open(f"/home/claude/r117run/full_{p}.pkl", "rb")):
            pl = (r.get("v3") or {}).get("plan") or {}
            if r["status"] == "ready" and (r.get("live_size_r") or 0) > 0 and pl.get("live_stop") and pl.get("v3_t1"):
                rows.append({"day": r["day"], "symbol": r["symbol"], "size": r["live_size_r"], "stop": pl["live_stop"], "t1": pl["v3_t1"]})
    print("linear rows", len(rows), flush=True)
    pickle.dump(run(ctx, True, rows), open(sys.argv[2], "wb"))
    print("done", round(time.time() - t0), "s")

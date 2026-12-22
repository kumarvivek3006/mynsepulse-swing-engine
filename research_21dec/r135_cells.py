"""r135_cells.py csv_dir results_dates.json out.pkl — the pre-registered combination cells (r135_prereg_23dec.md). Uses the R-134 code for setups, gates, fills and the base exit."""
import json, pickle, sys
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import r134_gate_test as GT, surge_gates as G, surge_detectors as D, surge_taxonomy as TX, surge_v3_csv as CV      # noqa: E402,E401
RNG = np.random.default_rng(135); MIN_J = 252
EXITS = {"base": None, "11": (1.5, None), "11b_2R": (1.5, 2.0), "11b_3R": (1.5, 3.0), "11b_5R": (1.5, 5.0)}


def sim(b, k0, e, stop, m1, sp, event, ao, ex):
    if ex is None: return GT.simulate(b, k0, e, stop, m1, sp, event, ao)
    r, (h, cap) = e - stop, ex
    t1, t2, end = e + h * r, None if cap is None else e + cap * r, k0 + sp["natural_horizon"]
    if end > b.n - 2: return None
    pos, got, cur, hit, mfe = 1.0, 0.0, stop, False, 0.0
    for k in range(k0, end + 1):
        if b.l[k] <= cur:
            px = min(float(b.o[k]), cur) if (k > k0 or ao) else cur
            return GT._r(got + pos * (px - e) / r, e, r, "be_stop" if hit else "stop", k - k0, hit, mfe)
        mfe = max(mfe, (b.h[k] - e) / r); was = hit
        if not hit and b.h[k] >= t1 and (k > k0 or ao): hit, pos, cur = True, 0.5, e; got = 0.5 * (max(t1, float(b.o[k])) - e) / r
        if hit and t2 is not None and b.h[k] >= t2 and (k > k0 or ao): return GT._r(got + 0.5 * (max(t2, float(b.o[k])) - e) / r, e, r, "target", k - k0, True, mfe)
        c = float(b.c[k]); why = "trail" if hit and c < b.ema20[k] else "time" if (k - k0 >= sp["time_stop"] and not hit and (c - e) / r < 1.0) else "max_hold" if k == end else None
        if why: return GT._r(got + pos * (float(b.o[k + 1]) - e) / r, e, r, why, k - k0, hit, mfe)


def main(csv, rd, out):
    ctx = CV.load_ctx(csv); g = G.Gates(ctx); P = ctx.panels
    res = {s: np.array([f"{x[:4]}-{x[4:6]}-{x[6:]}" for x in v], dtype="datetime64[D]") for s, v in json.load(open(rd)).items()}
    syms = [s for s in P.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 300]; B = {s: ctx.bars(s) for s in syms}
    IDX = {s: {str(d): j for j, d in enumerate(B[s].date)} for s in syms}; sec = P.sector_of
    srank = (P.sector_comp / P.sector_comp.shift(63) - 1.0).rank(axis=1, ascending=False)
    contr = pd.DataFrame({s: pd.Series(np.where(B[s].turnover20_cr >= D.MIN_TURNOVER_CR, B[s].atr_contr20, np.nan), index=pd.DatetimeIndex(B[s].date)) for s in syms}).reindex(P.close.index)
    contr_q = contr.rank(axis=1, pct=True)
    S = []
    for s in syms:
        b = B[s]; pats = G.patterns(b); armed = {}; dates = res.get(s, np.array([], dtype="datetime64[D]"))
        for j in range(MIN_J, b.n - 1):
            i = g.row.get(b.date[j])
            if i is None or not (b.turnover20_cr[j] >= D.MIN_TURNOVER_CR): continue
            for x in G.setups_at(b, j, pats, armed):
                n, q = x["setup"], x["info"]; f = GT.fill(b, j, x)
                if f is None or not f[1] > x["stop"]: continue
                k = f[0]; rs = float(P.rs_pct[s].iloc[i])
                S.append({"symbol": s, "j": j, "sig": str(b.date[j]), "k0": k, "day": str(b.date[k]), "e": f[1], "ao": f[2], "stop": x["stop"], "m1": max((x["target"] - f[1]) / (f[1] - x["stop"]), G.RR_MIN), "setup": n, "atr": float(b.atr14[j]),
                          "g1": g.regime(i), "g2": g.sector(s, i, n), "g3": g.structure(s, b, j, i, n), "g5": g.weekly(s, i), "sec3": bool(sec.get(s) in srank.columns and srank[sec[s]].iloc[i] <= 3), "rs": rs, "contr_q": float(contr_q[s].iloc[i]),
                          "stage": TX.stage(b, j)[0], "info": {a: q.get(a) for a in ("retracement_pct", "undercut_atr", "reclaim_volume_x", "gap_pct", "volume_x", "volume_over_down_day_x")},
                          "earn": bool(len(dates) and (np.isin(b.date[j], dates) or np.isin(b.date[j - 1], dates)))})
    S.sort(key=lambda t: (t["sig"], G.PRECEDENCE.index(t["setup"]), t["symbol"]))
    hist = {"spring": [], "pp": []}                                                     # expanding thresholds: earlier signals only
    for t in S:
        for nm, st, fld, need in (("spring", "spring", "reclaim_volume_x", 20), ("pp", "pocket_pivot", "volume_over_down_day_x", 100)):
            if t["setup"] == st:
                h = [v for d, v in hist[nm] if d < t["sig"]]; v = t["info"][fld]
                t["q"] = None if len(h) < need else "top" if v >= np.quantile(h, 0.75) else "bottom" if v <= np.quantile(h, 0.25) else "mid"
                hist[nm].append((t["sig"], v))
    full = lambda t: t["g1"] and t["g2"] and t["g3"] and t["g5"]
    I = lambda t, k: t["info"].get(k) if t["info"].get(k) is not None else float("nan")
    C = {"a": (lambda t: t["setup"] == "pocket_pivot" and t["sec3"] and t["g1"], "base"), "b": (lambda t: t["setup"] == "breakout" and t["contr_q"] <= .25 and t["rs"] >= 75, "base"),
         "c": (lambda t: t["setup"] == "spring" and t["stage"] == 1 and I(t, "undercut_atr") <= 1 and t.get("q") == "top", "base"), "d": (lambda t: t["setup"] == "pullback" and t["g5"] and 38 <= I(t, "retracement_pct") <= 50 and t["rs"] > 80, "base"),
         "e": (lambda t: t["setup"] == "event" and t["earn"] and I(t, "gap_pct") > 6 and I(t, "volume_x") > 8, "base"), "h_top": (lambda t: t["setup"] == "pocket_pivot" and t.get("q") == "top", "base"), "h_bottom": (lambda t: t["setup"] == "pocket_pivot" and t.get("q") == "bottom", "base"),
         "j": (lambda t: t["g1"] and t["g2"] and t["g3"], "base"), "FULL": (full, "base"), "11": (full, "11"), "11b_2R": (full, "11b_2R"), "11b_3R": (full, "11b_3R"), "11b_5R": (full, "11b_5R")}
    R = {c: [] for c in C}
    for c, (flt, ex) in C.items():
        busy = {}
        for t in S:
            if not flt(t) or t["j"] < busy.get(t["symbol"], -1): continue
            x = sim(B[t["symbol"]], t["k0"], t["e"], t["stop"], t["m1"], G.SPEC[t["setup"]], t["setup"] == "event", t["ao"], EXITS[ex])
            if x is None: continue
            # the R-134 exit decides how long a symbol is busy in the exit variants, so they hold the very same trades
            hold = x["hold"] if ex == "base" else (GT.simulate(B[t["symbol"]], t["k0"], t["e"], t["stop"], t["m1"], G.SPEC[t["setup"]], t["setup"] == "event", t["ao"]) or x)["hold"]
            busy[t["symbol"]] = t["k0"] + hold
            R[c].append({**t, **x, "ex": ex, "risk_atr": (t["e"] - t["stop"]) / t["atr"], "risk_pct": 100 * (t["e"] - t["stop"]) / t["e"], "rmul": t["m1"]})
    # cells f and g: every stock of a cohort, every 5th session
    SP = {"natural_horizon": 60, "time_stop": 30}
    for c in ("f_top", "f_bottom", "g_top", "g_bottom"): R[c] = []
    cal = [np.datetime64(d.date(), "D") for d in P.close.index]
    for i in range(MIN_J, len(cal) - 1, 5):
        ds, coh, pool = str(cal[i]), {}, []
        for s in syms:
            j = IDX[s].get(ds); b = B[s]
            if j is None or j < MIN_J or j + 1 >= b.n or not (b.turnover20_cr[j] >= D.MIN_TURNOVER_CR) or not (np.isfinite(b.sma200[j]) and np.isfinite(b.vavg20[j]) and b.vavg20[j] > 0): continue
            rs = float(P.rs_pct[s].iloc[i])
            if b.c[j] > b.sma50[j] > b.sma200[j]: coh.setdefault(sec.get(s), []).append((s, j, rs, float(b.v[j] / b.vavg20[j]), float(b.close_pos[j]), float(b.c[j] / np.max(b.h[j - 19:j + 1]))))
            if g.regime(i) and g.sector(s, i) and g.weekly(s, i) and g.structure(s, b, j, i): pool.append((s, j, rs))
        def add(cell, s, j):
            b = B[s]; e, r = float(b.o[j + 1]), 2.0 * float(b.atr14[j])
            if not 0 < r < e: return
            x = GT.simulate(b, j + 1, e, e - r, 2.0, SP, False, True)
            if x: R[cell].append({**x, "symbol": s, "day": str(b.date[j + 1]), "setup": "cohort", "m1": 2.0, "rmul": 2.0, "risk_atr": 2.0, "risk_pct": 100 * r / e, "ex": "base"})
        for m in coh.values():
            if len(m) < 8: continue
            a = pd.DataFrame(m, columns=["s", "j", "rs", "v", "clv", "pa"]); a["conf"] = a[["rs", "v", "clv", "pa"]].rank(pct=True).mean(axis=1); q = a.conf.rank(pct=True, method="first")
            for s, j in a[q > .75][["s", "j"]].itertuples(index=False): add("f_top", s, j)
            for s, j in a[q <= .25][["s", "j"]].itertuples(index=False): add("f_bottom", s, j)
        if len(pool) >= 8:
            a = pd.DataFrame(pool, columns=["s", "j", "rs"]); q = a.rs.rank(pct=True, method="first")
            for s, j in a[q > .75][["s", "j"]].itertuples(index=False): add("g_top", s, j)
            for s, j in a[q <= .25][["s", "j"]].itertuples(index=False): add("g_bottom", s, j)
    print({c: len(v) for c, v in R.items()}, flush=True)
    sig = {}
    for t in R["FULL"]: sig.setdefault(t["day"], set()).add(t["symbol"])
    byday = {}
    for c in R:
        for t in R[c]: byday.setdefault(t["day"], []).append(t)
    for d, ts in sorted(byday.items()):
        pool = []
        for s in syms:
            j = IDX[s].get(d); b = B[s]
            if j is None or j <= MIN_J or not (b.turnover20_cr[j - 1] >= D.MIN_TURNOVER_CR) or not np.isfinite(b.atr_pct[j - 1]): continue
            pool.append((s, j, float(b.atr_pct[j - 1]), float(b.turnover20_cr[j - 1]), bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1]), sec.get(s)))
        if len(pool) < 30: continue
        at, to = np.array([p[2] for p in pool]), np.array([p[3] for p in pool])
        qa, qt = np.digitize(at, np.quantile(at, (1 / 3, 2 / 3))), np.digitize(to, np.quantile(to, (1 / 3, 2 / 3))); pos = {p[0]: n for n, p in enumerate(pool)}
        draw = {}
        for t in ts:
            n0, sp = pos.get(t["symbol"]), G.SPEC.get(t["setup"], SP)
            for kind in ("matched", "trend", "sector"):
                key = (t["symbol"], kind, t["setup"])                                    # the exit variants of one trade share the same control stocks
                if key not in draw:
                    if kind == "trend": c = [n for n, p in enumerate(pool) if p[4] and (p[0] not in sig.get(d, ()) or t["setup"] == "cohort")]
                    else:
                        c = [n for n, p in enumerate(pool) if p[5] == sec.get(t["symbol"])]
                        if kind == "matched": c = [n for n in c if n0 is not None and qa[n] == qa[n0] and qt[n] == qt[n0]]
                    draw[key] = [n for n in RNG.permutation([n for n in c if pool[n][0] != t["symbol"]])[:8]] if c else []
                rs = []
                for n in draw[key]:
                    s, j = pool[int(n)][:2]; b = B[s]; e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e: continue
                    x = sim(b, j, e, e - r, t["rmul"], sp, t["setup"] == "event", True, EXITS[t["ex"]])
                    if x: rs.append((x["r"], x["hold"], 100 * r / e))
                    if len(rs) == 5: break
                t[kind] = float(np.mean([v[0] for v in rs])) if rs else None
                if kind == "matched": t["draws"] = rs
    pickle.dump({"R": R, "setups": len(S), "sector": {s: sec.get(s) for s in syms}}, open(out, "wb"))


if __name__ == "__main__":
    main(*sys.argv[1:])

"""r148_diag.py csv_dir outdir — R-148 seven-setup gate diagnostic (r148_prereg_23dec.md). Diagnostic only."""
import json, os, pickle, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import surge_v3_csv as CV, surge_gates as G, surge_setup_detectors as SD, surge_pivot_detector as PV, surge_layers_a as LA      # noqa: E401
from r142_setup_test import sim, fill, levels, dates_of, COST, MINJ, LIQ

OUTER = ("REGIME", "SECTOR", "STRUCTURE", "MTF")
CONF = ("RSI", "CANDLE", "FIB")
EXTRA = {"rsi_zone", "candle_pattern", "fib_confluence"}
FUNNEL = ("SETUP",) + OUTER + CONF + ("RR",)


def extract(csv):
    ctx = CV.load_ctx(csv); P0 = ctx.panels; g = G.Gates(ctx)
    comp = P0.sector_comp; s200 = comp.rolling(200, min_periods=200).mean(); ret63 = comp / comp.shift(63) - 1
    weak = (comp < s200) | (ret63.rank(axis=1, ascending=True) <= 3)
    ix = ctx.data.index_close; wi = ix.resample("W-FRI").last()
    RES, BRD = dates_of("/home/claude/r127/results_dates.json"), dates_of("/home/claude/r127/board_dates.json")
    syms = [s for s in P0.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 320]; B = {s: ctx.bars(s) for s in syms}
    EV = []
    for s in syms:
        b = B[s]; P = PV.Pivots(b); ii = np.array([g.row.get(d, -1) for d in b.date]); sec = P0.sector_of.get(s)
        wk = weak[sec].to_numpy() if sec in weak.columns else None; rsv = P0.rs_pct[s].to_numpy()
        wc = pd.Series(b.c, index=pd.DatetimeIndex(b.date)).resample("W-FRI").last(); w20 = wc.rolling(20, min_periods=20).mean(); w10 = wc.ewm(span=10, adjust=False).mean()
        wok = ((wc > w20) & (w10 > w20)).to_numpy(); wrs = ((wc / wc.shift(13)) > (wi.reindex(wc.index) / wi.reindex(wc.index).shift(13))).to_numpy()
        widx = np.searchsorted(wc.index.values.astype("datetime64[D]"), b.date, side="right") - 1
        st = np.array([LA.stage_of(b, j)[0] or 0 for j in range(b.n)])
        class X: rs = staticmethod(lambda t: float(rsv[ii[t]]) if ii[t] >= 0 and np.isfinite(rsv[ii[t]]) else None)
        W = SD.wyckoff_events(b, P); lowsP = P.p[("swing", "low")]
        for t in range(MINJ, b.n - 1):
            if not np.isfinite(b.atr14[t]): continue
            xs = [f(b, t, P, X) for f in SD.SETUPS.values()] + [SD.wyckoff(b, t, P, X, W)]
            xs = [x for x in xs if x is not None and 0 < x["stop"] < x["trigger"]]
            if not xs: continue
            i = ii[t]; c = b.c[t]; u = lowsP[lowsP + 5 <= t][-3:]; w = widx[t]
            fl = {"LIQ": bool(b.turnover20_cr[t] >= LIQ), "REGIME": bool(i >= 0 and g.g1[i]), "SECTOR": bool(wk is not None and i >= 0 and not wk[i]),
                  "STRUCTURE": bool(c > b.sma50[t] > b.sma200[t] and b.sma50[t] > b.sma50[t - 20] and b.sma200_up[t] and b.ema20[t] > b.sma50[t]
                                    and len(u) == 3 and b.l[u[0]] < b.l[u[1]] < b.l[u[2]] and u[2] >= t - 20 and st[t] not in (3, 4)),
                  "MTF": bool(w >= 0 and wok[w] and wrs[w])}
            d = b.date[t]
            ev_r = s in RES and bool(np.any((RES[s] > d) & (RES[s] <= b.date[min(t + 5, b.n - 1)])))
            ev_b = s in BRD and bool(np.any((BRD[s] > d) & (BRD[s] <= b.date[min(t + 3, b.n - 1)])))
            for x in xs:
                t1, t2, rr, rrrej = levels(x, b, t, P)
                sc = {k: bool(v) for k, v in x["crit"].items() if k not in EXTRA}
                f2 = {**fl, "RSI": bool(x["crit"]["rsi_zone"]), "CANDLE": bool(x["crit"]["candle_pattern"]), "FIB": bool(x["crit"]["fib_confluence"]), "SETUP": all(sc.values()), "RR": not rrrej}
                EV.append({"symbol": s, "setup": x["setup"], "t": t, "day": str(d), "fl": f2, "sc": sc, "trigger": x["trigger"], "stop": x["stop"], "t1raw": x["t1"], "t1": t1, "t2": t2, "rr": rr,
                           "inval": x["inval"], "far": bool(x["trigger"] > c * 1.03), "blackout": ev_r or ev_b, "atr": float(b.atr14[t]), "sector": sec, "soft_n": int(sum(map(bool, x["soft"].values())))})
    return ctx, B, syms, EV


def passes(e, req, drop_sc=None):
    for k in req:
        if k == "SETUP":
            if not all(v for n, v in e["sc"].items() if n != drop_sc): return False
        elif not e["fl"][k]: return False
    return True


def select(EV, req, drop_sc=None):
    """Phases after the gates: liquidity floor, far entry, blackout, one per symbol-day, cooldown."""
    cand = [e for e in EV if e["fl"]["LIQ"] and passes(e, req, drop_sc) and not e["far"] and not e["blackout"]]
    cand.sort(key=lambda e: (e["symbol"], e["t"], -e["rr"], SD.ORDER.index(e["setup"])))
    out, seen, last = [], set(), {}
    for e in cand:
        k = (e["symbol"], e["t"])
        if k in seen: continue
        lf = last.get((e["symbol"], e["setup"]))
        if lf is not None and e["t"] - lf < SD.SPEC[e["setup"]]["cool"]: continue
        seen.add(k); last[(e["symbol"], e["setup"])] = e["t"]; out.append(e)
    return out


def trades(B, L, use_rr):
    T, busy = [], {}
    for e in sorted(L, key=lambda e: e["t"]):
        b = B[e["symbol"]]; k = (e["symbol"], e["setup"])
        if e["t"] < busy.get(k, -1): continue
        f = fill(b, e["t"], e["trigger"], SD.SPEC[e["setup"]]["valid"])
        if f is None or not f[1] > e["stop"]: continue
        k0, en = f; R = en - e["stop"]
        if use_rr: t1 = e["t1"]
        else: t1 = e["t1raw"] if (e["t1raw"] is not None and e["t1raw"] >= en + 1.5 * R) else en + 1.5 * R
        t1 = max(t1, en + 0.5 * R)
        t2 = e["t2"] if (e["t2"] and e["t2"] > t1) else None
        x = sim(b, k0, en, e["stop"], t1, t2, SD.SPEC[e["setup"]]["h"], e["inval"])
        if x is None: continue
        busy[k] = k0 + x["hold"]
        T.append({"symbol": e["symbol"], "setup": e["setup"], "sector": e["sector"], "day": str(b.date[k0]), "k0": k0, **x, "m1": (t1 - en) / R, "m2": None if t2 is None else (t2 - en) / R,
                  "risk_atr": R / e["atr"], "inval_ratio": e["inval"] / en})
    return T


class Controls:
    def __init__(self, B, syms, secof):
        self.B, self.syms, self.secof = B, syms, secof; self.idx = {s: {str(d): j for j, d in enumerate(B[s].date)} for s in syms}; self.pools = {}; self.rng = np.random.default_rng(148)

    def pool(self, d):
        if d in self.pools: return self.pools[d]
        P = []
        for s in self.syms:
            j = self.idx[s].get(d); b = self.B[s]
            if j is None or j <= MINJ or not (b.turnover20_cr[j - 1] >= LIQ) or not np.isfinite(b.atr_pct[j - 1]): continue
            P.append((s, j, float(b.atr_pct[j - 1]), float(b.turnover20_cr[j - 1]), bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1] and b.sma50[j - 1] > b.sma50[j - 21] and b.sma200_up[j - 1]), self.secof.get(s)))
        if len(P) >= 30:
            at, to = np.array([p[2] for p in P]), np.array([p[3] for p in P])
            qa, qt = np.digitize(at, np.quantile(at, (1 / 3, 2 / 3))), np.digitize(to, np.quantile(to, (1 / 3, 2 / 3)))
        else: qa = qt = None
        self.pools[d] = (P, qa, qt, {p[0]: n for n, p in enumerate(P)}); return self.pools[d]

    def apply(self, T, firing):
        for t in T:
            P, qa, qt, pos = self.pool(t["day"])
            if qa is None: continue
            n0 = pos.get(t["symbol"]); fd = firing.get(t["day"], set())
            for kind in ("matched", "trend", "sector"):
                if kind == "trend": c = [n for n, p in enumerate(P) if p[4] and p[0] not in fd]
                else:
                    c = [n for n, p in enumerate(P) if p[5] is not None and p[5] == t["sector"] and p[0] != t["symbol"]]
                    if kind == "matched": c = [n for n in c if n0 is not None and qa[n] == qa[n0] and qt[n] == qt[n0]]
                rs = []
                for q in self.rng.permutation(len(c))[:10]:
                    s, j = P[c[q]][:2]; b = self.B[s]; e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e: continue
                    x = sim(b, j, e, e - r, e + t["m1"] * r, None if t["m2"] is None else e + t["m2"] * r, SD.SPEC[t["setup"]]["h"], e * t["inval_ratio"])
                    if x: rs.append(x["r"])
                    if len(rs) == 5: break
                t[kind] = float(np.mean(rs)) if rs else None


def notpicked(B, EV, req, drop_sc=None):
    L = [e for e in EV if e["fl"]["LIQ"] and not e["far"] and not e["blackout"] and not passes(e, req, drop_sc)]
    seen, out = set(), []
    for e in sorted(L, key=lambda e: (e["symbol"], e["t"], SD.ORDER.index(e["setup"]))):
        if (e["symbol"], e["t"], e["setup"]) in seen: continue
        seen.add((e["symbol"], e["t"], e["setup"])); out.append(e)
    return trades(B, out, False)


def attach_np(T, NP):
    by = {}
    for x in NP: by.setdefault((x["setup"], x["day"][:7]), []).append(x["r"])
    for t in T:
        v = by.get((t["setup"], t["day"][:7]))
        t["notpicked"] = float(np.mean(v)) if v else None


def stats(T, rng):
    if not T: return {"n": 0}
    r = np.array([t["r"] for t in T]); mo = np.array([t["day"][:7] for t in T]); um = np.unique(mo); grp = {m: np.where(mo == m)[0] for m in um}
    out = {"n": len(T), "er": float(r.mean()), "win": float((r > 0).mean())}
    for k in ("matched", "trend", "sector", "notpicked"):
        ok = np.array([t.get(k) is not None for t in T])
        if ok.sum() < 5: out[k] = None; continue
        dif = np.where(ok, r - np.array([t.get(k) or 0.0 for t in T]), np.nan)
        bs = []
        for _ in range(3000 if len(T) > 3000 else 5000):
            idx = np.concatenate([grp[m] for m in rng.choice(um, len(um))]); v = dif[idx]; v = v[~np.isnan(v)]
            if len(v): bs.append(v.mean())
        bs = np.array(bs); out[k] = {"diff": float(np.nanmean(dif)), "lo": float(np.percentile(bs, 2.5)), "hi": float(np.percentile(bs, 97.5)), "p": float((bs <= 0).mean()), "n": int(ok.sum())}
    h1 = r[np.array([t["day"] < "2023-08-01" for t in T])]; h2 = r[np.array([t["day"] >= "2023-08-01" for t in T])]
    out["h1"] = (len(h1), float(h1.mean()) if len(h1) else None); out["h2"] = (len(h2), float(h2.mean()) if len(h2) else None)
    yrs = {}
    for t in T: yrs.setdefault(t["day"][:4], []).append(t["r"])
    out["years"] = {y: (len(v), float(np.mean(v))) for y, v in sorted(yrs.items())}; out["years_pos"] = sum(1 for v in yrs.values() if np.mean(v) > 0)
    return out


def main(csv, outdir):
    t0 = time.time(); os.makedirs(outdir, exist_ok=True); rng = np.random.default_rng(1480)
    cache = os.path.join(outdir, "events.pkl")
    ctx, B, syms, EV = extract(csv)
    pickle.dump(EV, open(cache, "wb")); print("events", len(EV), round(time.time() - t0), flush=True)
    # funnel (every bar, cumulative per setup)
    fun = {}
    for e in EV:
        if not e["fl"]["LIQ"]: continue
        f = fun.setdefault(e["setup"], {k: 0 for k in ("detected",) + FUNNEL + ("no_blackout_far",)}); f["detected"] += 1; ok = True
        for k in FUNNEL:
            ok = ok and e["fl"][k]
            if ok: f[k] += 1
        if ok and not e["far"] and not e["blackout"]: f["no_blackout_far"] += 1
    V1 = ["SETUP"]; V2 = V1 + list(OUTER); V3 = V2 + list(CONF); V4 = V3 + ["RR"]
    cells = {"V1": (V1, None), "V2": (V2, None), "V3": (V3, None), "V4": (V4, None)}
    for k in OUTER: cells[f"V1+{k}"] = (V1 + [k], None)
    for k in OUTER + CONF: cells[f"V5-{k}"] = ([x for x in V3 if x != k], None)
    scn = sorted({n for e in EV for n in e["sc"]})
    for n in scn: cells[f"V5-crit:{n}"] = (V3, n)
    C = Controls(B, syms, ctx.panels.sector_of); RES = {}
    for name, (req, drop) in cells.items():
        L = select(EV, req, drop); T = trades(B, L, "RR" in req)
        firing = {}
        for t in T: firing.setdefault(t["day"], set()).add(t["symbol"])
        C.apply(T, firing); attach_np(T, notpicked(B, EV, req, drop))
        RES[name] = {"req": req, "drop": drop, "fired": len(L), "all": stats(T, rng), "per": {s: stats([t for t in T if t["setup"] == s], rng) for s in SD.SPEC} if name in ("V1", "V2", "V3", "V4") else None}
        if name in ("V1", "V2", "V3", "V4"): pickle.dump(T, open(os.path.join(outdir, f"trades_{name}.pkl"), "wb"))
        print(name, len(L), RES[name]["all"].get("n"), round(RES[name]["all"].get("er", 0) or 0, 3), round(time.time() - t0), flush=True)
    pickle.dump({"funnel": fun, "res": RES}, open(os.path.join(outdir, "r148.pkl"), "wb")); print("done", round(time.time() - t0), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])

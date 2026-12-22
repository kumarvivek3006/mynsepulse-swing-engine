"""r142_setup_test.py csv_dir out.pkl — the pre-registered seven-setup test (r142_order_23dec.txt + r142_prereg_23dec.md)."""
import json, pickle, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_v3_csv as CV, surge_gates as G, surge_setup_detectors as SD, surge_pivot_detector as PV, surge_layers_a as LA      # noqa: E401
from e2_core import ema

COST, RNG, MINJ, LIQ = 0.005, np.random.default_rng(142), 262, 10.0


def dates_of(path):
    return {s: np.array([f"{x[:4]}-{x[4:6]}-{x[6:]}" for x in v], dtype="datetime64[D]") for s, v in json.load(open(path)).items()}


def sim(b, k0, e, stop, t1, t2, hold, inval):
    r = e - stop; end = k0 + hold
    if end > b.n - 2 or r <= 0: return None
    pos, got, cur, hit, trail_on, mfe = 1.0, 0.0, stop, False, False, 0.0
    for k in range(k0, end + 1):
        if b.l[k] <= cur:
            return _r(got + pos * (min(float(b.o[k]), cur) - e) / r, e, r, "be_stop" if hit else "stop", k - k0, hit, mfe)
        mfe = max(mfe, (b.h[k] - e) / r)
        if not hit and b.h[k] >= t1: hit, pos, cur = True, 0.5, e; got = 0.5 * (max(t1, float(b.o[k])) - e) / r
        if hit and (t2 is None or b.h[k] >= t2): trail_on = True
        c = float(b.c[k])
        why = "invalidated" if (not hit and c < inval) else "trail" if trail_on and c < b.ema20[k] else "max_hold" if k == end else None
        if why: return _r(got + pos * (float(b.o[k + 1]) - e) / r, e, r, why, k - k0, hit, mfe)


def _r(x, e, r, why, hold, hit, mfe):
    return {"r": x - COST * e / r, "exit": why, "hold": hold, "t1": hit, "mfe": mfe}


def fill(b, t, trig, valid):
    for k in range(t + 1, min(t + valid, b.n - 1) + 1):
        if b.o[k] >= trig: return None if b.o[k] > trig * 1.03 else (k, float(b.o[k]))
        if b.h[k] >= trig: return (k, trig)
    return None


def levels(x, b, t, P):
    """Phase 7: T1 with the next-resistance / 1.5R rule; T2. Returns (t1, t2, rr, reject)."""
    e, st = x["trigger"], x["stop"]; R = e - st
    t1 = x["t1"] if x["t1"] is not None and x["t1"] > e else None
    rr = (t1 - e) / R if t1 else 0.0
    rej = False
    if rr < 1.5:
        above = [float(b.h[k]) for k in P.usable("swing", "high", t) if b.h[k] > (t1 or e)]
        nr = min(above) if above else None
        if nr is not None and (nr - e) / R >= 1.5: t1, rr = nr, (nr - e) / R
        elif nr is not None: rej = True; t1, rr = e + 1.5 * R, 1.5
        else: t1, rr = e + 1.5 * R, 1.5
    L, H = x["leg"] if x["leg"] else (None, None)
    ex = L + 1.272 * (H - L) if (L is not None and H is not None and H > L) else None
    t2 = ex if ex and ex > t1 else (e + 2 * R if e + 2 * R > t1 else None)
    return t1, t2, rr, rej


def main(csv, out):
    t0 = time.time(); ctx = CV.load_ctx(csv); P0 = ctx.panels; g = G.Gates(ctx)
    comp = P0.sector_comp; s200 = comp.rolling(200, min_periods=200).mean(); ret63 = comp / comp.shift(63) - 1
    weak = (comp < s200) | (ret63.rank(axis=1, ascending=True) <= 3)
    ix = ctx.data.index_close; wi = ix.resample("W-FRI").last()
    RES, BRD = dates_of("/home/claude/r127/results_dates.json"), dates_of("/home/claude/r127/board_dates.json")
    prom = {s: [(np.datetime64(f"{d[:4]}-{d[4:6]}-{d[6:]}") + np.timedelta64(45, "D"), float(v)) for d, v in rows if v] for s, rows in json.load(open("/home/claude/r127/promoter.json")).items()}
    sue = pd.read_csv("/home/claude/sue_fix/data/sue.csv", parse_dates=["filing_date"]).dropna(subset=["sue"]); sue = sue[sue.sue_flag.isna() | (sue.sue_flag == "")] if "sue_flag" in sue else sue
    sue = sue.sort_values("filing_date"); sue["rank"] = sue.sue.rolling(400, min_periods=200).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)
    top_sue = {s: g_.loc[g_["rank"] >= 0.9, "filing_date"].values.astype("datetime64[D]") for s, g_ in sue.groupby("symbol")}
    syms = [s for s in P0.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 320]; B = {s: ctx.bars(s) for s in syms}
    EV, funnel, ph12 = [], {k: 0 for k in ("days", "regime", "sector", "liquid", "structure", "phase2")}, {}
    for s in syms:
        b = B[s]; P = PV.Pivots(b); ii = np.array([g.row.get(d, -1) for d in b.date]); sec = P0.sector_of.get(s)
        wk = weak[sec].to_numpy() if sec in weak.columns else None; rsv = P0.rs_pct[s].to_numpy()
        wc = pd.Series(b.c, index=pd.DatetimeIndex(b.date)).resample("W-FRI").last(); w20 = wc.rolling(20, min_periods=20).mean(); w10 = wc.ewm(span=10, adjust=False).mean()
        wok = ((wc > w20) & (w10 > w20)).to_numpy(); wrs = ((wc / wc.shift(13)) > (wi.reindex(wc.index) / wi.reindex(wc.index).shift(13))).to_numpy()
        wend = wc.index.values.astype("datetime64[D]")
        widx = np.searchsorted(wend, b.date, side="right") - 1                                       # the last week whose Friday is <= the bar
        st = np.array([LA.stage_of(b, j)[0] or 0 for j in range(b.n)])
        class X: rs = staticmethod(lambda t: float(rsv[ii[t]]) if ii[t] >= 0 and np.isfinite(rsv[ii[t]]) else None)
        W = SD.wyckoff_events(b, P)
        lowsP = P.p[("swing", "low")]
        def phase12(t):
            i = ii[t]
            if i < 0: return "data_stale"
            if not g.g1[i]: return "regime_risk_off"
            if wk is None or wk[i]: return "sector_weak"
            if not (b.turnover20_cr[t] >= LIQ): return "illiquid"
            c = b.c[t]
            if not (c > b.sma50[t] > b.sma200[t] and b.sma50[t] > b.sma50[t - 20] and b.sma200_up[t]): return "structure_ma_misaligned"
            if not b.ema20[t] > b.sma50[t]: return "structure_ema20_below_sma50"
            u = lowsP[lowsP + 5 <= t][-3:]
            if not (len(u) == 3 and b.l[u[0]] < b.l[u[1]] < b.l[u[2]] and u[2] >= t - 20): return "structure_no_higher_lows"
            if st[t] in (3, 4): return "structure_stage_3_or_4"
            w = widx[t]
            if w < 0 or not wok[w]: return "mtf_weekly_bearish"
            if not wrs[w]: return "mtf_weekly_rs_negative"
            if not b.rsi14[t] >= 50: return "rsi_below_50"
            if b.rsi14[t] > 75: return "rsi_overbought"
            return None
        last_fire = {}
        for t in range(MINJ, b.n - 1):
            if not np.isfinite(b.atr14[t]): continue
            rej = phase12(t)
            if t % 5 == 0:
                funnel["days"] += 1; ph12[rej] = ph12.get(rej, 0) + 1
            xs = [f(b, t, P, X) for f in SD.SETUPS.values()] + [SD.wyckoff(b, t, P, X, W)]
            xs = [x for x in xs if x is not None and 0 < x["stop"] < x["trigger"]]
            if not xs: continue
            for x in xs:
                allc = all(x["crit"].values()); t1, t2, rr, rrrej = levels(x, b, t, P)
                d = b.date[t]
                ev_r = s in RES and bool(np.any((RES[s] > d) & (RES[s] <= b.date[min(t + 5, b.n - 1)])))
                ev_b = s in BRD and bool(np.any((BRD[s] > d) & (BRD[s] <= b.date[min(t + 3, b.n - 1)])))
                far = x["trigger"] > b.c[t] * 1.03
                pr = prom.get(s, []); pv_ = [v for dd, v in pr if dd <= d]
                red = len(pv_) >= 3 and pv_[-3] - pv_[-1] > 2.0
                boost = 0.25 if (s in top_sue and np.any((top_sue[s] <= d) & (top_sue[s] > d - np.timedelta64(120, "D")))) else 0.0
                EV.append({"symbol": s, "setup": x["setup"], "t": t, "day": str(d), "phase12": rej, "crit_all": allc, "crit": x["crit"], "soft_n": int(sum(map(bool, x["soft"].values()))), "soft_k": len(x["soft"]),
                           "trigger": x["trigger"], "stop": x["stop"], "t1": t1, "t2": t2, "rr": rr, "rr_reject": rrrej, "inval": x["inval"], "far": bool(far), "event_block": "earnings_within_5_sessions" if ev_r else "board_meeting_within_3_sessions" if ev_b else None,
                           "events_known": s in RES or s in BRD, "fund_red": bool(red), "fund_boost": boost, "fib": x["fib"], "candle": x["candle"], "rsi": x["rsi"], "atr": float(b.atr14[t]), "sector": sec})
    print("events", len(EV), round(time.time() - t0), "s", flush=True)
    # Phases 4-11 per symbol-day: best candidate (rr, then Section 4 order), cooldown per setup
    EV.sort(key=lambda e: (e["symbol"], e["t"], -e["rr"], SD.ORDER.index(e["setup"])))
    fired, notp, rejects, last = [], [], {}, {}
    seen = set()
    for e in EV:
        if e["phase12"] is not None: rejects[e["phase12"]] = rejects.get(e["phase12"], 0) + 1; continue
        if not e["crit_all"]:
            k = next(k for k, v in e["crit"].items() if not v); rejects[f"critical_failed_{k}"] = rejects.get(f"critical_failed_{k}", 0) + 1; notp.append(e); continue
        if e["far"]: rejects["entry_too_far_from_close"] = rejects.get("entry_too_far_from_close", 0) + 1; continue
        if e["rr_reject"]: rejects["rr_below_1_5"] = rejects.get("rr_below_1_5", 0) + 1; continue
        key = (e["symbol"], e["t"])
        if key in seen: rejects[f"suppressed_by_other_setup"] = rejects.get("suppressed_by_other_setup", 0) + 1; continue
        if e["event_block"]: rejects[e["event_block"]] = rejects.get(e["event_block"], 0) + 1; continue
        lf = last.get((e["symbol"], e["setup"]))
        if lf is not None and e["t"] - lf < SD.SPEC[e["setup"]]["cool"]: rejects["cooldown"] = rejects.get("cooldown", 0) + 1; continue
        seen.add(key); last[(e["symbol"], e["setup"])] = e["t"]; rejects["fired"] = rejects.get("fired", 0) + 1; fired.append(e)
    T = []
    for stream, L in (("fired", fired), ("not_picked", notp)):
        busy = {}
        for e in sorted(L, key=lambda e: e["t"]):
            b = B[e["symbol"]]; k = (e["symbol"], e["setup"])
            if e["t"] < busy.get(k, -1): continue
            f = fill(b, e["t"], e["trigger"], SD.SPEC[e["setup"]]["valid"])
            if f is None or not f[1] > e["stop"]: continue
            k0, en = f
            t1 = max(e["t1"], en + 1.5 * (en - e["stop"])) if stream == "not_picked" else e["t1"]
            if not t1 > en: continue
            x = sim(b, k0, en, e["stop"], t1, e["t2"] if (e["t2"] and e["t2"] > t1) else None, SD.SPEC[e["setup"]]["h"], e["inval"])
            if x is None: continue
            busy[k] = k0 + x["hold"]
            m1, m2 = (t1 - en) / (en - e["stop"]), (None if not (e["t2"] and e["t2"] > t1) else (e["t2"] - en) / (en - e["stop"]))
            size = min(1.5, max(0.25, SD.SPEC[e["setup"]]["base"] * min(1.25, 0.75 + 0.05 * e["soft_n"]) * (1.0 if (en - e["stop"]) / en <= 0.15 else 0.15 / ((en - e["stop"]) / en))))
            T.append({**{a: e[a] for a in ("symbol", "setup", "t", "sector", "fund_red", "fund_boost", "crit", "candle", "fib", "rsi")}, **x, "stream": stream, "day": str(b.date[k0]), "k0": k0, "entry": en, "m1": m1, "m2": m2,
                      "risk_atr": (en - e["stop"]) / e["atr"], "risk_pct": 100 * (en - e["stop"]) / en, "inval_ratio": e["inval"] / en, "size": size, "size2": min(1.5, size * (1 + e["fund_boost"]))})
    print("trades", {s_: sum(1 for t in T if t["setup"] == s_ and t["stream"] == "fired") for s_ in SD.SPEC}, round(time.time() - t0), "s", flush=True)
    # controls: matched, trend, sector, state-only (passes phases 1-2, no setup that day)
    IDX = {s: {str(d): j for j, d in enumerate(B[s].date)} for s in syms}; secof = P0.sector_of
    passed = {}
    for e in EV:
        if e["phase12"] is None: passed.setdefault(e["day"], set()).add(e["symbol"])
    fire_days = {}
    for t in T:
        if t["stream"] == "fired": fire_days.setdefault(t["day"], []).append(t)
    for d, ts in sorted(fire_days.items()):
        pool = []
        for s in syms:
            j = IDX[s].get(d); b = B[s]
            if j is None or j <= MINJ or not (b.turnover20_cr[j - 1] >= LIQ) or not np.isfinite(b.atr_pct[j - 1]): continue
            pool.append((s, j, float(b.atr_pct[j - 1]), float(b.turnover20_cr[j - 1]), bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1] and b.sma50[j - 1] > b.sma50[j - 21] and b.sma200_up[j - 1])))
        if len(pool) < 30: continue
        at, to = np.array([p[2] for p in pool]), np.array([p[3] for p in pool])
        qa, qt = np.digitize(at, np.quantile(at, (1 / 3, 2 / 3))), np.digitize(to, np.quantile(to, (1 / 3, 2 / 3))); pos = {p[0]: n for n, p in enumerate(pool)}
        firing = {t["symbol"] for t in ts}
        for t in ts:
            n0 = pos.get(t["symbol"])
            for kind in ("matched", "trend", "sector", "state"):
                if kind == "trend": c = [n for n, p in enumerate(pool) if p[4] and p[0] not in firing]
                elif kind == "state": c = [n for n, p in enumerate(pool) if p[4] and p[0] not in firing]                  # an approximation: same structure (Phase 2 MA stack), no setup that day
                else:
                    c = [n for n, p in enumerate(pool) if secof.get(p[0]) is not None and secof.get(p[0]) == t["sector"]]
                    if kind == "matched": c = [n for n in c if n0 is not None and qa[n] == qa[n0] and qt[n] == qt[n0]]
                c = [n for n in c if pool[n][0] != t["symbol"]]
                rs = []
                for q in RNG.permutation(len(c))[:8]:
                    s, j = pool[c[q]][:2]; b = B[s]; e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e: continue
                    x = sim(b, j, e, e - r, e + t["m1"] * r, None if t["m2"] is None else e + t["m2"] * r, SD.SPEC[t["setup"]]["h"], e * t["inval_ratio"])
                    if x: rs.append(x["r"])
                    if len(rs) == 5: break
                t[kind] = float(np.mean(rs)) if rs else None
    # Phase 12 portfolio on all fired trades
    cal = {}
    port, open_ = [], []
    for t in sorted([t for t in T if t["stream"] == "fired"], key=lambda t: (t["day"], -t["size"])):
        open_ = [o for o in open_ if o["end"] > t["day"]]
        if len(open_) >= 15: continue
        if sum(1 for o in open_ if o["sector"] == t["sector"]) >= 4: continue
        if sum(o["size"] for o in open_) + t["size"] > 6.0: continue
        b = B[t["symbol"]]; k = t["k0"]; rt = np.diff(np.log(b.c[k - 61:k]))
        cor = False
        for o in open_:
            bo = B[o["symbol"]]; ko = IDX[o["symbol"]].get(t["day"])
            if ko is None or ko < 62: continue
            r2 = np.diff(np.log(bo.c[ko - 61:ko]))
            if len(r2) == len(rt) and np.corrcoef(rt, r2)[0, 1] > 0.7: cor = True; break
        if cor: continue
        end = str(b.date[min(k + t["hold"], b.n - 1)]); open_.append({**t, "end": end}); port.append(t)
    pickle.dump({"T": T, "rejects": rejects, "phase12_days": ph12, "portfolio": port, "n_events": len(EV)}, open(out, "wb"))
    print("done", round(time.time() - t0), "s", "portfolio", len(port), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])

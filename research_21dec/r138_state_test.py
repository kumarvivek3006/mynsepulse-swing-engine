"""r138_state_test.py csv_dir out.pkl — the pre-registered state-machine test (r138_prereg_23dec.md)."""
import pickle, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_v3_csv as CV, surge_gates as G, surge_detectors as D, surge_state_machine as SM, surge_signal_sequence as SQ      # noqa: E401
from e2_core import ema

COST, RNG, MIN_J = 0.005, np.random.default_rng(138), 252
CELLS = [(1, "spring"), (1, "reclaim200"), (2, "breakout"), (2, "pocket_pivot"), (2, "pullback"), (2, "episodic_pivot"), (2, "flag"), (2, "cup_handle"), (3, "pullback")]


def sim(b, k0, e, stop, m1, trig, state, inval, structural):
    """inval = (kind, level, from_session); levels are prices of THIS stock. Exit at the next open."""
    r = e - stop
    ts, mh = SQ.HOLD[trig]; t1 = e + m1 * r; t2 = e + 3 * r if m1 < 3 else None
    end = k0 + mh
    if end > b.n - 2 or r <= 0: return None
    if not hasattr(b, "_e50"): b._e50 = ema(b.c, 50)
    kind, lvl, frm = inval
    pos, got, cur, hit, ext, mfe = 1.0, 0.0, stop, False, False, 0.0
    for k in range(k0, end + 1):
        if b.l[k] <= cur:
            px = min(float(b.o[k]), cur)
            return _r(got + pos * (px - e) / r, e, r, "be_stop" if hit else "stop", k - k0, hit, mfe)
        mfe = max(mfe, (b.h[k] - e) / r)
        if not hit and b.h[k] >= t1: hit, pos, cur = True, 0.5, e; got = 0.5 * (max(t1, float(b.o[k])) - e) / r
        if hit and (t2 is None or b.h[k] >= t2): ext = True
        c = float(b.c[k]); why = None
        if not hit and not structural and k - k0 + 1 >= frm:
            L = max(lvl, float(b._e50[k])) if (kind == "below_or_ema50" and state == 3) else lvl
            if c < L: why = "invalidated"
        if why is None: why = "trail" if ext and c < b.ema20[k] else "time" if (k - k0 >= ts and not hit and (c - e) / r < 1.0) else "max_hold" if k == end else None
        if why: return _r(got + pos * (float(b.o[k + 1]) - e) / r, e, r, why, k - k0, hit, mfe)


def _r(x, e, r, why, hold, hit, mfe):
    return {"r": x - COST * e / r, "exit": why, "hold": hold, "t1": hit, "mfe": mfe}


def main(csv, out):
    t0 = time.time(); ctx = CV.load_ctx(csv); P = ctx.panels; g = G.Gates(ctx)
    comp = P.sector_comp; s200 = comp.rolling(200, min_periods=200).mean()
    sec_ok = ((comp / comp.shift(63) - 1).rank(axis=1, ascending=False) <= 5) | ((comp > s200) & (s200 > s200.shift(20)))
    syms = [s for s in P.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 300]; B = {s: ctx.bars(s) for s in syms}
    EV, table = {}, np.zeros((7,), int)
    fwd = {k: [] for k in range(7)}
    for s in syms:
        b = B[s]; ii = np.array([g.row.get(d, -1) for d in b.date]); sec = P.sector_of.get(s)
        sk = sec_ok[sec].to_numpy() if sec in sec_ok.columns else None; rsv = P.rs_pct[s].to_numpy()
        class X:
            weekly = staticmethod(lambda j: bool(ii[j] >= 0 and g.g5[s][ii[j]]))
            regime = staticmethod(lambda j: bool(ii[j] >= 0 and g.g1[ii[j]]))
            sector = staticmethod(lambda j: bool(sk is not None and ii[j] >= 0 and sk[ii[j]]))
            rs = staticmethod(lambda j: float(rsv[ii[j]]) if ii[j] >= 0 and np.isfinite(rsv[ii[j]]) else None)
            rsline_near = staticmethod(lambda j: bool(ii[j] >= 0 and g.rs_near[s][ii[j]]))
        EV[s] = [e for e in SQ.events(b, X) if b.turnover20_cr[e["j"]] >= D.MIN_TURNOVER_CR]
        st = SM.states(b)
        for j in range(MIN_J, b.n - 61, 5):
            if b.turnover20_cr[j] >= D.MIN_TURNOVER_CR:
                table[st[j]] += 1; fwd[st[j]].append(b.c[j + 60] / b.c[j] - 1)
    print("events", sum(map(len, EV.values())), round(time.time() - t0), "s", flush=True)
    T = []
    for state, trig in CELLS:
        for s in syms:
            b = B[s]; busy = {"pick": -1, "not": -1}
            for e in EV[s]:
                if e["trigger"] != trig or e["state"] != state: continue
                j = e["j"]; k0 = j + 1
                if k0 >= b.n - 1: continue
                stream = "pick" if all(e["crit"].values()) else "not"
                if j < busy[stream]: continue
                en = float(b.o[k0])
                if not en > e["stop"]: continue
                rr = en - e["stop"]
                if state == 3: base_t = e["info"]["swing_high"]
                else: base_t = e["mm"]
                m1 = max(((base_t - en) / rr) if base_t else 0.0, 2.0)
                res = {}
                for v in ("primary", "structural"):
                    res[v] = sim(b, k0, en, e["stop"], m1, trig, state, e["inval"], v == "structural")
                if res["primary"] is None or res["structural"] is None: continue
                busy[stream] = k0 + res["primary"]["hold"]
                T.append({"cell": f"S{state} {trig}", "state": state, "trigger": trig, "stream": stream, "symbol": s, "day": str(b.date[k0]), "k0": k0, "m1": m1, "risk_atr": rr / float(b.atr14[j]), "risk_pct": 100 * rr / en,
                          "inval_ratio": e["inval"][1] / en, "inval": e["inval"], "size": SQ.size(e), "crit": e["crit"], **{f"{v}": res[v] for v in res}, "r": res["primary"]["r"]})
    print("trades", len(T), {c: sum(1 for t in T if t["cell"] == c and t["stream"] == "pick") for c in sorted({t["cell"] for t in T})}, flush=True)
    IDX = {s: {str(d): j for j, d in enumerate(B[s].date)} for s in syms}; sec = P.sector_of
    picks = {}
    for t in T:
        if t["stream"] == "pick": picks.setdefault(t["day"], set()).add(t["symbol"])
    byday = {}
    for t in T:
        if t["stream"] == "pick": byday.setdefault(t["day"], []).append(t)
    for d, ts in sorted(byday.items()):
        pool = []
        for s in syms:
            j = IDX[s].get(d); b = B[s]
            if j is None or j <= MIN_J + 2 or not (b.turnover20_cr[j - 1] >= D.MIN_TURNOVER_CR) or not np.isfinite(b.atr_pct[j - 1]): continue
            pool.append((s, j, float(b.atr_pct[j - 1]), float(b.turnover20_cr[j - 1]), bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1]), int(SM.states(b)[j - 2])))
        if len(pool) < 30: continue
        at, to = np.array([p[2] for p in pool]), np.array([p[3] for p in pool])
        qa, qt = np.digitize(at, np.quantile(at, (1 / 3, 2 / 3))), np.digitize(to, np.quantile(to, (1 / 3, 2 / 3))); pos = {p[0]: n for n, p in enumerate(pool)}
        for t in ts:
            n0 = pos.get(t["symbol"])
            for kind in ("matched", "trend", "sector", "state"):
                if kind == "trend": c = [n for n, p in enumerate(pool) if p[4] and p[0] not in picks.get(d, ())]
                elif kind == "state": c = [n for n, p in enumerate(pool) if p[5] == t["state"] and p[0] not in picks.get(d, ())]
                else:
                    c = [n for n, p in enumerate(pool) if sec.get(p[0]) is not None and sec.get(p[0]) == sec.get(t["symbol"])]
                    if kind == "matched": c = [n for n in c if n0 is not None and qa[n] == qa[n0] and qt[n] == qt[n0]]
                c = [n for n in c if pool[n][0] != t["symbol"]]
                rs = {"primary": [], "structural": []}
                for q in RNG.permutation(len(c))[:8]:
                    s, j = pool[c[q]][:2]; b = B[s]; e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e: continue
                    inv = (t["inval"][0], e * t["inval_ratio"], t["inval"][2])
                    x = {v: sim(b, j, e, e - r, t["m1"], t["trigger"], t["state"], inv, v == "structural") for v in rs}
                    if x["primary"] and x["structural"]:
                        for v in rs: rs[v].append(x[v]["r"])
                    if len(rs["primary"]) == 5: break
                for v in rs: t[f"{kind}_{v}"] = float(np.mean(rs[v])) if rs[v] else None
    pickle.dump({"T": T, "state_table": table, "fwd60": {k: (len(v), float(np.mean(v)) if v else None, float(np.median(v)) if v else None) for k, v in fwd.items()}}, open(out, "wb"))
    print("done", round(time.time() - t0), "s")


if __name__ == "__main__":
    main(*sys.argv[1:])

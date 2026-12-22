"""r131_det_replay.py — replay of the parallel detectors (surge_detectors.py) on the 8-year daily file. Research only.
One resting order and one open trade per symbol and detector. Signal at the close of bar j; the order lives `order_valid` sessions. Two entry versions, neither with look-ahead:
  touch    filled when the high crosses the buy-stop, at max(trigger, open), volume ignored (it is not known at the fill)
  confirm  the cross happened AND the day closed over the trigger on >= 1.5x its 20-day volume: bought at the NEXT open
Exits on daily bars, worst case first: stop (gap = open); half at T1, stop to entry; T2 then a trail on closes under the 20-day EMA; failed setup (breakout: close under the pivot, pullback: close under the 20-day EMA) = next open;
time stop below +1R; maximum hold = natural horizon. Cost 0.30 % round trip + 0.10 % slippage per side.
CONTROLS, same day and same rules, stop distance in ATR scaled to the control: `random` = any liquid stock; `stage2` = a liquid Stage-2-like stock (close > 50d > 200d) = the same-trend control."""
import pickle, sys
import numpy as np
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import surge_v3_csv as CV                                                           # noqa: E402
import surge_detectors as D                                                         # noqa: E402

COST = 0.005
FAIL = sys.argv[3] if len(sys.argv) > 3 else "none"      # failed-setup rule: close (the first order, withdrawn 23 Dec) | half_atr (close more than 0.5 ATR beyond the level) | none (structural stop only)
RNG = np.random.default_rng(131)


def ema10(b):
    if not hasattr(b, "_e10"):
        from e2_core import ema
        b._e10 = ema(b.c, 10)
    return b._e10


def simulate(b, k0, entry, stop, t1, t2, name, fail_level):
    """R net of cost; entered during (touch) or at the open of (confirm) bar k0."""
    r = entry - stop
    sp = D.SPEC[name]
    pos, realised, cur, ext, mfe, hit1 = 1.0, 0.0, stop, False, 0.0, False
    end = min(b.n - 1, k0 + sp["natural_horizon"])
    if end - k0 < sp["natural_horizon"] and end == b.n - 1:
        return None                                                                 # not enough bars to finish: dropped for signals and controls alike
    out = None
    for k in range(k0, end + 1):
        if b.l[k] <= cur:
            px = min(float(b.o[k]), cur) if k > k0 else cur
            out = (realised + pos * (px - entry) / r, "be_stop" if hit1 else "stop", k); break
        mfe = max(mfe, (b.h[k] - entry) / r)
        if not hit1 and b.h[k] >= t1 and k > k0:
            hit1 = True; realised += 0.5 * (max(t1, float(b.o[k])) - entry) / r; pos = 0.5; cur = entry
        if hit1 and t2 is not None and b.h[k] >= t2:
            ext = True
        c, reason = float(b.c[k]), None
        lvl = float(b.ema20[k]) if name == "pullback" else fail_level
        slack = 0.5 * float(b.atr14[k]) if FAIL == "half_atr" else 0.0
        if name == "pullback" and hit1 and c < lvl: reason = "trail"
        elif name == "event" and hit1 and c < ema10(b)[k]: reason = "trail"
        elif not hit1 and FAIL != "none" and c < lvl - slack: reason = "failed"
        elif ext and c < b.ema20[k]: reason = "trail"
        elif k - k0 >= sp["time_stop"] and (c - entry) / r < 1.0 and not hit1: reason = "time"
        elif k == end: reason = "max_hold"
        if reason:
            px = float(b.o[k + 1]) if k + 1 < b.n else c
            out = (realised + pos * (px - entry) / r, reason, k); break
    if out is None:
        return None
    return {"r": out[0] - COST * entry / r, "exit": out[1], "hold": out[2] - k0, "t1": hit1, "t2": ext, "mfe": mfe}


def main(csv_dir, out_path):
    ctx = CV.load_ctx(csv_dir)
    P = ctx.panels
    syms = [s for s in P.close.columns if ctx.bars(s) is not None]
    B = {s: ctx.bars(s) for s in syms}
    IDX = {s: {d: j for j, d in enumerate(B[s].date)} for s in syms}
    rsv = {s: P.rs_pct[s].to_numpy(float) for s in syms if s in P.rs_pct.columns}
    cal = np.array([np.datetime64(x.date(), "D") for x in P.cal]); ci = {d: n for n, d in enumerate(cal)}
    trades, nsig = [], {}
    for s in syms:
        b = B[s]
        for name in D.DETECTORS:
            busy = {"touch": -1, "confirm": -1}
            order_until = -1
            for j in range(252, b.n - 2):
                if not (b.turnover20_cr[j] >= D.MIN_TURNOVER_CR) or j <= order_until:
                    continue
                i = ci.get(b.date[j])
                c = D.FN[name](b, j, rsv[s][i] if s in rsv and i is not None else None)
                if c is None:
                    continue
                nsig[name] = nsig.get(name, 0) + 1
                trig = c["entry"]
                order_until = j + D.SPEC[name]["order_valid"]
                k = next((k for k in range(j + 1, min(order_until, b.n - 2) + 1) if b.h[k] >= trig), None)
                if k is None:
                    continue
                vr = float(b.v[k] / b.vavg20[k]) if b.vavg20[k] > 0 else 0.0
                for ver in ("touch", "confirm"):
                    if ver == "confirm" and not (vr >= 1.5 and b.c[k] >= trig):
                        continue
                    k0 = k if ver == "touch" else k + 1
                    if k0 <= busy[ver]:
                        continue
                    e = max(trig, float(b.o[k])) if ver == "touch" else float(b.o[k0])
                    st = c["stop"]
                    if not e > st or e > c.get("max_fill", np.inf):
                        continue
                    shift = e / trig
                    m1 = max((c["t1"] - e) / (e - st), D.RR_FLOOR); t1 = e + m1 * (e - st)
                    t2 = c["t2"] if c["t2"] is not None and c["t2"] > t1 else e + 3 * (e - st) if m1 < 3 and name != "event" else None
                    pv = c["ref_level"]
                    res = simulate(b, k0, e, st, t1, t2, name, pv)
                    if res is None:
                        continue
                    busy[ver] = k0 + res["hold"]
                    trades.append({"det": name, "ver": ver, "symbol": s, "day": str(b.date[k0]), "risk_atr": (e - st) / float(b.atr14[j]), "risk_pct": 100 * (e - st) / e, "m1": m1, "m2": None if t2 is None else (t2 - e) / (e - st),
                                   "fail_frac": None if pv is None else pv / e, "vr": vr, "conf": c["confidence"], "feats": {f: x["score"] for f, x in c["confidence_breakdown"].items()}, **res})
    print("signals", nsig, "trades", len(trades), flush=True)
    byday = {}
    for t in trades:
        byday.setdefault(t["day"], []).append(t)
    for d, ts in byday.items():
        dd = np.datetime64(d)
        pool = []
        for s in syms:
            j = IDX[s].get(dd)
            b = B[s]
            if j is None or j < 253 or not (b.turnover20_cr[j - 1] >= D.MIN_TURNOVER_CR) or not np.isfinite(b.atr14[j - 1]):
                continue
            pool.append((s, j, bool(b.c[j - 1] > b.sma50[j - 1] > b.sma200[j - 1])))
        for t in ts:
            for kind in ("random", "stage2"):
                cand = [x for x in pool if x[0] != t["symbol"] and (kind == "random" or x[2])]
                rs = []
                for q in RNG.permutation(len(cand))[:8]:
                    s, j, _ = cand[q]; b = B[s]
                    e = float(b.o[j]); r = t["risk_atr"] * float(b.atr14[j - 1])
                    if not 0 < r < e:
                        continue
                    x = simulate(b, j, e, e - r, e + t["m1"] * r, None if t["m2"] is None else e + t["m2"] * r, t["det"], None if t["fail_frac"] is None else e * t["fail_frac"])
                    if x is not None:
                        rs.append(x["r"])
                    if len(rs) == 5:
                        break
                t[f"ctl_{kind}"] = float(np.mean(rs)) if rs else None
    pickle.dump(trades, open(out_path, "wb"))


if __name__ == "__main__":
    main(*sys.argv[1:3])

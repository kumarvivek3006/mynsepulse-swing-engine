"""R-199 (owner, 28 Dec 2026 15:00 IST): "do a complete research on the pullback structure based on the available theories and practices being adopted by the top pro
traders in the world and share what is the best set up to be considered which is proven one as well."
Six published pullback setups, each coded from its stated rules, plus a no-pattern baseline, on one harness: csv_clean Dec 2018 - 16 Dec 2026 (survivor-only),
liquid stocks (20-day median traded value >= Rs 50 crore at the signal), one open trade per setup per symbol, 0.5 % round-trip cost (exits.net_r).
Uniform exit for every buy-stop setup: the live ladder (exits.step, horizon 60) - so the entries are compared on equal terms; each school's own exit is run too.
  HG    Raschke / Connors "Holy Grail" (Street Smarts 1995): ADX(14) > 30 and above its value 5 bars ago, +DI > -DI; the first bar whose low touches the 20 EMA
        after a bar fully above it; buy-stop above that bar's high (3 bars); stop under its low - 0.25 ATR. Own exit: the 20-bar high before the touch, or the stop, cap 20.
  RSI2  Connors RSI(2) (Short Term Trading Strategies That Work, 2008): close > 200-day SMA, close < 5-day SMA, RSI(2) < 10; buy the close; exit at the first close
        above the 5-day SMA (cap 20 sessions); no stop (his rule). Reported in % only (no stop, so no R).
  ELDER Elder Triple Screen value zone: weekly 13-EMA rising (last completed week); daily 13 EMA > 26 EMA; 2-day Force Index < 0; the low in the value zone (at or under
        the 13 EMA, close at or above the 26 EMA); buy-stop above the day's high (1 bar); stop under the 3-bar low - 0.25 ATR.
  ONEIL O'Neil / Minervini first pullback to the 50-day after a breakout: trend template (close > 50 > 150 > 200, 200 rising over 21 sessions, >= 25 % above the 52-week
        low, within 25 % of the 52-week high); a close at a new 52-week high 5-60 sessions ago; the first touch of the 50-day since (low <= 50-day x 1.01, close above it);
        5-day volume below the 50-day average (dry-up); buy-stop above the touch bar (3 bars); stop min(low, 50-day) - 0.5 ATR; skip if risk > 8 % (his loss rule).
  QM    Minervini / Kullamagi 10-20 day "surf": a prior move >= 30 % within 60 sessions, 10 EMA > 20 EMA > 50-day all rising, close within 15 % of the 20-day high;
        the low touches the 20 EMA (<= 20 EMA x 1.005) with the close above the 50-day, volume below average; buy-stop above the bar (3 bars); stop the bar's low
        - 0.1 ATR, skipped if wider than 1.5 ATR (his "stop no more than ~1.5 ADR"). Own exit: the first close below the 20-day SMA, or the stop.
  BROOKS Al Brooks High 2 at the 20 EMA (M2B): a strong bull trend (20 EMA rising over 10 bars, close above it on >= 15 of the 20 bars before the pullback); from the
        20-bar high, a first leg down, a bar with a higher high (H1), then a lower low (second leg) within 0.5 ATR of the 20 EMA and above the trend's prior swing low;
        entry one tick above the signal bar when the next bar exceeds it; stop under the second-leg low - 0.1 ATR. Own exit: a test of the prior high, or the stop, cap 20.
  BASE  no pattern: every 10th session that close > 50-day > 200-day (both rising); buy the next open; stop 2 ATR under; the ladder. The bar every pullback must beat.
Usage: python3 r199_pullback_schools.py <part> <nparts>"""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import e2_features as F
from surge_setup_v2 import exits as X

COST = 0.005
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]


def ema(x, n): return pd.Series(x).ewm(span=n, adjust=False).mean().values
def sma(x, n): return pd.Series(x).rolling(n).mean().values
def wilder(x, n): return pd.Series(x).ewm(alpha=1.0 / n, adjust=False).mean().values


def adx14(h, l, c):
    pc = np.r_[np.nan, c[:-1]]; ph = np.r_[np.nan, h[:-1]]; pl = np.r_[np.nan, l[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    up, dn = h - ph, pl - l
    pdm = np.where((up > dn) & (up > 0), up, 0.0); mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    atr = wilder(np.nan_to_num(tr), 14); pdi = 100 * wilder(pdm, 14) / atr; mdi = 100 * wilder(mdm, 14) / atr
    dx = 100 * np.abs(pdi - mdi) / np.where(pdi + mdi > 0, pdi + mdi, np.nan)
    return wilder(np.nan_to_num(dx), 14), pdi, mdi


def rsi(c, n):
    d = np.diff(c, prepend=c[0]); g = wilder(np.where(d > 0, d, 0.0), n); ls = wilder(np.where(d < 0, -d, 0.0), n)
    return 100 - 100 / (1 + g / np.where(ls > 0, ls, 1e-12))


def ladder(b, k, fill, st, H=60):
    R = fill - st
    if R <= 0: return None
    if b.c[k] < st:
        return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "exit": "fill_day", "held": 0, "end": k}
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": None, "t2": None}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED":
            return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"], "end": q}
    return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end", "held": b.n - 1 - k, "end": b.n - 1}


def own_target(b, k, fill, st, tgt, cap):
    """Stop or target (intraday, stop first if both), else the close at the cap."""
    R = fill - st
    for q in range(k, min(b.n, k + cap + 1)):
        if q > k and b.o[q] <= st: return (float(b.o[q]) - fill) / R - COST * fill / R
        if b.l[q] <= st: return (st - fill) / R - COST * fill / R
        if tgt is not None and b.h[q] >= tgt: return ((max(float(b.o[q]), tgt) if q > k else tgt) - fill) / R - COST * fill / R
    q = min(b.n - 1, k + cap); return (float(b.c[q]) - fill) / R - COST * fill / R


def own_ma_exit(b, k, fill, st, ma, cap=120):
    R = fill - st
    for q in range(k, min(b.n, k + cap + 1)):
        if q > k and b.o[q] <= st: return (float(b.o[q]) - fill) / R - COST * fill / R
        if b.l[q] <= st: return (st - fill) / R - COST * fill / R
        if q > k and b.c[q] < ma[q]: return (float(b.c[q]) - fill) / R - COST * fill / R
    q = min(b.n - 1, k + cap); return (float(b.c[q]) - fill) / R - COST * fill / R


def buystop(b, t, entry, valid):
    for k in range(t + 1, min(t + 1 + valid, b.n)):
        if b.o[k] > entry * 1.03: return None, "gap"
        if b.h[k] >= entry: return k, max(float(b.o[k]), entry)
    return None, "not_triggered"


out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    o, h, l, c, v = (np.asarray(x, float) for x in (b.o, b.h, b.l, b.c, b.v))
    atr = np.asarray(b.atr14, float); e10, e13, e20, e26 = ema(c, 10), ema(c, 13), ema(c, 20), ema(c, 26)
    s5, s20, s50, s150, s200 = sma(c, 5), sma(c, 20), sma(c, 50), sma(c, 150), sma(c, 200)
    adx, pdi, mdi = adx14(h, l, c); r2 = rsi(c, 2); fi2 = ema(np.r_[0.0, np.diff(c)] * v, 2)
    va50 = np.asarray(b.vavg50, float); v5 = sma(v, 5)
    hi252 = pd.Series(h).rolling(252, min_periods=200).max().values; lo252 = pd.Series(l).rolling(252, min_periods=200).min().values
    hi20 = pd.Series(h).rolling(20).max().values
    wk = pd.Series(c, index=pd.to_datetime(pd.Series(b.date).astype(str))).resample("W-FRI").last().dropna()
    we = wk.ewm(span=13, adjust=False).mean(); wrise = (we > we.shift(1))
    dates = pd.to_datetime(pd.Series(b.date).astype(str))
    wk_up = np.array([bool(wrise[wrise.index < (dt - pd.Timedelta(days=dt.weekday()))].iloc[-1]) if (wrise.index < (dt - pd.Timedelta(days=dt.weekday()))).any() else False for dt in dates])
    tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    free = {k: 0 for k in ("HG", "RSI2", "ELDER", "ONEIL", "QM", "BROOKS", "BASE")}
    lastbo = -999; touched = False
    bro = None                                                                              # Brooks pullback state
    r14 = np.asarray(b.rsi14, float)
    def rec(name, t, k, fill, st, extra):
        res = ladder(b, k, fill, st)
        if res is None: return
        free[name] = res["end"] + 1
        w = ladder(b, k, fill, fill - 2.0 * float(atr[t])) or {}                         # the same entry with the baseline's 2-ATR stop: only the entry differs
        hb_ = int(t - 20 + np.argmax(h[t - 20:t + 1]))
        out.append({"setup": name, "symbol": s, "date": str(b.date[t])[:10], "risk_pct": 100 * (fill - st) / fill, **res, **extra, "net_r_w": w.get("net_r"),
                    "rsi_min10": float(np.nanmin(r14[max(hb_, t - 10):t + 1])), "depth_atr": float((h[hb_] - min(l[t], l[t - 1])) / atr[t]),
                    "ema20_gap": float((min(l[t], l[t - 1]) - e20[t]) / atr[t])})
    for t in range(260, b.n - 1):
        if not np.isfinite(atr[t]) or atr[t] <= 0: continue
        if c[t] >= np.nanmax(h[max(0, t - 252):t]) and t > 252: lastbo, touched = t, False   # a close at a new 52-week high
        liquid = tv[t] >= 50.0
        if not liquid: continue
        A = float(atr[t])
        # HOLY GRAIL
        if t >= free["HG"] and adx[t] > 30 and adx[t] > adx[t - 5] and pdi[t] > mdi[t] and l[t] <= e20[t] and l[t - 1] > e20[t - 1]:
            e, st = h[t] * 1.001, l[t] - 0.25 * A
            k, fill = buystop(b, t, e, 3)
            if k is not None:
                tgt = float(np.max(h[t - 20:t])); rec("HG", t, k, fill, st, {"own_r": own_target(b, k, fill, st, tgt if tgt > fill else None, 20)})
        # CONNORS RSI(2)
        if t >= free["RSI2"] and c[t] > s200[t] and c[t] < s5[t] and r2[t] < 10:
            q = t + 1
            while q < b.n - 1 and q - t < 20 and not (c[q] > s5[q]): q += 1
            ret = c[q] / c[t] - 1 - COST
            free["RSI2"] = q + 1
            out.append({"setup": "RSI2", "symbol": s, "date": str(b.date[t])[:10], "ret": ret, "held": q - t, "rsi2": float(r2[t]), "end": q})
        # ELDER value zone
        if t >= free["ELDER"] and wk_up[t] and e13[t] > e26[t] and fi2[t] < 0 and l[t] <= e13[t] and c[t] >= e26[t]:
            e, st = h[t] * 1.001, float(np.min(l[t - 2:t + 1])) - 0.25 * A
            k, fill = buystop(b, t, e, 1)
            if k is not None: rec("ELDER", t, k, fill, st, {})
        # O'NEIL first pullback to the 50-day after a breakout
        tmpl = c[t] > s50[t] > s150[t] > s200[t] and s200[t] > s200[t - 21] and c[t] >= 1.25 * lo252[t] and c[t] >= 0.75 * hi252[t]
        if lastbo > 0 and 5 <= t - lastbo <= 60 and not touched and l[t] <= s50[t] * 1.01:
            if t >= free["ONEIL"] and tmpl and c[t] > s50[t] and v5[t] < va50[t]:
                e, st = h[t] * 1.001, min(l[t], s50[t]) - 0.5 * A
                if (e - st) / e <= 0.08:
                    k, fill = buystop(b, t, e, 3)
                    if k is not None: rec("ONEIL", t, k, fill, st, {})
            touched = True
        # MINERVINI / KULLAMAGI surf on the 10-20 day
        if t >= free["QM"] and t >= 80:
            prior = c[t - 60:t].max() / max(l[t - 60:t - 5].min(), 1e-9) - 1 if t > 65 else 0
            if (prior >= 0.30 and e10[t] > e20[t] > s50[t] and e10[t] > e10[t - 5] and e20[t] > e20[t - 5] and s50[t] > s50[t - 10]
                    and c[t] >= 0.85 * hi20[t] and l[t] <= e20[t] * 1.005 and c[t] > s50[t] and v[t] < va50[t]):
                e, st = h[t] * 1.001, l[t] - 0.1 * A
                if e - st <= 1.5 * A:
                    k, fill = buystop(b, t, e, 3)
                    if k is not None: rec("QM", t, k, fill, st, {"own_r": own_ma_exit(b, k, fill, st, s20)})
        # BROOKS High 2 at the 20 EMA
        hb = int(t - 20 + np.argmax(h[t - 20:t + 1]))
        if bro is None or bro["hb"] != hb:
            strong = e20[hb] > e20[hb - 10] and np.sum(c[hb - 20:hb] > e20[hb - 20:hb]) >= 15
            bro = {"hb": hb, "strong": strong, "L1": None, "h1": False, "L2": None, "low_before": float(np.min(l[max(0, hb - 40):hb - 3]))} if hb < t else None
        if bro is not None and bro["strong"] and t > bro["hb"] and t >= free["BROOKS"]:
            if not bro["h1"]:
                bro["L1"] = min(bro["L1"] or np.inf, l[t])
                if h[t] > h[t - 1] and t - 1 > bro["hb"]: bro["h1"] = True
            else:
                if l[t] < bro["L1"]:
                    bro["L2"] = min(bro["L2"] or np.inf, l[t]); bro["sig"] = t
                elif bro["L2"] is not None and h[t] > h[t - 1] and bro.get("sig") == t - 1:
                    L2 = bro["L2"]; q = t - 1
                    if abs(L2 - e20[q]) <= 0.5 * atr[q] and L2 > bro["low_before"]:
                        e = h[q] * 1.001; st = L2 - 0.1 * atr[q]
                        if o[t] <= e * 1.03:
                            fill = max(float(o[t]), e)
                            rec("BROOKS", q, t, fill, st, {"own_r": own_target(b, t, fill, st, float(h[bro["hb"]]) if h[bro["hb"]] > fill else None, 20)})
                    bro["strong"] = False                                                   # one High 2 per pullback
        # BASELINE
        if t >= free["BASE"] and t % 10 == 0 and c[t] > s50[t] > s200[t] and s50[t] > s50[t - 10] and s200[t] > s200[t - 20]:
            k = t + 1; fill = float(o[k]); rec("BASE", t, k, fill, fill - 2 * A, {})
    if i % 25 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r199/p_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

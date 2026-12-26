"""R-195 (owner, 26 Dec 2026 12:34 IST: "Wychoff not working is a concern, research more how it creates an edge and then take an appropriate action").
Research only, local price copy (csv_clean Dec 2018 - Dec 2026, survivor-only, liquid stocks >= Rs 50 crore a day).

Event = an accumulation trading range and its sign of strength (SOS), deliberately broad so the Wyckoff 'edge sources' can be tested as tags:
  decline   the 60 sessions before the range start reached >= 15 % above the range low
  range     20-120 sessions, depth (top - low) / top <= 30 %, the top = the highest high of the first 15 sessions (the automatic rally / creek), no close above
            the top before the SOS
  SOS       the first close above the top on >= 1.5x volume, closing in the top 30 % of its bar
Tags (each from bars <= the SOS bar):
  rs_range       stock return over the range minus the equal-weight liquid-universe return over the same sessions (Wyckoff: relative strength / absorption)
  rs_63          63-session relative strength vs the universe at the SOS
  mkt_up         the universe equal-weight index above its rising 50-day average at the SOS (trade with the market)
  cause          range length (sessions) - cause and effect
  absorption     up-day volume / down-day volume inside the range (> 1 = demand absorbing supply)
  st_dry         the lowest-low retest in the range's last half came on lower volume than the climax low (secondary test on lighter volume)
  spring         a low under the range low reclaimed by a close within 3 bars, in the range
  lps            the shared pullback-and-turn step after the SOS (retest.run with the creek), and its outcome
Outcomes: forward 20 / 60 / 120-session returns from the SOS close and from the LPS entry, minus the same-day universe mean (excess); trades on the live harness
(levels v2, horizon 250, ladder exit, 0.5 % cost) for the SOS buy-stop (stop = range low - 0.5 ATR, and the tighter LPS stop)."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X, retest as RT
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import vol_ratio, close_top
from surge_setup_v2.orchestrator import chase_ok
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
df["trade_date"] = pd.to_datetime(df.trade_date)
px = df.pivot(index="trade_date", columns="symbol", values="close").sort_index()
tvw = (df.assign(tv=df.close * df.volume / 1e7).pivot(index="trade_date", columns="symbol", values="tv").sort_index().rolling(20).median())
ret1 = px.pct_change().where(tvw.shift(1) >= 50)
uidx = (1 + ret1.mean(axis=1).fillna(0)).cumprod()                                      # equal-weight liquid-universe index
u50 = uidx.rolling(50).mean()
syms = sorted(df.symbol.unique())[part::nparts]
H, MINRR = 250, 1.5

def walk(b, k, fill, st, lv):
    R = fill - st
    if R <= 0: return None
    if b.c[k] < st: return X.net_r((float(b.c[k]) - fill) / R, fill, R)
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED": return ch["net_r"]
    return X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R)

def trade(b, P, kbar, entry, stop, rl, rh):
    pool, proj = U.target_pools(b, P, kbar, entry, [(rh + (rh - rl), "range height above the creek (measured move)")])
    lv = U.levels(entry, stop, H, MINRR, pool, (rl, rh), proj)
    if "reject" in lv: return {"rej": lv["reject"]}
    if not chase_ok(entry, float(b.c[kbar])): return {"rej": "chase"}
    for q in range(kbar + 1, min(kbar + 4, b.n)):
        if b.o[q] > entry * 1.03: return {"rej": "gap"}
        if b.h[q] >= entry: return {"r": walk(b, q, max(float(b.o[q]), entry), stop, lv)}
    return {"rej": "not_triggered"}

out = []
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 400: continue
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]].assign(trade_date=d.trade_date.dt.date))
    except Exception: continue
    P = Pivots(b); n = b.n; dates = pd.DatetimeIndex(d.trade_date)
    tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    ui = uidx.reindex(dates).values; u5 = u50.reindex(dates).values
    last_sos = -999
    for k in range(200, n - 1):
        if k - last_sos < 20 or not tv[k] >= 50: continue
        vk = vol_ratio(b, k)
        if vk is None or vk < 1.5 or not close_top(b, k, 0.30): continue
        found = None
        for L in range(20, 121):                                                          # the longest valid range ending at k-1, shortest first scan
            s0 = k - L
            if s0 < 70: break
            top = float(np.max(b.h[s0:s0 + 15])); lo = float(np.min(b.l[s0:k]))
            if not (b.c[k] > top and np.all(b.c[s0:k] <= top)): continue
            if (top - lo) / top > 0.30: continue
            if float(np.max(b.h[s0 - 60:s0])) < 1.15 * lo: continue
            found = (s0, top, lo)
        if found is None: continue
        s0, top, lo = found; last_sos = k; L = k - s0
        a = float(b.atr14[k]); rr = b.c[s0:k + 1]
        up = np.diff(b.c[s0 - 1:k]) > 0
        vv = b.v[s0:k]
        absorb = float(vv[up].sum() / max(vv[~up].sum(), 1.0))
        sc_bar = s0 + int(np.argmin(b.l[s0:k])); half = s0 + L // 2
        st_bar = half + int(np.argmin(b.l[half:k])) if k > half else None
        st_dry = bool(st_bar is not None and st_bar != sc_bar and b.v[st_bar] < b.v[sc_bar])
        spring = any(b.l[q] < lo + 1e-9 and q > s0 + 15 and any(b.c[j] > lo for j in range(q, min(q + 4, k))) for q in range(s0 + 15, k)) and bool(np.min(b.l[s0 + 15:k]) <= lo + 1e-9)
        ev = {"symbol": s, "date": str(b.date[k])[:10], "y": int(str(b.date[k])[:4]), "cause": L, "depth": round(100 * (top - lo) / top, 1),
              "rs_range": round(100 * ((b.c[k - 1] / b.c[s0] - 1) - (ui[k - 1] / ui[s0] - 1)), 2) if np.isfinite(ui[s0]) and np.isfinite(ui[k - 1]) else np.nan,
              "rs_63": round(100 * ((b.c[k] / b.c[k - 63] - 1) - (ui[k] / ui[k - 63] - 1)), 2) if np.isfinite(ui[k - 63]) else np.nan,
              "mkt_up": bool(np.isfinite(u5[k]) and ui[k] > u5[k] and u5[k] > u5[k - 10]), "absorption": round(absorb, 3), "st_dry": st_dry, "spring": spring, "sos_vol": round(vk, 2)}
        for hz in (20, 60, 120):
            if k + hz < n: ev[f"r{hz}"] = 100 * (b.c[k + hz] / b.c[k] - 1); ev[f"u{hz}"] = 100 * (ui[k + hz] / ui[k] - 1)
        t1 = trade(b, P, k, float(b.h[k]) * 1.0025, lo - 0.5 * a, lo, top); ev["sos_r"] = t1.get("r"); ev["sos_rej"] = t1.get("rej")
        lps = None
        for tt in range(k + 1, min(k + 60, n - 1)):
            r = RT.run(b, tt, k, top, a, min_pull_atr=1.0)
            if r["state"] == "armed":
                lps = tt; t2 = trade(b, P, tt, float(b.h[tt]) * 1.0025, float(r["stop"]), lo, top); ev["lps_r"] = t2.get("r"); ev["lps_rej"] = t2.get("rej")
                for hz in (20, 60, 120):
                    if tt + hz < n: ev[f"lr{hz}"] = 100 * (b.c[tt + hz] / b.c[tt] - 1); ev[f"lu{hz}"] = 100 * (ui[tt + hz] / ui[tt] - 1)
                break
            if r["state"] in ("dead", "new_structure", "expired", "stale"):
                ev["lps_state"] = r["state"]; break
        ev["lps"] = lps is not None
        out.append(ev)
pickle.dump(out, open(f"/home/claude/r195/w_{part}.pkl", "wb")); print("done", part, len(out))

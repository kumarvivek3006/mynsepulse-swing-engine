"""R-193 study (owner, 26 Dec 2026 09:56 IST): "how it works when a stock in downtrend takes a support at either daily/weekly/monthly 200 ema and then accumulation
starts for trend reversal towards upward direction forming a reversal pattern". Research only, local price copy (csv_clean 2019-09 .. 2026-12, survivor-only).

Event (point in time, bars <= the decision bar):
  downtrend   close <= 80 % of the 52-week high and the 50-day average falling (below its value 20 sessions earlier) on the touch bar
  support     the 200 EMA (daily, or weekly from the last COMPLETED week): price was above it within the 60 sessions before, and the touch bar's low reaches
              EMA + 0.25 ATR while its close stays above EMA - 1 ATR. One touch per symbol and level per 60 sessions.
              Weekly 200 EMA is used only once 200 weeks of history exist (from about mid-2023). Monthly 200 EMA needs ~17 years: not testable on this data.
  accumulation  a range of 15-80 sessions after the touch that holds the support (no low under EMA_touch - 1.5 ATR), at most 25 % deep
  reversal    the first close above the range high on >= 1.5x volume, closing in the top 30 % of the bar (sign of strength); tagged: higher low (second-half
              low above first-half low), volume dry-up (second half's volume below the first half's)
Trade: the live harness - buy-stop above the breakout bar's high + 0.25 % valid 3 sessions (a gap > 3 % = no entry), stop = range low - 0.5 ATR, levels v2
(U.target_pools + U.levels, horizon 250 sessions, min R:R 1.5, the range-height projection never gates), chase rule, ladder exit (exits.step), 0.5 % cost.
Also: forward returns 20 / 60 / 120 sessions from the fill vs the same-day mean of all liquid stocks (excess).
Entry variants: A breakout buy-stop, stop = range low - 0.5 ATR (above); B breakout buy-stop, stop = the breakout bar's low - 0.5 ATR; C the owner's: the first
pullback after the breakout to the range top (the last swing high) or the rising 20 EMA, the shared retest step (retest.run: pullback >= 1 ATR, reversal bar
within 5 sessions), stop = the pullback low - 0.5 ATR."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ.update({"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2"})
import e2_features as F
from surge_setup_v2 import unified as U, exits as X
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.definitions import vol_ratio, close_top
from surge_setup_v2.orchestrator import chase_ok
from surge_setup_v2 import retest as RT
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
H, MINRR = 250, 1.5

def walk(b, k, fill, st, lv):
    R = fill - st
    if R <= 0: return {"rejected": "bad_R"}
    if b.c[k] < st: return {"net_r": X.net_r((float(b.c[k]) - fill) / R, fill, R), "exit": "fill_day"}
    row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
    for q in range(k + 1, b.n):
        ch = X.step(row, b, q); row.update(ch)
        if ch.get("state") == "CLOSED": return {"net_r": ch["net_r"], "exit": ch["exit_reason"], "held": ch["sessions_held"]}
    return {"net_r": X.net_r((float(b.c[b.n - 1]) - fill) / R, fill, R), "exit": "open_at_end"}

out = []; t0c = time.time()
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 400: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"])
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]].assign(trade_date=d.trade_date.dt.date))
    except Exception: continue
    P = Pivots(b); n = b.n
    tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    ema_d = d["close"].ewm(span=200, adjust=False).mean().values
    wk = d.set_index("trade_date")["close"].resample("W-FRI").last().dropna()
    ew = wk.ewm(span=200, adjust=False).mean()
    ew[np.arange(len(ew)) < 200] = np.nan                                                # 200 weeks of history first
    ew_prev = ew.shift(1)                                                                # the last COMPLETED week as of any day in the current week
    wk_idx = d["trade_date"].dt.to_period("W-FRI").dt.end_time.dt.normalize()
    ema_w = ew_prev.reindex(pd.DatetimeIndex(wk_idx.values).normalize()).values if len(ew_prev) else np.full(n, np.nan)
    ema_w = pd.Series(ew_prev.values, index=ew_prev.index.normalize()).reindex(pd.DatetimeIndex(wk_idx.values)).values
    hi252 = pd.Series(b.h).rolling(252, min_periods=200).max().values
    for kind, L in (("daily", ema_d), ("weekly", ema_w)):
        last_touch = -999
        t = 260
        while t < n - 90:
            a = b.atr14[t]
            if not (np.isfinite(L[t]) and np.isfinite(a) and a > 0 and tv[t] >= 50 and t - last_touch >= 60):
                t += 1; continue
            down = bool(b.c[t] <= 0.80 * hi252[t] and b.sma50[t] < b.sma50[t - 20])
            above_before = bool(np.any(b.c[t - 60:t] > L[t - 60:t]))
            touch = bool(b.l[t] <= L[t] + 0.25 * a and b.c[t] >= L[t] - 1.0 * a)
            if not (down and above_before and touch):
                t += 1; continue
            last_touch = t; lvl = float(L[t]); floor = lvl - 1.5 * float(a)
            ev = {"symbol": s, "kind": kind, "touch_date": str(b.date[t])[:10], "y": int(str(b.date[t])[:4]), "drop_pct": round(100 * (1 - b.c[t] / hi252[t]), 1)}
            res = None
            for k in range(t + 15, min(t + 81, n - 1)):
                if b.l[k] < floor or b.c[k] < floor:
                    res = {"outcome": "support_broken", "k": k}; break
                rh = float(np.max(b.h[t:k])); rl = float(np.min(b.l[t:k]))
                if (rh - rl) / rh > 0.25:
                    res = {"outcome": "range_too_deep", "k": k}; break
                vr = vol_ratio(b, k)
                if b.c[k] > rh and b.c[k - 1] <= rh and vr is not None and vr >= 1.5 and close_top(b, k, 0.30):
                    mid = (t + k) // 2
                    hl = bool(np.min(b.l[mid:k]) > np.min(b.l[t:mid]))
                    dry = bool(np.mean(b.v[mid:k]) < np.mean(b.v[t:mid]))
                    res = {"outcome": "breakout", "k": k, "range_len": k - t, "range_depth": round(100 * (rh - rl) / rh, 1), "higher_low": hl, "dry_up": dry, "sos_vol": round(vr, 2)}
                    break
            if res is None: res = {"outcome": "no_breakout_in_80"}
            ev.update({kk: vv for kk, vv in res.items() if kk != "k"})
            if res["outcome"] == "breakout":
                k = res["k"]; ak = float(b.atr14[k]); rh = float(np.max(b.h[t:k])); rl = float(np.min(b.l[t:k]))
                entry, stop = float(b.h[k]) * 1.0025, rl - 0.5 * ak
                ev.update({"breakout_date": str(b.date[k])[:10], "risk_pct": round(100 * (entry - stop) / entry, 2)})
                pool, proj = U.target_pools(b, P, k, entry, [(rh + (rh - rl), "range height above the range high (measured move)")])
                lv = U.levels(entry, stop, H, MINRR, pool, (rl, rh), proj)
                if "reject" in lv: ev["rejected"] = lv["reject"]
                elif not chase_ok(entry, float(b.c[k])): ev["rejected"] = "chase"
                else:
                    ev["rejected"] = "not_triggered"
                    for q in range(k + 1, min(k + 4, n)):
                        if b.o[q] > entry * 1.03: ev["rejected"] = "gap_over_3pct"; break
                        if b.h[q] >= entry:
                            fill = max(float(b.o[q]), entry); ev.pop("rejected", None)
                            ev.update({"fill_date": str(b.date[q])[:10], **walk(b, q, fill, stop, lv)})
                            for hz in (20, 60, 120):
                                if q + hz < n: ev[f"ret{hz}"] = round(100 * (b.c[q + hz] / fill - 1), 2)
                            break
                def trade(entry, stop, kbar, tag):
                    pool, proj = U.target_pools(b, P, kbar, entry, [(rh + (rh - rl), "range height above the range high (measured move)")])
                    lv = U.levels(entry, stop, H, MINRR, pool, (rl, rh), proj)
                    if "reject" in lv: return {f"{tag}_rejected": lv["reject"]}
                    if not chase_ok(entry, float(b.c[kbar])): return {f"{tag}_rejected": "chase"}
                    for q in range(kbar + 1, min(kbar + 4, n)):
                        if b.o[q] > entry * 1.03: return {f"{tag}_rejected": "gap_over_3pct"}
                        if b.h[q] >= entry:
                            r = walk(b, q, max(float(b.o[q]), entry), stop, lv)
                            return {f"{tag}_{kk}": vv for kk, vv in r.items()} | {f"{tag}_risk": round(100 * (entry - stop) / entry, 2)}
                    return {f"{tag}_rejected": "not_triggered"}
                ev.update(trade(float(b.h[k]) * 1.0025, float(b.l[k]) - 0.5 * ak, k, "B"))
                cres = None
                for tt in range(k + 1, min(k + RT.HORIZON, n - 1)):
                    r = RT.run(b, tt, k, rh, ak, min_pull_atr=1.0)
                    if r["state"] == "armed":
                        cres = trade(float(b.h[tt]) * 1.0025, float(r["stop"]), tt, "C") | {"C_date": str(b.date[tt])[:10], "C_rev": r["rev"]}
                        break
                    if r["state"] in ("dead", "new_structure", "expired", "stale"):
                        cres = {"C_rejected": "no_lps_" + r["state"]}; break
                ev.update(cres or {"C_rejected": "no_lps_end"})
                # forward returns from the breakout close regardless of the trade gates (the pattern itself)
                for hz in (20, 60, 120):
                    if k + hz < n: ev[f"pat_ret{hz}"] = round(100 * (b.c[k + hz] / b.c[k] - 1), 2)
            out.append(ev)
            t += 1
pickle.dump(out, open(f"/home/claude/r193/ev_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0c))

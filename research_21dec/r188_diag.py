"""R-188 diagnostics (research only): how the breakout pullback's support / reversal / entry rules and the Wyckoff LPS rules behave on 2019-26 data."""
import os, sys, pickle
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"
import e2_features as F
from surge_setup_v2 import bo_pullback as BP, wyckoff_acc as WY
from surge_setup_v2.definitions import vol_ratio, close_top, candle
part, nparts = int(sys.argv[1]), int(sys.argv[2])
df = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv").rename(columns={"adj_open": "open", "adj_high": "high", "adj_low": "low", "adj_close": "close"})
syms = sorted(df.symbol.unique())[part::nparts]
wy = pd.DataFrame(pickle.load(open("/home/claude/r187/out_0.pkl", "rb")) + pickle.load(open("/home/claude/r187/out_1.pkl", "rb")))
wy = wy[(wy.setup == "WYCKOFF_ACC") & (wy.variant == "off")]
BO, W = [], []
for s in syms:
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values
    hh15 = pd.Series(b.h).rolling(15).max().shift(1).values
    for k in range(260, b.n - 16):
        if not (tv[k] >= 50 and b.c[k] > hh15[k] * 0.98): continue
        vr = vol_ratio(b, k)
        if vr is None or vr < 1.5 or not close_top(b, k, 0.25): continue
        base = BP.base_before(b, k)
        if base is None: continue
        piv, blo, n = base
        if not (b.c[k] > piv and b.c[k - 1] <= piv): continue
        a = float(b.atr14[k]); rec = {"symbol": s, "date": str(b.date[k]), "ext_pct": 100 * (b.c[k] / piv - 1), "atr_pct": 100 * a / piv}
        fail = None; touch = None; pl = np.inf; pl_bar = None
        for q in range(k + 1, k + 16):
            if b.l[q] < pl: pl, pl_bar = float(b.l[q]), q
            if touch is None and b.l[q] <= piv * 1.01: touch = q
            if b.c[q] < piv - 0.5 * a: fail = q; break
        rec.update(fail=fail is not None, touched_1pct=touch is not None, pl_atr=(pl - piv) / a, pl_ema=(pl - b.ema20[pl_bar]) / a,
                   high_before_pl=float(max(b.h[k:pl_bar + 1])))
        if touch is not None:
            atr_t = float(b.atr14[touch])
            rec.update(touch_rev=bool(close_top(b, touch, 0.30) or candle(b, touch, atr_t) is not None), touch_red=bool(b.c[touch] < b.o[touch]),
                       lower_after=bool(any(b.l[q] < b.l[touch] for q in range(touch + 1, min(touch + 4, b.n)))),
                       wick_below_stop=bool(any(b.l[q] < piv - 0.5 * a and b.c[q] >= piv - 0.5 * a for q in range(touch, min(touch + 6, b.n)))))
        BO.append(rec)
    for _, r in wy[wy.symbol == s].iterrows():
        ix = np.where(b.date == np.datetime64(r.date))[0]
        if not len(ix): continue
        t = int(ix[0]); w = WY.events(b, t)
        if w is None: continue
        a = float(b.atr14[t]); kk = w["sos_bar"]; top = float(max(b.h[kk:t + 1]))
        W.append({"symbol": s, "date": r.date, "c_over_ar_atr": (b.c[t] - w["ar"]) / a, "l_over_ar_atr": (b.l[t] - w["ar"]) / a,
                  "retrace_of_sos_leg": (top - b.l[t]) / (top - w["spring"]) if top > w["spring"] else np.nan,
                  "pullback_bar": bool(b.l[t] < b.l[t - 1]), "lowest_since_sos": bool(b.l[t] <= min(b.l[kk + 1:t + 1])),
                  "near_ema20": bool(abs(b.l[t] - b.ema20[t]) <= 0.5 * a), "risk_spring": 100 * (b.h[t] * 1.0025 - (w["spring"] - a)) / b.h[t],
                  "risk_ar": 100 * (b.h[t] * 1.0025 - (w["ar"] - 0.5 * a)) / b.h[t], "risk_ema": 100 * (b.h[t] * 1.0025 - (b.ema20[t] - 0.5 * a)) / b.h[t],
                  "range_len": w["spring_bar"] - w["sc_bar"], "sc_vol": vol_ratio(b, w["sc_bar"]), "rangeheight_atr": (w["ar"] - w["sc"]) / a, "days_after_sos": t - kk,
                  "in_markup": bool(b.c[t] > w["ar"] + 2 * a)})
pickle.dump((BO, W), open(f"/home/claude/r188/diag_{part}.pkl", "wb")); print("done", part, len(BO), len(W))

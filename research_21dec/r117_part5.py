"""r117_part5.py — R-117 Part 5: the STRICTER 'same-setup' control. For every filled v3-plan trade of the complete-stack replay, two controls drawn from stocks that PASS THE BASIC SETUP SCREEN on that report day
(Stage 2, close within 3% of the 52-week high, a volume surge >= 1.5x the 50-day average in the last 5 sessions) but were NOT surfaced by the engine (so not READY, not WATCHLIST: not picked). Matched on date, then
industry / ATR% quintile / turnover quintile (relaxed in that order, as the original). The control trade uses the picked trade's stop distance in ATR and T1/T2 in R, next-open entry, same exit policy and costs.
Research only. Usage:  python3 -I r117_part5.py DIR OUT.pkl PART PARTS COMPLETE.pkl..."""
import os
import pickle
import sys
import zlib

sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
os.environ["SURGE_V3C"] = "shadow"
import numpy as np                                                                  # noqa: E402
import e2_features as F                                                             # noqa: E402
import surge_harness as H                                                           # noqa: E402
import surge_layers_a as LA                                                         # noqa: E402
import surge_v3_csv as CV                                                           # noqa: E402
import surge_v3c_replay as RP                                                       # noqa: E402
import r117_common as C                                                             # noqa: E402

NEAR_PCT, VOL_X = 3.0, 1.5


def setup_ok(b, j):
    if j < 260:
        return False
    try:
        st, _ = LA.stage_of(b, j)
    except Exception:                                                               # noqa: BLE001
        return False
    if st != 2:
        return False
    hi52 = float(np.max(b.h[j - 251:j + 1]))
    if not np.isfinite(hi52) or hi52 <= 0 or (hi52 - b.c[j]) / hi52 * 100.0 > NEAR_PCT:
        return False
    avg50 = float(np.mean(b.v[j - 49:j + 1]))
    return avg50 > 0 and float(np.max(b.v[j - 4:j + 1])) / avg50 >= VOL_X


def main(directory, out, part, parts, paths):
    recs = C.load(paths)
    days = sorted({r["day"] for r in recs})[part::parts]
    byday = {}
    for r in recs:
        if r["day"] in days:
            byday.setdefault(r["day"], []).append(r)
    ctx = CV.load_ctx(directory)
    bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    industry = dict(getattr(ctx.data, "industry", {}) or {})
    cost = H.IndianDelivery("owner")
    res = {}
    import datetime as dt
    for di, day in enumerate(days):
        as_of = dt.date.fromisoformat(day)
        attrs = RP.universe_attrs(bars, industry, as_of)
        for s, a in attrs.items():
            a["setup"] = setup_ok(bars[s], a["j"])
        surfaced = {r["symbol"] for r in byday[day]}
        atrs = [a["atr_pct"] for a in attrs.values()]
        liqs = [a["liq"] for a in attrs.values() if a["liq"] is not None]
        pool = [(s, a) for s, a in attrs.items() if a["setup"] and s not in surfaced and a["liq"] is not None]
        for r in byday[day]:
            t = (r.get("var") or {}).get("v3")
            lv = (r.get("var_levels") or {}).get("v3")
            if not t or not t[2] or not lv or not lv.get("t1") or t[10] <= t[11]:
                continue
            me = attrs.get(r["symbol"])
            if me is None or me["liq"] is None:
                continue
            atr = float(bars[r["symbol"]].atr14[r["j"]])
            if not np.isfinite(atr) or atr <= 0:
                continue
            qa, ql = RP._q(atrs, me["atr_pct"]), RP._q(liqs, me["liq"])
            rng = np.random.default_rng(zlib.crc32(f"{day}|{r['symbol']}|S".encode()))
            chosen, level = [], -1
            for lvl in range(4):
                cand = [s for s, a in pool if (lvl >= 3 or a["ind"] == me["ind"] or me["ind"] is None) and (lvl >= 2 or RP._q(atrs, a["atr_pct"]) == qa) and (lvl >= 1 or RP._q(liqs, a["liq"]) == ql)]
                if len(cand) >= 2:
                    chosen, level = [cand[i] for i in rng.choice(len(cand), 2, replace=False)], lvl
                    break
            if not chosen:
                continue
            d = t[10] - t[11]
            m_atr, r1, r2 = d / atr, (lv["t1"] - t[10]) / d, (lv["t2"] - t[10]) / d
            res[(day, r["symbol"], r["horizon"])] = {"level": level, "pool": len(pool), "ctrl": [(cs, RP.control_trade(bars[cs], attrs[cs]["j"], as_of, r["horizon"], m_atr, r1, r2, lv.get("ts"), cost)) for cs in chosen]}
        if (di + 1) % 20 == 0:
            print(f"{di + 1}/{len(days)} days, {len(res)} picked trades matched", flush=True)
    pickle.dump(res, open(out, "wb"))
    print("matched", len(res))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5:])

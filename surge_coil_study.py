"""
surge_coil_study.py — the extended-history calibration study for COILING and ARMED (owner's order of 15 Dec 2026, 02:00 IST). MEASUREMENT ONLY: nothing here changes a threshold, a row or a signal.

Population: every symbol with history, every 5th session from bar 260, UN-BROKEN rows only (classify() is not `ready`), Stage 1 or Stage 2, price 0 to 12% under the 52-week high (the pivot). That is the
population the live funnel throws away at `not_actionable` (the old arming study looked only at rows within 3% of the high, so it could never ask whether 3 to 8% rows are worth surfacing).
The history is whatever the database holds (2018-12-17 onwards after the extension; the run says what it used). Per row: the arming measures (with the RS / lows / closes variants), the COILING
criteria and ingredients (surge_coil.py), and three outcomes: the market-adjusted forward return from the next open to the close of session +10 / +20 / +60, whether the pivot was broken by a close inside
10 / 20 sessions (the pre-breakout surfacing value), and the buy-stop outcome (pivot + 0.25%, five sessions) as in the arming study.

Every comparison is a matched-on-volatility mean difference (ATR% quintiles), month-block bootstrap 95% interval, train half / test half by date. A group under 30 rows is `unmeasurable` (its interval
is printed but the verdict says so). Nothing is picked by this module: it prints, per parameter, the best setting on the TRAIN half and whether the TEST half confirms it with an interval above zero.
Also here (owner's item D): the day-0 breakout read-only study, close 1 to 3% over the pivot on 5x or more volume against the other day-0 breakouts.

Caveats printed every time: survivorship (today's constituents); overlapping windows (month blocks); selection among many settings (hence train / test); no costs, no stops; fundamentals not used;
delivery % exists only from Sep 2023 (the delivery features are tested on that part only); the regime period of 2018-2026 is not the future.
Run: SURGE_COILSTUDY_BOOT=1 for one boot (e2_service), result in engine_settings key surge_coil_study and `SURGE|COILSTUDY|` log lines.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

import numpy as np

import surge_arming as AR
import surge_arming_study as AS
import surge_coil as COIL

log = logging.getLogger("surge.coilstudy")
KEY = "surge_coil_study"
LOG_PREFIX = "SURGE|COILSTUDY|"
HZ = (10, 20, 60)
START_BAR, STEP, MAX_DIST = 260, 5, 12.0
SMALL_N = AS.SMALL_N
_f = AS._f


def collect(ctx, step: int = STEP, start_bar: int = START_BAR, prog=None, symbols=None) -> tuple[dict, dict]:
    """(A, D): A = one row per un-broken Stage 1/2 (symbol, day) within MAX_DIST of the pivot; D = the day-0 breakout rows. Arrays by column."""
    import e2_regime as RG
    import surge_layers_a as LA
    import surge_report as R
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    days = list(range(start_bar, len(cal) - 1, step))
    rk = P.sector_rank
    rk_arr, rk_col = rk.to_numpy(float), {c: k for k, c in enumerate(rk.columns)}
    n_sec = np.isfinite(rk_arr).sum(1)
    reg = {i: (RG.label(float(P.regime.iloc[i]["score"]))[0] if i < len(P.regime) and np.isfinite(float(P.regime.iloc[i]["score"])) else None) for i in days}
    syms = [s for s in (symbols or P.close.columns) if ctx.bars(s) is not None]
    nan = float("nan")
    cols = ["sym", "date", "month", "atr", "stage", "early2", "dist", "atr_rank", "vol_ratio", "lows", "lows_n2", "lows_40", "ma", "rs_pct", "rs_high", "rs_high63", "rs_rise", "close_range", "close_range_10",
            "sector_rank", "risk_off", "udv", "clv", "poc_in_value", "poc_vs_pct", "absorb", "shake_age", "shake_test", "obv_slope", "obv_div", "deliv_z", "deliv_acc", "deliv_dist", "coil_score",
            "c_base", "c_atr", "c_flow", "c_lows", "c_tight", "c_rs", "c_value", "failed", "brk10", "brk20", "fill_k"] + [f"fwd{h}" for h in HZ] + [f"fill{h}" for h in HZ]
    A = {c: [] for c in cols}
    dcols = ["date", "month", "atr", "ext", "relvol", "brk_age"] + [f"fwd{h}" for h in HZ]
    D = {c: [] for c in dcols}
    for si, s in enumerate(syms):
        b = ctx.bars(s)
        mk = _market(ctx.data, b)
        rs = P.rs_pct[s].to_numpy(float) if s in P.rs_pct.columns else None
        sec = P.sector_of.get(s)
        dv = ctx.deliv(s)
        for i in days:
            j = ctx.bi(s, i)
            if j is None or b.date[j] != cal[i] or np.isnan(b.atr_pct[j]) or j + 1 >= b.n or b.o[j + 1] <= 0 or np.isnan(mk[j]):
                continue
            rs_hist = rs[max(0, i - R.RS_HIGH_WINDOW):i + 1] if rs is not None else None
            trig = R.classify(b, j, rs_hist)
            fw = {}
            for h in HZ:
                ok = j + h < b.n and np.isfinite(mk[j + h])
                fw[h] = 100.0 * (b.c[j + h] / b.o[j + 1] - 1.0) - 100.0 * (mk[j + h] / mk[j] - 1.0) if ok else nan
            month = int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7])
            if trig["status"] == "ready":
                if trig.get("sessions_ago") == 0:
                    D["date"].append(cal[i]); D["month"].append(month); D["atr"].append(float(b.atr_pct[j]))
                    D["ext"].append(100.0 * (float(b.c[j]) / float(trig["pivot"]) - 1.0)); D["relvol"].append(float(trig["relvol"])); D["brk_age"].append(0.0)
                    for h in HZ:
                        D[f"fwd{h}"].append(fw[h])
                continue
            stage, _ = LA.stage_of(b, j)
            if stage not in (1, 2) or np.isnan(b.high52[j]) or b.high52[j] <= 0:
                continue
            dist = 100.0 * (float(b.high52[j]) / float(b.c[j]) - 1.0)
            if not 0.0 < dist <= MAX_DIST:
                continue
            srank = None
            if sec in rk_col and n_sec[i] >= 3 and np.isfinite(rk_arr[i, rk_col[sec]]):
                srank = int(rk_arr[i, rk_col[sec]])
            m = AR.measure(b, j, rs_hist, srank, reg[i])
            early, _v = LA._early_stage2(b, j) if stage == 2 else (False, False)
            ca = COIL.assess(b, j, stage, early, m, rs_hist, dv)
            ing, _rd = COIL.ingredient_parts(b, j, dv)
            rd = _rd
            o = rd.get("obv") or {}
            dc = ca["values"].get("delivery") or {}
            pr = rd.get("poc") or {}
            row = {"sym": s, "date": cal[i], "month": month, "atr": float(b.atr_pct[j]), "stage": float(stage), "early2": float(bool(early)), "dist": dist,
                   "atr_rank": nan if m["atr_pct_rank"] is None else m["atr_pct_rank"], "vol_ratio": nan if m["volume_ratio"] is None else m["volume_ratio"],
                   "lows": nan if m["lows_rising"] is None else float(m["lows_rising"]), "lows_n2": nan if m["lows_rising_n2"] is None else float(m["lows_rising_n2"]),
                   "lows_40": nan if m["lows_rising_40"] is None else float(m["lows_rising_40"]), "ma": nan if m["ma_alignment"] is None else float(m["ma_alignment"]),
                   "rs_pct": nan if m["rs_percentile"] is None else float(m["rs_percentile"]), "rs_high": nan if m["rs_at_high"] is None else float(m["rs_at_high"]),
                   "rs_high63": nan if m["rs_at_high_63"] is None else float(m["rs_at_high_63"]), "rs_rise": nan if m["rs_rising_20"] is None else float(m["rs_rising_20"]),
                   "close_range": nan if m["close_range_pct"] is None else m["close_range_pct"], "close_range_10": nan if m["close_range_10_pct"] is None else m["close_range_10_pct"],
                   "sector_rank": nan if srank is None else float(srank), "risk_off": 1.0 if reg[i] == "risk_off" else 0.0,
                   "udv": nan if rd.get("udvol") is None else rd["udvol"], "clv": nan if rd.get("clv") is None else rd["clv"],
                   "poc_in_value": nan if not pr else float(pr["in_value"]), "poc_vs_pct": nan if not pr else pr["close_vs_poc_pct"],
                   "absorb": nan if rd.get("absorption") is None else float(rd["absorption"]), "shake_age": nan if (rd.get("shakeout") or {}).get("age") is None else float(rd["shakeout"]["age"]),
                   "shake_test": float(bool((rd.get("shakeout") or {}).get("test_held"))), "obv_slope": nan if not o else o["slope"], "obv_div": nan if not o else float(o["divergence"]),
                   "deliv_z": nan if not dc else dc["z"], "deliv_acc": nan if not dc else float(dc["accumulation"]), "deliv_dist": nan if not dc else float(dc["distribution_warning"]),
                   "coil_score": float(ca["score"]), "c_base": float(ca["criteria"]["base"]), "c_atr": float(ca["criteria"]["atr"]), "c_flow": float(ca["criteria"]["flow"]),
                   "c_lows": float(ca["criteria"]["lows"]), "c_tight": float(ca["criteria"]["tight"]), "c_rs": float(ca["criteria"]["rs"]), "c_value": float(ca["criteria"]["value"]),
                   "failed": 1.0 if trig.get("failed_breakout") else 0.0, "fill_k": nan}
            piv = float(b.high52[j])
            for hh, key in ((10, "brk10"), (20, "brk20")):
                seg = b.c[j + 1:j + 1 + hh]
                row[key] = float(bool(len(seg) == hh and (seg > piv).any())) if j + hh < b.n else nan
            for h in HZ:
                row[f"fwd{h}"] = fw[h]
                row[f"fill{h}"] = nan
            arm = AR._tick_up(piv * (1.0 + AR.ARM_BUFFER))
            k, rets = AS.fill_outcome(b, mk, j, arm, AR.ARM_EXPIRY_SESSIONS)
            if k is not None:
                row["fill_k"] = float(k)
                for h, v in rets.items():
                    row[f"fill{h}"] = float(v)
            for c in cols:
                A[c].append(row[c])
        if prog and (si + 1) % 50 == 0:
            prog(f"{si + 1}/{len(syms)} symbols, {len(A['atr'])} rows")
    fin = lambda d: {c: (np.array(v, dtype="datetime64[D]") if c == "date" else np.array(v, dtype=object) if c == "sym" else np.array(v, dtype=float)) for c, v in d.items()}   # noqa: E731
    return fin(A), fin(D)


# ---------------------------------------------------------------------------------------------- the comparisons
def _stat(A, a, b, key, h):
    return AS.halves(A[f"{key}{h}"], a, b, A["atr"], A["month"], A["date"])


def _cmp(A, a, b) -> dict:
    """One comparison group a against group b: n, breakout rates and the matched deltas at 10 / 20 / 60 sessions (forward) and 20 (buy-stop)."""
    out = {"n_a": int(a.sum()), "n_b": int(b.sum()), "measurable": bool(a.sum() >= SMALL_N and b.sum() >= SMALL_N)}
    for key in ("brk10", "brk20"):
        ra, rb = A[key][a], A[key][b]
        out[key] = {"a": _f(np.nanmean(ra)) if np.isfinite(ra).any() else None, "b": _f(np.nanmean(rb)) if np.isfinite(rb).any() else None}
    for h in HZ:
        out[f"fwd{h}"] = _stat(A, a, b, "fwd", h)
    out["fill20"] = _stat(A, a, b, "fill", 20)
    return out


def _cells(A):
    """The boolean criteria columns, the variants included, on every row."""
    n = np.isfinite
    with np.errstate(invalid="ignore"):
        c = {"base": A["c_base"] == 1, "atr<=40": A["atr_rank"] <= 40, "atr<=30": A["atr_rank"] <= 30, "atr<=20": A["atr_rank"] <= 20, "flow": A["c_flow"] == 1, "lows(coil)": A["c_lows"] == 1,
             "tight(coil, weekly 3.5%)": A["c_tight"] == 1, "rs(coil)": A["c_rs"] == 1, "value(poc)": A["c_value"] == 1,
             "dryup<0.6": A["vol_ratio"] < 0.6, "dryup<0.7": A["vol_ratio"] < 0.7, "dryup<0.8": A["vol_ratio"] < 0.8, "dryup<0.9": A["vol_ratio"] < 0.9, "dryup<1.0": A["vol_ratio"] < 1.0,
             "lows_rising(3 pivots, 60)": A["lows"] == 1, "lows_rising(2 pivots, 60)": A["lows_n2"] == 1, "lows_rising(3 pivots, 40)": A["lows_40"] == 1,
             "rs at 126d high": A["rs_high"] == 1, "rs at 63d high": A["rs_high63"] == 1, "rs>=80": A["rs_pct"] >= 80, "rs>=85": A["rs_pct"] >= 85,
             "rs>=85 and (63d high or rising)": (A["rs_pct"] >= 85) & ((A["rs_high63"] == 1) | (A["rs_rise"] == 1)),
             "closes 5d<=2%": A["close_range"] <= 2.0, "closes 5d<=3%": A["close_range"] <= 3.0, "closes 5d<=4%": A["close_range"] <= 4.0, "closes 10d<=4%": A["close_range_10"] <= 4.0, "closes 10d<=6%": A["close_range_10"] <= 6.0,
             "ma_alignment": A["ma"] == 1, "udvol>=1.0": A["udv"] >= 1.0, "udvol>=1.2": A["udv"] >= 1.2, "clv(20d)>0": A["clv"] > 0, "close in value area": A["poc_in_value"] == 1,
             "absorption>=1": A["absorb"] >= 1, "shakeout in 30d": n(A["shake_age"]), "shakeout + low-volume test": (A["shake_test"] == 1) & n(A["shake_age"]), "obv slope>0.05": A["obv_slope"] > 0.05,
             "obv bullish divergence": A["obv_div"] == 1, "delivery accumulation (z>=0.5 in lower half)": A["deliv_acc"] == 1, "delivery distribution warning": A["deliv_dist"] == 1,
             "early Stage 2": A["early2"] == 1, "Stage 1": A["stage"] == 1}
    known = {"dryup": n(A["vol_ratio"]), "deliv": n(A["deliv_z"])}
    return c, known


def study_bands(A) -> dict:
    """Distance bands against every other row (the question: is a 3 to 8% under-the-high row worth a place on the desk at all?)."""
    out = {}
    for lo, hi in ((0, 3), (3, 5), (5, 8), (8, 12)):
        m = (A["dist"] > lo) & (A["dist"] <= hi)
        for sg, sm in (("stage1or2", np.ones(len(m), bool)), ("stage2", A["stage"] == 2), ("stage1", A["stage"] == 1)):
            out[f"{lo}-{hi}%/{sg}"] = _cmp(A, m & sm, ~m & sm)
    return out


def study_criteria(A) -> dict:
    """Each criterion: pass minus fail among the rows within 8% (the surfacing range), where the criterion is measurable."""
    c, _ = _cells(A)
    pop = (A["dist"] <= 8.0)
    out = {}
    for k, v in c.items():
        out[k] = {"pass_share": _f(float((pop & v).sum()) / max(int(pop.sum()), 1)), **_cmp(A, pop & v, pop & ~v)}
    return out


def study_scores(A) -> dict:
    pop = (A["dist"] <= 8.0)
    out = {"by_score": {}, "threshold": {}}
    for sc in range(0, 9):
        m = pop & (A["coil_score"] == sc)
        if m.sum():
            out["by_score"][str(sc)] = {"n": int(m.sum()), "brk10": _f(np.nanmean(A["brk10"][m])), "brk20": _f(np.nanmean(A["brk20"][m])), "fwd20_mean": _f(np.nanmean(A["fwd20"][m])), "fwd60_mean": _f(np.nanmean(A["fwd60"][m]))}
    for k in range(3, 9):
        out["threshold"][f">={k}"] = _cmp(A, pop & (A["coil_score"] >= k), pop & (A["coil_score"] < k))
    return out


def _arm_ok(A, prox=3.0, atr=30.0, dry=0.7, tight=2.0, rs_mode="high", lows="lows", closes="close_range", sector_top=5):
    n = np.isfinite
    rs = {"high": A["rs_high"] == 1, "high63": A["rs_high63"] == 1, "pct80": A["rs_pct"] >= 80, "pct85": A["rs_pct"] >= 85,
          "interim": (A["rs_pct"] >= 85) & ((A["rs_high63"] == 1) | (A["rs_rise"] == 1)), "pct85_or_high": (A["rs_pct"] >= 85) | (A["rs_high"] == 1)}[rs_mode]
    with np.errstate(invalid="ignore"):
        return {"pivot_proximity": (A["dist"] > 0) & (A["dist"] <= prox), "atr_contraction": A["atr_rank"] <= atr, "volume_dryup": A["vol_ratio"] < dry, "higher_lows": A[lows] == 1,
                "ma_alignment": A["ma"] == 1, "rs_leading": rs, "tight_closes": A[closes] <= tight, "sector_regime": A["sector_rank"] <= sector_top}


def study_arming(A) -> dict:
    """ARMED redefined (k of 8, pivot proximity always required) under alternative settings, against the other un-broken Stage 2 rows inside the same proximity. A cell under 30 rows is unmeasurable."""
    out = {}
    base = {"prox": 3.0, "atr": 30.0, "dry": 0.7, "tight": 2.0, "rs_mode": "high", "lows": "lows", "closes": "close_range"}
    grid = [("live", {}), *[(f"prox={p}", {"prox": p}) for p in (2.0, 3.0, 5.0, 8.0)], *[(f"atr<={a}", {"atr": a}) for a in (20.0, 30.0, 40.0)],
            *[(f"dryup<{d}", {"dry": d}) for d in (0.6, 0.7, 0.8, 0.85, 0.9)], *[(f"rs={m}", {"rs_mode": m}) for m in AR.RS_MODES],
            ("lows=2 pivots", {"lows": "lows_n2"}), ("lows=3 pivots, 40d", {"lows": "lows_40"}), ("closes 5d<=3%", {"tight": 3.0}), ("closes 5d<=4%", {"tight": 4.0}),
            ("closes 10d<=4%", {"tight": 4.0, "closes": "close_range_10"}), ("closes 10d<=6%", {"tight": 6.0, "closes": "close_range_10"}),
            ("interim (rs=interim, dry<0.85, atr<=40, prox<=5)", {"rs_mode": "interim", "dry": 0.85, "atr": 40.0, "prox": 5.0})]
    for label, over in grid:
        kw = {**base, **over}
        ok = _arm_ok(A, **kw)
        k_met = sum(v.astype(int) for v in ok.values())
        pool = (A["stage"] == 2) & (A["failed"] == 0) & (A["dist"] > 0) & (A["dist"] <= max(kw["prox"], 3.0))
        for kmin in (8, 7, 6, 5):
            a = pool & ok["pivot_proximity"] & (k_met >= kmin)
            out[f"{label} | >= {kmin} of 8"] = {"n": int(a.sum()), **_cmp(A, a, pool & ~a)}
    return out


def study_day0(D) -> dict:
    """Owner's item D, read-only: day-0 breakouts (the first session above the pivot on >1.5x volume) closing 1 to 3% over the pivot on 5x or more volume, against the other day-0 breakouts."""
    if not len(D["atr"]):
        return {}
    a = (D["ext"] > 1.0) & (D["ext"] <= 3.0) & (D["relvol"] >= 5.0)
    b = ~a
    ones = {"fresh_vs_extended_ext<=1": ((D["ext"] <= 1.0), (D["ext"] > 1.0))}
    out = {"n_day0": int(len(D["atr"])), "ext1to3_vol5x": {"n": int(a.sum()), **{f"fwd{h}": AS.halves(D[f"fwd{h}"], a, b, D["atr"], D["month"], D["date"]) for h in HZ}}}
    for k, (x, y) in ones.items():
        out[k] = {"n": int(x.sum()), **{f"fwd{h}": AS.halves(D[f"fwd{h}"], x, y, D["atr"], D["month"], D["date"]) for h in HZ}}
    out["means"] = {"ext1to3_vol5x": {f"fwd{h}": _f(np.nanmean(D[f"fwd{h}"][a])) if a.sum() else None for h in HZ}, "other_day0": {f"fwd{h}": _f(np.nanmean(D[f"fwd{h}"][b])) if b.sum() else None for h in HZ}}
    return out


def verdicts(arming: dict) -> dict:
    """The best ARMED definition per k on the TRAIN half (20-session forward, 30 or more rows), and whether the TEST half confirms it (interval above zero)."""
    out = {}
    for kmin in (8, 7, 6, 5):
        cands = []
        for k, r in arming.items():
            if not k.endswith(f"| >= {kmin} of 8"):
                continue
            tr = (r.get("fwd20") or {}).get("train")
            if tr and r["n"] >= SMALL_N and tr.get("matched_delta") is not None:
                cands.append((tr["matched_delta"], k, r))
        if not cands:
            out[f">= {kmin} of 8"] = {"best_train": None, "reading": "no setting has 30 or more rows with a return on the train half: unmeasurable"}
            continue
        d, k, r = max(cands, key=lambda t: t[0])
        te = (r.get("fwd20") or {}).get("test") or {}
        ci = te.get("ci95")
        conf = bool(te.get("matched_delta") is not None and te["matched_delta"] > 0 and ci and ci[0] > 0)
        out[f">= {kmin} of 8"] = {"best_train": k, "train_delta": d, "test_delta": te.get("matched_delta"), "test_ci95": ci, "n": r["n"], "test_confirms": conf,
                                "reading": f"{k}: train {d:+.2f} pts at 20 sessions; the test half {'confirms it (interval above zero)' if conf else 'does NOT confirm it'}"}
    return out


def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    t0 = time.time()
    A, D = collect(ctx, step=step, prog=prog)
    out["rows"] = int(len(A["atr"]))
    out["populations"] = {"rows": out["rows"], "symbols": int(len(set(A["sym"]))), "signal_days": int(len(set(A["date"]))), "first_day": str(A["date"].min()) if out["rows"] else None,
                          "last_day": str(A["date"].max()) if out["rows"] else None, "within_8pct": int((A["dist"] <= 8).sum()), "stage1": int((A["stage"] == 1).sum()), "day0_breakouts": int(len(D["atr"]))}
    for name, fn, arg in (("bands", study_bands, A), ("criteria", study_criteria, A), ("coil_scores", study_scores, A), ("arming", study_arming, A), ("day0", study_day0, D)):
        if prog:
            prog(name)
        out[name] = fn(arg)
    out["verdicts"] = verdicts(out["arming"])
    out["live_thresholds"] = {"prox_pct": AR.PROX_PCT, "atr_pctl_max": AR.ATR_PCTL_MAX, "vol_dry": AR.VOL_DRY, "tight_pct": AR.TIGHT_PCT, "rs_mode": AR.RS_MODE, "armed_min": AR.ARMED_MIN,
                              "coil_min": COIL.COIL_MIN, "coil_max_dist": COIL.COIL_MAX_DIST, "coil_atr_pctl": COIL.COIL_ATR_PCTL}
    out["compute_sec"] = round(time.time() - t0)
    return out


# ---------------------------------------------------------------------------------------------- render
def _d(s) -> str:
    return AS._d(s)


def _line(st) -> str:
    return AS._line(st)


def render(d: dict) -> str:
    L = [f"state {d.get('state')} · {d.get('rows')} rows · {d.get('populations')} · compute {d.get('compute_sec')}s", f"live thresholds {d.get('live_thresholds')}",
         "deltas = matched-on-volatility mean difference in percentage points of market-adjusted return [month-block 95% interval]; * = a group under 30 rows (unmeasurable)"]
    L.append("-- distance bands (vs every other row of the same stage group), 20-session forward")
    for k, v in (d.get("bands") or {}).items():
        L.append(f"  {k:24} n {v['n_a']}/{v['n_b']} brk10 {v['brk10']['a']} vs {v['brk10']['b']} brk20 {v['brk20']['a']} vs {v['brk20']['b']} | {_line(v.get('fwd20'))}")
    L.append("-- criteria, pass minus fail among rows within 8% of the pivot")
    for k, v in (d.get("criteria") or {}).items():
        L.append(f"  {k:46} pass {v['pass_share']} n {v['n_a']}/{v['n_b']} brk20 {v['brk20']['a']} vs {v['brk20']['b']} | 20s {_line(v.get('fwd20'))}")
    L.append("-- COILING score")
    for k, v in ((d.get("coil_scores") or {}).get("by_score") or {}).items():
        L.append(f"  score {k}: {v}")
    for k, v in ((d.get("coil_scores") or {}).get("threshold") or {}).items():
        L.append(f"  coil {k:4} n {v['n_a']}/{v['n_b']} brk20 {v['brk20']['a']} vs {v['brk20']['b']} | 20s {_line(v.get('fwd20'))} | 60s {_line(v.get('fwd60'))}")
    L.append("-- ARMED redefinitions (k of 8, proximity required) vs the other un-broken Stage 2 rows inside the same proximity, 20-session forward; buy-stop 20s in the last column")
    for k, v in (d.get("arming") or {}).items():
        if v["n"] >= 5:
            L.append(f"  {k:62} n {v['n']:5} brk20 {v['brk20']['a']} vs {v['brk20']['b']} | fwd20 {_line(v.get('fwd20'))} | order20 {_line(v.get('fill20'))}")
    L.append("-- readings (train picks, test confirms)")
    for k, v in (d.get("verdicts") or {}).items():
        L.append(f"  {k}: {v['reading']}")
    L.append(f"-- day-0 breakouts: {d.get('day0')}")
    L.append("caveats: survivorship; overlapping windows; selection among many settings (train/test); no costs or stops; delivery features only since Sep 2023; no fundamentals. Nothing was changed by this study.")
    return "\n".join(L)


def log_markdown(md: str) -> int:
    n = 0
    for line in md.splitlines():
        for i in range(0, max(len(line), 1), 1400):
            log.info("%s%s", LOG_PREFIX, line[i:i + 1400])
            n += 1
    return n


def run(conn=None, trigger: str = "manual") -> dict:
    from ingest import connect
    import surge_data as SD
    own = conn is None
    conn = conn or connect()
    t0 = time.time()
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only. No threshold is changed by this study."}
    try:
        ctx = SD.build_ctx(conn)
        try:
            out["history"] = {"symbols": len(ctx.data.frames), "first": str(min((f["trade_date"].iloc[0] for f in ctx.data.frames.values() if len(f)), default=None)),
                              "last": str(max((f["trade_date"].iloc[-1] for f in ctx.data.frames.values() if len(f)), default=None))}
        except Exception:                                                              # noqa: BLE001
            out["history"] = {"symbols": len(ctx.data.frames)}
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge coil study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) on conflict (key) do update set value = excluded.value, updated_at = now()",
                        (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge coil study")
    try:
        if out["state"] == "done":
            log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

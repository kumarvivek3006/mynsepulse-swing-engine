"""
r123_ic_derive.py — R-123 (IC-derivation order, 22 Dec 2026). Research only: nothing live imports this module, no weight is applied anywhere.

Input : the pre-tier-cut candidate pool written by r123_ic_capture.py (every symbol that passed the quality gate, all layer scores, 20 / 120 / 500-session forward returns).
Output: markdown on stdout (tables per the order's section 9).

Pre-declared choices (written before any result was read):
 * PRIMARY POOL = the live-eligible pool (stage rule met: near / medium stage 2, long stage 1-2). The wide pool (every quality-passed row) is reported for the stage layer only.
 * Forward return = close[j + h] / close[j] - 1 from the as-of close, h = 20 / 120 / 500 sessions. Winsorised 1 / 99 percentile per day, factor scores likewise.  Spearman = Pearson of average ranks.
 * Minimum candidates per day N = 30. Sector-neutral IC: within-industry Spearman for industries with >= 5 candidates, mean over industries, days with >= 3 such industries.
 * Halves: selection = report days to 2023-06-30 whose forward window also ends by 2023-06-30 (PURGED: a 500-session return on a Jun-2023 day reaches 2025, so it cannot sit in the selection half);
   embargo to 2023-07-31; confirmation = report days from 2023-08-01.  Window end approximated as day + ceil(h * 365 / 250) calendar days.
 * t-stats: naive (iid days) AND Newey-West (Bartlett, lag = min(ceil(h / 3), n / 4)) AND a conservative t_eff that treats n_eff = n * 3 / h independent observations (report days are every 3rd session).
   Classification uses the NW t.
 * REGIME is the same number for every stock on a day: it has no cross-sectional rank, so its cross-sectional IC is undefined and (live) it moves no ranking and no tier. It is measured as a TIME SERIES
   (daily regime score vs the day's mean forward return) and is not given a conviction weight by an IC rule.  SECTOR is constant inside an industry: its raw cross-sectional IC is the sector-level information;
   its sector-neutral IC is undefined by construction.
 * Weights are derived ONLY from the (purged) selection half; the confirmation half is never used for a weight (smart money has no selection-half data: delivery starts Sep 2023; it gets weight 0 in the
   selection-derived set and is flagged).  A second, FULL-SAMPLE derivation (the order's section 3 rule, sign stability across halves) is reported as the Step-3 candidate and is NOT independently testable.
 * Derived-primary = variant A (w proportional to IC, applied to the raw 0-100 scores, as the order states). B (w proportional to IC / sigma_score, i.e. an IC-weighted composite of z-scores) is a labelled sensitivity.
"""
from __future__ import annotations

import math
import pickle
import sys
from collections import defaultdict
from datetime import date, timedelta

import numpy as np
from scipy.stats import rankdata

sys.path.insert(0, ".")
import e2_regime as RG                                                              # noqa: E402

HOR = {"near": 20, "medium": 120, "long": 500}
HI = {"near": 0, "medium": 1, "long": 2}
STAGE_OK = {"near": (2,), "medium": (2,), "long": (1, 2)}
LAY = ["regime", "sector", "rs", "accumulation", "smart_money", "stage", "technical", "price_action", "entry_refinement"]
HAND = {"regime": (20, 12, 8), "sector": (20, 15, 8), "rs": (15, 12, 10), "accumulation": (10, 12, 15), "smart_money": (10, 8, 7), "stage": (5, 5, 5), "technical": (8, 5, 5), "price_action": (5, 4, 4),
        "entry_refinement": (2, 2, 3)}                                              # fundamental (5 / 25 / 35) is empty on this data: the live formula renormalises over the layers that scored
SEL_END, CONF_START = "2023-06-30", "2023-08-01"
RAW_LEVEL = {"entry_refinement.entry_ref", "entry_refinement.poc", "entry_refinement.support", "entry_refinement.atr", "sector.n_sectors"}     # rupee levels (their cross-sectional rank is the share price, an artefact) and constants: not features
NMIN, SECT_MIN, SECT_DAYS = 30, 5, 3
RNG = np.random.default_rng(123)
BOOT = 1000


# ---------------------------------------------------------------------------------------------------------------- loading
def load(paths):
    cols = {h: defaultdict(list) for h in HOR}
    detail = {}
    for p in paths:
        for r in pickle.load(open(p, "rb")):
            c = cols[r["horizon"]]
            c["day"].append(r["day"])
            c["sym"].append(r["symbol"])
            c["ind"].append(r["ind"] or "?")
            c["stage"].append(-1 if r["stage"] is None else int(r["stage"]))
            c["cov"].append(r["cov"] if r["cov"] is not None else np.nan)
            c["fwd"].append(np.nan if r["fwd"] is None else r["fwd"])
            c["x"].append([np.nan if r["layers"].get(n) is None else r["layers"][n] for n in LAY])
            if r["horizon"] == "near" and "detail" in r:
                detail[(r["day"], r["symbol"])] = r["detail"]
    out = {}
    for h, c in cols.items():
        d = {"day": np.array(c["day"]), "sym": np.array(c["sym"]), "ind": np.array(c["ind"]), "stage": np.array(c["stage"]), "cov": np.array(c["cov"], float),
             "fwd": np.array(c["fwd"], float), "x": np.array(c["x"], float).reshape(-1, len(LAY))}
        order = np.lexsort((d["sym"], d["day"]))
        out[h] = {k: v[order] for k, v in d.items()}
    return out, detail


def cal_end(day: str, h: int) -> str:
    return str(date.fromisoformat(day) + timedelta(days=math.ceil(h * 365 / 250)))


def half_of(day: str, h) -> str:
    h = HOR[h] if isinstance(h, str) else h
    if day >= CONF_START:
        return "conf"
    if day <= SEL_END and cal_end(day, h) <= SEL_END:
        return "sel"
    return "embargo"


# ---------------------------------------------------------------------------------------------------------------- statistics
def wins(a):
    if len(a) < 5:
        return a
    lo, hi = np.nanpercentile(a, [1, 99])
    return np.clip(a, lo, hi)


def spearman(x, y):
    if len(x) < 3:
        return np.nan
    rx, ry = rankdata(x), rankdata(y)
    if rx.std() == 0 or ry.std() == 0:
        return np.nan
    return float(np.corrcoef(rx, ry)[0, 1])


def nw_t(x, lag):
    x = np.asarray(x, float)
    x = x[~np.isnan(x)]
    n = len(x)
    if n < 8:
        return np.nan
    lag = max(0, min(lag, n // 4))
    e = x - x.mean()
    s = float(e @ e) / n
    for k in range(1, lag + 1):
        s += 2 * (1 - k / (lag + 1)) * float(e[k:] @ e[:-k]) / n
    return float(x.mean() / math.sqrt(max(s, 1e-18) / n))


def summ(series, h):
    s = np.asarray(series, float)
    s = s[~np.isnan(s)]
    n = len(s)
    if n < 8:
        return {"n": n, "mean": np.nan, "std": np.nan, "icir": np.nan, "t": np.nan, "t_nw": np.nan, "t_eff": np.nan, "hit": np.nan}
    m, sd = float(s.mean()), float(s.std(ddof=1))
    neff = max(2.0, n * 3.0 / HOR[h])
    return {"n": n, "mean": m, "std": sd, "icir": m / sd if sd > 0 else np.nan, "t": m / (sd / math.sqrt(n)) if sd > 0 else np.nan, "t_nw": nw_t(s, math.ceil(HOR[h] / 3)),
            "t_eff": m / (sd / math.sqrt(neff)) if sd > 0 else np.nan, "hit": float((s > 0).mean())}


def bs(x, blocks):
    """Month-block bootstrap CI of the mean (NaNs dropped with their blocks)."""
    x = np.asarray(x, float)
    b = np.asarray(blocks)
    ok = ~np.isnan(x)
    x, b = x[ok], b[ok]
    if len(x) < 8:
        return (np.nan, np.nan, np.nan, len(x))
    keys, inv = np.unique(b, return_inverse=True)
    num = np.bincount(inv, weights=x, minlength=len(keys))
    den = np.bincount(inv, minlength=len(keys)).astype(float)
    if len(keys) < 3:
        return (float(x.mean()), np.nan, np.nan, len(x))
    idx = RNG.integers(0, len(keys), (BOOT, len(keys)))
    mm = num[idx].sum(1) / np.maximum(den[idx].sum(1), 1e-12)
    return (float(x.mean()), float(np.percentile(mm, 2.5)), float(np.percentile(mm, 97.5)), len(x))


def f3(v, d=3):
    return "n/a" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:+.{d}f}"


def fci(t):
    m, lo, hi, n = t
    return "n/a" if np.isnan(m) else f"{m:+.4f} [{lo:+.4f}, {hi:+.4f}] n={n}"


# ---------------------------------------------------------------------------------------------------------------- per-day layer ICs
def day_groups(D):
    days = D["day"]
    idx = np.flatnonzero(np.r_[True, days[1:] != days[:-1]])
    return [(days[i], i, j) for i, j in zip(idx, np.r_[idx[1:], len(days)])]


def layer_ics(D, h, pool_mask):
    """per day: raw IC and sector-neutral IC for every layer; plus regime time-series inputs.  Returns dict(day -> dict)."""
    out = {}
    for day, i, j in day_groups(D):
        m = pool_mask[i:j] & ~np.isnan(D["fwd"][i:j])
        if m.sum() < NMIN:
            continue
        y = wins(D["fwd"][i:j][m])
        X = D["x"][i:j][m]
        ind = D["ind"][i:j][m]
        rec = {"n": int(m.sum()), "ymean": float(y.mean())}
        for k, name in enumerate(LAY):
            x = X[:, k]
            ok = ~np.isnan(x)
            if ok.sum() < NMIN:
                rec[name] = (np.nan, np.nan)
                continue
            xs, ys, ins = wins(x[ok]), y[ok], ind[ok]
            raw = spearman(xs, ys)
            sn = np.nan
            vals = []
            for g in np.unique(ins):
                gm = ins == g
                if gm.sum() >= SECT_MIN:
                    v = spearman(xs[gm], ys[gm])
                    if not np.isnan(v):
                        vals.append(v)
            if len(vals) >= SECT_DAYS:
                sn = float(np.mean(vals))
            rec[name] = (raw, sn)
            if name == "regime":
                rec["regime_x"] = float(np.nanmean(x))
        out[day] = rec
    return out


def series(ics, name, which=0, days=None):
    ds = sorted(ics) if days is None else days
    return ds, np.array([ics[d][name][which] if name in ics[d] else np.nan for d in ds], float)


def month_of(day):
    return day[:7]


# ---------------------------------------------------------------------------------------------------------------- composites
def composite(X, w):
    W = np.array([w.get(n, 0.0) for n in LAY], float)
    have = ~np.isnan(X)
    num = np.where(have, X, 0.0) @ W
    den = have @ W
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def comp_days(D, h, mask, w, half_by_day, which_half):
    """per day: composite IC, thirds, top-30% excess.  Returns dict day -> metrics."""
    out = {}
    for day, i, j in day_groups(D):
        if half_by_day.get(day) != which_half:
            continue
        m = mask[i:j] & ~np.isnan(D["fwd"][i:j])
        if m.sum() < NMIN:
            continue
        c = composite(D["x"][i:j][m], w)
        y = wins(D["fwd"][i:j][m])
        ok = ~np.isnan(c)
        if ok.sum() < NMIN:
            continue
        c, y = c[ok], y[ok]
        order = np.argsort(-c, kind="stable")
        n = len(c)
        t3 = [y[order[: n // 3]].mean(), y[order[n // 3: n - n // 3]].mean(), y[order[n - n // 3:]].mean()]
        top30 = y[order[: max(1, int(round(0.3 * n)))]].mean() - y.mean()
        dec = [y[order[int(n * a / 10): int(n * (a + 1) / 10)]].mean() for a in range(10)]
        out[day] = {"ic": spearman(c, y), "top": t3[0], "mid": t3[1], "bot": t3[2], "spread": t3[0] - t3[2], "top30x": top30, "dec": dec}
    return out


def arr(res, key):
    ds = sorted(res)
    return ds, np.array([res[d][key] for d in ds], float)


# ---------------------------------------------------------------------------------------------------------------- weights
def ic_weights(mu, strict_ok, scale=None):
    w = {}
    for n in LAY:
        v = mu.get(n, np.nan)
        w[n] = max(v, 0.0) if (n in strict_ok and not np.isnan(v) and v > 0) else 0.0
        if scale is not None and w[n] > 0:
            w[n] = w[n] / scale[n]
    s = sum(w.values())
    return {n: (100.0 * v / s if s > 0 else 0.0) for n, v in w.items()}


def mv_weights(ic_series_by_layer, cand):
    names = [n for n in cand]
    if len(names) < 2:
        return {n: (100.0 if n in names else 0.0) for n in LAY}
    days = sorted(set.intersection(*[set(d for d, v in zip(*ic_series_by_layer[n]) if not np.isnan(v)) for n in names]))
    if len(days) < 30:
        return {n: 0.0 for n in LAY}
    M = np.array([[dict(zip(*ic_series_by_layer[n]))[d] for d in days] for n in names])
    mu, S = M.mean(1), np.cov(M)
    lam = 0.1 * np.trace(S) / len(names)
    w = np.linalg.solve(S + lam * np.eye(len(names)), mu)
    w = np.clip(w, 0, None)
    s = w.sum()
    return {n: (100.0 * w[names.index(n)] / s if (n in names and s > 0) else 0.0) for n in LAY}


# ---------------------------------------------------------------------------------------------------------------- main
def main(paths):
    data, detail = load(paths)
    P = lambda *a: print(*a)                                                         # noqa: E731
    P("# R-123 IC derivation of Layer 14 conviction weights (RESEARCH ONLY — no live change)\n")
    P("Pool = every symbol that passed the quality gate on a report day (every 3rd session, 2019-12 onward). Primary pool = live-eligible (stage rule met). Fundamentals excluded (empty on this data).\n")
    for h in HOR:
        D = data[h]
        P(f"- {h}: {len(D['day']):,} candidate rows, {len(np.unique(D['day']))} report days; live-eligible {int(np.isin(D['stage'], STAGE_OK[h]).sum()):,}; "
          f"with a forward return {int((~np.isnan(D['fwd'])).sum()):,}")
    P("")
    # regime state per day from the near rows' detail
    reg_state, reg_raw = {}, {}
    for (day, sym), d in detail.items():
        if day not in reg_raw and "regime.raw" in d:
            reg_raw[day] = d["regime.raw"]
            reg_state[day] = RG.label(d["regime.raw"])[0]

    res = {}
    for h in HOR:
        D = data[h]
        elig = np.isin(D["stage"], STAGE_OK[h])
        ics = layer_ics(D, h, elig)
        ics_wide = layer_ics(D, h, np.ones(len(D["day"]), bool)) if True else None
        hb = {d: half_of(d, h) for d in ics}
        res[h] = {"ics": ics, "ics_wide": ics_wide, "half": hb, "elig": elig}

    # ------------------------------------------------------------ section 1/2: IC summary per layer per horizon
    P("## 1. Per-layer cross-sectional IC (primary pool = live-eligible), all days with a forward return\n")
    P("IC = daily Spearman (layer score vs forward return), mean over report days. t_NW = Newey-West; t_eff = conservative (n_eff = n*3/h). SN = sector-neutral IC. Sel / Conf = purged selection half / confirmation half mean IC.\n")
    rows_cls = {}
    for h in HOR:
        ics, hb = res[h]["ics"], res[h]["half"]
        P(f"### {h} (forward {HOR[h]} sessions)\n")
        P("| layer | IC mean | IC std | ICIR | t | t_NW | t_eff | hit% | SN-IC | sel IC (t_NW) | conf IC | years +/total | class (sel-rule) |")
        P("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for name in LAY:
            if name == "regime":
                continue
            ds, v = series(ics, name, 0)
            _, vs = series(ics, name, 1)
            S_all = summ(v, h)
            S_sel = summ([v[k] for k, d in enumerate(ds) if hb[d] == "sel"], h)
            S_cf = summ([v[k] for k, d in enumerate(ds) if hb[d] == "conf"], h)
            yrs = defaultdict(list)
            for d, x in zip(ds, v):
                if not np.isnan(x):
                    yrs[d[:4]].append(x)
            ypos = sum(1 for a in yrs.values() if np.mean(a) > 0)
            # classification on the SELECTION half only (this is what weights are derived from)
            sy = defaultdict(list)
            for k, d in enumerate(ds):
                if hb[d] == "sel" and not np.isnan(v[k]):
                    sy[d[:4]].append(v[k])
            sel_pos_years = sum(1 for a in sy.values() if np.mean(a) > 0)
            if S_sel["n"] < 20:
                cls = "no selection data"
            elif S_sel["mean"] > 0 and S_sel["t_nw"] > 2 and sel_pos_years >= math.ceil(2 * len(sy) / 3):
                cls = "RETAINED"
            elif abs(S_sel["mean"]) < 0.005 and abs(S_sel["t_nw"]) < 1:
                cls = "DIAGNOSTIC"
            else:
                cls = "REWORKED"
            rows_cls[(h, name)] = {"all": S_all, "sel": S_sel, "conf": S_cf, "cls": cls, "ypos": ypos, "ny": len(yrs)}
            flip = " (SIGN FLIP in conf)" if (S_sel["n"] >= 20 and S_cf["n"] >= 20 and S_sel["mean"] * S_cf["mean"] < 0) else ""
            sn = summ(vs, h)
            P(f"| {name} | {f3(S_all['mean'], 4)} | {f3(S_all['std'], 3)} | {f3(S_all['icir'], 3)} | {f3(S_all['t'], 2)} | {f3(S_all['t_nw'], 2)} | {f3(S_all['t_eff'], 2)} | "
              f"{'n/a' if np.isnan(S_all['hit']) else f'{100 * S_all['hit']:.0f}'} | {f3(sn['mean'], 4)} | {f3(S_sel['mean'], 4)} ({f3(S_sel['t_nw'], 1)}) | {f3(S_cf['mean'], 4)} | {ypos}/{len(yrs)} | {cls}{flip} |")
        # regime time series
        ds, ys = [], []
        for d in sorted(ics):
            ds.append(d)
        rx = np.array([ics[d].get("regime_x", np.nan) for d in ds])
        ry = np.array([ics[d]["ymean"] for d in ds])
        P("")
        for lab, f in (("all", lambda d: True), ("sel", lambda d: res[h]["half"][d] == "sel"), ("conf", lambda d: res[h]["half"][d] == "conf")):
            mk = np.array([f(d) for d in ds]) & ~np.isnan(rx)
            r = spearman(rx[mk], ry[mk]) if mk.sum() > 10 else np.nan
            P(f"- regime (time series, {lab}): Spearman(regime score of the day, day's mean forward return) = {f3(r, 3)} over {int(mk.sum())} report days "
              f"(overlapping returns: n_eff about {mk.sum() * 3 / HOR[h]:.0f}) — a day-constant: it moves no within-day ranking and no tier.")
        P("")

    # ------------------------------------------------------------ per year and per regime
    P("## 2. IC by year and by regime state (cross-sectional layers; mean daily IC)\n")
    for h in HOR:
        ics, hb = res[h]["ics"], res[h]["half"]
        yrs = sorted({d[:4] for d in ics})
        P(f"### {h}\n")
        P("| layer | " + " | ".join(yrs) + " | risk_off | neutral | risk_on |")
        P("|---|" + "---|" * (len(yrs) + 3))
        for name in LAY:
            if name == "regime":
                continue
            ds, v = series(ics, name, 0)
            cells = []
            for y in yrs:
                a = [v[k] for k, d in enumerate(ds) if d[:4] == y and not np.isnan(v[k])]
                cells.append(f"{np.mean(a):+.3f}" if len(a) >= 5 else "n/a")
            for st in ("risk_off", "neutral", "risk_on"):
                a = [v[k] for k, d in enumerate(ds) if reg_state.get(d) == st and not np.isnan(v[k])]
                cells.append(f"{np.mean(a):+.3f} ({len(a)}d)" if len(a) >= 5 else "n/a")
            P(f"| {name} | " + " | ".join(cells) + " |")
        P("")
    P("(wide pool, stage layer only, all quality-passed rows:)\n")
    for h in HOR:
        ds, v = series(res[h]["ics_wide"], "stage", 0)
        S_ = summ(v, h)
        P(f"- {h}: stage-layer IC on the wide pool {f3(S_['mean'], 4)}, t_NW {f3(S_['t_nw'], 2)}, n={S_['n']}")
    P("")

    # ------------------------------------------------------------ weights
    P("## 3. Derived Layer 14 weights\n")
    P("Selection-derived (purged selection half only; frozen for validation). Retained = sel IC > 0, NW t > 2, >= 2/3 of selection years positive. Relaxed = every layer with sel IC > 0 (used only if strict has < 2 layers).\n")
    derived = {}
    for h in HOR:
        ics, hb = res[h]["ics"], res[h]["half"]
        mu, sig, retained, relaxed, ser = {}, {}, set(), set(), {}
        for name in LAY:
            if name == "regime":
                continue
            ds, v = series(ics, name, 0)
            sel = [(d, v[k]) for k, d in enumerate(ds) if hb[d] == "sel" and not np.isnan(v[k])]
            if len(sel) >= 20:
                a = np.array([x for _, x in sel])
                mu[name] = float(a.mean())
                if rows_cls[(h, name)]["cls"] == "RETAINED":
                    retained.add(name)
                if mu[name] > 0:
                    relaxed.add(name)
                ser[name] = ([d for d, _ in sel], a)
        # sigma of the raw score (pooled within-day std on the selection half)
        D = data[h]
        for k, name in enumerate(LAY):
            sds = []
            for day, i, j in day_groups(D):
                if hb.get(day) == "sel":
                    m = res[h]["elig"][i:j]
                    xx = D["x"][i:j][m][:, k]
                    xx = xx[~np.isnan(xx)]
                    if len(xx) >= NMIN:
                        sds.append(xx.std())
            sig[name] = float(np.mean(sds)) if sds else np.nan
        use = retained if len(retained) >= 2 else relaxed
        label = "STRICT" if len(retained) >= 2 else "RELAXED (fewer than 2 retained layers)"
        wA = ic_weights(mu, use)
        wB = ic_weights(mu, use, sig)
        icir = {n: (mu[n] / float(np.std(ser[n][1], ddof=1))) for n in ser if np.std(ser[n][1], ddof=1) > 0}
        wI = ic_weights(icir, use)
        wM = mv_weights(ser, [n for n in LAY if n in use])
        inv = {n: 1.0 / float(np.std(ser[n][1], ddof=1)) for n in use if n in ser}
        s_ = sum(inv.values())
        wR = {n: (100.0 * inv.get(n, 0.0) / s_ if s_ > 0 else 0.0) for n in LAY}
        wE = {n: (100.0 / len([x for x in LAY if x != "regime"]) if n != "regime" else 0.0) for n in LAY}
        wH = {n: float(HAND[n][HI[h]]) for n in LAY}
        sH = sum(wH.values())
        wH = {n: 100 * v / sH for n, v in wH.items()}
        derived[h] = {"A": wA, "B": wB, "ICIR": wI, "MV": wM, "ERC": wR, "EQ": wE, "HAND": wH, "label": label, "use": sorted(use), "retained": sorted(retained), "mu": mu}
        P(f"### {h}: set used = {label}; retained = {sorted(retained) or 'none'}; positive-IC (relaxed) = {sorted(relaxed)}\n")
        P("| layer | hand-set (rebased, no fund.) | A: w∝IC (PRIMARY) | B: w∝IC/σ | ICIR-weighted | mean-variance | equal-risk | equal |")
        P("|---|---|---|---|---|---|---|---|")
        for n in LAY:
            P(f"| {n} | {wH[n]:.1f} | {wA[n]:.1f} | {wB[n]:.1f} | {wI[n]:.1f} | {wM[n]:.1f} | {wR[n]:.1f} | {wE[n]:.1f} |")
        P("")
    P("Regime carries weight 0 in every IC-derived table by construction (no cross-sectional rank). It is the same constant for every candidate on a day: live, its 20 / 12 / 8 points shift every conviction equally.\n")

    # ------------------------------------------------------------ validation on confirmation half
    P("## 4. Walk-forward validation on the confirmation half (weights frozen from the selection half)\n")
    P("Forward return, not R: costs and the exit policy belong to the Step 3 replay. Spread = mean forward return of the top third of the day's conviction minus the bottom third; top30 = top 30% (tiers A+B) minus the pool mean. "
      "CI = month-block bootstrap over report days. Paired difference = derived − hand-set per day.\n")
    cmp_res = {}
    for h in HOR:
        D = data[h]
        hb = res[h]["half"]
        hbd = {d: hb.get(d, half_of(d, h)) for d in np.unique(D["day"])}
        elig = res[h]["elig"]
        P(f"### {h}\n")
        P("| weights | composite IC | spread (top3rd − bot3rd) | top 3rd | mid 3rd | bot 3rd | top30% − pool | monotonic (top>mid>bot) |")
        P("|---|---|---|---|---|---|---|---|")
        cmp_res[h] = {}
        for lab in ("HAND", "EQ", "A", "B", "ICIR", "MV", "ERC"):
            w = derived[h][lab]
            if sum(w.values()) == 0:
                P(f"| {lab} | no weights (no layer qualified) | | | | | | |")
                continue
            rc = comp_days(D, h, elig, w, hbd, "conf")
            cmp_res[h][lab] = rc
            if not rc:
                P(f"| {lab} | no confirmation days with forward returns | | | | | | |")
                continue
            ds, ic = arr(rc, "ic")
            _, sp = arr(rc, "spread")
            _, tp = arr(rc, "top")
            _, md = arr(rc, "mid")
            _, bt = arr(rc, "bot")
            _, t30 = arr(rc, "top30x")
            mono = "yes" if np.nanmean(tp) > np.nanmean(md) > np.nanmean(bt) else "NO"
            mb = [month_of(d) for d in ds]
            P(f"| {lab} | {fci(bs(ic, mb))} | {fci(bs(sp, mb))} | {np.nanmean(tp):+.4f} | {np.nanmean(md):+.4f} | {np.nanmean(bt):+.4f} | {fci(bs(t30, mb))} | {mono} |")
        P("")
        if "HAND" in cmp_res[h]:
            for lab in ("A", "B", "EQ"):
                if lab in cmp_res[h] and cmp_res[h][lab]:
                    common = sorted(set(cmp_res[h][lab]) & set(cmp_res[h]["HAND"]))
                    if len(common) >= 10:
                        for key, nm in (("spread", "spread"), ("ic", "composite IC")):
                            dd = np.array([cmp_res[h][lab][d][key] - cmp_res[h]["HAND"][d][key] for d in common])
                            P(f"- paired {lab} − HAND, {nm}: {fci(bs(dd, [month_of(d) for d in common]))}")
            P("")
        # deciles on the confirmation half for the primary derived composite and for the hand-set
        for lab in ("HAND", "A"):
            if lab in cmp_res[h] and cmp_res[h][lab]:
                dm = np.nanmean(np.array([cmp_res[h][lab][d]["dec"] for d in cmp_res[h][lab]]), axis=0)
                rho = spearman(np.arange(10), -np.arange(10) * 0 + dm)
                P(f"- conviction deciles (top=1 … bottom=10), confirmation half, mean fwd return, {lab}: " + " ".join(f"{x:+.3f}" for x in dm) + f"  (Spearman decile-rank vs return {f3(rho, 2)}; monotonic-up would be −1 here as decile 1 is the top)")
        P("")

    # ------------------------------------------------------------ marginal ablation
    P("## 5. Marginal IC / ablation on the confirmation half (frozen weights; drop one layer, weights renormalise)\n")
    P("A layer earns its place only if dropping it LOWERS the composite IC with a CI excluding zero (full − drop, daily, month-block bootstrap).\n")
    for h in HOR:
        D = data[h]
        hb = res[h]["half"]
        hbd = {d: hb.get(d, half_of(d, h)) for d in np.unique(D["day"])}
        elig = res[h]["elig"]
        for lab in ("A", "HAND"):
            w = derived[h][lab]
            if sum(w.values()) == 0 or not cmp_res[h].get(lab):
                continue
            P(f"### {h} — {lab} weights\n")
            P("| layer dropped | weight | composite IC without | full − drop (IC) [CI] | earns place? |")
            P("|---|---|---|---|---|")
            full = cmp_res[h][lab]
            for n in LAY:
                if w.get(n, 0) <= 0 or n == "regime":
                    continue
                w2 = dict(w)
                w2[n] = 0.0
                if sum(w2.values()) == 0:
                    continue
                r2 = comp_days(D, h, elig, w2, hbd, "conf")
                common = sorted(set(full) & set(r2))
                if len(common) < 10:
                    continue
                dd = np.array([full[d]["ic"] - r2[d]["ic"] for d in common])
                m, lo, hi, nn = bs(dd, [month_of(d) for d in common])
                P(f"| {n} | {w[n]:.1f} | {np.nanmean([r2[d]['ic'] for d in common]):+.4f} | {m:+.4f} [{lo:+.4f}, {hi:+.4f}] | {'YES' if lo > 0 else ('HURTS' if hi < 0 else 'no (CI spans 0)')} |")
            P("")

    # ------------------------------------------------------------ full-sample derivation (Step 3 candidate)
    P("## 6. Full-sample derivation (the order's section 3 rule: sign stable across halves AND years) — the Step 3 CANDIDATE, not independently testable\n")
    for h in HOR:
        ics, hb = res[h]["ics"], res[h]["half"]
        mu, keep = {}, set()
        for name in LAY:
            if name == "regime":
                continue
            r = rows_cls[(h, name)]
            a, s_, c_ = r["all"], r["sel"], r["conf"]
            stable = (c_["n"] >= 20) and ((s_["n"] < 20) or (s_["mean"] > 0)) and (c_["mean"] > 0) and r["ypos"] >= math.ceil(2 * r["ny"] / 3)
            if a["n"] >= 20 and a["mean"] > 0 and a["t_nw"] > 2 and stable:
                keep.add(name)
            mu[name] = a["mean"]
        w = ic_weights(mu, keep)
        derived[h]["FULL"] = w
        P(f"- {h}: retained {sorted(keep) or 'none'} → weights " + (", ".join(f"{n} {v:.1f}" for n, v in w.items() if v > 0) if keep else "none (nothing passes IC>0, t_NW>2, positive in both halves and 2/3 of years)"))
    P("")

    # ------------------------------------------------------------ rework list (sub-features)
    P("## 7. Rework list: sub-feature ICs of the layers not RETAINED (near-row details joined to every horizon; mean daily IC on the primary pool; no change applied)\n")
    key_near = {}
    Dn = data["near"]
    for k, (d, s) in enumerate(zip(Dn["day"], Dn["sym"])):
        key_near[(d, s)] = k
    feats = sorted({f for dd in detail.values() for f in dd})
    for h in HOR:
        D = data[h]
        elig = res[h]["elig"]
        P(f"### {h}\n")
        rows = []
        for f in feats:
            layer = f.split(".")[0]
            if rows_cls.get((h, layer), {}).get("cls") == "RETAINED" or layer in ("quality", "regime") or f in RAW_LEVEL:
                continue
            vals = np.array([detail.get((d, s), {}).get(f, np.nan) for d, s in zip(D["day"], D["sym"])], float)
            per = []
            for day, i, j in day_groups(D):
                m = elig[i:j] & ~np.isnan(D["fwd"][i:j]) & ~np.isnan(vals[i:j])
                if m.sum() >= NMIN and np.nanstd(vals[i:j][m]) > 0:
                    per.append(spearman(wins(vals[i:j][m]), wins(D["fwd"][i:j][m])))
            S_ = summ(per, h)
            if S_["n"] >= 30:
                rows.append((f, S_["mean"], S_["t_nw"], S_["n"]))
        rows.sort(key=lambda r: r[1])
        P("| feature | IC mean | t_NW | days |\n|---|---|---|---|")
        for f, m, t, n in rows[:8] + [("…", np.nan, np.nan, 0)] + rows[-6:]:
            P(f"| {f} | {f3(m, 4)} | {f3(t, 2)} | {n} |")
        P("")
    pickle.dump({h: {k: v for k, v in derived[h].items() if k != 'mu'} for h in derived}, open("/home/claude/r123/derived.pkl", "wb"))


if __name__ == "__main__":
    main(sys.argv[1:])

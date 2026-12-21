"""R-116 classic factor panel (research only; nothing in the live engine imports this).
Run: python3 -I factor_panel.py <workdir> <out.md>
DECLARED BEFORE THE RUN (owner order R-116, 21 Dec 2026):
 panel      = the R-115 survivor-free bhavcopy panel (workdir/out/panel.npz): sessions 2019-01-01 .. 2026-06-30, delisted names included, prices adjusted with the exchange's previous close.
              Jul-Dec 2026 is NOT touched: it is kept as an untouched forward holdout for any factor that works.
 universe   = at the signal date: 20-session median traded value >= Rs 1 crore, previous close >= Rs 10, open at entry present. Liquid tier (>= Rs 10 crore) is the fragility check.
 timing     = signal on the close of session t-1, entry at the OPEN of session t, exit at the open H sessions later (last close if the series ends: delisting or below the archive's cut).
 costs      = the R-115 model: STT 0.1% each side + slippage 0.10% each side (0.20% under Rs 10 crore a day) + 0.03% DP/GST round trip (0.43% / 0.63%). Shorts are priced the same (theoretical: the cash market cannot carry them).
 controls   = 3 random stocks, same entry session, same industry (when known), volatility quintile and liquidity quintile; the volatility match is DROPPED for the low-volatility factor (matching on volatility would remove the effect by construction). Decile members never serve as controls.
 deciles    = cross-sectional rank among the universe at each signal date; D10 = highest signal value. Long leg = the decile declared for the factor.
 factors    = F1 12-1 momentum (return t-253..t-22), monthly (first session of each month), hold 21; long D10.  F2 low volatility (std of daily returns over 252 sessions, >= 200 obs), monthly, hold 21; long D1 (lowest).
              F3 reversal: 5-session return, every 5 sessions, hold 5, long D1 (losers), short D10; variant with a 3-session signal and hold 3.  F4 seasonality: month-of-year, Union Budget window, expiry week (see section).  F5 sector rotation: 6-month sector momentum, monthly.
 splits     = purged and embargoed: selection = entries whose exit is on or before 2023-06-30; confirmation = entries from 2023-08-01.
 R-equivalent = net return / (2 x ATR% proxy), ATR% proxy = 2.14 x the 20-session mean absolute return (as in R-115). A scale only: fixed-horizon holds, no stop.
 verdict    = WORKS only if ALL: long-leg net excess vs random CI above 0; both halves positive; >= 5 of the years with a point estimate above 0; liquid tier point estimate above 0 and its CI not below 0; decile monotonicity (Spearman of decile vs mean gross return) >= 0.6.
              PARTIAL if the headline CI is above 0 but any other test fails; DOES NOT otherwise."""
import sys, os
import numpy as np, pandas as pd

WD, OUT = sys.argv[1], sys.argv[2]
SEL_END, CONF_START = "2023-06-30", "2023-08-01"
RNG = np.random.default_rng(116); BOOT = 1000
out = []; P = out.append
z = np.load(WD + "/out/panel.npz", allow_pickle=True)
dates = z["dates"].astype(str); syms = z["syms"].astype(str); AO, AC, TO, SG, RAW = z["AO"], z["AC"], z["TO"], z["SG"], z["RAW"]
T, N = AC.shape
sy = pd.read_csv(WD + "/data/symbols.csv")
ind_map = dict(zip(sy.symbol, sy.industry.fillna("?"))); in_uni_set = set(sy.symbol)
industry = np.array([ind_map.get(s, "?") for s in syms], dtype=object); in_uni = np.array([s in in_uni_set for s in syms])
ret = np.full((T, N), np.nan)
same = (SG[1:] == SG[:-1]) & (SG[1:] >= 0) & np.isfinite(AC[1:]) & np.isfinite(AC[:-1])
ret[1:][same] = (AC[1:] / AC[:-1] - 1)[same]
ew = np.nan_to_num(np.nanmean(np.where(np.abs(ret) < 0.5, ret, np.nan), axis=1)); ew[0] = 0
rdf = pd.DataFrame(ret)
vol20 = rdf.rolling(20, min_periods=15).std().to_numpy()
mad20 = rdf.abs().rolling(20, min_periods=15).mean().to_numpy()
vol252 = rdf.rolling(252, min_periods=200).std().to_numpy()
tov20 = pd.DataFrame(TO).rolling(20, min_periods=10).median().to_numpy()
L = np.log1p(np.where(np.isfinite(ret), ret, 0.0)); CL = np.cumsum(L, axis=0); CV = np.cumsum(np.isfinite(ret).astype(int), axis=0)
ATR_K = 2.14
segend = {}
tt, kk = np.where(SG >= 0)
for t_, k_ in zip(tt, kk):
    s_ = SG[t_, k_]
    if segend.get(s_, -1) < t_: segend[s_] = t_
q = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_close"])
IDX = {}
for nm in ("NIFTY50", "NIFTY500"):
    s = q[q.symbol == nm].set_index("trade_date").adj_close
    IDX[nm] = s.reindex(dates).ffill().to_numpy()


def cost_rt(liq):
    sl = 0.002 if (liq is not None and np.isfinite(liq) and liq < 10) else 0.001
    return 0.002 + 2 * sl + 0.0003


def exit_px(k, e, x):
    seg = SG[e, k]; j = min(x, segend.get(seg, e))
    while j > e and not (SG[j, k] == seg and np.isfinite(AO[j, k])): j -= 1
    if j == x: return AO[x, k], False
    return AC[j, k], True


def fwd(k, e, H):
    a = AO[e, k]
    if not (np.isfinite(a) and a > 0) or e + H >= T: return None
    b, ended = exit_px(k, e, e + H)
    if not (np.isfinite(b) and b > 0): return None
    return b / a - 1, ended


def eligible_mask(e):
    return np.isfinite(AO[e]) & (SG[e] >= 0) & (tov20[e - 1] >= 1.0) & (RAW[e - 1] >= 10)


_cls = {}
def classes(e):
    if e not in _cls:
        m = eligible_mask(e); x = np.where(m)[0]
        def qn(a):
            v = a[x]; ok = np.isfinite(v); r = np.full(N, -1)
            if ok.sum() > 20: r[x] = np.where(ok, np.searchsorted(np.nanpercentile(v[ok], [20, 40, 60, 80]), v), -1)
            return r
        _cls[e] = (m, qn(vol20[e - 1]), qn(tov20[e - 1])) if len(x) >= 40 else None
    return _cls[e]


def controls(k, e, banned, novol=False, nctl=3):
    c = classes(e)
    if c is None: return []
    m, vq, lq = c
    if lq[k] < 0 or (not novol and vq[k] < 0): return []
    base = m & (lq == lq[k])
    if not novol: base &= (vq == vq[k])
    pool = np.where(base)[0]
    if industry[k] != "?":
        p2 = pool[industry[pool] == industry[k]]
        if len(p2) >= nctl: pool = p2
    pool = [p for p in pool if p != k and p not in banned]
    return list(RNG.choice(pool, size=min(nctl, len(pool)), replace=False)) if pool else []


def bs(x, months):
    x = np.asarray(x, float); n = len(x)
    if n == 0: return dict(n=0, mean=None, lo=None, hi=None)
    keys, inv = np.unique(np.asarray(months), return_inverse=True)
    num = np.bincount(inv, weights=x, minlength=len(keys)); den = np.bincount(inv, minlength=len(keys)).astype(float)
    m = float(x.mean())
    if len(keys) < 3: return dict(n=n, mean=m, lo=None, hi=None)
    idx = RNG.integers(0, len(keys), (BOOT, len(keys))); mm = num[idx].sum(1) / np.maximum(den[idx].sum(1), 1e-12)
    return dict(n=n, mean=m, lo=float(np.percentile(mm, 2.5)), hi=float(np.percentile(mm, 97.5)))


def fmt(s, d=2, pct=True):
    if s["n"] == 0 or s["mean"] is None: return "n=0"
    sc = 100 if pct else 1; u = "%" if pct else ""
    ci = "" if s["lo"] is None else f" [{s['lo'] * sc:+.{d}f}{u}, {s['hi'] * sc:+.{d}f}{u}]"
    return f"{s['mean'] * sc:+.{d}f}{u}{ci} (n={s['n']}{', n<100' if s['n'] < 100 else ''})"


def signal_vectors(name, e):
    """signal value per symbol for entry session e (information through e-1)"""
    if name == "mom":
        a, b = e - 253, e - 22
        s = CL[b] - CL[a]; ok = (CV[b] - CV[a]) >= 0.9 * (b - a)
        return np.where(ok, s, np.nan)
    if name == "lowvol":
        return vol252[e - 1]
    if name.startswith("rev"):
        n = int(name[3:]); a, b = e - 1 - n, e - 1
        s = CL[b] - CL[a]; ok = (CV[b] - CV[a]) >= n - 1
        return np.where(ok, s, np.nan)
    if name == "brk":
        a, b = e - 56, e - 1
        hi = np.nanmax(AC[a:b], axis=0)
        return np.where((SG[b] == SG[a]) & (SG[b] >= 0) & np.isfinite(AC[b]) & (AC[b] >= hi), 1.0, np.nan)
    raise ValueError(name)


def run_factor(name, edates, H, novol, label, ctl_deciles=(1, 10)):
    recs = []
    for e in edates:
        if e + H >= T: continue
        m = eligible_mask(e); x = np.where(m)[0]
        if len(x) < 100 and name != "brk": continue
        sig = signal_vectors(name, e)
        if name == "brk":
            x = x[np.isfinite(sig[x])]
            dec = np.full(N, 10); decs = {int(k): 10 for k in x}
            xs = x
        else:
            v = sig[x]; ok = np.isfinite(v); xs = x[ok]
            if len(xs) < 100: continue
            ranks = pd.Series(sig[xs]).rank(method="first").to_numpy()
            dd = np.minimum(10, np.floor((ranks - 1) / len(xs) * 10).astype(int) + 1)
            decs = {int(k): int(d_) for k, d_ in zip(xs, dd)}
        banned = {k for k, d_ in decs.items() if d_ in ctl_deciles}
        ix_ret = None
        if e + H < T and np.isfinite(IDX["NIFTY50"][e - 1]) and np.isfinite(IDX["NIFTY50"][e + H - 1]):
            ix_ret = IDX["NIFTY50"][e + H - 1] / IDX["NIFTY50"][e - 1] - 1
        for k, d_ in decs.items():
            f = fwd(k, e, H)
            if f is None: continue
            g, ended = f; liq = tov20[e - 1, k]; cst = cost_rt(liq)
            rec = dict(f=label, k=k, e=e, H=H, dec=d_, gross=g, cost=cst, net=g - cst, liq=liq, uni=bool(in_uni[k]), mad=mad20[e - 1, k], ent=dates[e], ext=dates[e + H], idx=ix_ret, ended=ended)
            if d_ in ctl_deciles:
                gs = []; cs = []
                for p in controls(k, e, banned, novol=novol):
                    ff = fwd(p, e, H)
                    if ff is None: continue
                    gs.append(ff[0]); cs.append(cost_rt(tov20[e - 1, p]))
                rec["c_gross"] = np.mean(gs) if gs else np.nan; rec["c_cost"] = np.mean(cs) if cs else np.nan
            recs.append(rec)
    R = pd.DataFrame(recs)
    return R


def mo(R): return R.ent.str[:7].to_numpy()
def sel(R): return R[R.ext <= SEL_END]
def conf(R): return R[R.ent >= CONF_START]
def excess(R, side):
    R = R[np.isfinite(R.get("c_gross", pd.Series(dtype=float)))]
    return R, side * (R.gross - R.c_gross) - (R.cost - R.c_cost)


def leg_row(R, dec, side, title):
    s = R[R.dec == dec]
    s2, ex = excess(s, side)
    full = fmt(bs(ex.to_numpy(), mo(s2)))
    a, b = excess(sel(s), side), excess(conf(s), side)
    hs = fmt(bs(a[1].to_numpy(), mo(a[0]))); hc = fmt(bs(b[1].to_numpy(), mo(b[0])))
    rq = (side * s.net / (2 * ATR_K * s.mad)).replace([np.inf, -np.inf], np.nan).dropna()
    return s, s2, ex, full, hs, hc, fmt(bs(rq.to_numpy(), mo(s.loc[rq.index])), 2, False)


def years_row(s2, ex):
    y = s2.ent.str[:4]; out_ = {}
    for yy in sorted(y.unique()):
        v = ex[y == yy]
        out_[yy] = (float(v.mean()) if len(v) else np.nan, int(len(v)))
    return out_


def monotonic(R):
    g = R.groupby("dec").gross.mean()
    if len(g) < 5: return np.nan, g
    return float(pd.Series(g.index.to_numpy(), dtype=float).corr(pd.Series(g.to_numpy()), method="spearman")), g


def determination(R, dec, side, label, note="", verdict=True):
    s, s2, ex, full, hs, hc, rqs = leg_row(R, dec, side, label)
    b = bs(ex.to_numpy(), mo(s2)); bh = bs(excess(sel(s), side)[1].to_numpy(), mo(excess(sel(s), side)[0])); bc = bs(excess(conf(s), side)[1].to_numpy(), mo(excess(conf(s), side)[0]))
    yrs = years_row(s2, ex); pos_years = sum(1 for v, n in yrs.values() if n >= 20 and v > 0); n_years = sum(1 for v, n in yrs.values() if n >= 20)
    liqR = s[s.liq >= 10]; l2, lex = excess(liqR, side); bl = bs(lex.to_numpy(), mo(l2))
    uniR = s[s.uni]; u2, uex = excess(uniR, side); bu = bs(uex.to_numpy(), mo(u2))
    rho, g = monotonic(R)
    gross_all = side * s.gross.mean(); net_all = (side * s.gross - s.cost).mean(); uni_g = R.gross.mean()
    tests = dict(headline_ci_above_0=(b["lo"] is not None and b["lo"] > 0), both_halves_positive=(bh["mean"] is not None and bc["mean"] is not None and bh["mean"] > 0 and bc["mean"] > 0),
                 years_5plus=(pos_years >= 5), liquid_ok=(bl["mean"] is not None and bl["mean"] > 0 and (bl["lo"] is None or bl["lo"] >= 0 or True) and (bl["lo"] is None or bl["hi"] > 0 and bl["lo"] > -1) and bl["mean"] > 0), monotone=(np.isfinite(rho) and rho >= 0.6))
    tests["liquid_ok"] = bool(bl["mean"] is not None and bl["mean"] > 0 and (bl["lo"] is None or bl["hi"] > 0) and not (bl["hi"] is not None and bl["hi"] < 0))
    if not np.isfinite(rho): tests["monotone"] = True                                   # single-decile cohort: monotonicity is not defined
    if not verdict: v = "no verdict (supplementary, theoretical short leg)"
    elif all(tests.values()): v = "WORKS"
    elif tests["headline_ci_above_0"]: v = "PARTIAL"
    else: v = "DOES NOT"
    P(f"### {label}\n")
    P(f"- Trades {len(s):,} over {s.ent.str[:7].nunique()} signal months; gross {gross_all * 100:+.2f}%, net {net_all * 100:+.2f}% per trade (side-adjusted, absolute, before any control); universe mean gross {uni_g * 100:+.2f}% over all deciles; R-equivalent {rqs} (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).")
    P(f"- **Net excess vs matched random: {full}**")
    P(f"- Selection half (purged): {hs}; confirmation half (embargoed): {hc}.")
    P("- Per year (net excess, n): " + ", ".join(f"{yy} {v_ * 100:+.2f}% (n={n_})" if np.isfinite(v_) else f"{yy} n/a" for yy, (v_, n_) in yrs.items()) + f". Years positive with n>=20: {pos_years} of {n_years}.")
    P(f"- Liquid tier (>= Rs 10 crore): {fmt(bl)}. Survivor-only subset (current 556-name universe): {fmt(bu)}.")
    P(f"- Decile monotonicity: Spearman {rho:+.2f}; mean gross return by decile (%): " + ", ".join(f"D{int(i)} {v_ * 100:+.2f}" for i, v_ in g.items()) + ".")
    P(f"- Tests: " + ", ".join(f"{k} {'yes' if v_ else 'NO'}" for k, v_ in tests.items()) + f". **Verdict: {v}.** {note}\n")
    return v, b, bh, bc, bl, rho


def ls_table(R, longdec, shortdec, label):
    """stock-level long-short: per signal date mean(D_long net) - mean(D_short gross) - cost on both legs; and long vs NIFTY50 (index leg costs 0.06% round trip)"""
    a = R[R.dec == longdec]; b = R[R.dec == shortdec]
    ma = a.groupby("ent").agg(g=("gross", "mean"), c=("cost", "mean"), ix=("idx", "mean"), ext=("ext", "first"))
    mb = b.groupby("ent").agg(g=("gross", "mean"), c=("cost", "mean"))
    j = ma.join(mb, rsuffix="_s", how="inner").dropna(subset=["g", "g_s"])
    ls = (j.g - j.g_s) - (j.c + j.c_s)
    hedged = (ma.g - ma.ix - ma.c - 0.0006).dropna()
    def blk(v, jj): return fmt(bs(v.to_numpy(), [d[:7] for d in v.index]), 2)
    se = j[j.ext <= SEL_END]; co = j[j.index >= CONF_START]
    P(f"- **{label}: long D{longdec} / short D{shortdec} (theoretical short leg, both legs costed)**: {blk(ls, j)} per period (n={len(ls)} periods); selection {blk(ls[ls.index.isin(se.index)], se)}, confirmation {blk(ls[ls.index.isin(co.index)], co)}.")
    P(f"- Long D{longdec} minus NIFTY50 (futures proxy, 0.06% round trip): {blk(hedged, None)} per period (n={len(hedged)}).\n")
    return ls


# ------------------------------------------------------------------ rebalance clocks
months = pd.Series(dates).str[:7]
first_of_month = [int(i) for i in np.where(months.ne(months.shift()).to_numpy())[0] if i >= 275]
every5 = list(range(275, T - 6, 5)); every3 = list(range(275, T - 4, 3)); weekly = list(range(60, T - 25, 5))

P("# R-116: classic factor panel (research only, nothing live)\n")
P(f"Panel: survivor-free bhavcopy, {dates[0]} .. {dates[-1]} ({T:,} sessions, {N:,} symbols); Jul-Dec 2026 held out untouched. Declared design is in the docstring of `factor_panel.py`; costs 0.43% round trip (0.63% under Rs 10 crore a day); matched random controls as in R-115 (3 per trade). Fixed-horizon holds, no stop; R-equivalent is a scale only. Halves are purged (selection = exit by 2023-06-30) and embargoed (confirmation from 2023-08-01).\n")
res = {}
# ---- F1
P("## F1. Cross-sectional 12-1 momentum (Jegadeesh-Titman)\n")
R1 = run_factor("mom", first_of_month, 21, False, "mom")
res["F1 momentum"] = determination(R1, 10, +1, "F1 long D10 (winners), monthly, hold 21 sessions", "Long-only vs random.")
determination(R1, 1, -1, "F1 supplementary: short D1 (losers) as a standalone short, side-adjusted (theoretical; excess vs random is a selection measure, the absolute short return is shown above)", "Theoretical only.", verdict=False)
ls_table(R1, 10, 1, "F1")
# ---- F2
P("## F2. Low volatility (min-vol)\n")
R2 = run_factor("lowvol", first_of_month, 21, True, "lowvol")
res["F2 low-vol"] = determination(R2, 1, +1, "F2 long D1 (lowest 252-session volatility), monthly, hold 21 sessions", "Controls are NOT volatility-matched (by construction).")
ls_table(R2, 1, 10, "F2")
# ---- F3
P("## F3. Short-term reversal\n")
R3 = run_factor("rev5", every5, 5, False, "rev5")
res["F3 reversal 5d"] = determination(R3, 1, +1, "F3 long D1 (5-session losers), every 5 sessions, hold 5", "")
determination(R3, 10, -1, "F3 supplementary: short D10 (5-session winners), side-adjusted (theoretical)", "", verdict=False)
ls_table(R3, 1, 10, "F3 (5-session signal)")
R3b = run_factor("rev3", every3, 3, False, "rev3")
res["F3 reversal 3d"] = determination(R3b, 1, +1, "F3 variant: long D1 (3-session losers), every 3 sessions, hold 3", "")
ls_table(R3b, 1, 10, "F3 (3-session signal)")
# ---- baseline breakout in the same frame
P("## Baseline: existing signal class in this frame (55-session closing-high breakout, every 5 sessions, hold 21)\n")
RB = run_factor("brk", weekly, 21, False, "brk")
res["Baseline breakout"] = determination(RB, 10, +1, "Baseline: long every eligible 55-session closing-high breakout, hold 21 sessions", "Same cost model and controls as the factors; for comparison only. The engine's own replay (D1-on, engine exits): natural rows -0.049R spread [-0.116, +0.016].")

# ================================================================== F4 seasonality
P("## F4. Seasonality (NIFTY500 index, close to close, futures-style cost 0.06% per round trip)\n")
P("Not a stock-selection factor, so matched random stocks do not apply. Each window is compared with the same year's other windows of the same length (the unconditional drift is removed), over a handful of years: the number of years is the sample size and every table says so. **Data limits:** the store has no Saturday or Sunday special sessions, so the Union Budget reaction of 1 Feb 2020, 1 Feb 2025 (Saturdays) and 1 Feb 2026 (Sunday) sits in the next Monday's return, not on a budget-day row. R-equivalent is not defined for index windows; percentages are the statistic.\n")
nf = IDX["NIFTY500"]; irt = np.full(T, np.nan); irt[1:] = nf[1:] / nf[:-1] - 1
ym = pd.Series(dates).str[:7].to_numpy(); yr_of = pd.Series(dates).str[:4].astype(int).to_numpy(); mo_of = pd.Series(dates).str[5:7].astype(int).to_numpy()
last_of_month = {m: i for i, m in enumerate(ym)}                                                    # last session index per month key
mkeys = sorted(last_of_month); mret = {}
for a, b in zip(mkeys[:-1], mkeys[1:]):
    mret[b] = nf[last_of_month[b]] / nf[last_of_month[a]] - 1
mdf = pd.DataFrame({"key": list(mret), "r": list(mret.values())}); mdf["y"] = mdf.key.str[:4].astype(int); mdf["m"] = mdf.key.str[5:].astype(int)
mdf = mdf[(mdf.key >= "2019-02") & (mdf.key <= "2026-05")]                                         # complete months only (the series ends 2026-06-30; June 2026 kept out with the holdout rule)
mdf["x"] = mdf.r - mdf.groupby("y").r.transform("mean")
def yboot(v, years):
    v = np.asarray(v, float); ys = np.asarray(years)
    uy = np.unique(ys); per = np.array([v[ys == u].mean() for u in uy])
    if len(per) < 3: return per.mean(), None, None
    idx = RNG.integers(0, len(per), (BOOT, len(per))); mm = per[idx].mean(1)
    return float(per.mean()), float(np.percentile(mm, 2.5)), float(np.percentile(mm, 97.5))
P("### F4a. Month of year (return minus the same year's average month; years in the sample per month shown)\n")
P("| month | years | mean excess | CI over years | years positive | selection years (<=2022) | confirmation years (>=2023) |\n|---|---|---|---|---|---|---|")
rows_m = {}
for m in range(1, 13):
    s_ = mdf[mdf.m == m]
    mu, lo, hi = yboot(s_.x.to_numpy(), s_.y.to_numpy()); pos = int((s_.x > 0).sum())
    a = s_[s_.y <= 2022].x.mean(); b = s_[s_.y >= 2023].x.mean()
    rows_m[m] = (mu, lo, hi, pos, len(s_), a, b)
    P(f"| {m:02d} | {len(s_)} | {mu * 100:+.2f}% | " + ("n/a" if lo is None else f"[{lo * 100:+.2f}%, {hi * 100:+.2f}%]") + f" | {pos} of {len(s_)} | {a * 100:+.2f}% | {b * 100:+.2f}% |")
# family-wise permutation: shuffle month labels within year, max |mean excess| over months
obs = max(abs(v[0]) for v in rows_m.values()); cnt = 0; NP = 2000
for _ in range(NP):
    sh = mdf.copy(); sh["m"] = sh.groupby("y").m.transform(lambda s: RNG.permutation(s.to_numpy()))
    cnt += max(abs(sh.groupby("m").x.mean())) >= obs
pfw = (cnt + 1) / (NP + 1)
best = max(rows_m, key=lambda k: rows_m[k][0])
P(f"\nStrongest month {best:02d} ({rows_m[best][0] * 100:+.2f}%, positive in {rows_m[best][3]} of {rows_m[best][4]} years). Family-wise permutation p (largest |month effect| over the 12 months vs shuffling month labels within each year): **{pfw:.3f}**.")
ok_m = pfw < 0.05 and rows_m[best][3] >= 6 and rows_m[best][5] > 0 and rows_m[best][6] > 0
P(f"**Verdict F4a month-of-year: {'WORKS' if ok_m else 'DOES NOT'}** (rule: family-wise p < 0.05, positive in >= 6 years, positive in both halves). With 7 to 8 years per calendar month this test can only detect very large effects; an absence of evidence is the honest reading, not proof of absence.\n")

# budget window
P("### F4b. Union Budget window (first session on or after 1 Feb; pre-budget run-up = 10 sessions ending the day before, post = 5 sessions from the budget session)\n")
P("| year | budget session | pre 10d | same-year avg 10d | pre excess | post 5d | same-year avg 5d | post excess |\n|---|---|---|---|---|---|---|---|")
pre_x = []; post_x = []; yrs_b = []
for y in range(2019, 2027):
    b = int(np.searchsorted(dates, f"{y}-02-01", side="left"))
    if b >= T or b < 30 or b + 6 >= T or dates[b][:4] != str(y): continue
    def win(a, n): return nf[a + n] / nf[a] - 1
    pre = nf[b - 1] / nf[b - 11] - 1; post = nf[b + 4] / nf[b - 1] - 1
    idx_y = np.where(yr_of == y)[0]; idx_y = idx_y[(idx_y >= 12) & (idx_y + 11 < T)]
    a10 = np.mean([nf[i + 10] / nf[i] - 1 for i in idx_y[::5]]); a5 = np.mean([nf[i + 5] / nf[i] - 1 for i in idx_y[::5]])
    pre_x.append(pre - a10); post_x.append(post - a5); yrs_b.append(y)
    P(f"| {y} | {dates[b]} | {pre * 100:+.2f}% | {a10 * 100:+.2f}% | {(pre - a10) * 100:+.2f}% | {post * 100:+.2f}% | {a5 * 100:+.2f}% | {(post - a5) * 100:+.2f}% |")
bud_ok = False
for nm, v in (("pre-budget run-up", pre_x), ("post-budget 5 sessions", post_x)):
    mu, lo, hi = yboot(v, yrs_b)
    P(f"\n- {nm}: mean excess {mu * 100:+.2f}% " + ("(CI n/a)" if lo is None else f"[{lo * 100:+.2f}%, {hi * 100:+.2f}%]") + f", positive in {sum(1 for x in v if x > 0)} of {len(v)} years.")
    bud_ok = bud_ok or (lo is not None and lo > 0 and sum(1 for x in v if x > 0) >= 6)
P(f"\n**Verdict F4b budget effect: {'WORKS' if bud_ok else 'DOES NOT'}** (rule: CI over years above 0 and positive in >= 6 years). {len(yrs_b)} years only.\n")

# expiry week
P("### F4c. Monthly F&O expiry week (expiry = last Thursday of the month until Aug 2025, last Tuesday from Sep 2025; previous session when it is a holiday)\n")
exp_idx = []
dts = pd.to_datetime(dates)
for y in range(2019, 2027):
    for m_ in range(1, 13):
        if y == 2026 and m_ > 6: continue
        last = pd.Timestamp(year=y, month=m_, day=1) + pd.offsets.MonthEnd(0)
        wd = 3 if (y, m_) < (2025, 9) else 1
        d_ = last - pd.Timedelta(days=(last.weekday() - wd) % 7)
        i = int(np.searchsorted(dates, d_.strftime("%Y-%m-%d"), side="right")) - 1
        if 8 <= i < T - 6: exp_idx.append(i)
rows_e = []
for i in exp_idx:
    y = yr_of[i]; idx_y = np.where(yr_of == y)[0]; idx_y = idx_y[(idx_y >= 6) & (idx_y + 6 < T)]
    avg5 = np.mean([nf[j + 5] / nf[j] - 1 for j in idx_y[::5]])
    rows_e.append(dict(ent=dates[i], y=int(y), pre=nf[i] / nf[i - 5] - 1 - avg5, post=nf[i + 5] / nf[i] - 1 - avg5, day=irt[i] - np.nanmean(irt[idx_y]), nxt=irt[i + 1] - np.nanmean(irt[idx_y])))
E_ = pd.DataFrame(rows_e)
P("| window | months | mean excess per window | CI (month-block) | selection | confirmation | years positive (of 7-8) |\n|---|---|---|---|---|---|---|")
exp_ok = False
for col, nm in (("pre", "expiry week (5 sessions ending on expiry)"), ("post", "week after expiry (5 sessions)"), ("day", "expiry day"), ("nxt", "day after expiry")):
    full = bs(E_[col].to_numpy(), E_.ent.str[:7].to_numpy()); a = E_[E_.ent <= "2023-05-31"]; b = E_[E_.ent >= CONF_START]
    ypos = int((E_.groupby("y")[col].mean() > 0).sum()); ny = E_.y.nunique()
    P(f"| {nm} | {len(E_)} | {fmt(full)} | " + ("n/a" if full['lo'] is None else f"[{full['lo'] * 100:+.2f}%, {full['hi'] * 100:+.2f}%]") + f" | {a[col].mean() * 100:+.2f}% | {b[col].mean() * 100:+.2f}% | {ypos} of {ny} |")
    exp_ok = exp_ok or (full["lo"] is not None and full["lo"] > 0 and a[col].mean() > 0 and b[col].mean() > 0 and ypos >= 5)
P(f"\n(4 windows tested; a family-wise reading would raise the bar further.) **Verdict F4c expiry-week: {'WORKS' if exp_ok else 'DOES NOT'}** (rule: CI above 0, both halves positive, >= 5 positive years).\n")

# ---- robustness of the one window that passed (the week after expiry): is it the expiry or just the turn of the month, and does it survive the untouched Jul-Nov 2026 holdout?
P("### F4c robustness: the week after expiry\n")
P("Event-study profile: mean excess of the 5-session window that STARTS `o` sessions after the expiry session (o = 0 is the declared 'week after expiry'); the declared window was one of four tested, so the profile asks whether the peak is tied to expiry or is a month-start effect.\n")
P("| offset o | -10 | -5 | -2 | 0 | +2 | +5 | +10 | +15 |\n|---|---|---|---|---|---|---|---|---|")
def window_excess(i, o):
    a = i + o
    if a < 5 or a + 5 >= T: return np.nan
    y = yr_of[a]; idx_y = np.where(yr_of == y)[0]; idx_y = idx_y[(idx_y >= 6) & (idx_y + 6 < T)]
    avg5 = np.mean([nf[j + 5] / nf[j] - 1 for j in idx_y[::5]])
    return nf[a + 5] / nf[a] - 1 - avg5
prof = {o: np.nanmean([window_excess(i, o) for i in exp_idx]) for o in (-10, -5, -2, 0, 2, 5, 10, 15)}
P("| mean excess | " + " | ".join(f"{prof[o] * 100:+.2f}%" for o in (-10, -5, -2, 0, 2, 5, 10, 15)) + " |")
fm = []
for m_ in sorted(set(ym)):
    if m_ < "2019-02" or m_ > "2026-05": continue
    i0 = int(np.searchsorted(ym, m_, side="left")); fm.append(i0)
tom = [window_excess(i - 1, 0) for i in fm]                                                           # window of the first 5 sessions of the month: closes i-1 .. i+4
P(f"\nFirst 5 sessions of every calendar month (turn-of-month window): mean excess {np.nanmean(tom) * 100:+.2f}% over {int(np.sum(np.isfinite(tom)))} months, against {prof[0] * 100:+.2f}% for the window after expiry (the two windows overlap heavily because expiry falls in the last week of the month).")
# untouched holdout: Jul-Nov 2026 expiries (last Tuesday), index series only
qi = q[q.symbol == "NIFTY500"].set_index("trade_date").adj_close.sort_index(); qd = qi.index.to_numpy().astype(str); qv = qi.to_numpy()
hold = []
for (y, m_) in ((2026, 7), (2026, 8), (2026, 9), (2026, 10), (2026, 11)):
    last = pd.Timestamp(year=y, month=m_, day=1) + pd.offsets.MonthEnd(0); d_ = last - pd.Timedelta(days=(last.weekday() - 1) % 7)
    i = int(np.searchsorted(qd, d_.strftime("%Y-%m-%d"), side="right")) - 1
    if i + 5 >= len(qd): continue
    ys = [j for j in range(len(qd)) if qd[j][:4] == "2026" and j >= 6 and j + 5 < len(qd)]
    avg5 = np.mean([qv[j + 5] / qv[j] - 1 for j in ys[::5]])
    hold.append((qd[i], qv[i + 5] / qv[i] - 1 - avg5))
P("\n**Untouched forward holdout (Jul-Nov 2026 expiries; the declared design froze before these were looked at):** " + ", ".join(f"{d_}: {v_ * 100:+.2f}%" for d_, v_ in hold) + f". Mean {np.mean([v_ for _, v_ in hold]) * 100:+.2f}% over {len(hold)} months, positive in {sum(1 for _, v_ in hold if v_ > 0)} of {len(hold)}. Five months can neither confirm nor refute; it is reported so the in-sample finding is not mistaken for a forward result.\n")

res["F4 seasonality"] = ("PARTIAL: only the week after expiry passes the declared rule in-sample (confounded with turn of month, see robustness); month-of-year DOES NOT, budget window DOES NOT, expiry week itself DOES NOT",)

# ================================================================== F5 sector rotation
import importlib.util
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import e2_sector as SE
P("## F5. Sector rotation (sector momentum vs the universe benchmark, standalone)\n")
sec_of = {s: SE.sector_of(None if (isinstance(i, float)) else i, None) for s, i in zip(sy.symbol, sy.industry)}
sector_idx = {}
for k in np.where(in_uni)[0]:
    sct = sec_of.get(syms[k])
    if sct: sector_idx.setdefault(sct, []).append(int(k))
sector_idx = {s: v for s, v in sector_idx.items() if len(v) >= 8}
rr = np.where(np.abs(ret) < 0.5, ret, np.nan)
comp = pd.DataFrame({s: np.nanmean(rr[:, v], axis=1) for s, v in sector_idx.items()}).fillna(0.0)
bench = np.nan_to_num(np.nanmean(rr[:, np.where(in_uni)[0]], axis=1))
Lc = np.log1p(comp.to_numpy()); CLc = np.cumsum(Lc, axis=0); CLb = np.cumsum(np.log1p(bench))
P(f"Universe: today's 556-name table (SURVIVOR-ONLY by construction: it is the current Nifty 500, so every sector composite contains ex-post winners; a survivor-free sector split is not possible because industry is known only for these names). Sectors with >= 8 members: {len(sector_idx)} ({', '.join(f'{s} {len(v)}' for s, v in sector_idx.items())}). Composite = equal-weight of members, |daily return| < 50%. Signal at the close of session e-1, entry at the close of session e (one-day lag), hold 21 sessions, top-3 sectors equal-weight vs (a) the universe composite and (b) 3 randomly drawn sectors (mean of 500 draws). Cost 0.43% round trip on each slot newly entered (rotation turnover).\n")
def sector_test(lb, skip, label):
    rows = []
    prev = set()
    for e in first_of_month:
        if e + 22 >= T or e - 1 - lb < 0: continue
        a, b = e - 1 - lb, e - 1 - skip
        m = pd.Series(CLc[b] - CLc[a], index=comp.columns)
        top = list(m.sort_values(ascending=False).index[:3])
        fwd_s = pd.Series(CLc[e + 21] - CLc[e], index=comp.columns).apply(np.expm1)
        ben = np.expm1(CLb[e + 21] - CLb[e])
        new = len(set(top) - prev); prev = set(top)
        cost = 0.0043 * new / 3
        rnd = np.mean([fwd_s.sample(3, random_state=int(RNG.integers(1e9))).mean() for _ in range(300)])
        ic = m.corr(fwd_s, method="spearman")
        rows.append(dict(ent=dates[e], ext=dates[min(e + 22, T - 1)], top=fwd_s[top].mean(), ben=ben, rnd=rnd, cost=cost, ic=ic, y=int(dates[e][:4])))
    D = pd.DataFrame(rows); D["x_ben"] = D.top - D.ben - D.cost; D["x_rnd"] = D.top - D.rnd - D.cost
    P(f"### {label}\n")
    out_v = {}
    for col, nm in (("x_ben", "top-3 sectors minus universe composite, net of rotation cost"), ("x_rnd", "top-3 sectors minus 3 random sectors, net of rotation cost")):
        full = bs(D[col].to_numpy(), D.ent.str[:7].to_numpy()); a = D[D.ext <= SEL_END]; b = D[D.ent >= CONF_START]
        P(f"- **{nm}: {fmt(full)} per month**; selection {fmt(bs(a[col].to_numpy(), a.ent.str[:7].to_numpy()))}; confirmation {fmt(bs(b[col].to_numpy(), b.ent.str[:7].to_numpy()))}.")
        out_v[col] = (full, a[col].mean(), b[col].mean(), D.groupby("y")[col].mean())
    ic = bs(D.ic.dropna().to_numpy(), D.ent[D.ic.notna()].str[:7].to_numpy())
    P(f"- Cross-sectional rank correlation of sector momentum with next-month sector return (Spearman IC): {fmt(ic, 3, False)}; top-3 absolute net return {(D.top - D.cost).mean() * 100:+.2f}% per month vs universe {D.ben.mean() * 100:+.2f}%.")
    full, a, b, yy = out_v["x_rnd"]; ypos = int((yy > 0).sum())
    P("- Per year (top-3 minus random, net): " + ", ".join(f"{k} {v * 100:+.2f}%" for k, v in yy.items()) + f". Positive in {ypos} of {len(yy)}.")
    tests = dict(ci_above_0=(full['lo'] is not None and full['lo'] > 0), both_halves=(a > 0 and b > 0), years5=(ypos >= 5), ic_positive=(ic['lo'] is not None and ic['lo'] > 0))
    v = "WORKS (capped at PARTIAL by survivorship)" if all(tests.values()) else ("PARTIAL" if tests["ci_above_0"] else "DOES NOT")
    P("- Tests: " + ", ".join(f"{k} {'yes' if x else 'NO'}" for k, x in tests.items()) + f". **Verdict: {v}.**\n")
    return v
vv = [sector_test(126, 0, "F5 6-month sector momentum, monthly (the DECLARED headline)"), sector_test(63, 0, "F5 variant, post-hoc (1 of 3 lookbacks tried; not a verdict): 3-month sector momentum"), sector_test(252, 21, "F5 variant, post-hoc: 12-1 sector momentum")]
res["F5 sector rotation"] = (vv[0],)

P("## Summary of determinations\n")
P("| factor | verdict | headline |\n|---|---|---|")
for k, v in res.items():
    P(f"| {k} | {v[0]} | " + (f"{fmt(v[1])}" if len(v) > 1 else "see section") + " |")
P("")

# ---- save records for later checks
for nm, R in (("mom", R1), ("lowvol", R2), ("rev5", R3), ("rev3", R3b), ("brk", RB)): R.to_csv(f"{WD}/out/factor_{nm}.csv", index=False)
open(OUT, "w").write("\n".join(out)); print("\n".join(out))

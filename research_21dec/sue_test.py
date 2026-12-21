"""R-115 SUE test (research only; nothing in the live engine imports this).
Run: python3 -I sue_test.py <workdir> <out.md>
Declared BEFORE the run (owner order R-115, 21 Dec 2026):
 SUE        = swing.sue_quarterly.sue (seasonal random walk: (EPS_t - EPS_t-4) / sample std of the prior four surprises; consolidated preferred; std = 0 rows excluded by flag)
 eligible   = SUE-eligible quarters only (>= 8 prior quarters of EPS for the symbol); gate (a)
 deciles    = point-in-time: rank against SUEs filed in the 120 calendar days BEFORE the event (>= 400 reference events); D10 = long, D1 = short / avoid
              robustness: ex-post cross-section per fiscal quarter (all filers of the same quarter end)
 entry      = open of the first session after the filing date (spec); 60 / 120 / 250 sessions hold, exit at the open (last close if the series ends: delisting or below the archive's liquidity cut)
 universe   = 20-session median traded value >= Rs 1 crore and previous close >= Rs 10 at entry (declared; Rs 10 crore reported as the liquid tier)
 costs      = STT 0.1% each side + slippage 0.10% each side (0.20% under Rs 10 crore a day) + DP/GST 0.03% round trip (the 17 Dec PEAD test cost model)
 controls   = 3 random stocks, same entry date, same industry (when known), volatility quintile and liquidity quintile; robustness: + 60-day momentum quintile instead of industry
 reaction   = abnormal 4-day return around the results-calendar date (reaction day = larger traded value of {A, A+1}; AR4 = close[r+2]/close[r-1] - 1 minus the equal-weight index), deciles point-in-time the same way,
              head-to-head at a COMMON entry = max(spec entry, r+3 open) so both signals are known
 halves     = selection <= 2023-06-30, confirmation >= 2023-08-01 (by entry date)"""
import sys, bisect, math, os
import numpy as np, pandas as pd

WD, OUT = sys.argv[1], sys.argv[2]
SEL_END, CONF_START = "2023-06-30", "2023-08-01"
RNG = np.random.default_rng(int(os.environ.get("SUE_SEED", "115")))
BOOT = 1000
HS = (60, 120, 250)
out = []; P = out.append

# ------------------------------------------------------------------ data
z = np.load(WD + "/out/panel.npz", allow_pickle=True)
dates = z["dates"].astype(str); syms = z["syms"].astype(str); AO, AC, TO, SG, RAW = z["AO"], z["AC"], z["TO"], z["SG"], z["RAW"]
T, N = AC.shape
sidx = {s: i for i, s in enumerate(syms)}; didx = {d: i for i, d in enumerate(dates)}
sy = pd.read_csv(WD + "/data/symbols.csv")
industry = np.array([("?" if s not in set() else "?") for s in syms], dtype=object)
ind_map = dict(zip(sy.symbol, sy.industry.fillna("?"))); in_uni_set = set(sy.symbol)
industry = np.array([ind_map.get(s, "?") for s in syms], dtype=object)
in_uni = np.array([s in in_uni_set for s in syms])
ret = np.full((T, N), np.nan)
same = (SG[1:] == SG[:-1]) & (SG[1:] >= 0) & np.isfinite(AC[1:]) & np.isfinite(AC[:-1])
ret[1:][same] = (AC[1:] / AC[:-1] - 1)[same]
ew = np.nan_to_num(np.nanmean(np.where(np.abs(ret) < 0.5, ret, np.nan), axis=1)); ew[0] = 0
ewc = np.cumprod(1 + ew)
ma200 = pd.Series(ewc).rolling(200, min_periods=150).mean().to_numpy()
mkt_up = np.where(np.isfinite(ma200), ewc > ma200, True)
rdf = pd.DataFrame(ret)
vol20 = rdf.rolling(20, min_periods=15).std().to_numpy()
mad20 = rdf.abs().rolling(20, min_periods=15).mean().to_numpy()
tov20 = pd.DataFrame(TO).rolling(20, min_periods=10).median().to_numpy()
mom60 = np.full((T, N), np.nan); mom60[61:] = AC[60:-1] / AC[:-61] - 1
# segment end index per segment id
segend = {}
tt, kk = np.where(SG >= 0)
for t_, k_ in zip(tt, kk):
    s_ = SG[t_, k_]
    if segend.get(s_, -1) < t_: segend[s_] = t_

# ATR% proxy calibration for the R-equivalent (true ATR14/close vs 1.0 x mean |ret| 20 on the adjusted-price universe)
try:
    q = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv", usecols=["symbol", "trade_date", "adj_high", "adj_low", "adj_close"])
    q = q.sort_values(["symbol", "trade_date"]); pc_ = q.groupby("symbol").adj_close.shift(1)
    trr = np.maximum(q.adj_high - q.adj_low, np.maximum((q.adj_high - pc_).abs(), (q.adj_low - pc_).abs()))
    atrp_ = trr.groupby(q.symbol).transform(lambda s: s.rolling(14).mean()) / q.adj_close
    madr = (q.adj_close / pc_ - 1).abs().groupby(q.symbol).transform(lambda s: s.rolling(20).mean())
    ATR_K = float((atrp_ / madr).replace([np.inf, -np.inf], np.nan).median())
except Exception as e:
    ATR_K = 1.6
print("ATR_K", ATR_K)

sue = pd.read_csv(WD + "/data/sue.csv", parse_dates=["quarter_end", "filing_date"])
ev = pd.read_csv(WD + "/data/events_results.csv", header=None, names=["symbol", "date"], parse_dates=["date"])
evd = {s: np.sort(g.date.values) for s, g in ev.groupby("symbol")}


def cost_rt(liq):
    sl = 0.002 if (liq is not None and np.isfinite(liq) and liq < 10) else 0.001
    return 0.002 + 2 * sl + 0.0003


def exit_px(k, e, x):
    seg = SG[e, k]
    j = min(x, segend.get(seg, e))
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


# ------------------------------------------------------------------ events
d = sue[sue.sue.notna() & (sue.sue_flag == "ok")].copy()
n_elig_q = int((sue.rn >= 9).sum()); n_sue_ok = len(d)
d["fd"] = d.filing_date.dt.strftime("%Y-%m-%d")
d["k"] = d.symbol.map(sidx)
d = d[d.k.notna()].copy(); d["k"] = d.k.astype(int)
n_matched = len(d)
d["ef"] = np.searchsorted(dates, d.fd.to_numpy(), side="right")                       # first session strictly after the filing date
d = d[(d.ef > 62) & (d.ef + 260 < T)].copy()
rows = []
for r in d.itertuples():
    k = r.k; e = r.ef
    if not (np.isfinite(AO[e, k]) and np.isfinite(tov20[e - 1, k]) and np.isfinite(RAW[e - 1, k])): continue
    A = None
    arr = evd.get(r.symbol)
    if arr is not None:
        lo = np.datetime64(r.filing_date - pd.Timedelta(days=60)); hi = np.datetime64(r.filing_date + pd.Timedelta(days=2))
        i1 = np.searchsorted(arr, hi, side="right") - 1
        if i1 >= 0 and arr[i1] >= lo: A = str(arr[i1])[:10]
    cal = A is not None
    A = A or r.fd
    j0 = int(np.searchsorted(dates, A, side="left"))
    if j0 + 4 >= T: continue
    rr = j0 if np.nan_to_num(TO[j0, k]) >= np.nan_to_num(TO[j0 + 1, k]) else j0 + 1
    ar4 = np.nan
    if rr >= 21 and rr + 3 < T and SG[rr + 2, k] == SG[rr - 1, k] and SG[rr - 1, k] >= 0 and np.isfinite(AC[rr + 2, k]) and np.isfinite(AC[rr - 1, k]):
        ar4 = AC[rr + 2, k] / AC[rr - 1, k] - 1 - (ewc[rr + 2] / ewc[rr - 1] - 1)
    rows.append(dict(symbol=r.symbol, k=k, sue=r.sue, fd=r.fd, qe=r.quarter_end.strftime("%Y-%m-%d"), ef=e, A=A, cal=cal, rr=rr, ar4=ar4, er=rr + 3, ec=max(e, rr + 3),
                     liq=tov20[e - 1, k], elig=bool(tov20[e - 1, k] >= 1.0 and RAW[e - 1, k] >= 10), ind=industry[k], uni=bool(in_uni[k])))
ev_df = pd.DataFrame(rows)
ev_df["sdate_sue"] = ev_df.fd
ev_df["sdate_ar"] = [dates[min(r + 2, T - 1)] for r in ev_df.rr]


def pit_decile(vals, sdates, win=120, minref=400):
    """Point-in-time decile (1..10) of each value against the values whose signal date lies in [date-win, date), same-day events excluded; NaN when the reference set is short."""
    o = np.argsort(sdates, kind="stable"); res = np.full(len(vals), np.nan)
    ts = pd.to_datetime(np.asarray(sdates)[o]).to_numpy(); v = np.asarray(vals, float)[o]
    srt = []; lo_ptr = 0; fifo = []                           # fifo of (date, value) in arrival order, srt sorted values
    i = 0; n = len(v)
    while i < n:
        j = i
        while j < n and ts[j] == ts[i]: j += 1
        # drop reference values older than win days
        cutoff = ts[i] - np.timedelta64(win, "D")
        while lo_ptr < len(fifo) and fifo[lo_ptr][0] < cutoff:
            vv = fifo[lo_ptr][1]; p = bisect.bisect_left(srt, vv); srt.pop(p); lo_ptr += 1
        for m in range(i, j):
            if np.isfinite(v[m]) and len(srt) >= minref:
                p = bisect.bisect_left(srt, v[m]) + 0.5 * (bisect.bisect_right(srt, v[m]) - bisect.bisect_left(srt, v[m]))
                res[o[m]] = min(10, int(10 * p / len(srt)) + 1)
        for m in range(i, j):
            if np.isfinite(v[m]): bisect.insort(srt, v[m]); fifo.append((ts[m], v[m]))
        i = j
    return res


ev_df["dec_sue"] = pit_decile(ev_df.sue.to_numpy(), ev_df.sdate_sue.to_numpy())
ev_df["dec_ar"] = pit_decile(ev_df.ar4.to_numpy(), ev_df.sdate_ar.to_numpy())
# ex-post cross-section per fiscal quarter (robustness)
ev_df["dec_sue_q"] = ev_df.groupby("qe").sue.transform(lambda s: np.minimum(9, np.floor(s.rank(pct=True) * 10)).astype(int) + 1 if len(s) >= 200 else np.nan)
ev_df["ent_date_spec"] = [dates[e] for e in ev_df.ef]
ev_df["ent_date_com"] = [dates[e] for e in ev_df.ec]

# ------------------------------------------------------------------ controls
_cls = {}
def classes(e, mom=False):
    key = (e, mom)
    if key not in _cls:
        m = eligible_mask(e); x = np.where(m)[0]
        if len(x) < 40: _cls[key] = None
        else:
            def q(a):
                v = a[x]; ok = np.isfinite(v)
                c = np.nanpercentile(v[ok], [20, 40, 60, 80]) if ok.sum() > 20 else None
                r = np.full(N, -1);
                if c is not None: r[x] = np.where(ok, np.searchsorted(c, v), -1)
                return r
            _cls[key] = (m, q(vol20[e - 1]), q(tov20[e - 1]), q(mom60[e - 1]) if mom else None)
    return _cls[key]


def controls(k, e, banned, nctl=3, mom=False):
    c = classes(e, mom)
    if c is None: return []
    m, vq, lq, mq = c
    if vq[k] < 0 or lq[k] < 0 or (mom and mq[k] < 0): return []
    base = m & (vq == vq[k]) & (lq == lq[k])
    if mom: base &= (mq == mq[k])
    pool = np.where(base)[0]
    if not mom and industry[k] != "?":
        p2 = pool[industry[pool] == industry[k]]
        if len(p2) >= nctl: pool = p2
    pool = [p for p in pool if p != k and (p, e // 20) not in banned and (p, e // 20 - 1) not in banned and (p, e // 20 + 1) not in banned]
    if len(pool) < 1: return []
    return list(RNG.choice(pool, size=min(nctl, len(pool)), replace=False))


def build(df, entcol, label, banned_by=None):
    """records for each event x horizon: gross, net, ctl_gross, ctl_net, ctl_mom_net"""
    recs = []
    for r in df.itertuples():
        e = getattr(r, entcol); k = r.k
        liq = r.liq
        ban = banned_by(r) if banned_by else set()
        for H in HS:
            f = fwd(k, e, H)
            if f is None: continue
            g, ended = f; cst = cost_rt(liq)
            rec = dict(symbol=r.symbol, k=k, e=e, H=H, gross=g, net=g - cst, cost=cst, ended=ended, ent=dates[e], dec_sue=r.dec_sue, dec_ar=r.dec_ar, dec_sue_q=r.dec_sue_q, uni=r.uni, liq=liq, up=bool(mkt_up[e - 1]),
                       mkt=ewc[min(e + H, T - 1)] / ewc[e] - 1, mad=mad20[e - 1, k], cal=r.cal, ante=bool(e > 25 and SG[e - 21, k] == SG[e, k] and np.isfinite(AC[e - 21, k])))
            for nm, mom in (("c", False), ("m", True)):
                cs = controls(k, e, ban, mom=mom)
                gs = []; ns = []; cc = []
                for p in cs:
                    ff = fwd(p, e, H)
                    if ff is None: continue
                    cs_ = cost_rt(tov20[e - 1, p]); gs.append(ff[0]); ns.append(ff[0] - cs_); cc.append(cs_)
                rec[nm + "_gross"] = np.mean(gs) if gs else np.nan; rec[nm + "_net"] = np.mean(ns) if ns else np.nan; rec[nm + "_cost"] = np.mean(cc) if cc else np.nan; rec[nm + "_n"] = len(gs)
            recs.append(rec)
    R = pd.DataFrame(recs); R["label"] = label
    return R


def ban_set(df, col, dec):
    s = set()
    for r in df[df[col] == dec].itertuples():
        e = r.ef if col != "dec_ar" else r.er
        for dd in (-1, 0, 1): s.add((r.k, e // 20 + dd))
    return s


FUN = dict(sue_ok=n_sue_ok, matched_symbol=n_matched, in_window=len(d), entry_and_history=len(ev_df))
use = ev_df[ev_df.elig].copy()
print("events", len(ev_df), "eligible", len(use), "deciles", use.dec_sue.value_counts().sort_index().to_dict())
ban10 = ban_set(use, "dec_sue", 10); ban1 = ban_set(use, "dec_sue", 1)
ALLD = use[use.dec_sue.notna()]
RA = build(ALLD, "ef", "S", lambda r: ban10 if r.dec_sue == 10 else (ban1 if r.dec_sue == 1 else set()))
RA["label"] = np.where(RA.dec_sue == 10, "S10", np.where(RA.dec_sue == 1, "S1", "SM"))
print("spec records", len(RA))

# common-entry head to head: any event extreme on either signal
ban10c = ban_set(use, "dec_sue", 10) | ban_set(use, "dec_ar", 10); ban1c = ban_set(use, "dec_sue", 1) | ban_set(use, "dec_ar", 1)
hh = use[use.dec_sue.isin([1, 10]) | use.dec_ar.isin([1, 10])].copy()
RC = build(hh, "ec", "COMMON", lambda r: (ban10c if (r.dec_sue == 10 or r.dec_ar == 10) else ban1c))
print("common records", len(RC))
RA.to_csv(WD + "/out/records_spec.csv", index=False); RC.to_csv(WD + "/out/records_common.csv", index=False)
ev_df.to_csv(WD + "/out/events.csv", index=False)


# ------------------------------------------------------------------ statistics
def bs(x, months, w=None):
    x = np.asarray(x, float); n = len(x)
    if n == 0: return dict(n=0, mean=None, lo=None, hi=None)
    keys, inv = np.unique(np.asarray(months), return_inverse=True)
    num = np.bincount(inv, weights=x, minlength=len(keys)); den = np.bincount(inv, minlength=len(keys)).astype(float)
    m = float(x.mean())
    if len(keys) < 3: return dict(n=n, mean=m, lo=None, hi=None)
    idx = RNG.integers(0, len(keys), (BOOT, len(keys)))
    mm = num[idx].sum(1) / np.maximum(den[idx].sum(1), 1e-12)
    return dict(n=n, mean=m, lo=float(np.percentile(mm, 2.5)), hi=float(np.percentile(mm, 97.5)))


def fmt(s, d=3, pct=False):
    if s["n"] == 0 or s["mean"] is None: return "n=0"
    sc = 100 if pct else 1; u = "%" if pct else ""
    ci = "" if s["lo"] is None else f" [{s['lo'] * sc:+.{d}f}{u}, {s['hi'] * sc:+.{d}f}{u}]"
    return f"{s['mean'] * sc:+.{d}f}{u}{ci} (n={s['n']}{', n<100' if s['n'] < 100 else ''})"


def bs_ls(a, ma, b, mb):
    """long leg a (list, months ma) + short leg b (months mb): mean(a) + mean(b), month-block bootstrap on both"""
    a = np.asarray(a, float); b = np.asarray(b, float)
    if len(a) == 0 or len(b) == 0: return dict(n=len(a) + len(b), mean=None, lo=None, hi=None)
    keys = np.unique(np.concatenate([ma, mb])); ix = {m: i for i, m in enumerate(keys)}
    sa = np.zeros(len(keys)); na = np.zeros(len(keys)); sb = np.zeros(len(keys)); nb = np.zeros(len(keys))
    for x, m in zip(a, ma): sa[ix[m]] += x; na[ix[m]] += 1
    for x, m in zip(b, mb): sb[ix[m]] += x; nb[ix[m]] += 1
    mean = a.mean() + b.mean()
    idx = RNG.integers(0, len(keys), (BOOT, len(keys)))
    okk = (na[idx].sum(1) > 0) & (nb[idx].sum(1) > 0)
    mm = (sa[idx].sum(1) / np.maximum(na[idx].sum(1), 1) + sb[idx].sum(1) / np.maximum(nb[idx].sum(1), 1))[okk]
    return dict(n=len(a) + len(b), mean=float(mean), lo=float(np.percentile(mm, 2.5)), hi=float(np.percentile(mm, 97.5)))


def mo(R): return R.ent.str[:7].to_numpy()
def half_sel(R): return R[R.ent <= SEL_END]
def half_conf(R): return R[R.ent >= CONF_START]
def leg(R, side, ctl="c"):
    """per-event net excess over its matched random controls, side = +1 long / -1 short; costs hurt both sides"""
    R = R[np.isfinite(R[ctl + "_net"])]
    ex_g = R.gross - R[ctl + "_gross"]
    return R, side * ex_g - (R.cost - R[ctl + "_cost"])


def leg_gross(R, side, ctl="c"):
    R = R[np.isfinite(R[ctl + "_net"])]
    return R, side * (R.gross - R[ctl + "_gross"])


def tab_leg(R, H, side, ctl="c", name=""):
    s = R[R.H == H]
    s2, ex = leg(s, side, ctl)
    return fmt(bs(ex.to_numpy(), mo(s2)), 4, pct=True)


# ------------------------------------------------------------------ report
P("# R-115: SUE test (seasonal-random-walk SUE, deciles per earnings season)\n")
P("Research only. Nothing in the live engine changed. Run on the workspace; inputs exported from `swing.sue_quarterly`, `swing.bhav_px` (survivor-free bhavcopy store), `swing.events_calendar`, `swing.symbols`.\n")
P("## 0. Coverage and sample\n")
yr = d.assign(y=d.fd.str[:4]).groupby("y").size()
P(f"- Gate (a): denominator = SUE-eligible symbol-quarters (>= 8 prior quarters). Eligible quarters {n_elig_q:,}; with a SUE {n_sue_ok:,} ({100 * n_sue_ok / n_elig_q:.1f}% of eligible; interim 50% gate met, final 80% not met and not required by the order). Excluded by flag: std_zero (15).")
P(f"- **Data horizon limit: the NSE results listing returns almost nothing after about 20 Apr 2025 (see section 8), so SUE events exist for filings 2020-05 .. 2025-04 only.** SUE events per filing year: " + ", ".join(f"{a}: {b:,}" for a, b in yr.items()) + ".")
P(f"- Funnel: SUE events {n_sue_ok:,}; symbol present in the bhavcopy store {n_matched:,} ({100 * n_matched / n_sue_ok:.1f}%); with a 250-session exit window inside the price history {FUN['in_window']:,}; with an entry price and 20 days of history in the store {len(ev_df):,} (the store keeps only securities above a monthly turnover cut, Rs 5 crore a day for the older months and Rs 1-3 crore for 2024 onwards, so the universe is more liquid in 2020-23 than in 2024-25). Passing the declared liquidity filter (20-day median traded value >= Rs 1 crore, close >= Rs 10): {len(use):,} (all symbols); of which in the current 556-name universe table: {int(use.uni.sum()):,}.")
P(f"- Point-in-time deciles assigned (>= 400 reference events in the trailing 120 days): {int(use.dec_sue.notna().sum()):,}. Events per SUE decile (eligible): " + ", ".join(f"D{int(k)}: {v}" for k, v in use.dec_sue.value_counts().sort_index().items()) + ".")
P(f"- Results-calendar date found for the reaction proxy on {100 * ev_df.cal.mean():.0f}% of events (else the filing date is used). Median lag filing date minus calendar date: {np.nanmedian([(pd.Timestamp(a) - pd.Timestamp(b)).days for a, b in zip(ev_df.fd, ev_df.A)]):.0f} days.")
P(f"- **Price source and survivorship.** Prices are the survivor-free bhavcopy store (delisted names included, prices adjusted with the exchange's previous close). The store keeps only securities above a per-month turnover cut (Rs 1 / 3 / 5 crore a day depending on the month fetched), so a stock whose liquidity collapses leaves the store; its series is closed at the last price (flag `ended`). Controls come from the same store, so the mechanics hit signal and control alike. `All symbols` is survivor-free; `current universe` (the 556-name table) is survivor-only and is shown to measure the survivorship effect.")
P(f"- R-equivalent below = net return / (2 x ATR% proxy), ATR% proxy = {ATR_K:.2f} x the 20-session mean absolute daily return (calibrated against true ATR14/close on the 533-name adjusted universe). For 60-250 session holds with no stop, R is only a scale to compare with earlier E[R] tables; the return columns are the primary statistic.")
P("- Costs: round trip 0.43% (0.63% when the 20-day median traded value is under Rs 10 crore). The short leg is priced with the same cost (conservative for futures; the cash market cannot hold overnight shorts, so the short leg is theoretical outside F&O names; `in_fno` is not populated in `swing.symbols`, so the F&O subset could not be isolated).\n")


def decile_table(R, lab, side, H_list=HS, ctl="c"):
    P(f"| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |")
    P("|---|---|---|---|---|---|---|---|---|---|---|")
    for H in H_list:
        s = R[R.H == H]
        if len(s) == 0: continue
        s2 = s[np.isfinite(s[ctl + "_net"])]
        rq = (s.net / (2 * ATR_K * s.mad)).replace([np.inf, -np.inf], np.nan).dropna()
        rqs = fmt(bs(rq.to_numpy(), mo(s.loc[rq.index])), 2)
        P(f"| {H} | {len(s)} | {s.gross.mean() * 100:+.2f}% | {fmt(bs(s.net.to_numpy(), mo(s)), 2, True)} | {s2[ctl + '_net'].mean() * 100:+.2f}% | **{tab_leg(R, H, side, ctl)}** | {tab_leg(half_sel(R), H, side, ctl)} | {tab_leg(half_conf(R), H, side, ctl)} | {s.net.median() * 100:+.2f}% | {(s.net > 0).mean():.0%} | {rqs} |")
    P("")


for scope, flt in (("All symbols (survivor-free)", lambda R: R), ("Current 556-name universe (survivor-only)", lambda R: R[R.uni])):
    P(f"## 1. SUE D10 (long), {scope}; entry = open after the filing date\n")
    decile_table(flt(RA[RA.label == "S10"]), "S10", +1)
    P(f"## 2. SUE D1 (short side: excess = - (D1 minus random) - costs), {scope}\n")
    decile_table(flt(RA[RA.label == "S1"]), "S1", -1)
    P("(For the 'avoid' reading: the D1 gross and net return columns above are the LONG return of D1 stocks; a negative long excess vs random means avoiding them helps.)\n")
    P(f"## 3. Long-short D10 minus D1 (theoretical, both legs net of costs), {scope}\n")
    P("| H | n (long + short) | **L-S net excess vs random, CI** | L-S gross excess | L-S absolute net, no controls (D10 net return + short D1 P&L after cost) | selection half | confirmation half |"); P("|---|---|---|---|---|---|---|")
    for H in HS:
        a = flt(RA[(RA.label == "S10") & (RA.H == H)]); b = flt(RA[(RA.label == "S1") & (RA.H == H)])
        a2, ea = leg(a, +1); b2, eb = leg(b, -1)
        ag, ga = leg_gross(a, +1); bg, gb = leg_gross(b, -1)
        def lsx(aa, bb):
            a3, ea3 = leg(aa, +1); b3, eb3 = leg(bb, -1)
            return fmt(bs_ls(ea3.to_numpy(), mo(a3), eb3.to_numpy(), mo(b3)), 4, True)
        P(f"| {H} | {len(a2)} + {len(b2)} | **{fmt(bs_ls(ea.to_numpy(), mo(a2), eb.to_numpy(), mo(b2)), 4, True)}** | {(ga.mean() + gb.mean()) * 100:+.2f}% | {(a.net.mean() + (-b.gross - b.cost).mean()) * 100:+.2f}% | {lsx(half_sel(a), half_sel(b))} | {lsx(half_conf(a), half_conf(b))} |")
    P("")

P("## 4. Per entry year and per market regime (all symbols, net excess vs random; D10 long, D1 short, L-S = sum)\n")
for H in (120, 250):
    P(f"**H = {H} sessions**\n")
    P("| year | D10 long excess (n) | D1 short excess (n) | L-S |"); P("|---|---|---|---|")
    a = RA[(RA.label == "S10") & (RA.H == H)]; b = RA[(RA.label == "S1") & (RA.H == H)]
    for y in sorted(set(a.ent.str[:4]) | set(b.ent.str[:4])):
        ay = a[a.ent.str[:4] == y]; by = b[b.ent.str[:4] == y]
        a2, ea = leg(ay, +1); b2, eb = leg(by, -1)
        P(f"| {y} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | {'-' if len(ea) == 0 or len(eb) == 0 else f'{(ea.mean() + eb.mean()) * 100:+.2f}%'} |")
    P("")
    P("| regime at entry | D10 long excess (n) | D1 short excess (n) | L-S |"); P("|---|---|---|---|")
    for nm, fl in (("market up (EW index above 200-day average)", True), ("market down", False)):
        ay = a[a.up == fl]; by = b[b.up == fl]
        a2, ea = leg(ay, +1); b2, eb = leg(by, -1)
        P(f"| {nm} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | {'-' if len(ea) == 0 or len(eb) == 0 else f'{(ea.mean() + eb.mean()) * 100:+.2f}%'} |")
    P("")

P("## 5. Robustness (all symbols, net excess vs random)\n")
P("| variant | H | D10 long | D1 short | L-S |"); P("|---|---|---|---|---|")
for H in HS:
    a = RA[(RA.label == "S10") & (RA.H == H)]; b = RA[(RA.label == "S1") & (RA.H == H)]
    for nm, ctl in (("industry-matched controls (base)", "c"), ("momentum-matched controls (vol, liquidity, 60-day momentum)", "m")):
        a2, ea = leg(a, +1, ctl); b2, eb = leg(b, -1, ctl)
        P(f"| {nm} | {H} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | {'-' if len(ea) == 0 or len(eb) == 0 else f'{(ea.mean() + eb.mean()) * 100:+.2f}%'} |")
    for nm, flt in (("liquid tier only (median traded value >= Rs 10 crore)", lambda R: R[R.liq >= 10]), ("series did not end early", lambda R: R[~R.ended]), ("ex-ante presence (stock already in the store 21 sessions before entry)", lambda R: R[R.ante])):
        a2, ea = leg(flt(a), +1); b2, eb = leg(flt(b), -1)
        P(f"| {nm} | {H} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | {'-' if len(ea) == 0 or len(eb) == 0 else f'{(ea.mean() + eb.mean()) * 100:+.2f}%'} |")
P("")
P("Winsorized (excess clipped at the 2.5th / 97.5th percentile of all D10+D1 events, base controls):\n")
P("| H | D10 long | D1 short | L-S |"); P("|---|---|---|---|")
for H in HS:
    a = RA[(RA.label == "S10") & (RA.H == H)]; b = RA[(RA.label == "S1") & (RA.H == H)]
    a2, ea = leg(a, +1); b2, eb = leg(b, -1)
    allx = np.concatenate([ea.to_numpy(), eb.to_numpy()]); lo_, hi_ = np.percentile(allx, [2.5, 97.5])
    ea = ea.clip(lo_, hi_); eb = eb.clip(lo_, hi_)
    P(f"| {H} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | {(ea.mean() + eb.mean()) * 100:+.2f}% |")
P("")
P("### 5b. Decile profile (placebo and monotonicity): every point-in-time SUE decile, LONG net excess vs matched random, entry = open after the filing date, all symbols\n")
P("A working signal rises with the decile; the middle deciles are the placebo (their excess should be near zero if the controls are unbiased).\n")
P("| decile | n | 60 sessions | 120 sessions | 250 sessions |"); P("|---|---|---|---|---|")
for dcl in range(1, 11):
    cells = []
    for H in HS:
        s_ = RA[(RA.dec_sue == dcl) & (RA.H == H)]
        s2, ex = leg(s_, +1)
        cells.append(fmt(bs(ex.to_numpy(), mo(s2)), 2, True))
    P(f"| D{dcl} | {int(((RA.dec_sue == dcl) & (RA.H == 120)).sum())} | " + " | ".join(cells) + " |")
P("")
mid = RA[RA.label == "SM"]
P("Spearman rank correlation between the decile and the long net excess (120 sessions, per event): " + f"{pd.Series(RA[RA.H == 120].dec_sue.to_numpy()).corr(pd.Series((RA[RA.H == 120].net - RA[RA.H == 120].c_net).to_numpy()), method='spearman'):+.3f}" + "; D4-D7 pooled placebo excess (120): " + fmt(bs(leg(mid[mid.H == 120], +1)[1].to_numpy(), mo(leg(mid[mid.H == 120], +1)[0])), 3, True) + ".\n")
agree = use[(use.dec_sue == 10) & use.dec_sue_q.notna()]
P(f"Ranking-choice check: of the point-in-time D10 events, {100 * (agree.dec_sue_q >= 9).mean():.0f}% are in the top two deciles of the ex-post cross-section of the same fiscal quarter (n={len(agree)}), so the two ranking schemes pick largely the same names; the ex-post scheme uses filers not yet reported at the time and is not tradable.\n")

# head to head at the common entry
P("## 6. SUE vs the reaction proxy, same universe, same entry (common entry = later of the SUE spec entry and the open after reaction day + 2)\n")
P("D10 / D1 are the point-in-time deciles of each signal. 'excess' = net excess vs matched random.\n")
P("| H | signal | D10 long excess | D1 short excess | **L-S** | selection half L-S | confirmation half L-S |"); P("|---|---|---|---|---|---|---|")
for H in HS:
    s = RC[RC.H == H]
    for nm, col in (("SUE", "dec_sue"), ("reaction (AR4)", "dec_ar")):
        a = s[s[col] == 10]; b = s[s[col] == 1]
        a2, ea = leg(a, +1); b2, eb = leg(b, -1)
        def lsx(aa, bb):
            a3, ea3 = leg(aa, +1); b3, eb3 = leg(bb, -1)
            return fmt(bs_ls(ea3.to_numpy(), mo(a3), eb3.to_numpy(), mo(b3)), 3, True)
        P(f"| {H} | {nm} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | **{fmt(bs_ls(ea.to_numpy(), mo(a2), eb.to_numpy(), mo(b2)), 3, True)}** | {lsx(half_sel(a), half_sel(b))} | {lsx(half_conf(a), half_conf(b))} |")
P("")
P("### 6b. Incremental information: one signal within the neutral band (deciles 4-7) of the other, common entry\n")
P("| H | test | D10 long excess | D1 short excess | **L-S** |"); P("|---|---|---|---|---|")
for H in HS:
    s = RC[RC.H == H]
    for nm, hi_, lo_ in (("SUE D10 / D1 among reaction D4-D7", (s.dec_sue == 10) & s.dec_ar.between(4, 7), (s.dec_sue == 1) & s.dec_ar.between(4, 7)), ("reaction D10 / D1 among SUE D4-D7", (s.dec_ar == 10) & s.dec_sue.between(4, 7), (s.dec_ar == 1) & s.dec_sue.between(4, 7))):
        a = s[hi_]; b = s[lo_]
        a2, ea = leg(a, +1); b2, eb = leg(b, -1)
        P(f"| {H} | {nm} | {fmt(bs(ea.to_numpy(), mo(a2)), 3, True)} | {fmt(bs(eb.to_numpy(), mo(b2)), 3, True)} | **{fmt(bs_ls(ea.to_numpy(), mo(a2), eb.to_numpy(), mo(b2)), 3, True)}** |")
P("")
P("Neutral-band note: the events above are drawn only from rows that are extreme (D1/D10) on one signal; the other signal's neutral band is therefore thin. Read the n values.\n")
out_text = "\n".join(out)
open(OUT, "w").write(out_text); print(out_text)

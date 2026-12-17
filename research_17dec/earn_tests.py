"""Day 3-4 of the owner's 17 Dec plan. Research only.
 9.  Earnings-tagged Event desk: every historical Event desk signal (gap > 4% on > 5x volume, close over the 20-session high; Phase 2 buy-stop run, event_clean.pkl) tagged against the results calendar:
       earnings  = a `results` event dated on the gap day or the trading day before it
       other     = no results event, but another board event (dividend, fund raise, AGM, ...) in the 3 calendar days up to the gap day
       untagged  = nothing in the calendar
 10/11. PEAD. Declared BEFORE the run (no tuning):
       reaction day r = the day of {E, E+1} (E = results date, first trading day on or after it) with the larger volume
       signal  = reaction-day volume >= 2x its prior 20-day mean AND abnormal 4-day return (close[r+2] / close[r-1] - 1 minus the equal-weight universe over the same days) >= +5% AND close[r+2] >= close[r]
       entry   = open of r+3; exit = open after H trading days, H in {60, 120, 250}; no stop; costs: STT 0.1% each side + slippage 0.10% (0.20% under Rs 10 Cr turnover) each side + DP / GST
       controls= same entry date, same industry, same ATR quintile, same turnover quintile, 2 random stocks, not themselves signals (+-20 days), same H and costs
       also    = the PEAD signature (all events, forward return by abnormal-return bucket, minus the equal-weight universe)
 events file: csv symbol,date,kind  (kind results|other)."""
import sys, pickle, math
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/sq/v3c")
import analyze_v3c as A

OUT = sys.argv[1]
HERE = "/home/claude/sq/earn/"
SEL_END = "2023-06-30"
rng = np.random.default_rng(7)
out = []; P = out.append

# ------------------------------------------------------------------ prices
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv")
px["trade_date"] = px["trade_date"].astype(str)
sym = pd.read_csv("/home/claude/csv_clean/q1_symbols.csv")
ind = dict(zip(sym["symbol"], sym.get("industry", pd.Series(dtype=str)).fillna("?"))) if "industry" in sym else {}
W = {k: px.pivot(index="trade_date", columns="symbol", values=c).sort_index() for k, c in (("o", "adj_open"), ("h", "adj_high"), ("l", "adj_low"), ("c", "adj_close"), ("v", "volume"))}
dates = list(W["c"].index); didx = {d: i for i, d in enumerate(dates)}
C, O, V, Hh, L = (W[k].to_numpy(float) for k in ("c", "o", "v", "h", "l"))
cols = list(W["c"].columns); cidx = {s: i for i, s in enumerate(cols)}
ret = np.where(np.isfinite(C[1:] / C[:-1]), C[1:] / C[:-1] - 1, np.nan)
ew = np.concatenate([[0.0], np.nanmean(ret, axis=1)]); ewc = np.cumprod(1 + np.nan_to_num(ew))        # equal-weight universe index (daily mean return)
ma200 = pd.Series(ewc).rolling(200).mean().to_numpy()
mkt_up = np.where(np.isfinite(ma200), ewc > ma200, False)
tr = np.maximum(Hh[1:] - L[1:], np.maximum(abs(Hh[1:] - C[:-1]), abs(L[1:] - C[:-1])))
tr = np.vstack([np.full((1, C.shape[1]), np.nan), tr])
atr = pd.DataFrame(tr).rolling(14).mean().to_numpy()
atrp = atr / C
tov = pd.DataFrame(C * V).rolling(20).median().to_numpy() / 1e7                   # Rs crore
atrq = {}; tovq = {}
for i in range(len(dates)):
    a = atrp[i]; t = tov[i]
    ok = np.isfinite(a); atrq[i] = np.where(ok, np.searchsorted(np.nanpercentile(a[ok], [20, 40, 60, 80]), a) if ok.sum() > 20 else -1, -1)
    ok2 = np.isfinite(t); tovq[i] = np.where(ok2, np.searchsorted(np.nanpercentile(t[ok2], [20, 40, 60, 80]), t) if ok2.sum() > 20 else -1, -1)
indarr = np.array([ind.get(s, "?") for s in cols])


def cost_rt(liq):
    sl = 0.002 if (liq is not None and liq < 10) else 0.001
    return 0.002 + 2 * sl + 0.0003


# ------------------------------------------------------------------ events
def _p(tok):
    sy, d = tok.split(":"); return sy, "20" + d[:2] + "-" + d[2:4] + "-" + d[4:]
sigl = [_p(t) for t in open(HERE + "pead_sigs.txt").read().split()]
res = pd.DataFrame(sigl, columns=["symbol", "date"]).drop_duplicates()
gap_res = {_p(t) for t in open(HERE + "gap_res.txt").read().split()}
gap_oth = {_p(t) for t in open(HERE + "gap_oth.txt").read().split()}
P("# Day 3-4: earnings tests (Event desk tagging, PEAD)\n")
P(f"Events calendar (NSE board meetings, results type) backfilled 2017-12 .. 2026-12 (17,401 rows, 14,844 results). Both tests were computed against it INSIDE the database for the candidate lists and then re-evaluated here on the price history: PEAD candidate list = {len(res)} results events that passed the declared rule in SQL; Event desk tags = {len(gap_res)} earnings-tagged and {len(gap_oth)} other-tagged gap days out of 820 gap days found by the same rule in SQL. Prices {dates[0]} .. {dates[-1]}, {len(cols)} symbols.\n")


def first_td(d):
    i = np.searchsorted(dates, d)
    return i if i < len(dates) else None


# ------------------------------------------------------------------ 9. Event desk tagging
d = pickle.load(open("/home/claude/sq/out/event_clean.pkl", "rb"))["rows"]
bs_ = [r for r in d if r["mode"] == "buystop"]
def tag(symbol, day):
    if (symbol, day) in gap_res: return "earnings"
    if (symbol, day) in gap_oth: return "other"
    return "untagged"


rows9 = []
for r in bs_:
    t = tag(r["symbol"], r["day"])
    rows9.append((t, r))
P("## 9. Event desk (Phase 2 buy-stop run, 783 signals, 2019-01-24 .. 2026-12-08), tagged against the results calendar\n")
cover_from = "2019-01-01"
P("Tag rule: earnings = a results event dated on the gap day or the trading day before; other = no results event but another board event within the 3 calendar days up to the gap day; untagged = nothing in the calendar. The calendar is a board-meeting calendar, not a news feed: the 'other' bucket is a proxy for news and holds only 7 gap days in 8 years, so the comparison that can be made is earnings vs untagged (untagged includes news gaps, sector moves and any result the calendar missed).\n")
P("| tag | signals | filled | net E[R] per filled trade, CI | selection half | confirmation half | win rate | gross E[R] | mean gap % (open vs prior close) |")
P("|---|---|---|---|---|---|---|---|---|")
for t in ("earnings", "other", "untagged", "ALL"):
    sub = [r for tg, r in rows9 if tg is not None and r["day"] >= cover_from and (t == "ALL" or tg == t)]
    fl = [r for r in sub if r["net"][2]]
    if not fl:
        P(f"| {t} | {len(sub)} | 0 | n=0 | | | | | |"); continue
    x = [r["net"][0] for r in fl]; g = [r["gross"][0] for r in fl]
    s = A.bs(x, [r["day"][:7] for r in fl])
    hs = []
    for h in ("sel", "conf"):
        xx = [r["net"][0] for r in fl if A.half(r["day"]) == h]
        hs.append(f"{np.mean(xx):+.3f} (n={len(xx)})" if xx else "-")
    gaps = []
    for r in sub:
        j = didx.get(r["day"]); k = cidx.get(r["symbol"])
        if j and k is not None and np.isfinite(O[j, k]) and np.isfinite(C[j - 1, k]):
            gaps.append(O[j, k] / C[j - 1, k] - 1)
    P(f"| {t} | {len(sub)} | {len(fl)} | {A.fmt(s)} | {hs[0]} | {hs[1]} | {np.mean([v > 0 for v in x]):.0%} | {np.mean(g):+.3f} | {np.mean(gaps) * 100:.1f} |")
P("")
# earnings vs untagged difference (unpaired): bootstrap on months, diff of means
def diff_boot(a, b, blocks_a, blocks_b, B=1000):
    ma_ = sorted(set(blocks_a) | set(blocks_b)); idx = {m: i for i, m in enumerate(ma_)}
    sa = np.zeros(len(ma_)); na = np.zeros(len(ma_)); sb = np.zeros(len(ma_)); nb = np.zeros(len(ma_))
    for x, m in zip(a, blocks_a): sa[idx[m]] += x; na[idx[m]] += 1
    for x, m in zip(b, blocks_b): sb[idx[m]] += x; nb[idx[m]] += 1
    out_ = []
    for _ in range(B):
        k = rng.integers(0, len(ma_), len(ma_))
        if na[k].sum() == 0 or nb[k].sum() == 0: continue
        out_.append(sa[k].sum() / na[k].sum() - sb[k].sum() / nb[k].sum())
    return np.mean(a) - np.mean(b), np.percentile(out_, 2.5), np.percentile(out_, 97.5)
fe = [r for tg, r in rows9 if tg == "earnings" and r["day"] >= cover_from and r["net"][2]]
fu = [r for tg, r in rows9 if tg == "untagged" and r["day"] >= cover_from and r["net"][2]]
if len(fe) > 5 and len(fu) > 5:
    m_, lo, hi = diff_boot([r["net"][0] for r in fe], [r["net"][0] for r in fu], [r["day"][:7] for r in fe], [r["day"][:7] for r in fu])
    P(f"**Earnings-tagged minus untagged, net E[R] per filled trade: {m_:+.3f} [{lo:+.3f}, {hi:+.3f}]** (n={len(fe)} vs {len(fu)}).\n")
P("Per year (earnings-tagged / untagged, filled trades, net E[R] and n):\n")
P("| year | earnings | untagged |"); P("|---|---|---|")
for y in range(2019, 2027):
    a = [r["net"][0] for tg, r in rows9 if tg == "earnings" and r["day"][:4] == str(y) and r["net"][2] and r["day"] >= cover_from]
    b = [r["net"][0] for tg, r in rows9 if tg == "untagged" and r["day"][:4] == str(y) and r["net"][2] and r["day"] >= cover_from]
    P(f"| {y} | {'-' if not a else f'{np.mean(a):+.3f} (n={len(a)})'} | {'-' if not b else f'{np.mean(b):+.3f} (n={len(b)})'} |")
P("")

# ------------------------------------------------------------------ 10/11. PEAD
HS = (60, 120, 250)
cand = []
for r in res.itertuples():
    k = cidx.get(r.symbol)
    if k is None: continue
    j0 = first_td(r.date)
    if j0 is None or j0 < 25 or j0 + 2 >= len(dates): continue
    if dates[j0] > (pd.Timestamp(r.date) + pd.Timedelta(days=5)).strftime("%Y-%m-%d"): continue
    j1 = j0 + 1
    rr = j0 if (np.nan_to_num(V[j0, k]) >= np.nan_to_num(V[j1, k])) else j1
    if rr < 21 or rr + 3 >= len(dates): continue
    av = np.nanmean(V[rr - 20:rr, k])
    if not (av > 0 and np.isfinite(C[rr - 1, k]) and np.isfinite(C[rr + 2, k]) and np.isfinite(O[rr, k])): continue
    rel = V[rr, k] / av
    car = C[rr + 2, k] / C[rr - 1, k] - 1
    mk = ewc[rr + 2] / ewc[rr - 1] - 1
    ar = car - mk
    gap = O[rr, k] / C[rr - 1, k] - 1
    cand.append(dict(sym=r.symbol, k=k, E=r.date, r=rr, rel=rel, ar=ar, gap=gap, ft=C[rr + 2, k] >= C[rr, k], ent=rr + 3, entd=dates[rr + 3], liq=tov[rr, k], atrp=atrp[rr, k]))
cd = pd.DataFrame(cand)
cd = cd[cd.entd >= "2019-03-01"].reset_index(drop=True)
P("## 10. PEAD build\n")
P(f"Candidate events matched to price history: {len(cd)} (of {len(res)}); the exact rule re-applied here keeps {len(cd[(cd.rel >= 2) & (cd.ar >= 0.05) & cd.ft])} ({len(cd[(cd.rel >= 2) & (cd.ar >= 0.05) & cd.ft]) / max(1, len(cd)):.0%}); entry dates {cd.entd.min()} .. {cd.entd.max()}. Reaction proxy only: no actual-vs-estimate is available (probe: Yahoo 401, trendlyne 404, screener login-walled); the proxy is the abnormal 4-day return on a volume spike plus follow-through, so it measures the market's reading of the result, not the size of the surprise against consensus.\n")
sig = cd[(cd.rel >= 2) & (cd.ar >= 0.05) & cd.ft].copy()
P(f"Signals (relvol >= 2, abnormal 4-day return >= +5%, follow-through): {len(sig)} events over {sig.sym.nunique()} symbols; per year: " + ", ".join(f"{y}: {int((sig.entd.str[:4] == str(y)).sum())}" for y in range(2019, 2027)) + ".\n")


def fwd(k, ent, H):
    ex = ent + H
    if ex >= len(dates): return None
    a, b = O[ent, k], O[ex, k]
    if not (np.isfinite(a) and np.isfinite(b) and a > 0): return None
    return b / a - 1, ewc[ex] / ewc[ent] - 1


# signature
P("### Signal events: forward return from the r+3 open minus the equal-weight universe, gross (the signature of all events by bucket is computed in SQL separately)\n"); P("### (signal row) (forward return from the r+3 open minus the equal-weight universe, gross, per event)\n")
P("| bucket (abnormal 4-day return) | n | 60d excess, CI | 120d excess, CI | 250d excess, CI |"); P("|---|---|---|---|---|")
bk = [(">= +5% with relvol >= 2 and follow-through (the signal)", None, None)]
for nm, lo, hi in bk:
    sub = sig if lo is None else cd[(cd.ar > lo) & (cd.ar <= hi)]
    cells = []
    for H in HS:
        v = []; bl = []
        for e in sub.itertuples():
            f = fwd(e.k, e.ent, H)
            if f: v.append(f[0] - f[1]); bl.append(e.entd[:7])
        cells.append(A.fmt(A.bs(v, bl)) if v else "n=0")
    P(f"| {nm} | {len(sub)} | " + " | ".join(cells) + " |")
P("")

# controls
atrq_a = {}
def controls(e, H, nctl=2, banned=None):
    i = e.ent
    pool = np.where((indarr == indarr[e.k]) & (atrq[i] == atrq[i][e.k]) & (tovq[i] == tovq[i][e.k]) & (atrq[i] >= 0) & (tovq[i] >= 0))[0]
    pool = [p for p in pool if p != e.k and np.isfinite(O[i, p]) and i + H < len(dates) and np.isfinite(O[i + H, p]) and (banned is None or (p, i // 20) not in banned)]
    lvl = "ind+atr+tov"
    if len(pool) < nctl:
        pool = np.where((atrq[i] == atrq[i][e.k]) & (tovq[i] == tovq[i][e.k]) & (atrq[i] >= 0))[0]
        pool = [p for p in pool if p != e.k and np.isfinite(O[i, p]) and i + H < len(dates) and np.isfinite(O[i + H, p]) and (banned is None or (p, i // 20) not in banned)]
        lvl = "atr+tov"
    if len(pool) < 1: return [], lvl
    ch = rng.choice(pool, size=min(nctl, len(pool)), replace=False)
    return list(ch), lvl


_mq = {}
def momq_at(i):
    if i not in _mq:
        if i < 70: _mq[i] = np.full(C.shape[1], -1)
        else:
            m = C[i - 7] / C[i - 67] - 1; ok = np.isfinite(m)
            _mq[i] = np.where(ok, np.searchsorted(np.nanpercentile(m[ok], [20, 40, 60, 80]), m), -1) if ok.sum() > 20 else np.full(C.shape[1], -1)
    return _mq[i]


def controls_mom(e, H, nctl=2, banned=None):
    i = e.ent; mq = momq_at(i)
    pool = np.where((atrq[i] == atrq[i][e.k]) & (tovq[i] == tovq[i][e.k]) & (mq == mq[e.k]) & (atrq[i] >= 0) & (mq >= 0))[0]
    pool = [p for p in pool if p != e.k and np.isfinite(O[i, p]) and i + H < len(dates) and np.isfinite(O[i + H, p]) and (banned is None or (p, i // 20) not in banned)]
    if len(pool) < 1: return []
    return list(rng.choice(pool, size=min(nctl, len(pool)), replace=False))


banned = {(int(e.k), e.ent // 20 + dd) for e in sig.itertuples() for dd in (-1, 0, 1)}
recs = []
for e in sig.itertuples():
    for H in HS:
        f = fwd(e.k, e.ent, H)
        if not f: continue
        liq = e.liq if np.isfinite(e.liq) else None
        net = f[0] - cost_rt(liq)
        ch, lvl = controls(e, H, banned=banned)
        cn = []
        for p in ch:
            g = O[e.ent + H, p] / O[e.ent, p] - 1
            cn.append(g - cost_rt(tov[e.r, p] if np.isfinite(tov[e.r, p]) else None))
        ch2 = controls_mom(e, H, banned=banned)
        cn2 = [(O[e.ent + H, p] / O[e.ent, p] - 1) - cost_rt(tov[e.r, p] if np.isfinite(tov[e.r, p]) else None) for p in ch2]
        recs.append(dict(ar=e.ar, ctl2=(np.mean(cn2) if cn2 else np.nan), H=H, sym=e.sym, entd=e.entd, ent=e.ent, gross=f[0], mkt=f[1], net=net, ctl=(np.mean(cn) if cn else np.nan), n_ctl=len(cn), atrp=e.atrp, up=bool(mkt_up[e.r]), lvl=lvl))
R = pd.DataFrame(recs)
P("## 11. PEAD factor test (signal trades, long only, net of costs; entry r+3 open; no stop)\n")
P("R-equivalent = net return / (2 x ATR%) at entry, only to compare with the earlier E[R] tables.\n")
P("| horizon | trades | net return per trade, CI | controls (matched random) | **spread vs matched random, CI** | **spread vs equal-weight index (hedged with index futures, hedge cost ignored)**, CI | selection half (vs random) | confirmation half (vs random) | R-equivalent | win rate |")
P("|---|---|---|---|---|---|---|---|---|---|")
for H in HS:
    s = R[(R.H == H)]
    s2 = s[np.isfinite(s.ctl)]
    if len(s) == 0: continue
    bl = [x[:7] for x in s.entd]; bl2 = [x[:7] for x in s2.entd]
    ssel = s2[s2.entd <= SEL_END]; sc = s2[s2.entd >= "2023-08-01"]
    hh = lambda z: "n=0" if len(z) == 0 else A.fmt(A.bs((z.net - z.ctl).to_numpy(), [x[:7] for x in z.entd]))
    rq = (s.net / (2 * s.atrp)).replace([np.inf, -np.inf], np.nan).dropna()
    P(f"| {H}d | {len(s)} | {A.fmt(A.bs(s.net.to_numpy(), bl))} | {s2.ctl.mean():+.4f} | **{hh(s2)}** | **{A.fmt(A.bs((s.gross - s.mkt).to_numpy(), bl))}** | {hh(ssel)} | {hh(sc)} | {rq.mean():+.2f} | {(s.net > 0).mean():.0%} |")
P("")
P("### Per year (spread vs matched random, 120d horizon; 250d in the next table)\n")
for H in (120, 250):
    P(f"**H = {H} days**\n")
    P("| year | trades | net return, mean | spread vs random, CI | spread vs index, CI |"); P("|---|---|---|---|---|")
    s = R[R.H == H]
    for y in range(2019, 2027):
        z = s[s.entd.str[:4] == str(y)]
        if len(z) == 0: continue
        z2 = z[np.isfinite(z.ctl)]
        P(f"| {y} | {len(z)} | {z.net.mean():+.3f} | {A.fmt(A.bs((z2.net - z2.ctl).to_numpy(), [x[:7] for x in z2.entd])) if len(z2) else 'n=0'} | {A.fmt(A.bs((z.gross - z.mkt).to_numpy(), [x[:7] for x in z.entd]))} |")
    P("")
P("### By market state at the reaction day (equal-weight index above / below its 200-day average), 120d\n")
P("| state | trades | spread vs random, CI | net return, mean |"); P("|---|---|---|---|")
s = R[R.H == 120]
for nm, flag in (("market up", True), ("market down", False)):
    z = s[(s.up == flag) & np.isfinite(s.ctl)]
    P(f"| {nm} | {len(z)} | {A.fmt(A.bs((z.net - z.ctl).to_numpy(), [x[:7] for x in z.entd])) if len(z) else 'n=0'} | {s[s.up == flag].net.mean():+.3f} |")
P("")
P(f"Control matching: {R.lvl.value_counts().to_dict()} (ind+atr+tov = same industry, ATR quintile and turnover quintile; atr+tov = fallback).\n")

P("### Robustness 1: controls matched ALSO on prior 60-day momentum quintile (same date, ATR quintile, turnover quintile, momentum quintile; no industry), so the spread is not generic price momentum\n")
P("| horizon | trades | spread vs momentum-matched random, CI | selection half | confirmation half |"); P("|---|---|---|---|---|")
for H in HS:
    s2 = R[(R.H == H) & np.isfinite(R.ctl2)]
    if len(s2) == 0: continue
    hh = lambda z: "n=0" if len(z) == 0 else A.fmt(A.bs((z.net - z.ctl2).to_numpy(), [x[:7] for x in z.entd]))
    P(f"| {H}d | {len(s2)} | **{hh(s2)}** | {hh(s2[s2.entd <= SEL_END])} | {hh(s2[s2.entd >= '2023-08-01'])} |")
P("")
P("### Robustness 2: dose-response by the size of the reaction (abnormal 4-day return), spread vs matched random (industry-matched controls)\n")
P("| abnormal 4-day return | H | trades | spread vs random, CI |"); P("|---|---|---|---|")
for lo, hi in ((0.05, 0.08), (0.08, 0.12), (0.12, 9)):
    for H in (60, 120, 250):
        z = R[(R.H == H) & (R.ar >= lo) & (R.ar < hi) & np.isfinite(R.ctl)]
        if len(z): P(f"| {lo:.0%}..{'' if hi > 1 else f'{hi:.0%}'} | {H}d | {len(z)} | {A.fmt(A.bs((z.net - z.ctl).to_numpy(), [x[:7] for x in z.entd]))} |")
P("")
P("### Robustness 3: calendar-month cohorts (each entry month = one observation): mean spread vs matched random and its information ratio\n")
P("| horizon | months | mean monthly spread | std | annualised IR (mean/std x sqrt(12)) | months with positive spread |"); P("|---|---|---|---|---|---|")
for H in HS:
    z = R[(R.H == H) & np.isfinite(R.ctl)].copy(); z["m"] = z.entd.str[:7]; z["d"] = z.net - z.ctl
    g = z.groupby("m").d.mean()
    P(f"| {H}d | {len(g)} | {g.mean():+.4f} | {g.std():.4f} | {g.mean() / g.std() * math.sqrt(12):.2f} | {(g > 0).mean():.0%} |")
P("")
open(OUT, "w").write("\n".join(out)); print("\n".join(out))

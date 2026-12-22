"""r124_rework.py — R-124 rework diagnosis (research only). Reads the near rows of the R-123 capture (layer details + 20/120/500-session forward returns).
For each layer to rework: IC of every scale-free sub-feature, the day-demeaned forward return by feature bin (shows the SHAPE the scoring curve should follow), and a proposed curve tested on the same IC machinery."""
import pickle, sys
import numpy as np
from collections import defaultdict
sys.path.insert(0, ".")
import r123_ic_derive as X                                                        # noqa: E402  (run with cwd = repo root, research_21dec on the path)

recs = pickle.load(open("/home/claude/r124/near_recs.pkl", "rb"))
recs.sort(key=lambda r: (r["day"], r["symbol"]))
days = np.array([r["day"] for r in recs]); N = len(recs)
stage = np.array([-1 if r["stage"] is None else r["stage"] for r in recs])
FW = {"near": np.array([np.nan if r["fwd20"] is None else r["fwd20"] for r in recs]), "medium": np.array([np.nan if r["fwd120"] is None else r["fwd120"] for r in recs]),
      "long": np.array([np.nan if r["fwd500"] is None else r["fwd500"] for r in recs])}
elig = {"near": stage == 2, "medium": stage == 2, "long": np.isin(stage, (1, 2))}
ind = np.array([r["ind"] or "?" for r in recs])
def feat(name):
    return np.array([r["detail"].get(name, np.nan) if "detail" in r else np.nan for r in recs], float)
def layer(name):
    return np.array([np.nan if r["layers"].get(name) is None else r["layers"][name] for r in recs], float)
groups = [(d, i, j) for d, i, j in X.day_groups({"day": days})]
half = {h: {d: X.half_of(d, h) for d in np.unique(days)} for h in X.HOR}

def daily_ic(v, h):
    out = {}
    for d, i, j in groups:
        m = elig[h][i:j] & ~np.isnan(FW[h][i:j]) & ~np.isnan(v[i:j])
        if m.sum() >= X.NMIN and np.nanstd(v[i:j][m]) > 0:
            out[d] = X.spearman(X.wins(v[i:j][m]), X.wins(FW[h][i:j][m]))
    return out
def ic_row(v, h):
    s = daily_ic(v, h); ds = sorted(s)
    a = np.array([s[d] for d in ds])
    S = X.summ(a, h)
    se = X.summ([s[d] for d in ds if half[h][d] == "sel"], h); co = X.summ([s[d] for d in ds if half[h][d] == "conf"], h)
    return S, se, co
def binned(v, h, edges):
    """mean day-demeaned forward return (winsorised per day) by feature bin, pooled over days."""
    acc = defaultdict(list)
    for d, i, j in groups:
        m = elig[h][i:j] & ~np.isnan(FW[h][i:j]) & ~np.isnan(v[i:j])
        if m.sum() < X.NMIN: continue
        y = X.wins(FW[h][i:j][m]); y = y - y.mean(); x = v[i:j][m]
        b = np.digitize(x, edges)
        for k in np.unique(b): acc[k].append(y[b == k].mean())
    return {k: (np.mean(a), len(a)) for k, a in sorted(acc.items())}
def show_bins(name, v, h, edges, labels=None):
    r = binned(v, h, edges)
    print(f"  {name} ({h}): " + " | ".join(f"{(labels[k] if labels else k)}: {m*100:+.2f}%" for k, (m, n) in r.items()))

P = print
P("# R-124 rework diagnosis inputs (near rows of the R-123 capture; primary pool; day-demeaned forward return by bin)\n")
# ---- technical
rsi, d200, s50, s200, base = feat("technical.rsi"), feat("technical.dist200"), feat("technical.slope50"), feat("technical.slope200"), feat("technical.base")
tech = layer("technical")
P("## technical\n")
for h in X.HOR:
    P(f"### {h}")
    show_bins("RSI bins <30,30-45,45-55,55-70,70-80,>80", rsi, h, [30, 45, 55, 70, 80], ["<30", "30-45", "45-55", "55-70", "70-80", ">80"])
    show_bins("dist200 <-10%,-10-0,0-25,25-60,>60", d200, h, [-0.10, 0.0, 0.25, 0.60], ["<-10%", "-10..0", "0..25", "25..60", ">60%"])
    show_bins("slope50 (10d) <-2%,-2..0,0..3,3..8,>8", s50, h, [-0.02, 0.0, 0.03, 0.08], ["<-2%", "-2..0", "0..3", "3..8", ">8%"])
    show_bins("slope200 (20d) <-1%,-1..0,0..2,2..5,>5", s200, h, [-0.01, 0.0, 0.02, 0.05], ["<-1%", "-1..0", "0..2", "2..5", ">5%"])
def ramp(x, lo, hi): return np.clip((x - lo) / (hi - lo), 0, 1) * 100
rsi_new = np.where(rsi < 30, 20 + 0 * rsi, np.where(rsi < 45, 20 + (rsi - 30) / 15 * 30, np.where(rsi < 55, 50 + (rsi - 45) / 10 * 30, 100.0)))   # unchanged to 55; no penalty above 70
slope_pts = 0.5 * ramp(s50, -0.02, 0.03) + 0.5 * ramp(s200, -0.01, 0.02)
slope_new = 0.5 * ramp(s50, -0.02, 0.08) + 0.5 * ramp(s200, -0.01, 0.05)                                                                                   # wider ramp: stays monotone to the tail
dist_new = np.where(d200 < -0.10, 0.0, np.where(d200 < 0.0, (d200 + 0.10) / 0.10 * 40, 40 + np.clip(d200, 0, 0.60) / 0.60 * 60))                              # monotone to +60%, no fall-off
base_old = base
base_new = 0.40 * rsi_new + 0.20 * slope_new + 0.40 * dist_new
P("\n### technical: old base vs proposed monotone base (bonuses excluded: stack / divergence flags are not in the capture)\n")
P("| horizon | old base IC (t_NW) sel / conf | proposed base IC (t_NW) sel / conf |\n|---|---|---|")
for h in X.HOR:
    a, as_, ac = ic_row(base_old, h); b, bs_, bc = ic_row(base_new, h)
    P(f"| {h} | {X.f3(a['mean'],4)} ({X.f3(a['t_nw'],1)}) · {X.f3(as_['mean'],4)} / {X.f3(ac['mean'],4)} | {X.f3(b['mean'],4)} ({X.f3(b['t_nw'],1)}) · {X.f3(bs_['mean'],4)} / {X.f3(bc['mean'],4)} |")
# ---- sector
P("\n## sector\n")
rk, rs_, tp = feat("sector.rank"), feat("sector.rank_score"), feat("sector.tier_points")
for h in X.HOR:
    show_bins("sector rank (1=best) 1-3,4-6,7-10,11-15,>15", rk, h, [4, 7, 11, 16], ["1-3", "4-6", "7-10", "11-15", ">15"])
P("\nsector IC by year (near / medium):")
for h in ("near", "medium"):
    s = daily_ic(rs_, h); yrs = defaultdict(list)
    for d, v in s.items(): yrs[d[:4]].append(v)
    P(f"  {h}: " + " ".join(f"{y} {np.mean(a):+.3f}" for y, a in sorted(yrs.items())))
# ---- entry_refinement (scale-free only)
P("\n## entry_refinement (scale-free features only)\n")
for nm, edges in (("entry_refinement.support_atr", [0.5, 1, 2, 3]), ("entry_refinement.close_vs_poc_atr", [-2, -0.5, 0.5, 2]), ("entry_refinement.room_atr", [1, 2, 4, 8])):
    v = feat(nm)
    for h in X.HOR:
        S, se, co = ic_row(v, h)
        P(f"  {nm} ({h}): IC {X.f3(S['mean'],4)} (t_NW {X.f3(S['t_nw'],1)}), sel {X.f3(se['mean'],4)} / conf {X.f3(co['mean'],4)}")
    show_bins(nm, v, "medium", edges)
# ---- accumulation
P("\n## accumulation\n")
for nm in ("accumulation.obv_drift", "accumulation.higher_lows", "accumulation.volume_ratio", "accumulation.delivery_sign", "accumulation.spring_age", "accumulation.coverage"):
    v = feat(nm)
    for h in X.HOR:
        S, se, co = ic_row(v, h)
        P(f"  {nm} ({h}): IC {X.f3(S['mean'],4)} (t_NW {X.f3(S['t_nw'],1)}), sel {X.f3(se['mean'],4)} / conf {X.f3(co['mean'],4)}")
acc = layer("accumulation"); od = feat("accumulation.obv_drift")
P("\n### accumulation: layer score vs OBV drift alone, and OBV drift in 5 bins\n")
for h in X.HOR:
    a, as_, ac = ic_row(acc, h); b, bs_, bc = ic_row(od, h)
    P(f"  {h}: layer IC {X.f3(a['mean'],4)} (sel {X.f3(as_['mean'],4)} / conf {X.f3(ac['mean'],4)});  obv_drift alone {X.f3(b['mean'],4)} (t_NW {X.f3(b['t_nw'],1)}; sel {X.f3(bs_['mean'],4)} / conf {X.f3(bc['mean'],4)})")
qs = np.nanpercentile(od, [20, 40, 60, 80]); show_bins("obv_drift quintiles", od, "long", list(qs), ["Q1", "Q2", "Q3", "Q4", "Q5"]); show_bins("obv_drift quintiles", od, "medium", list(qs), ["Q1", "Q2", "Q3", "Q4", "Q5"])
# ---- price_action beta check
P("\n## price_action: is it a beta exposure? (sub-features beta and obv_agreement)\n")
for nm in ("price_action.beta", "price_action.obv_agreement"):
    v = feat(nm)
    for h in X.HOR:
        S, se, co = ic_row(v, h)
        P(f"  {nm} ({h}): IC {X.f3(S['mean'],4)} (t_NW {X.f3(S['t_nw'],1)}), sel {X.f3(se['mean'],4)} / conf {X.f3(co['mean'],4)}")
pa = layer("price_action")
for h in X.HOR:
    a, as_, ac = ic_row(pa, h); P(f"  layer score ({h}): IC {X.f3(a['mean'],4)} sel {X.f3(as_['mean'],4)} / conf {X.f3(ac['mean'],4)}")
bt = feat("price_action.beta"); P("  beta quintile excess return (medium):")
qs = np.nanpercentile(bt, [20, 40, 60, 80]); show_bins("beta", bt, "medium", list(qs), ["Q1 low", "Q2", "Q3", "Q4", "Q5 high"]); show_bins("beta", bt, "near", list(qs), ["Q1 low", "Q2", "Q3", "Q4", "Q5 high"])
# rs check: 52w proximity
v = feat("rs.pct_of_52w_high")
P("\n## rs sub-feature: percent of 52-week high\n")
for h in X.HOR:
    S, se, co = ic_row(v, h); P(f"  rs.pct_of_52w_high ({h}): IC {X.f3(S['mean'],4)} (t_NW {X.f3(S['t_nw'],1)}), sel {X.f3(se['mean'],4)} / conf {X.f3(co['mean'],4)}")

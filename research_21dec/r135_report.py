"""r135_report.py cells.pkl — table and verdict per pre-registered cell (markdown)."""
import pickle, sys
import numpy as np
Z = pickle.load(open(sys.argv[1], "rb")); R, SEC = Z["R"], Z["sector"]; RNG = np.random.default_rng(7); SPLIT = "2023-08-01"; K = ("matched", "trend", "sector")


def boot(x, mo):
    k, inv = np.unique(mo, return_inverse=True); s, n = np.bincount(inv, weights=x), np.bincount(inv).astype(float)
    ix = RNG.integers(0, len(k), (4000, len(k))); return s[ix].sum(1) / n[ix].sum(1)
def ci(x, mo):
    x = np.asarray(x, float)
    if len(x) < 10: return None
    m = boot(x, mo); return x.mean(), np.percentile(m, 2.5), np.percentile(m, 97.5)
fm = lambda c: "n<10" if c is None else f"{c[0]:+.3f} [{c[1]:+.3f}, {c[2]:+.3f}]"
mo = lambda ts: [t["day"][:7] for t in ts]
sp = lambda ts, k: (lambda u: ci([t["r"] - t[k] for t in u], mo(u)))([t for t in ts if t.get(k) is not None])
mean = lambda ts, k: (lambda u: np.mean(u) if u else float("nan"))([t["r"] - t[k] for t in ts if t.get(k) is not None])


def cell(ts):
    S = {k: sp(ts, k) for k in K}; h = {k: (mean([t for t in ts if t["day"] < SPLIT], k), mean([t for t in ts if t["day"] >= SPLIT], k)) for k in K}
    yr = {}
    for y in sorted({t["day"][:4] for t in ts}):
        u = [t for t in ts if t["day"][:4] == y]
        if len(u) >= 10: yr[y] = np.nanmean([mean(u, k) for k in K])
    pos = sum(v > 0 for v in yr.values())
    ok = {"ci": all(S[k] and S[k][1] > 0 for k in K), "halves": all(v > 0 for k in K for v in h[k]), "years": len(yr) >= 4 and pos >= 2 * len(yr) / 3}
    return S, h, yr, pos, ok


NAMES = {"a": "a pocket pivot, top-3 sector, risk-on", "b": "b breakout, tight base, RS top quarter", "c": "c spring, Stage 1, strong reclaim", "d": "d pullback, weekly, 38-50 %, RS > 80", "e": "e event, results date, gap > 6 %, 8x volume", "f_top": "f confidence, top quarter of cohort", "f_bottom": "f bottom quarter",
         "g_top": "g RS top quarter of eligible pool", "g_bottom": "g bottom quarter", "h_top": "h pocket pivot, volume ratio top quarter", "h_bottom": "h bottom quarter", "j": "j no weekly gate (seen before)", "FULL": "reference: R-134 full sequence", "11": "11 T1 at 1.5R, rest trails",
         "11b_2R": "11b 1.5R, rest to 2R", "11b_3R": "11b 1.5R, rest to 3R", "11b_5R": "11b 1.5R, rest to 5R"}
print("| cell | n | E[R] net | vs matched | vs same trend | vs same sector | halves (matched) | halves (trend) | halves (sector) | years up | win % | verdict |\n|" + "---|" * 12)
for c, nm in NAMES.items():
    ts = R[c]
    if len(ts) < 10: print(f"| {nm} | {len(ts)} |" + " |" * 9 + " unmeasurable |"); continue
    S, h, yr, pos, ok = cell(ts); H = lambda k: f"{h[k][0]:+.2f} / {h[k][1]:+.2f}"
    v = "unmeasurable" if len(ts) < 100 else "reference" if c == "FULL" else "" if c.endswith("bottom") else "PASS" if all(ok.values()) else "fail: " + ", ".join({"ci": "interval", "halves": "halves", "years": "years"}[k] for k, o in ok.items() if not o)
    print(f"| {nm} | {len(ts):,} | {fm(ci([t['r'] for t in ts], mo(ts)))} | {fm(S['matched'])} | {fm(S['trend'])} | {fm(S['sector'])} | {H('matched')} | {H('trend')} | {H('sector')} | {pos}/{len(yr)} | {100 * np.mean([t['r'] > 0 for t in ts]):.0f} | {v} |")
print("\n## Top minus bottom quarter (spread over matched stocks; months resampled together)\n\n| cell | raw E[R] difference | difference in spread vs matched | vs same trend |\n|---|---|---|---|")
def diff(a, b, k):
    f = lambda ts: ([t["r"] - (t[k] if k else 0) for t in ts if not k or t.get(k) is not None], [t["day"][:7] for t in ts if not k or t.get(k) is not None])
    (xa, ma), (xb, mb) = f(a), f(b); ms = {m: i for i, m in enumerate(sorted(set(ma) | set(mb)))}; g = lambda x, m: (np.bincount([ms[i] for i in m], x, len(ms)), np.bincount([ms[i] for i in m], minlength=len(ms)))
    (sa, na), (sb, nb) = g(xa, ma), g(xb, mb); q = RNG.integers(0, len(ms), (4000, len(ms))); d = sa[q].sum(1) / na[q].sum(1) - sb[q].sum(1) / nb[q].sum(1); return np.mean(xa) - np.mean(xb), *np.percentile(d, (2.5, 97.5))
for c in "fgh": print(f"| {c} | {fm(diff(R[c + '_top'], R[c + '_bottom'], None))} | {fm(diff(R[c + '_top'], R[c + '_bottom'], 'matched'))} | {fm(diff(R[c + '_top'], R[c + '_bottom'], 'trend'))} |")
base = {(t["symbol"], t["k0"]): t["r"] for t in R["FULL"]}
print("\n## Exit variants against the R-134 exit, the same trades (paired)\n\n| variant | trades | E[R] net | T1 hit % | win % | median R | minus the R-134 exit |\n|---|---|---|---|---|---|---|")
for c in ("FULL", "11", "11b_2R", "11b_3R", "11b_5R"):
    ts = [t for t in R[c] if (t["symbol"], t["k0"]) in base]; x = [t["r"] for t in ts]
    print(f"| {NAMES[c]} | {len(ts)} | {np.mean(x):+.3f} | {100 * np.mean([t['t1'] for t in ts]):.0f} | {100 * np.mean([v > 0 for v in x]):.0f} | {np.median(x):+.2f} | {'' if c == 'FULL' else fm(ci([t['r'] - base[(t['symbol'], t['k0'])] for t in ts], mo(ts)))} |")
# ---- i: portfolio
F = sorted(R["FULL"], key=lambda t: (t["day"], -t["rs"]))
import datetime as dt
days = sorted({t["day"] for t in F}); d0 = dt.date.fromisoformat
def book(ts):
    op, take = [], []
    for t in ts:
        op = [o for o in op if o[1] > t["day"]]
        if len(op) >= 5 or SEC.get(t["symbol"]) in [o[0] for o in op]: continue
        end = str(d0(t["day"]) + dt.timedelta(days=int(t["hold"] * 7 / 5) + 1)); op.append((SEC.get(t["symbol"]), end)); take.append({**t, "end": end})
    return take
def curve(rs):                                                                     # closed-trade equity: 1 % risk, notional per position capped at 20 % of equity (5 positions = 1x)
    eq, out = 1.0, []
    for end, r, rp in sorted(rs): eq *= 1 + min(0.01, 0.20 * rp / 100) * r; out.append(eq)
    a = np.array([1.0] + out); yrs = (d0(max(x[0] for x in rs)) - d0(days[0])).days / 365.25; return 100 * (a[-1] ** (1 / yrs) - 1), 100 * np.max(1 - a / np.maximum.accumulate(a))
b = book(F); S, h, yr, pos, ok = cell(b); cg, dd = curve([(t["end"], t["r"], t["risk_pct"]) for t in b]); sims = []
for _ in range(200):
    rs = []
    for t in b:
        if t.get("draws"): r, hold, rp = t["draws"][RNG.integers(len(t["draws"]))]; rs.append((str(d0(t["day"]) + dt.timedelta(days=int(hold * 7 / 5) + 1)), r, rp))
    sims.append(curve(rs))
s = np.array(sims)
print(f"\n## Cell i, portfolio (max 5 open, 1 per sector, 1 % risk each)\n\n{len(b)} of {len(F)} trades taken. Per trade {fm(ci([t['r'] for t in b], mo(b)))}; vs matched {fm(S['matched'])}, same trend {fm(S['trend'])}, same sector {fm(S['sector'])}; years up {pos}/{len(yr)}; verdict: {'PASS' if all(ok.values()) else 'fail: ' + ', '.join(k for k, o in ok.items() if not o)}.\n\nGrowth {cg:.1f} % a year, worst drawdown on closed trades {dd:.1f} %. 200 matched-random portfolios in the same slots: median {np.median(s[:, 0]):.1f} % a year (5th to 95th percentile {np.percentile(s[:, 0], 5):.1f} to {np.percentile(s[:, 0], 95):.1f}), median drawdown {np.median(s[:, 1]):.1f} %. The sequence ranks at the {100 * np.mean(s[:, 0] < cg):.0f}th percentile.")

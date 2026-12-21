"""r119_intraday_trendcore.py — R-119 item 8 (research only): the intraday SEQUENCE for Trend / Core entries, trigger -> refinement -> timing -> fill, on the 15-minute store, against the daily-bar fill the replays assume.
Run: python3 -I r119_intraday_trendcore.py OUT.md sessions.json[,more.json] replay.pkl...
Sample: filled unique trades (plan v2 `base`) of the replay whose ENTRY SESSION the 15-minute store holds (store coverage = the windows of `min15_wanted.csv`, not whole trades). Sessions come from the Supabase MCP (symbol, d, t, o, h, l, c).
Reconciliation as `intraday_sim`: scale = daily adj close / last 15-minute close; a session is used only when its scaled high / low sit within 1.0% of the daily bar and its open within 2.0%.
Daily rule (the replay): entry = trigger when the day's range reaches it, the day's open when it gapped through. The trigger is read back from the trade: entry equal to the open (within 0.1%) = a gap / open fill (trigger = the open), else trigger = entry.
Variants (all paired with the same trade; the exit stays the daily replay's, so the whole effect is the ENTRY PRICE in the trade's own risk units, R_new = R_old + (E_daily - E_var) / (E_daily - stop0); a skipped trade is not taken):
  fill      first bar whose high reaches the trigger, fill max(trigger, bar open): the fill-accuracy check (about zero by construction away from the gap case)
  confirm   the first 15-minute bar that CLOSES at or above the trigger, filled at the NEXT bar's open; skipped when none before 15:00 or the fill is more than 1.5% over the trigger
  timing    nothing before 09:45; from then the first bar whose high reaches the trigger (fill max(trigger, bar open)); skipped over 1.5% above the trigger
  refine    after the trigger is touched, a limit at the trigger for the next 8 bars (fills when a bar's low reaches it, at the trigger); skipped otherwise
Output: per variant, share taken, E[R] daily vs variant on the taken trades, the paired delta with a month-block bootstrap CI, E[R] of the SKIPPED trades under the daily rule (a selection effect: skipping winners costs), and the time-of-day mix of fills. Caveats are printed."""
import sys, json, collections
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import numpy as np, pandas as pd
import r117_common as C

out = []; P = out.append
sess = {}
for f in sys.argv[2].split(","):
    s = json.load(open(f))["result"]; rows = json.loads(s[s.index("["):s.rindex("]") + 1])
    for r in rows:
        sess[(r["symbol"], r["d"])] = r
px = pd.read_csv("/home/claude/csv_clean/q2_ohlcv.csv")
g = {s: d.sort_values("trade_date").reset_index(drop=True) for s, d in px.groupby("symbol")}
recs = C.load(sys.argv[3:])
seen, T = set(), []
for r in recs:
    t = r["base"]
    if not t or not t[2]:
        continue
    k = (r["symbol"], t[5], r["horizon"])
    if k in seen:
        continue
    seen.add(k)
    d = g[r["symbol"]].iloc[t[5]]
    se = sess.get((r["symbol"], d.trade_date))
    if se is None:
        continue
    T.append((r, t, d, se))
P("# R-119 item 8: intraday sequence for Trend / Core entries (research only)\n")
P(f"Sessions pulled: {len(sess)}; filled unique trades whose entry session is among them: {len(T)}. Reconciliation as intraday_sim (1.0% high/low, 2.0% open after one scale factor).\n")
CHASE, TIMING_MIN = 0.015, 9 * 60 + 45
res = collections.defaultdict(list); rej = 0; usable = 0; ngap = 0


def rec_(base, v, E=None, m=None):
    res[v].append({**base, "E": E, "min": m})


for r, t, d, se in T:
    tm = np.array(se["t"]); o, h, l, c = (np.array(se[k], float) for k in "ohlc")
    sc = d.adj_close / c[-1]
    o, h, l, c = o * sc, h * sc, l * sc, c * sc
    if abs(h.max() / d.adj_high - 1) > .010 or abs(l.min() / d.adj_low - 1) > .010 or abs(o[0] / d.adj_open - 1) > .020:
        rej += 1; continue
    E, stop0, R0 = float(t[10]), float(t[11]), float(t[0])
    risk = E - stop0
    if risk <= 0:
        continue
    usable += 1
    gap = abs(E / d.adj_open - 1) < .001
    ngap += gap
    trig = float(d.adj_open) if gap else E
    n = len(tm)
    base = {"h": r["horizon"], "month": r["day"][:7], "R0": R0, "Ed": E, "risk": risk}
    i = next((k for k in range(n) if h[k] >= trig), None)
    if i is not None:
        rec_(base, "fill", max(trig, o[i]), int(tm[i]))
    j = next((k for k in range(n - 1) if c[k] >= trig and tm[k] < 15 * 60), None)
    if j is not None and o[j + 1] <= trig * (1 + CHASE):
        rec_(base, "confirm", o[j + 1], int(tm[j + 1]))
    else:
        rec_(base, "confirm_skip")
    j = next((k for k in range(n) if tm[k] >= TIMING_MIN and h[k] >= trig), None)
    if j is not None and max(trig, o[j]) <= trig * (1 + CHASE):
        rec_(base, "timing", max(trig, o[j]), int(tm[j]))
    else:
        rec_(base, "timing_skip")
    if i is not None:
        j = next((k for k in range(i, min(n, i + 9)) if l[k] <= trig), None)
        if j is not None:
            rec_(base, "refine", trig, int(tm[j]))
        else:
            rec_(base, "refine_skip")
    else:
        rec_(base, "refine_skip")
P(f"Reconciled and usable: {usable} sessions; rejected on reconciliation: {rej}. Gap / open fills among the usable: {ngap}.\n")


def bucket(m):
    return "09:15-09:45" if m < 9 * 60 + 45 else "09:45-11:00" if m < 11 * 60 else "11:00-13:30" if m < 13 * 60 + 30 else "13:30-15:30"


def cell(v):
    return C.fmt(C.bs(v, None)) if False else None


for hz in ("near", "medium", "all"):
    P(f"\n## {hz}\n")
    P("| variant | taken / usable | E[R] daily (taken) | E[R] variant (taken) | paired delta R (mean, 95% CI, n) | E[R] of skipped (daily rule) | E[R] per usable signal: daily / variant (skip = 0) | fill time mix |\n|---|---|---|---|---|---|---|---|")
    for v in ("fill", "confirm", "timing", "refine"):
        z = [x for x in res[v] if hz == "all" or x["h"] == hz]
        sk = [x for x in res.get(v + "_skip", []) if hz == "all" or x["h"] == hz]
        if v == "fill":
            sk = []
        tot = len(z) + len(sk)
        if not z:
            P(f"| {v} | 0 / {tot} | | | | | | |"); continue
        dl = [(x["Ed"] - x["E"]) / x["risk"] for x in z]
        rn = [x["R0"] + d_ for x, d_ in zip(z, dl)]
        mix = collections.Counter(bucket(x["min"]) for x in z)
        P(f"| {v} | {len(z)} / {tot} | {np.mean([x['R0'] for x in z]):+.3f} | {np.mean(rn):+.3f} | {C.fmt(C.bs(dl, [x['month'] for x in z]))} | " + (f"{np.mean([x['R0'] for x in sk]):+.3f} (n={len(sk)})" if sk else "-") + f" | {(sum(x['R0'] for x in z) + sum(x['R0'] for x in sk)) / tot:+.3f} / {sum(rn) / tot:+.3f} | " + ", ".join(f"{k} {100 * m / len(z):.0f}%" for k, m in sorted(mix.items())) + " |")
P("""
Reading rules: a variant helps only if its paired delta CI is clear of zero AND the skipped trades' E[R] is not better than the taken ones' (otherwise the variant is just skipping winners). The exit is the daily replay's, so the numbers are the ENTRY effect only; whether an entry-day stop survives intraday is not re-simulated.
Caveats: (1) the store holds only the windows in min15_wanted.csv (about 4 sessions around earlier replay signals), so this sample is of trades that happened to fall in those windows, 2022-02 onward; (2) the trigger is read back from the trade (entry equal to the open = a gap / open fill), not from the live trigger record; (3) the universe is today's (survivors); (4) the delta is in the trade's own risk units, so a cheaper entry also shortens the real stop distance, which this ignores; (5) n is a few hundred, so a delta under about 0.03R is not resolvable.""")
open(sys.argv[1], "w").write("\n".join(out) + "\n"); print("\n".join(out))

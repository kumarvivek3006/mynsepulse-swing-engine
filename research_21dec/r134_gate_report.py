"""r134_gate_report.py gates.pkl — tables of the sequential-gate test (markdown)."""
import pickle, sys
from collections import Counter
import numpy as np
D = pickle.load(open(sys.argv[1], "rb")); T, P = D["trades"], D["passes"]; RNG = np.random.default_rng(7); SPLIT = "2023-08-01"


def ci(x, mo):
    x = np.asarray(x, float)
    if len(x) < 10: return f"n={len(x)}"
    k, inv = np.unique(mo, return_inverse=True); s, n = np.bincount(inv, weights=x), np.bincount(inv).astype(float)
    ix = RNG.integers(0, len(k), (4000, len(k))); m = s[ix].sum(1) / n[ix].sum(1)
    return f"{x.mean():+.3f} [{np.percentile(m, 2.5):+.3f}, {np.percentile(m, 97.5):+.3f}]" + (" (n<100)" if len(x) < 100 else "")


mo = lambda ts: [t["day"][:7] for t in ts]
raw = lambda ts: ci([t["r"] for t in ts], mo(ts))
def sp(ts, k): ts = [t for t in ts if t.get(k) is not None]; return ci([t["r"] - t[k] for t in ts], mo(ts))
def row(name, ts, extra=""):
    if not ts: return f"| {name} | 0 |" + " |" * 9
    a, b = [t for t in ts if t["day"] < SPLIT], [t for t in ts if t["day"] >= SPLIT]
    return f"| {name} | {len(ts):,} | {raw(ts)} | {sp(ts, 'matched')} | {sp(ts, 'trend')} | {sp(ts, 'sector')} | {sp(a, 'matched')} / {sp(a, 'trend')} | {sp(b, 'matched')} / {sp(b, 'trend')} | {100 * np.mean([t['r'] > 0 for t in ts]):.0f} | {100 * np.mean([t['t1'] for t in ts]):.0f} | {np.median([t['risk_pct'] for t in ts]):.1f} |"
H = "| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |\n|" + "---|" * 11
of = lambda p, r="extend": [t for t in T if (p, r) in t["pops"]]
d = P["days"]
print("## Pass rates\n\n| gate | stock-days passing | % of liquid stock-days |\n|---|---|---|")
for n, k in (("1 regime", "g1"), ("2 sector", "g2"), ("3 structure", "g3"), ("5 weekly", "g5"), ("4 + 6 setup on volume", "g46"), ("1 and 2", "c12"), ("1, 2 and 3", "c123"), ("1, 2, 3 and 5", "c1235"), ("all (1 to 6)", "c_all")): print(f"| {n} | {P[k]:,} | {100 * P[k] / d:.2f} |")
print(f"\nRegime parts, share of sessions: " + ", ".join(f"{k} {100 * v:.0f} %" for k, v in D["regime_days"].items()))
print("\n## Primary rule (T1 extended to at least 2R)\n\n" + H)
for p, n in (("LINEAR", "linear-score engine (live READY, sized)"), ("setup_only", "setups, gates 4 + 6 only"), ("+regime", "+ regime"), ("+sector", "+ sector"), ("+structure", "+ structure"), ("FULL", "FULL SEQUENCE (+ weekly)")): print(row(n, of(p)))
print("\n## Strict rule (structural target must pay 2R, else rejected)\n\n" + H)
for p, n in (("setup_only", "setups, gates 4 + 6 only"), ("FULL", "FULL SEQUENCE")): print(row(n, of(p, "strict")))
print("\n## Leave one gate out (primary rule)\n\n" + H)
for p in ("no_regime", "no_sector", "no_structure", "no_weekly"): print(row(p.replace("_", " "), of(p)))
print("\n## Full sequence by setup and by year\n\n" + H)
F = of("FULL")
for s, _ in Counter(t["setup"] for t in F).most_common(): print(row(s, [t for t in F if t["setup"] == s]))
for y in sorted({t["day"][:4] for t in F}): print(row(y, [t for t in F if t["day"][:4] == y]))
print("\n## Does standing aside in bad regimes help? Raw E[R], setups on pass days vs fail days\n\n| | regime pass | regime fail |\n|---|---|---|")
S = of("setup_only"); a, b = [t for t in S if t["g1"]], [t for t in S if not t["g1"]]
print(f"| setups (gates 4 + 6) | {raw(a)} n={len(a):,} | {raw(b)} n={len(b):,} |")
for k, n in (("matched", "their matched random stocks"), ("trend", "their same-trend stocks")):
    f = lambda ts: ci([t[k] for t in ts if t.get(k) is not None], [t["day"][:7] for t in ts if t.get(k) is not None])
    print(f"| {n} | {f(a)} | {f(b)} |")

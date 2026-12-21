"""r117_part5_report.py — R-117 Part 5 analysis: filled v3-plan trades vs the SAME-SETUP control (Stage 2, near the 52-week high, volume surge, not surfaced). Usage: python3 -I r117_part5_report.py OUT.md CTRL.pkl... -- COMPLETE.pkl..."""
import sys, pickle
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import numpy as np
import r117_common as C
k = sys.argv.index("--")
ctrl = {}
for f in sys.argv[2:k]:
    ctrl.update(pickle.load(open(f, "rb")))
recs = C.load(sys.argv[k + 1:])
seen, rows = set(), []
for r in recs:
    t = (r.get("var") or {}).get("v3")
    if not t or not t[2]:
        continue
    key = (r["day"], r["symbol"], r["horizon"])
    c = ctrl.get(key)
    kk = (r["symbol"], t[5], r["horizon"])
    if c is None or kk in seen:
        continue
    cs = [p[0] for _s, p in c["ctrl"] if p and p[2]]
    if not cs:
        continue
    seen.add(kk)
    rows.append({"day": r["day"], "h": r["horizon"], "R": float(t[0]), "ctrl": float(np.mean(cs)), "spread": float(t[0]) - float(np.mean(cs)), "rec": r, "lvl": c["level"]})
out = []; P = out.append
P("# R-117 Part 5: same-setup control (research only; the complete-stack BASELINE replay, NOT the definitive test)\n")
P(f"{len(rows)} filled v3-plan trades with two same-setup controls each (Stage 2, within 3% of the 52-week high, volume surge >= 1.5x in the last 5 sessions, not surfaced; matched on date, then industry / ATR / liquidity). Matching level 0 (all three) share: {100 * np.mean([x['lvl'] == 0 for x in rows]):.0f}%.\n")
def line(lab, z):
    P(f"| {lab} | {C.cell(z)} | {np.mean([x['R'] for x in z]):+.3f} | {np.mean([x['ctrl'] for x in z]):+.3f} |" if z else f"| {lab} | n=0 | | |")
P("| cut | spread vs same-setup control (mean, 95% CI, n) | trade R | control R |\n|---|---|---|---|")
line("all", rows)
for hf, lab in (("sel", "selection half"), ("conf", "confirmation half")):
    line(lab, [x for x in rows if C.half(x["day"]) == hf])
for y in sorted({x["day"][:4] for x in rows}):
    line(f"year {y}", [x for x in rows if x["day"][:4] == y])
for h in ("near", "medium"):
    line(f"{h} horizon", [x for x in rows if x["h"] == h])
P("\n## By conviction third (within day x horizon)\n")
P("| third | spread | selection half | confirmation half |\n|---|---|---|---|")
from collections import defaultdict
grp = defaultdict(list)
for x in rows:
    grp[(x["day"], x["h"])].append(x)
for g in grp.values():
    g.sort(key=lambda x: -(x["rec"].get("score") or 0))
    n = len(g)
    for i, x in enumerate(g):
        x["third"] = "top" if i < n / 3 else "middle" if i < 2 * n / 3 else "bottom"
for th in ("top", "middle", "bottom"):
    z = [x for x in rows if x.get("third") == th]
    P(f"| {th} | {C.cell(z)} | {C.cell([x for x in z if C.half(x['day']) == 'sel'])} | {C.cell([x for x in z if C.half(x['day']) == 'conf'])} |")
open(sys.argv[1], "w").write("\n".join(out) + "\n"); print("\n".join(out))

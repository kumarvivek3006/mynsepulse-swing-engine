"""test_surge_gates.py — R-134 gates: no look-ahead, and each gate can only remove trades. python3 test_surge_gates.py"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT, e2_synthmarket as SM, surge_data as SD, surge_gates as G
bad = 0
def check(n, c, d=""):
    global bad; bad += not c; print("  ok   " if c else "  FAIL ", n, "" if c else d)
full = SM.make_market(n_stocks=60, n_days=900, seed=9)
def ctx(cut=None):
    import copy
    d = copy.copy(full)
    if cut is not None:
        d.frames = {s: f[f["trade_date"] <= cut].reset_index(drop=True) for s, f in full.frames.items()}
        d.index_close = full.index_close[full.index_close.index <= cut]; d.vix = full.vix[full.vix.index <= cut]
    return SD.SurgeCtx(panels=BT.build_panels(d), data=d)
cf = ctx(); gf = G.Gates(cf); n = same = sig = 0
pf = {s: G.patterns(cf.bars(s)) for s in list(cf.panels.close.columns)[:25]}
for i in (520, 611, 702, 793, 850):
    ch = ctx(cf.panels.cal[i]); gh = G.Gates(ch); k = len(ch.panels.cal) - 1
    for s in list(pf):
        b, h = cf.bars(s), ch.bars(s); j = h.n - 1
        A = (gf.regime(i), gf.sector(s, i), gf.weekly(s, i), gf.structure(s, b, j, i), gf.structure(s, b, j, i, "spring"), G.setups_at(b, j, pf[s], {}))
        C = (gh.regime(k), gh.sector(s, k), gh.weekly(s, k), gh.structure(s, h, j, k), gh.structure(s, h, j, k, "spring"), G.setups_at(h, j, G.patterns(h), {}))
        n += 1; same += repr(A) == repr(C)
check("every gate and setup is identical with the future removed", same == n, f"{same}/{n}")
for s in pf:
    b = cf.bars(s)
    for j in range(300, b.n):
        for x in G.setups_at(b, j, pf[s], {}):
            sig += 1; assert x["stop"] < x["entry"] and b.v[j] >= 1.5 * b.vavg20[j]
check("setups fire with a stop under the entry, always on 1.5x volume", sig > 10, str(sig))
src = open("surge_report.py").read()
check("the live report does not import this module", "surge_gates" not in src)
print("all pass" if not bad else f"{bad} failed"); sys.exit(bool(bad))

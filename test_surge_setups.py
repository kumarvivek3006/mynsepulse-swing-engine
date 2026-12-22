"""test_surge_setups.py — R-142: pivots confirm only at B+N; every setup gives the same answer with the future removed. python3 test_surge_setups.py"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT, e2_features as F, e2_synthmarket as SM, surge_data as SDt, surge_pivot_detector as PV, surge_setup_detectors as SD
bad = 0
def check(n, c, d=""):
    global bad; bad += not c; print("  ok   " if c else "  FAIL ", n, "" if c else d)
x = np.array([1, 2, 3, 9, 3, 2, 1, 0, 1, 2, 3, 4], float)
p = PV.pivots(x, 3, "high")
check("a 3-3 pivot high at bar 3", list(p) == [3])
class Bx: pass
b = Bx(); b.h = x; b.l = x - 0.5
P = PV.Pivots.__new__(PV.Pivots); P.n = {"swing": 5, "internal": 3}; P.p = {("internal", "high"): p, ("swing", "high"): np.array([], int), ("internal", "low"): np.array([], int), ("swing", "low"): np.array([], int)}
check("not usable at bar 5, usable at bar 6 (B + N)", P.last("internal", "high", 5) is None and P.last("internal", "high", 6) == 3)
data = SM.make_market(n_stocks=40, n_days=900, seed=11)
ctx = SDt.SurgeCtx(panels=BT.build_panels(data), data=data)
class X: rs = staticmethod(lambda t: 85.0)
n = same = hits = 0
for s in sorted(data.frames)[:40]:
    full = ctx.bars(s); Pf = PV.Pivots(full); Wf = SD.wyckoff_events(full, Pf)
    for t in range(400, full.n - 1, 3):
        cut = F.compute_features(s, data.frames[s].iloc[:t + 1]); Pc = PV.Pivots(cut); Wc = SD.wyckoff_events(cut, Pc)
        a = [f(full, t, Pf, X) for f in SD.SETUPS.values()] + [SD.wyckoff(full, t, Pf, X, Wf)]
        c = [f(cut, t, Pc, X) for f in SD.SETUPS.values()] + [SD.wyckoff(cut, t, Pc, X, Wc)]
        n += 1; same += repr(a) == repr(c); hits += sum(v is not None for v in a)
        if t > 700: break
check("every setup is identical with the future removed", same == n and hits > 0, f"{same}/{n}, {hits} setups")
print("all pass" if not bad else f"{bad} failed"); sys.exit(bool(bad))

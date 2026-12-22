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
os.environ.pop("SURGE_GATES", None)
check("off by default; `on` does not exist", G.mode() == "off" and G.mode({"SURGE_GATES": "on"}) == "off" and G.mode({"SURGE_GATES": "shadow"}) == "shadow")
G.D.MIN_TURNOVER_CR = 0.0
full_n = pool_n = mism = 0; best = None
for i in range(500, len(cf.panels.cal), 9):
    r = G.scan(cf, i); pool_n += len(r["pool"]); full_n += r["counts"]["picks"]
    if r["setups"] and (best is None or len(r["setups"]) > len(best[1]["setups"])): best = (i, r)
    for x in r["setups"]:
        s_, j_ = x["symbol"], cf.bi(x["symbol"], i)
        ref = {y["setup"]: y for y in G.setups_at(cf.bars(s_), j_, G.patterns(cf.bars(s_)), {})}
        mism += x["setup"] not in ref or abs(ref[x["setup"]]["stop"] - x["stop"]) > 0.01
        mism += not (x["stop"] < x["entry"] < x["t1"] and (x["t1"] - x["entry"]) / (x["entry"] - x["stop"]) > 1.99)
check("the shadow scan finds the research test's setups, T1 at least 2R", best is not None and mism == 0, str(mism))
i, r = best
check("three cohorts per setup, never the setup's own symbol, at most 5", len(r["cohorts"]) == 3 * len(r["setups"]) and all(c["symbol"] not in c["controls"] and len(c["controls"]) <= 5 for c in r["cohorts"]))
check("a re-run draws the same controls", repr(G.scan(cf, i)["cohorts"]) == repr(r["cohorts"]))
check("the pool ranks run 1..n with quartile 1 on top", pool_n > 0 and all(sorted(p["rank"] for p in q["pool"]) == list(range(1, len(q["pool"]) + 1)) and all(p["quartile"] == min(4, 1 + 4 * (p["rank"] - 1) // p["n"]) for p in q["pool"]) for q in [G.scan(cf, k) for k in range(500, len(cf.panels.cal), 60)]))
class Cur:
    def __init__(s, g): s.g = g
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, *a): s.g.append(q.strip().split()[0])
    def executemany(s, q, rows): s.g.append((q.split()[2], [q % {k: "?" for k in x} for x in rows[:1]], len(rows)))
class Conn:
    def __init__(s, bad=0): s.g, s.c, s.bad = [], 0, bad
    def cursor(s):
        if s.bad: raise RuntimeError("down")
        return Cur(s.g)
    def commit(s): s.c += 1
    def rollback(s): pass
cn = Conn(); check("off: no write", G.run_shadow(cf, cn) == 0 and cn.g == [])
os.environ["SURGE_GATES"] = "shadow"; real = G.scan; G.scan = lambda c, k: real(c, i)
cn = Conn(); check("shadow: creates its tables, replaces the day, one commit", G.run_shadow(cf, cn) == len(r["setups"]) and cn.c == 1 and cn.g[:4] == ["create", "delete", "delete", "delete"])
check("a failing database never raises", G.run_shadow(cf, Conn(1)) == 0)
import surge_report as SR
G.scan = real; a = SR.compute(cf); G.run_shadow(cf, Conn()); b_ = SR.compute(cf)
import json
check("the report is byte-identical after a shadow run", json.dumps(a, sort_keys=True, default=str) == json.dumps(b_, sort_keys=True, default=str))
print("all pass" if not bad else f"{bad} failed"); sys.exit(bool(bad))

"""test_surge_acc_v2.py — R-128 accumulation / smart-money scoring fixes (SURGE_ACC_V2). python3 test_surge_acc_v2.py"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_ACC_V2", None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_layers_a as LA
import surge_acc_v2 as AV2

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("1. pure functions")
check("no spring scores neutral 50, a fresh qualifying spring 100, decaying to 50", AV2.spring_score(None) == 50.0 and AV2.spring_score(0) == 100.0 and AV2.spring_score(30) == 50.0 and 50 < AV2.spring_score(15) < 100)
check("no net delivery spikes scores 50, not 33", AV2.delivery_spike_score(0) == 50.0 and AV2.delivery_spike_score(-4) == 0.0 and AV2.delivery_spike_score(4) == 100.0)
check("live ramp scored net 0 as 33 (the defect v2 fixes)", abs(LA._ramp(0, -2.0, 4.0) - 33.33) < 0.1)
os.environ["SURGE_ACC_V2"] = "bogus"
check("an invalid switch falls back to off", AV2.mode() == "off")
os.environ.pop("SURGE_ACC_V2")
check("default is off", AV2.mode() == "off")

print("2. spring context")


class B:
    pass


def bars(n=300, fall=False, spring_at=None, vol_spring=0.8, late_recovery=False):
    rng = np.random.default_rng(3)
    base = np.full(n, 100.0)
    if fall:                                                                          # 200 bars falling from 200 to 100, then a flat base
        base[:200] = np.linspace(200.0, 100.0, 200)
    c = base * (1 + rng.normal(0, 0.002, n))
    b = B()
    b.c = c.copy()
    b.h = c * 1.004
    b.l = c * 0.996
    b.v = np.full(n, 1_000_000.0)
    if spring_at is not None:
        k = spring_at
        sup = b.l[k - 60:k].min()
        b.l[k] = sup * 0.985
        b.v[k] = 1_000_000.0 * vol_spring
        if late_recovery:
            b.c[k] = sup * 0.99                                                       # closes under support; recovers on the next bar on ordinary volume
            b.c[k + 1] = sup * 1.003
        else:
            b.c[k] = sup * 1.002
    b.sma200 = np.array([np.mean(b.c[max(0, m - 199):m + 1]) for m in range(n)])
    return b


flat = bars(spring_at=280)
check("a spring in a flat base on dried-up volume counts", AV2.spring_context(flat, 290) == 10, str(AV2.spring_context(flat, 290)))
check("live detection also sees it (same event, v2 only adds context)", LA._spring(flat, 290) == 10)
noisy = bars(spring_at=280, vol_spring=3.0, late_recovery=True)
check("an undercut on heavy volume with no demand on the recovery bar has no volume context", AV2.spring_context(noisy, 290) is None)
down = bars(fall=True, spring_at=280)
check("a bounce inside a downtrend (price below 90% of the 200-day average) is not a spring", AV2.spring_context(down, 290) is None and LA._spring(down, 290) is not None, f"{AV2.spring_context(down, 290)} {LA._spring(down, 290)}")
wide = bars(spring_at=280)
wide.h = wide.h * 1.0
wide.h[250] = wide.c[250] * 1.6                                                       # a prior range wider than 30 % of the mean: not a base
check("no base (prior 60-session range over 30 % of the mean) = no spring", AV2.spring_context(wide, 290) is None)

print("3. layers: off, shadow, on")
data = SM.make_market(n_stocks=40, n_days=760, seed=21)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
last = len(ctx.panels.cal) - 1
syms = sorted(data.frames)[:25]


def layers(mode):
    if mode is None:
        os.environ.pop("SURGE_ACC_V2", None)
    else:
        os.environ["SURGE_ACC_V2"] = mode
    out = {}
    for s in syms:
        a = LA.layer_accumulation(ctx, s, last, "near")
        m = LA.layer_smart_money(ctx, s, last, "near")
        out[s] = (a.score, json.dumps(a.detail, sort_keys=True, default=str), m.score, json.dumps(m.detail, sort_keys=True, default=str))
    os.environ.pop("SURGE_ACC_V2", None)
    return out


AV2._buf.clear()
off = layers(None)
check("off writes nothing to the shadow buffer", len(AV2._buf) == 0)
sh = layers("shadow")
buf = list(AV2._buf)
AV2._buf.clear()
check("shadow: layer scores and details byte-identical to off", sh == off)
check("shadow: records both layers for scored symbols", len(buf) > 0 and {r["layer"] for r in buf} <= {"accumulation", "smart_money"}, str(len(buf)))
on = layers("on")
sc_off = [v[0] for v in off.values() if v[0] is not None]
sc_on = [v[0] for v in on.values() if v[0] is not None]
check("on: accumulation scores exist for the same symbols", len(sc_off) == len(sc_on) and len(sc_on) > 0)
fell = [x for x in syms if off[x][0] is not None and on[x][0] < off[x][0] - 1e-6]
check("on: a score falls only where live counted a context-free spring above neutral", all(json.loads(off[x][1])["parts"]["spring"] > 50 for x in fell), str(fell))
check("on: the mean accumulation score rises (no-signal is neutral and the trending penalty is gone)", np.mean(sc_on) > np.mean(sc_off))
print(f"      accumulation mean off {np.mean(sc_off):.1f} -> on {np.mean(sc_on):.1f}")
for r in buf:
    if r["layer"] == "smart_money" and r["live_score"] is not None and r["v2_score"] is not None:
        break

class FakeCur:
    def __init__(self, log): self.log = log
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, *a): self.log.append("x")
    def executemany(self, sql, recs): self.log.append(len(recs))
class FakeConn:
    def __init__(self): self.log, self.commits = [], 0
    def cursor(self): return FakeCur(self.log)
    def commit(self): self.commits += 1
    def rollback(self): self.log.append("rb")
c = FakeConn()
for r in buf:
    AV2.buffer(r["as_of"], r["symbol"], r["layer"], r["live_score"], r["v2_score"])
check("flush writes the buffer once and clears it", AV2.flush(c) == len(buf) and c.commits == 1 and AV2.flush(c) == 0)


class Bad(FakeConn):
    def cursor(self): raise RuntimeError("down")


AV2.buffer("2026-12-23", "X", "accumulation", 10, 20)
check("a failing flush never raises", AV2.flush(Bad()) == 0)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

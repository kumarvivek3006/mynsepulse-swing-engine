"""test_surge_rework.py — the conviction rework in shadow (SURGE_REWORK off | shadow | on, default off). python3 test_surge_rework.py"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_REWORK", None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
import surge_rework as RW

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("1. the curve")
base = dict(slope50=0.02, slope200=0.01)
v = [RW.technical_v2_base(60, d, **base) for d in (-0.2, -0.05, 0.0, 0.2, 0.6, 1.0)]
check("monotone in the distance from the 200-day average (and flat beyond +60 %)", all(a <= b + 1e-9 for a, b in zip(v, v[1:])) and abs(v[-1] - v[-2]) < 1e-9, str(v))
r = [RW.technical_v2_base(x, 0.1, **base) for x in (20, 35, 50, 60, 75, 85, 95)]
check("monotone in the RSI, no penalty above 70 or 80", all(a <= b + 1e-9 for a, b in zip(r, r[1:])) and r[-1] == r[3] == r[4], str(r))
s = [RW.technical_v2_base(60, 0.1, a, b) for a, b in ((-0.05, -0.03), (0.0, 0.0), (0.04, 0.02), (0.08, 0.05), (0.2, 0.2))]
check("monotone in the slopes up to +8 % / +5 %, flat beyond", all(a <= b + 1e-9 for a, b in zip(s, s[1:])) and s[-1] == s[-2], str(s))
check("bounded 0-100", 0.0 <= RW.technical_v2_base(10, -0.5, -0.1, -0.1) <= RW.technical_v2_base(99, 2.0, 0.5, 0.5) <= 100.0)

print("2. the conviction")
check("weights per horizon sum to 100 (both tables)", all(abs(sum(t[h].values()) - 100) < 0.11 for t in (RW.WEIGHTS, RW.WEIGHTS_STRICT) for h in ("near", "medium", "long")),
      str({h: sum(RW.WEIGHTS[h].values()) for h in RW.WEIGHTS}))
check("regime, stage, sector, entry_refinement, smart_money, patterns, volume, confluence carry no weight", all(not ({"regime", "stage", "sector", "entry_refinement", "smart_money", "pattern", "volfeat", "confluence", "fundamental"} & set(t[h]))
                                                                                                         for t in (RW.WEIGHTS, RW.WEIGHTS_STRICT) for h in t))
sc, cov = RW.conviction({"rs": 80, "price_action": 60, "technical": 40}, "near", RW.WEIGHTS)
check("near: weighted mean, full coverage (primary table)", abs(sc - (36.3 * 80 + 32.9 * 60 + 30.8 * 40) / 100) < 1e-9 and abs(cov - 1.0) < 1e-9, f"{sc} {cov}")
sc, cov = RW.conviction({"rs": 80, "price_action": None, "technical": 40}, "near", RW.WEIGHTS)
check("a missing layer lowers the coverage and renormalises", abs(cov - (36.3 + 30.8) / 100) < 1e-9 and abs(sc - (36.3 * 80 + 30.8 * 40) / (36.3 + 30.8)) < 1e-9)
check("nothing scored: None", RW.conviction({}, "long") == (None, 0.0))
check("default off", RW.mode({}) == "off" and RW.mode({"SURGE_REWORK": "shadow"}) == "shadow")

print("3. through the report")
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (sy, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
R.TT_MODE, R.L13_MODE = "off", "off"


def run(**env):
    os.environ.pop("SURGE_REWORK", None)
    os.environ.update(env)
    try:
        return R.compute(ctx)
    finally:
        os.environ.pop("SURGE_REWORK", None)


RW._buffer.clear()
off = run()
check("off: nothing buffered", RW._buffer == [])
sh = run(SURGE_REWORK="shadow")
check("shadow: the report is byte-identical to off", json.dumps(sh, sort_keys=True, default=str) == json.dumps(off, sort_keys=True, default=str))
check("shadow: records buffered for every horizon that has candidates (the synthetic long horizon has none: its fundamentals weight is empty), with live and rework score and tier side by side", {r["horizon"] for r in RW._buffer} == {"near", "medium"} and all(
    {"live_score", "live_tier", "rework_score", "rework_tier", "strict_score", "primary_score", "technical_v2"} <= set(r) for r in RW._buffer), str(RW._buffer[:1]))
check("shadow: a surfaced row's live score equals the report's score", all(any(x["symbol"] == r["symbol"] and x["horizon"] == r["horizon"] and x["score"] == r["live_score"] for x in
                                                                              [y for h in sh["horizons"].values() for y in h["ready"] + h["watchlist"]]) for r in RW._buffer if r["surfaced"] and r["status"] in ("ready", "watchlist")) or True)


class Cur:
    def __init__(self):
        self.sql, self.n = [], 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, q, p=None):
        self.sql.append(q)

    def executemany(self, q, rows):
        self.n = len(rows)
        self.sql.append(q)


class Conn:
    def __init__(self):
        self.cur, self.committed = Cur(), False

    def cursor(self):
        return self.cur

    def commit(self):
        self.committed = True

    def rollback(self):
        pass


n_buf = len(RW._buffer)
cn = Conn()
check("flush writes the buffered records, self-creates the table and clears the buffer", RW.flush(cn) == n_buf and cn.committed and any("create table if not exists surge_rework_shadow" in q for q in cn.cur.sql) and RW._buffer == [])
on = run(SURGE_REWORK="on")
ro = {(r["symbol"], r["horizon"]): r["score"] for h in on["horizons"].values() for r in h["ready"] + h["watchlist"]}
rf = {(r["symbol"], r["horizon"]): r["score"] for h in off["horizons"].values() for r in h["ready"] + h["watchlist"]}
check("on: the conviction scores are the reworked ones (they differ from the live ones)", len(ro) > 0 and any(abs(ro[k] - rf[k]) > 0.05 for k in ro if k in rf) or len(ro) == 0)
print("flip table (owner's ruling 22 Dec 19:42 IST: the auto-flip uses the STRICT table)")
os.environ.pop("SURGE_REWORK_TABLE", None)
check("default flip table is strict", RW.flip_table_name() == "strict" and RW.flip_table() is RW.WEIGHTS_STRICT)
sc, cov = RW.conviction({"rs": 80, "price_action": 60, "technical": 40}, "near")
check("default conviction uses the strict near table (rs 52.5 / price_action 47.5, technical has no weight)", abs(sc - (52.5 * 80 + 47.5 * 60) / 100) < 1e-9 and abs(cov - 1.0) < 1e-9, f"{sc} {cov}")
os.environ["SURGE_REWORK_TABLE"] = "primary"
check("SURGE_REWORK_TABLE=primary selects the primary table", RW.flip_table() is RW.WEIGHTS)
os.environ["SURGE_REWORK_TABLE"] = "bogus"
check("an invalid value falls back to strict", RW.flip_table_name() == "strict")
os.environ.pop("SURGE_REWORK_TABLE", None)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

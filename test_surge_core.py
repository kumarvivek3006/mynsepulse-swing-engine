"""
Tests for the Surge funnel contract (surge_core.py), 6 Dec. Synthetic only.   python test_surge_core.py
"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_core as S

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("weights and layer order")
for h in S.HORIZONS:
    check(f"{h} weights sum to 100", abs(sum(w[h] for w in S.WEIGHTS.values()) - 100) < 1e-9, str(sum(w[h] for w in S.WEIGHTS.values())))
check("14 layers in the ordered list, gate is layer 4", len(S.LAYERS) == 14 and S.LAYERS[3] == "quality" and "quality" in S.GATES)
check("every weighted layer is a known layer", set(S.WEIGHTS) <= set(S.LAYERS))
check("spot values from the order (fundamental 5/25/35, regime 20/12/8)", S.WEIGHTS["fundamental"] == {"near": 5, "medium": 25, "long": 35} and S.WEIGHTS["regime"] == {"near": 20, "medium": 12, "long": 8})

print("as-of rule for slow data")
check("quarter becomes usable after 45 days, the March quarter after 60", S.available_from(date(2025, 6, 30)) == date(2025, 8, 14) and S.available_from(date(2025, 3, 31)) == date(2025, 5, 30))
rows = [(date(2025, 3, 31), {"rev": 1}), (date(2025, 6, 30), {"rev": 2}), (date(2025, 9, 30), {"rev": 3})]
a = S.AsOf(rows)
check("nothing before the first filing is usable", a.latest(date(2025, 5, 29)) is None)
check("the March quarter is usable on 30 May, not 29 May", a.latest(date(2025, 5, 30)) == {"rev": 1} and a.latest(date(2025, 5, 29)) is None)
check("no look-ahead: on 13 Aug the June quarter is not yet usable", a.latest(date(2025, 8, 13)) == {"rev": 1} and a.latest(date(2025, 8, 14)) == {"rev": 2})
check("last_n returns only published rows, oldest first", [r["rev"] for r in a.last_n(date(2025, 12, 31), 2)] == [2, 3] and len(a.last_n(date(2025, 6, 1), 4)) == 1)
check("unsorted input is sorted", S.AsOf(list(reversed(rows))).latest(date(2026, 1, 1)) == {"rev": 3})

print("conviction composite")
full = {n: S.LayerResult(n, score=80.0) for n in S.WEIGHTS}
s, cov, miss = S.conviction(full, "long")
check("all layers at 80 -> 80, coverage 1", abs(s - 80) < 1e-9 and cov == 1.0 and not miss)
part = {n: S.LayerResult(n, score=80.0) for n in S.WEIGHTS}
part["fundamental"] = S.LayerResult("fundamental", reason="no data", missing=["fundamentals_quarterly"])
s, cov, miss = S.conviction(part, "long")
check("a layer with no score is not filled in: renormalised, coverage falls to 65%, named as missing", abs(s - 80) < 1e-9 and abs(cov - 0.65) < 1e-9 and miss == ["fundamental"], str((s, cov, miss)))
mixed = dict(full)
mixed["fundamental"] = S.LayerResult("fundamental", score=100.0)
mixed["regime"] = S.LayerResult("regime", score=20.0)
sl, _, _ = S.conviction(mixed, "long")
sn, _, _ = S.conviction(mixed, "near")
check("horizon weights change the answer (fundamental counts 35 in long, 5 in near)", sl > sn, str((sl, sn)))
sg, _, _ = S.conviction(mixed, "long", "geometric")
check("geometric mean is no higher than additive", sg <= sl + 1e-9 and sg > 0)
check("nothing scored -> None, coverage 0", S.conviction({}, "near")[0] is None and S.conviction({}, "near")[1] == 0.0)
check("scores are clamped to 0-100", S.conviction({"fundamental": S.LayerResult("fundamental", score=250.0)}, "long")[0] == 100.0)

print("tiers")
sc = {f"S{k:02d}": float(100 - k) for k in range(20)}
t = S.assign_tiers(sc)
check("20 candidates: 2 in A, 4 in B, 4 in C, 10 not surfaced", sum(v[0] == "A" for v in t.values()) == 2 and sum(v[0] == "B" for v in t.values()) == 4
      and sum(v[0] == "C" for v in t.values()) == 4 and sum(v[0] is None for v in t.values()) == 10, str(sorted(v[0] or "-" for v in t.values())))
check("the best symbol is tier A at full size, a B is half size, a C is watchlist (0)", t["S00"] == ("A", 1.0) and t["S02"] == ("B", 0.5) and t["S06"] == ("C", 0.0))
check("empty scan", S.assign_tiers({}) == {})

print("funnel")
calls = []


def mk(name, **kw):
    def fn(ctx, sym, i, horizon):
        calls.append(name)
        return S.LayerResult(name, **kw)
    return fn


fns = {"regime": mk("regime", score=60.0), "sector": mk("sector", score=70.0), "fundamental": mk("fundamental", score=50.0),
       "quality": mk("quality", passed=False, reason="promoter pledge 62%")}
res, stop = S.run_funnel(fns, None, "AAA", 0, "long")
check("a failed gate stops the funnel and says why", stop == "quality: promoter pledge 62%" and calls == ["regime", "sector", "fundamental", "quality"], str((stop, calls)))
check("layers after the gate were not evaluated", "rs" not in res)
fns["quality"] = mk("quality", passed=True)
res, stop = S.run_funnel(fns, None, "AAA", 0, "long")
check("passing the gate runs all 14, unbuilt layers are data-gap flags not skips", stop is None and len(res) == 14 and res["rs"].missing == ["layer_not_built"] and res["rs"].score is None)

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)

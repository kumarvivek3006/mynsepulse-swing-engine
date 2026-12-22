"""test_surge_r125.py — R-125 sequence-gap fixes (regime sizing, exhaustion deferral, actionable tier). python3 test_surge_r125.py"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_REGIME_SIZING", "SURGE_EXH_DEFER", "SURGE_ACTIONABLE_TIER"):
    os.environ.pop(k, None)
import surge_r125 as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("1. switches")
check("default off for all three", all(R.mode(n) == "off" for n in ("regime_sizing", "exh_defer", "actionable_tier")) and not R.any_active())
check("shadow and on parse", R.mode("exh_defer", {"SURGE_EXH_DEFER": "shadow"}) == "shadow" and R.mode("regime_sizing", {"SURGE_REGIME_SIZING": " ON "}) == "on")
check("invalid is off", R.mode("actionable_tier", {"SURGE_ACTIONABLE_TIER": "yes"}) == "off")

print("2. regime sizing")
a, d = R.regime_apply(1.0, 0.75, False, 0.25)
check("tier A 1.0R in a neutral regime (0.75) becomes 0.75R with a decomposition", a == 0.75 and d == {"tier_size": 1.0, "regime_size_mult": 0.75, "size_after": 0.75})
a, d = R.regime_apply(0.5, 1.0, False, 0.25)
check("risk_on (1.0) leaves the size unchanged", a == 0.5)
a, d = R.regime_apply(0.25, 0.5, False, 0.25)
check("never below the floor when the tier size was at the floor", a == 0.25)
a, d = R.regime_apply(0.5, 0.4, False, 0.25)
check("0.5R x 0.4 floors at 0.25R", a == 0.25)
a, d = R.regime_apply(1.0, 0.75, True, 0.25)
check("a D1-converted pre-trigger row is untouched", a == 1.0 and d is None)
a, d = R.regime_apply(0.0, 0.75, False, 0.25)
check("size 0 stays 0", a == 0.0 and d is None)
a, d = R.regime_apply(1.0, None, False, 0.25)
check("no regime multiplier: unchanged", a == 1.0 and d is None)
a, d = R.regime_apply(1.0, 1.3, False, 0.25)
check("a multiplier above 1 never raises the size", a == 1.0)

print("3. exhaustion deferral")
row = {"symbol": "XYZ", "status": "ready", "setup_state": "fresh", "tier": "A", "score": 80.0, "size_multiple": 1.0, "exhaustion_pass": False, "exhaustion_reasons": ["RSI 82 > 75"], "trigger_price": 100.0}
out = R.defer_row(row, {"exclusion_reason": "RSI 82 > 75"})
check("kept as a WATCHING watchlist row", out["status"] == "watchlist" and out["setup_state"] == "watching" and out["exhaustion_deferred"] is True)
check("not eliminated: tier, score and levels keep their values", out["tier"] == "A" and out["score"] == 80.0 and out["trigger_price"] == 100.0)
check("size 0 and the intraday monitor opt-out", out["size_multiple"] == 0.0 and out["trigger_monitor"] is False)
check("reason and deferred-until text", out["deferred_reason"] == "RSI 82 > 75" and "re-checked every scan" in out["deferred_until"] and out["deferred_reasons"] == ["RSI 82 > 75"])
check("the input row is not mutated", row["status"] == "ready" and "exhaustion_deferred" not in row)
import surge_triggers as TRG
rep = {"horizons": {"near": {"watchlist": [out, {"symbol": "OK", "status": "watchlist", "trigger_price": 50.0, "setup_state": "watching"}]}}}
check("the intraday monitor skips a deferred row", [i["symbol"] for i in TRG.monitored(rep)] == ["OK"])

print("4. actionable tier")
rows = [{"symbol": f"S{i}", "status": "watchlist", "score": 100 - i} for i in range(10)]
rows += [{"symbol": "D", "status": "watchlist", "score": 99.5, "exhaustion_deferred": True}, {"symbol": "X", "status": "watchlist", "score": 99.6, "excluded": True}, {"symbol": "I", "status": "watchlist", "score": 99.7, "invalidated": True}]
m, n = R.actionable_tiers(rows)
check("deferred, excluded and invalidated rows are not in the pool", n == 10 and id(rows[10]) not in m and id(rows[11]) not in m and id(rows[12]) not in m)
t = [m[id(r)] for r in rows[:10]]
check("top 10 % A, next 20 % B, next 20 % C, the rest None, by score", t == ["A", "B", "B", "C", "C", None, None, None, None, None], str(t))
check("empty pool", R.actionable_tiers([]) == ({}, 0))


print("5. range sizing (SURGE_RANGE_SIZING)")
a, d = R.range_apply(1.0, 0.25, False, False, 0.25)
check("Tier A at 98-100 % of range: 1.0R -> 0.25R", a == 0.25 and d["range_size_multiplier"] == 0.25 and d["size_after_range"] == 0.25)
a, d = R.range_apply(0.5, 0.5, False, False, 0.25)
check("Tier B 0.5R x 0.5 = 0.25R (the floor)", a == 0.25)
a, d = R.range_apply(0.5, 0.25, False, False, 0.25)
check("Tier B 0.5R x 0.25 = 0.125R: held at the 0.25R floor", a == 0.25)
a, d = R.range_apply(0.341, 0.75, False, False, 0.25)
check("a size-down row (0.341R) x 0.75 = 0.256R", abs(a - 0.2558) < 1e-3, str(a))
a, d = R.range_apply(0.3, 0.5, False, False, 0.25)
check("0.3R x 0.5 = 0.15R: floored at 0.25R (size was above the floor)", a == 0.25)
a, d = R.range_apply(0.2, 0.5, False, False, 0.25)
check("size already under the floor: scaled, not lifted", abs(a - 0.1) < 1e-9)
a, d = R.range_apply(1.0, 0.25, True, False, 0.25)
check("D1-converted row untouched (its natural size has the range)", a == 1.0 and d is None)
a, d = R.range_apply(1.0, 0.25, False, True, 0.25)
check("ARMED row exempt at its full size", a == 1.0 and d is None)
a, d = R.range_apply(0.0, 0.25, False, False, 0.25)
check("size 0 stays 0", a == 0.0 and d is None)
a, d = R.range_apply(1.0, None, False, False, 0.25)
check("range unknown: unchanged", a == 1.0 and d is None)
a, d = R.range_apply(1.0, 1.0, False, False, 0.25)
check("30-70 band 1.0: unchanged", a == 1.0)
dec = R.decomposition(1.0, 0.766, 0.5, "90-98", 1.0, 0.383, {"range": True, "regime": True}, converted=True)
check("decomposition string for a converted row", dec["formula"] == "1R tier x 0.766 cap size-down x 0.5 range (90-98 band) = 0.383R on trigger", dec["formula"])
dec = R.decomposition(0.5, 0.682, 0.25, "98-100", 1.0, 0.25, {"range": True, "regime": True})
check("decomposition string for a READY row", dec["formula"] == "0.5R tier x 0.682 cap size-down x 0.25 range (98-100 band) = 0.25R", dec["formula"])
R_off = {k: R.mode(k) for k in ("range_sizing",)}
check("range_sizing mode defaults to off", R_off["range_sizing"] == "off")

print("6. range shadow store")
class FakeCur:
    def __init__(self, log): self.log = log
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, *a): self.log.append(("x", sql.strip().split()[0:3]))
    def executemany(self, sql, recs): self.log.append(("many", len(recs)))
class FakeConn:
    def __init__(self): self.log, self.commits = [], 0
    def cursor(self): return FakeCur(self.log)
    def commit(self): self.commits += 1
    def rollback(self): self.log.append("rollback")
c = FakeConn()
check("empty buffer: nothing written", R.flush_range(c) == 0 and c.log == [])
R.buffer_range({"as_of": "2026-12-23", "symbol": "AAA", "horizon": "near", "tier": "A", "converted": False, "armed": False, "range_band": "98-100", "range_mult": 0.25, "size_without_range": 1.0, "size_with_range": 0.25, "regime_mult": 1.0})
check("one buffered record is written once and the buffer clears", R.flush_range(c) == 1 and c.commits == 1 and R.flush_range(c) == 0)
class BadConn(FakeConn):
    def cursor(self): raise RuntimeError("db down")
R.buffer_range({"as_of": "2026-12-23", "symbol": "AAA", "horizon": "near"})
b = BadConn()
check("a failing write never raises into the report", R.flush_range(b) == 0)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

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

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

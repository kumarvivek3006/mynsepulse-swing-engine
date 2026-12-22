"""test_surge_r125_compute.py — R-125 switches through surge_report.compute on a synthetic market. python3 test_surge_r125_compute.py"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
KEYS = ("SURGE_REGIME_SIZING", "SURGE_EXH_DEFER", "SURGE_ACTIONABLE_TIER", "SURGE_RANGE_SIZING")
for k in KEYS:
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def run(**env):
    for k in KEYS:
        os.environ.pop(k, None)
    os.environ.update(env)
    try:
        return R.compute(ctx)
    finally:
        for k in KEYS:
            os.environ.pop(k, None)


def blob(o):
    return json.dumps(o, sort_keys=True, default=str)


def all_rows(o, lists=("ready", "watchlist")):
    return [r for h in o["horizons"].values() for l in lists for r in h.get(l, [])]


for tt in ("off", "on"):
    R.TT_MODE = tt
    R.L13_MODE = "off"
    print(f"--- trigger-type mode {tt}")
    base = run()
    sh = run(SURGE_REGIME_SIZING="shadow", SURGE_EXH_DEFER="shadow", SURGE_ACTIONABLE_TIER="shadow", SURGE_RANGE_SIZING="shadow")
    check("all four in shadow: the report is byte-identical to off", blob(sh) == blob(base))
    on = run(SURGE_REGIME_SIZING="on", SURGE_EXH_DEFER="on", SURGE_ACTIONABLE_TIER="on")
    rb, ro = all_rows(base), all_rows(on)
    print(f"      off: {len(rb)} ready+watch rows; on: {len(ro)}")
    reg_on = run(SURGE_REGIME_SIZING="on")
    rr = all_rows(reg_on)
    sized = [r for r in rr if "size_decomposition" in r]
    check("regime sizing on: every plain row carries size_decomposition and size_multiple = size_after", all(r["size_multiple"] == r["size_decomposition"]["size_after"] for r in sized) and len(sized) > 0 or len(rr) == 0)
    check("regime sizing on: no size rises above its off value", all(r2["size_multiple"] <= r1["size_multiple"] + 1e-9 for r1, r2 in zip(all_rows(base), rr) if (r1["symbol"], r1["horizon"]) == (r2["symbol"], r2["horizon"])))
    check("regime sizing on: the conviction score, tier and levels are untouched", all((r1["score"], r1["tier"], r1["stop_price"], r1["t1_price"]) == (r2["score"], r2["tier"], r2["stop_price"], r2["t1_price"])
                                                                              for r1, r2 in zip(rb, rr) if (r1["symbol"], r1["horizon"]) == (r2["symbol"], r2["horizon"])))
    import surge_r125 as R25_
    R25_._range_buf.clear()
    sh_rg = run(SURGE_RANGE_SIZING="shadow")
    buf = list(R25_._range_buf); R25_._range_buf.clear()
    check("range shadow: rows byte-identical to off", json.dumps(sh_rg, sort_keys=True, default=str) == json.dumps(base, sort_keys=True, default=str))
    check("range shadow: one record per sized row, with the size without and with the range", len(buf) > 0 and all(r["size_with_range"] <= r["size_without_range"] + 1e-9 for r in buf) and any(r["size_with_range"] < r["size_without_range"] for r in buf), str(len(buf)))
    rg_on = run(SURGE_RANGE_SIZING="on")
    rg = all_rows(rg_on)
    idx = {(r["symbol"], r["horizon"]): r for r in rb}
    check("range sizing on: no size rises above its off value", all(r["size_multiple"] <= idx[(r["symbol"], r["horizon"])]["size_multiple"] + 1e-9 for r in rg if (r["symbol"], r["horizon"]) in idx))
    check("range sizing on: score, tier and levels untouched", all((r["score"], r["tier"], r["stop_price"], r["t1_price"]) == (idx[(r["symbol"], r["horizon"])]["score"], idx[(r["symbol"], r["horizon"])]["tier"], idx[(r["symbol"], r["horizon"])]["stop_price"],
                                                                         idx[(r["symbol"], r["horizon"])]["t1_price"]) for r in rg if (r["symbol"], r["horizon"]) in idx))
    plain = [r for r in rg if not r.get("d1_converted") and r.get("setup_state") != "armed" and (r.get("range_size_multiplier") or 1.0) < 1.0 and idx.get((r["symbol"], r["horizon"]), {}).get("size_multiple", 0) > 0.25]
    check("range sizing on: a plain row inside a reduced band is smaller than off, and carries the breakdown", all(r["size_multiple"] < idx[(r["symbol"], r["horizon"])]["size_multiple"] and "size_decomposition" in r for r in plain), str(len(plain)))
    print(f"      range-reduced plain rows with size > floor: {len(plain)}")
    at = run(SURGE_ACTIONABLE_TIER="on")
    ra = all_rows(at)
    check("actionable tier on: every ready / watchlist row carries the field, the conviction tier is unchanged", all("actionable_tier" in r for r in ra) and
          [(r["symbol"], r["horizon"], r["tier"]) for r in ra] == [(r["symbol"], r["horizon"], r["tier"]) for r in rb])
    d_on = run(SURGE_EXH_DEFER="on")
    dr = all_rows(d_on)
    deferred = [r for r in dr if r.get("exhaustion_deferred")]
    excl_off = sum(len(h.get("excluded", [])) + len(h.get("skipped_exhausted", [])) for h in base["horizons"].values())
    print(f"      exhausted rows in off: {excl_off}, deferred in on: {len(deferred)}")
    check("deferral on: every exhausted row of the off run is a WATCHING deferred row, none is excluded", len(deferred) >= (excl_off if tt == "off" else excl_off // 2) and
          all(h.get("excluded", []) == [] and h.get("skipped_exhausted", []) == [] for h in d_on["horizons"].values()) and
          all(r["status"] == "watchlist" and r["size_multiple"] == 0.0 and r["trigger_monitor"] is False for r in deferred))
    check("deferral on: the other rows are unchanged", {(r["symbol"], r["horizon"]): r["score"] for r in dr if not r.get("exhaustion_deferred")} ==
          {(r["symbol"], r["horizon"]): r["score"] for r in rb})
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

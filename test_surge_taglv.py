"""test_surge_taglv.py — R-119 item 5: setup tags drive the stop and targets (SURGE_TAG_LEVELS off | shadow | on, default off). python3 test_surge_taglv.py (synthetic market, about 1 minute)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_V3_PHASE1", "SURGE_TAG_LEVELS", "SURGE_TAGLV_TAGS"):
    os.environ.pop(k, None)
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
os.environ["SURGE_V3_PHASE1"] = "on"
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
import surge_taglv as TL

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


check("default off; invalid value is off", TL.mode() == "off" and (os.environ.__setitem__("SURGE_TAG_LEVELS", "yes") or TL.mode()) == "off")
os.environ.pop("SURGE_TAG_LEVELS", None)
check("owner's buffers: A 1.5, B 0.75, C 1.0, D 0.5, E 0.5", TL.TAG_BUF == {"A": 1.5, "B": 0.75, "C": 1.0, "D": 0.5, "E": 0.5}, str(TL.TAG_BUF))
check("the taxonomy's own buffers are untouched (B 0.5, C 0.5)", TL.TX.BUF_ATR["B"] == 0.5 and TL.TX.BUF_ATR["C"] == 0.5)
check("apply with incomplete levels returns the row unchanged", TL.apply(None, None, 0, "near", {}, None, False, None) == (None, None) and TL.apply({"entry_price": 1}, None, 0, "near", {}, None, False, None) == ({"entry_price": 1}, None))

data = SM.make_market(n_stocks=60, n_days=760, seed=21)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def rows_of(out):
    return {(r["symbol"], hn, st): r for hn, hz in out["horizons"].items() for st in ("ready", "watchlist") for r in hz[st]}


def run(mode=None):
    os.environ.pop("SURGE_TAG_LEVELS", None)
    if mode:
        os.environ["SURGE_TAG_LEVELS"] = mode
    return rows_of(R.compute(ctx))


off = run()
sh = run("shadow")
check("shadow: the same rows with identical levels, scores, sizes", set(off) == set(sh) and all(off[k]["stop_price"] == sh[k]["stop_price"] and off[k]["t1_price"] == sh[k]["t1_price"] and off[k]["score"] == sh[k]["score"] and off[k]["size_multiple"] == sh[k]["size_multiple"] for k in off), f"{len(off)}/{len(sh)}")
tagged = {k: r for k, r in sh.items() if "tag_levels_shadow" in r}
check("shadow: rows with a usable tag carry tag_levels_shadow", len(tagged) > 0 and all(r["tag_levels_shadow"]["l13_stop"] == r["stop_price"] for r in tagged.values()), f"{len(tagged)} tagged of {len(sh)}")
on = run("on")
chg = {k: r for k, r in on.items() if (r.get("v3c_live") or {}).get("source") == "tag_levels"}
check("on: tagged rows take the tag's stop and targets, valid ordering stop < entry < T1 < T2", len(chg) > 0 and all(r["stop_price"] < r["entry_price"] < r["t1_price"] < r["t2_price"] for r in chg.values()), f"{len(chg)}")
check("on: a row without a tag is untouched", all(on[k]["stop_price"] == off[k]["stop_price"] for k in on if k in off and k not in chg and not (on[k].get("v3c_live"))))
check("on: the tag row's risk %, R:R and stop distance are consistent with its stop", all(abs(r["risk_pct"] - 100 * (r["entry_price"] - r["stop_price"]) / r["entry_price"]) < 0.05 and r["rr_to_t1"] > 0 for r in chg.values()))
check("on: a stop over the cap is a size-down, never a rejection (the row is still surfaced)", all(r["v3c_live"]["sizedown_factor"] <= 1.0 for r in chg.values()))
only_a = (os.environ.__setitem__("SURGE_TAGLV_TAGS", "A") or run("on"))
os.environ.pop("SURGE_TAGLV_TAGS", None)
check("SURGE_TAGLV_TAGS=A: only breakout tags apply", all((r.get("v3c_live") or {}).get("arch") == "A" for r in only_a.values() if (r.get("v3c_live") or {}).get("source") == "tag_levels"))
os.environ.pop("SURGE_TAG_LEVELS", None)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

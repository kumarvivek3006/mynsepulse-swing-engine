"""test_surge_regime_chop.py — R-119 item 7: the choppiness term of the swing regime (SURGE_REGIME_CHOP off | shadow | on, default off). python3 test_surge_regime_chop.py"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_REGIME_CHOP", None)
os.environ["SURGE_V3_PHASE1"] = "on"
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_regime_chop as RC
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


check("default off; invalid is off", RC.mode() == "off" and (os.environ.__setitem__("SURGE_REGIME_CHOP", "x") or RC.mode()) == "off")
os.environ.pop("SURGE_REGIME_CHOP", None)
n = 400
idx = pd.bdate_range("2024-01-01", periods=n)
trend = pd.Series(100.0 * 1.003 ** np.arange(n), index=idx)
rng = np.random.default_rng(1)
saw = pd.Series(100.0 + 3.0 * np.sin(np.arange(n) * 1.7) + rng.normal(0, 0.8, n), index=idx)
ft, fs = RC.chop_frame(trend), RC.chop_frame(saw)
check("a clean uptrend scores near 100 (er20 about 1, no crosses)", ft.chop.iloc[-1] > 90 and ft.er20.iloc[-1] > 0.95 and ft.crosses.iloc[-1] == 0, str(ft.iloc[-1].to_dict()))
check("a whipsaw scores low (er20 small, many crosses)", fs.chop.iloc[-1] < 30 and fs.crosses.iloc[-1] >= 4, str(fs.iloc[-1].to_dict()))
check("no look-ahead: the value at day d does not change when later data is cut off", abs(RC.chop_frame(saw.iloc[:300]).chop.iloc[-1] - fs.chop.iloc[299]) < 1e-9)
check("warm-up is NaN (not a number that drags the score)", np.isnan(ft.chop.iloc[10]))
check("with_chop: weight 15, raw 60 and chop 0 gives 52.2; unknown chop leaves raw", abs(RC.with_chop(60.0, 0.0, 15.0) - 60.0 * 100 / 115) < 1e-9 and RC.with_chop(60.0, None, 15.0) == 60.0 and RC.with_chop(60.0, float("nan"), 15.0) == 60.0)

data = SM.make_market(n_stocks=60, n_days=760, seed=21)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def run(mode=None):
    os.environ.pop("SURGE_REGIME_CHOP", None)
    if mode:
        os.environ["SURGE_REGIME_CHOP"] = mode
    return R.compute(ctx)


def rows(out):
    return {(r["symbol"], hn, st): r for hn, hz in out["horizons"].items() for st in ("ready", "watchlist") for r in hz[st]}


off, sh, on = rows(run()), rows(run("shadow")), rows(run("on"))
check("shadow: identical rows, scores, sizes and levels", set(off) == set(sh) and all(off[k]["score"] == sh[k]["score"] and off[k]["size_multiple"] == sh[k]["size_multiple"] and off[k]["stop_price"] == sh[k]["stop_price"] for k in off))
import surge_layers_a as LA
fr = RC.for_ctx(ctx)
check("the chop frame is built from the index and aligned to the calendar", fr is not None and len(fr) == len(ctx.panels.cal))
i = len(ctx.panels.cal) - 1
os.environ["SURGE_REGIME_CHOP"] = "off"
l_off = LA.layer_regime(ctx, "X", i, "near")
os.environ["SURGE_REGIME_CHOP"] = "shadow"
l_sh = LA.layer_regime(ctx, "X", i, "near")
os.environ["SURGE_REGIME_CHOP"] = "on"
l_on = LA.layer_regime(ctx, "X", i, "near")
cv = float(fr["chop"].iat[i])
check("off: no chop in the layer detail", "chop" not in l_off.detail)
check("shadow: detail carries chop and raw_with_chop, the score and size are the off values", l_sh.detail["chop"]["chop"] == round(cv, 1) and l_sh.score == l_off.score and l_sh.size_mult == l_off.size_mult)
raw = float(ctx.panels.regime["score"].iat[i])
check("on: the raw score is the chop-weighted one and the tilt follows it", abs(l_on.detail["raw"] - round(RC.with_chop(raw, cv), 1)) < 0.06 and l_on.passed, f"{l_on.detail['raw']} vs {RC.with_chop(raw, cv):.2f}")
os.environ.pop("SURGE_REGIME_CHOP", None)
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

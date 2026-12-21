"""Tests for the named confluence score (surge_confluence.py), Phase 1 item 6.   python test_surge_confluence.py     Synthetic only."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_confluence as C
from surge_core import LayerResult

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def res(reg=80, sec=70, rs=90):
    return {"regime": LayerResult("regime", score=reg), "sector": LayerResult("sector", score=sec), "rs": LayerResult("rs", score=rs)}


tax_ok = {"tags": [{"tag": "breakout", "levels": {"stop": 1}, "risk_ok": True}]}
r = C.readings(res(), {"exhaustion_pass": True}, {"parts": {"mtf": 100}}, {"parts": {"candle": 80}}, tax_ok, 2.0)
a = C.assess(r)
check("everything agrees: 8 of 8, score 1.0, no against, no unknown, and the names are listed", a["n_agree"] == 8 and a["score"] == 1.0 and a["agree"] == list(C.NAMES) and a["against"] == [] and a["unknown"] == [] and a["text"].startswith("8 of 8 agree: structure, regime"), str(a))
r = C.readings(res(reg=30, sec=50, rs=65), {"exhaustion_pass": False}, {"parts": {"mtf": 55}}, {"parts": {"candle": 0}}, {"tags": []}, 1.0)
a = C.assess(r)
check("a mixed row: regime against (30 < 40), sector neutral (50), rs agrees (65), exhaustion against, mtf neutral, candle neutral, no tagged setup neutral, volume neutral",
      r == {"regime": "against", "sector": "neutral", "rs": "agree", "structure": "neutral", "volume": "neutral", "candle": "neutral", "multiframe": "neutral", "exhaustion": "against"} and a["n_agree"] == 1 and a["n_against"] == 2 and a["score"] == 0.125, str(r))
check("the text names what agrees, what is against", "1 of 8 agree: rs" in a["text"] and "against: regime, exhaustion" in a["text"])
r = C.readings(res(), None, None, None, None, None)
a = C.assess(r)
check("missing inputs are UNKNOWN, not neutral and not agree; the score is over what is known", r["structure"] == "unknown" and r["volume"] == "unknown" and r["candle"] == "unknown" and r["multiframe"] == "unknown" and r["exhaustion"] == "unknown" and a["n_known"] == 3 and a["n_agree"] == 3 and a["score"] == 1.0 and "unknown: structure, volume, candle, multiframe, exhaustion" in a["text"], str(a))
check("a layer with no score is unknown", C.readings({"regime": LayerResult("regime", score=None)}, None)["regime"] == "unknown" and C.readings({}, None)["rs"] == "unknown" and C.readings(None, None)["sector"] == "unknown")
check("a variant over the risk cap does not count as structure agreeing", C.readings(res(), None, None, None, {"tags": [{"tag": "breakout", "levels": {"stop": 1}, "risk_ok": False}]})["structure"] == "neutral")
check("a tag without levels does not count as structure agreeing", C.readings(res(), None, None, None, {"tags": [{"tag": "breakout", "levels": None, "risk_ok": None}]})["structure"] == "neutral")
check("score thresholds are exact: 60 agrees, 59.9 is neutral, 40 is neutral, 39.9 is against", [C._score_state(x, 60, 40) for x in (60, 59.9, 40, 39.9)] == ["agree", "neutral", "neutral", "against"])
check("multi-timeframe uses its own thresholds: 70 agrees, 40 neutral, 39 against", [C._score_state(x, 70, 40) for x in (70, 40, 39)] == ["agree", "neutral", "against"])
check("volume agrees at 1.5x the 20-day average, neutral below", C.readings(res(), None, vol_ratio20=1.5)["volume"] == "agree" and C.readings(res(), None, vol_ratio20=1.49)["volume"] == "neutral")
check("an explicit exhaustion verdict overrides the row's", C.readings(res(), {"exhaustion_pass": False}, exhaustion_pass=True)["exhaustion"] == "agree")
import inspect
check("it counts and names; it does not blend: no weight in readings() or assess() (the only weight is the separate CONFLUENCE_WEIGHT wiring, default 0)", "weight" not in inspect.getsource(C.readings).lower() and "weight" not in inspect.getsource(C.assess).lower())

print("wiring: confluence_adjusted = conviction + CONFLUENCE_WEIGHT x (score - 0.5) x 2")
for k in ("CONFLUENCE_WEIGHT",):
    os.environ.pop(k, None)
check("default weight is 0.0 and adjusted equals conviction for any score", C.weight() == 0.0 and C.adjusted(62.5, 1.0) == 62.5 and C.adjusted(62.5, 0.0) == 62.5 and C.adjusted(62.5, None) == 62.5)
check("weight 10: score 1.0 adds 10, score 0.5 adds 0, score 0.0 subtracts 10", C.adjusted(60.0, 1.0, 10.0) == 70.0 and C.adjusted(60.0, 0.5, 10.0) == 60.0 and C.adjusted(60.0, 0.0, 10.0) == 50.0)
check("a score of 0.75 with weight 8 adds 4", C.adjusted(60.0, 0.75, 8.0) == 64.0)
check("the result stays inside 0-100; unknown conviction stays unknown; unknown score leaves conviction alone", C.adjusted(97.0, 1.0, 10.0) == 100.0 and C.adjusted(3.0, 0.0, 10.0) == 0.0 and C.adjusted(None, 1.0, 10.0) is None and C.adjusted(60.0, None, 10.0) == 60.0)
os.environ["CONFLUENCE_WEIGHT"] = "12.5"
check("CONFLUENCE_WEIGHT is read from the environment", C.weight() == 12.5 and C.adjusted(60.0, 1.0) == 72.5)
for bad in ("abc", "-1", "nan", "51"):
    os.environ["CONFLUENCE_WEIGHT"] = bad
    check(f"an invalid weight ({bad!r}) is 0.0 (and logged as an ERROR), never a silent weight", C.weight() == 0.0)
os.environ.pop("CONFLUENCE_WEIGHT", None)

os.environ.pop("CONFLUENCE_SHADOW_WEIGHTS", None)
check("shadow weights default off (R-119 item 6)", C.shadow_weights() == [] and C.shadow(60.0, 1.0) is None)
os.environ["CONFLUENCE_SHADOW_WEIGHTS"] = "5,10,15"
check("shadow 5/10/15: conviction 60 with a score of 1.0 gives 65 / 70 / 75; a score of 0.0 gives 55 / 50 / 45", C.shadow(60.0, 1.0) == {"5": 65.0, "10": 70.0, "15": 75.0} and C.shadow(60.0, 0.0) == {"5": 55.0, "10": 50.0, "15": 45.0})
check("shadow leaves CONFLUENCE_WEIGHT at 0.0 (the live adjusted value does not move)", C.weight() == 0.0 and C.adjusted(60.0, 1.0) == 60.0)
os.environ["CONFLUENCE_SHADOW_WEIGHTS"] = "5,abc,-3,99"
check("bad shadow entries are skipped, good ones kept", C.shadow_weights() == [5.0])
os.environ.pop("CONFLUENCE_SHADOW_WEIGHTS", None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

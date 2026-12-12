"""test_surge_confluence_wiring.py — CONFLUENCE_WEIGHT wiring through the live report (owner's order of 12 Dec 2026). No database.
  weight 0 (default): every row has confluence_adjusted == score; rows, tiers, sizes, levels identical to the report with the field removed;
  weight > 0: the field moves with the confluence score, and tier / size / levels / order are STILL the unadjusted ones (no behaviour change until Phase 2);
  confluence off: no field."""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith(("SURGE_V3", "SURGE_P0", "CONFLUENCE"))]:
    os.environ.pop(k)
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
n = len(data.index_close) - 20
data.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in data.frames.items()}
data.index_close, data.vix = data.index_close.iloc[:n], data.vix.iloc[:n]


def run(master="on", **env):
    for k in [k for k in os.environ if k.startswith(("SURGE_V3_PHASE1", "CONFLUENCE", "SURGE_V3_CONFLUENCE"))]:
        os.environ.pop(k)
    os.environ["SURGE_V3_PHASE1"] = master
    os.environ.update(env)
    try:
        return R.compute(SD.SurgeCtx(panels=BT.build_panels(data), data=data))
    finally:
        for k in list(env) + ["SURGE_V3_PHASE1"]:
            os.environ.pop(k, None)


def allrows(rep):
    return [r for h in rep["horizons"].values() for st in ("ready", "watchlist") for r in h[st]]


def strip(rep):
    rep = json.loads(json.dumps(rep, default=str))
    for h in rep["horizons"].values():
        for st, v in h.items():
            for r in (v if isinstance(v, list) else []):
                if isinstance(r, dict):
                    r.pop("confluence_weight", None)
                    r.pop("confluence_adjusted", None)
    rep.pop("runtime_sec", None)
    return json.dumps(rep, sort_keys=True)


w0 = run()
rows0 = allrows(w0)
check("the sample has rows with a confluence score", rows0 and sum(1 for r in rows0 if (r.get("v3_confluence") or {}).get("score") is not None) > 3, str(len(rows0)))
check("weight 0 (default): confluence_weight is 0.0 and confluence_adjusted equals the conviction score on every row", all(r["confluence_weight"] == 0.0 and r["confluence_adjusted"] == r["score"] for r in rows0))
w10 = run(CONFLUENCE_WEIGHT="10")
rows10 = allrows(w10)
check("weight 10: confluence_adjusted = score + 10 x (confluence - 0.5) x 2, kept within 0-100, on every row with a confluence score",
      all(r["confluence_weight"] == 10.0 and (r["confluence_adjusted"] == r["score"] if (r["v3_confluence"].get("score") is None) else abs(r["confluence_adjusted"] - min(100.0, max(0.0, r["score"] + 10 * (r["v3_confluence"]["score"] - 0.5) * 2))) <= 0.06) for r in rows10))
check("weight 10 moves at least one row off its conviction (the field is live)", any(r["confluence_adjusted"] != r["score"] for r in rows10))
check("NO BEHAVIOUR CHANGE: with weight 10 the whole report minus the two new fields is byte-identical to weight 0 (tiers, sizes, levels, order)", strip(w10) == strip(w0))
off = run(SURGE_V3_CONFLUENCE="off")
check("confluence off: no confluence_adjusted and no confluence_weight on any row", all("confluence_adjusted" not in r and "confluence_weight" not in r for r in allrows(off)))
check("master off: no confluence fields", all("confluence_adjusted" not in r for r in allrows(run("off"))))
bad = run(CONFLUENCE_WEIGHT="oops")
check("an invalid weight reports 0.0 (ERROR logged) and changes nothing", all(r["confluence_weight"] == 0.0 for r in allrows(bad)) and strip(bad) == strip(w0))
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

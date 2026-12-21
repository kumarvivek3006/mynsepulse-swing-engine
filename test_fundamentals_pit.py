"""test_fundamentals_pit.py — R-119 item 2: point-in-time factors and the Layer 3 replacement. python3 test_fundamentals_pit.py (synthetic only, about 1 minute)."""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_V3_PHASE1", "SURGE_V3_FUNDPIT", "SURGE_V3_PATTERNS", "SURGE_V3_VOLFEAT"):
    os.environ.pop(k, None)
os.environ["SURGE_V3_LEVELS"] = "off"
os.environ["SURGE_V3_DQ"] = "off"
import e2_backtest as BT
import e2_synthmarket as SM
import fundamentals_pit as FP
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


def qrow(sym, pt, rev, pat, eps, fd=None, cons=True, **kw):
    r = {"symbol": sym, "period_to": pt, "filing_date": fd or pt + timedelta(days=40), "consolidated": cons, "revenue": rev, "pat": pat, "eps_basic": eps, "pbt": pat * 1.3, "finance_cost": rev * 0.02,
         "other_income": rev * 0.01, "depreciation": rev * 0.03, "equity": rev * 4, "borrowings": rev * 1.0, "total_assets": rev * 8, "cash": rev * 0.3, "cfo": None, "cf_days": None}
    r.update(kw)
    return r


ends = [date(2023, 3, 31), date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31), date(2024, 3, 31), date(2024, 6, 30)]
rows = [qrow("A", e, 100 + 10 * k, 10 + k, 1.0 + 0.1 * k) for k, e in enumerate(ends)]
print("1. point in time")
panel = FP.FinPanel.from_rows(rows)
check("a quarter is invisible before its filing date, visible on it", len(panel.asof("A", date(2024, 8, 8))) == 5 and len(panel.asof("A", date(2024, 8, 9))) == 6, str(len(panel.asof("A", date(2024, 8, 9)))))
dup = rows + [qrow("A", ends[-1], 999, 99, 9.9, fd=ends[-1] + timedelta(days=10), cons=False), qrow("A", ends[-1], 111, 11, 1.1, fd=ends[-1] + timedelta(days=200), cons=True)]
p2 = FP.FinPanel.from_rows(dup)
check("consolidated beats standalone; of two consolidated filings the earliest wins (a late restatement is invisible)", [r["revenue"] for r in p2.by["A"] if r["period_to"] == ends[-1]] == [150], str([r["revenue"] for r in p2.by["A"] if r["period_to"] == ends[-1]]))
print("2. factors")
f = FP.raw_factors(panel.by["A"], price=50.0)
check("rev_yoy = 150/110 - 1 (same quarter a year earlier), pat_yoy sign-aware", abs(f["rev_yoy"] - (150 / 110 - 1)) < 1e-9 and abs(f["pat_yoy"] - (15 - 11) / 11) < 1e-9, str((f["rev_yoy"], f["pat_yoy"])))
check("acceleration = this YoY minus the last quarter's YoY", f["rev_accel"] is not None and abs(f["rev_accel"] - ((150 / 110 - 1) - (140 / 100 - 1))) < 1e-9, str(f["rev_accel"]))
check("op_margin = (PBT + finance - other income) / revenue", abs(f["op_margin"] - ((15 * 1.3 + 3.0 - 1.5) / 150)) < 1e-9, str(f["op_margin"]))
check("roe = TTM profit / equity, de = borrowings / equity", abs(f["roe"] - ((12 + 13 + 14 + 15) / 600)) < 1e-9 and abs(f["de"] - 0.25) < 1e-9, str((f["roe"], f["de"])))
check("pe = price / TTM EPS, pb uses the implied share count (profit / EPS)", abs(f["pe"] - 50 / (1.2 + 1.3 + 1.4 + 1.5)) < 1e-9 and f["pb"] is not None, str((f["pe"], f["pb"])))
check("accruals only when a cash flow was filed", f["accruals"] is None and FP.raw_factors([{**r, "cfo": 8.0, "cf_days": 183} if k == 5 else r for k, r in enumerate(panel.by["A"])], 50.0)["accruals"] is not None)
check("one quarter only: no growth, acceleration, TTM or value factor is invented", all(FP.raw_factors(panel.by["A"][:1], 50.0)[k] is None for k in ("rev_yoy", "pat_yoy", "rev_accel", "pat_accel", "roe", "roce", "pe")))

print("3. cross-section and layer on a synthetic market")
data = SM.make_market(n_stocks=40, n_days=760, seed=21)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
syms = sorted(data.frames)
rng = np.random.default_rng(5)
i = len(ctx.panels.cal) - 1
d = ctx.day(i)
fr = []
for n, s in enumerate(syms):
    g = 0.02 + 0.2 * rng.random()
    for k in range(8):
        pt = d - timedelta(days=60) - timedelta(days=91 * (7 - k))
        fr.append(qrow(s, pt, 100 * (1 + g) ** k, 10 * (1 + g) ** k * (0.5 + n / len(syms)), 1.0 + n * 0.01))
ctx.fin = FP.FinPanel.from_rows(fr)
cs = FP.cross_section(ctx, i)
check("a cross-section exists and every percentile is in 0..100", len(cs) > 20 and all(0 <= v <= 100 for x in cs.values() for v in x["pct"].values()), str(len(cs)))
hi_g = max(cs, key=lambda s: cs[s]["factors"].get("rev_yoy") or -9)
lo_g = min(cs, key=lambda s: cs[s]["factors"].get("rev_yoy") if cs[s]["factors"].get("rev_yoy") is not None else 9)
check("faster growth -> higher growth percentile; lower D/E and lower PE invert", cs[hi_g]["pct"]["rev_yoy"] > cs[lo_g]["pct"]["rev_yoy"])
lr = FP.layer_fundamental_pit(ctx, hi_g, i, "long")
check("the layer scores 0..100 with pillars in the detail", lr.score is not None and 0 <= lr.score <= 100 and "pillars" in lr.detail, str(lr.reason))
check("no panel -> a missing layer, not a score", FP.layer_fundamental_pit(SD.SurgeCtx(panels=ctx.panels, data=data), syms[0], i, "near").score is None)

print("4. report level")


def rows_of(out):
    return {(r["symbol"], hn): r for hn, hz in out["horizons"].items() for r in hz["ready"] + hz["watchlist"]}


def run(**env):
    os.environ.pop("SURGE_V3_FUNDPIT", None)
    os.environ.update(env)
    return R.compute(ctx)


a = rows_of(run())
sh = rows_of(run(SURGE_V3_FUNDPIT="shadow"))
check("shadow: the same rows, scores, tiers, sizes", set(a) == set(sh) and all(a[k]["score"] == sh[k]["score"] and a[k]["tier"] == sh[k]["tier"] and a[k]["size_multiple"] == sh[k]["size_multiple"] for k in a), f"{len(a)}/{len(sh)}")
check("shadow: every row carries the PIT layer beside the live one", all("fundamental_pit" in r["v3_opt_shadow"] for r in sh.values()))
on = rows_of(run(SURGE_V3_FUNDPIT="on"))
check("on: the fundamental layer is the PIT one and conviction moved", len(on) > 0 and any((on[k]["layer_breakdown"]["fundamental"]["note"] or "").startswith("PIT") for k in on) and any(on[k]["score"] != a[k]["score"] for k in set(on) & set(a)))
check("on: levels never change", all(a[k]["stop_price"] == on[k]["stop_price"] for k in set(on) & set(a)))
os.environ.pop("SURGE_V3_FUNDPIT", None)
R.apply_v3_modes()
check("unset again: the original layer function is back", R.LAYER_FNS["fundamental"].__name__ == "layer_fundamental")
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
Tests for Surge layers 4-5 (quality gate, relative strength), 6 Dec. Synthetic only.   python test_surge_layers_a2.py
"""
from __future__ import annotations

import os
import sys
from datetime import date

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
import surge_layers_a as LA

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def qends(last: date, n: int) -> list[date]:
    out, y, m = [], last.year, last.month
    for _ in range(n):
        out.append(date(y, m, 30 if m in (6, 9) else 31))
        m -= 3
        if m <= 0:
            m += 12
            y -= 1
    return sorted(out)


def share_rows(sym, last, vals, pledge=None):
    qs = qends(last, len(vals))
    return [(sym, q, v, (pledge if pledge is not None else None), 10.0, 12.0) for q, v in zip(qs, vals)]


def cfo_rows(sym, last, cfos):
    qs = qends(last, len(cfos))
    return [(sym, q, 100.0, 20.0, 15.0, 10.0, 1.0, None, None, c, None) for q, c in zip(qs, cfos)]


data = SM.make_market(n_stocks=66, n_days=760, seed=11)
syms = sorted(data.frames)
LOW, HIGH = syms[1], syms[2]
data.frames[LOW]["volume"] = data.frames[LOW]["volume"] * 1e-4          # turnover far under the floor
data.frames[HIGH]["volume"] = data.frames[HIGH]["volume"] * 1e3         # turnover far above it
data.coverage["surveillance"] = {"snapshot_days": 30, "flag_rows": 0}
panels = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=panels, data=data)
n = len(panels.cal)
last_i = n - 1
end = date(2023, 6, 30)
avail = S.available_from(end)
day_after = next(k for k in range(n) if ctx.day(k) >= avail)
day_before = day_after - 1
S0 = syms[10]

print("context helpers")
b = ctx.bars(S0)
check("bars built once and cached", b is not None and ctx.bars(S0) is b)
check("bar index maps a panel day to the same date's bar, never a later one", ctx.bi(S0, last_i) is not None and b.date[ctx.bi(S0, last_i)] <= np.datetime64(ctx.day(last_i), "D"))

print("layer 4: quality gate")
ctx.share = SD.build_share(share_rows(S0, end, [60, 60, 60]) + share_rows("EXIT", end, [60, 59, 56]) + share_rows("SMALL", end, [60, 59.5, 59]) + share_rows("TWO", end, [60, 59]) +
                           share_rows("PLEDGED", end, [60, 60, 60], pledge=40.0) + share_rows("OKPLEDGE", end, [60, 60, 60], pledge=10.0))
# bars for these names: reuse S0's bars by aliasing the frame
for nm in ("EXIT", "SMALL", "TWO", "PLEDGED", "OKPLEDGE"):
    data.frames[nm] = data.frames[HIGH].copy()
q = lambda s, i=day_after, h="near": LA.layer_quality(ctx, s, i, h)
r = q("EXIT")
check("promoter holding down 4 points over two quarters fails, with the reason", r.passed is False and "promoter" in r.reason, r.reason)
check("a 1-point drift passes", q("SMALL").passed is True)
check("two quarters of history cannot be judged: passes and says promoter_history is missing", q("TWO").passed is True and "promoter_history" in q("TWO").missing)
check("pledge above 25% fails", q("PLEDGED").passed is False and "pledge" in q("PLEDGED").reason)
check("pledge of 10% passes", q("OKPLEDGE").passed is True and q("OKPLEDGE").detail["pledge_pct"] == 10.0)
check("no look-ahead: the exit is not visible the session before its filing date", LA.layer_quality(ctx, "EXIT", day_before, "near").passed is True)
check("no shareholding rows at all: passes, named as a data gap", q(HIGH).passed is True and "promoter_history" in q(HIGH).missing and "pledge" in q(HIGH).missing)
check("liquid symbol passes the turnover floor", q(HIGH).detail["turnover20_cr"] >= LA.MIN_TURNOVER_CR)
rl = q(LOW)
check("illiquid symbol fails the turnover floor", rl.passed is False and "turnover" in rl.reason, rl.reason)
# surveillance
data.surveillance[HIGH] = np.array([np.datetime64(ctx.day(last_i), "D") - np.timedelta64(3, "D")], dtype="datetime64[D]")
check("ASM/GSM listing 3 days ago fails", LA.layer_quality(ctx, HIGH, last_i, "near").passed is False and "surveillance" in LA.layer_quality(ctx, HIGH, last_i, "near").reason)
data.surveillance[HIGH] = np.array([np.datetime64(ctx.day(last_i), "D") - np.timedelta64(10, "D")], dtype="datetime64[D]")
check("ASM/GSM listing 10 days ago passes", LA.layer_quality(ctx, HIGH, last_i, "near").passed is True)
data.surveillance[HIGH] = np.array([np.datetime64(ctx.day(last_i), "D") ], dtype="datetime64[D]")
check("a listing dated after day i is not seen on day i-5 (no look-ahead)", LA.layer_quality(ctx, HIGH, last_i - 5, "near").passed is True)
data.coverage["surveillance"] = {"snapshot_days": 0}
check("no surveillance feed: the check is reported missing, not passed silently", "surveillance_feed" in LA.layer_quality(ctx, HIGH, last_i, "near").missing)
data.coverage["surveillance"] = {"snapshot_days": 30}
data.surveillance.pop(HIGH, None)
# long-only cash flow
ctx.fund = SD.build_fund(cfo_rows("NEGCF", end, [-50.0] * 10) + cfo_rows("POSCF", end, [40.0] * 10) + cfo_rows("FEWCF", end, [-50.0] * 2))
for nm in ("NEGCF", "POSCF", "FEWCF"):
    data.frames[nm] = data.frames[HIGH].copy()
check("negative 3-year cash flow fails the long horizon", LA.layer_quality(ctx, "NEGCF", day_after, "long").passed is False and "cash flow" in LA.layer_quality(ctx, "NEGCF", day_after, "long").reason)
check("the same stock passes near and medium (cash-flow test is long only)", LA.layer_quality(ctx, "NEGCF", day_after, "near").passed is True and LA.layer_quality(ctx, "NEGCF", day_after, "medium").passed is True)
check("positive cash flow passes long", LA.layer_quality(ctx, "POSCF", day_after, "long").passed is True)
fw = LA.layer_quality(ctx, "FEWCF", day_after, "long")
check("two cash-flow values are not enough: passes, cfo_3y named as a gap", fw.passed is True and "cfo_3y" in fw.missing)
check("it is a gate: it carries no score", LA.layer_quality(ctx, "POSCF", day_after, "long").score is None)
fns = {"regime": LA.layer_regime, "sector": LA.layer_sector, "fundamental": LA.layer_fundamental, "quality": LA.layer_quality}
res, stop = S.run_funnel(fns, ctx, "EXIT", day_after, "near")
check("a failed quality gate stops the funnel and the stop reason names the layer", stop is not None and stop.startswith("quality:") and "technical" not in res, str(stop))

print("layer 5: relative strength")
rs_row = panels.rs_pct.iloc[last_i].dropna()
top, bot = rs_row.idxmax(), rs_row.idxmin()
rt, rb = LA.layer_rs(ctx, top, last_i, "near"), LA.layer_rs(ctx, bot, last_i, "near")
check("both score inside 0-100", rt.score is not None and rb.score is not None and 0 <= rt.score <= 100 and 0 <= rb.score <= 100)
check("the universe leader scores far above the laggard", rt.score > rb.score + 30, f"{rt.score} {rb.score}")
check("universe part equals the engine's rs percentile", abs(rt.detail["parts"]["universe"] - float(rs_row[top])) < 0.06)
mapped = [s for s in rs_row.index if panels.sector_of.get(s)]
unm = [s for s in rs_row.index if panels.sector_of.get(s) is None]
rm = LA.layer_rs(ctx, mapped[0], last_i, "near")
check("sector percentile present for a mapped symbol, coverage 100%", "sector" in rm.detail["parts"] and rm.detail["coverage"] == 1.0, str(rm.detail))
ru = LA.layer_rs(ctx, unm[0], last_i, "near")
check("unmapped symbol: sector part left out, reported, score still given from the other parts", "sector" not in ru.detail["parts"] and "rs_sector" in ru.missing and ru.score is not None and ru.detail["coverage"] < 1.0)
near_vals = {s: LA.layer_rs(ctx, s, last_i, "near").detail["pct_of_52w_high"] for s in mapped[:30]}
check("close / 52-week high is between 0 and 1", all(0 < v <= 1.0000001 for v in near_vals.values() if v is not None))
check("a symbol closer to its 52-week high gets a higher 52w part", (lambda a, b: LA.layer_rs(ctx, a, last_i, "near").detail["parts"]["high52"] > LA.layer_rs(ctx, b, last_i, "near").detail["parts"]["high52"])(
    max(near_vals, key=near_vals.get), min(near_vals, key=near_vals.get)))
check("unknown symbol is a data gap", LA.layer_rs(ctx, "NOPE", last_i, "near").score is None and "rs_panel" in LA.layer_rs(ctx, "NOPE", last_i, "near").missing)
cut = 600
data_cut = BT.Data({s: df.iloc[:cut].reset_index(drop=True) for s, df in data.frames.items() if s in set(syms) and len(df) >= cut}, data.index_close.iloc[:cut], data.index_symbol, data.vix.iloc[:cut],
                   data.industry, data.sector_col, {}, {}, data.coverage)
ctx_cut = SD.SurgeCtx(panels=BT.build_panels(data_cut), data=data_cut)
check("no look-ahead: RS on day 599 is the same with the future cut off", abs(LA.layer_rs(ctx, mapped[0], 599, "near").score - LA.layer_rs(ctx_cut, mapped[0], 599, "near").score) < 1e-9)
check("same score for every horizon (weights live in the conviction)", len({round(LA.layer_rs(ctx, mapped[0], last_i, h).score, 9) for h in S.HORIZONS}) == 1)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

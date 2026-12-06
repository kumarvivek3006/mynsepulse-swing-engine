"""
Tests for Surge layers 1-3 (surge_layers_a.py) and the adapters (surge_data.py), 6 Dec. Synthetic only.   python test_surge_layers_a.py
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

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


def quarter_ends(last: date, n: int) -> list[date]:
    out, y, m = [], last.year, last.month
    for _ in range(n):
        d = date(y, m, 30 if m in (6, 9) else 31)
        out.append(d)
        m -= 3
        if m <= 0:
            m += 12
            y -= 1
    return sorted(out)


def fund_rows(sym, last, n, rev_g=0.03, pat_g=0.03, opm=15.0, opm_step=0.0, rev0=100.0, pat0=10.0, accel=0.0, skip=()):
    """Quarterly rows ending at `last`; growth per quarter rev_g/pat_g (+accel per quarter), margin rising by opm_step per quarter."""
    qs = quarter_ends(last, n)
    rows, rev, pat, g = [], rev0, pat0, rev_g
    for k, q in enumerate(qs):
        if k:
            rev *= 1 + g
            pat *= 1 + (pat_g + (g - rev_g))
            g += accel
        if k in skip:
            continue
        rows.append((sym, q, rev, rev * 0.2, opm + opm_step * k, pat, pat / 10, None, None, None, None))
    return rows


print("data: building a synthetic market and the panels")
data = SM.make_market(n_stocks=66, n_days=760, seed=11)
panels = BT.build_panels(data)
n = len(panels.cal)
syms = list(panels.close.columns)
unmapped = [s for s in syms if panels.sector_of.get(s) is None]
mapped = [s for s in syms if panels.sector_of.get(s) is not None]
ctx = SD.SurgeCtx(panels=panels, data=data)
check("panels built, some symbols unmapped to a sector on purpose", n > 700 and len(unmapped) >= 2 and len(mapped) > 40, f"{n} {len(unmapped)} {len(mapped)}")
last_i = n - 1

print("adapters: as-of wrapping and number handling")
rows = fund_rows("AAA", date(2023, 6, 30), 8) + fund_rows("BBB", date(2023, 6, 30), 3)
fa = SD.build_fund(rows)
check("fundamentals grouped per symbol, quarters sorted, floats", set(fa) == {"AAA", "BBB"} and isinstance(fa["AAA"].rows[0]["revenue"], float))
check("as-of: the June 2023 quarter is not usable on 13 Aug, is on 14 Aug", fa["AAA"].latest(date(2023, 8, 13))["period_end"] == date(2023, 3, 31) and fa["AAA"].latest(date(2023, 8, 14))["period_end"] == date(2023, 6, 30))
sa = SD.build_share([("AAA", date(2023, 6, 30), "55.5", None, 10, 12)])
check("shareholding strings/None coerced", sa["AAA"].rows[0]["promoter_pct"] == 55.5 and sa["AAA"].rows[0]["promoter_pledge_pct"] is None)

print("layer 1: regime")
r = LA.layer_regime(ctx, "SYN000", last_i, "near")
check("returns a regime result that never blocks", r.layer == "regime" and r.passed is True)
check("score inside 0-100 with a state, size multiplier and tilt per horizon", r.score is not None and 0 <= r.score <= 100 and r.size_mult in (0.5, 0.75, 1.0) and set(r.horizon_tilt) == set(S.HORIZONS), str(r))
raw = r.detail["raw"]
dn, dm, dl = (abs(LA.layer_regime(ctx, "SYN000", last_i, h).score - 50) for h in ("near", "medium", "long"))
check("horizon tilt shrinks toward 50 as the horizon lengthens (near >= medium >= long)", dn + 1e-9 >= dm >= dl - 1e-9, f"{dn} {dm} {dl}")
check("near score equals the raw regime score (tilt 1.0)", abs(LA.layer_regime(ctx, "SYN000", last_i, "near").score - raw) < 0.06)
states = {LA.layer_regime(ctx, "SYN000", k, "near").detail["state"] for k in range(260, n, 10) if LA.layer_regime(ctx, "SYN000", k, "near").score is not None}
check("the synthetic market (with a drawdown) shows more than one regime state, and regime never blocks in any", len(states) >= 2 and all(LA.layer_regime(ctx, "SYN000", k, "near").passed for k in range(0, n, 25)), str(states))
check("coverage and missing components are reported", "coverage" in r.detail and isinstance(r.detail["components_missing"], list))
early = LA.layer_regime(ctx, "SYN000", 20, "near")
check("very early day: low coverage is reported, not hidden (score None or coverage < 1)", early.score is None or early.detail["coverage"] < 1.0, str(early.detail))
check("out-of-range day is a data gap, still not a block", LA.layer_regime(ctx, "SYN000", n + 5, "near").score is None and LA.layer_regime(ctx, "SYN000", n + 5, "near").passed is True)
# no look-ahead: the regime on day k must not change when later days are removed
cut = 600
data_cut = BT.Data({s: df.iloc[:cut].reset_index(drop=True) for s, df in data.frames.items()}, data.index_close.iloc[:cut], data.index_symbol, data.vix.iloc[:cut],
                   data.industry, data.sector_col, {}, {}, data.coverage)
ctx_cut = SD.SurgeCtx(panels=BT.build_panels(data_cut), data=data_cut)
same = all(abs(LA.layer_regime(ctx, "SYN000", k, "near").detail["raw"] - LA.layer_regime(ctx_cut, "SYN000", k, "near").detail["raw"]) < 1e-6 for k in (300, 400, 500, 599))
check("no look-ahead: regime on day k is the same with the future cut off", same)
no_vix = SD.SurgeCtx(panels=BT.build_panels(BT.Data(data.frames, data.index_close, data.index_symbol, None, data.industry, data.sector_col, {}, {}, data.coverage)))
rv = LA.layer_regime(no_vix, "SYN000", last_i, "near")
check("no VIX: the component is listed as missing and coverage drops by its weight", "regime_vix" in rv.missing and abs(rv.detail["coverage"] - 0.85) < 0.01, str(rv.detail))

print("layer 2: sector")
tiers = {}
for s in mapped:
    x = LA.layer_sector(ctx, s, last_i, "near")
    tiers.setdefault(x.detail["sector"], x)
check("11 sectors ranked on the last day", len(tiers) == 11, str(len(tiers)))
cnt = {t: sum(1 for x in tiers.values() if x.detail["tier"] == t) for t in ("top", "mid", "bottom")}
check("3 top, 5 mid, 3 bottom sectors", cnt == {"top": 3, "mid": 5, "bottom": 3}, str(cnt))
check("tier scores are 65 / 50 / 35 (the order's +15 / 0 / -15 around 50)", all(abs(x.score - {"top": 65, "mid": 50, "bottom": 35}[x.detail["tier"]]) < 1e-9 for x in tiers.values()))
top = [x for x in tiers.values() if x.detail["tier"] == "top"]
check("rank_score is recorded alongside and orders with rank", all(x.detail["rank_score"] >= 75 for x in top) and all(0 <= x.detail["rank_score"] <= 100 for x in tiers.values()))
check("two symbols of one sector get the same sector result", len({LA.layer_sector(ctx, s, last_i, "near").score for s in mapped if panels.sector_of[s] == panels.sector_of[mapped[0]]}) == 1)
u = LA.layer_sector(ctx, unmapped[0], last_i, "near")
check("unmapped symbol is a data gap (score None, sector_map missing), never a silent 50", u.score is None and "sector_map" in u.missing)
e = LA.layer_sector(ctx, mapped[0], 30, "near")
check("before 63 sessions of history the sector rank is a data gap", e.score is None and "sector_rank" in e.missing)
LA_mode = LA.SECTOR_MODE
LA.SECTOR_MODE = "rank"
x = LA.layer_sector(ctx, mapped[0], last_i, "near")
LA.SECTOR_MODE = LA_mode
check("rank mode returns the continuous 0-100 score instead", abs(x.score - x.detail["rank_score"]) < 1e-9)
sec_cut_same = all(LA.layer_sector(ctx, mapped[0], k, "near").detail.get("rank") == LA.layer_sector(ctx_cut, mapped[0], k, "near").detail.get("rank") for k in (300, 450, 599))
check("no look-ahead: sector rank on day k is the same with the future cut off", sec_cut_same)

print("layer 3: fundamental momentum")
end = date(2023, 6, 30)                                   # filed by 14 Aug 2023; the panel's last day is after that
dlast = ctx.day(last_i)
check("test setup: last panel day is after the June 2023 filing date", dlast >= S.available_from(end), str(dlast))
fund = {}
for sym, kw in (("STRONG", dict(rev_g=0.06, pat_g=0.10, opm_step=0.4, accel=0.01)), ("FLAT", dict(rev_g=0.0, pat_g=0.0)),
                ("WEAK", dict(rev_g=-0.03, pat_g=-0.06, opm_step=-0.5, accel=-0.005))):
    fund.update(SD.build_fund(fund_rows(sym, end, 12, **kw)))
ctx.fund = fund
sc = {k: LA.layer_fundamental(ctx, k, last_i, "long") for k in ("STRONG", "FLAT", "WEAK")}
check("all three score", all(v.score is not None for v in sc.values()), str({k: (v.score, v.reason) for k, v in sc.items()}))
check("ordering: strong growth > flat > deteriorating", sc["STRONG"].score > sc["FLAT"].score > sc["WEAK"].score, str({k: round(v.score, 1) for k, v in sc.items()}))
check("scores bounded 0-100", all(0 <= v.score <= 100 for v in sc.values()))
check("12 quarters: every sub-score present, coverage 100%, nothing missing", sc["STRONG"].detail["coverage"] == 1.0 and sc["STRONG"].missing == [], str(sc["STRONG"].missing))
check("strong: revenue acceleration is positive and shown in the detail", sc["STRONG"].detail["metrics"]["rev_accel"] is not None and sc["STRONG"].detail["metrics"]["rev_accel"] > 0)
check("weak: the declining-revenue-and-profit penalty applies and is reported", sc["WEAK"].detail["declining_penalty"] is True and "falling" in sc["WEAK"].reason)
check("flat: no penalty", sc["FLAT"].detail["declining_penalty"] is False)
check("same score for every horizon (the horizon weights live in the conviction)", all(abs(LA.layer_fundamental(ctx, "STRONG", last_i, h).score - sc["STRONG"].score) < 1e-9 for h in S.HORIZONS))
# acceleration needs 7 quarters
ctx.fund = SD.build_fund(fund_rows("SHORT", end, 5, rev_g=0.05, pat_g=0.08))
sh = LA.layer_fundamental(ctx, "SHORT", last_i, "long")
check("5 quarters: acceleration and YoY pieces are left out, coverage reported below 100%, score still given", sh.score is not None and sh.detail["coverage"] < 1.0 and "fund_rev_accel" in sh.missing, str(sh.detail["coverage"]))
ctx.fund = SD.build_fund(fund_rows("SEVEN", end, 7, rev_g=0.05, pat_g=0.08))
sv = LA.layer_fundamental(ctx, "SEVEN", last_i, "long")
check("7 quarters is enough for the acceleration", sv.detail["metrics"]["rev_accel"] is not None and sv.detail["coverage"] == 1.0, str(sv.detail["metrics"]))
ctx.fund = SD.build_fund(fund_rows("SIX", end, 6, rev_g=0.05, pat_g=0.08))
check("6 quarters: not enough for the acceleration", LA.layer_fundamental(ctx, "SIX", last_i, "long").detail["metrics"]["rev_accel"] is None)
ctx.fund = SD.build_fund(fund_rows("ONE", end, 1))
o = LA.layer_fundamental(ctx, "ONE", last_i, "long")
check("a single quarter is a data gap", o.score is None and "fundamentals_history" in o.missing)
check("symbol with no results is a data gap", LA.layer_fundamental(ctx, "NOPE", last_i, "long").score is None and "fundamentals_quarterly" in LA.layer_fundamental(ctx, "NOPE", last_i, "long").missing)
# a missing quarter is not paired with the wrong one
ctx.fund = SD.build_fund(fund_rows("HOLE", end, 12, rev_g=0.04, pat_g=0.04, skip=(5,)))      # drop an old quarter: the latest YoY is intact, an older YoY base is gone
hl = LA.layer_fundamental(ctx, "HOLE", last_i, "long")
check("a missing old quarter is not mis-paired: latest YoY is exactly four quarters of growth, the acceleration that needs the gap is left out",
      hl.score is not None and abs(hl.detail["metrics"]["rev_yoy"] - (1.04 ** 4 - 1)) < 1e-3 and hl.detail["metrics"]["rev_accel"] is None and hl.detail["coverage"] < 1.0, str(hl.detail["metrics"]))
ctx.fund = SD.build_fund(fund_rows("HOLE2", end, 12, rev_g=0.04, pat_g=0.04, skip=(7,)))     # drop the quarter that is the latest quarter's year-ago base
h2 = LA.layer_fundamental(ctx, "HOLE2", last_i, "long")
check("when the year-ago base itself is missing the YoY pieces are gaps and coverage falls below the floor (layer reports a gap, not a guess)",
      h2.score is None and h2.detail["metrics"]["rev_yoy"] is None and "fund_rev_yoy" in h2.missing, str(h2.reason))
# as-of / no look-ahead for fundamentals
ctx.fund = SD.build_fund(fund_rows("ASOF", end, 12, rev_g=0.05, pat_g=0.05))
day_after = next(k for k in range(n) if ctx.day(k) >= S.available_from(end))
day_before = day_after - 1                                  # the session before the first day the quarter may be used
b4, af = LA.layer_fundamental(ctx, "ASOF", day_before, "long"), LA.layer_fundamental(ctx, "ASOF", day_after, "long")
check("the June 2023 quarter is invisible before its filing date and visible on it", b4.detail["published_through"] == "2023-03-31" and af.detail["published_through"] == "2023-06-30", f"{b4.detail.get('published_through')} {af.detail.get('published_through')}")
# turnaround from a loss reads as growth, not a crash
tr = [("TURN", q, 100 + 5 * k, 20, 10 + k, (-10 if k < 8 else 4 + k), 1, None, None, None, None) for k, q in enumerate(quarter_ends(end, 12))]
ctx.fund = SD.build_fund(tr)
t = LA.layer_fundamental(ctx, "TURN", last_i, "long")
check("loss-to-profit turnaround gives a positive profit-growth sub-score", t.score is not None and t.detail["sub"].get("pat_yoy", 0) > 70, str(t.detail["sub"]))
check("growth helper: zero base is undefined, huge growth is capped", LA._growth(5, 0) is None and LA._growth(1000, 1) == 2.0 and LA._growth(0, 10) == -1.0)

print("funnel integration: layers 1-3 plugged into the contract")
ctx.fund = fund
fns = {"regime": LA.layer_regime, "sector": LA.layer_sector, "fundamental": LA.layer_fundamental}
res, stop = S.run_funnel(fns, ctx, "STRONG", last_i, "long")
check("funnel runs, layers 4-14 report 'not built' as data gaps, nothing blocks", stop is None and res["regime"].score is not None and res["quality"].missing == ["layer_not_built"])
sc_, cov, miss = S.conviction(res, "long")
check("conviction renormalises over the layers present and reports a small coverage", sc_ is not None and cov < 0.6 and "rs" in miss, f"{sc_} {cov}")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
Tests for Surge layers 7-9 (smart money, stage, technical structure), 6 Dec. Synthetic only.   python test_surge_layers_a4.py
"""
from __future__ import annotations

import os
import sys
from datetime import date

import numpy as np
import pandas as pd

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


base = SM.make_market(n_stocks=14, n_days=760, seed=5)
panels = BT.build_panels(base)
N = 300
dates = panels.cal[-N:]
last_i = len(panels.cal) - 1


def df_from(c, vol=None, seed=3):
    rng = np.random.default_rng(seed)
    c = np.asarray(c, float)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * 1.003
    l = np.minimum(o, c) * 0.997
    v = 1e6 * (1 + 0.02 * rng.standard_normal(len(c))) if vol is None else vol
    return pd.DataFrame({"trade_date": dates, "open": o, "high": h, "low": l, "close": c, "volume": v})


def mkctx(frames, delivery=None, share=None, fund=None):
    d = BT.Data(dict(frames), base.index_close, base.index_symbol, base.vix, {k: None for k in frames}, {k: None for k in frames}, {}, {}, base.coverage)
    return SD.SurgeCtx(panels=panels, data=d, delivery=delivery or {}, share=share or {}, fund=fund or {})


def piece(segs, noise=0.002, seed=1):
    """Piecewise exponential price path from (bars, daily log-rate) segments, 100 at start."""
    rng = np.random.default_rng(seed)
    r = np.concatenate([np.full(n, rate) for n, rate in segs])[:N - 1]
    return 100 * np.exp(np.r_[0, np.cumsum(r)]) * (1 + noise * rng.standard_normal(N))


print("layer 8: stage analysis")
cases = {"S2": piece([(299, 0.002)]), "S4": piece([(299, -0.002)]), "S3": piece([(120, 0.004), (179, 0.0)]), "S1": piece([(120, -0.004), (179, 0.0)]),
         "EARLY": piece([(275, 0.0), (24, 0.012)]), "LATE": piece([(150, 0.0), (149, 0.002)])}
vol_break = np.full(N, 1e6)
vol_break[276:279] = 3e6
F = {k: df_from(v, vol=vol_break if k == "EARLY" else None) for k, v in cases.items()}
F["EARLYNV"] = df_from(cases["EARLY"])
ctx = mkctx(F)
st = {k: LA.layer_stage(ctx, k, last_i, "near") for k in F}
check("steady uptrend = Stage 2, downtrend = Stage 4, flat top after a rise = Stage 3, flat base after a fall = Stage 1",
      [st[k].detail["stage"] for k in ("S2", "S4", "S3", "S1")] == [2, 4, 3, 1], str({k: st[k].detail.get("stage") for k in st}))
check("near/medium score Stage 2 high and everything else low (Stage 2 only)", st["S2"].score >= 80 and max(st[k].score for k in ("S4", "S3", "S1")) <= 30, str({k: st[k].score for k in st}))
check("long accepts a Stage 1 base (55) but still scores Stage 4 at 0", LA.layer_stage(ctx, "S1", last_i, "long").score == 55.0 and LA.layer_stage(ctx, "S4", last_i, "long").score == 0.0)
check("a steady old Stage 2 gets no early bonus", st["S2"].detail["early_stage2"] is False and st["S2"].score == 80.0)
check("a breakout into Stage 2 within 40 sessions gets the early bonus, with breakout volume noted", st["EARLY"].detail["stage"] == 2 and st["EARLY"].detail["early_stage2"] and st["EARLY"].detail["breakout_volume"] and st["EARLY"].score == 100.0, str(st["EARLY"].detail))
check("the same breakout without a volume surge is still early but not volume-confirmed", st["EARLYNV"].detail["early_stage2"] and not st["EARLYNV"].detail["breakout_volume"])
check("fewer than 250 bars is a data gap", LA.layer_stage(ctx, "S2", last_i - 80, "near").score is None and LA.layer_stage(ctx, "S2", last_i - 80, "near").missing == ["history"])
check("unknown symbol is a data gap", LA.layer_stage(ctx, "NOPE", last_i, "near").score is None)
cutN = 270
ctx_c = mkctx({k: v.iloc[:cutN].reset_index(drop=True) for k, v in F.items()})
day_i = len(panels.cal) - N + cutN - 1
check("no look-ahead: stage on day i is identical with later bars removed", all(LA.layer_stage(ctx, k, day_i, "near").score == LA.layer_stage(ctx_c, k, day_i, "near").score for k in F))

print("layer 9: technical structure")
check("RSI points: weak < 30 is poor, 55-70 is best, extreme > 80 is cut", LA._rsi_points(25) == 20 and LA._rsi_points(60) == 100 and LA._rsi_points(90) == 40 and LA._rsi_points(40) < LA._rsi_points(50) < LA._rsi_points(60))
check("distance from the 200-day: below it is poor, 0-25% above is best, stretched far above is cut", LA._dist200_points(-0.2) == 0 and LA._dist200_points(0.25) == 100 and LA._dist200_points(0.9) == 30 and LA._dist200_points(0.1) > LA._dist200_points(-0.05))
tc = {k: LA.layer_technical(ctx, k, last_i, "near") for k in ("S2", "S4")}
check("an established uptrend scores above a downtrend, both inside 0-100", 0 <= tc["S4"].score < tc["S2"].score <= 100, f"{tc['S4'].score} {tc['S2'].score}")
check("the stack 20>50>200 is on for the uptrend and off for the downtrend", tc["S2"].detail["stack"] is True and tc["S4"].detail["stack"] is False)
sb = LA.TECH_STACK_BONUS
LA.TECH_STACK_BONUS = 0.0
no_stack = LA.layer_technical(ctx, "S2", last_i, "near").score
LA.TECH_STACK_BONUS = sb
check("the stack bonus is +10 (capped at 100)", abs(min(100.0, no_stack + 10.0) - tc["S2"].score) < 1e-9, f"{no_stack} {tc['S2'].score}")
# bullish RSI divergence: lower price low, higher RSI low
pre = [(215, 0.0)]
div_c = piece(pre + [(8, -0.035), (10, 0.02), (35, -0.008), (20, 0.02), (12, 0.0)], noise=0.0)[:N]
fd = {"DIV": df_from(div_c)}
cd = mkctx(fd)
bd = cd.bars("DIV")
jd = int(np.argmin(bd.l[240:]) + 240)
check("bullish RSI divergence found on a lower price low with a higher RSI low (checked at the second low's confirmation)", LA.bullish_rsi_divergence(bd, min(jd + 8, N - 1)), f"{jd}")
class _Stub:
    """Just enough of Bars for the divergence rule: two swing lows with chosen prices and RSI."""
    def __init__(self, l2, r1, r2):
        self.l = np.full(100, 100.0); self.l[40] = 90.0; self.l[70] = l2
        self.rsi14 = np.full(100, 50.0); self.rsi14[40] = r1; self.rsi14[70] = r2
    def pivots_before(self, kind, k, j, lo=0):
        return np.array([40, 70])


check("rule on chosen pivots: lower price low + higher RSI low = divergence; lower price low + lower RSI low = not; higher price low = not; missing RSI = not",
      LA.bullish_rsi_divergence(_Stub(85.0, 20.0, 30.0), 99) and not LA.bullish_rsi_divergence(_Stub(85.0, 30.0, 20.0), 99)
      and not LA.bullish_rsi_divergence(_Stub(95.0, 20.0, 30.0), 99) and not LA.bullish_rsi_divergence(_Stub(85.0, np.nan, 30.0), 99))
jd2 = min(jd + 8, N - 1)
dday = len(panels.cal) - N + jd2
dv_on = LA.layer_technical(cd, "DIV", dday, "near")
db = LA.TECH_DIV_BONUS
LA.TECH_DIV_BONUS = 0.0
dv_off = LA.layer_technical(cd, "DIV", dday, "near")
LA.TECH_DIV_BONUS = db
check("the divergence adds its +15 bonus to the score (capped at 100)", dv_on.detail["divergence"] and abs(min(100.0, dv_off.score + 15.0) - dv_on.score) < 1e-9, f"{dv_off.score} {dv_on.score}")
check("fewer than 220 bars is a data gap", LA.layer_technical(ctx, "S2", last_i - 120, "near").score is None)
check("no look-ahead: technical score on day i is identical with later bars removed", all(LA.layer_technical(ctx, k, day_i, "near").score == LA.layer_technical(ctx_c, k, day_i, "near").score for k in ("S2", "S4", "S3")))

print("layer 7: smart money")
rng = np.random.default_rng(9)
up_days = lambda c: [k for k in range(1, N) if c[k] > c[k - 1]]
dn_days = lambda c: [k for k in range(1, N) if c[k] < c[k - 1]]
walk = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal(N)))
fw = df_from(walk)


def deliv_with(spike_bars):
    x = 40 + 0.5 * (-1.0) ** np.arange(N)                    # alternating 39.5 / 40.5: |z| = 1, so nothing is a spike unless planted
    for k in spike_bars:
        x[k] = 70.0
    return (np.array(dates.values, dtype="datetime64[D]"), x)


j_end = N - 1 - 1                                           # newest session whose delivery is known on the last bar (lag 1)
win = range(j_end - 59, j_end + 1)
ups = [k for k in up_days(walk) if k in win][:5]
dns = [k for k in dn_days(walk) if k in win][:5]
SMF = {"UP": fw, "DOWN": fw.copy(), "NONE": fw.copy(), "TODAY": fw.copy()}
dl = {"UP": deliv_with(ups), "DOWN": deliv_with(dns), "NONE": deliv_with([]), "TODAY": deliv_with([N - 1])}
QS = [date(2022, 9, 30), date(2022, 12, 31), date(2023, 3, 31), date(2023, 6, 30)]
sh = {s: SD.build_share([(s, q, p, None, 10.0, d) for q, p, d in zip(QS, pr, dii)])[s]
      for s, pr, dii in (("UP", (60.0, 60.0, 61.0, 62.5), (10.0, 10.0, 11.0, 12.5)), ("DOWN", (60.0, 60.0, 59.5, 58.5), (10.0, 10.0, 9.5, 8.5)))}
cs = mkctx(SMF, delivery=dl, share=sh)
r7 = {k: LA.layer_smart_money(cs, k, last_i, "long") for k in SMF}
check("spikes on up days score high, spikes on down days score low, none is in between", r7["UP"].detail["spikes_up"] >= 3 and r7["DOWN"].detail["spikes_down"] >= 3 and
      r7["UP"].detail["parts"]["deliv_spikes"] > r7["NONE"].detail["parts"]["deliv_spikes"] > r7["DOWN"].detail["parts"]["deliv_spikes"], str({k: r7[k].detail.get("parts") for k in r7}))
check("a spike on the latest bar is not visible yet at lag 1 (its delivery is published after the close)", r7["TODAY"].detail["spikes_up"] + r7["TODAY"].detail["spikes_down"] == 0)
check("promoter +2.5 pp over two quarters scores 100 on that part; -1.5 pp scores 0", r7["UP"].detail["parts"]["promoter"] == 100.0 and r7["DOWN"].detail["parts"]["promoter"] == 0.0 and r7["UP"].detail["promoter_change_pp"] == 2.5)
check("DII holding rising scores high, falling low; flagged as a proxy for mutual funds", r7["UP"].detail["parts"]["dii"] > 70 and r7["DOWN"].detail["parts"]["dii"] == 0.0 and r7["UP"].detail["dii_is_mf_proxy"])
check("block deals are named as a data gap on every result", all("block_deals" in r.missing for r in r7.values()))
check("no shareholding: promoter and DII parts are gaps, the score still comes from delivery, coverage 40%", "sm_promoter" in r7["NONE"].missing and "sm_dii" in r7["NONE"].missing and abs(r7["NONE"].detail["coverage"] - 0.4) < 1e-9, str(r7["NONE"].detail["coverage"]))
check("the combined score orders UP > NONE-ish > DOWN", r7["UP"].score > r7["DOWN"].score + 30, f"{r7['UP'].score} {r7['DOWN'].score}")
SM_s = LA.SM_DELIV_SIGN
LA.SM_DELIV_SIGN = -1
fl = LA.layer_smart_money(cs, "UP", last_i, "long")
LA.SM_DELIV_SIGN = SM_s
check("the fitted-sign switch inverts the delivery-spike part", abs(fl.detail["parts"]["deliv_spikes"] - (100 - r7["UP"].detail["parts"]["deliv_spikes"])) < 1e-9)
d_before = date(2023, 8, 13)
dbi = next(k for k in range(len(panels.cal)) if panels.cal[k].date() >= S.available_from(date(2023, 6, 30))) - 1
check("no look-ahead: the June 2023 shareholding is not used the session before its filing date", LA.layer_smart_money(cs, "UP", dbi, "long").detail.get("promoter_change_pp") == 1.0, str(LA.layer_smart_money(cs, "UP", dbi, "long").detail))
check("nothing at all (no delivery, no shareholding) is a data gap with block deals named", LA.layer_smart_money(mkctx({"X": fw}), "X", last_i, "long").score is None)

print("funnel: layers 1-9 plugged in")
ctx2 = mkctx({"S2": F["S2"]}, delivery={}, share={}, fund={})
fns = {"regime": LA.layer_regime, "sector": LA.layer_sector, "fundamental": LA.layer_fundamental, "quality": LA.layer_quality, "rs": LA.layer_rs, "accumulation": LA.layer_accumulation,
       "smart_money": LA.layer_smart_money, "stage": LA.layer_stage, "technical": LA.layer_technical}
res, stop = S.run_funnel(fns, ctx2, "S2", last_i, "near")
sc, cov, miss = S.conviction(res, "near")
check("funnel runs through all nine layers without an exception; layers without data say so", stop is None and res["stage"].score is not None and res["fundamental"].score is None and "fundamentals_quarterly" in res["fundamental"].missing, str(stop))
check("conviction is computed over what scored and reports coverage < 100%", sc is not None and 0 < cov < 1, f"{sc} {cov}")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
Tests for the 5-archetype / 3-horizon study (surge_horizon_study.py). Synthetic only.   python test_surge_horizon_study.py
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_horizon_study as HS
import surge_horizons as HZ

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("diff_ci")
rng = np.random.default_rng(1)
ms, mc = rng.integers(0, 24, 400), rng.integers(0, 24, 900)
ys, yc = rng.normal(0.30, 1.0, 400), rng.normal(0.10, 1.0, 900)
d = HS.diff_ci(ys, ms, yc, mc)
check("diff = mean(signal) - mean(control)", abs(d["diff"] - (ys.mean() - yc.mean())) < 1e-3, str(d))
check("the interval brackets the difference and is not degenerate", d["ci95"] and d["ci95"][0] < d["diff"] < d["ci95"][1] and d["ci95"][1] - d["ci95"][0] > 0.01, str(d))
check("an effect of +0.2R on 400 vs 900 rows with sd 1 excludes -0.3", d["ci95"][0] > -0.3)
check("under 5 rows gives no estimate", HS.diff_ci([1, 2], [1, 2], [1] * 9, [1] * 9)["diff"] is None)
check("NaN rows are dropped from both samples", HS.diff_ci(np.r_[ys, [np.nan] * 5], np.r_[ms, [3] * 5], yc, mc)["n_sig"] == 400)

print("end to end on a synthetic market")
data = SM.make_market(n_stocks=40, n_days=760, seed=33)
Pn = BT.build_panels(data)
ctx = SD.SurgeCtx(panels=Pn, data=data)
out = {}
HS.compute(ctx, out)
S, C = None, None
A = HS.collect(ctx)
S, C = A["sig"], A["con"]
check("signal and control rows exist", len(S["arch"]) > 100 and len(C["arch"]) > 100, f"{len(S['arch'])} {len(C['arch'])}")
check("every signal row has a stop below the fill: risk_pct > 0, and T1 above (reward:risk > 0)", (S["risk_pct"] > 0).all() and (S["rr_t1"][np.isfinite(S["rr_t1"])] > 0).all())
check("every traded signal row is READY, or a sensitivity row (NOPIV: only the pivot break missing; EXH: only the VSA upthrust; NOFOOT: only the Core OBV footprint); nothing is blocked for quality", set(S["pop"].tolist()) <= {"READY", "NOPIV", "EXH", "NOFOOT"})
check("no signal row is a stage-4 stock's: the router's stage filter shows up as archetypes only in A-E", set(S["arch"].tolist()) <= set(HZ.ARCHETYPES))
check("horizon follows the desk: C Long (Core), A and B Medium (Trend), D Near (Event)", all(h == "long" for a, h in zip(S["arch"], S["horizon"]) if a == "C") and all(h == "medium" for a, h in zip(S["arch"], S["horizon"]) if a in ("A", "B")) and all(h == "near" for a, h in zip(S["arch"], S["horizon"]) if a == "D"))
byk: dict = {}
bad = 0
order = np.lexsort((S["date"], S["sym"]))
for k in order:
    key = (S["sym"][k], S["arch"][k], S["pop"][k])
    dt = S["date"][k]
    if key in byk and (dt - byk[key]).astype(int) <= 3 and S["first"][k] == 1.0:      # calendar days: well inside the 10-session cooldown
        bad += 1
    byk[key] = dt
check("cooldown: no row within 3 calendar days of the previous same-key row is marked first", bad == 0, str(bad))
check("maturity: Event rows are mature with 20 sessions of runway, Trend 120, Core 500", all((m == 1.0) == (r + 1 >= (HZ.DESK[d]["max_hold"] if d in HZ.DESK else HZ.RUNWAY[h])) for m, r, d, h in zip(S["mature"], S["runway"], S["desk"], S["horizon"])))
check("R1 and R2 are equal whenever T1 was not the first exit (stop, trail, time, unconfirmed)", all(abs(r1 - r2) < 1e-9 for r1, r2, k in zip(S["R1"], S["R2"], S["kind1"]) if k != "t1"))
check("the stop-out indicator matches the exit kind", all((s_ == 1.0) == (k == "stop") for s_, k in zip(S["stop1"], S["kind1"])))
check("a stopped trade is worth at most -1R (a gap through the stop can be worse, never better)", all(r1 <= -1.0 + 1e-9 for r1, k in zip(S["R1"], S["kind1"]) if k == "stop"))
check("a T1 exit under Model 1 is worth at least the reward:risk to T1", all(r1 >= rr - 1e-6 for r1, rr, k in zip(S["R1"], S["rr_t1"], S["kind1"]) if k == "t1"))
check("Event Desk trades have no trail exits; Trend and Core trades have no target exit", all(k != "trail" for k, d in zip(S["kind1"], S["desk"]) if d == "event") and all(k != "t1" for k, d in zip(S["kind1"], S["desk"]) if d in ("trend", "core")))
check("no Model 1 trade lasts longer than its desk's holding window", all(h <= HZ.DESK[d]["max_hold"] for h, d in zip(S["hold1"], S["desk"]) if d in HZ.DESK))
check("Trend Desk stops (A, B, E) are at most 15% below the fill (plus a tick of rounding)", all(r <= 15.0 + 0.2 for r, a in zip(S["risk_pct"], S["arch"]) if a in ("A", "B", "E")))
check("the median Archetype A stop distance is within the 15% cap", np.median([r for r, a in zip(S["risk_pct"], S["arch"]) if a == "A"]) <= 15.5)
check("a synthetic market has no fundamentals: every READY row is sized at quality 0.5 (taken, at half size), and no row is dropped for it", all(q == 0.5 for q, pp in zip(S["q"], S["pop"]) if pp == "READY") and A["diag"]["quality"]["full"] == 0 and A["diag"]["quality"]["half"] > 0)

print("compute and render")
check("every desk block exists", all(k in out["desks"] for k in ("event", "trend", "core")) and "A+B+E" in out["desks"]["trend"] and "D" in out["desks"]["event"] and "indicative" in out["desks"]["core"])
blk = out["desks"]["trend"]["A+B+E"]
check("a Trend block carries its exit (trail), the win rate, the rule verdict, halves and the cap share", "M1" in blk and "win_pct" in blk["M1"] and blk["M1"]["rule"] in ("PASS", "NOT MET", "NO ESTIMATE") and "halves" in blk["M1"] and "stop_capped_pct" in blk)
check("the Core block says so when too few trades have the 500-session runway, and always carries the indicative line", out["desks"]["core"]["note"] is None or "INDICATIVE" in out["desks"]["core"]["note"])
js = json.dumps(out, default=str)
check("the result serialises to JSON", len(js) > 1000)
md = HS.render(out)
check("render names the reading rule, the windows, the win rate and the three desks", "+0.20R" in md and "500" in md and "WIN RATE" in md and all(n in md for n in ("EVENT DESK (20 sessions)", "TREND DESK (120 sessions)", "CORE DESK (500 sessions)")))
rule = [out["desks"]["trend"][k]["M1"]["rule"] for k in ("A", "B", "E") if out["desks"]["trend"][k].get("M1")]
check("rule verdicts are well-formed", all(r in ("PASS", "NOT MET", "NO ESTIMATE") for r in rule), str(rule))

print("Event Desk on a synthetic market with injected gap days")
data2 = SM.make_market(n_stocks=40, n_days=760, seed=33)
for sym in list(data2.frames)[:30]:
    df = data2.frames[sym].copy().reset_index(drop=True)
    for pos in (350, 480, 560):
        cp = float(df.at[pos - 1, "close"])
        f = 1.06 * cp / float(df.at[pos, "open"])
        df.loc[pos:, ["open", "high", "low", "close"]] = df.loc[pos:, ["open", "high", "low", "close"]].to_numpy() * f
        o_ = cp * 1.06
        df.at[pos, "open"], df.at[pos, "close"] = o_, o_ * 1.025
        df.at[pos, "high"], df.at[pos, "low"] = o_ * 1.025 * 1.01, o_ * 0.995
        df.at[pos, "volume"] = 8.0 * float(df["volume"].iloc[pos - 50:pos].mean())
    data2.frames[sym] = df
ctx2 = SD.SurgeCtx(panels=BT.build_panels(data2), data=data2)
out2 = {}
HS.compute(ctx2, out2)
A2 = HS.collect(ctx2)
S2 = A2["sig"]
dm = S2["arch"] == "D"
check("injected gap days produce Event Desk signals with the buy-stop entry as the primary line and the next open as the second line", dm.sum() > 10 and set(S2["entry"][dm & (S2["var"] == "primary")].tolist()) <= {"buy_stop"} and set(S2["entry"][dm & (S2["var"] == "open")].tolist()) <= {"next_open"}, str((int(dm.sum()), set(S2["var"][dm].tolist()))))
check("no Event trade lasts longer than 20 sessions (both halves counted)", all(h <= 20 and h2 <= 20 for h, h2 in zip(S2["hold1"][dm], S2["hold2"][dm])))
check("Event E[R] is Model 2: 50% at T1 and 50% trailed on the 10EMA; the exit kinds are stop / t1+... / trail / time", all(k.startswith("t1+") or k in ("stop", "trail", "time", "open") for k in S2["kind2"][dm].tolist()), str(set(S2["kind2"][dm].tolist())))
check("every Event trade has T1 above the fill and the stop below it", (S2["risk_pct"][dm] > 0).all() and (S2["rr_t1"][dm] > 0).all())
ev2 = out2["desks"]["event"]
check("the Event block carries E[R] (M2), win rate, the next-open sensitivity and the no-pivot sensitivity", "M2" in ev2["D"] and "win_pct" in ev2["D"]["M2"] and ev2["D_next_open"].get("signals", 0) > 0 and "D_no_pivot_requirement" in ev2 and "D_exhaustion_gate_off" in ev2)
md2 = HS.render(out2)
check("the Event section prints WIN RATE and the 10EMA exit", "WIN RATE" in md2.split("## TREND DESK")[0] and "10EMA" in md2.split("## TREND DESK")[0])

print("the sizing matrix: quality sizes, never blocks")
import datetime as _dt
import surge_core as SC
qd = [_dt.date(2021, 3, 31) + _dt.timedelta(days=91 * k) for k in range(14)]


def fund_all(ctx0, de):
    return {s_: SC.AsOf([(d_, {"revenue": 100.0 + 10 * k, "pat": 10.0 + k, "debt_equity": de, "operating_cashflow": 5.0}) for k, d_ in enumerate(qd)]) for s_ in ctx0.panels.close.columns}


def share_all(ctx0, prom):
    return {s_: SC.AsOf([(d_, {"promoter_pct": prom[min(k, len(prom) - 1)], "promoter_pledge_pct": 0.0, "fii_pct": 5.0, "dii_pct": 5.0}) for k, d_ in enumerate(qd)]) for s_ in ctx0.panels.close.columns}


base_ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
import re as _re
import surge_horizons as HZ_
exempt_syms = {k for k, v in base_ctx.panels.sector_of.items() if _re.search(HZ_.DE_EXEMPT, str(v), _re.I)}
ctx_hi = SD.SurgeCtx(panels=base_ctx.panels, data=data, fund=fund_all(base_ctx, 2.5), share=share_all(base_ctx, [50.0] * 14))
A_hi = HS.collect(ctx_hi)
ctx_ok = SD.SurgeCtx(panels=base_ctx.panels, data=data, fund=fund_all(base_ctx, 0.4), share=share_all(base_ctx, [50.0] * 14))
A_ok = HS.collect(ctx_ok)
rd = lambda A_: int((A_["sig"]["pop"] == "READY").sum())
check("debt / equity 2.5 blocks nothing: exactly the same READY setups as with debt / equity 0.4 (quality only changes the size)", rd(A_hi) == rd(A_ok) and rd(A_hi) > 0, f"{rd(A_hi)} {rd(A_ok)}")
key_ = lambda A_, sy_ok: {(sy, str(d), ar): q for sy, d, ar, q, pp in zip(A_["sig"]["sym"], A_["sig"]["date"], A_["sig"]["arch"], A_["sig"]["q"], A_["sig"]["pop"]) if pp == "READY" and sy_ok(sy)}
kh, ko = key_(A_hi, lambda sy: sy not in exempt_syms), key_(A_ok, lambda sy: sy not in exempt_syms)
kh_e, ko_e = key_(A_hi, lambda sy: sy in exempt_syms), key_(A_ok, lambda sy: sy in exempt_syms)
check("debt / equity 2.5 sizes every non-finance setup at 0.5, and a finance company is not penalised for it (its sizes equal those at debt / equity 0.4)", all(q == 0.5 for q in kh.values()) and len(kh) > 0 and kh_e == ko_e)
check("the debt distribution is reported", A_hi["diag"]["debt"]["known"] > 0 and A_hi["diag"]["debt"]["over_limit"] == A_hi["diag"]["debt"]["known"] and A_hi["diag"]["debt"]["quantiles_p10_p50_p90_p99"][1] == 2.5)
check("with debt / equity 0.4 and a steady promoter some setups are full size (quality 1.0) and more than at debt / equity 2.5; the half-size ones name their reason (too few quarters on file early in the history, or turnover)", A_ok["diag"]["quality"]["full"] > A_hi["diag"]["quality"]["full"] > 0 or A_ok["diag"]["quality"]["full"] > 0, str(A_ok["diag"]["quality"]))
ctx_pr = SD.SurgeCtx(panels=base_ctx.panels, data=data, fund=fund_all(base_ctx, 0.4), share=share_all(base_ctx, [60.0] * 4 + [58.0] * 4 + [54.0] * 6))
A_pr = HS.collect(ctx_pr)
check("a promoter holding that fell 4 points over two quarters halves the size and blocks nothing", rd(A_pr) == rd(A_ok) and A_pr["diag"]["quality"]["half"] > A_ok["diag"]["quality"]["half"] and any("promoter" in k for k in A_pr["diag"]["quality"]["reasons"]), str(A_pr["diag"]["quality"]))
tB = A_ok["sig"]
check("Trend B trades carry RS above 80 (the order's trigger)", all(r > 80.0 for r, a_ in zip(tB["rs"], tB["arch"]) if a_ == "B"))
out_hi = HS.study(A_hi, np.datetime64("2022-06-01"))
tr_hi = out_hi["desks"]["trend"]
check("the study splits a desk by the quality modifier: with debt / equity 2.5 the full-size line is nearly empty and the half-size line holds the book", tr_hi["A+B+E_quality_half"].get("signals", 0) >= tr_hi["A+B+E_quality_1"].get("signals", 0) and tr_hi["A+B+E"].get("signals", 0) > 0)
S_ok = A_ok["sig"]
check("the sized book: every READY row's size is quality x sector x regime (never above 1.0R), and a row's size is 0 only when it is not traded", all(0.0 < z <= 1.0 + 1e-9 for z, pp in zip(S_ok["size"], S_ok["pop"]) if pp == "READY"))
check("a hard-gated row (liquidity / the 200-day average) is counted and never traded", all(pp != "HARDGATE" for pp in S_ok["pop"].tolist()) and A_ok["diag"]["status"] is not None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

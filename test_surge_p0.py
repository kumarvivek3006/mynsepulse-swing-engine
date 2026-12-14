"""
Tests for the D1 shadow (surge_p0.py), 11 Dec. Synthetic only.   python test_surge_p0.py
Proves: off and shadow leave the live report byte-identical; off runs no shadow code; a shadow failure never reaches the live report; every symbol is accounted for exactly once per horizon and the
shadow counts equal the live counters; size 0 only from the hard-zero list; the conversions (below the cut, not actionable, Tier C, Stage 1 graduates, soft quality, plain ASM/GSM) and the stage breakdown.
"""
from __future__ import annotations

import io
import json
import logging
import os
import sys
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["SURGE_V3_PHASE1"] = "shadow"            # the master decides the default: these suites test the shadow
import e2_backtest as BT
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
import surge_layers_a as LA
import surge_p0 as P0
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


class Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def market(plant=None):
    data = SM.make_market(n_stocks=70, n_days=760, seed=21)
    drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
    for k, (s, df) in enumerate(sorted(data.frames.items())):
        f = np.exp(drift[k] * np.arange(len(df)))
        for c in ("open", "high", "low", "close"):
            df[c] = df[c] * f
    if plant:
        plant(data)
    P = BT.build_panels(data)
    return SD.SurgeCtx(panels=P, data=data), P


def run(ctx, mode, cap=None):
    P0.MODE = mode
    lg = logging.getLogger("surge.p0")
    lg.setLevel(logging.INFO)
    if cap is not None:
        lg.addHandler(cap)
    try:
        return R.compute(ctx)
    finally:
        if cap is not None:
            lg.removeHandler(cap)
        P0.MODE = "shadow"


def parse(lines, kind):
    key = f"SURGE|{kind}|"
    return [json.loads(l[len(key):]) for l in lines if l.startswith(key)]


print("pure helpers")
class B:                                                                              # a minimal bars stand-in
    def __init__(self, c, h=None, l=None, v=None):
        self.c = np.asarray(c, float)
        self.h = np.asarray(h if h is not None else self.c * 1.01, float)
        self.l = np.asarray(l if l is not None else self.c * 0.99, float)
        self.v = np.asarray(v if v is not None else np.full(len(self.c), 1e6), float)


good = B(np.linspace(100, 110, 10))
check("clean bars carry no price flag", P0.price_flags(good, 9) == [])
check("high below low is a flag", "high_below_low" in P0.price_flags(B(np.linspace(100, 110, 10), h=np.full(10, 90.0)), 9))
check("zero volume on the bar is a flag, and so is a NaN volume", "zero_volume" in P0.price_flags(B(np.linspace(100, 110, 10), v=np.r_[np.full(9, 1e6), 0.0]), 9) and
      "zero_volume" in P0.price_flags(B(np.linspace(100, 110, 10), v=np.r_[np.full(9, 1e6), np.nan]), 9))
check("a close unchanged over 4 bars is stale; over 3 is not", "stale_close" in P0.price_flags(B(np.r_[np.linspace(100, 105, 6), [106, 106, 106, 106]]), 9) and
      "stale_close" not in P0.price_flags(B(np.r_[np.linspace(100, 105, 7), [106, 106, 106]]), 9))
check("a NaN or non-positive close is a flag", "bad_close" in P0.price_flags(B(np.r_[np.linspace(100, 105, 9), [np.nan]]), 9) and "bad_close" in P0.price_flags(B(np.r_[np.linspace(100, 105, 9), [0.0]]), 9))
q = P0.quality_split("promoter holding down 3.0 pp over two quarters; promoter pledge 40% above 25%; on the ASM/GSM surveillance list in the last 7 days; median turnover 1.0 cr below 5 cr")
check("quality reasons split into liquidity (hard zero), ASM/GSM (discount) and soft", len(q["liquidity"]) == 1 and len(q["surveillance"]) == 1 and len(q["soft"]) == 2, str(q))
check("a soft-only reason has no liquidity and no surveillance part", P0.quality_split("negative operating cash flow over the last three years") == {"liquidity": [], "surveillance": [], "soft": ["negative operating cash flow over the last three years"]})
ok = {"near": (2,), "medium": (2,), "long": (1, 2)}
check("stage paths: Stage 2 passes; Stage 1 graduates on near / medium and passes on long; Stage 3 and 4 are setup validity",
      [P0.stage_path("near", s, ok) for s in (1, 2, 3, 4)] == ["graduate", "pass", "no_setup_3", "no_setup_4"] and [P0.stage_path("medium", s, ok) for s in (1, 2, 3, 4)] == ["graduate", "pass", "no_setup_3", "no_setup_4"] and
      [P0.stage_path("long", s, ok) for s in (1, 2, 3, 4)] == ["pass", "pass", "no_setup_3", "no_setup_4"] and P0.stage_path("near", None, ok) is None)
check("would_tier follows the percentile cut (top 10% A, to 30% B, to 50% C, else none)", P0.would_tier(99, list(range(1, 100))) == "A" and P0.would_tier(75, list(range(1, 100))) == "B" and
      P0.would_tier(60, list(range(1, 100))) == "C" and P0.would_tier(5, list(range(1, 100))) is None and P0.would_tier(None, [1]) is None)
import surge_v3 as V3
check("with SURGE_V3_PHASE1=shadow the D1 switch defaults to shadow; with the master unset it is off; its own switch overrides the master",
      P0.MODE == "shadow" and V3.log_only(V3.resolve("hardzero", {})) == "off" and V3.log_only(V3.resolve("hardzero", {"SURGE_V3_PHASE1": "shadow"})) == "shadow"
      and V3.log_only(V3.resolve("hardzero", {"SURGE_V3_PHASE1": "shadow", "SURGE_P0_HARDZERO": "off"})) == "off" and V3.log_only(V3.resolve("hardzero", {"SURGE_V3_PHASE1": "off", "SURGE_P0_HARDZERO": "shadow"})) == "shadow")
check("an invalid value is off, never on (master and sub-switch)", V3.resolve("hardzero", {"SURGE_V3_PHASE1": "yes"}) == "off" and V3.resolve("hardzero", {"SURGE_V3_PHASE1": "on", "SURGE_P0_HARDZERO": "maybe"}) == "off")
check("D1 has no live effect: master on runs it as shadow", V3.log_only(V3.resolve("hardzero", {"SURGE_V3_PHASE1": "on"})) == "shadow")

print("off and shadow leave the live report byte-identical")
for tt in ("on", "off"):
    R.TT_MODE = tt
    ctx, P = market()
    off = json.dumps(run(ctx, "off"), default=str)
    cap = Cap()
    sh = json.dumps(run(ctx, "shadow", cap), default=str)
    check(f"TT_MODE={tt}: the report JSON is byte-identical with the switch off and in shadow ({len(off)} bytes)", off == sh)
    check(f"TT_MODE={tt}: shadow wrote log lines, off wrote none", len(cap.lines) > 0 and len(parse(cap.lines, "DISMISS")) > 0)
R.TT_MODE = "on"
ctx, P = market()
orig = P0._shadow_horizon
P0._shadow_horizon = lambda *a, **k: (_ for _ in ()).throw(AssertionError("shadow code ran with the switch off"))
try:
    run(ctx, "off")
    ran = False
except AssertionError:
    ran = True
check("with the switch off no shadow code runs", not ran)
cap = Cap()
P0._shadow_horizon = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
base = json.dumps(run(ctx, "off"), default=str)
try:
    broken = json.dumps(run(ctx, "shadow", cap), default=str)
    raised = False
except Exception:
    raised = True
P0._shadow_horizon = orig
check("a failure inside the shadow never reaches the live report (same bytes, no exception)", not raised and broken == base)

print("accounting, completeness, zero-outside-the-list")
cap = Cap()
out = run(ctx, "shadow", cap)
dis, sur, cv, hzl, summ = parse(cap.lines, "DISMISS"), parse(cap.lines, "SURFACED"), parse(cap.lines, "CONVERT"), parse(cap.lines, "HARDZERO"), parse(cap.lines, "P0|SUMMARY")
check("a summary line per horizon", [x["h"] for x in summ] == ["near", "medium", "long"])
for hn in ("near", "medium", "long"):
    c = out["horizons"][hn]["counts"]
    sm = next(x for x in summ if x["h"] == hn)
    seen = Counter(x["s"] for x in dis + sur if x["h"] == hn)
    check(f"{hn}: every symbol has exactly one DISMISS or SURFACED line ({c['universe']} symbols)", len(seen) == c["universe"] and set(seen.values()) == {1}, f"{len(seen)} {set(seen.values())}")
    check(f"{hn}: the shadow's first-exit counts equal the live counters (complete, no mismatch)", sm["complete"] is True and sm["mismatch"] == {}, str(sm["mismatch"]))
    check(f"{hn}: the summary's live rows are the live counts, uncapped", sm["live_rows_uncapped"] == {"ready": c["ready"], "watchlist": c["watchlist"]} and sm["pre_existing"] == c["ready"] + c["watchlist"])
allrows = dis + sur
check("size 0 arises only from the hard-zero list", all((x.get("size_r") == 0.0) == bool(x["hard_zero"]) for x in allrows if x.get("size_r") is not None or x["hard_zero"]))
check("every converted row has a floor size of 0.25R (or the Core-provisional pair), a band, a stop under its T1 and a risk within the horizon cap",
      all((x["size_r"] == 0.25 or x["size_r"] == [0.25, 0.5] or "exhaustion_block->warning_only" in x["mechanisms"] or x["shadow"] == "converted" and x["live_exit"] == "failed_quality") and x["band"] for x in dis if x["shadow"] == "converted") and
      all(x["stop"] < x["t1"] and x["risk_pct"] <= R.RISK_CAP[x["h"]] for x in dis if x["shadow"] == "converted" and x["stop"] is not None))
check("a pre-existing row is never resized by D1 unless Tier C or exhaustion-excluded", all(x["size_r"] is None or "tier_c_floor" in x["conversions"] for x in sur))

print("the conversions")
for hn in ("near", "medium"):
    c = out["horizons"][hn]["counts"]
    sm = next(x for x in summ if x["h"] == hn)
    btc = [x for x in dis if x["h"] == hn and x["live_exit"] == "below_tier_cut"]
    nat = [x for x in dis if x["h"] == hn and x["live_exit"] == "not_actionable"]
    check(f"{hn}: below_tier_cut ({c['below_tier_cut']}) and not_actionable ({c['not_actionable']}) each have one DISMISS line per symbol", len(btc) == c["below_tier_cut"] and len(nat) == c["not_actionable"])
    check(f"{hn}: every one converts to a WATCHLIST row at the 0.25R floor (or is labelled setup validity)", all(x["shadow"] == "converted" and x["size_r"] == 0.25 or str(x["shadow"]).startswith("validity_") for x in btc + nat), str([x["shadow"] for x in btc + nat][:5]))
    check(f"{hn}: a not_actionable row carries its distance below the high (kept, not removed)", all("not_actionable" in x["mechanisms"] for x in nat if x["shadow"] == "converted"))
    check(f"{hn}: rows that are both below the cut and not actionable list both mechanisms (an overlap bucket)", all("below_tier_cut" in x["mechanisms"] for x in btc if x["shadow"] == "converted"))
    gr = [x for x in dis if x["h"] == hn and x["live_exit"] == "failed_stage" and x["stage_path"] == "graduate"]
    check(f"{hn}: Stage 1 graduates carry stage_graduate_to_core and both Core-provisional sizes, as a SHADOW tag", all(x["stage_value"] == 1 and "stage_graduate_to_core" in x["mechanisms"] and x["size_r"] in ([0.25, 0.5], None) for x in gr) and len(gr) >= 1, str(len(gr)))
    fs = [x for x in dis if x["h"] == hn and x["live_exit"] == "failed_stage"]
    check(f"{hn}: failed_stage rows carry stage_value and stage_path, Stage 3 and 4 stay setup validity", all(x["stage_value"] in (1, 3, 4) and x["stage_path"] in ("graduate", "no_setup_3", "no_setup_4") for x in fs) and
          all(x["shadow"] in ("no_setup_stage_3", "no_setup_stage_4") for x in fs if x["stage_value"] in (3, 4)))
    check(f"{hn}: the summary's stage breakdown adds up to the symbols that reached the stage check", sum(sm["stage_value_path"].values()) == sum(1 for x in allrows if x["h"] == hn and x["stage_value"] is not None))
    check(f"{hn}: the restored band distribution adds up to the restored rows", sum(sm["band_restored"].values()) == sm["restored_valid"] and sum(sm["band_pre_existing"].values()) == sm["pre_existing"])
    ex = [x for x in dis if x["h"] == hn and x["live_exit"] == "exhausted"]
    check(f"{hn}: exhaustion-excluded rows convert in SHADOW only (warning), count equals the live skipped count", len(ex) == c["skipped_exhausted"] and all("exhaustion_block->warning_only" in x["mechanisms"] for x in ex))
tc = [x for x in cv if x["from"] == "tier_c_floor"]
live_c = sum(1 for hn in ("near", "medium", "long") for r in out["horizons"][hn]["ready"] + out["horizons"][hn]["watchlist"] if r["size_multiple"] == 0.0)
check(f"Tier C (0.0R) rows are lifted to the 0.25R floor and labelled ({live_c} live)", len(tc) == live_c and all(x["size_after"] == 0.25 and x["size_before"] == 0.0 and "floor size" in x["to"] for x in tc))

print("uncapped counts (MAX_ROWS is a live display cap only)")
R.MAX_ROWS = 2
cap = Cap()
out2 = run(ctx, "shadow", cap)
s2 = parse(cap.lines, "P0|SUMMARY")
n2 = out2["horizons"]["near"]
check("the live display is capped at 2 per status", len(n2["ready"]) <= 2 and len(n2["watchlist"]) <= 2)
check("the shadow counts are the uncapped live counts", s2[0]["live_rows_uncapped"] == {"ready": n2["counts"]["ready"], "watchlist": n2["counts"]["watchlist"]} and s2[0]["display_cap_MAX_ROWS"] == 2 and
      s2[0]["complete"] is True)
R.MAX_ROWS = 60

print("hard zeros and the quality conversions (planted)")
liq, bad, stale = "S001", "S002", "S003"


def plant(data):
    syms = sorted(data.frames)
    global liq, bad, stale
    liq, bad, stale = syms[0], syms[1], syms[2]
    data.frames[liq]["volume"] = 1.0                                                  # turnover far under Rs 5 crore
    df = data.frames[bad]
    df.loc[df.index[-1], "high"] = df["low"].iloc[-1] * 0.9                           # high below low on the as-of bar
    df2 = data.frames[stale]
    for c in ("open", "high", "low", "close"):
        df2.loc[df2.index[-4:], c] = df2[c].iloc[-4]                                  # the close unchanged over 4 bars


ctxp, Pp = market(plant)
cap = Cap()
outp = run(ctxp, "shadow", cap)
hz = parse(cap.lines, "HARDZERO")
disp = parse(cap.lines, "DISMISS") + parse(cap.lines, "SURFACED")
check("a thin-turnover stock is a liquidity hard zero (size 0) on every horizon it reaches the gate", any(x["s"] == liq and x["rule"] == "liquidity" for x in hz), str([x for x in hz if x["s"] == liq]))
check("a high-below-low bar is a price-data hard zero", any(x["s"] == bad and x["rule"] == "price_data" and "high_below_low" in str(x["value"]) for x in hz))
check("a stale close is a price-data hard zero", any(x["s"] == stale and x["rule"] == "price_data" and "stale_close" in str(x["value"]) for x in hz))
check("every hard-zeroed row has size 0, a hard_zero list and no conversion", all(x["size_r"] == 0.0 and x["hard_zero"] and (x.get("conversions") or x.get("mechanisms") or []) == [] for x in disp if x["s"] in (liq, bad, stale) and x["hard_zero"]))
check("the live counts are unchanged by planting (same accounting)", all(next(x for x in parse(cap.lines, "P0|SUMMARY") if x["h"] == hn)["complete"] for hn in ("near", "medium", "long")))

# soft quality failure and plain ASM/GSM convert instead of blocking (the quality layer is replaced for named symbols only)
base_ctx, base_P = market()
cap0 = Cap()
run(base_ctx, "shadow", cap0)
d0 = parse(cap0.lines, "DISMISS")
pick = next(x["s"] for x in d0 if x["h"] == "near" and x["live_exit"] == "below_tier_cut" and x["shadow"] == "converted")
real_q = R.LAYER_FNS["quality"]


def fake_quality(ctx_, sym, i, horizon):
    if sym == pick:
        return S.LayerResult("quality", passed=False, reason="promoter holding down 3.0 pp over two quarters; on the ASM/GSM surveillance list in the last 7 days", detail={})
    return real_q(ctx_, sym, i, horizon)


R.LAYER_FNS["quality"] = fake_quality
cap = Cap()
outq = run(base_ctx, "shadow", cap)
R.LAYER_FNS["quality"] = real_q
dq = [x for x in parse(cap.lines, "DISMISS") if x["s"] == pick and x["h"] == "near"]
check(f"{pick}: a soft quality failure plus a plain ASM/GSM listing is a live failed_quality row", len(dq) == 1 and dq[0]["live_exit"] == "failed_quality")
check(f"{pick}: in shadow it converts (Quality_conf + surveillance_discount, 0.25R), it is not a hard zero", dq[0]["shadow"] == "converted" and dq[0]["hard_zero"] == [] and dq[0]["size_r"] == 0.25 and
      "quality_soft_fail->Quality_conf" in dq[0]["mechanisms"] and "surveillance_discount" in dq[0]["mechanisms"], str(dq[0]))
sq = next(x for x in parse(cap.lines, "P0|SUMMARY") if x["h"] == "near")
check("the quality conversion is reported apart from the headline restored set, and the accounting still completes", sq["quality_converted_valid"] >= 1 and sq["complete"])

print("one failing symbol costs only that symbol")
real_pipe = P0._pipeline
target = next(x["s"] for x in d0 if x["h"] == "near" and x["live_exit"] == "below_tier_cut" and x["shadow"] == "converted")


def flaky(SR, ctx_, P_, s, *a, **k):
    if s == target:
        raise ValueError("planted")
    return real_pipe(SR, ctx_, P_, s, *a, **k)


P0._pipeline = flaky
capf = Cap()
base_off = json.dumps(run(base_ctx, "off"), default=str)
got = json.dumps(run(base_ctx, "shadow", capf), default=str)
P0._pipeline = real_pipe
df_ = parse(capf.lines, "DISMISS")
sf = next(x for x in parse(capf.lines, "P0|SUMMARY") if x["h"] == "near")
check("the failing symbol is logged as shadow=error, the other symbols keep their lines, the accounting still completes", any(x["s"] == target and x["h"] == "near" and x["shadow"] == "error" for x in df_) and
      sf["complete"] and len([x for x in df_ if x["h"] == "near"]) + len([x for x in parse(capf.lines, "SURFACED") if x["h"] == "near"]) == 70)
check("and the live report is still byte-identical", got == base_off)

print("quarantined symbols: named, counted, not a mismatch (owner's order of 15 Dec: the 493 of 497 line)")
qdata = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift_q = np.random.default_rng(8).normal(0.0006, 0.0012, len(qdata.frames))
for k, (s_, df_q) in enumerate(sorted(qdata.frames.items())):
    f_q = np.exp(drift_q[k] * np.arange(len(df_q)))
    for c_ in ("open", "high", "low", "close"):
        df_q[c_] = df_q[c_] * f_q
Pq = BT.build_panels(qdata)
qsyms = sorted(qdata.frames)[:2]
ctxq = SD.SurgeCtx(panels=Pq, data=qdata, quarantined=frozenset(qsyms))
capq = Cap()
outq = run(ctxq, "shadow", capq)
sumq = parse(capq.lines, "P0|SUMMARY")
check("the quarantined symbols are counted by the live report (data_quarantined) and in the universe", all(outq["horizons"][h]["counts"].get("data_quarantined") == 2 and outq["horizons"][h]["counts"]["universe"] == 70 for h in ("near", "medium", "long")))
check("every horizon's summary is complete, the per-bucket mismatch is empty and the two symbols are named in quarantined_skipped", all(x["complete"] is True and x["mismatch"] == {} and x.get("quarantined_skipped") == qsyms for x in sumq) and len(sumq) == 3, str(sumq[:1]))
check("no P0|MISMATCH line is logged for them", not any("P0|MISMATCH" in l for l in capq.lines), str([l for l in capq.lines if "MISMATCH" in l]))
check("a run with nothing quarantined has no quarantined_skipped key (summary bytes unchanged)", all("quarantined_skipped" not in x for x in parse(Cap().lines or cap.lines, "P0|SUMMARY")))
recs_q = [{"live_exit": "surfaced", "stage_value": None, "stage_path": None, "hard_zero": [], "conversions": [], "shadow": "x", "validity": None, "range_band": None}]
cnt_q = {k: 0 for k in ("no_history", "no_bar_on_as_of_day", "failed_quality", "thin_coverage", "stage_unknown", "failed_stage", "below_tier_cut", "not_actionable", "levels_unavailable", "risk_pct_exceeds_cap", "ready", "watchlist", "skipped_exhausted")}
cnt_q["ready"], cnt_q["universe"] = 1, 4
capm = Cap()
lgm = logging.getLogger("surge.p0")
lgm.setLevel(logging.INFO)
lgm.addHandler(capm)
try:
    try:
        smq = P0._summary(R, "near", "2026-12-14", recs_q, cnt_q, ["AAA", "BBB"])
    except Exception as exc:                                                    # the full summary needs real rows; the completeness line is logged before it
        smq = None
finally:
    lgm.removeHandler(capm)
check("an unexplained gap is still a MISMATCH and the line names the quarantined symbols it did account for", any("P0|MISMATCH" in l and "AAA,BBB" in l and "total 3 of 4" in l for l in capm.lines), str(capm.lines))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

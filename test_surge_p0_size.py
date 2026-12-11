"""
Tests for the D2 sizing shadow (surge_p0_size.py), 11 Dec. Synthetic only.   python test_surge_p0_size.py
Proves: the live report is byte-identical with the D2 switch off and in shadow (and across the D1 switch); off runs no sizing code; a sizing failure never reaches the live report; every live row and every
D1-converted row gets one SIZE line, uncapped; the factors follow D2 v2 (ramp 25 / 75 and the 25 / 60 variant, the RS > 80 override, the quality buckets, integrity flags, floor and cap, the four sizes).
"""
from __future__ import annotations

import json
import logging
import os
import sys
from collections import Counter
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["SURGE_V3_PHASE1"] = "shadow"            # the master decides the default: these suites test the shadow
import e2_backtest as BT
import e2_synthmarket as SM
import surge_core as S
import surge_data as SD
import surge_p0 as P0
import surge_p0_size as SZ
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


def market(fund=False):
    data = SM.make_market(n_stocks=70, n_days=760, seed=21)
    drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
    for k, (s, df) in enumerate(sorted(data.frames.items())):
        f = np.exp(drift[k] * np.arange(len(df)))
        for c in ("open", "high", "low", "close"):
            df[c] = df[c] * f
    P = BT.build_panels(data)
    ctx = SD.SurgeCtx(panels=P, data=data)
    if fund:
        ends = [date(2021, 3, 31) + timedelta(days=91 * k) for k in range(10)]            # ten quarters, the last (2023-06-23) filed before the 2023-12-01 as-of day
        for k, s in enumerate(sorted(data.frames)):
            declining = k % 3 == 0
            rows = []
            for q, e in enumerate(ends):
                grow = (1.0 + 0.04 * q) if not declining or q < 7 else (1.0 + 0.04 * 6) * (1.0 - 0.08 * (q - 6))
                rows.append((e, {"period_end": e, "revenue": 100.0 * grow, "pat": 10.0 * grow, "ebitda": 20.0 * grow, "opm_pct": 20.0, "operating_cashflow": 5.0}))
            ctx.fund[s] = S.AsOf(rows)
    return ctx, P


def run(ctx, d1, d2, cap=None):
    P0.MODE, SZ.MODE = d1, d2
    lg = logging.getLogger("surge.p0")
    lg.setLevel(logging.INFO)
    if cap is not None:
        lg.addHandler(cap)
    try:
        return R.compute(ctx)
    finally:
        if cap is not None:
            lg.removeHandler(cap)
        P0.MODE, SZ.MODE = "shadow", "shadow"


def parse(lines, kind):
    key = f"SURGE|{kind}|"
    return [json.loads(l[len(key):]) for l in lines if l.startswith(key)]


print("the factor functions")
check("regime ramp: 0.5 at 25 and below, 1.0 at 75 and above, 0.75 at 50", SZ.ramp(10, 25, 75) == 0.5 and SZ.ramp(25, 25, 75) == 0.5 and SZ.ramp(75, 25, 75) == 1.0 and SZ.ramp(99, 25, 75) == 1.0 and
      abs(SZ.ramp(50, 25, 75) - 0.75) < 1e-9 and SZ.ramp(None, 25, 75) is None and SZ.ramp(float("nan"), 25, 75) is None)
check("the 25 / 60 sensitivity ramp reaches 1.0 at 60 and diverges from 25 / 75 between 25 and 75", SZ.ramp(60, 25, 60) == 1.0 and SZ.ramp(60, 25, 75) < 1.0 and abs(SZ.ramp(50, 25, 60) - (0.5 + 0.5 * 25 / 35)) < 1e-9)
check("Regime_mult: scored uses the ramp; unscored (coverage below the layer minimum) is neutral 0.75 and flagged", SZ.regime_mult(50, True)[0] == 0.75 and SZ.regime_mult(80, True)[0] == 1.0 and
      SZ.regime_mult(50, False) == (0.75, {"raw": 50.0, "flag": "regime_unscored"}) and SZ.regime_mult(None, True)[0] == 0.75)
check("Sector_mult: best sector 1.0, worst 0.5, middle 0.75", SZ.sector_mult(100, 10)[0] == 1.0 and SZ.sector_mult(0, 10)[0] == 0.5 and abs(SZ.sector_mult(50, 10)[0] - 0.75) < 1e-9)
check("RS > 80 is a full override to 1.0 (not a floor); exactly 80 is not an override", SZ.sector_mult(0, 81) == (1.0, {"rank_score": 0, "rs_universe": 81.0, "rs_override": True}) and SZ.sector_mult(0, 80)[0] == 0.5 and
      SZ.sector_mult(0, 99)[0] == 1.0)
check("an unknown sector rank is neutral 0.75 and flagged, not a block", SZ.sector_mult(None, 10)[0] == 0.75 and SZ.sector_mult(None, 10)[1]["flag"] == "sector_unknown")
table = {(12, 0): (1.0, "full_pass"), (8, 0): (1.0, "full_pass"), (8, 1): (0.5, "full_1fail"), (12, 2): (0.25, "full_2plus_fail"), (8, 5): (0.25, "full_2plus_fail"),
         (7, 0): (0.5, "thin_pass"), (3, 0): (0.5, "thin_pass"), (7, 1): (0.25, "thin_fail"), (3, 4): (0.25, "thin_fail")}
check("Quality_conf is the owner's lookup table (full/all pass 1.0, full/1 fail 0.5, full/2+ fail 0.25, thin/all pass 0.5, thin/1+ fail 0.25)", all((SZ.quality_conf(q, f)[0], SZ.quality_conf(q, f)[1]["bucket"]) == v for (q, f), v in table.items()))
check("thin data with many failed checks is 0.25, not a cascade (thin + 2 failed is not 0.125); never below 0.25 or above 1.0", SZ.quality_conf(5, 2)[0] == 0.25 and SZ.quality_conf(5, 9)[0] == 0.25 and
      all(0.25 <= SZ.quality_conf(q, f)[0] <= 1.0 for q in (0, 5, 8, 20) for f in range(0, 6)))
check("no quarterly results is thin data (0 quarters), flagged: 0.5 when nothing fails, 0.25 when a check fails", SZ.quality_conf(0, 0) == (0.5, {"bucket": "thin_pass", "thin": True, "quarters": 0, "failed": 0, "no_quarterly_results": True}) and
      SZ.quality_conf(None, 0)[0] == 0.5 and SZ.quality_conf(3, 0, no_results=True)[0] == 0.5 and SZ.quality_conf(None, 1)[0] == 0.25)
check("the reason carries the bucket, thinness and the failed-check count separately", SZ.quality_conf(5, 1)[1] == {"bucket": "thin_fail", "thin": True, "quarters": 5, "failed": 1, "no_quarterly_results": False} and SZ.quality_conf(8, 0)[1]["thin"] is False)

class B:
    def __init__(self, n=60):
        self.c = np.linspace(100, 120, n)
        self.v = np.full(n, 1e6)


deliv_ok = np.full(60, 50.0)
check("clean bars with delivery present have no integrity flag (1.0)", SZ.integrity_flags(B(), 59, deliv_ok) == [] and SZ.integrity_conf([]) == 1.0)
check("no delivery series, or no value on the day, is the delivery flag", SZ.integrity_flags(B(), 59, None) == ["delivery_missing"] and SZ.integrity_flags(B(), 59, np.where(np.arange(60) == 59, np.nan, 50.0)) == ["delivery_missing"])
bz = B()
bz.v[40] = 0.0
check("a zero-volume session in the last 20 is a flag; the as-of bar itself is not (that is a D1 hard zero)", "zero_volume_last_20" in SZ.integrity_flags(bz, 59, deliv_ok) and
      "zero_volume_last_20" not in SZ.integrity_flags(bz, 40, deliv_ok))
bs = B()
bs.c[45:50] = bs.c[45]
check("a stale close in the last 20 is a flag", "stale_close_last_20" in SZ.integrity_flags(bs, 59, deliv_ok))
bj = B()
bj.c[50:] = bj.c[50:] * 0.5
b25, b15 = B(), B()
b25.c[50:] = b25.c[50:] * 1.25
b15.c[50:] = b15.c[50:] * 1.15
check("the suspected-jump threshold is 20% (owner's ruling): a 50% and a 25% one-day move are flagged, a 15% move is not", SZ.JUMP_PCT == 20.0 and "suspected_unadjusted_jump" in SZ.integrity_flags(bj, 59, deliv_ok) and
      "suspected_unadjusted_jump" in SZ.integrity_flags(b25, 59, deliv_ok) and "suspected_unadjusted_jump" not in SZ.integrity_flags(b15, 59, deliv_ok))
check("integrity buckets: 0 flags 1.0, 1 flag 0.5, 2+ flags 0.25", [SZ.integrity_conf(f) for f in ([], ["a"], ["a", "b"], ["a", "b", "c"])] == [1.0, 0.5, 0.25, 0.25])
c1 = SZ.combine(0.5, 0.75, 0.75, 1.0)
check("the product is floored at 0.25R (floor_binding), capped at 1.0R, and never multiplies the tier score", c1["raw"] == 0.2812 and c1["size"] == 0.2812 and not c1["floor_binding"] and
      SZ.combine(0.25, 0.5, 0.5, 0.5)["size"] == 0.25 and SZ.combine(0.25, 0.5, 0.5, 0.5)["floor_binding"] is True and SZ.combine(1, 1, 1, 1)["size"] == 1.0 and
      SZ.combine(1, 1, 1, 1, range_mult=0.25)["size"] == 0.25 and SZ.combine(1, 1, 1, 1, range_mult=0.25)["floor_binding"] is False)
import surge_v3 as V3
check("with SURGE_V3_PHASE1=shadow the D2 switch defaults to shadow; master unset -> off", SZ.MODE == "shadow" and V3.log_only(V3.resolve("sizingv2", {})) == "off")

print("the live report is byte-identical (D2 off / shadow x D1 off / shadow)")
ctx, P = market()
base = json.dumps(run(ctx, "off", "off"), default=str)
for d1 in ("off", "shadow"):
    for d2 in ("off", "shadow"):
        got = json.dumps(run(ctx, d1, d2), default=str)
        check(f"D1 {d1}, D2 {d2}: report JSON equals the all-off report ({len(got)} bytes)", got == base)
orig = SZ._shadow_horizon
SZ._shadow_horizon = lambda *a, **k: (_ for _ in ()).throw(AssertionError("sizing code ran with the switch off"))
try:
    run(ctx, "shadow", "off")
    ran = False
except AssertionError:
    ran = True
check("with the D2 switch off no sizing code runs", not ran)
SZ._shadow_horizon = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
capb = Cap()
try:
    broken = json.dumps(run(ctx, "shadow", "shadow", capb), default=str)
    raised = False
except Exception:
    raised = True
SZ._shadow_horizon = orig
check("a sizing failure never reaches the live report (same bytes, no exception)", not raised and broken == base)

print("one SIZE line per row, uncapped, with every factor and the comparators")
R.MAX_ROWS = 2
cap = Cap()
out = run(ctx, "shadow", "shadow", cap)
R.MAX_ROWS = 60
sz, ssum = parse(cap.lines, "SIZE"), parse(cap.lines, "P0|SIZESUMMARY")
check("a size summary per horizon", [x["h"] for x in ssum] == ["near", "medium", "long"])
d1l = parse(cap.lines, "DISMISS")
for hn in ("near", "medium"):
    c = out["horizons"][hn]["counts"]
    mine = [x for x in sz if x["h"] == hn]
    surf = [x for x in mine if x["kind"] == "surfaced"]
    exh = [x for x in mine if x["kind"] == "exhausted"]
    conv = [x for x in mine if x["kind"] == "d1_converted"]
    check(f"{hn}: one line per live row ({c['ready'] + c['watchlist']}), uncapped though the display shows at most 2", len(surf) == c["ready"] + c["watchlist"] and len(out["horizons"][hn]["watchlist"]) <= 2)
    check(f"{hn}: one line per exhaustion-removed live row ({c['skipped_exhausted']}) and one per D1-converted row", len(exh) == c["skipped_exhausted"] and
          len(conv) == sum(1 for x in d1l if x["h"] == hn and x["shadow"] == "converted" and x["live_exit"] != "surfaced" and x["live_exit"] != "exhausted"))
    check(f"{hn}: each row appears once", len({x['s'] for x in mine}) == len(mine))
allr = [x for x in sz]
check("every size sits between the 0.25R floor and the 1.0R cap", all(0.25 <= x[k] <= 1.0 for x in allr for k in SZ.SIZE_KEYS))
check("floor_binding is true exactly when the raw product is under 0.25R", all(x["floor_binding"] == (x["raw"] < 0.25) for x in allr))
check("the Quality_conf = 1.0 variant is never smaller than the primary, the 25 / 60 regime variant never smaller than 25 / 75", all(x["size_v2_q1"] >= x["size_v2"] - 1e-9 and x["size_v2_r60"] >= x["size_v2"] - 1e-9 for x in allr))
check("the range variant never exceeds the primary when the range multiplier is at most 1", all(x["size_v2_range"] <= x["size_v2"] + 1e-9 for x in allr if (x["range_mult"] or 1.0) <= 1.0))
check("the live comparators are logged and live_equiv is their product where all three are non-zero", all((x["live_equiv"] is None) or abs(x["live_equiv"] - x["live"]["size_multiple"] * x["live"]["range_size_multiplier"] * x["live"]["regime_size_mult"]) < 1e-3 for x in allr))
check("Tier C, exhaustion-excluded and unsurfaced rows say they are not comparable", all(x["live_equiv"] is None and x["live_equiv_not_comparable"] for x in allr if x["kind"] in ("exhausted", "d1_converted") or x["live"]["size_multiple"] == 0.0))
check("EVERY SIZE line and summary says live_equiv_constructed: true with the owner's note", all(x["live_equiv_constructed"] is True and x["live_equiv_note"] == "product of three live numbers; live never multiplies them" for x in allr) and
      all(x["live_equiv_constructed"] is True and x["live_equiv_note"] == SZ.LIVE_EQUIV_NOTE for x in ssum))
check("Portfolio_mult is 1.0 and says not_wired (D3); the corporate-action gap is named on every row", all(x["portfolio_mult"] == 1.0 and "D3" in x["portfolio_note"] and x["corp_action"] == "corp_action_unverified" for x in allr))
check("the regime factor follows the ramp of the regime score, with the live step beside it", all(abs(x["regime_mult"] - (SZ.NEUTRAL if x["regime_reason"].get("flag") else SZ.ramp(x["regime_reason"]["raw"], 25, 75))) < 1e-3 and x["regime_step_live"] in ("risk_off", "neutral", "risk_on", None) for x in allr))
check("Core-provisional graduates carry both provisional sizes beside the formula", all(x["core_provisional"] == [0.25, 0.5] for x in allr if x["kind"] == "d1_converted" and "stage_graduate_to_core" in x["mechanisms"]) and
      any("stage_graduate_to_core" in x["mechanisms"] for x in allr if x["kind"] == "d1_converted"))
check("with no fundamentals in the data every row is thin data (bucket thin_pass, 0.5), flagged no_quarterly_results, and the summary names Quality_conf constant", all(x["quality_conf"] == 0.5 and x["quality_reason"]["bucket"] == "thin_pass" and
      x["quality_reason"]["no_quarterly_results"] for x in allr) and all("quality_conf" in s["constant_factors"] for s in ssum if s["rows"]) and all(s["quality_buckets"] == {"thin_pass": s["rows"]} for s in ssum if s["rows"]))

print("with eight or more quarters of fundamentals Quality_conf can reach 1.0 (planted)")
ctxf, Pf = market(fund=True)
capf = Cap()
run(ctxf, "shadow", "shadow", capf)
szf = parse(capf.lines, "SIZE")
good = [x for x in szf if x["quality_reason"].get("quarters") == 10 and not x["quality_reason"]["decline_penalty"]]
bad = [x for x in szf if x["quality_reason"]["decline_penalty"]]
check("ten published quarters and no decline = Quality_conf 1.0 (full_pass)", len(good) > 0 and all(x["quality_conf"] == 1.0 and x["quality_reason"]["bucket"] == "full_pass" for x in good), str(len(good)))
check("the decline penalty (revenue and profit falling two quarters) is one failed check: Quality_conf 0.5", len(bad) > 0 and all(x["quality_conf"] == 0.5 and x["quality_reason"]["failed"] == 1 and x["quality_reason"]["bucket"] == "full_1fail" for x in bad), str(len(bad)))
check("the Quality_conf = 1.0 variant equals the primary where quality is already 1.0", all(abs(x["size_v2_q1"] - x["size_v2"]) < 1e-9 for x in good))
check("Quality_conf now varies, so the summary no longer lists it as constant", all("quality_conf" not in s["constant_factors"] for s in parse(capf.lines, "P0|SIZESUMMARY") if len(s["quality_conf"]) > 1))

print("one failing row costs only that row")
real = SZ._size_row
tgt = next(x["s"] for x in sz if x["h"] == "near" and x["kind"] == "surfaced")


def flaky(ctx_, hn, i, day, d, s, *a, **k):
    if s == tgt and hn == "near":
        raise ValueError("planted")
    return real(ctx_, hn, i, day, d, s, *a, **k)


SZ._size_row = flaky
capx = Cap()
gotx = json.dumps(run(ctx, "shadow", "shadow", capx), default=str)
SZ._size_row = real
szx = parse(capx.lines, "SIZE")
check("the failing row has no SIZE line, every other row keeps one, and the live report is byte-identical", gotx == base and not any(x["s"] == tgt and x["h"] == "near" for x in szx) and
      len([x for x in szx if x["h"] == "near"]) == len([x for x in sz if x["h"] == "near"]) - 1)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

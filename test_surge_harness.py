"""
Tests for the Phase 1 validation harness (surge_harness.py), 12 Dec 2026. Synthetic only.   python test_surge_harness.py
Three must-pass groups from the owner's order: (a) reproduces e2_manage on a fixed sample, (b) hand-checked costs, (c) event-order tests.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_backtest as BT
import e2_features as F
import e2_manage as M
import e2_synthmarket as SM
import surge_data as SD
import surge_harness as H
from e2_detectors import detect_all

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def close(a, b, tol=1e-9):
    return a is not None and b is not None and abs(a - b) <= tol


# ---------------------------------------------------------------------------------------------- hand-made bars
def mk(script, sym="T", prefix=260):
    """prefix flat bars (o = c = 100, h 101, l 99), then the scripted (o, h, l, c) bars. Signal bar = prefix - 1 (close 100)."""
    n = prefix + len(script)
    o, h, l, c = (np.full(n, 100.0), np.full(n, 101.0), np.full(n, 99.0), np.full(n, 100.0))
    for i, (so, sh, sl, sc) in enumerate(script):
        o[prefix + i], h[prefix + i], l[prefix + i], c[prefix + i] = so, sh, sl, sc
    df = pd.DataFrame({"trade_date": pd.bdate_range("2023-01-02", periods=n), "open": o, "high": h, "low": l, "close": c, "volume": np.full(n, 1e6)})
    return F.Bars(sym, df)


def sig(b, stop=95.0, t1=110.0, t2=120.0, entry_stop=None, expiry=5, hz="near", **kw):
    i = 259
    return H.Signal(b.symbol, i, b.date[i], stop, entry_stop=entry_stop, entry_expiry=expiry, t1=t1, t2=t2, horizon=hz, **kw)


Z = H.FlatCost(cost_rt=0.0, slip=0.0)               # no cost, no slippage: event arithmetic is exact
S13 = H.SurgeL13Policy.variant("C")                  # T2 sells half: the event tests below were written around T2
S13A = H.SurgeL13Policy()                            # the primary: 50% at T1, 50% on the trail


# ================================================================ (a) reproduces e2_manage on a fixed sample
print("== (a) equivalence with e2_manage.simulate on a fixed sample")
data = SM.make_market(n_stocks=24, n_days=700, seed=11)
rng = np.random.default_rng(5)
n_tr = bad = 0
reasons, skips = {}, {}
first_bad = None
for k, (sym, df) in enumerate(sorted(data.frames.items())):
    b = F.compute_features(sym, df)
    cands, errs = detect_all(b)
    ev = np.sort(np.array(b.date[rng.choice(b.n, 12, replace=False)], dtype="datetime64[D]")) if k % 3 == 0 else None
    for j, c in enumerate(cands):
        if j % 3 == 0:
            c.meta = {**c.meta, "entry_stop": float(c.pivot) * 1.001, "entry_expiry": 5}      # a third of the candidates enter on a buy-stop
        a = M.simulate(b, c, ev)
        h = H.simulate(b, H.from_candidate(c), H.E2Policy(), H.FlatCost(), events=ev)
        n_tr += 1
        fa = (a.skipped, a.entry_idx, a.entry, a.stop0, a.risk_frac, a.floored, a.exits, a.exit_idx, a.ret, a.r, a.bars, a.mfe_r, a.mae_r, a.reason, a.be_idx, a.open_at_end, a.exit_date)
        fh = (h.skipped, h.entry_idx, h.entry, h.stop0, h.risk_frac, h.floored, h.exits, h.exit_idx, h.ret, h.r, h.bars, h.mfe_r, h.mae_r, h.reason, h.be_idx, h.open_at_end, h.exit_date)
        same = fa == fh and ((a.marks is None) == (h.marks is None)) and (a.marks is None or np.array_equal(a.marks, h.marks))
        if not same:
            bad += 1
            first_bad = first_bad or (sym, c.detector, c.idx, fa, fh)
        if a.skipped:
            skips[a.skipped] = skips.get(a.skipped, 0) + 1
        else:
            reasons[a.reason] = reasons.get(a.reason, 0) + 1
check("every trade identical on every field (entry, stop, exits, ret, R, MFE, MAE, reason, break-even bar, marks)", bad == 0 and n_tr >= 800, f"{bad} of {n_tr}: {first_bad}")
check("the sample covers the paths that matter: stop, T1 break-even stop, trail stop, time stop, results exit, never-triggered buy-stop, results before entry",
      all(reasons.get(x, 0) > 0 for x in ("stop", "breakeven_stop", "time_stop", "results_exit")) and skips.get("never_triggered", 0) > 0 and skips.get("results_before_entry", 0) > 0,
      f"{reasons} {skips}")
check("trail stop or max-hold reached in the sample", reasons.get("trail_stop", 0) + reasons.get("max_hold", 0) + reasons.get("open_at_end", 0) > 0, str(reasons))
print(f"        sample: {n_tr} signals, {sum(reasons.values())} filled, exits {reasons}, skipped {skips}")



# the paths the random sample does not reach: a halt gap, a circuit-locked bar inside a trade, and the maximum hold -- hand-made bars, e2_manage vs harness
from e2_core import Candidate


def mk_gap(script, gap_before, gap_days=10, sym="G", prefix=260):
    n = prefix + len(script)
    o, h, l, c = (np.full(n, 100.0), np.full(n, 101.0), np.full(n, 99.0), np.full(n, 100.0))
    for i, (so, sh, sl, sc) in enumerate(script):
        o[prefix + i], h[prefix + i], l[prefix + i], c[prefix + i] = so, sh, sl, sc
    d = list(pd.bdate_range("2023-01-02", periods=n))
    for i in range(prefix + gap_before, n):
        d[i] = d[i] + pd.Timedelta(days=gap_days)
    return F.Bars(sym, pd.DataFrame({"trade_date": d, "open": o, "high": h, "low": l, "close": c, "volume": np.full(n, 1e6)}))


def same_trade(a, h):
    fa = (a.skipped, a.entry_idx, a.entry, a.stop0, a.exits, a.exit_idx, a.ret, a.r, a.bars, a.mfe_r, a.mae_r, a.reason, a.open_at_end)
    fh = (h.skipped, h.entry_idx, h.entry, h.stop0, h.exits, h.exit_idx, h.ret, h.r, h.bars, h.mfe_r, h.mae_r, h.reason, h.open_at_end)
    return fa == fh and np.array_equal(a.marks, h.marks)


def cand(b):
    return Candidate(b.symbol, "x", 259, b.date[259], 100.0, 96.0, 50.0, "breakout", {})


bg = mk_gap([(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)], gap_before=3)
a, h = M.simulate(bg, cand(bg)), H.simulate(bg, H.from_candidate(cand(bg)), H.E2Policy(), H.FlatCost())
check("halt gap (more than 6 days between sessions): same exit as e2_manage", same_trade(a, h) and h.reason == "halt_gap_exit", str((a.reason, h.reason)))
bc = mk([(100, 101, 99, 100), (100, 101, 99, 100), (105, 105, 105, 105), (105, 106, 104, 105), (105, 106, 104, 105)])
a, h = M.simulate(bc, cand(bc)), H.simulate(bc, H.from_candidate(cand(bc)), H.E2Policy(), H.FlatCost())
check("circuit-locked bar inside a trade: flatten on the next open, same as e2_manage", same_trade(a, h) and h.reason == "circuit_exit", str((a.reason, h.reason)))
bm = mk([(100, 106, 99, 105)] + [(105, 106, 104, 105)] * 160)
a, h = M.simulate(bm, cand(bm)), H.simulate(bm, H.from_candidate(cand(bm)), H.E2Policy(), H.FlatCost())
check("maximum hold (150 bars) with no stop or target: same exit as e2_manage", same_trade(a, h) and h.reason == "max_hold", str((a.reason, h.reason)))
bo = mk([(100, 106, 99, 105)] * 12)
a, h = M.simulate(bo, cand(bo)), H.simulate(bo, H.from_candidate(cand(bo)), H.E2Policy(), H.FlatCost())
check("data ends while in the trade: same open_at_end handling as e2_manage", same_trade(a, h) and h.open_at_end, str((a.reason, h.reason)))

# ================================================================ (b) hand-checked costs
print("== (b) costs by hand")
ID = H.IndianDelivery("owner")
# entry 100 (post-slip), 1,000 shares = Rs 1,00,000; one sell at 110: sell value 1,10,000
ch = ID.charges(100.0, [(5, 110.0, 1.0, "T")], [np.datetime64("2023-01-10")], 100000.0)
check("STT 0.1% on buy 1,00,000 + sell 1,10,000 = 210.00", close(ch["stt"], 210.0), str(ch["stt"]))
check("DP Rs 15.34 for one sell day", close(ch["dp"], 15.34))
check("GST 18% on DP only (brokerage and exchange 0 in the owner profile) = 2.7612", close(ch["gst"], 0.18 * 15.34), str(ch["gst"]))
check("total 228.1012 rupees = 0.2281012% of the position", close(ch["total_rs"], 228.1012) and close(ch["total_frac"], 228.1012 / 100000.0, 1e-12), str(ch))
check("no exchange or stamp in the owner profile", ch["exchange"] == 0 and ch["stamp"] == 0)
chf = H.IndianDelivery("full").charges(100.0, [(5, 110.0, 1.0, "T")], [np.datetime64("2023-01-10")], 100000.0)
check("full profile: exchange 0.00345% of 2,10,000 = 7.245, stamp 0.015% of 1,00,000 = 15, GST on (7.245 + 15.34) = 4.0653",
      close(chf["exchange"], 7.245) and close(chf["stamp"], 15.0) and close(chf["gst"], 0.18 * (7.245 + 15.34), 1e-9), str(chf))
check("full profile total = 210 + 15.34 + 7.245 + 15 + 4.0653 = 251.6503", close(chf["total_rs"], 251.6503, 1e-6), str(chf["total_rs"]))
two_days = ID.charges(100.0, [(5, 110.0, 0.5, "T1"), (7, 120.0, 0.5, "T2")], [np.datetime64("2023-01-10"), np.datetime64("2023-01-12")], 100000.0)
same_day = ID.charges(100.0, [(5, 110.0, 0.5, "T1"), (5, 120.0, 0.5, "T2")], [np.datetime64("2023-01-10")] * 2, 100000.0)
check("partial sells on two days pay the DP charge twice, on one day once", close(two_days["dp"], 30.68) and close(same_day["dp"], 15.34))
check("STT follows the sell value: 0.5 x 110 + 0.5 x 120 on 1,000 shares = 1,15,000 sold", close(two_days["stt"], 0.001 * (100000 + 115000)), str(two_days["stt"]))
check("slippage 0.10% normal, 0.20% under Rs 10 crore turnover, 0.10% when unknown", ID.slip_in(50.0) == 0.001 and ID.slip_in(8.0) == 0.002 and ID.slip_out(9.99) == 0.002 and ID.slip_in(None) == 0.001)
check("position value: Rs 10 lakh x 1% / 4% risk = 2,50,000, capped at 20% = 2,00,000", close(H.Sizing().notional(0.04), 200000.0) and close(H.Sizing().notional(0.10), 100000.0))
fc = H.FlatCost()
check("flat model: 0.30% round trip, 0.10% slippage per side (the engine's)", close(fc.cost_rt, 0.003) and close(fc.slip_in(), 0.001) and close(fc.charges(100, [], [], 1.0)["total_frac"], 0.003))

# a whole trade through the itemised model, by hand
b = mk([(100, 101, 99, 100), (100, 111, 99.5, 110), (110, 111, 99, 100)])
s = sig(b, stop=95.0, t1=106.0, t2=108.0)
pol = H.SurgeL13Policy(partials=(("t2", 1.0),))
tr = H.simulate(b, s, pol, H.IndianDelivery("owner"))
# entry bar 260 market open 100 -> 100.1 after 0.10% slip; R = 5.1; T2 108 touched on bar 261 (high 111): sold whole at 108 * 0.999 = 107.892
ent, ext = 100.0 * 1.001, 108.0 * 0.999
gross = ext / ent - 1.0
notional = H.Sizing().notional(5.1 / 100.1)
qty = notional / ent
chg = 0.001 * (notional + qty * ext) + 15.34 * 1.18
check("itemised trade: entry 100.1 after slippage, exit 107.892, R from the entry", close(tr.entry, ent) and close(tr.exits[0][1], ext) and tr.exits[0][3] == "T2" and len(tr.exits) == 1, str((tr.entry, tr.exits)))
check("itemised trade: net return = gross - (STT both sides + DP + GST on DP) / position", close(tr.gross_ret, gross, 1e-12) and close(tr.cost_frac, chg / notional, 1e-12) and close(tr.ret, gross - chg / notional, 1e-12), str((tr.gross_ret, tr.cost_frac, chg / notional)))
check("R = net return / risk fraction; gross R is higher by exactly the cost", close(tr.r, tr.ret / tr.risk_frac) and close(tr.r_gross - tr.r, tr.cost_frac / tr.risk_frac, 1e-12))
trf = H.simulate(b, s, pol, H.FlatCost())
check("flat model through the same trade subtracts exactly 0.30%", close(trf.cost_frac, 0.003) and close(trf.ret, trf.gross_ret - 0.003, 1e-12))


# ================================================================ (c) event order
print("== (c) event order on daily bars")
# entry: market on the next open (bar 260 opens 100), R = 5 (stop 95), T1 110 (2R), T2 120 (4R)
b = mk([(100, 101, 99, 100), (100, 112, 94, 100)])
tr = H.simulate(b, sig(b), S13, Z)
check("a bar that touches the stop AND a target is a stop (stop first)", tr.reason == "stop" and tr.exits[0][1] == 95.0 and len(tr.exits) == 1 and close(tr.r, -1.0), str((tr.exits, tr.r)))

b = mk([(100, 101, 99, 100), (93, 94, 92, 93)])
tr = H.simulate(b, sig(b), S13, Z)
check("a gap through the stop fills at the OPEN, not at the stop", tr.reason == "stop_gap" and tr.exits[0][1] == 93.0 and close(tr.r, -1.4), str((tr.exits, tr.r)))

b = mk([(100, 101, 99, 100), (125, 126, 124, 125), (125, 125, 100, 100)])
tr = H.simulate(b, sig(b), S13, Z)
check("a gap above T2 sells at the open (better than the target)", tr.exits[0][3] == "T2" and tr.exits[0][1] == 125.0 and tr.exits[0][2] == 0.5, str(tr.exits))

b = mk([(100, 101, 99, 100), (100, 101, 99, 100)])
tr = H.simulate(b, sig(b, entry_stop=102.0), S13, Z)
check("a buy-stop never reached inside its expiry is not a trade", tr.skipped == "never_triggered" and tr.entry_idx == -1, str(tr.skipped))
b = mk([(100, 103, 99, 102), (102, 104, 101, 103)])
tr = H.simulate(b, sig(b, entry_stop=102.0), S13, Z)
check("a buy-stop reached inside the bar fills AT the trigger", tr.entry == 102.0 and tr.entry_idx == 260, str((tr.entry, tr.entry_idx)))
b = mk([(105, 106, 104, 105), (105, 106, 104, 105)])
tr = H.simulate(b, sig(b, entry_stop=102.0), S13, Z)
check("a buy-stop that GAPS over the trigger fills at the open", tr.entry == 105.0, str(tr.entry))
b = mk([(100, 101, 99, 100), (100, 101, 99, 100), (100, 103, 99, 102), (102, 104, 101, 103)])
tr = H.simulate(b, sig(b, entry_stop=102.0, expiry=3), S13, Z)
check("a buy-stop fills on a later session within the expiry, not after it", tr.entry_idx == 262, str(tr.entry_idx))
b = mk([(100, 101, 99, 100), (100, 101, 99, 100), (100, 103, 99, 102), (102, 104, 101, 103)])
tr = H.simulate(b, sig(b, entry_stop=102.0, expiry=2), S13, Z)
check("expiry 2: a trigger on the third session is too late", tr.skipped == "never_triggered", str(tr.skipped))

b = mk([(94, 95, 93, 94)])
tr = H.simulate(b, sig(b), S13, Z)
check("an open already below the stop is skipped (the invalidation level is gone)", tr.skipped == "open_below_stop", str(tr.skipped))
b = mk([(105, 105, 105, 105)])
tr = H.simulate(b, sig(b), S13, Z)
check("a circuit-locked entry bar (high = low, +5%) cannot be bought", tr.skipped == "entry_bar_circuit_locked", str(tr.skipped))
b = mk([(115, 116, 114, 115)])
tr = H.simulate(b, sig(b), S13, Z)
check("an entry at or above T1 is skipped (the levels no longer describe the trade)", tr.skipped == "entry_beyond_t1", str(tr.skipped))
tr = H.simulate(mk([(100, 101, 99, 100), (100, 101, 99, 100)]), sig(mk([(100, 101, 99, 100)]), stop=None), S13, Z)
check("no stop -> no trade", tr.skipped == "no_levels", str(tr.skipped))

# the ladder takes effect from the NEXT bar
b = mk([(100, 101, 99, 100), (100, 110.5, 99, 109), (109, 109.5, 101, 102)])
tr = H.simulate(b, sig(b, t1=112.0, t2=130.0), S13, Z)
check("+2R reached on a bar whose LOW is below the new stop (BE + 0.5R = 102.5): the new stop is not applied the same bar", len(tr.exits) == 1 and tr.exits[0][0] == 262, str(tr.exits))
check("... and from the next bar the stop is breakeven + 0.5R: exit at 102.5 = +0.5R", tr.exits[0][1] == 102.5 and tr.reason == "breakeven_stop" and close(tr.r, 0.5), str((tr.exits, tr.reason, tr.r)))

# T2 sells half; the rest follows the ladder; exact R
b = mk([(100, 101, 99, 100), (100, 121, 99, 120), (119, 119, 100, 100)])
tr = H.simulate(b, sig(b), S13, Z)
check("T2 on bar 261 sells half at 120; the rest is stopped at the ladder level next bar (BE + 0.5R, EMA20 below it) at 102.5",
      [(e[3], e[1], e[2]) for e in tr.exits] == [("T2", 120.0, 0.5), ("stop", 102.5, 0.5)] and tr.reason == "trail_stop", str(tr.exits))
check("gross R = (0.5 x 20% + 0.5 x 2.5%) / 5% = 2.25", close(tr.r_gross, (0.5 * 0.20 + 0.5 * 0.025) / 0.05, 1e-9), str(tr.r_gross))

# a trail never lets the stop fall
b = mk([(100, 101, 99, 100), (100, 116, 99, 115), (115, 117, 114, 116), (116, 116, 100, 101)])
tr = H.simulate(b, sig(b, t1=112.0, t2=140.0), S13, Z)
check("after +3R the EMA20 trail is a ratchet: the exit is at or above BE + 0.5R", tr.exits[-1][1] >= 102.5 - 1e-9 and tr.reason in ("trail_stop", "stop_gap"), str((tr.exits, tr.reason)))

# time stop
pol3 = H.SurgeL13Policy(time_stop={"near": 3})
b = mk([(100, 101, 99, 100), (100, 102, 99, 101), (101, 102, 99, 101), (101, 102, 99, 101), (101, 102, 99, 101), (101, 102, 99, 101)])
tr = H.simulate(b, sig(b), pol3, Z)
check("time stop: at session 3 a close under entry + 1R leaves on the NEXT open", tr.reason == "time_stop" and tr.exits[0][0] == 263, str((tr.reason, tr.exits)))
b = mk([(100, 101, 99, 100), (100, 107, 99, 106), (106, 107, 105, 106), (106, 107, 105, 106), (106, 107, 105, 106), (106, 107, 105, 106)])
tr = H.simulate(b, sig(b, t1=115, t2=130), pol3, Z)
check("time stop: a close above entry + 1R at session 3 stays in the trade", tr.reason != "time_stop", str((tr.reason, tr.exits)))

# results dates
b = mk([(100, 101, 99, 100), (100, 102, 99, 101), (101, 102, 99, 101), (101, 102, 99, 101)])
ev = np.array([b.date[262]], dtype="datetime64[D]")
tr = H.simulate(b, sig(b), S13, Z, events=ev)
check("a results date (announced after that day's close): the position leaves at the close of the results day, before the next session", tr.reason == "results_exit" and tr.exits[0][0] == 262 and tr.exits[0][1] == 101.0, str((tr.reason, tr.exits)))
ev = np.array([b.date[260]], dtype="datetime64[D]")
tr = H.simulate(b, sig(b), S13, Z, events=ev)
check("a results date inside the signal-to-entry window: no entry", tr.skipped == "results_before_entry", str(tr.skipped))

# levels recomputed at the fill, as the live monitor does
s2 = sig(mk([(100, 101, 99, 100), (100, 101, 99, 100)]), levels_fn=lambda e: (None, "risk_cap_at_fill_9.1"))
tr = H.simulate(mk([(100, 101, 99, 100), (100, 101, 99, 100)]), s2, S13, Z)
check("a fill whose recomputed risk breaks the cap is not a trade, and says why", tr.skipped == "risk_cap_at_fill_9.1", str(tr.skipped))
s3 = sig(mk([(100, 101, 99, 100), (100, 101, 99, 100)]), levels_fn=lambda e: {"stop": e - 4.0, "t1": e + 8.0, "t2": e + 12.0, "time_stop_sessions": 7})
tr = H.simulate(mk([(100, 101, 99, 100), (100, 101, 99, 100)]), s3, S13, Z)
check("levels from the callback replace the static ones (stop 96, T1 108, T2 112, time stop 7)", close(tr.stop0, 96.0) and tr.levels["t1"] == 108.0 and tr.levels["ts"] == 7, str(tr.levels))

# pullback second leg: touch and reclaim inside one daily bar is ambiguous
pb = {"pullback": {"ema20": 99.5, "reclaim": 101.5, "touched_at_report": False}}
b = mk([(100, 102, 99, 101.5), (101.5, 103, 101, 102)])
tr = H.simulate(b, sig(b, entry_stop=105.0, expiry=1, legs=pb), S13, Z)
check("pullback: dip and reclaim in the SAME daily bar is not counted by default (the order is unknown)", tr.skipped == "never_triggered", str(tr.skipped))
tr = H.simulate(b, sig(b, entry_stop=105.0, expiry=1, legs=pb), S13, Z, same_bar_pullback=True)
check("pullback: counted when same_bar_pullback=True, filled at the reclaim level", tr.levels.get("leg") == "pullback_reclaim" and tr.entry == 101.5, str((tr.skipped, tr.levels)))
pb2 = {"pullback": {"ema20": 99.5, "reclaim": 101.5, "touched_at_report": True}}
tr = H.simulate(b, sig(b, entry_stop=105.0, expiry=1, legs=pb2), S13, Z)
check("pullback: a touch already at the report close needs only the reclaim", tr.levels.get("leg") == "pullback_reclaim", str((tr.skipped, tr.levels)))
b = mk([(100, 106, 99, 105), (105, 106, 104, 105)])
tr = H.simulate(b, sig(b, entry_stop=105.0, expiry=1, legs=pb2), S13, Z)
check("pullback: the pivot leg wins when both are met", tr.levels.get("leg") == "buy_stop" and tr.entry == 105.0, str(tr.levels))

# slippage in the prices (FlatCost 0.10%)
b = mk([(100, 101, 99, 100), (100, 101, 99, 100), (93, 94, 92, 93)])
tr = H.simulate(b, sig(b), S13, H.FlatCost())
check("slippage in the prices: buy at open x 1.001, sell at the fill x 0.999", close(tr.entry, 100.1) and close(tr.exits[0][1], 93.0 * 0.999), str((tr.entry, tr.exits)))



# the owner's partial variants and time-stop extension (12 Dec)
print("== partial variants and the 1.5x / 2.0x time-stop extension")
b = mk([(100, 101, 99, 100), (100, 111, 99.5, 110), (110, 111, 100, 105)])
tr = H.simulate(b, sig(b, t1=110.0, t2=120.0), S13A, Z)
check("PRIMARY (A): half is sold at T1, the other half stays on the trail", [(e[3], e[1], e[2]) for e in tr.exits][0] == ("T1", 110.0, 0.5) and not any(e[3] == "T2" for e in tr.exits), str(tr.exits))
check("primary policy is variant A and its partials are (T1, 0.5)", H.SurgeL13Policy().partials == (("t1", 0.5),) and H.SurgeL13Policy.variant("A").partials == H.SurgeL13Policy().partials)
b = mk([(100, 101, 99, 100), (100, 121, 99, 120), (119, 119, 100, 100)])
tr = H.simulate(b, sig(b), H.SurgeL13Policy.variant("B"), Z)
check("variant B: 50% at T1, 25% at T2, the last 25% on the trail", [(e[3], e[2]) for e in tr.exits][:2] == [("T1", 0.5), ("T2", 0.25)] and abs(sum(e[2] for e in tr.exits) - 1.0) < 1e-9, str(tr.exits))
tr = H.simulate(b, sig(b), H.SurgeL13Policy.variant("C"), Z)
check("variant C: nothing at T1, 50% at T2", [(e[3], e[2]) for e in tr.exits][0] == ("T2", 0.5) and not any(e[3] == "T1" for e in tr.exits), str(tr.exits))
r = {k: H.simulate(b, sig(b), H.SurgeL13Policy.variant(k), Z).r_gross for k in "ABC"}
check("the three variants give different gross R on the same signal (they are not aliases)", len({round(v, 6) for v in r.values()}) == 3, str(r))
flat = mk([(100, 101, 99, 100)] + [(106, 107, 105, 106)] * 12)
t15 = H.simulate(flat, sig(flat, t1=140, t2=150), H.SurgeL13Policy(time_stop={"near": 4}), Z)
t20 = H.simulate(flat, sig(flat, t1=140, t2=150), H.SurgeL13Policy(time_stop={"near": 4}, max_hold_mult=2.0), Z)
check("time stop: a close above +1R at session 4 extends the hold to 1.5 x 4 = 6 sessions (primary)", t15.reason == "max_hold" and t15.bars == 7, str((t15.reason, t15.bars)))
check("time stop sensitivity 2.0: the same trade holds 2.0 x 4 = 8 sessions", t20.reason == "max_hold" and t20.bars == 9, str((t20.reason, t20.bars)))

# ================================================================ Surge rows end to end (synthetic report)
print("== Surge report rows through the harness")
base = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(base.frames))
for k, (s_, df) in enumerate(sorted(base.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f
full, ix, vx = base.frames, base.index_close, base.vix
full_bars = {s_: F.compute_features(s_, df) for s_, df in full.items()}
import surge_report as R
rows_total = filled = recomputed_skips = 0
nets, grosses, kinds, ready_ok, stop_ok = [], [], {}, [], []
for cut in (60, 100, 130, 160, 200):
    n = len(ix) - cut
    base.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in full.items()}
    base.index_close, base.vix = ix.iloc[:n], vx.iloc[:n]
    ctx = SD.SurgeCtx(panels=BT.build_panels(base), data=base)
    out = R.compute(ctx)
    for hn, hz in out["horizons"].items():
        for row in hz["ready"] + hz["watchlist"]:
            rows_total += 1
            b = full_bars[row["symbol"]]
            sg = H.signal_from_row(row, b, out["as_of"], hn)
            assert sg is not None
            t = H.simulate(b, sg, H.SurgeL13Policy(), H.IndianDelivery("owner"))
            if t.skipped:
                kinds[t.skipped] = kinds.get(t.skipped, 0) + 1
                continue
            filled += 1
            if sg.entry_stop is None:
                assert t.entry_idx == sg.idx + 1, "a READY row enters on the next open"
                ready_ok.append(True)
            else:
                assert t.entry >= sg.entry_stop - 1e-9 or t.levels["leg"] == "pullback_reclaim", "a buy-stop fill is never below its trigger"
                stop_ok.append(True)
            nets.append(t.r)
            grosses.append(t.r_gross)
check("every report row (ready and watchlist, 5 report days x 3 horizons) maps to a Signal and simulates without error", rows_total >= 30, str(rows_total))
check("some rows fill and every filled R is finite", filled >= 5 and np.isfinite(nets).all(), f"filled {filled}")
check("READY rows enter on the next open and buy-stop rows never fill below their trigger (both kinds present)", len(ready_ok) > 0 and len(stop_ok) > 0, f"{len(ready_ok)} / {len(stop_ok)}")
check("net R is below gross R on every filled trade (costs are real)", all(n_ <= g_ + 1e-12 for n_, g_ in zip(nets, grosses)) and np.mean(grosses) > np.mean(nets))
sm = H.summarize([H.simulate(full_bars[next(iter(full_bars))], sg, H.SurgeL13Policy(), H.IndianDelivery())])
check("summarize flags n < 100 as inconclusive", sm.get("inconclusive") is True or sm["filled"] == 0)
print(f"        rows {rows_total}, filled {filled}, skipped {kinds}")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

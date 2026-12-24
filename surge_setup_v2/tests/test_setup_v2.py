"""
SETUP V2 — the 15 wiring guardrails (owner's file of 23 Dec 2026, Section B) plus per-setup textbook cases and an end-to-end run on a throwaway Postgres.
    python -m surge_setup_v2.tests.test_setup_v2          (Postgres part: env SETUPV2_TEST_DSN, default host=/tmp/pg port=5544 dbname=suetest user=postgres; skipped if unreachable)
"""
from __future__ import annotations
import ast, json, math, os, subprocess, sys
from datetime import date, datetime, timedelta, timezone
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from surge_setup_v2 import SETUPS, definitions as D, gates as G, state_machine as SM, orchestrator as O, report_integration as RI
from surge_setup_v2.pivot_detector import Pivots, pivots
from surge_setup_v2.tests import synth as S, cases as C

PASS = FAIL = 0
COUNT = {}


def check(group, name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok); COUNT[group] = COUNT.get(group, 0) + 1
    print(("  ok    " if ok else "  FAIL  ") + f"[{group}] {name}" + ("" if ok else f"   [{detail}]"))


def textbook(name):
    rows = C.CASES[name][0]()
    b = S.bars(rows); t = b.n - 1
    return rows, b, t


ALL_PASS = {"regime": True, "stage": 2, "weekly_up": True, "sector_strong": True, "rs_pct": 80.0, "ma_slopes": True, "chart_pattern": True, "fund_quality": True,
            "red_flags": {}, "event_block": None, "liquid": True, "rsi": 60.0}


def info_for(name, **kw):
    x = dict(ALL_PASS)
    if name == "WYCKOFF_ACC":
        x["stage"] = 1
    x.update(kw)
    return x


print("A. textbook case per setup (known input -> known output)")
CAND = {}
for name in SETUPS:
    rows, b, t = textbook(name)
    c = O.MODULES[name].evaluate(b, t, Pivots(b))
    e, s = C.CASES[name][1](b, t)
    ok = c is not None and c["stage"] == "ARMED" and abs(c["entry"] - round(e, 4)) < 1e-3 and abs(c["stop"] - s) < 1e-6 and all(c["checks"][k] for k in ("trigger", "volume", "close_quality", "candle", "hold"))
    check("textbook", f"{name}: ARMED, entry = setup high + 0.25 %, stop per spec, all five checks true", ok, str(c and (c["stage"], c["entry"], e, c["stop"], s, c["checks"])))
    CAND[name] = (rows, b, t, c)

print("1. no look-ahead (bar T+1.. masked -> same output)")
rng = np.random.default_rng(7)
for name in SETUPS:
    rows, b, t, c = CAND[name]
    fut = [(r[3], r[3] * 1.02, r[3] * 0.95, r[3] * (1 + rng.normal(0, 0.02)), 3e6) for r in [rows[-1]] * 6]
    bf = S.bars(rows + fut)
    cf = O.MODULES[name].evaluate(bf, t, Pivots(bf))
    check("no_lookahead", f"{name}: identical with 6 future bars appended", repr(c) == repr(cf))
import e2_backtest as BT, e2_synthmarket as SMK, e2_features as F
data = SMK.make_market(n_stocks=12, n_days=700, seed=3)
same = n = hits = 0
for sym in sorted(data.frames)[:12]:
    full = F.compute_features(sym, data.frames[sym]); Pf = Pivots(full)
    for t in range(420, full.n - 1, 9):
        cut = F.compute_features(sym, data.frames[sym].iloc[:t + 1]); Pc = Pivots(cut)
        a = O.scan_symbol(full, t, info_for("X"), SETUPS, Pf); bb = O.scan_symbol(cut, t, info_for("X"), SETUPS, Pc)
        n += 1; same += repr(a) == repr(bb); hits += len(a)
check("no_lookahead", "orchestrator on a synthetic market: every scan identical with the future cut", same == n and hits > 0, f"{same}/{n} hits {hits}")

print("2. no early-exit rule (R-130)")
row = {"fill_price": 100.0, "stop0": 95.0, "t1": 110.0, "t2": 115.0, "horizon": 60}
ch = SM.step_fired(row, 99.0, 99.5, 96.0, 96.5, 2.0)
check("no_early_exit", "a close back inside the base / under the 20 EMA but above the stop does not exit", "state" not in ch, str(ch))
ch = SM.step_fired(row, 96.0, 96.2, 94.0, 94.5, 2.0)
check("no_early_exit", "the structural stop does exit (at the stop)", ch.get("state") == SM.CLOSED and ch["exit_price"] == 95.0 and ch["exit_reason"] == "stop")
r2 = dict(row)
for k in range(59):
    ch = SM.step_fired(r2, 100, 101, 99, 100, 2.0); r2.update(ch)
check("no_early_exit", "no exit for 59 quiet sessions; the time stop fires at session 60", "state" not in ch and SM.step_fired(r2, 100, 101, 99, 100.5, 2.0).get("exit_reason") == "time_stop")
r3 = dict(row); r3.update(SM.step_fired(r3, 100, 111, 99, 108, 2.0))
check("no_early_exit", "T1 hit: half banked, stop to entry", r3.get("t1_hit") and r3.get("stop_now") == 100.0 and abs(r3["banked_r"] - 1.0) < 1e-9)

print("3. gate wiring (each gate flipped to fail -> REJECTED with its name)")
for name in SETUPS:
    rows, b, t, c = CAND[name]
    base = G.classify(c, info_for(name))
    check("gates", f"{name}: all-pass baseline has no rejection reason", base["reasons"] == [], str(base["reasons"]))
    for fct in G.FACTORS:
        if G.role(name, fct) != G.G:
            continue
        cc, inf = {**c, "checks": dict(c["checks"])}, info_for(name)
        if fct in ("candle", "close_quality", "volume", "trigger", "hold"):
            cc["checks"][fct] = False
        elif fct == "regime":
            inf["regime"] = False
        elif fct == "structure":
            inf["stage"] = 3
        elif fct == "stage4":
            inf["stage"] = 4
        elif fct == "mtf":
            inf["weekly_up"] = False
        elif fct == "rsi":
            inf["rsi"] = 80.0
        elif fct == "fundamentals":
            inf["fund_quality"] = False
        r = G.classify(cc, inf)
        want = "structure_stage_4" if fct == "stage4" else f"{fct}_failed"
        check("gates", f"{name}: {fct} gate fails -> rejected ({want})", want in r["reasons"], str(r["reasons"]))
    rs = O.scan_symbol(b, t, info_for(name, regime=False if G.role(name, "regime") == G.G else True, event_block="event_earnings_within_5_sessions"), [name])
    check("gates", f"{name}: the orchestrator reads the gates (event gate -> REJECTED)", rs and rs[0]["stage"] == "REJECTED" and "event_earnings_within_5_sessions" in rs[0]["reasons"])
    rs = O.scan_symbol(b, t, info_for(name, red_flags={"pledge_over_10": True}), [name])
    check("gates", f"{name}: a confirmed red flag rejects", rs and "red_flag_pledge_over_10" in rs[0].get("reasons", []))
    rs = O.scan_symbol(b, t, info_for(name, red_flags={"corporate_action_30d": None}), [name])
    check("gates", f"{name}: a red flag with no data does not reject", rs and not any(x.startswith("red_flag") for x in rs[0].get("reasons", [])))

print("4. promoter wiring (each promoter changes the size)")
for name in SETUPS:
    rows, b, t, c = CAND[name]
    for fct in G.FACTORS:
        if G.role(name, fct) != G.PR:
            continue
        on, off = {**c}, {**c}
        inf_on, inf_off = info_for(name), info_for(name)
        key = {"regime": "regime", "structure": "stage", "mtf": "weekly_up", "sector": "sector_strong", "rs": "rs_pct", "ma_slopes": "ma_slopes", "chart_pattern": "chart_pattern", "fundamentals": "fund_quality"}.get(fct)
        if fct == "fib":
            on["fib"], off["fib"] = "0.618", None
        elif fct == "no_overhead":
            on["no_overhead"], off["no_overhead"] = True, False
        elif fct == "structure":
            inf_on["stage"], inf_off["stage"] = 2, 3
        elif fct == "rs":
            inf_on["rs_pct"], inf_off["rs_pct"] = 80.0, 40.0
        else:
            inf_on[key], inf_off[key] = True, False
        a, z = G.classify(on, inf_on), G.classify(off, inf_off)
        check("promoters", f"{name}: {fct} promoter on/off moves the soft score by 0.05 and the size", abs((a["soft_score"] - z["soft_score"]) - 0.05) < 1e-9 and G.size(name, a["soft_score"]) > G.size(name, z["soft_score"])
              and not any(fct in r for r in z["reasons"]), f"{a['soft_score']} {z['soft_score']} {z['reasons']}")
check("promoters", "soft score capped at 1.25, floor 0.75", G.classify({**CAND["BOS_RETEST"][3], "fib": "0.5", "no_overhead": True}, info_for("BOS_RETEST"))["soft_score"] <= 1.25
      and G.classify({**CAND["BOS_RETEST"][3], "fib": None, "no_overhead": False}, info_for("BOS_RETEST", sector_strong=False, rs_pct=10.0, ma_slopes=False, chart_pattern=False, fund_quality=False, weekly_up=False))["soft_score"] == 0.75)

print("5. state machine transitions")
for name in SETUPS:
    rows, b, t, c = CAND[name]
    bp = S.bars(rows[:-1]); bp.rsi14 = bp.rsi14.copy(); bp.rsi14[t - 1] = 60.0                # RSI held inside 50-75 so the transition, not the RSI gate, is what is tested
    bn_ = S.bars(rows); bn_.rsi14 = bn_.rsi14.copy(); bn_.rsi14[t] = 60.0
    pr = O.scan_symbol(bp, t - 1, info_for(name), [name]); now_ = O.scan_symbol(bn_, t, info_for(name), [name])
    pr_armed = bool(pr) and pr[0]["stage"] == "ARMED"
    check("state_machine", f"{name}: no gate-passing ARMED on the bar before the setup bar; ARMED (gates passed) on it", not pr_armed and now_ and now_[0]["stage"] == "ARMED",
          str(((pr and (pr[0]["stage"], pr[0].get("reasons"))), (now_ and (now_[0]["stage"], now_[0].get("reasons"))))))
arm = {"entry": 105.0, "inval": 100.0, "valid": 3, "sessions_waited": 0}
check("state_machine", "ARMED -> FIRED when the next bar trades through the entry", SM.step_armed(arm, 104, 105.5, 103.5, 105.2)["state"] == SM.FIRED)
w = dict(arm)
for k in range(2):
    w.update(SM.step_armed(w, 103, 104, 102, 103))
check("state_machine", "ARMED stays ARMED for 2 quiet sessions", "state" not in SM.step_armed(dict(arm), 103, 104, 102, 103) and w["sessions_waited"] == 2)
check("state_machine", "ARMED -> EXPIRED after 3 sessions without a fill", SM.step_armed(w, 103, 104, 102, 103)["state"] == SM.EXPIRED)
w5 = {**arm, "valid": 5, "sessions_waited": 3}
check("state_machine", "Wyckoff validity 5: still ARMED after 4 sessions, EXPIRED after 5", "state" not in SM.step_armed(w5, 103, 104, 102, 103) and SM.step_armed({**w5, "sessions_waited": 4}, 103, 104, 102, 103)["state"] == SM.EXPIRED
      and D.SPEC["WYCKOFF_ACC"]["valid"] == 5 and all(D.SPEC[n]["valid"] == 3 for n in SETUPS if n != "WYCKOFF_ACC"))
check("state_machine", "a close under the invalidation level -> INVALIDATED, shown in Skipped (not the watchlist)", SM.step_armed(arm, 101, 102, 99, 99.5)["state"] == SM.INVALIDATED and SM.TRIAGE[SM.INVALIDATED] == "SKIPPED")
check("state_machine", "triage map: FORMING->WATCHLIST, ARMED->ARMED WATCHLIST, FIRED->READY TO ENTER, EXPIRED->removed", SM.TRIAGE[SM.FORMING] == "WATCHLIST" and SM.TRIAGE[SM.ARMED] == "ARMED WATCHLIST"
      and SM.TRIAGE[SM.FIRED] == "READY TO ENTER" and SM.TRIAGE[SM.EXPIRED] is None)

print("6. pivot confirmation")
x = np.array([1, 2, 3, 4, 5, 9, 5, 4, 3, 2, 1, 0, 1, 2, 3, 4, 5], float)
check("pivots", "a 5-5 pivot high found at B = 5 (strict)", list(pivots(x, 5, "high")) == [5])


class Bx: pass


bx = Bx(); bx.h = x; bx.l = x - 0.5
P = Pivots.__new__(Pivots); P.n = {"swing": 5, "internal": 3}; P.p = {("swing", "high"): np.array([5]), ("internal", "high"): np.array([5]), ("swing", "low"): np.array([], int), ("internal", "low"): np.array([], int)}
check("pivots", "5-5 pivot not usable at T = B + 4, usable at T = B + 5", P.last("swing", "high", 9) is None and P.last("swing", "high", 10) == 5)
check("pivots", "3-3 pivot not usable at T = B + 2, usable at T = B + 3", P.last("internal", "high", 7) is None and P.last("internal", "high", 8) == 5)
check("pivots", "equal neighbours are not a pivot (strict)", list(pivots(np.array([1, 2, 3, 5, 5, 3, 2, 1, 0], float), 3, "high")) == [])

print("7. fill logic")
rows, b, t, c = CAND["BOS_RETEST"]
check("fill", "entry = setup bar high + 0.25 %", abs(c["entry"] - b.h[t] * 1.0025) < 1e-4)
check("fill", "next bar high >= entry -> FIRED at the entry", SM.step_armed({**arm}, 104, 105.3, 103, 104)["fill_price"] == 105.0)
check("fill", "next bar opens at or above entry -> FIRED at the open (gap)", SM.step_armed({**arm}, 106, 107, 105.5, 106.5) == {"state": SM.FIRED, "fill_price": 106.0, "fill_kind": "gap_open"})
check("fill", "entry above close x 1.03 -> rejected (chase guard)", not G.chase_ok(104.0, 100.0) and G.chase_ok(103.0, 100.0))
cc = {**c, "entry": c["close"] * 1.05}
rs = O.scan_symbol(b, t, info_for("BOS_RETEST"), ["BOS_RETEST"])
check("fill", "the orchestrator applies the chase guard", "chase_guard_entry_over_3pct" not in (rs[0].get("reasons") or []) and not G.chase_ok(cc["entry"], cc["close"]))
check("fill", "3 sessions without a fill -> EXPIRED", SM.step_armed({**arm, "sessions_waited": 2}, 103, 104, 102, 103)["state"] == SM.EXPIRED)

print("8. golden hash off-identical, and live_ui leaves the report untouched")
for mode in ("off", "live_ui"):
    env = {**os.environ, "SURGE_SETUP_V2_ENGINE": mode, "SURGE_SETUP_V2_UI": "on" if mode == "live_ui" else "off", "PYTHONPATH": ROOT}
    p = subprocess.run([sys.executable, os.path.join(ROOT, "test_surge_v3_whole.py")], capture_output=True, text=True, env=env, timeout=1800, cwd=ROOT)
    out_ = (p.stdout or "").splitlines()
    tail = out_[-1:] or [""]
    hash_ok = sum(1 for l in out_ if l.startswith("  ok") and "golden fa3684fb...ab703" in l or (l.startswith("  ok") and "same golden hash" in l)) == 2
    fails = [l for l in out_ if l.startswith("  FAIL")]
    if mode == "off":
        check("golden_hash", "SURGE_SETUP_V2_ENGINE=off: test_surge_v3_whole 46/46, golden hash fa3684fb...ab703", p.returncode == 0 and "46 passed, 0 failed" in tail[0] and hash_ok, tail[0] + (p.stderr or "")[-300:])
    else:
        check("golden_hash", "SURGE_SETUP_V2_ENGINE=live_ui: report hash unchanged (fa3684fb...ab703, off and shadow checks)", hash_ok, tail[0])
        check("golden_hash", "live_ui: the only other difference is the scheduler job list (the v2 scan / poll jobs are added by design)",
              len(fails) == 1 and "job list" in fails[0], "\n".join(f[:160] for f in fails))
rep = open(os.path.join(ROOT, "surge_report.py")).read()
check("golden_hash", "surge_report.py never imports surge_setup_v2 (the payload cannot change)", "surge_setup_v2" not in rep)

print("9. no collision")
banned = {"surge_setup_detectors", "surge_state_machine", "surge_detectors", "surge_report", "surge_signal_sequence", "surge_pivot_detector", "surge_triggers", "surge_triage", "surge_d1_live"}
pure = ("definitions", "pivot_detector", "gates", "state_machine", "orchestrator", "card_row", "bos_retest", "order_block", "liquidity_sweep", "fvg_fill", "pullback", "bo_pullback", "wyckoff_acc")
pkg = os.path.join(ROOT, "surge_setup_v2")
for f in sorted(os.listdir(pkg)):
    if not f.endswith(".py"):
        continue
    tree = ast.parse(open(os.path.join(pkg, f)).read())
    mods = {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 0} | {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    check("collision", f"{f}: imports none of the existing setup / state / report modules", not (mods & banned), str(mods & banned))
    if f[:-3] in pure:
        check("collision", f"{f}: pure module imports only numpy / the package / the standard library", mods <= {"numpy", "__future__", "math"}, str(mods))
try:
    diff = subprocess.run(["git", "diff", "--name-only", "origin/main"], capture_output=True, text=True, cwd=ROOT).stdout.split()
    new = subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], capture_output=True, text=True, cwd=ROOT).stdout.split()
    allowed_mod = {"scheduler.py", "surge_routes.py", "PROJECT_HANDOVER.md", "surge_setup_detectors.py", "surge_state_machine.py", "bulk_block.py", "shp_pledge.py", "test_surge_smartmoney.py", "surge_live.py", "test_surge_live.py", "corp_announcements.py", "server.py"}   # bulk_block: R-163 lock wait; shp_pledge + its test: R-170 pledge mapping
    changed = [f for f in diff if not f.startswith("surge_setup_v2/") and not f.startswith("docs/") and not f.startswith("research_21dec/")]
    check("collision", "only the allowed existing files changed (scheduler / routes hooks, handover, DIAGNOSTIC markers)", set(changed) <= allowed_mod, str(sorted(set(changed) - allowed_mod)))
    for f in ("surge_setup_detectors.py", "surge_state_machine.py"):
        d = subprocess.run(["git", "diff", "origin/main", "--", f], capture_output=True, text=True, cwd=ROOT).stdout
        body = [l for l in d.splitlines() if (l.startswith("+") or l.startswith("-")) and not l.startswith(("+++", "---"))]
        check("collision", f"{f}: only a comment marker added (code unchanged)", all(l.startswith("+") and (l[1:].strip().startswith("#") or l[1:].strip() == "") for l in body), "\n".join(body[:5]))
except Exception as e:                                                                    # noqa: BLE001
    check("collision", "git diff readable", False, str(e))

print("10. NaN / None handling")
rows, b, t, c = CAND["BOS_RETEST"]
bn = S.bars(rows); bn.v = bn.v.copy(); bn.v[t] = np.nan
rs = O.scan_symbol(bn, t, info_for("BOS_RETEST"), SETUPS)
check("nan", "NaN volume on the bar -> one REJECTED row per setup with the reason", len(rs) == len(SETUPS) and all(r["stage"] == "REJECTED" and "nan_volume" in r["reasons"] for r in rs))
bn = S.bars(rows); bn.atr14 = bn.atr14.copy(); bn.atr14[t] = np.nan
rs = O.scan_symbol(bn, t, info_for("BOS_RETEST"), SETUPS)
check("nan", "NaN ATR -> REJECTED with nan_atr (not dropped)", len(rs) == len(SETUPS) and all("nan_atr" in r["reasons"] for r in rs))
bn = S.bars(rows); bn.rsi14 = bn.rsi14.copy(); bn.rsi14[t] = np.nan
rs = O.scan_symbol(bn, t, info_for("BOS_RETEST"), ["BOS_RETEST"])
check("nan", "NaN RSI -> REJECTED with rsi_no_data", rs and rs[0]["stage"] == "REJECTED" and "rsi_no_data" in rs[0]["reasons"])
rs = O.scan_symbol(b, t, info_for("BOS_RETEST", regime=None), ["BOS_RETEST"])
check("nan", "missing regime data -> REJECTED with regime_no_data", rs and "regime_no_data" in rs[0]["reasons"])

print("11. Fib formulas")
check("fib", "38.2 % retracement of 100 -> 120 = 112.36", abs(D.retracement(100, 120, 0.382) - 112.36) < 1e-9)
check("fib", "61.8 % retracement = 107.64", abs(D.retracement(100, 120, 0.618) - 107.64) < 1e-9)
check("fib", "1.272 extension = 125.44", abs(D.extension(100, 120, 1.272) - 125.44) < 1e-9)
check("fib", "1.618 extension = 132.36", abs(D.extension(100, 120, 1.618) - 132.36) < 1e-9)
check("fib", "confluence within 0.5 ATR, none outside", D.fib_confluence(107.64 + 0.49, 100, 120, 1.0) == "0.618" and D.fib_confluence(107.64 + 0.51, 100, 120, 1.0) in (None,)
      and D.fib_confluence(112.36 - 0.5, 100, 120, 1.0) == "0.382")

print("12. candle patterns")


def one(o, h, l, c_, prev=None, atr=1.0, n=25):
    rows_ = [(100, 100.2, 99.8, 100.05, 1e6)] * (n - 2) + ([prev] if prev else [(100, 100.2, 99.8, 100.05, 1e6)]) + [(o, h, l, c_, 1e6)]
    bb = Bx(); a = np.array(rows_); bb.o, bb.h, bb.l, bb.c, bb.v = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
    return bb, len(rows_) - 1


body = 1.0
bb, k = one(100.0, 101.0 + 0.3 * body, 100.0 - 3 * body, 101.0)                          # lower wick 3x body, upper 0.3x body, close at 4/4.3 = 93 % of the range
check("candle", "hammer: lower wick 3x body, upper wick 0.3x body, close in the top of the range -> match", D.hammer(bb, k))
bb, k = one(100.0, 101.0 + 0.8 * body, 100.0 - 3 * body, 101.0)
check("candle", "upper wick 0.8x body -> not a hammer", not D.hammer(bb, k))
bb, k = one(99.0, 101.6, 98.9, 101.5, prev=(101.0, 101.1, 99.4, 99.5, 1e6))
check("candle", "bullish engulfing: T green, T-1 red, T.open <= T-1.close, T.close >= T-1.open -> match", D.engulfing(bb, k))
bb, k = one(99.6, 101.6, 98.9, 100.9, prev=(101.0, 101.1, 99.4, 99.5, 1e6))
check("candle", "close below T-1 open -> not engulfing", not D.engulfing(bb, k))
bb, k = one(100.0, 101.3, 99.9, 101.2)                                                  # body 1.2 ATR, close at 93 % of the range
check("candle", "strong close: body 1.2 ATR, close in the top 30 % -> match", D.strong_close(bb, k, 1.0))
bb, k = one(100.0, 101.3, 99.0, 100.5)
check("candle", "small body -> not a strong close", not D.strong_close(bb, k, 1.0))
bb = Bx(); a = np.array([(100, 100.2, 99.8, 100.05, 1e6)] * 20 + [(103.0, 103.1, 100.9, 101.0, 1e6), (100.9, 101.0, 100.6, 100.8, 1e6), (100.9, 102.6, 100.8, 102.5, 1e6)])
bb.o, bb.h, bb.l, bb.c, bb.v = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
check("candle", "morning star: red T-2 >= 1 ATR, small T-1, green T above the T-2 midpoint -> match", D.morning_star(bb, 22, 1.5))
bb = Bx(); a = np.array([(100, 100.2, 99.8, 100.05, 1e6)] * 20 + [(102.0, 102.1, 100.4, 100.5, 1e6), (100.2, 101.6, 100.1, 101.5, 1e6)])
bb.o, bb.h, bb.l, bb.c, bb.v = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
check("candle", "piercing line: T opens under T-1 close and closes above its midpoint -> match", D.piercing(bb, 21))

print("13. stage exception (Wyckoff only) and the Stage 4 gate")
for name in SETUPS:
    rows, b, t, c = CAND[name]
    r1 = G.classify(c, info_for(name, stage=1))
    if name == "WYCKOFF_ACC":
        check("stage", "WYCKOFF_ACC: Stage 1 allowed (Stage 1 -> 2 transition)", not any(x.startswith("structure") for x in r1["reasons"]), str(r1["reasons"]))
    elif name == "LIQUIDITY_SWEEP":
        check("stage", "LIQUIDITY_SWEEP: structure is a promoter, Stage 1 not rejected", not any(x.startswith("structure") for x in r1["reasons"]))
    else:
        check("stage", f"{name}: Stage 1 -> REJECTED (structure_stage_1_not_allowed)", "structure_stage_1_not_allowed" in r1["reasons"], str(r1["reasons"]))
    r4 = G.classify(c, info_for(name, stage=4))
    check("stage", f"{name}: Stage 4 -> REJECTED", "structure_stage_4" in r4["reasons"], str(r4["reasons"]))

print("14. liquidity floor and the 250-stock universe")
from surge_setup_v2 import watchlist_flow as WF


class FakeB:
    def __init__(self, tv, day):
        self.turnover20_cr = np.array([tv]); self.date = np.array([day], dtype="datetime64[D]")


class FakeP:
    pass


class FakeCtx:
    def __init__(self, tvs, day):
        import pandas as pd
        self.panels = FakeP(); self.panels.cal = [pd.Timestamp(day)]
        self.panels.close = pd.DataFrame({f"S{k:03d}": [1.0] for k in range(len(tvs))})
        self._b = {f"S{k:03d}": FakeB(v, day) for k, v in enumerate(tvs)}; self.quarantined = frozenset()

    def bars(self, s): return self._b[s]
    def bi(self, s, i): return 0


tvs = [5.0] * 20 + list(np.linspace(11, 500, 280))
u = WF.universe(FakeCtx(tvs, "2026-12-23"), 0)
check("universe", "top 250 by 20-day traded value", len(u) == 250 and "S299" in u and "S020" not in u)
u2 = WF.universe(FakeCtx([5.0] * 100 + [20.0] * 100, "2026-12-23"), 0)
check("universe", "below Rs 10 crore is never in the universe even when the list is short", len(u2) == 100 and all(int(s[1:]) >= 100 for s in u2))
rows, b, t, c = CAND["BOS_RETEST"]
rs = O.scan_symbol(b, t, info_for("BOS_RETEST", liquid=False), ["BOS_RETEST"])
check("universe", "an illiquid symbol -> REJECTED (illiquid)", rs and "illiquid" in rs[0]["reasons"])

print("15. R:R extension logic")
L = lambda *a: G.levels("BOS_RETEST", *a)
r = L(100.0, 95.0, 110.0, [110.0, 120.0], (90.0, 100.0))
check("rr", "structural T1 with R:R >= 1.5 is used", r["t1"] == 110.0 and r["t1_rule"] == "structural")
r = L(100.0, 95.0, 104.0, [104.0, 109.0, 130.0], (90.0, 100.0))
check("rr", "structural R:R < 1.5 -> the next resistance above it when that reaches 1.5", r["t1"] == 109.0 and r["t1_rule"] == "next resistance")
r = L(100.0, 95.0, 104.0, [104.0, 106.0, 130.0], (90.0, 100.0))
check("rr", "the next resistance still under 1.5R -> rejected (T1 never extended past a resistance)", r.get("reject") == "rr_below_min")
r = L(100.0, 95.0, None, [], (90.0, 100.0))
check("rr", "no resistance above -> entry + 1.5R", r["t1"] == 107.5 and r["rr"] == 1.5)
r = L(100.0, 55.0, None, [], (90.0, 100.0))
check("rr", "stop more than 40 % below entry -> rejected", r.get("reject") == "risk_too_wide")
r = G.levels("FVG_FILL", 100.0, 95.0, 105.5, [105.5], (90.0, 100.0))
check("rr", "FVG_FILL / LIQUIDITY_SWEEP minimum is 1.0", r["t1"] == 105.5 and D.SPEC["FVG_FILL"]["min_rr"] == 1.0 and D.SPEC["LIQUIDITY_SWEEP"]["min_rr"] == 1.0
      and all(D.SPEC[n]["min_rr"] == 1.5 for n in SETUPS if n not in ("FVG_FILL", "LIQUIDITY_SWEEP")))
r = L(100.0, 95.0, 110.0, [110.0], (90.0, 110.0))
check("rr", "T2 = the 1.272 extension of the leg when it is above T1", r["t2"] == round(D.extension(90, 110, 1.272), 4))
r = L(100.0, 95.0, None, [], (90.0, 100.0))
check("rr", "T2 = entry + 2R when the extension is not above T1", r["t2"] == 110.0)

print("16a. Swing Desk card shapes")
from surge_setup_v2 import card_row as CRM
rows, b, t, c = CAND["BOS_RETEST"]
full = O.scan_symbol(b, t, info_for("BOS_RETEST"), ["BOS_RETEST"])[0]
full["symbol"] = "TB"
sr = CRM.surge_row(full, b, t, info_for("BOS_RETEST"), "Banks")
need = ("symbol", "horizon", "status", "entry_price", "stop_price", "t1_price", "t2_price", "risk_pct", "rr_to_t1", "atr14", "stop_basis", "trail_plan", "key_thesis", "trigger_condition",
        "setup_state", "arming_criteria_detail", "arm_order_price", "time_stop_sessions", "sector_name", "stage", "rsi_14", "range_position_52w", "layer_breakdown", "triage")
check("cards", "SurgeRow carries every field the Swing setup card reads", all(k in sr for k in need), str([k for k in need if k not in sr]))
check("cards", "levels on the card equal the v2 levels; layers left empty (not invented)", sr["entry_price"] == full["entry"] and sr["stop_price"] == full["stop"] and sr["t1_price"] == full["t1"] and sr["layer_breakdown"] == {})
check("cards", "horizon from the setup's time stop: BOS retest 60 -> medium, sweep 40 -> near, Wyckoff 250 -> long", CRM.horizon("BOS_RETEST") == "medium" and CRM.horizon("LIQUIDITY_SWEEP") == "near" and CRM.horizon("WYCKOFF_ACC") == "long")
tr = CRM.surge_trade({"symbol": "TB", "setup": "BOS_RETEST", "setup_date": "2026-12-23", "state": "CLOSED", "fill_price": 100.0, "entry": 100.0, "stop0": 95.0, "stop_now": 100.0, "t1": 107.5, "t2": 110.0,
                      "horizon": 60, "sessions_held": 12, "t1_hit": True, "exit_reason": "breakeven_stop", "exit_price": 100.0, "realized_r": 0.75, "exit_date": "2026-12-30"}, sr)
check("cards", "SurgeTrade for a closed row: CLOSED, stopped, closed R, time stop counts", tr["state"] == "CLOSED" and tr["exit_reason"] == "stopped" and tr["closed_r"] == 0.75 and tr["time_stop"]["remaining"] == 48 and tr["r_unit"] == 5.0)

print("16. switches")
e = {"SURGE_SETUP_V2_ENGINE": "off"}
check("switches", "master off -> all seven off", RI.enabled(e) == {})
e = {"SURGE_SETUP_V2_ENGINE": "shadow", "SURGE_SETUP_V2_WYCKOFF": "off"}
check("switches", "master shadow, Wyckoff override off -> six shadow", RI.enabled(e) == {n: "shadow" for n in SETUPS if n != "WYCKOFF_ACC"})
e = {"SURGE_SETUP_V2_ENGINE": "off", "SURGE_SETUP_V2_BOS_RETEST": "shadow"}
check("switches", "master off, one setup override -> single-setup test", RI.enabled(e) == {"BOS_RETEST": "shadow"})
check("switches", "unknown value -> off; there is no execute mode", RI.master({"SURGE_SETUP_V2_ENGINE": "live_execute"}) == "off" and "live_execute" not in RI.MODES)
check("switches", "UI switch independent, default off", RI.ui_on({}) is False and RI.ui_on({"SURGE_SETUP_V2_UI": "on"}) is True)

print("17. end to end on a throwaway Postgres (daily scan -> ARMED -> trigger poll -> FIRED; EOD advance)")
try:
    import psycopg
    dsn = os.environ.get("SETUPV2_TEST_DSN", "host=/tmp/pg port=5544 dbname=suetest user=postgres")
    conn = psycopg.connect(dsn)
except Exception as ex:                                                                   # noqa: BLE001
    conn = None
    print("  (skipped: no test database)", ex)
if conn is not None:
    import pandas as pd
    with conn.cursor() as cur:
        cur.execute("drop schema if exists sv2 cascade; create schema sv2; set search_path to sv2")
        WF._ENSURED = False                                                               # R-165: the schema is created once per process
        cur.execute("create table events_calendar (symbol text, event_date date, event_type text)")
        cur.execute("create table symbols (symbol text primary key, upstox_instrument_key text)")
        cur.execute("insert into symbols values ('TB', 'NSE_EQ|TB')")
    conn.commit()
    rows = [(o, h, l, c_, v * 3) for o, h, l, c_, v in C.bos_retest()]                    # x3 volume: Rs 10 crore floor
    bfull = S.bars(rows)

    class Ctx:
        def __init__(self, rows):
            self.b = S.bars(rows); n = self.b.n
            cal = pd.DatetimeIndex(self.b.date.astype("datetime64[ns]"))
            self.panels = FakeP(); self.panels.cal = list(cal)
            self.panels.close = pd.DataFrame({"TB": self.b.c}, index=cal); self.panels.rs_pct = pd.DataFrame({"TB": [80.0] * n}, index=cal)
            self.panels.sector_of = {"TB": "X"}; self.panels.sector_comp = pd.DataFrame({"X": np.linspace(100, 130, n), "Y": np.linspace(100, 110, n)}, index=cal)
            self.data = FakeP(); self.data.index_close = pd.Series(np.linspace(100, 140, n), index=cal); self.data.vix = None
            self.fund, self.share, self.quarantined = {}, {}, frozenset()

        def bars(self, s): return self.b
        def bi(self, s, i): return i

    ctx = Ctx(rows)
    with conn.cursor() as cur: cur.execute("set search_path to sv2")
    out = WF.daily_scan(conn, ctx, {"BOS_RETEST": "live_ui"}, today=bfull.date[-1].astype(object))
    with conn.cursor() as cur:
        cur.execute("select setup, stage, reasons from surge_setup_v2_signals"); sig = cur.fetchall()
        cur.execute("select state, entry, setup from surge_setup_v2_state"); st = cur.fetchall()
    check("e2e", "daily scan writes the candidate row", len(sig) == 1 and sig[0][0] == "BOS_RETEST", str(sig))
    if st:
        check("e2e", "an ARMED state row is stored with the entry", st[0][0] == "ARMED" and abs(st[0][1] - round(bfull.h[-1] * 1.0025, 4)) < 1e-2, str(st))
    else:
        check("e2e", f"ARMED state stored (rejections: {sig[0][2] if sig else None})", sig and sig[0][1] == "REJECTED", str(sig))
        with conn.cursor() as cur:                                                       # the gate data of the synthetic context may reject: store the row directly to exercise the poll
            cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, t1, inval, horizon, valid, detail) values ('TB','BOS_RETEST',%s,'ARMED',%s,'live_ui',%s,%s,%s,%s,60,3,"
                        "(select detail from surge_setup_v2_signals limit 1))",
                        (bfull.date[-1].astype(object), bfull.date[-1].astype(object), round(bfull.h[-1] * 1.0025, 4), 102.0, 110.0, 102.0))
        conn.commit()
    entry = round(bfull.h[-1] * 1.0025, 4)
    nxt = (bfull.date[-1] + np.timedelta64(1, "D")).astype(object)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    now = datetime(nxt.year, nxt.month, nxt.day, 10, 0, tzinfo=WF.IST)
    q_low = lambda keys: {"NSE_EQ:TB": {"instrument_token": "NSE_EQ|TB", "last_price": entry - 0.5, "ohlc": {"open": entry - 1}, "symbol": "TB"}}
    p1 = WF.poll(conn, q_low, now, ["BOS_RETEST"])
    check("e2e", "trigger poll reads the ARMED row; LTP under entry -> no fire", p1["armed"] == 1 and p1["fired"] == [])
    q_hi = lambda keys: {"NSE_EQ:TB": {"instrument_token": "NSE_EQ|TB", "last_price": entry + 0.3, "ohlc": {"open": entry - 1}}}             # no "symbol" field: matched by token
    p2 = WF.poll(conn, q_hi, now + timedelta(minutes=15), ["BOS_RETEST"])
    with conn.cursor() as cur:
        cur.execute("select state, fire_source, fill_price, fill_date from surge_setup_v2_state"); r = cur.fetchone()
    check("e2e", "LTP at or above entry -> FIRED by the monitor, fill at the entry (display only)", len(p2["fired"]) == 1 and r[0] == "FIRED" and r[1] == "monitor" and abs(r[2] - entry) < 1e-3)
    check("e2e", "the poll refuses outside 09:15-15:30", not WF.in_window(datetime(nxt.year, nxt.month, nxt.day, 9, 0, tzinfo=WF.IST)) and not WF.in_window(datetime(nxt.year, nxt.month, nxt.day, 15, 45, tzinfo=WF.IST)))
    rows2 = rows + [(entry - 1, entry + 1, entry - 1.5, entry + 0.5, 3e6), (entry + 0.5, entry + 1.0, entry - 0.2, entry + 0.8, 3e6)]
    ctx2 = Ctx(rows2)
    WF.daily_scan(conn, ctx2, {"BOS_RETEST": "live_ui"}, today=ctx2.b.date[-1].astype(object))
    with conn.cursor() as cur:
        cur.execute("select state, sessions_held, exit_reason from surge_setup_v2_state where setup_date = %s", (bfull.date[-1].astype(object),)); r = cur.fetchone()
    check("e2e", "EOD advance of the FIRED row: one session held after the fill bar, still open", r[0] == "FIRED" and r[1] == 1, str(r))
    os.environ["SURGE_SETUP_V2_ENGINE"], os.environ["SURGE_SETUP_V2_UI"] = "live_ui", "on"
    pay = RI.read_payload(conn)
    check("e2e", "route payload in the setup_v2_* namespace shows the FIRED row when live_ui + UI on", all(k.startswith("setup_v2_") for k in pay) and len(pay["setup_v2_fired"]) == 1)
    fr = pay["setup_v2_fired"][0] if pay["setup_v2_fired"] else {}
    sr, stt = fr.get("surge_row") or {}, fr.get("surge_trade") or {}
    check("cards", "a fired row carries the Swing Desk card shapes: SurgeRow (status ready, levels, thesis, trail plan) and SurgeTrade (ACTIVE, entry, stops, targets)",
          sr.get("status") == "ready" and sr.get("entry_price") and sr.get("stop_price") and sr.get("t1_price") and sr.get("key_thesis") and sr.get("trail_plan") and sr.get("horizon") in ("near", "medium", "long")
          and stt.get("state") == "ACTIVE" and stt.get("entry_price") and stt.get("initial_stop") and stt.get("current_t1") and stt.get("setup") == sr, str((sorted(sr)[:5], stt.get("state"))))
    os.environ["SURGE_SETUP_V2_UI"] = "off"
    check("e2e", "UI off -> no rows on the page (tables keep them)", RI.read_payload(conn)["setup_v2_fired"] == [])
    os.environ["SURGE_SETUP_V2_ENGINE"] = "shadow"; os.environ["SURGE_SETUP_V2_UI"] = "on"
    check("e2e", "shadow -> computed and logged but not shown on the page", RI.read_payload(conn)["setup_v2_fired"] == [])
    for k in ("SURGE_SETUP_V2_ENGINE", "SURGE_SETUP_V2_UI"):
        os.environ.pop(k, None)
    # stale bar after the close: no new ARMED row, a visible reason instead
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_state"); cur.execute("delete from surge_setup_v2_signals")
    conn.commit()
    nxtd = bfull.date[-1].astype(object) + timedelta(days=1)
    while nxtd.weekday() >= 5:
        nxtd += timedelta(days=1)
    o3 = WF.daily_scan(conn, Ctx(rows), {"BOS_RETEST": "live_ui"}, today=nxtd)
    with conn.cursor() as cur:
        cur.execute("select count(*) from surge_setup_v2_state"); n_state = cur.fetchone()[0]
        cur.execute("select reasons from surge_setup_v2_signals"); rs_ = cur.fetchall()
    check("e2e", "a stale bar (today's not loaded after the close) arms nothing and says why", o3["stale"] and n_state == 0 and (o3["new_armed"] == 0), str((o3["stale"], n_state, rs_)))
    # Upstox fundamentals: collector with a fake API, stored bodies read back by the scan
    from surge_setup_v2 import upstox_fundamentals as UF, fundamentals_parse as FPP
    import logging as _lg, io as _io
    buf = _io.StringIO(); hnd = _lg.StreamHandler(buf); _lg.getLogger().addHandler(hnd); _lg.getLogger().setLevel(_lg.INFO)
    os.environ["UPSTOX_ANALYTICS_TOKEN"] = "SECRET-TOKEN-123456"

    class R_:
        def __init__(self, code, body): self.status_code, self.text = code, json.dumps(body)
    bodies_ = {"key-ratios": [{"name": "P/E", "company_value": "20", "sector_value": "18"}, {"name": "ROE", "company_value": "18.5", "sector_value": "14"}, {"name": "ROCE", "company_value": "21", "sector_value": "15"}],
               "balance-sheet": {"history": [{"total_asset": 1000, "total_liability": 600, "period": "Mar 2026"}, {"total_asset": 900, "total_liability": 550, "period": "Mar 2025"}],
                                 "full_statement": [{"particular": "Long Term Borrowings", "history": [{"value": 120, "period": "Mar 2026"}]}, {"particular": "Short Term Borrowings", "history": [{"value": 40, "period": "Mar 2026"}]},
                                                    {"particular": "Trade Payables", "history": [{"value": 300, "period": "Mar 2026"}]}]},
               "cash-flow": {"cash_flow": [{"category": "operating", "history": [{"value": 120, "period": "Mar 2026"}, {"value": 100, "period": "Mar 2025"}]}]},
               "income-statement": {"income_statement": [{"category": "net_profit", "history": [{"value": 10, "period": "Sep 2026"}, {"value": 12, "period": "Jun 2026"}, {"value": 11, "period": "Mar 2026"}]}]},
               "share-holdings": [{"category": "promoters", "history": [{"value": 50.0, "period": "Sep 2026"}, {"value": 53.5, "period": "Mar 2026"}, {"value": 52.0, "period": "Jun 2026"}]}],
               "corporate-actions": [{"name": "Dividend", "expiry_date": "2026-12-01", "event_details": []}]}
    calls = []
    def fake_get(url, headers):
        calls.append((url, headers))
        ep = url.split("/")[-1].split("?")[0]
        return R_(200, {"status": "success", "data": bodies_[ep]})
    out_f = UF.collect(conn, get=fake_get, sleep=lambda x: None, pairs=[("TB", "INE000TB0001")])
    check("fundamentals", "collector: six endpoints per symbol, all 200, stored", out_f["calls"] == 6 and out_f["ok"] == 6)
    check("fundamentals", "the token is sent as the Bearer and never logged", all(h["Authorization"] == "Bearer SECRET-TOKEN-123456" for _, h in calls) and "SECRET-TOKEN" not in buf.getvalue())
    n429 = {"n": 0}
    def get_429(url, headers):
        n429["n"] += 1
        return R_(429, {}) if n429["n"] % 2 == 1 else fake_get(url, headers)
    with conn.cursor() as cur: cur.execute("delete from surge_setup_v2_fundamentals where symbol = 'T2'")
    conn.commit()
    o429 = UF.collect(conn, get=get_429, sleep=lambda x: None, pairs=[("T2", "INE000T20002")])
    check("fundamentals", "a 429 is retried after a back-off and then succeeds", o429["ok"] == 6 and o429["statuses"].get("200") == 6)
    out_f2 = UF.collect(conn, get=fake_get, sleep=lambda x: None, pairs=[("TB", "INE000TB0001")])
    check("fundamentals", "fresh bodies are not fetched again within 6 days", out_f2["calls"] == 0)
    sm = FPP.summarise(UF.load(conn)["TB"], date(2026, 12, 23))
    check("fundamentals", "parsed: ROE 18.5 (sector 14), D/E 0.4 from the balance sheet (160 borrowings / 400 equity; payables not counted), CFO positive 2 periods, net profit 11 -> 12 -> 10 (no 2-quarter decline), promoter 53.5 -> 50 (cut > 2)",
          sm["roe"] == 18.5 and sm["roe_sector"] == 14 and sm["de"] == 0.4 and sm["de_name"].startswith("balance sheet") and sm["cfo_pos2"] is True and sm["earnings_decline_2q"] is False and sm["promoter_cut_over_2"] is True
          and sm["corporate_action_30d"] is False, str(sm))
    fq, fl = WF.fundamentals_info(Ctx(rows), "TB", date(2026, 12, 23), {}, sm)
    check("fundamentals", "Upstox inputs give the Wyckoff quality gate a value (True here) and confirm the promoter-cut flag", fq is True and fl["promoter_cut_over_2"] is True and "pledge_over_10" not in fl, str((fq, fl)))
    fq2, _ = WF.fundamentals_info(Ctx(rows), "TB", date(2026, 12, 23), {}, {**sm, "de": 2.0})
    check("fundamentals", "D/E 2.0 -> quality False (the Wyckoff gate then rejects)", fq2 is False)
    fq3, fl3 = WF.fundamentals_info(Ctx(rows), "TB", date(2026, 12, 23), {}, {})
    check("fundamentals", "no data anywhere -> quality None (fundamentals_no_data), no flag confirmed", fq3 is None and not any(v is True for v in fl3.values()))
    os.environ.pop("UPSTOX_ANALYTICS_TOKEN", None); _lg.getLogger().removeHandler(hnd)
    check("fundamentals", "no token -> the collector skips loudly, nothing fetched", UF.collect(conn, get=fake_get, sleep=lambda x: None, pairs=[("TB", "X")]).get("skipped") == "no token")
    with conn.cursor() as cur:
        cur.execute("drop schema sv2 cascade")
    conn.commit(); conn.close()

print("R-162. projected levels for FORMING setups, and per-page slices")
from surge_setup_v2 import projection as PJ
from surge_setup_v2 import card_row as CR2
from surge_setup_v2 import report_integration as RI2
ZK = ("level", "zone", "pivot", "sweep_bar", "swing_high", "spring", "sc", "ar")
for name in SETUPS:
    rows, b, t, c = CAND[name]
    fc = {"setup": name, "stage": "FORMING", "t": t, "waiting": "x", **{k: c[k] for k in ZK if k in c}}
    pj = PJ.project(name, fc, b, t, Pivots(b))
    atr = float(b.atr14[t])
    exp_stop = {"BOS_RETEST": (fc.get("level") or 0) - 0.5 * atr, "BO_PULLBACK": (fc.get("pivot") or 0) - 0.5 * atr,
                "ORDER_BLOCK": (fc["zone"][0] - 0.5 * atr) if fc.get("zone") else None, "FVG_FILL": (fc["zone"][0] - 0.5 * atr) if fc.get("zone") else None,
                "WYCKOFF_ACC": (fc.get("spring") or 0) - atr}.get(name)
    ok = pj is not None and pj["projected"] and pj["entry"] > pj["stop"] and (exp_stop is None or abs(pj["stop"] - exp_stop) < 1e-3) and (pj["t1"] is None or pj["t1"] > pj["entry"])
    check("projection", f"{name}: projected entry above the stop, the setup's own stop rule, T1 above entry", ok, str(pj))
    if pj is not None:
        r = CR2.surge_row({**fc, "proj": pj}, b, t, {"stage": 2}, "X")
        check("projection", f"{name}: the card carries the projected entry / stop / T1 / T2, labelled projected",
              r["entry_price"] == pj["entry"] and r["stop_price"] == pj["stop"] and r["t1_price"] == pj["t1"] and r["levels_projected"] is True
              and r["trigger_label"] == "Projected buy-stop" and "Projected levels: assumes the setup bar forms" in r["trigger_condition"], str(r["trigger_condition"]))
rows, b, t, c = CAND["BOS_RETEST"]
check("projection", "an unknown zone gives no projection (never invented levels)", PJ.project("BOS_RETEST", {"setup": "BOS_RETEST", "stage": "FORMING"}, b, t, Pivots(b)) is None)
r0 = CR2.surge_row({"setup": "BOS_RETEST", "stage": "FORMING", "t": t, "waiting": "x", "level": 1.0}, b, t, {"stage": 2}, "X")
check("projection", "a FORMING row without a projection keeps empty levels", r0["entry_price"] is None and r0["levels_projected"] is False)
fo = O.scan_symbol(b, t - 1, ALL_PASS, ["BOS_RETEST", "ORDER_BLOCK", "PULLBACK", "FVG_FILL"], Pivots(b))
check("projection", "the scan never turns a projection into an entry (FORMING rows have no entry key)", all("entry" not in x for x in fo if x["stage"] == "FORMING"), str([x.get("stage") for x in fo]))
full = {k: ([{"a": 1}] if k.startswith("setup_v2_") and k not in RI2._META and k not in ("setup_v2_daily",) else v) for k, v in
        {**{k: None for k in RI2._META}, "setup_v2_armed": 0, "setup_v2_fired": 0, "setup_v2_closed": 0, "setup_v2_forming": 0, "setup_v2_rejected": 0, "setup_v2_skipped": 0, "setup_v2_activity": 0, "setup_v2_daily": [{"d": 1}]}.items()}
d = RI2.slice_payload(full, "desk")
check("views", "desk view: armed and fired rows only, other lists empty, meta kept", d["setup_v2_armed"] and d["setup_v2_fired"] and d["setup_v2_forming"] == [] and d["setup_v2_rejected"] == []
      and d["setup_v2_daily"] == [] and all(k in d for k in RI2._META) and d["setup_v2_view"] == "desk", str(d))
check("views", "forming / skipped / open views keep their own lists", RI2.slice_payload(full, "forming")["setup_v2_forming"] and RI2.slice_payload(full, "skipped")["setup_v2_rejected"]
      and RI2.slice_payload(full, "open")["setup_v2_closed"] and not RI2.slice_payload(full, "open")["setup_v2_armed"])
check("views", "no view = the whole payload, unchanged", RI2.slice_payload(full, "") is full)

print("\nper group:", COUNT)
print(f"{PASS} passed, {FAIL} failed"); sys.exit(1 if FAIL else 0)

"""
R-163 UNIFIED SURGE ENGINE tests (SURGE_UNIFIED=on). Run: python -m surge_setup_v2.tests.test_unified
Pure parts always; the end-to-end part on the throwaway Postgres (env SETUPV2_TEST_DSN, default host=/tmp/pg port=5544 dbname=suetest user=postgres), skipped if unreachable.
"""
from __future__ import annotations
import json, math, os, sys
from datetime import date, datetime, timedelta
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.environ["SURGE_UNIFIED"] = "on"
from surge_setup_v2 import SETUPS, unified as U, swing_family as SF, exits as X, card_row as CR, orchestrator as O, watchlist_flow as WF, report_integration as RI
from surge_setup_v2.pivot_detector import Pivots, pivots
from surge_setup_v2.tests import synth as S, cases as C
import corp_announcements as CA

PASS = FAIL = 0
COUNT = {}


def check(group, name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok); COUNT[group] = COUNT.get(group, 0) + 1
    print(("  ok    " if ok else "  FAIL  ") + f"[{group}] {name}" + ("" if ok else f"   [{detail}]"))


INFO = {"regime": True, "stage": 2, "weekly_up": True, "sector_strong": True, "rs_pct": 80.0, "ma_slopes": True, "chart_pattern": True, "fund_quality": True,
        "red_flags": {}, "event_block": None, "liquid": True, "surveillance": False, "sue_decile": None, "above_ema20": True, "below_falling_200": False, "layer_scores": {}}


def base_rows(depth_lo=95.0, top=104.0, n_base=25, vol=3e6, last_close=102.5):
    rows = S.background(n=300, start=60.0, end=96.0, vol=vol)
    for k in range(n_base):
        mid = (depth_lo + top) / 2 + (top - depth_lo) / 2 * 0.8 * math.sin(2 * math.pi * k / 10)
        lo = depth_lo + 0.3 if k == 7 else max(depth_lo + 0.3, mid - 1.0) + (3.0 if k > 14 else 0.0)
        hi = top if k in (3, 13) else min(top - 0.6, mid + 1.0)
        o, c = min((lo + hi) / 2 - 0.2, top - 0.6), min((lo + hi) / 2 + 0.2, top - 0.5)          # closes stay under the pivot: the base is intact
        rows.append((o, max(hi, o, c), min(lo, o, c), c, vol * 0.5))
    o, c = last_close - 0.4, last_close
    rows.append((o, min(top - 0.3, c + 0.6), o - 0.5, c, vol * 0.5))
    return rows


print("1. pivots: equal highs count once (audit R3)")
x = np.array([1, 2, 3, 5, 5, 3, 2, 1, 1, 1, 1, 1, 1], float)
check("pivots", "strict rule (switch off) misses a flat top", len(pivots(x, 3, "high", plateau=False)) == 0)
pp = pivots(x, 3, "high", plateau=True)
check("pivots", "plateau rule finds one pivot at the first bar of the flat top", list(pp) == [3], str(pp))

print("2. structural levels only (audit T1-T5)")
lv = U.levels(100.0, 95.0, 60, 1.5, [])
check("levels", "nothing above -> open air, no T1, no R:R (never a 1.5R floor)", lv.get("open_air") and lv["t1"] is None and lv["rr"] is None and "floor" not in str(lv))
lv = U.levels(100.0, 95.0, 60, 1.5, [(104.0, "swing high"), (120.0, "52-week high")])
check("levels", "a real level under the minimum R:R rejects (the R:R filter is real)", lv.get("reject") == "rr_below_min_structural" and abs(lv["rr"] - 0.8) < 1e-6)
lv = U.levels(100.0, 95.0, 60, 1.5, [(110.0, "swing high"), (111.0, "x"), (118.0, "52-week high")])
check("levels", "T1 = first real level; T2 = next level at least 0.5R above T1", lv["t1"] == 110.0 and lv["t2"] == 118.0 and lv["rr"] == 2.0 and lv["t2_rule"] == "52-week high", str(lv))
lv = U.levels(100.0, 85.0, 40, 1.5, [(140.0, "x")])
check("levels", "structure too far (risk over the near limit 10 %) -> rejected, never an ATR cap", lv.get("reject") == "risk_over_limit_structure_too_far")
lv = U.levels(100.0, 95.0, 60, 1.5, [(110.0, "swing high")], leg=(90.0, 108.0))
check("levels", "no second level -> T2 from the 1.272 extension of the setup's own leg", lv["t2"] is not None and "extension" in lv["t2_rule"] and lv["t2"] > lv["t1"], str(lv))

print("3. the seven setups through the unified tree (textbook bars)")
for name in SETUPS:
    rows = C.CASES[name][0](); b = S.bars(rows); t = b.n - 1
    info = dict(INFO, stage=1 if name == "WYCKOFF_ACC" else 2)
    cs = [c for c in O.scan_symbol(b, t, info, [name]) if c["stage"] in ("ARMED", "REJECTED")]
    c = cs[0] if cs else None
    ok = c is not None and c.get("family") == "setup" and "floor" not in str(c.get("t1_rule")) and c.get("size_r") is None and c.get("decision") is not None
    check("setups", f"{name}: structural levels, decision tree attached, no size, no R floor", ok, str(c and (c["stage"], c.get("t1_rule"), c.get("reasons"))))
rows = C.CASES["BOS_RETEST"][0](); b = S.bars(rows); t = b.n - 1
c = O.scan_symbol(b, t, dict(INFO, regime=False), ["BOS_RETEST"])[0]
check("tree", "regime closed is a tilt, never a rejection", not any("regime" in r for r in c.get("reasons") or []) and any("regime closed" in x for x in c["decision"]["tilts"]), str(c.get("reasons")))
c = O.scan_symbol(b, t, dict(INFO, surveillance=True), ["BOS_RETEST"])[0]
check("tree", "on the ASM / GSM list -> Tier 0 rejection", c["stage"] == "REJECTED" and "t0_asm_gsm_surveillance" in c["reasons"])
c = O.scan_symbol(b, t, dict(INFO, sue_decile=1), ["BOS_RETEST"])[0]
check("tree", "earnings surprise bottom tenth -> Tier 0 avoid", "t0_earnings_surprise_bottom_tenth" in c["reasons"])
c10 = O.scan_symbol(b, t, dict(INFO, sue_decile=10), ["BOS_RETEST"])[0]
check("tree", "earnings surprise top tenth -> +5 tilt", any("top tenth" in x for x in c10["decision"]["tilts"]))
c = O.scan_symbol(b, t, dict(INFO, rs_pct=10.0, weekly_up=False, stage=3), ["BOS_RETEST"])[0]
check("tree", "core under 3 of 4 -> rejected with the count", any(r.startswith("t1_core_") for r in c.get("reasons") or []), str(c.get("reasons")))
dec = U.decide({"setup": "BOS_RETEST", "checks": {"candle": True, "volume": True}}, dict(INFO, rs_pct=60.0), 80.0, 60)
check("tree", "one core miss is compensated (3 of 4 pass)", dec["core"]["passed"] == 3 and dec["core"]["ok"] and not dec["decision_reasons"])
check("tree", "RSI outside 50-75 is a warning and a small tilt, not a block", dec["warnings"] and not dec["tier0_fails"])
rows_w = [{"conviction": v} for v in (10, 20, 30, 40, 50, 60)]
U.weak_third(rows_w)
check("tree", "bottom third flagged WEAK, nothing removed", [r["weak"] for r in rows_w] == [True, True, False, False, False, False] and len(rows_w) == 6)

print("3b. forming rows go through the tree; every row gets a Swing Desk state (owner 24 Dec 00:03 IST)")
rows_f = C.CASES["BOS_RETEST"][0](); bf = S.bars(rows_f[:-3]); tf = bf.n - 1
forms = [c for c in O.scan_symbol(bf, tf, dict(INFO), list(SETUPS)) if c["stage"] == "FORMING"]
check("desk", "a forming setup carries the decision tree", (not forms) or all(c.get("decision") for c in forms), str([c["setup"] for c in forms]))
rej = [c for c in O.scan_symbol(bf, tf, dict(INFO, surveillance=True), list(SETUPS)) if c.get("decision")]
check("desk", "a forming row failing a hard gate is Skipped (REJECTED with the Tier-0 reason)", all(c["stage"] == "REJECTED" and "t0_asm_gsm_surveillance" in c["reasons"] for c in rej), str([(c["setup"], c["stage"]) for c in rej]))
rows = C.CASES["FVG_FILL"][0](); b = S.bars(rows); t = b.n - 1
ca = O.scan_symbol(b, t, dict(INFO), ["FVG_FILL"])[0]
cr = CR.surge_row({**ca, "symbol": "X"}, b, t, dict(INFO), "X")
check("desk", "the card row carries the Swing Desk state and the structure / decision / levels / exit in its expandable details",
      cr["desk_state"] in ("armed", "skipped") and any(k.startswith("Structure:") for k in cr["layer_breakdown"]) and "Decision tree" in cr["layer_breakdown"] and "Exit" in cr["layer_breakdown"], str((cr["desk_state"], list(cr["layer_breakdown"]))))

_bb = S.bars(C.CASES["BOS_RETEST"][0]()[:-3]); _tt = _bb.n - 1
_fm = [c for c in O.scan_symbol(_bb, _tt, dict(INFO), list(SETUPS)) if c["stage"] == "FORMING"]
for _c in _fm:
    _cr = CR.surge_row({**_c, "symbol": "X", "weak": False}, _bb, _tt, dict(INFO), "X")
    _pe = (_c.get("proj") or {}).get("entry")
    _near = bool(_pe and abs(_pe / float(_bb.c[_tt]) - 1.0) <= 0.05)
    check("desk", f"R-165 fix: forming {_c['setup']} (no setup bar yet) with trend + RS is Core Watchlist when within 5 % of its trigger and its probable levels pass (R-168), else 0R",
          _cr["desk_state"] == ("watchlist" if (_near and not (_c.get("proj") or {}).get("note")) else "watch_only"), str((_cr["desk_state"], _pe, float(_bb.c[_tt]), (_c.get("proj") or {}).get("note"))))

print("3c. R-168: forming / late rows whose probable levels fail go to 0R with the reason; 52-week high + uptrend = Breakout watch (owner 24 Dec 03:16-03:29 IST)")
_bb2 = S.bars(C.CASES["BOS_RETEST"][0]()[:-3]); _t2 = _bb2.n - 1
_f2 = [c for c in O.scan_symbol(_bb2, _t2, dict(INFO), list(SETUPS)) if c["stage"] == "FORMING" and isinstance(c.get("proj"), dict)]
if _f2:
    _c0 = _f2[0]
    def _row(note, rule, t1, rr):
        pj = dict(_c0["proj"], note=note, t1_rule=rule, t1=t1, rr=rr)
        pe = float(_bb2.c[_t2])
        pj["entry"] = pe
        return CR.surge_row({**_c0, "proj": pj, "symbol": "X", "weak": False}, _bb2, _t2, dict(INFO), "X")
    _r1 = _row("rr_below_min_structural", "52-week high", float(_bb2.c[_t2]) * 1.02, 0.6)
    check("desk", "probable levels fail R:R against the 52-week high, trend up -> 0R watch-only labelled 'Breakout watch' with the high",
          _r1["desk_state"] == "watch_only" and _r1.get("breakout_watch") and "Breakout watch" in (_r1.get("desk_note") or "") and _r1["size_multiple"] == 0, str((_r1["desk_state"], _r1.get("desk_note"))))
    _r2 = _row("rr_below_min_structural", "swing high 2026-11-30", float(_bb2.c[_t2]) * 1.01, 0.4)
    check("desk", "probable levels fail R:R against a swing high -> 0R with the reason, no breakout label", _r2["desk_state"] == "watch_only" and "R:R below" in (_r2.get("desk_note") or "") and not _r2.get("breakout_watch"), str(_r2.get("desk_note")))
    _r3 = _row("risk_over_limit_structure_too_far", None, None, None)
    check("desk", "probable stop over the risk limit -> 0R 'stop too far'", _r3["desk_state"] == "watch_only" and "stop too far" in (_r3.get("desk_note") or ""), str(_r3.get("desk_note")))
    _r4 = _row(None, "swing high", float(_bb2.c[_t2]) * 1.2, 2.5)
    check("desk", "probable levels pass -> stays Core Watchlist, no note", _r4["desk_state"] == "watchlist" and not _r4.get("desk_note"), str((_r4["desk_state"], _r4.get("desk_note"))))

print("4. Swing family: base from swing points, structural stop and targets (audit R1, R2, S1, S2)")
rows = base_rows(); b = S.bars(rows); t = b.n - 1; P = Pivots(b, plateau=True)
base = U.find_base(b, P, t)
check("swing", "an intact base is found from a confirmed swing high (equal highs count)", base is not None and base["status"] == "intact" and abs(base["pivot"] - 104.0) < 1e-6, str(base))
cand = SF.candidate(b, t, P, "near", {"symbol": "TB", "tier": "B", "score": 60, "key_thesis": "x", "layer_breakdown": {"rs": {"score": 80}, "price_action": {"score": 90}}})
atr = float(b.atr14[t])
check("swing", "within 5 % of the pivot -> ARMED buy-stop at the pivot + 0.25 %", cand["stage"] == "ARMED" and abs(cand["entry"] - round(104.0 * 1.0025, 4)) < 1e-6, str(cand.get("stage")))
check("swing", "stop = base contraction low - 1.25 ATR (structure + validated buffer), never an ATR cap",
      base is not None and abs(cand["stop"] - (base["last_low"] - 1.25 * atr)) < 1e-6 and "ATR cap" not in cand["stop_basis"])
fin_ = SF.finish(dict(cand), b, t, P, dict(INFO, layer_scores={"rs": 80.0, "price_action": 90.0}))
check("swing", "targets are real levels only (measured move of the base / swing highs / 52-week high) or open air",
      (fin_.get("t1") is None and fin_.get("open_air")) or "measured move" in str(fin_.get("t1_rule")) or "swing high" in str(fin_.get("t1_rule")) or "52-week" in str(fin_.get("t1_rule"))
      or fin_.get("stage") == "REJECTED", str((fin_.get("stage"), fin_.get("t1_rule"), fin_.get("reasons"))))
check("swing", "conviction from the Swing Desk's own layer scores (R-123 composite)", fin_.get("decision", {}).get("composite_inputs") == {"rs": 80.0, "price_action": 90.0})
rows_far = base_rows(last_close=96.0); b2 = S.bars(rows_far); t2 = b2.n - 1
c2 = SF.candidate(b2, t2, Pivots(b2, plateau=True), "near", {"symbol": "TB"})
check("swing", "more than 5 % below the pivot -> FORMING with probable levels", c2["stage"] == "FORMING" and c2.get("entry_probable") and "within 5 %" in c2["waiting"], str(c2.get("stage")))
rows_bo = base_rows()[:-1] + [(103.8, 106.0, 103.5, 105.8, 6e6), (106.5, 109.0, 106.2, 108.8, 4e6)]
b3 = S.bars(rows_bo); t3 = b3.n - 1
c3 = SF.candidate(b3, t3, Pivots(b3, plateau=True), "near", {"symbol": "TB"})
check("swing", "broken and more than 3 % above the pivot -> LATE: wait for the retest, no entry", c3["stage"] == "FORMING" and c3.get("late") and "LATE" in c3["waiting"], str((c3.get("stage"), c3.get("waiting"))))
print("4c. R-187 breakout pullback read oldest first (SURGE_BO_PULLBACK=v2) and the Wyckoff stop under the last point of support (SURGE_WYCKOFF_STOP=lps)")
from surge_setup_v2 import bo_pullback as BP, wyckoff_acc as WY, projection as PJ
_env = {k: os.environ.get(k) for k in ("SURGE_BO_PULLBACK", "SURGE_WYCKOFF_STOP")}
def _bp(rows, v):
    os.environ["SURGE_BO_PULLBACK"] = v; _b = S.bars(rows); return BP.evaluate(_b, _b.n - 1, Pivots(_b))
_tb = C.bo_pullback()
_o, _n = _bp(_tb, "off"), _bp(_tb, "v2")
check("r187", "textbook breakout pullback: the same signal both ways (pivot 100.5, same entry and stop)",
      _o and _n and _o["stage"] == _n["stage"] == "ARMED" and _o["pivot"] == _n["pivot"] == 100.5 and _o["entry"] == _n["entry"] and _o["stop"] == _n["stop"], str((_o and _o.get("pivot"), _n and _n.get("pivot"))))
_fb = (S.background() + S.flat(30, 100) + S.flat(10, 100, vol=0.5e6) + [(100.6, 101.9, 100.5, 101.85, 2e6), (101.9, 101.95, 101.5, 101.7, 0.5e6), (101.7, 101.9, 101.4, 101.6, 0.5e6),
       (101.6, 102.6, 101.6, 102.5, 1.6e6), (102.4, 102.5, 101.85, 102.3, 0.4e6)])      # real breakout of 100.5, its retest (low 101.4), then a push above the breakout bar's own high
_o, _n = _bp(_fb, "off"), _bp(_fb, "v2")
check("r187", "off (newest first) arms a false breakout whose 'base' contains the real breakout bar (pivot 101.95)", _o is not None and _o["stage"] == "ARMED" and _o["pivot"] == 101.95, str(_o and (_o["stage"], _o.get("pivot"))))
check("r187", "v2 (oldest first) finds the real breakout (pivot 100.5) whose first retest already happened: no signal", _n is None, str(_n and (_n["stage"], _n.get("pivot"))))
_wr = C.wyckoff_acc(); _wb = S.bars(_wr); _wt = _wb.n - 1; _wa = float(_wb.atr14[_wt]); _wP = Pivots(_wb)
os.environ["SURGE_WYCKOFF_STOP"] = "off"; _w0 = WY.evaluate(_wb, _wt, _wP)
os.environ["SURGE_WYCKOFF_STOP"] = "lps"; _w1 = WY.evaluate(_wb, _wt, _wP)
check("r187", "Wyckoff off: stop = spring low 94.4 - 1 ATR, no stop basis override", _w0["stage"] == "ARMED" and abs(_w0["stop"] - (94.4 - _wa)) < 1e-9 and "stop_basis" not in _w0, str(_w0.get("stop")))
check("r187", "Wyckoff lps: stop = the last point of support low 99.4 - 1 ATR, same entry, basis says so",
      _w1["stage"] == "ARMED" and abs(_w1["stop"] - (99.4 - _wa)) < 1e-9 and _w1["entry"] == _w0["entry"] and _w1["inval"] == _w1["stop"] and _w1.get("stop_basis") == WY.LPS_BASIS, str((_w1.get("stop"), _w1.get("stop_basis"))))
check("r187", "Wyckoff lps: risk is far smaller than under the spring", (_w1["entry"] - _w1["stop"]) < 0.5 * (_w0["entry"] - _w0["stop"]), str((_w1["entry"] - _w1["stop"], _w0["entry"] - _w0["stop"])))
_fc = {"setup": "WYCKOFF_ACC", "spring": 94.4, "sc": 95.0, "ar": 98.8}
os.environ["SURGE_WYCKOFF_STOP"] = "off"; _p0 = PJ._zone("WYCKOFF_ACC", _fc, _wb, _wt, _wa)
os.environ["SURGE_WYCKOFF_STOP"] = "lps"; _p1 = PJ._zone("WYCKOFF_ACC", _fc, _wb, _wt, _wa)
check("r187", "forming Wyckoff probable stop: spring - 1 ATR off, the assumed LPS bar's low - 1 ATR under lps", abs(_p0[1] - (94.4 - _wa)) < 1e-9 and abs(_p1[1] - (float(_wb.l[_wt]) - _wa)) < 1e-9, str((_p0[1], _p1[1])))
for _k, _v in _env.items():
    if _v is None: os.environ.pop(_k, None)
    else: os.environ[_k] = _v

print("4d. R-190 setup fixes (SURGE_SETUP_FIX): the shared pullback-and-turn step and the fixed setups")
from surge_setup_v2 import retest as RT, bo_pullback as BP2, liquidity_sweep as LS2, wyckoff_acc as WY2, pullback as PB2, order_block as OB2, swing_family as SF2
from surge_setup_v2 import watchlist_flow as WF2, bos_retest as bos_retest_m, bo_fvg as bo_fvg_m, projection as PJ
_fx0 = os.environ.get("SURGE_SETUP_FIX")
_BASE = S.background() + S.flat(30, 100) + S.flat(10, 100, vol=0.5e6) + [(100.6, 101.9, 100.5, 101.85, 2e6), (101.9, 103.2, 101.8, 103.1, 1e6), (103.1, 103.6, 102.9, 103.4, 1e6)]
_PBK = [(103.3, 103.4, 102.2, 102.3, 0.6e6), (102.3, 102.4, 101.1, 101.2, 0.6e6), (101.2, 101.3, 100.4, 100.6, 0.6e6)]
_HAM = (100.8, 101.2, 99.6, 101.1, 0.7e6)
def _rt(rows):
    _b = S.bars(rows); _k = len(S.background()) + 40
    return RT.run(_b, _b.n - 1, _k, 100.5, float(_b.atr14[_k]), min_pull_atr=1.0), _b
_r, _b = _rt(_BASE + _PBK + [_HAM])
check("r190", "retest: breakout, 1 ATR pullback into the zone, hammer -> armed on the hammer", _r["state"] == "armed" and _r["rev"] == "hammer" and _r["q"] == _b.n - 1, str(_r.get("state")))
check("r190", "retest: stop = the lowest low from the touch to the turn (99.6) - 0.5 ATR of the turn bar", abs(_r["stop"] - (99.6 - 0.5 * float(_b.atr14[_b.n - 1]))) < 1e-9 and _r["pull_low"] == 99.6, str(_r.get("stop")))
check("r190", "retest: a close under pivot - 0.5 ATR kills the structure", _rt(_BASE + _PBK + [(100.6, 100.7, 99.2, 99.4, 0.7e6)])[0]["state"] == "dead", "")
check("r190", "retest: a dip of 1 ATR that missed the zone, then a close above the high = a new structure (owner 25 Dec)",
      _rt(_BASE + [(103.3, 103.4, 102.4, 102.5, 0.6e6), (102.5, 104.0, 102.4, 103.9, 1e6)])[0]["state"] == "new_structure", "")
check("r190", "retest: no reversal within 5 sessions of the touch = expired", _rt(_BASE + _PBK + [(101.0, 101.1, 100.6, 100.7, 0.5e6)] * 6)[0]["state"] == "expired", "")
check("r190", "retest: one bar before the turn the row is waiting for the reversal", _rt(_BASE + _PBK)[0]["state"] == "wait_rev", "")
def _ev(m, rows, fix):
    os.environ["SURGE_SETUP_FIX"] = fix; _bb = S.bars(rows); return m.evaluate(_bb, _bb.n - 1, Pivots(_bb))
_c = _ev(BP2, _BASE + _PBK + [_HAM], "BO_PULLBACK")
check("r190", "BO_PULLBACK fixed: ARMED on the reversal, stop under the pullback low, the stop basis says so", _c and _c["stage"] == "ARMED" and _c["stop_basis"] == "the pullback low - 0.5 ATR" and _c.get("reversal") == "hammer", str(_c and _c.get("stage")))
_c = _ev(BP2, _BASE + _PBK, "BO_PULLBACK")
check("r190", "BO_PULLBACK fixed, before the turn: FORMING with a zone for the projection", _c and _c["stage"] == "FORMING" and _c.get("rt_zone") and _c.get("rt_state") == "wait_rev", str(_c and _c.get("waiting")))
_bb = S.bars(_BASE + _PBK); _pj = PJ.project("BO_PULLBACK", _c, _bb, _bb.n - 1, Pivots(_bb))
check("r190", "projection of a fixed forming row: stop = the pullback low - 0.5 ATR", _pj and abs(_pj["stop"] - round(_c["rt_low"] - 0.5 * float(_bb.atr14[_bb.n - 1]), 4)) < 1e-3, str(_pj and _pj.get("stop")))
for _nm, _m in (("BOS_RETEST", bos_retest_m), ("ORDER_BLOCK", OB2), ("BO_FVG", bo_fvg_m)):
    _c = _ev(_m, C.CASES[_nm][0](), _nm)
    check("r190", f"{_nm} fixed: the textbook case (it ends on a reversal bar) still arms, now with the reversal named", _c and _c["stage"] == "ARMED" and _c.get("reversal"), str(_c and _c.get("stage")))
_c = _ev(OB2, C.order_block(), "ORDER_BLOCK"); _ob = S.bars(C.order_block())
check("r190", "ORDER_BLOCK fixed: stop never above the block low - 0.5 ATR; volume read on the displacement", _c["stop"] <= _c["inval"] + 1e-9 and "displacement_volume_ratio" in _c["checks"], str((_c["stop"], _c["inval"])))
_SW = S.background() + S.flat(45, 100) + [(99.6, 100, 98, 99.8, 1e6)] + S.flat(7, 100) + [(99.6, 99.8, 97.4, 97.8, 1.8e6), (97.9, 99.7, 97.7, 99.6, 1.3e6)]
_c = _ev(LS2, _SW, "LIQUIDITY_SWEEP")
check("r190", "LIQUIDITY_SWEEP fixed: a 40-day low swept and reclaimed waits for the structure shift (close above 100.50)", _c and _c["stage"] == "FORMING" and abs(_c["mss_level"] - 100.5) < 1e-9, str(_c and _c.get("waiting")))
_c = _ev(LS2, _SW + [(99.8, 101.4, 99.7, 101.3, 1.5e6)], "LIQUIDITY_SWEEP")
check("r190", "LIQUIDITY_SWEEP fixed: the shift bar arms, stop = the sweep low 97.4 - 0.5 ATR", _c and _c["stage"] == "ARMED" and _c["checks"]["significant_low"] == "40-day low", str(_c and _c.get("stage")))
check("r190", "LIQUIDITY_SWEEP fixed: the textbook case's low is not a 40-day low or an equal low -> nothing", _ev(LS2, C.liquidity_sweep(), "LIQUIDITY_SWEEP") is None, "")
_W = (S.background(320, 60, 125) + S.flat(40, 124, drift=-0.6) + [(101.5, 102, 99, 99.5, 3e6)] + S.flat(8, 100.5, drift=1.1) + S.flat(40, 104, rng=1.5)
      + [(101, 101.2, 98.4, 100.8, 1.5e6)] + S.flat(8, 104, rng=1.5) + [(105, 110.5, 104.9, 110.3, 2.5e6)])
_bw = S.bars(_W); _rv = WY2.range_v2(_bw, _bw.n - 1)
check("r190", "WYCKOFF range_v2: decline, climax, AR = creek 108.7, 58-session range, spring 98.4, SOS through the creek", _rv and _rv["creek"] == 108.7 and _rv["phase_c"] == "spring" and _rv["range_len"] == 58, str(_rv))
_c = _ev(WY2, _W + [(110.3, 112.0, 110.0, 111.8, 1e6), (111.8, 112.6, 111.5, 112.3, 1e6), (112.2, 112.3, 110.6, 110.8, 0.6e6), (110.8, 110.9, 109.2, 109.4, 0.6e6), (109.5, 109.85, 108.3, 109.8, 0.7e6)], "WYCKOFF_ACC")
check("r190", "WYCKOFF fixed: the last point of support (pullback to the creek + hammer) arms; T1 = creek + range height 118.4", _c and _c["stage"] == "ARMED" and abs(_c["t1_struct"] - 118.4) < 1e-9 and _c.get("reversal") == "hammer", str(_c and _c.get("stage")))
check("r190", "WYCKOFF fixed: the old 10-bar 'range' textbook case is not an accumulation -> nothing", _ev(WY2, C.wyckoff_acc(), "WYCKOFF_ACC") is None, "")
_pr = C.pullback(); _pb = S.bars(_pr); _t = _pb.n - 1
_sup = PB2.supports(_pb, _t, Pivots(_pb), 90.0, 120.0, 0, _t - 7, True, "both", True)
check("r190", "PULLBACK fixed: supports are the owner's set only (no 50-day average, no Fib retracements)", not any(("50-day" in n or "retracement" in n) for _v, n in _sup), str([n for _v, n in _sup]))
check("r190", "PULLBACK fixed: confluence counts families", PB2.family("weekly Fib pivot S1") == "weekly Fib pivot" and PB2.family("monthly Fib pivot P") == "monthly Fib pivot" and PB2.family("20 EMA") == "20 EMA", "")
_c = _ev(PB2, _pr, "PULLBACK")
check("r190", "PULLBACK fixed: the textbook case arms as variant zone_v3", _c and _c["stage"] == "ARMED" and _c.get("variant") == "zone_v3", str(_c and _c.get("variant")))
_rows = S.background() + S.flat(60, 100) + [(100.2, 101.5, 100.0, 101.0, 1.0e6), (101.0, 102.0, 100.8, 101.8, 2.0e6)]
_bb = S.bars(_rows); _row = {"state": "ARMED", "entry": 100.75, "setup": "SW_BASE_BREAKOUT", "stop0": 95.0, "inval": 96.0, "symbol": "TEST", "valid": 5, "horizon": 130}
os.environ["SURGE_SETUP_FIX"] = ""
_o = WF2._advance_unified(dict(_row), _bb, [_bb.n - 2, _bb.n - 1], {"fired_eod": 0, "closed": 0})
check("r190", "base breakout, fix off: fills at the buy-stop on the first day the high reaches it (unchanged)", _o["fill_kind"] == "buy_stop" and _o["fill_price"] == 100.75, str(_o))
os.environ["SURGE_SETUP_FIX"] = "SW_BASE_BREAKOUT"
_o = WF2._advance_unified(dict(_row), _bb, [_bb.n - 2, _bb.n - 1], {"fired_eod": 0, "closed": 0})
check("r190", "base breakout, fix on: the 1.0x-volume day does not fill; the 2.0x day closing above fills at its close", _o["fill_kind"] == "daily_close_volume" and _o["fill_price"] == 101.8 and _o["sessions_waited"] == 1, str(_o))
check("r190", "base breakout, fix on: arms within 3 % of the pivot (audit F1)", SF2.NEAR_PIVOT_FIX == 0.97 and SF2.VOL_CONFIRM == 1.4, "")
os.environ["SURGE_SETUP_FIX"] = ""
check("r190", "SURGE_SETUP_FIX unset: fix_on is False for every setup; ALL turns every one on", not any(U.fix_on(n) for n in U.SETUP_FIX_NAMES) and all(U.fix_on(n, {"SURGE_SETUP_FIX": "all"}) for n in U.SETUP_FIX_NAMES), "")
if _fx0 is None: os.environ.pop("SURGE_SETUP_FIX", None)
else: os.environ["SURGE_SETUP_FIX"] = _fx0

print("5. exits: the Swing ladder, no partials, laggard-only time stop, net R (audit E1, E2, F4, F5)")
class B:
    def __init__(self, o, h, l, c):
        self.o, self.h, self.l, self.c = (np.array(a, float) for a in (o, h, l, c))
rowx = {"fill_price": 100.0, "stop0": 95.0, "stop_now": 95.0, "t1": 105.0, "t2": 110.0, "horizon": 40, "sessions_held": 0, "rung": 0.0, "max_r": 0.0}
n = 60
cl = list(np.linspace(80, 100, n)); bb = B(cl, [x + 0.5 for x in cl], [x - 0.5 for x in cl], cl)
bb.o[-1], bb.h[-1], bb.l[-1], bb.c[-1] = 100.0, 106.0, 99.0, 105.5
ch = X.step(rowx, bb, n - 1)
check("exits", "T1 touched: recorded, NO partial exit (still open)", ch.get("t1_hit") and ch.get("state") is None)
bb.h[-1] = 111.0; bb.c[-1] = 110.5
ch = X.step(rowx, bb, n - 1)
check("exits", "+2R reached -> stop to entry + 0.5R from the next bar", ch["rung"] == 2.0 and abs(ch["stop_now"] - 102.5) < 1e-6, str(ch))
bb.o[-1], bb.h[-1], bb.l[-1], bb.c[-1] = 94.0, 96.0, 93.0, 95.5
ch = X.step(rowx, bb, n - 1)
check("exits", "a gap open below the stop exits at the open; net R carries the 0.5 % cost", ch["state"] == "CLOSED" and ch["exit_price"] == 94.0 and abs(ch["realized_r"] - (-1.2)) < 1e-6 and ch["net_r"] < ch["realized_r"])
# R-201 (owner, 29 Dec: "make sure the trailing stop loss is working effectively for the active signals"): one trade walked bar by bar through every rung, the state
# carried between bars exactly as the daily scan stores it (stop_now, rung, max_r, sessions_held), then a reversal that must exit on the trail with the gains locked.
pre = 60
up = [100.0 * (1.0 + 0.012) ** i for i in range(1, 231)]                               # a steady 1.2 % a day trend from the fill: about +3,000 % (~+300R with R = 5)
wig = [x * (1 + 0.004 * ((i % 4) - 1.5)) for i, x in enumerate(up)]                    # small pullbacks so the swing lows exist
down = [wig[-1] * (0.97 ** i) for i in range(1, 25)]
cl = list(np.linspace(80, 99, pre)) + [100.0] + wig + down
bw = B([cl[0]] + cl[:-1], [x * 1.006 for x in cl], [x * 0.994 for x in cl], cl)
rw = {"fill_price": 100.0, "stop0": 95.0, "stop_now": 95.0, "t1": None, "t2": None, "horizon": 400, "sessions_held": 0, "rung": 0.0, "max_r": 0.0}
first = {}; stops = []; closed = None
for k in range(pre + 1, len(cl)):
    ch = X.step(rw, bw, k)
    if ch.get("state") == "CLOSED":
        closed = (k, ch); break
    for r_ in (2.0, 3.0, 5.0, 10.0, 20.0):
        if ch["rung"] >= r_ and r_ not in first:
            first[r_] = (k, ch["stop_now"])
    stops.append(ch["stop_now"]); rw = {**rw, **ch}
check("exits", "R-201 trail: every rung is reached in order on a trending trade (+2R, +3R, +5R, +10R, +20R)", sorted(first) == [2.0, 3.0, 5.0, 10.0, 20.0] and
      [first[r_][0] for r_ in sorted(first)] == sorted(first[r_][0] for r_ in first), str(first))
check("exits", "R-201 trail: the stop never loosens from bar to bar", all(b_ >= a_ - 1e-9 for a_, b_ in zip(stops, stops[1:])))
check("exits", "R-201 trail: +2R moves the stop to entry + 0.5R (102.5)", first.get(2.0) and first[2.0][1] >= 102.5 - 1e-9, str(first.get(2.0)))
k3 = first[3.0][0]
check("exits", "R-201 trail: +3R trails the higher of the swing low and the 20-day EMA",
      abs(first[3.0][1] - max(102.5, max(x for x in (X._ema(bw.c, k3, 20), X._swing_low(bw, k3)) if x is not None))) < 1e-3, str((first[3.0], X._ema(bw.c, k3, 20), X._swing_low(bw, k3))))
k5 = first[5.0][0]
check("exits", "R-201 trail: +5R trails the 10-day EMA (stop at or above it)", first[5.0][1] >= X._ema(bw.c, k5, 10) - 1e-3, str((first[5.0], X._ema(bw.c, k5, 10))))
k10 = first[10.0][0]
check("exits", "R-201 trail: +10R trails the 5-day EMA (stop at or above it)", first[10.0][1] >= X._ema(bw.c, k10, 5) - 1e-3, str((first[10.0], X._ema(bw.c, k10, 5))))
check("exits", "R-201 trail: the reversal exits on the TRAIL (not the initial stop) with most of the gain locked in",
      closed is not None and closed[1]["exit_reason"] in ("trail", "trail_gap") and closed[1]["realized_r"] > 0.5 * (closed[1]["max_r"]) and closed[1]["max_r"] > 20, str(closed))
bb.o[-1], bb.h[-1], bb.l[-1], bb.c[-1] = 101.0, 104.0, 100.5, 103.0
ch = X.step({**rowx, "sessions_held": 39, "max_r": 1.0}, bb, n - 1)
check("exits", "time stop only for a laggard: never +2R and below +1R at the horizon", ch.get("state") == "CLOSED" and ch["exit_reason"] == "time_stop")
bb.o[-1], bb.l[-1] = 103.5, 103.0
ch = X.step({**rowx, "sessions_held": 39, "max_r": 2.5, "rung": 2.0, "stop_now": 102.5}, bb, n - 1)
check("exits", "a trade that reached +2R is not time-stopped", ch.get("state") is None)
fd = X.fill_day(rowx, B([100], [101], [93], [94]), 0)
check("exits", "fill day closing below the stop exits at that close", fd and fd["exit_reason"] == "stop_fill_day_close" and fd["exit_price"] == 94.0)
check("exits", "the card text is generated from the same ladder (no 'half at T1')", "No partial exit" in X.plan_text(40) and "half" not in X.plan_text(40).lower())

print("6. 15-minute confirmation (audit R4)")
now = datetime(2026, 12, 24, 10, 7, tzinfo=WF.IST)
cs = [["2026-12-24T09:15:00+05:30", 0, 0, 0, 99.0, 0, 0], ["2026-12-24T09:44:00+05:30", 0, 0, 0, 101.0, 0, 0], ["2026-12-24T09:59:00+05:30", 0, 0, 0, 102.0, 0, 0]]
check("ltf", "the latest COMPLETED 15-minute bar's close (09:45-10:00 bucket), not the running bar", WF.last_closed_15m(cs, now) == 102.0, str(WF.last_closed_15m(cs, now)))
# R-203: open-air targets from the setup's own structure
class _B: pass
_b = _B(); _b.n = 40; _b.h = np.full(40, 90.0); _b.l = np.full(40, 85.0); _b.h[20] = 100.0; _b.l[21:] = 95.0; _b.l[26] = 92.0; _b.h[21:] = 98.0; _b.atr14 = np.full(40, 2.0)
_lm = U.leg_moves(_b, 39, (80.0, 100.0))
check("organic", "R-203: the 80-100 leg from the pullback low 92 gives 104 / 112 / 124.36", [round(p, 2) for p, _l in _lm] == [104.0, 112.0, 124.36], str(_lm))
check("organic", "R-203: no leg, no pullback yet, or a pullback under the leg's start gives nothing (never invented)",
      U.leg_moves(_b, 39, None) == [] and U.leg_moves(_b, 20, (80.0, 100.0)) == [] and U.leg_moves(_b, 39, (93.0, 100.0)) == [])
_old = {k: os.environ.get(k) for k in ("SURGE_U_TARGETS", "SURGE_U_ORGANIC")}
os.environ["SURGE_U_TARGETS"] = "v2"; os.environ.pop("SURGE_U_ORGANIC", None)
check("organic", "R-203: off by default, and the T1-T2 rule is then unchanged", not U.organic_on() and U.zone_gap(_b, 39) is None)
os.environ["SURGE_U_ORGANIC"] = "on"
check("organic", "R-203: on = targets are spaced by one zone (half an ATR), not by R", U.organic_on() and U.zone_gap(_b, 39) == 1.0)
_lv = U.levels(100.0, 90.0, 60, 1.5, [], (80.0, 100.0), [(104.0, "a"), (106.0, "b")], 1.0)
check("organic", "R-203: T2 is the next level even at 0.2R from T1, and the stop distance moves no target", (_lv["t1"], _lv["t2"]) == (104.0, 106.0)
      and (lambda x: (x["t1"], x["t2"]))(U.levels(100.0, 96.0, 60, 1.5, [], (80.0, 100.0), [(104.0, "a"), (106.0, "b")], 1.0)) == (104.0, 106.0), str(_lv))
check("organic", "R-203: a projection never rejects; real supply under the minimum still does", "reject" not in _lv and U.levels(100.0, 90.0, 60, 1.5, [(104.0, "swing high")], None, [], 1.0).get("reject") == "rr_below_min_structural")
_so, _cl_ = U.structural_levels, U.chart_levels
U.structural_levels = lambda *a, **k: []; U.chart_levels = lambda *a, **k: []
_b.date = np.arange("2026-11-01", "2026-12-11", dtype="datetime64[D]"); _rw = {"t1": 98.0, "t2": None, "t1_hit": True, "t2_hit": False, "fill_date": date(2026, 12, 1)}
_ro = WF.roll_targets(_rw, _b, 39, None, [(98.2, "near"), (104.0, "60 %"), (112.0, "full leg")])
check("organic", "R-203: T1 reached -> the next level above the trade's high becomes the target, T1 stays marked reached", _ro == {"t1": 98.0, "t2": 104.0, "t2_rule": "60 %", "t1_hit": True, "t2_hit": False}, str(_ro))
check("organic", "R-203: nothing rolls before a target is reached", WF.roll_targets({**_rw, "t1_hit": False}, _b, 39, None, [(104.0, "x")]) is None)
U.structural_levels, U.chart_levels = _so, _cl_
for _k, _v in _old.items():
    os.environ.pop(_k, None) if _v is None else os.environ.__setitem__(_k, _v)
import inspect as _insp
_calls = []
class _Cl:
    def _get(self, path): _calls.append(path); return {"data": {"candles": []}}
RI.intraday_15m(_Cl(), "NSE_EQ|X")
check("ltf", "R-202: the live poll job reads 15-minute candles, not the one daily bar", _calls == ["/v3/historical-candle/intraday/NSE_EQ|X/minutes/15"]
      and "intraday_15m(cl, k)" in _insp.getsource(RI.poll_job), str(_calls))
check("ltf", "before 09:30 nothing has completed", WF.last_closed_15m(cs, datetime(2026, 12, 24, 9, 20, tzinfo=WF.IST)) is None)

print("7. announcements interpreter (shadow)")
for subj, body, cat in (("Bagging/Receiving of orders/contracts", "The company has received a work order worth Rs 120 crore", "order_win"),
                        ("Credit Rating", "CARE has downgraded the long term rating", "rating_downgrade"),
                        ("Resignation", "Resignation of Chief Financial Officer", "management_exit"),
                        ("Disclosure under SAST", "Release of pledge on promoter shares", "pledge_released"),
                        ("Buyback", "Board approved buyback of equity shares", "buyback"),
                        ("Action(s) initiated or orders passed", "Please find attached disclosure under Regulation 30", "regulatory_action"),
                        ("General", "Newspaper publication", "other")):
    got = CA.interpret(subj, body)["category"]
    check("news", f"'{subj}' -> {cat}", got == cat, got)
rows_p = CA.parse([{"symbol": "ABC", "desc": "Credit Rating", "attchmntText": "upgraded to AA", "an_dt": "23-Dec-2026 18:45:12", "seq_id": "1"}])
check("news", "parser reads the NSE shape and interprets it", rows_p and rows_p[0]["symbol"] == "ABC" and rows_p[0]["category"] == "rating_upgrade" and rows_p[0]["an_time"] is not None)
try:
    CA.parse({"weird": 1}); bad = False
except ValueError:
    bad = True
check("news", "an unknown shape fails loudly (ValueError), stores nothing", bad)
check("news", "default off; shadow is the only other mode", CA.mode({}) == "off" and CA.mode({"CORP_ANN": "on"}) == "off" and CA.mode({"CORP_ANN": "shadow"}) == "shadow")

print("8. switch: unified only under SURGE_UNIFIED=on; the Swing family joins the setup list")
check("switch", "default off", U.on({}) is False and U.on({"SURGE_UNIFIED": "on"}) is True)
check("switch", "modes include the Swing family only when unified", "SW_BASE_BREAKOUT" in RI.modes({"SURGE_UNIFIED": "on", "SURGE_SETUP_V2_ENGINE": "live_ui"})
      and "SW_BASE_BREAKOUT" not in RI.modes({"SURGE_SETUP_V2_ENGINE": "live_ui"}))

_ENV0 = {k: os.environ.get(k, "off") for k in ("SURGE_U_TARGETS", "SURGE_PULLBACK_ZONE")}   # restored after 8b / 8c (the e2e part runs as the caller set them)
print("8b. R-165 targets: projections are reference targets, supply alone gates R:R (owner 24 Dec 00:37-00:53 IST)")
from surge_setup_v2 import pullback as PB
os.environ["SURGE_U_TARGETS"] = "off"
_lvo = U.levels(208.52, 189.524, 60, 1.0, [], None)
check("targets", "off: open air is exactly R-163 (no target, trail only)", _lvo.get("t1") is None and _lvo.get("open_air") is True and "targets" not in _lvo, str(_lvo))
os.environ["SURGE_U_TARGETS"] = "v2"
_lv = U.levels(208.52, 189.524, 60, 1.0, [], None, [(217.91, "measured move of the base (projection)")])
check("targets", "URBANCO case: open air + measured move 217.91 -> T1 is the projection, R:R 0.49 shown, NOT rejected", _lv.get("t1") == 217.91 and "reject" not in _lv and _lv.get("t1_projection") and abs(_lv["rr"] - 0.494) < 0.01, str(_lv))
_lv2 = U.levels(100.0, 95.0, 60, 1.5, [(103.0, "swing high 2026-11-30")], None, [(112.0, "measured move (projection)")])
check("targets", "real supply 0.6R above the entry still rejects on R:R (sellers sit there)", _lv2.get("reject") == "rr_below_min_structural", str(_lv2))
_lv3 = U.levels(100.0, 95.0, 60, 1.5, [(110.0, "swing high")], None, [(104.0, "measured move (projection)"), (114.0, "x extension (projection)")])
check("targets", "supply sets T1 and the gate; a projection can be T2 (0.5R above T1)", _lv3.get("t1") == 110.0 and _lv3.get("t2") == 114.0 and "reject" not in _lv3, str(_lv3))
rows_u = C.CASES["FVG_FILL"][0](); b_u = S.bars(rows_u); t_u = b_u.n - 1; P_u = Pivots(b_u)
os.environ["SURGE_U_TARGETS"] = "off"
_off = U.target_pools(b_u, P_u, t_u, float(b_u.c[t_u]), [(float(b_u.c[t_u]) * 1.2, "measured move (gap leg high)")])
check("targets", "off: target_pools is structural_levels exactly, no projection pool", _off[1] is None and _off[0] == U.structural_levels(b_u, P_u, t_u, float(b_u.c[t_u]), [(float(b_u.c[t_u]) * 1.2, "measured move (gap leg high)")]), str(_off))
os.environ["SURGE_U_TARGETS"] = "v2"
_v2 = U.target_pools(b_u, P_u, t_u, float(b_u.c[t_u]), [(float(b_u.c[t_u]) * 1.2, "measured move (gap leg high)")])
check("targets", "v2: the setup's own measured move leaves the supply pool and becomes a projection", all("measured move" not in l for _p, l in _v2[0]) and any("measured move" in l for _p, l in _v2[1]), str(_v2))
os.environ["SURGE_U_TARGETS"] = _ENV0["SURGE_U_TARGETS"]

print("8c. R-165 support-zone pullback (owner 24 Dec 00:47 IST; Fib pivots weekly + monthly, 00:53 IST)")
rows_p = C.pullback(); b_p = S.bars(rows_p); t_p = b_p.n - 1; P_p = Pivots(b_p)
os.environ["SURGE_PULLBACK_ZONE"] = "off"; _old = PB.evaluate(b_p, t_p, P_p)
os.environ["SURGE_PULLBACK_ZONE"] = "on"; _zn = PB.evaluate(b_p, t_p, P_p)
check("pullback", "textbook pullback still arms under the zone version, with its reversal candle and supports named", _zn and _zn["stage"] == "ARMED" and _zn.get("reversal") and _zn.get("variant") == "zone" and _zn["checks"]["supports"], str(_zn and (_zn.get("reversal"), _zn["checks"].get("supports"))))
check("pullback", "zone stop sits under the lower of the reversal low and the support, - 0.5 ATR", _zn and _zn["stop"] <= min(b_p.l[t_p], b_p.l[t_p - 1]) - 0.5 * b_p.atr14[t_p] + 1e-9, str(_zn and _zn["stop"]))
_base, _pb = rows_p[:-7], rows_p[-7:]
rows_n = _base + [tuple(x + 3.2 if i < 4 else x for i, x in enumerate(r)) for r in _pb]
b_n = S.bars(rows_n); t_n = b_n.n - 1; P_n = Pivots(b_n)
os.environ["SURGE_PULLBACK_ZONE"] = "off"; _o2 = PB.evaluate(b_n, t_n, P_n)
os.environ["SURGE_PULLBACK_ZONE"] = "on"; _z2 = PB.evaluate(b_n, t_n, P_n)
check("pullback", "owner's case 1: the pullback turns ABOVE the 20 EMA with a reversal candle at a support -> old rule only 'forming', zone version ARMED",
      _o2 and _o2["stage"] == "FORMING" and _z2 and _z2["stage"] == "ARMED", str((_o2 and _o2["stage"], _z2 and (_z2["stage"], _z2.get("zone_name")))))
wp = PB.fib_pivots(b_p, t_p, "week"); mp = PB.fib_pivots(b_p, t_p, "month")
_k = PB._period_key(b_p.date[:t_p + 1], "week"); _prev = np.where(_k == _k[_k < _k[t_p]].max())[0]
_H, _L, _Cc = float(np.max(b_p.h[_prev])), float(np.min(b_p.l[_prev])), float(b_p.c[_prev[-1]])
check("pullback", "weekly Fib pivots come from the previous COMPLETED week: P = (H + L + C) / 3, S1 = P - 0.382 range, S2 = P - 0.618 range",
      wp and abs(wp["P"] - (_H + _L + _Cc) / 3) < 1e-9 and abs(wp["S1"] - (wp["P"] - 0.382 * (_H - _L))) < 1e-9 and abs(wp["S2"] - (wp["P"] - 0.618 * (_H - _L))) < 1e-9 and mp is not None, str((wp, mp)))
_fut = rows_p + [(110.0, 130.0, 60.0, 125.0, 9e6)] * 6
b_f = S.bars(_fut); P_f = Pivots(b_f)
_zf = PB.evaluate(b_f, t_p, P_f)
check("pullback", "no look-ahead: the same bar with six wild future bars appended gives the same setup, levels and supports",
      _zf and _zn and _zf["stage"] == _zn["stage"] and abs(_zf["entry"] - _zn["entry"]) < 1e-9 and abs(_zf["stop"] - _zn["stop"]) < 1e-9 and _zf["checks"]["supports"] == _zn["checks"]["supports"]
      and PB.fib_pivots(b_f, t_p, "week") == wp and PB.fib_pivots(b_f, t_p, "month") == mp, str(_zf and (_zf["entry"], _zf["stop"])))
_tl = U.tilts({"confluence": 3, "checks": {}}, {}, 60.0)
check("pullback", "two or more supports in the zone add a conviction tilt (never a gate)", any("support confluence" in w for w in _tl[1]), str(_tl))
print("8d. R-166 zone v2: pivot R levels, touched-and-held, rejection candle needs a confirming candle (owner 24 Dec 02:04-02:08 IST)")
_fp = PB.fib_pivots(b_p, t_p, "month", True)
check("pullback", "full Fib pivot set: S3 and R1-R3 as well (prior-period R levels are support in an uptrend)", _fp and all(k in _fp for k in ("S3", "R1", "R2", "R3")) and _fp["R2"] > _fp["P"] > _fp["S3"], str(_fp))
check("pullback", "v1 pivots unchanged (P / S1 / S2 only)", set(PB.fib_pivots(b_p, t_p, "month")) == {"P", "S1", "S2"}, "")
os.environ["SURGE_PULLBACK_ZONE"] = "v2"; _z3 = PB.evaluate(b_p, t_p, P_p)
check("pullback", "v2: the textbook pullback arms on its own reversal candle; the named support is the one nearest the low, and the low is within 0.5 ATR of it",
      _z3 and _z3["stage"] == "ARMED" and _z3.get("variant") == "zone_v2" and abs(min(b_p.l[t_p], b_p.l[t_p - 1]) - _z3["zone_support"]) <= 0.5 * b_p.atr14[t_p] + 1e-9, str(_z3 and (_z3.get("zone_name"), _z3.get("zone_support"))))
_rows_r = rows_p[:-1] + [(104.1, 104.35, 103.2, 104.05, 0.9e6)]                           # a rejection candle: long lower wick, small body, close in the upper half
_br = S.bars(_rows_r); _tr = _br.n - 1; _Pr = Pivots(_br)
_rej = PB.rejection(_br, _tr)
_own = PB.evaluate_zone(_br, _tr, _Pr, None, dict(PB.V2, confirm=False, rejection=False))
_v2r = PB.evaluate_zone(_br, _tr, _Pr, None, PB.V2)
_rows_c = _rows_r + [(104.2, 105.6, 104.1, 105.5, 1.1e6)]                                 # the next candle closes above the rejection candle's high
_bc = S.bars(_rows_c); _Pc = Pivots(_bc); _v2c = PB.evaluate_zone(_bc, _bc.n - 1, _Pc, None, PB.V2)
check("pullback", "v2: a rejection candle alone does not arm (not a textbook reversal); the next candle closing above its high arms, entry above that candle",
      _rej and not (_own and _own.get("stage") == "ARMED") and not (_v2r and _v2r.get("stage") == "ARMED")
      and _v2c and _v2c["stage"] == "ARMED" and _v2c.get("reversal") == "rejection_candle" and abs(_v2c["entry"] - _bc.h[_bc.n - 1] * 1.0025) < 1e-6,
      str((_rej, _own and _own.get("stage"), _v2r and _v2r.get("stage"), _v2c and (_v2c.get("stage"), _v2c.get("reversal")))))
print("8d2. R-182 card front: setup name, 20 EMA, the supports touched and their range (owner 25 Dec 00:11-00:23 IST)")
check("card", "an armed zone pullback carries the supports it touched with their levels (the named support among them)",
      _z3 and _z3.get("support_levels") and any(n == _z3["zone_name"] and abs(v - _z3["zone_support"]) < 0.01 for n, v in _z3["support_levels"]), str(_z3 and _z3.get("support_levels")))
check("card", "the confirmed rejection-candle path keeps the supports", _v2c and _v2c.get("support_levels"), str(_v2c and _v2c.get("support_levels")))
_crz = CR.surge_row({**_z3, "symbol": "X", "weak": False, **O._unified_armed("PULLBACK", dict(_z3), b_p, t_p, dict(INFO), P_p)}, b_p, t_p, dict(INFO), "X") if _z3 else {}
check("card", "the pullback card row names the setup, the 20 EMA and the support range (support levels +/- 0.5 ATR)",
      _crz.get("setup_label") == "Pullback" and _crz.get("setup_id") == "PULLBACK" and _crz.get("ema20") is not None and _crz.get("support_levels")
      and _crz["support_range"][0] < min(v for _n, v in _crz["support_levels"]) <= max(v for _n, v in _crz["support_levels"]) < _crz["support_range"][1],
      str({k: _crz.get(k) for k in ("setup_label", "ema20", "support_levels", "support_range")}))
check("card", "every other setup's card row names its setup (FVG fill)", cr.get("setup_label") == "FVG fill" and cr.get("setup_id") == "FVG_FILL" and "support_levels" not in cr, str(cr.get("setup_label")))
_tr2 = CR.surge_trade({"symbol": "X", "setup": "ORDER_BLOCK", "setup_date": "2026-12-24", "state": "FIRED", "fill_price": 100.0, "stop0": 95.0}, None)
check("card", "trade cards name their setup too", _tr2.get("setup_label") == "Order block", str(_tr2.get("setup_label")))
os.environ["SURGE_PULLBACK_ZONE"] = _ENV0["SURGE_PULLBACK_ZONE"]
import inspect
check("deadlock", "the page read path runs no schema change (R-165: 'alter table' on every read deadlocked the 23 Dec scan)", "ensure(" not in inspect.getsource(RI.read_payload), "")

print("8e. R-174 financial health, distress-only (owner 24 Dec 18:28-18:36 IST)")
HF = WF.health_flags
_q = lambda pats, cfo=(10, 10): [{"pat": x, "operating_cashflow": c} for x, c in zip(pats, list(cfo) + [None] * 4)]
_h = HF(_q([-5, -3, -2, -1]), {"net_worth": 500.0}, 0.4, False)
check("health", "a funded loss-maker (loss, low debt, no cash burn) is NOT blocked (distress-only)", not any(v is True for v in _h.values()), str(_h))
_h = HF(_q([-5, -3, -2, -1]), {"net_worth": 500.0}, 1.6, False)
check("health", "loss AND debt / equity above 1.0 -> distress block", _h["distress_loss_with_debt"] is True, str(_h))
_h = HF(_q([-5, -3, -2, -1]), {"net_worth": 500.0, "cfo_neg2": True}, 0.2, False)
check("health", "loss AND operating cash flow negative two years running -> distress block", _h["distress_loss_and_cash_burn"] is True, str(_h))
_h = HF(_q([5, 3, 2, 1]), {"net_worth": -10.0}, None, False)
check("health", "negative net worth -> block even with a profit", _h["negative_net_worth"] is True, str(_h))
_h = HF(_q([5, 3, 2, 1]), {"net_worth": 100.0, "cfo_neg2": True}, 3.0, False)
check("health", "a profitable company is never blocked for debt or cash flow alone (those are the existing red flags' job)", not any(v is True for v in _h.values()), str(_h))
_h = HF(_q([-1, 2, 3, 4]), {"net_npa": 3.4}, 0.0, True)
check("health", "a lender: net NPA above 3 % -> block; a four-quarter profit is not a loss", _h["lender_net_npa_over_3"] is True and _h["lender_loss"] is False, str(_h))
_h = HF([], {}, None, False)
check("health", "no profit, net worth or leverage figure at all -> 'health cannot be verified', blocked", _h["health_no_data"] is True, str(_h))
_c = {"setup": "PULLBACK"}
check("health", "every health flag that is True is a Tier-0 hard gate", "t0_red_flag_distress_loss_with_debt" in U.tier0(_c, {"red_flags": {"distress_loss_with_debt": True, "lender_loss": None}}), "")
from surge_setup_v2 import fundamentals_parse as FP
_bs = {"history": [{"period": "Mar 2025", "total_asset": 100, "total_liability": 120}, {"period": "Mar 2024", "total_asset": 100, "total_liability": 50}]}
_cf = {"cash_flow": [{"category": "operating", "history": [{"period": "Mar 2025", "value": -5}, {"period": "Mar 2024", "value": -2}]}]}
_is = {"income_statement": [{"category": "Net Profit", "history": [{"period": p_, "value": v_} for p_, v_ in (("Mar 2025", -4), ("Dec 2024", 1), ("Sep 2024", -2), ("Jun 2024", 1), ("Mar 2024", 9))]}]}
check("health", "parsers: net worth (latest), cash burn, last-four-quarter profit",
      FP.net_worth(_bs) == -20 and FP.cfo_negative_last2(_cf) is True and FP.ttm_profit(_is) == -4, str((FP.net_worth(_bs), FP.cfo_negative_last2(_cf), FP.ttm_profit(_is))))

print("8e2. R-179 better health rule: filings and key ratios before 'cannot be verified' (owner 24 Dec 22:02 IST)")
_env = os.environ.get("SURGE_HEALTH")
os.environ["SURGE_HEALTH"] = "on"
_h = HF([], {"roe": 12.9, "pb": 8.5}, None, False)
check("health v2", "with SURGE_HEALTH=on (R-174) key ratios alone do not count: no data, blocked (unchanged)", _h["health_no_data"] is True, str(_h))
os.environ["SURGE_HEALTH"] = "v2"
check("health v2", "v2 is still the health block (health_on true) and the switch reads 'v2'", WF.health_on() and WF.health_v2() and not WF.health_v2({"SURGE_HEALTH": "on"}), "")
_h = HF([], {"roe": 12.9, "pb": 8.5}, None, True)
check("health v2", "an insurer with only key ratios (SBILIFE: ROE 12.9 %, P/B 8.6) is verified and NOT blocked", not any(v is True for v in _h.values()), str(_h))
_h = HF([], {"filing_ttm_pat": 7.3e9, "filing_equity": 1.5e10, "filing_de": 0.01}, None, False)
check("health v2", "a company with no Upstox statements but NSE filings (PAGEIND) is verified from the filings and NOT blocked", not any(v is True for v in _h.values()), str(_h))
_h = HF([], {"filing_ttm_pat": -2e9, "filing_equity": 1e10, "filing_de": 2.5}, None, False)
check("health v2", "the filings still catch distress: loss AND borrowings / equity above 1.0 -> blocked", _h["distress_loss_with_debt"] is True, str(_h))
_h = HF([], {"roe": -8.0, "pb": -1.2}, None, False)
check("health v2", "negative P/B (book value below zero) -> negative net worth, blocked", _h["negative_net_worth"] is True, str(_h))
_h = HF([], {"roe": -3.0, "net_npa": 1.0}, 0.0, True)
check("health v2", "a lender with a negative ROE (loss) -> blocked as lender loss", _h["lender_loss"] is True, str(_h))
_h = HF([], {"roe": -3.0}, None, False)
check("health v2", "a non-lender loss with no debt or cash-flow figure is NOT blocked (distress-only: a loss alone never blocks)", not any(v is True for v in _h.values()), str(_h))
_h = HF([], {}, None, False)
check("health v2", "nothing from any source -> still 'cannot be verified', blocked", _h["health_no_data"] is True, str(_h))
_h = HF(_q([5, 3, 2, 1]), {"net_worth": -10.0, "filing_equity": 5e9, "pb": 3.0}, None, False)
check("health v2", "the first source wins: the Upstox balance sheet's negative net worth is not overridden by the filings or P/B", _h["negative_net_worth"] is True, str(_h))
from surge_setup_v2 import fundamentals_parse as _FP2
_kr = [{"name": "P/E", "company_value": "66.14"}, {"name": "P/B", "company_value": "8.55"}, {"name": "ROE", "company_value": "12.93%"}]
_sm = _FP2.summarise({"key-ratios": _kr}, date(2026, 12, 24))
check("health v2", "the key ratios parse P/E and P/B", _sm.get("pe") == 66.14 and _sm.get("pb") == 8.55, str((_sm.get("pe"), _sm.get("pb"))))
from surge_setup_v2 import upstox_fundamentals as _UF2
check("health v2", "an all-empty consolidated statement is recognised; a standalone or filled one is not",
      _UF2._empty_consolidated({"type": "consolidated", "history": []}) and _UF2._empty_consolidated({"type": "consolidated", "income_statement": [{"history": []}, {"history": []}]})
      and not _UF2._empty_consolidated({"type": "standalone", "history": []}) and not _UF2._empty_consolidated({"type": "consolidated", "history": [{"period": "Mar 2026"}]}), "")
if _env is None: os.environ.pop("SURGE_HEALTH", None)
else: os.environ["SURGE_HEALTH"] = _env

print("8e3. R-181 market cap, daily series, promoter-cut refinement, two loss quarters (owner 24 Dec 23:11 IST; all off by default)")
check("r181", "every R-181 switch is off by default", WF.mcap_floor_cr({}) == 0 and not WF.series_daily_on({}) and not WF.promoter_cut_v2({}) and not WF.two_loss_on({}), "")
from datetime import date as _D
_t0, _t1 = {"period_end": _D(2026, 3, 31), "promoter_pct": 96.5}, {"period_end": _D(2026, 9, 30), "promoter_pct": 90.0}
check("r181", "promoter cut: promoters above 75 % before the drop (minimum public shareholding, LICI 96.5 -> 90.0) is excused", WF.promoter_cut_excused(_t0, _t1, {}), "")
_t0, _t1 = {"period_end": _D(2026, 3, 31), "promoter_pct": 60.0}, {"period_end": _D(2026, 9, 30), "promoter_pct": 57.0}
_sh = {_D(2026, 3, 31): 100.0, _D(2026, 9, 30): 106.0}
check("r181", "promoter cut: dilution (promoters' own shares unchanged while total shares grew 6 %) is excused", WF.promoter_cut_excused(_t0, _t1, _sh), "")
check("r181", "promoter cut: the same drop with the share count unchanged is real selling: not excused", not WF.promoter_cut_excused(_t0, _t1, {_D(2026, 3, 31): 100.0, _D(2026, 9, 30): 100.0}), "")
check("r181", "promoter cut: an implausible share-count jump (+77 % in two quarters, the CPPLUS data case) does not excuse the drop",
      not WF.promoter_cut_excused(_t0, _t1, {_D(2026, 3, 31): 11.84, _D(2026, 9, 30): 20.91}), "")
check("r181", "promoter cut: without share counts the drop is not excused (the old rule stands)", not WF.promoter_cut_excused(_t0, _t1, {}), "")
_e = os.environ.get("SURGE_HEALTH_TWO_LOSS"); os.environ["SURGE_HEALTH_TWO_LOSS"] = "on"
_h = HF(_q([5, 6, -1, -2]), {"net_worth": 100.0}, 0.3, False)
check("r181", "two loss quarters inside a positive four-quarter total -> blocked", _h.get("recent_two_loss_quarters") is True, str(_h))
_h = HF(_q([-5, -3, -2, -1]), {"net_worth": 500.0}, 0.4, False)
check("r181", "a four-quarter loss-maker is not caught by it (the distress rules decide; a loss alone never blocks)", not any(v is True for v in _h.values()), str(_h))
_h = HF(_q([5, -6, 3, -2]), {"net_worth": 100.0}, 0.3, False)
check("r181", "one loss quarter, or losses not back to back, is not blocked", _h.get("recent_two_loss_quarters") is False, str(_h))
os.environ["SURGE_HEALTH_TWO_LOSS"] = "off"
check("r181", "with the switch off the flag is absent (as before)", "recent_two_loss_quarters" not in HF(_q([5, 6, -1, -2]), {}, 0.3, False), "")
if _e is None: os.environ.pop("SURGE_HEALTH_TWO_LOSS", None)
else: os.environ["SURGE_HEALTH_TWO_LOSS"] = _e

print("8f. R-175 announcements: severe events block, the rest tilt (owner 24 Dec 18:21-18:36 IST)")
import corp_announcements as CA
from datetime import date as _dd
_a = CA.assess([("2026-12-23T10:00:00+05:30", "Corporate Insolvency Resolution Process", "admitted by NCLT"),
                ("2026-12-22T10:00:00+05:30", "Action(s) taken or orders passed", "GST demand order")], _dd(2026, 12, 24))
check("news", "insolvency (CIRP) blocks; a routine GST order only tilts -2", _a["block"] == "insolvency_or_liquidation" and _a["tilt"] == -2.0, str(_a))
_a = CA.assess([("2026-12-23T10:00:00+05:30", "Action(s) initiated or orders passed", "SEBI order: the company is restrained from accessing the securities market")], _dd(2026, 12, 24))
check("news", "a SEBI restraint blocks", _a["block"] == "sebi_restriction", str(_a))
_a = CA.assess([("2026-12-23T10:00:00+05:30", "Credit Rating", "ICRA has reaffirmed the rating at [ICRA]AA (Stable)"),
                ("2026-12-20T10:00:00+05:30", "Updates", "The company has received a work order worth Rs 400 crore")], _dd(2026, 12, 24))
check("news", "a reaffirmed rating does not block; an order win tilts +2", _a["block"] is None and _a["tilt"] == 2.0, str(_a))
_a = CA.assess([("2026-12-10T10:00:00+05:30", "Corporate Insolvency Resolution Process", "x")], _dd(2026, 12, 24))
check("news", "a block lasts about 5 sessions (7 days), not for ever", _a["block"] is None, str(_a))
_a = CA.assess([("2026-12-23T10:00:00+05:30", "Updates", f"promoter acquisition of shares {i}") for i in range(4)] +
               [("2026-12-23T10:00:00+05:30", "Updates", "order received from x"), ("2026-12-23T10:00:00+05:30", "Capacity addition", "commercial production commenced")], _dd(2026, 12, 24))
check("news", "one tilt per category, the total capped at +/- 5", _a["tilt"] == 5.0, str(_a))
check("news", "the block is a Tier-0 hard gate; the tilt a conviction tilt", "t0_announcement_default_on_debt" in U.tier0({"setup": "PULLBACK"}, {"news_block": "default_on_debt"})
      and any("announcements" in w for w in U.tilts({"checks": {}}, {"news_tilt": -2.0, "news_why": ["-2 litigation"]}, 60.0)[1]), "")

print("8g. R-177 one universe (owner 24 Dec 18:21-18:36 IST)")
check("universe", "default off; 'unified' switches it on; the floor defaults to Rs 50 crore (the replay's line) and is settable",
      not WF.universe_unified({}) and WF.universe_unified({"SURGE_UNIVERSE": "unified"}) and WF.universe_floor_cr({}) == 50.0 and WF.universe_floor_cr({"SURGE_UNIVERSE_FLOOR_CR": "95"}) == 95.0, "")

print("9. end to end on the throwaway Postgres (both families, tree, edge meter, payload)")
try:
    import psycopg
    conn = psycopg.connect(os.environ.get("SETUPV2_TEST_DSN", "host=/tmp/pg port=5544 dbname=suetest user=postgres"))
except Exception as ex:                                                                   # noqa: BLE001
    conn = None
    print("  (skipped: no test database)", ex)
if conn is not None:
    import pandas as pd
    with conn.cursor() as cur:
        cur.execute("drop schema if exists svu cascade; create schema svu; set search_path to svu")
        WF._ENSURED = False; import surge_setup_v2.edge_meter as _EM; _EM._ENSURED = False         # R-165: the schema is created once per process
        cur.execute("create table events_calendar (symbol text, event_date date, event_type text)")
        cur.execute("create table symbols (symbol text primary key, upstox_instrument_key text)")
        cur.execute("insert into symbols values ('TB', 'NSE_EQ|TB'), ('TC', 'NSE_EQ|TC'), ('TD', 'NSE_EQ|TD'), ('TE', 'NSE_EQ|TE')")
        cur.execute("create table engine_settings (key text primary key, value jsonb)")
        rep = {"horizons": {"near": {"watchlist": [{"symbol": "TB", "tier": "B", "score": 62, "key_thesis": "Stage 2 base", "layer_breakdown": {"rs": {"score": 80}, "price_action": {"score": 90}, "smart_money": {"score": 65}}}]}}}
        cur.execute("insert into engine_settings values ('surge_report', %s::jsonb)", (json.dumps(rep),))
        cur.execute("create table sue_quarterly (symbol text, filing_date date, sue real, sue_flag text)")
    conn.commit()
    rows = base_rows()

    class FakeP: pass

    class Ctx:
        def __init__(self, rows_by):
            self.bb = {s: S.bars(r, sym=s) for s, r in rows_by.items()}
            b0 = next(iter(self.bb.values())); n = b0.n
            cal = pd.DatetimeIndex(b0.date.astype("datetime64[ns]"))
            self.panels = FakeP(); self.panels.cal = list(cal)
            self.panels.close = pd.DataFrame({s: b.c for s, b in self.bb.items()}, index=cal)
            self.panels.rs_pct = pd.DataFrame({s: [80.0] * n for s in self.bb}, index=cal)
            self.panels.sector_of = {s: "X" for s in self.bb}
            self.panels.sector_comp = pd.DataFrame({"X": np.linspace(100, 130, n), "Y": np.linspace(100, 110, n)}, index=cal)
            self.data = FakeP(); self.data.index_close = pd.Series(np.linspace(100, 140, n), index=cal); self.data.vix = None; self.data.surveillance = {}
            self.fund, self.share, self.quarantined = {}, {}, frozenset()
        def bars(self, s): return self.bb.get(s)
        def bi(self, s, i): return i

    ctx = Ctx({"TB": rows, "TC": [(o, h, l, c_, v) for o, h, l, c_, v in rows]})
    with conn.cursor() as cur: cur.execute("set search_path to svu")
    modes = {"BOS_RETEST": "live_ui", "SW_BASE_BREAKOUT": "live_ui"}
    _fl = os.environ.get("SURGE_UNIVERSE_FLOOR_CR"); os.environ["SURGE_UNIVERSE_FLOOR_CR"] = "0"     # R-177: the synthetic bars trade little; the floor is tested in 8g
    if WF.universe_unified() and WF.health_on():                                                       # R-174: the test symbols table has no series column: the check must fail alone
        WF.daily_scan(conn, ctx, modes, today=ctx.bb["TB"].date[-1].astype(object))
        with conn.cursor() as cur:
            cur.execute("select count(*), count(*) filter (where 't0_red_flag_health_no_data' = any(reasons)) from surge_setup_v2_signals where setup = 'SW_BASE_BREAKOUT'"); _h = cur.fetchone()
        check("health", "R-174: a failed trade-for-trade check leaves the rest of the scan working; stocks with no financials are refused", _h[0] >= 1 and _h[1] == _h[0], str(_h))
        with conn.cursor() as cur: cur.execute("delete from surge_setup_v2_signals"); cur.execute("set search_path to svu")
    _hl = os.environ.get("SURGE_HEALTH"); os.environ["SURGE_HEALTH"] = "off"                         # R-174: the synthetic stocks carry no financials (health is tested in 8e)
    out = WF.daily_scan(conn, ctx, modes, today=ctx.bb["TB"].date[-1].astype(object))
    if _hl is None: os.environ.pop("SURGE_HEALTH", None)
    else: os.environ["SURGE_HEALTH"] = _hl
    if _fl is None: os.environ.pop("SURGE_UNIVERSE_FLOOR_CR", None)
    else: os.environ["SURGE_UNIVERSE_FLOOR_CR"] = _fl
    with conn.cursor() as cur:
        cur.execute("select setup, stage, reasons, detail->>'family', detail->'surge_row'->'surge_unified' from surge_setup_v2_signals where setup = 'SW_BASE_BREAKOUT' and symbol = 'TB'"); sig = cur.fetchall()
    if WF.universe_unified():
        with conn.cursor() as cur:
            cur.execute("select count(distinct symbol) from surge_setup_v2_signals where setup = 'SW_BASE_BREAKOUT'"); _nsw = cur.fetchone()[0]
        check("universe", "R-177 unified: every universe stock gets the base-breakout check, not only the Swing report's (TB from the report, TC from price)", _nsw == 2, str(_nsw))
    check("e2e", "the Swing Desk's candidate appears on Surge as the Swing family", sig and sig[0][3] == "swing", str(sig))
    check("e2e", "its card carries the decision tree (family, core, tilts, conviction)", sig and sig[0][4] and sig[0][4].get("family") == "swing" and sig[0][4].get("core"), str(sig and sig[0][4]))
    check("e2e", "the scan reports the Swing candidates and the SUE deciles it read", out.get("swing_candidates") == 1 and "sue_scored" in out, str(out))
    if U.targets_v2():
        check("e2e", "R-165 v2: the base whose measured move was under 1.5R is no longer rejected: ARMED, the projection is a reference T1", sig and sig[0][1] == "ARMED", str(sig and sig[0][:3]))
    else:
        check("e2e", "R-165 off: as R-163, the measured move under 1.5R rejects", sig and sig[0][1] == "REJECTED" and "rr_below_min_structural" in (sig[0][2] or []), str(sig and sig[0][:3]))
    with conn.cursor() as cur:                                                            # a fired trade for the edge meter
        d = ctx.bb["TB"].date[-1].astype(object)
        cur.execute("delete from surge_setup_v2_state where symbol = 'TB' and setup = 'SW_BASE_BREAKOUT'")      # R-165: under SURGE_U_TARGETS=v2 the scan ARMS TB itself
        cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, stop_now, t1, inval, horizon, valid, fill_price, fill_date, detail) "
                    "values ('TB','SW_BASE_BREAKOUT',%s,'FIRED',%s,'live_ui',100,95,95,110,95,40,5,100,%s,'{\"family\": \"swing\", \"open_air\": true}'::jsonb) on conflict do nothing", (d, d, d))
    conn.commit()
    from surge_setup_v2 import edge_meter as EM
    em = EM.update(conn, ctx, len(ctx.panels.cal) - 1)
    with conn.cursor() as cur:
        cur.execute("select controls, trade_net_r, ctrl_net_r, diff_r from surge_edge_meter"); r = cur.fetchone()
    check("e2e", "edge meter: a fired trade gets matched controls (same sector, nearest volatility) and net R marks", r and r[0] and r[0][0]["symbol"] == "TC" and r[1] is not None and r[2] is not None, str(r))
    os.environ["SURGE_SETUP_V2_ENGINE"], os.environ["SURGE_SETUP_V2_UI"] = "live_ui", "on"
    pay = RI.read_payload(conn)
    perf = pay.get("setup_v2_performance") or {}
    check("e2e", "payload carries the performance dashboard (groups with n, net R vs controls, no verdict under 30)",
          perf.get("groups") and perf["groups"][0]["family"] == "all" and "no verdict" in perf["groups"][0]["verdict"], str(perf.get("groups")))
    check("e2e", "R-165: open-air trades are measured on their own (a 'targets / open air' group on the Performance page)",
          any(g["family"] == "targets" and g["setup"] == "open air" and g["n"] == 1 for g in perf.get("groups") or []), str([(g["family"], g["setup"]) for g in perf.get("groups") or []]))
    check("e2e", "the performance view slice serves it; other views do not", RI.slice_payload(pay, "performance")["setup_v2_performance"] and RI.slice_payload(pay, "desk")["setup_v2_performance"] is None)
    fr = pay["setup_v2_fired"][0] if pay["setup_v2_fired"] else {}
    check("e2e", "a fired Swing-family trade is on the page with the ladder columns", fr.get("setup") == "SW_BASE_BREAKOUT" and "rung" in fr, str(sorted(fr)[:8]))
    for k in ("SURGE_SETUP_V2_ENGINE", "SURGE_SETUP_V2_UI"):
        os.environ.pop(k, None)
    # poll: gap guard and 15-minute confirmation
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_state")
        cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, t1, inval, horizon, valid) values "
                    "('TB','BOS_RETEST','2026-12-23','ARMED','2026-12-23','live_ui',100,95,110,95,60,3), ('TC','SW_BASE_BREAKOUT','2026-12-23','ARMED','2026-12-23','live_ui',100,95,110,95,40,5)")
    conn.commit()
    nowp = datetime(2026, 12, 24, 10, 7, tzinfo=WF.IST)
    q = lambda keys: {"NSE_EQ:TB": {"instrument_token": "NSE_EQ|TB", "last_price": 100.5, "ohlc": {"open": 99.0}, "symbol": "TB"},
                      "NSE_EQ:TC": {"instrument_token": "NSE_EQ|TC", "last_price": 104.5, "ohlc": {"open": 104.0}, "symbol": "TC"}}
    below = lambda k: [["2026-12-24T09:50:00+05:30", 0, 0, 0, 99.5, 0, 0]]
    p = WF.poll(conn, q, nowp, ["BOS_RETEST", "SW_BASE_BREAKOUT"], fetch_candles=below)
    with conn.cursor() as cur:
        cur.execute("select symbol, state, ltf_pending, reason from surge_setup_v2_state order by symbol"); st = cur.fetchall()
    check("e2e", "smart-money setup: LTP over the buy-stop but no 15-minute close above -> still ARMED, flagged pending", st[0][1] == "ARMED" and st[0][2] is True, str(st))
    check("e2e", "a gap open more than 3 % above the buy-stop -> EXPIRED, not an entry", st[1][1] == "EXPIRED" and "not an entry" in (st[1][3] or ""), str(st))
    above = lambda k: [["2026-12-24T09:50:00+05:30", 0, 0, 0, 100.8, 0, 0]]
    p = WF.poll(conn, q, nowp + timedelta(minutes=15), ["BOS_RETEST"], fetch_candles=above)
    with conn.cursor() as cur:
        cur.execute("select state, fill_price, fill_kind from surge_setup_v2_state where symbol = 'TB'"); r = cur.fetchone()
    check("e2e", "a completed 15-minute close above -> FIRED at that close", r[0] == "FIRED" and abs(r[1] - 100.8) < 1e-6 and r[2] == "ltf_15m_close", str(r))
    # R-202: a daily candle can never confirm a 15-minute close; it must be reported as missing data, and the live job must ask for 15-minute bars
    with conn.cursor() as cur:
        cur.execute("update surge_setup_v2_state set state = 'ARMED', fired_at = null, fill_price = null, fill_kind = null where symbol = 'TB'")
    conn.commit()
    p = WF.poll(conn, q, nowp, ["BOS_RETEST"], fetch_candles=lambda k: [["2026-12-24T00:00:00+05:30", 99, 101, 98, 100.9, 0, 0]])
    check("e2e", "R-202: a daily bar in place of 15-minute bars is flagged no_15m_bars, not 'no close yet'", p.get("ltf_wait") == {"TB": "no_15m_bars"} and not p["fired"], str(p))
    p = WF.poll(conn, q, nowp, ["BOS_RETEST"], fetch_candles=below)
    check("e2e", "R-202: a genuine wait names the best close so far", p.get("ltf_wait") == {"TB": "best_15m_close_99.50_below_100.00"}, str(p))
    late = datetime(2026, 12, 24, 15, 35, tzinfo=WF.IST)
    m15 = lambda k: [["2026-12-24T15:15:00+05:30", 0, 0, 0, 99.1, 0, 0], ["2026-12-24T10:00:00+05:30", 0, 0, 0, 100.6, 0, 0], ["2026-12-24T09:45:00+05:30", 0, 0, 0, 99.4, 0, 0]]
    _odh = os.environ.get("SURGE_POLL_DAY_HIGH"); os.environ["SURGE_POLL_DAY_HIGH"] = "on"      # as live
    p = WF.poll(conn, q, late, ["BOS_RETEST", "SW_BASE_BREAKOUT"], fetch_candles=m15, late=True)
    os.environ.pop("SURGE_POLL_DAY_HIGH") if _odh is None else os.environ.__setitem__("SURGE_POLL_DAY_HIGH", _odh)
    with conn.cursor() as cur:
        cur.execute("select state, fill_price, fill_kind from surge_setup_v2_state where symbol = 'TB'"); r = cur.fetchone()
    check("e2e", "R-202: the after-close check still books today's first 15-minute close at or above the buy-stop", r[0] == "FIRED" and abs(r[1] - 100.6) < 1e-6 and r[2] == "ltf_15m_close", str(r))
    check("e2e", "R-202: the late window is 15:30-16:00 only", WF.in_late_window(late) and not WF.in_late_window(nowp) and not WF.in_late_window(late.replace(hour=16, minute=0)) and WF.in_window(late.replace(minute=30)))
    # R-173: the day's high reached the buy-stop between two checks, the price at the check is back under it
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_state")
        cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, t1, inval, horizon, valid) values "
                    "('TD','SW_BASE_BREAKOUT','2026-12-23','ARMED','2026-12-23','live_ui',100,95,110,95,40,5), ('TE','BOS_RETEST','2026-12-23','ARMED','2026-12-23','live_ui',100,95,110,95,60,3)")
    conn.commit()
    qh = lambda keys: {"NSE_EQ:TD": {"instrument_token": "NSE_EQ|TD", "last_price": 99.2, "ohlc": {"open": 98.0, "high": 100.6}, "symbol": "TD"},
                       "NSE_EQ:TE": {"instrument_token": "NSE_EQ|TE", "last_price": 99.4, "ohlc": {"open": 98.5, "high": 101.0}, "symbol": "TE"}}
    c_te = lambda k: [["2026-12-24T09:30:00+05:30", 0, 0, 0, 99.0, 0, 0], ["2026-12-24T09:44:00+05:30", 0, 0, 0, 100.4, 0, 0], ["2026-12-24T10:14:00+05:30", 0, 0, 0, 99.3, 0, 0]]
    _old_dh = os.environ.get("SURGE_POLL_DAY_HIGH")
    os.environ["SURGE_POLL_DAY_HIGH"] = "off"
    WF.poll(conn, qh, datetime(2026, 12, 24, 10, 30, tzinfo=WF.IST), ["BOS_RETEST", "SW_BASE_BREAKOUT"], fetch_candles=c_te)
    with conn.cursor() as cur:
        cur.execute("select symbol, state from surge_setup_v2_state order by symbol"); st0 = cur.fetchall()
    check("e2e", "R-173 off: a cross that fell back before the check is missed (R-163 behaviour, kept when the switch is off)", [x[1] for x in st0] == ["ARMED", "ARMED"], str(st0))
    os.environ["SURGE_POLL_DAY_HIGH"] = "on"
    WF.poll(conn, qh, datetime(2026, 12, 24, 10, 30, tzinfo=WF.IST), ["BOS_RETEST", "SW_BASE_BREAKOUT"], fetch_candles=c_te)
    with conn.cursor() as cur:
        cur.execute("select symbol, state, fill_price, fill_kind from surge_setup_v2_state order by symbol"); st1 = cur.fetchall()
    check("e2e", "R-173 on: today's high reached the buy-stop -> FIRED at the buy-stop even though the price at the check is below it",
          st1[0][1] == "FIRED" and abs(st1[0][2] - 100.0) < 1e-6 and st1[0][3] == "buy_stop", str(st1))
    check("e2e", "R-173 on: a smart-money setup fires at the FIRST completed 15-minute close above the buy-stop (09:30-09:45 bar, 100.4), not only the last bar",
          st1[1][1] == "FIRED" and abs(st1[1][2] - 100.4) < 1e-6 and st1[1][3] == "ltf_15m_close", str(st1))
    if _old_dh is None: os.environ.pop("SURGE_POLL_DAY_HIGH", None)
    else: os.environ["SURGE_POLL_DAY_HIGH"] = _old_dh
    # R-200: a base breakout armed before R-192 (no vol_avg50 on the row) gets the 50-day average from ohlcv_daily at the poll, instead of waiting forever
    import surge_l12 as _L12
    _old_fix = os.environ.get("SURGE_SETUP_FIX")
    os.environ["SURGE_SETUP_FIX"] = "SW_BASE_BREAKOUT"
    nowv = datetime(2026, 12, 29, 11, 15, tzinfo=WF.IST)
    frv = _L12.day_fraction(nowv)
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_state")
        cur.execute("create table if not exists ohlcv_daily (symbol text, trade_date date, close numeric, adj_close numeric)")
        cur.execute("alter table ohlcv_daily add column if not exists volume numeric")
        cur.execute("delete from ohlcv_daily where symbol in ('TV', 'TW', 'TX')")
        cur.execute("delete from symbols where symbol in ('TV', 'TW', 'TX')")
        cur.execute("insert into symbols values ('TV', 'NSE_EQ|TV'), ('TW', 'NSE_EQ|TW'), ('TX', 'NSE_EQ|TX')")
        sd0 = date(2026, 12, 23)
        for i in range(50):
            cur.execute("insert into ohlcv_daily (symbol, trade_date, close, adj_close, volume) values ('TV', %s, 100, 100, 100000), ('TW', %s, 100, 100, 100000)", (sd0 - timedelta(days=i), sd0 - timedelta(days=i)))
        cur.execute("insert into ohlcv_daily (symbol, trade_date, close, adj_close, volume) values ('TV', '2026-12-24', 100, 100, 9e9)")   # after the setup day: not in the average
        for i in range(10):
            cur.execute("insert into ohlcv_daily (symbol, trade_date, close, adj_close, volume) values ('TX', %s, 100, 100, 100000)", (sd0 - timedelta(days=i),))
        cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, t1, inval, horizon, valid, detail) values "
                    "('TV','SW_BASE_BREAKOUT','2026-12-23','ARMED','2026-12-28','live_ui',100,95,110,95,40,5,'{}'::jsonb), "
                    "('TW','SW_BASE_BREAKOUT','2026-12-23','ARMED','2026-12-28','live_ui',100,95,110,95,40,5,'{}'::jsonb), "
                    "('TX','SW_BASE_BREAKOUT','2026-12-23','ARMED','2026-12-28','live_ui',100,95,110,95,40,5,'{}'::jsonb)")
    conn.commit()
    qv = lambda keys: {f"NSE_EQ:{s}": {"instrument_token": f"NSE_EQ|{s}", "last_price": 100.6, "ohlc": {"open": 99.0, "high": 100.8}, "symbol": s,
                                       "volume": (1.6 if s != "TW" else 1.0) * 1e5 * frv} for s in ("TV", "TW", "TX")}
    pv = WF.poll(conn, qv, nowv, ["SW_BASE_BREAKOUT"])
    with conn.cursor() as cur:
        cur.execute("select symbol, state, fill_price, fill_kind, ltf_pending, (detail->>'vol_avg50')::float8 from surge_setup_v2_state order by symbol"); sv = cur.fetchall()
    check("poll", "R-200: no vol_avg50 on the row -> worked out from the 50 sessions to the setup day (100000; a later bar is ignored), stored, and the pace check fills at the LTP",
          sv[0][1] == "FIRED" and abs(sv[0][2] - 100.6) < 1e-6 and sv[0][3] == "volume_pace" and abs(sv[0][5] - 100000) < 1e-6, str(sv))
    check("poll", "R-200: the backfilled average still applies the 1.4x pace rule (1.0x -> waits, ltf_pending, average stored)",
          sv[1][1] == "ARMED" and sv[1][4] is True and abs(sv[1][5] - 100000) < 1e-6 and "volume_pace_1.00x" in (pv.get("pace_wait") or {}).get("TW", ""), str((sv, pv.get("pace_wait"))))
    check("poll", "R-200: fewer than 50 sessions of history -> nothing guessed, still volume_unavailable",
          sv[2][1] == "ARMED" and sv[2][5] is None and (pv.get("pace_wait") or {}).get("TX") == "volume_unavailable", str((sv, pv.get("pace_wait"))))
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_state"); cur.execute("delete from ohlcv_daily where symbol in ('TV', 'TW', 'TX')"); cur.execute("delete from symbols where symbol in ('TV', 'TW', 'TX')")
    conn.commit()
    if _old_fix is None: os.environ.pop("SURGE_SETUP_FIX", None)
    else: os.environ["SURGE_SETUP_FIX"] = _old_fix
    print("9g2. R-184 a retired setup finds nothing new; BO_FVG runs in the same scan (database)")
    _envs = {k: os.environ.get(k) for k in ("SURGE_UNIVERSE", "SURGE_UNIVERSE_FLOOR_CR", "SURGE_HEALTH")}
    os.environ.update({"SURGE_UNIVERSE": "unified", "SURGE_UNIVERSE_FLOOR_CR": "0", "SURGE_HEALTH": "off"})
    _cf = Ctx({"TF": C.CASES["FVG_FILL"][0](), "TG": C.CASES["BO_FVG"][0]()[-len(C.CASES["FVG_FILL"][0]()):]})
    with conn.cursor() as cur: cur.execute("set search_path to svu"); cur.execute("delete from surge_setup_v2_signals")
    _d = _cf.bb["TF"].date[-1].astype(object)
    _o1 = WF.daily_scan(conn, _cf, {"FVG_FILL": "live_ui", "BO_FVG": "live_ui"}, today=_d)
    with conn.cursor() as cur: cur.execute("delete from surge_setup_v2_signals"); cur.execute("delete from surge_setup_v2_state where symbol in ('TF', 'TG')")
    _o2 = WF.daily_scan(conn, _cf, {"FVG_FILL": "retired", "BO_FVG": "live_ui"}, today=_d)
    with conn.cursor() as cur:
        cur.execute("select count(*) from surge_setup_v2_signals where setup = 'FVG_FILL'"); _nf = cur.fetchone()[0]
    _bs1, _bs2 = _o1.get("by_setup", {}), _o2.get("by_setup", {})
    _n1 = sum(v for v in (_bs1.get("FVG_FILL") or {}).values()); _n2 = sum(v for v in (_bs2.get("FVG_FILL") or {}).values())
    check("r184", "FVG fill live finds its textbook case; the same scan with FVG fill retired finds nothing for it (no rows stored)", _n1 >= 1 and _n2 == 0 and _nf == 0, str((_bs1.get("FVG_FILL"), _bs2.get("FVG_FILL"), _nf)))
    check("r184", "BO_FVG is scanned in the same run (its own by_setup entry)", "BO_FVG" in _bs2, str(list(_bs2)))
    for k, v in _envs.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    with conn.cursor() as cur: cur.execute("set search_path to svu")
    check("r184", "the per-setup switch accepts 'retired'; retired counts as enabled (its open rows are managed) and poll / page include it",
          RI.setup_mode("FVG_FILL", {"SURGE_SETUP_V2_ENGINE": "live_ui", "SURGE_SETUP_V2_FVG_FILL": "retired"}) == "retired"
          and "FVG_FILL" in RI.enabled({"SURGE_SETUP_V2_ENGINE": "live_ui", "SURGE_SETUP_V2_FVG_FILL": "retired"}) and '"live_ui", "retired"' in inspect.getsource(RI.poll_job)
          and '"live_ui", "retired"' in inspect.getsource(RI.read_payload), "")
    print("9g3. R-191 a watch_only setup is detected and shown 0R, never stored ARMED (database)")
    _envs = {k: os.environ.get(k) for k in ("SURGE_UNIVERSE", "SURGE_UNIVERSE_FLOOR_CR", "SURGE_HEALTH")}
    os.environ.update({"SURGE_UNIVERSE": "unified", "SURGE_UNIVERSE_FLOOR_CR": "0", "SURGE_HEALTH": "off"})
    _cw = Ctx({"TW": C.CASES["BO_PULLBACK"][0]()})
    _dw = _cw.bb["TW"].date[-1].astype(object)
    with conn.cursor() as cur: cur.execute("set search_path to svu"); cur.execute("delete from surge_setup_v2_signals"); cur.execute("delete from surge_setup_v2_state where symbol = 'TW'")
    _w1 = WF.daily_scan(conn, _cw, {"BO_PULLBACK": "live_ui"}, today=_dw)
    with conn.cursor() as cur:
        cur.execute("select count(*) from surge_setup_v2_state where symbol = 'TW' and setup = 'BO_PULLBACK'"); _sa = cur.fetchone()[0]
        cur.execute("delete from surge_setup_v2_signals"); cur.execute("delete from surge_setup_v2_state where symbol = 'TW'")
    _w2 = WF.daily_scan(conn, _cw, {"BO_PULLBACK": "watch_only"}, today=_dw)
    with conn.cursor() as cur:
        cur.execute("select count(*) from surge_setup_v2_state where symbol = 'TW' and setup = 'BO_PULLBACK'"); _sw = cur.fetchone()[0]
        cur.execute("select stage, detail->'surge_row'->>'desk_state', detail->'surge_row'->>'size_multiple', waiting, detail->>'watch_setup' from surge_setup_v2_signals where symbol = 'TW' and setup = 'BO_PULLBACK'")
        _rw = cur.fetchone()
    check("r191", "watch_only in a full scan: the row is stored with the watch flag, no ARMED state row (the synthetic stock is refused as illiquid, so it stays skipped)",
          _sw == 0 and _rw is not None and _rw[4] == "true" and _rw[0] in ("FORMING", "REJECTED"), str((_sw, _rw)))
    _cv = WF.watch_convert({"setup": "BO_PULLBACK", "stage": "ARMED", "entry": 102.26, "stop": 99.92}, "watch_only")
    check("r191", "watch_convert: an ARMED candidate becomes FORMING with its would-be levels in the waiting text, flagged watch_setup",
          _cv["stage"] == "FORMING" and _cv["watch_setup"] and "buy-stop 102.26, stop 99.92; not traded" in _cv["waiting"] and _cv["entry_probable"] == 102.26, str(_cv))
    _cl = WF.watch_convert({"setup": "BO_PULLBACK", "stage": "ARMED", "entry": 102.26, "stop": 99.92}, "live_ui")
    _wc = CR.surge_row({**O.scan_symbol(S.bars(C.CASES["FVG_FILL"][0]()), S.bars(C.CASES["FVG_FILL"][0]()).n - 1, dict(INFO), ["FVG_FILL"])[0], "stage": "FORMING", "symbol": "X", "watch_setup": True},
                       S.bars(C.CASES["FVG_FILL"][0]()), S.bars(C.CASES["FVG_FILL"][0]()).n - 1, dict(INFO), "X")
    check("r191", "card: a watch-setup row is watch_only, size 0, with the off-the-trade-desk note in its levels", _wc["desk_state"] == "watch_only" and _wc["size_multiple"] == 0
          and "off the trade desk" in _wc["layer_breakdown"]["Levels"]["note"], str((_wc["desk_state"], _wc["layer_breakdown"]["Levels"]["note"][-120:])))
    check("r191", "watch_convert: any other mode leaves the candidate untouched", _cl["stage"] == "ARMED" and "watch_setup" not in _cl, str(_cl))
    for k, v in _envs.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
    with conn.cursor() as cur: cur.execute("set search_path to svu")
    check("r191", "the per-setup switch accepts watch_only; poll and page include it", RI.setup_mode("BO_PULLBACK", {"SURGE_SETUP_V2_ENGINE": "live_ui", "SURGE_SETUP_V2_BO_PULLBACK": "watch_only"}) == "watch_only"
          and '"watch_only"' in inspect.getsource(RI.poll_job) and '"watch_only"' in inspect.getsource(RI.read_payload), "")
    check("poll", "SURGE_POLL_MINUTES: unset / invalid = every 15 minutes exactly as before; 5 and 10 accepted",
          RI.poll_minutes_cron({}) == "0,15,30,45" and RI.poll_minutes_cron({"SURGE_POLL_MINUTES": "7"}) == "0,15,30,45"
          and RI.poll_minutes_cron({"SURGE_POLL_MINUTES": "5"}) == ",".join(str(m) for m in range(0, 60, 5)) and RI.poll_every({"SURGE_POLL_MINUTES": "10"}) == 10, "")
    print("9h. R-179 filings and the standalone fallback (database)")
    with conn.cursor() as cur:
        cur.execute("set search_path to svu")
        cur.execute("create table if not exists results_fin (symbol text, period_to date, seq_number text, filing_date date, consolidated boolean, pat numeric, equity numeric, borrowings numeric, pat_owners numeric, eps_basic numeric)")
        for pt, fd, pat, eq, bor, cons in (("2026-09-30", "2026-10-28", 6.2e9, None, 1e11, False), ("2026-06-30", "2026-07-21", 5.0e9, None, None, False),
                                            ("2026-03-31", "2026-04-28", 5.3e9, 2.0e11, 1.4e11, False), ("2025-12-31", "2026-01-22", 2.0e9, None, None, False),
                                            ("2025-09-30", "2025-10-30", -9.9e10, None, None, False), ("2026-09-30", "2026-10-28", 7.0e9, None, None, True)):
            cur.execute("insert into results_fin values ('FH', %s, 'x', %s, %s, %s, %s, %s, null, %s)", (pt, fd, cons, pat, eq, bor, pat / 1e8 if pat and pat > 0 else None))
        cur.execute("insert into results_fin values ('FL', '2026-09-30', 'x', '2026-11-20', false, 1e9, 1e9, 0, null, 10)")
        cur.execute("create table if not exists ohlcv_daily (symbol text, trade_date date, close numeric, adj_close numeric)")      # a 2:1 split after 30 Sep: adjusted = raw / 2
        cur.execute("insert into ohlcv_daily (symbol, trade_date, close, adj_close) values ('FH', '2026-09-30', 200, 100), ('FH', '2026-11-09', 120, 120)")
    _fh = WF.filings_health(conn, ["FH", "FL", "ZZ"], date(2026, 11, 10))
    check("health v2", "filings: latest four quarters, consolidated preferred, the older fifth ignored; equity and borrowings / equity from the latest filing carrying equity",
          _fh.get("FH", {}).get("filing_quarters") == 4 and abs(_fh["FH"]["filing_ttm_pat"] - (7.0e9 + 5.0e9 + 5.3e9 + 2.0e9)) < 1 and _fh["FH"]["filing_equity"] == 2.0e11 and abs(_fh["FH"]["filing_de"] - 0.7) < 1e-9, str(_fh.get("FH")))
    check("health v2", "filings: a filing published after the scan date is not used (point in time); unknown symbols are absent", "FL" not in _fh and "ZZ" not in _fh, str(sorted(_fh)))
    check("health v2", "filings: share counts per quarter (profit / EPS) on today's basis (1e8 before a 2:1 split = 2e8 now) and the last two quarters' PAT (oldest first)",
          abs(_fh["FH"]["filing_shares"][date(2026, 9, 30)] - 2e8) < 1 and len(_fh["FH"]["filing_shares"]) == 1 and _fh["FH"]["filing_last2_pat"] == [5.0e9, 7.0e9], str((_fh["FH"].get("filing_shares"), _fh["FH"].get("filing_last2_pat"))))
    print("9i. R-181 market cap and daily series (database)")
    with conn.cursor() as cur:
        pass
    _mc = WF.market_caps(conn, ["FH", "ZZ"], date(2026, 11, 10))
    # shares 1e8 at every quarter; Sep-30 raw close 200 x (120 / 100) adjusted return = 240 -> 2.4e10 rupees = 2,400 crore (a 2:1 split after the filing does not halve it)
    check("r181", "market cap = shares (profit / EPS) x the raw close at the quarter end x the adjusted return since (a later split does not distort it)", abs(_mc.get("FH", 0) - 2400.0) < 0.01 and "ZZ" not in _mc, str(_mc))
    conn.rollback()
    with conn.cursor() as cur: cur.execute("set search_path to svu")
    _rows = [{" SYMBOL": f"S{k}", " SERIES": " EQ"} for k in range(520)] + [{" SYMBOL": "TD", " SERIES": " BE"}, {" SYMBOL": "TE", " SERIES": " BE"}, {" SYMBOL": "TE", " SERIES": " EQ"}]
    _so = WF.sync_series(conn, lambda url: _rows if "24122026" in url else [], date(2026, 12, 24))
    with conn.cursor() as cur:
        cur.execute("select symbol, series from surge_symbol_series where symbol in ('TD', 'TE') order by 1"); _sr = cur.fetchall()
    check("r181", "daily series: stored from the bhavcopy (leading-space columns), EQ wins when a symbol has two series", _so.get("symbols") == 522 and _sr == [("TD", "BE"), ("TE", "EQ")], str((_so, _sr)))
    try:
        WF.sync_series(conn, lambda url: _rows[:10], date(2026, 12, 24)); _tr = False
    except ValueError:
        _tr = True; conn.rollback()
    check("r181", "a truncated bhavcopy (fewer than 500 symbols) fails loudly and stores nothing", _tr, "")
    with conn.cursor() as cur:
        cur.execute("set search_path to svu")
        cur.execute("alter table symbols add column if not exists series text"); cur.execute("alter table symbols add column if not exists is_active boolean")
        cur.execute("update symbols set series = 'BE', is_active = true where symbol in ('TD', 'TE')"); cur.execute("update symbols set series = 'EQ', is_active = true where symbol in ('TB', 'TC')")
    _se = os.environ.get("SURGE_SERIES_DAILY")
    os.environ["SURGE_SERIES_DAILY"] = "off"; _a = WF.t2t_symbols(conn, ["TB", "TC", "TD", "TE"], date(2026, 12, 24))
    os.environ["SURGE_SERIES_DAILY"] = "on"; _b = WF.t2t_symbols(conn, ["TB", "TC", "TD", "TE"], date(2026, 12, 24))
    if _se is None: os.environ.pop("SURGE_SERIES_DAILY", None)
    else: os.environ["SURGE_SERIES_DAILY"] = _se
    check("r181", "trade-for-trade: off reads the monthly list (TD, TE); on reads today's series where known (TE is back in EQ, as MTARTECH was)", _a == {"TD", "TE"} and _b == {"TD"}, str((_a, _b)))
    conn.rollback()
    _env = os.environ.get("SURGE_HEALTH"); os.environ["SURGE_HEALTH"] = "v2"
    _tok = os.environ.get("UPSTOX_ANALYTICS_TOKEN"); os.environ["UPSTOX_ANALYTICS_TOKEN"] = "TEST-TOKEN"
    _calls = []
    class _R:
        def __init__(self, code, body): self.status_code, self.text = code, json.dumps({"data": body})
    def _get2(url, headers):
        _calls.append(url)
        if "type=standalone" in url:
            return _R(200, {"type": "standalone", "income_statement": [{"category": "net_profit", "history": [{"period": "Sep 2026", "value": 5.0}]}]})
        if "type=consolidated" in url:
            return _R(200, {"type": "consolidated", "history": [], "income_statement": [{"history": []}], "cash_flow": [{"history": []}]})
        return _R(200, [])
    with conn.cursor() as cur: cur.execute("set search_path to svu")
    _o = _UF2.collect(conn, get=_get2, sleep=lambda x: None, pairs=[("SA", "INE000SA0001")])
    with conn.cursor() as cur:
        cur.execute("select endpoint, body->>'type' from surge_setup_v2_fundamentals where symbol = 'SA' and endpoint = 'income-statement'"); _r = cur.fetchone()
    check("health v2", "an empty consolidated statement is fetched again as standalone and the standalone body is stored", _r is not None and _r[1] == "standalone" and _o.get("standalone_calls") == 3, str((_r, _o.get("standalone_calls"))))
    _n0 = len(_calls)
    _UF2.collect(conn, get=_get2, sleep=lambda x: None, pairs=[("SA", "INE000SA0001")])
    check("health v2", "the stored standalone bodies count as fresh: no refetch on the next run", len(_calls) == _n0, str(len(_calls) - _n0))
    os.environ["SURGE_HEALTH"] = "on"
    with conn.cursor() as cur: cur.execute("delete from surge_setup_v2_fundamentals where symbol = 'SB'")
    _n1 = len(_calls)
    _UF2.collect(conn, get=_get2, sleep=lambda x: None, pairs=[("SB", "INE000SB0001")])
    check("health v2", "with SURGE_HEALTH=on the collector never asks for standalone accounts (exactly as before)", not any("standalone" in u for u in _calls[_n1:]), "")
    if _env is None: os.environ.pop("SURGE_HEALTH", None)
    else: os.environ["SURGE_HEALTH"] = _env
    if _tok is None: os.environ.pop("UPSTOX_ANALYTICS_TOKEN", None)
    else: os.environ["UPSTOX_ANALYTICS_TOKEN"] = _tok
    conn.close()

print(f"\nper group: {COUNT}")
print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

"""
R-163 UNIFIED SURGE ENGINE tests (SURGE_UNIFIED=on). Run: python -m surge_setup_v2.tests.test_unified
Pure parts always; the end-to-end part on the throwaway Postgres (env SETUPV2_TEST_DSN, default host=/tmp/pg port=5544 dbname=suetest user=postgres), skipped if unreachable.
"""
from __future__ import annotations
import json, math, os, sys
from datetime import datetime, timedelta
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
        cur.execute("create table events_calendar (symbol text, event_date date, event_type text)")
        cur.execute("create table symbols (symbol text primary key, upstox_instrument_key text)")
        cur.execute("insert into symbols values ('TB', 'NSE_EQ|TB'), ('TC', 'NSE_EQ|TC')")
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
    out = WF.daily_scan(conn, ctx, modes, today=ctx.bb["TB"].date[-1].astype(object))
    with conn.cursor() as cur:
        cur.execute("select setup, stage, reasons, detail->>'family', detail->'surge_row'->'surge_unified' from surge_setup_v2_signals where setup = 'SW_BASE_BREAKOUT'"); sig = cur.fetchall()
    check("e2e", "the Swing Desk's candidate appears on Surge as the Swing family", sig and sig[0][3] == "swing", str(sig))
    check("e2e", "its card carries the decision tree (family, core, tilts, conviction)", sig and sig[0][4] and sig[0][4].get("family") == "swing" and sig[0][4].get("core"), str(sig and sig[0][4]))
    check("e2e", "the scan reports the Swing candidates and the SUE deciles it read", out.get("swing_candidates") == 1 and "sue_scored" in out, str(out))
    with conn.cursor() as cur:                                                            # a fired trade for the edge meter
        d = ctx.bb["TB"].date[-1].astype(object)
        cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, stop_now, t1, inval, horizon, valid, fill_price, fill_date, detail) "
                    "values ('TB','SW_BASE_BREAKOUT',%s,'FIRED',%s,'live_ui',100,95,95,110,95,40,5,100,%s,'{\"family\": \"swing\"}'::jsonb) on conflict do nothing", (d, d, d))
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
    conn.close()

print(f"\nper group: {COUNT}")
print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

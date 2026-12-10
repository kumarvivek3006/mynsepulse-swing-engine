"""
surge_status_study.py — forward returns BY SURGE STATUS (owner's order of 11 Dec 2026, 02:34 IST: "does the surge funnel itself produce positive expectancy?").
Measurement only: nothing here writes to a signal table, the live scan, the position engine or the Surge report, and no threshold, state, trigger or level is changed by it.
Output: one JSON document in engine_settings (key surge_status_study) and `SURGE|STATUS|` log lines.

Population: every symbol with price history, on every session from bar 260 (STEP = 1), the same calendar day for every symbol. At the close of day j the LIVE code is run exactly as the report runs it
for the near horizon: surge_report.classify (status), surge_arming.assess (setup state), surge_exhaustion.assess (the gate), surge_trigger_types.select_trigger_type (the un-broken trigger),
surge_report.levels_for (the Layer 13 stop and the risk cap). Nothing is re-implemented.

Statuses (the report's own words; live EXH_MODE=on and TT_MODE=on, so the gate moves ANY state to EXCLUDED):
  READY      broke out FRESH_SESSIONS (1) ago or less, close still within FRESH_EXT_PCT (1%) of the pivot            (setup_state fresh)
  LATE       broke out earlier, or already stretched                                                               (setup_state late)
  ARMED      un-broken, all 8 coil criteria within 3%                                                              (setup_state armed; a handful of rows: shown, not used in a verdict)
  WATCHING   un-broken, within 8% and 4+ criteria                                                                  (setup_state watching)
  WATCHLIST  un-broken, anything else                                                                              (setup_state watchlist)
  EXCLUDED   any of the above that fails the exhaustion gate
All five are Stage 2 (the near horizon's rule). NOT applied: the conviction tier (layers 1-9, the top half by score) and the near-horizon risk cap in the return panel; both are applied in the live-levels
panel where noted. The funnel the owner sees is therefore a SUBSET of these rows; the question here is whether the status itself carries an edge before conviction.
Controls: UNIVERSE (every stock-day with a valid bar, any stage, any status) and STAGE2 (every Stage 2 stock-day). Each bucket is compared with the rest of the control, not with itself.

PANEL A — signal-day forward return (the number asked for): next open -> close of session j+20, minus the index over the same stretch (market-adjusted, no costs). Same definition for every bucket and
for the controls. 95% interval: month-block bootstrap. The comparison is ATR%-quintile MATCHED (a bucket does not look good because it is more volatile) with train / test halves split at the median date.
Max adverse excursion (MAE): the lowest low of sessions j+1..j+20 against the next open, no stop.

PANEL B — what a trade would have done, with a stop (R-multiples), on daily bars:
  entry     READY / LATE (and every control row): the next open. Un-broken names: the buy-stop the report shows (ARMED: pivot + 0.25%; others: the range-fitted trigger; legacy 52-week high when none),
            valid 5 sessions, filled at max(trigger, open) on the first session whose high reaches it. Un-filled orders are counted (fill rate) and have no trade.
  stop      MECHANICAL: fill - 1.5 x ATR14 (the near horizon's Layer 13 cap, the same width for every row, so R means the same thing in every bucket and in the control).
            LIVE CARD: the Layer 13 structural stop the Trade Desk would show (surge_report.levels_for), R = fill - that stop, rows over the 6% near-horizon risk cap dropped (counted).
  exit      the stop (at the stop, or at the open if it gaps through), else the close of the 20th session of the trade (the entry session counts as the first). No target exits, no trailing: a 20-session
            time exit. On a bar that touches both the stop and a target, the STOP wins (conservative).
  numbers   R per trade, win rate, average win / average loss in R (the owner's "R-multiple" = payoff ratio), expectancy (mean R), share that touched +1R / +2R / +3R before the stop,
            share stopped out, MAE in R and in %.

Caveats, printed every time: the universe is today's constituents (survivorship); consecutive days of the same stock are one trade seen many times (windows overlap: rows are NOT independent trades; the
month-block bootstrap widens the intervals for that but the effective sample is far smaller than the row count); no costs, no slippage, no gaps beyond what the daily bar shows; about 2.3 years of signal days
after the 260-bar warm-up and one regime period; the conviction tier is not applied; daily bars hide the intraday order of stop and target; the live-levels panel uses today's Layer 13 design values,
which were never fitted or backtested.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone

import numpy as np

import surge_arming as AR
import surge_arming_study as AS
import surge_followup_study as FU

log = logging.getLogger("surge.statusstudy")
KEY = "surge_status_study"
LOG_PREFIX = "SURGE|STATUS|"
STEP = int(os.environ.get("SURGE_STSTUDY_STEP", "1"))
START_BAR = AS.START_BAR
H = 20                                              # sessions: the forward return and the trade's time exit
EXPIRY = AR.ARM_EXPIRY_SESSIONS                     # a resting buy-stop lives this many sessions
STOP_ATR = 1.5                                      # mechanical R: the near horizon's Layer 13 cap
BOOT_REPS = 1000
HALF_REPS = 500
BUCKETS = ("READY", "LATE", "ARMED", "WATCHING", "WATCHLIST", "EXCLUDED")
COMBOS = ("FUNNEL", "BROKEN_OUT", "UNBROKEN")
STATE_TO_BUCKET = {"fresh": "READY", "late": "LATE", "armed": "ARMED", "watching": "WATCHING", "watchlist": "WATCHLIST"}
EDGE_PP = 1.0                                       # owner: READY must beat the control by more than 1%
EDGE_PAYOFF = 2.0                                   # ... with an R-multiple (avg win / avg loss) above 2
RES_KEYS = ("R", "ret_pct", "stopped", "r1", "r2", "r3", "mae_R", "mae_pct", "unit_pct")
_f = AS._f
nan = float("nan")


# ---------------------------------------------------------------------------------------------- pure trade mechanics
def forward_signal(b, mk, j: int, h: int = H):
    """(market-adjusted % return next open -> close of session j+h, MAE % of the lowest low of j+1..j+h against the next open). NaN when the window is not complete."""
    t = j + h
    if t >= b.n or j + 1 >= b.n or not (b.o[j + 1] > 0) or not np.isfinite(mk[t]) or not np.isfinite(mk[j]) or not (mk[j] > 0):
        return nan, nan
    o1 = float(b.o[j + 1])
    return 100.0 * (float(b.c[t]) / o1 - 1.0) - 100.0 * (float(mk[t]) / float(mk[j]) - 1.0), 100.0 * (float(np.min(b.l[j + 1:t + 1])) / o1 - 1.0)


def fill_order(b, j: int, trig_px: float, expiry: int = EXPIRY):
    """A buy-stop at trig_px placed after the close of bar j. (session, fill price) on the first of the next `expiry` sessions whose high reaches it (fill = max(trigger, open)); (None, None) otherwise."""
    if trig_px is None or not np.isfinite(trig_px) or trig_px <= 0:
        return None, None
    for k in range(j + 1, min(j + 1 + expiry, b.n)):
        if b.h[k] >= trig_px:
            return k, max(float(trig_px), float(b.o[k]))
    return None, None


def simulate(b, k0: int, fill: float, stop: float, h: int = H):
    """One trade on daily bars. Entered at `fill` during session k0, stop at `stop`, time exit at the close of session k0 + h - 1. None when the stop is not below the fill or the window is incomplete.
    Returns R (exit - fill over fill - stop), ret_pct, stopped, r1 / r2 / r3 (touched fill + n R before the stop; the stop wins a same-bar conflict), MAE in R and %, and the stop distance in %."""
    last = k0 + h - 1
    if last >= b.n or not (np.isfinite(fill) and np.isfinite(stop)) or not (fill > stop > 0):
        return None
    unit = fill - stop
    lo, hi, op = b.l[k0:last + 1], b.h[k0:last + 1], b.o[k0:last + 1]
    br = np.nonzero(lo <= stop)[0]
    s = int(br[0]) if len(br) else None
    end = s if s is not None else h - 1
    out = {}
    for n in (1, 2, 3):
        tb = np.nonzero(hi[:end + 1] >= fill + n * unit)[0]
        out[f"r{n}"] = 1.0 if (len(tb) and (s is None or int(tb[0]) < s)) else 0.0
    if s is not None:
        exit_px, stopped = (stop if s == 0 else min(float(op[s]), stop)), 1.0
    else:
        exit_px, stopped = float(b.c[last]), 0.0
    mae_px = float(np.min(lo[:end + 1]))
    out.update(R=(exit_px - fill) / unit, ret_pct=100.0 * (exit_px / fill - 1.0), stopped=stopped, mae_R=(mae_px - fill) / unit, mae_pct=100.0 * (mae_px / fill - 1.0), unit_pct=100.0 * unit / fill)
    return out


def _put(row: dict, p: str, res) -> None:
    for k in RES_KEYS:
        row[f"{p}_{k}"] = nan if res is None else float(res[k])


# ---------------------------------------------------------------------------------------------- collection
def collect(ctx, step: int = STEP, start_bar: int = START_BAR, prog=None, symbols=None) -> dict:
    """One row per (symbol, day) with a valid bar. Columns: the live bucket, the signal-day forward return and MAE, and three trade simulations:
    c_* next-open entry with the mechanical stop (every row), m_* as traded with the mechanical stop (candidates), l_* as traded with the live Layer 13 card levels and risk cap (candidates)."""
    import e2_regime as RG
    import surge_exhaustion as EX
    import surge_layers_a as LA
    import surge_range as RGE
    import surge_report as R
    import surge_trigger_types as TT
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    days = list(range(start_bar, len(cal) - 1, step))
    rk = P.sector_rank
    rk_arr, rk_col = rk.to_numpy(float), {c: k for k, c in enumerate(rk.columns)}
    n_sec = np.isfinite(rk_arr).sum(1)
    reg = {i: (RG.label(float(P.regime.iloc[i]["score"]))[0] if i < len(P.regime) and np.isfinite(float(P.regime.iloc[i]["score"])) else None) for i in days}
    syms = [s for s in (symbols or P.close.columns) if ctx.bars(s) is not None]
    base = ["sym", "date", "month", "atr", "stage", "surf", "state", "bucket", "ttype", "fwd", "mae", "ordered", "filled", "l_status", "l_structural"]
    cols = base + [f"{p}_{k}" for p in ("c", "m", "l") for k in RES_KEYS]
    obj = {"sym", "state", "bucket", "ttype", "l_status"}
    acc = {c: [] for c in cols}
    for si, s in enumerate(syms):
        b = ctx.bars(s)
        mk = _market(ctx.data, b)
        rs = P.rs_pct[s].to_numpy(float) if s in P.rs_pct.columns else None
        sec = P.sector_of.get(s)
        for i in days:
            j = ctx.bi(s, i)
            if j is None or b.date[j] != cal[i] or np.isnan(b.atr_pct[j]) or j + 1 >= b.n or b.o[j + 1] <= 0 or np.isnan(mk[j]):
                continue
            stage, _ = LA.stage_of(b, j)
            rs_hist = rs[max(0, i - R.RS_HIGH_WINDOW):i + 1] if rs is not None else None
            trig = R.classify(b, j, rs_hist)
            fwd, mae = forward_signal(b, mk, j)
            o1, atr14 = float(b.o[j + 1]), (float(b.atr14[j]) if np.isfinite(b.atr14[j]) and b.atr14[j] > 0 else nan)
            row = {"sym": s, "date": cal[i], "month": int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]), "atr": float(b.atr_pct[j]), "stage": nan if stage is None else float(stage),
                   "surf": 1.0 if trig["status"] in ("ready", "watchlist") else 0.0, "state": "", "bucket": "", "ttype": "", "fwd": fwd, "mae": mae, "ordered": nan, "filled": nan, "l_status": "", "l_structural": nan}
            c_res = simulate(b, j + 1, o1, o1 - STOP_ATR * atr14) if atr14 == atr14 else None
            _put(row, "c", c_res)
            _put(row, "m", None)
            _put(row, "l", None)
            if stage == 2 and trig["status"] in ("ready", "watchlist"):
                srank = None
                if sec in rk_col and n_sec[i] >= 3 and np.isfinite(rk_arr[i, rk_col[sec]]):
                    srank = int(rk_arr[i, rk_col[sec]])
                a = AR.assess(b, j, trig, rs_hist, srank, reg[i])
                state = a["setup_state"]
                exh_fail = EX.assess(b, j, "near").get("exhaustion_pass") is False
                row["state"], row["bucket"] = state, ("EXCLUDED" if exh_fail else STATE_TO_BUCKET[state])
                if trig["status"] == "ready":
                    entry_ref, row["ttype"] = float(b.c[j]), "ready"
                    k_fill, fill = j + 1, o1
                    row["ordered"] = 0.0                                              # a market entry, no order
                else:
                    if state == "armed":
                        entry_ref, row["ttype"] = a["arm_order_price"], "armed"
                    else:
                        tt = TT.select_trigger_type(b, j, RGE.assess(b, j)["range_position_52w"], R.READY_VOL)
                        ttp = tt.get("trigger_price")
                        if R.TT_MODE == "on" and ttp is not None:
                            entry_ref, row["ttype"] = float(ttp), tt["trigger_type"]
                        else:
                            entry_ref, row["ttype"] = (float(b.high52[j]) if np.isfinite(b.high52[j]) else nan), "legacy_52w_breakout"
                    k_fill, fill = fill_order(b, j, entry_ref)
                    row["ordered"] = 1.0
                    row["filled"] = (1.0 if k_fill is not None else 0.0) if j + EXPIRY < b.n else nan
                if trig["status"] == "ready":
                    row["filled"] = 1.0
                if k_fill is not None and atr14 == atr14:
                    _put(row, "m", c_res if trig["status"] == "ready" else simulate(b, k_fill, fill, fill - STOP_ATR * atr14))
                try:
                    lv, info = R.levels_for(b, j, entry_ref, "near", trig) if entry_ref == entry_ref else (None, {})
                except Exception:                                                     # noqa: BLE001
                    lv, info = None, {"fallback": "error"}
                if lv is None:
                    row["l_status"] = "no_levels"
                elif lv["risk_pct"] > R.RISK_CAP["near"]:
                    row["l_status"] = "risk_cap"
                else:
                    row["l_status"] = "ok"
                    row["l_structural"] = 1.0 if info.get("method") == "structural" else 0.0
                    if k_fill is not None:
                        _put(row, "l", simulate(b, k_fill, fill, float(lv["stop_price"])))
            for c in cols:
                acc[c].append(row[c])
        if prog and (si + 1) % 50 == 0:
            prog(f"{si + 1}/{len(syms)} symbols")
    return {c: (np.array(v, dtype="datetime64[D]") if c == "date" else np.array(v, dtype=object) if c in obj else np.array(v, dtype=float)) for c, v in acc.items()}


# ---------------------------------------------------------------------------------------------- statistics
def mean_ci(y, month, reps: int = BOOT_REPS, seed: int = 31) -> dict:
    """Mean (and median) of y with a month-block bootstrap 95% interval. NaN rows are left out; under 5 rows gives no estimate."""
    y = np.asarray(y, float)
    ok = np.isfinite(y)
    n = int(ok.sum())
    out = {"n": n, "mean": None, "median": None, "ci95": None}
    if n < 5:
        return out
    out["mean"], out["median"] = _f(y[ok].mean(), 4), _f(np.median(y[ok]), 4)
    u, inv = np.unique(np.asarray(month)[ok], return_inverse=True)
    M = len(u)
    if M >= 6:
        cnt, sm = np.bincount(inv, minlength=M).astype(float), np.bincount(inv, weights=y[ok], minlength=M)
        pick = np.random.default_rng(seed).integers(0, M, size=(reps, M))
        boot = sm[pick].sum(1) / cnt[pick].sum(1)
        out["ci95"] = [_f(np.percentile(boot, 2.5), 4), _f(np.percentile(boot, 97.5), 4)]
    return out


def half_means(y, mask, month, date, mid) -> dict:
    """Mean of y on the rows of `mask` before and from the date `mid` (train, test)."""
    y = np.asarray(y, float)
    d = np.asarray(date)
    m = np.asarray(mask, bool) & np.isfinite(y)
    return {"train": mean_ci(y[m & (d < mid)], np.asarray(month)[m & (d < mid)], HALF_REPS, 32), "test": mean_ci(y[m & (d >= mid)], np.asarray(month)[m & (d >= mid)], HALF_REPS, 33)}


def _wil(x, mask) -> dict:
    x = np.asarray(x, float)[np.asarray(mask, bool)]
    x = x[np.isfinite(x)]
    return FU.wilson(int((x == 1.0).sum()), int(len(x)))


def r_block(A: dict, p: str, m, mid) -> dict:
    """Trade statistics of the rows in `m` under simulation `p` (c / m / l). Only rows with a finished trade count."""
    R = np.asarray(A[f"{p}_R"], float)
    ok = np.asarray(m, bool) & np.isfinite(R)
    n = int(ok.sum())
    out = {"n_trades": n}
    if n < 5:
        return {**out, "payoff": None, "expectancy_R": None}
    r = R[ok]
    wins, losses = r[r > 0], r[r <= 0]
    aw, al = (float(wins.mean()) if len(wins) else None), (float(losses.mean()) if len(losses) else None)
    payoff = (aw / abs(al)) if (aw is not None and al is not None and al < 0) else None
    exp = mean_ci(R[ok], A["month"][ok])
    mae_r, mae_pct = np.asarray(A[f"{p}_mae_R"], float)[ok], np.asarray(A[f"{p}_mae_pct"], float)[ok]
    out.update(win_rate=FU.wilson(int((r > 0).sum()), n), avg_win_R=_f(aw), avg_loss_R=_f(al), payoff=_f(payoff, 3), breakeven_win_rate=(_f(1.0 / (1.0 + payoff), 3) if payoff else None),
               expectancy_R=exp, halves_R=half_means(R, ok, A["month"], A["date"], mid), reach_1R=_wil(A[f"{p}_r1"], ok), reach_2R=_wil(A[f"{p}_r2"], ok), reach_3R=_wil(A[f"{p}_r3"], ok),
               stopped=_wil(A[f"{p}_stopped"], ok), mae_R={"mean": _f(mae_r.mean()), "median": _f(np.median(mae_r)), "p10": _f(np.percentile(mae_r, 10))},
               mae_pct={"mean": _f(mae_pct.mean()), "median": _f(np.median(mae_pct)), "p10": _f(np.percentile(mae_pct, 10))}, stop_distance_pct_mean=_f(np.asarray(A[f"{p}_unit_pct"], float)[ok].mean()))
    return out


def delta_R(A: dict, pa: str, ma, pb: str, mb) -> dict:
    """Mean R of bucket rows (simulation pa) minus mean R of control rows (simulation pb), month-block interval, train / test halves."""
    ya, yb = np.asarray(A[f"{pa}_R"], float), np.asarray(A[f"{pb}_R"], float)
    ia, ib = np.where(np.asarray(ma, bool) & np.isfinite(ya))[0], np.where(np.asarray(mb, bool) & np.isfinite(yb))[0]
    y = np.concatenate([ya[ia], yb[ib]])
    a = np.zeros(len(y), bool)
    a[:len(ia)] = True
    return FU.prop_diff_halves(y, a, ~a, np.concatenate([A["month"][ia], A["month"][ib]]), np.concatenate([A["date"][ia], A["date"][ib]]))


def bucket_masks(A: dict) -> dict:
    b = A["bucket"]
    M = {k: (b == k) for k in BUCKETS}
    M["FUNNEL"] = np.isin(b, ["READY", "LATE", "ARMED", "WATCHING", "WATCHLIST"])
    M["BROKEN_OUT"] = M["READY"] | M["LATE"]
    M["UNBROKEN"] = M["WATCHING"] | M["WATCHLIST"] | M["ARMED"]
    return M


def _fwd_block(A: dict, m, mid) -> dict:
    m = np.asarray(m, bool)
    fwd, mae = np.asarray(A["fwd"], float), np.asarray(A["mae"], float)
    ok = m & np.isfinite(fwd)
    out = {"rows": int(m.sum()), "rows_with_return": int(ok.sum()), "symbols": int(len(set(A["sym"][m].tolist()))), "fwd20": mean_ci(fwd[ok], A["month"][ok]), "halves": half_means(fwd, m, A["month"], A["date"], mid),
           "pct_positive": _f(float((fwd[ok] > 0).mean()), 3) if ok.sum() else None}
    mm = m & np.isfinite(mae)
    out["mae_pct"] = {"mean": _f(mae[mm].mean()) if mm.sum() else None, "median": _f(np.median(mae[mm])) if mm.sum() else None, "p10": _f(np.percentile(mae[mm], 10)) if mm.sum() else None}
    return out


def study_forward(A: dict, M: dict, mid) -> dict:
    universe, stage2 = np.isfinite(A["atr"]), A["stage"] == 2
    out = {"controls": {"UNIVERSE": _fwd_block(A, universe, mid), "STAGE2": _fwd_block(A, stage2, mid)}, "buckets": {}}
    for k, m in M.items():
        blk = _fwd_block(A, m, mid)
        blk["vs_universe"] = AS.halves(A["fwd"], m, universe & ~m, A["atr"], A["month"], A["date"])
        blk["vs_stage2"] = AS.halves(A["fwd"], m, stage2 & ~m, A["atr"], A["month"], A["date"])
        out["buckets"][k] = blk
    return out


def study_trades(A: dict, M: dict, mid) -> dict:
    universe = np.isfinite(A["atr"])
    out = {"control": {"UNIVERSE_next_open": r_block(A, "c", universe, mid), "STAGE2_next_open": r_block(A, "c", A["stage"] == 2, mid)}, "buckets": {}}
    for k, m in M.items():
        blk = {"as_traded": r_block(A, "m", m, mid), "next_open": r_block(A, "c", m, mid), "live_card": r_block(A, "l", m, mid)}
        fl = np.asarray(A["filled"], float)
        orders = m & (np.asarray(A["ordered"], float) == 1.0) & np.isfinite(fl)
        blk["fill_rate"] = FU.wilson(int((fl[orders] == 1.0).sum()), int(orders.sum())) if orders.sum() else None
        ls = A["l_status"]
        blk["live_card_rows"] = {"ok": int((m & (ls == "ok")).sum()), "over_risk_cap": int((m & (ls == "risk_cap")).sum()), "no_levels": int((m & (ls == "no_levels")).sum()),
                                 "structural_share": _f(float(np.nanmean(np.where(m & (ls == "ok"), A["l_structural"], nan))), 3) if (m & (ls == "ok")).any() else None}
        blk["vs_control_R_as_traded"] = delta_R(A, "m", m, "c", universe & ~m)
        blk["vs_control_R_next_open"] = delta_R(A, "c", m, "c", universe & ~m)
        blk["vs_control_R_live_card"] = delta_R(A, "l", m, "c", universe & ~m)
        out["buckets"][k] = blk
    return out


def study_gate(A: dict) -> dict:
    """The exhaustion gate's own value: for each live state, rows that PASSED the gate (the bucket) against rows that FAILED it (they sit in EXCLUDED), 20-session market-adjusted return, ATR-matched.
    Reported, never a recommendation: the owner's constraint is that the thresholds do not change."""
    out = {}
    ex = A["bucket"] == "EXCLUDED"
    for st, bk in STATE_TO_BUCKET.items():
        passed, failed = A["bucket"] == bk, ex & (A["state"] == st)
        out[bk] = {"n_passed": int(passed.sum()), "n_failed_gate": int(failed.sum()), "failed_minus_passed": AS.halves(A["fwd"], failed, passed, A["atr"], A["month"], A["date"]),
                   "fwd20_passed": mean_ci(A["fwd"][passed], A["month"][passed], 300)["mean"], "fwd20_failed": mean_ci(A["fwd"][failed], A["month"][failed], 300)["mean"]}
    return out


def verdict(fwd: dict, trd: dict) -> dict:
    """The owner's rule, evaluated literally, per state: READY (and each state) beats the control by more than 1 pp at 20 sessions AND has an R-multiple (average win / average loss) above 2 -> edge.
    Also printed: the interval, both halves, expectancy. Never a recommendation: it states which of the owner's three cases each state is in."""
    out = {}
    for k in ("READY", "LATE", "WATCHING", "WATCHLIST", "FUNNEL", "BROKEN_OUT", "UNBROKEN"):
        vs = fwd["buckets"][k]["vs_universe"]
        al = (vs or {}).get("all") or {}
        d, ci = al.get("matched_delta"), al.get("ci95")
        tr, te = ((vs or {}).get("train") or {}).get("matched_delta"), ((vs or {}).get("test") or {}).get("matched_delta")
        tb = trd["buckets"][k]["as_traded"]
        payoff, exp = tb.get("payoff"), (tb.get("expectancy_R") or {}).get("mean")
        excl0 = bool(ci and (ci[0] > 0 or ci[1] < 0))
        rule = bool(d is not None and d > EDGE_PP and payoff is not None and payoff > EDGE_PAYOFF)
        if d is None:
            reading = "no estimate"
        elif rule:
            reading = ("meets the owner's edge rule (beats the control by more than 1 pp with an R-multiple above 2); the interval " + ("excludes" if excl0 else "includes") + " zero and both halves are "
                       + ("positive" if (tr is not None and te is not None and tr > 0 and te > 0) else "not both positive"))
        elif ci and ci[0] <= 0 <= ci[1]:
            reading = "indistinguishable from the control (the interval includes zero)"
        elif d > 0:
            reading = "above the control with the interval excluding zero, but below the owner's edge rule" + ("" if (payoff or 0) > EDGE_PAYOFF else " (R-multiple not above 2)" if d > EDGE_PP else " (not more than 1 pp)")
        else:
            reading = "below the control (the interval excludes zero)"
        out[k] = {"delta_pp_vs_universe": d, "ci95": ci, "train": tr, "test": te, "both_halves_positive": bool(tr is not None and te is not None and tr > 0 and te > 0), "interval_excludes_zero": excl0,
                  "payoff_R": payoff, "expectancy_R": exp, "meets_owner_rule": rule, "reading": reading}
    return out


def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    t0 = time.time()
    A = collect(ctx, step=step, prog=prog)
    out["step"], out["rows"] = step, int(len(A["atr"]))
    out["collect_sec"] = round(time.time() - t0)
    M = bucket_masks(A)
    used = np.isfinite(A["fwd"])
    mid = np.sort(A["date"][used])[used.sum() // 2] if used.sum() else A["date"][0]
    out["split_date"] = str(mid)
    out["span"] = {"first_signal_day": str(A["date"].min()), "last_signal_day": str(A["date"].max()), "symbols": int(len(set(A["sym"].tolist()))),
                   "days": int(len(set(A["date"].tolist())))}
    out["counts"] = {k: int(m.sum()) for k, m in M.items()}
    out["counts"].update(universe=int(len(A["atr"])), stage2=int((A["stage"] == 2).sum()), surfaced_stage2=int(((A["stage"] == 2) & (A["surf"] == 1.0)).sum()),
                         ttypes={k: int((A["ttype"] == k).sum()) for k in sorted({str(x) for x in A["ttype"].tolist() if x})})
    out["forward"] = study_forward(A, M, mid)
    out["trades"] = study_trades(A, M, mid)
    out["gate"] = study_gate(A)
    out["verdict"] = verdict(out["forward"], out["trades"])
    out["compute_sec"] = round(time.time() - t0)
    return out


# ---------------------------------------------------------------------------------------------- rendering
def _p(w) -> str:
    return "n/a" if not w or w.get("p") is None else f"{100 * w['p']:.0f}%"


def _ci(x, fmt="{:+.2f}") -> str:
    if not x or x.get("mean") is None:
        return "n/a"
    c = x.get("ci95")
    return fmt.format(x["mean"]) + (f" [{fmt.format(c[0])}, {fmt.format(c[1])}]" if c else "")


def _h(x) -> str:
    return "n/a" if not x or x.get("mean") is None else f"{x['mean']:+.2f}"


def _dl(h) -> str:
    al = (h or {}).get("all")
    if not al:
        return "n/a"
    c = al.get("ci95")
    s = f"{al['matched_delta']:+.2f}pp" + (f" [{c[0]:+.2f}, {c[1]:+.2f}]" if c else "")
    tr, te = (h.get("train") or {}).get("matched_delta"), (h.get("test") or {}).get("matched_delta")
    return s + f" | train {'n/a' if tr is None else f'{tr:+.2f}'} / test {'n/a' if te is None else f'{te:+.2f}'}" + (" SMALL" if al.get("small") else "")


def _dr(h) -> str:
    al = (h or {}).get("all")
    if not al:
        return "n/a"
    c = al.get("ci95")
    s = f"{al['delta']:+.3f}R" + (f" [{c[0]:+.3f}, {c[1]:+.3f}]" if c else "")
    tr, te = (h.get("train") or {}), (h.get("test") or {})
    return s + f" | train {'n/a' if tr.get('delta') is None else format(tr['delta'], '+.3f')} / test {'n/a' if te.get('delta') is None else format(te['delta'], '+.3f')}"


def _pct1(x) -> str:
    return "n/a" if x is None else f"{x:.1f}%"


def _pay(x) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def _ex(tb) -> str:
    e = (tb or {}).get("expectancy_R")
    return "n/a" if not e or e.get("mean") is None else f"{e['mean']:+.2f}"


def render(d: dict) -> str:
    if d.get("state") != "done":
        return f"Surge status study: {d.get('state')} {d.get('error', '')}"
    f, t, v = d["forward"], d["trades"], d["verdict"]
    cu, c2 = f["controls"]["UNIVERSE"], f["controls"]["STAGE2"]
    L = ["SURGE FORWARD RETURNS BY STATUS (owner's order of 11 Dec 2026)", f"generated {d['generated_at']} | {d['rows']} stock-days | {d['span']['symbols']} symbols | {d['span']['days']} signal days "
         f"{d['span']['first_signal_day']} -> {d['span']['last_signal_day']} | step {d['step']} | train/test split {d['split_date']} | {d.get('runtime_sec')} s",
         "Measurement only. No threshold, state, trigger or level is changed by this study.", "",
         f"counts: {', '.join(f'{k} {n}' for k, n in d['counts'].items() if k not in ('ttypes',))}", f"trigger types: {d['counts']['ttypes']}", "",
         "== THE TABLE (20-session forward return is market-adjusted, next open -> close of j+20; R-Mult = average win / average loss on trades with the 1.5 ATR stop, entry as the report states it;",
         "   Max DD = mean lowest-low drawdown over the 20 sessions from the next open, no stop; halves = mean 20-session return in the train / test half)",
         f"{'Status':11}| {'Fwd Ret (20d) [95% interval]':30}| {'Both halves':16}| {'R-Mult':7}| {'+2R rate':9}| {'Max DD':8}| {'E[R]':7}| {'win%':5}| {'n rows':7}| n trades"]
    for k in BUCKETS + COMBOS:
        fb, tb = f["buckets"][k], t["buckets"][k]["as_traded"]
        hv = fb["halves"]
        L.append(f"{k:11}| {_ci(fb['fwd20']):30}| {_h(hv['train']) + ' / ' + _h(hv['test']):16}| {_pay(tb.get('payoff')):7}| {_p(tb.get('reach_2R')):9}| "
                 f"{_pct1(fb['mae_pct']['mean']):8}| {_ex(tb):7}| {_p(tb.get('win_rate')):5}| {fb['rows']:7}| {tb['n_trades']}")
    for nm, c in (("CONTROL any stock (UNIVERSE, next open)", cu), ("CONTROL Stage 2 stock-days (STAGE2, next open)", c2)):
        tb = t["control"]["UNIVERSE_next_open" if nm.startswith("CONTROL any") else "STAGE2_next_open"]
        L.append(f"{nm[:11]:11}| {_ci(c['fwd20']):30}| {_h(c['halves']['train']) + ' / ' + _h(c['halves']['test']):16}| {_pay(tb.get('payoff')):7}| {_p(tb.get('reach_2R')):9}| "
                 f"{_pct1(c['mae_pct']['mean']):8}| {_ex(tb):7}| {_p(tb.get('win_rate')):5}| {c['rows']:7}| {tb['n_trades']}   <- {nm}")
    L += ["", "== EACH STATUS AGAINST THE CONTROL (20-session market-adjusted return, ATR%-matched, month-block interval, halves)"]
    for k in BUCKETS + COMBOS:
        b = f["buckets"][k]
        L += [f"{k:10} vs rest of UNIVERSE: {_dl(b['vs_universe'])}", f"{'':10} vs rest of STAGE2  : {_dl(b['vs_stage2'])}"]
    cp = t["control"]["UNIVERSE_next_open"].get("payoff")
    L += ["", "== THE OWNER'S RULE (delta vs the universe control above 1 pp AND R-multiple above 2 = edge; control-like = interval includes zero; otherwise filter by state)",
          f"   NOTE: the CONTROL's own R-multiple is {_pay(cp)} (a stock picked at random, same stop, same exit). With losses capped near -1R by the stop and winners uncapped, an R-multiple above 2 is reached by almost any "
          "bucket, so it does not separate a bucket from the control; the discriminating numbers are the delta above and E[R] minus the control's E[R] (R-MULTIPLES section)."]
    for k, r in v.items():
        dd = "n/a" if r["delta_pp_vs_universe"] is None else format(r["delta_pp_vs_universe"], "+.2f")
        L.append(f"{k:10} delta {dd}pp {r['ci95']} | halves {r['train']} / {r['test']} | R-mult {r['payoff_R']} | E[R] {r['expectancy_R']} -> {r['reading']}")
    L += ["", "== R-MULTIPLES, trades with the mechanical 1.5 ATR stop, 20-session time exit (stop wins a same-bar conflict). as traded = READY/LATE next open, un-broken at the report's buy-stop (5 sessions)"]
    for k in BUCKETS + COMBOS:
        for var, lab in (("as_traded", "as traded"), ("next_open", "next open")):
            r = t["buckets"][k][var]
            if r["n_trades"] < 5:
                L.append(f"{k:10} {lab:9}: n {r['n_trades']} (too few)")
                continue
            L.append(f"{k:10} {lab:9}: n {r['n_trades']} | win {_p(r['win_rate'])} avg win {r['avg_win_R']:+.2f}R avg loss {r['avg_loss_R']:+.2f}R payoff {r['payoff'] if r['payoff'] is not None else 'n/a'} (break-even win rate {r['breakeven_win_rate']}) | "
                     f"E[R] {_ci(r['expectancy_R'], '{:+.3f}')} halves {_h(r['halves_R']['train'])}/{_h(r['halves_R']['test'])} | +1R {_p(r['reach_1R'])} +2R {_p(r['reach_2R'])} +3R {_p(r['reach_3R'])} stopped {_p(r['stopped'])} | "
                     f"MAE mean {r['mae_R']['mean']:+.2f}R / {r['mae_pct']['mean']:+.1f}% (p10 {r['mae_R']['p10']:+.2f}R) | stop {r['stop_distance_pct_mean']:.1f}% of price")
        fr = t["buckets"][k].get("fill_rate")
        if fr:
            L.append(f"{'':10} order fill rate (5 sessions): {_p(fr)} of {fr['n']}")
        L.append(f"{'':10} E[R] minus the control (next-open universe): as traded {_dr(t['buckets'][k]['vs_control_R_as_traded'])} | next open {_dr(t['buckets'][k]['vs_control_R_next_open'])}")
    for lab, key in (("UNIVERSE next open", "UNIVERSE_next_open"), ("STAGE2 next open", "STAGE2_next_open")):
        r = t["control"][key]
        if r["n_trades"] >= 5:
            L.append(f"CONTROL {lab:18}: n {r['n_trades']} | win {_p(r['win_rate'])} payoff {r['payoff']} E[R] {_ci(r['expectancy_R'], '{:+.3f}')} | +1R {_p(r['reach_1R'])} +2R {_p(r['reach_2R'])} +3R {_p(r['reach_3R'])} stopped {_p(r['stopped'])} | MAE {r['mae_R']['mean']:+.2f}R")
    L += ["", "== LIVE CARD LEVELS (the Layer 13 structural stop the Trade Desk shows; rows over the 6% near-horizon risk cap are dropped, as the report drops them; R = fill - that stop)"]
    for k in BUCKETS + COMBOS:
        r, lr = t["buckets"][k]["live_card"], t["buckets"][k]["live_card_rows"]
        pre = f"{k:10} rows with a card {lr['ok']} (structural {lr['structural_share']}), over the cap {lr['over_risk_cap']}, no levels {lr['no_levels']}"
        if r["n_trades"] < 5:
            L.append(f"{pre} | n {r['n_trades']} (too few)")
            continue
        L.append(f"{pre} | n {r['n_trades']} | win {_p(r['win_rate'])} payoff {r['payoff']} E[R] {_ci(r['expectancy_R'], '{:+.3f}')} halves {_h(r['halves_R']['train'])}/{_h(r['halves_R']['test'])} | "
                 f"+1R {_p(r['reach_1R'])} +2R {_p(r['reach_2R'])} +3R {_p(r['reach_3R'])} stopped {_p(r['stopped'])} | MAE {r['mae_R']['mean']:+.2f}R / {r['mae_pct']['mean']:+.1f}% | stop {r['stop_distance_pct_mean']:.1f}% | "
                 f"vs control {_dr(t['buckets'][k]['vs_control_R_live_card'])}")
    L += ["", "== THE EXHAUSTION GATE, by state: rows that failed it (now EXCLUDED) minus rows that passed it, 20-session market-adjusted return (reported, not a recommendation; the thresholds are not changed)"]
    for k, g in d["gate"].items():
        L.append(f"{k:10} passed {g['n_passed']} (mean {g['fwd20_passed']}) | failed {g['n_failed_gate']} (mean {g['fwd20_failed']}) | failed minus passed {_dl(g['failed_minus_passed'])}")
    L += ["", "CAVEATS: today's constituents (survivorship); consecutive days of one stock are one trade seen many times, so rows are not independent trades and the effective sample is far smaller than the row counts; "
          "no costs or slippage; about 2.3 years after the warm-up, one regime period; the conviction tier (layers 1-9) is NOT applied; daily bars hide the intraday order of stop and target (the stop wins ties); "
          "the exit is a 20-session time exit with no targets and no trailing; Layer 13's levels are design values never fitted or backtested; ATR-matching removes the volatility difference between a bucket and the control but not a sector or regime tilt.",
          "Nothing is changed by this study."]
    return "\n".join(L)


def log_markdown(md: str) -> int:
    n = 0
    for line in md.splitlines():
        for i in range(0, max(len(line), 1), 1400):
            log.info("%s%s", LOG_PREFIX, line[i:i + 1400])
            n += 1
    return n


def run(conn=None, trigger: str = "manual") -> dict:
    from ingest import connect
    import surge_data as SD
    own = conn is None
    conn = conn or connect()
    t0 = time.time()
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only. No threshold, state, trigger or level is changed by this study."}
    try:
        import e2_backtest as BT
        data = BT.load_from_db(conn)
        ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge status study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge status study")
    try:
        if out["state"] == "done":
            log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

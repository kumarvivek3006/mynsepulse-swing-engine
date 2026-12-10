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

STUDY 1 (owner's order of 11 Dec 03:09 IST) — THE CONVICTION TIER: every number above is also produced for the rows the Trade Desk would actually surface. The live funnel is run per day for the near horizon
(surge_report.LAYER_FNS through surge_core.run_funnel, conviction coverage >= MIN_COVERAGE, Stage 2), tiers are assigned exactly as the report assigns them (surge_core.assign_tiers over that day's pool: top 10% A,
next 20% B, next 20% C, the rest not surfaced), and the populations are ALL (no tier), TOP50 (tiers A, B, C = what the Trade Desk shows) and TIER_A (top 10%). Two extra controls say whether status adds anything to the
tier: POOL (every row that passed the funnel) and POOL_TOP50 (every tiered row, any status, next-open entry). The owner's rule here: TOP50 status rows beat the control by more than +0.20R in E[R] -> the funnel works.
STUDY 2 — STOP-WIDTH SENSITIVITY on the same rows: A = 1.5 ATR stop, 20-session exit (as above); B = 2.5 ATR stop, 20-session exit; C = 2.5 ATR stop with a trailing 20-day EMA exit: the first session AFTER the entry
session whose close is below its 20EMA exits at the next open, the initial stop stays live (stop wins a same-bar conflict), maximum hold 40 sessions (Layer 13's near-horizon time stop). R is each variant's own
(fill - its stop), so E[R] is not comparable across variants; the mean % return per trade is also printed, and every variant is compared with a control on the SAME variant.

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
import surge_core as S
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
EDGE_R = 0.20                                       # owner, 11 Dec 02:55 / 03:09 IST: E[R] minus the control's E[R] above +0.20R with both halves positive = edge
EDGE_PAYOFF = 2.0                                   # ... with an R-multiple (avg win / avg loss) above 2
RES_KEYS = ("R", "ret_pct", "stopped", "r1", "r2", "r3", "mae_R", "mae_pct", "unit_pct", "hold")
TRAIL_MAX_HOLD = int(os.environ.get("SURGE_STSTUDY_TRAIL_HOLD", "40"))
# (name, column suffix, stop width in ATR, trailing 20EMA exit)
VARIANTS = (("A", "", 1.5, False), ("B", "B", 2.5, False), ("C", "C", 2.5, True))
POPULATIONS = ("ALL", "TOP50", "TIER_A")
RS_MIN = float(os.environ.get("SURGE_STSTUDY_RS_MIN", "80"))      # owner, 11 Dec 03:46 IST, test 2: the simple filter is Stage 2 + RS above 80 (the engine's own universe RS percentile, P.rs_pct)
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


def simulate(b, k0: int, fill: float, stop: float, h: int = H, ema=None):
    """One trade on daily bars. Entered at `fill` during session k0, stop at `stop`, time exit at the close of session k0 + h - 1. None when the stop is not below the fill or the window is incomplete.
    With `ema` (an array aligned with the bars) the exit is trailing: the first session AFTER the entry session whose close is below its EMA exits at the NEXT open (at that close if it is the last session of
    the window); h is then the maximum hold; the initial stop stays live and wins a same-bar conflict.
    Returns R (exit - fill over fill - stop), ret_pct, stopped, r1 / r2 / r3 (touched fill + n R before the exit; the stop wins a same-bar conflict), MAE in R and %, the stop distance in % and the sessions held."""
    last = k0 + h - 1
    if last >= b.n or not (np.isfinite(fill) and np.isfinite(stop)) or not (fill > stop > 0):
        return None
    unit = fill - stop
    lo, hi, op, cl = b.l[k0:last + 1], b.h[k0:last + 1], b.o[k0:last + 1], b.c[k0:last + 1]
    br = np.nonzero(lo <= stop)[0]
    s = int(br[0]) if len(br) else None
    t = None
    if ema is not None:
        tb = np.nonzero(cl[1:] < np.asarray(ema[k0:last + 1], float)[1:])[0]
        t = int(tb[0]) + 1 if len(tb) else None
    if s is not None and (t is None or s <= t):
        end, kind = s, "stop"
    elif t is not None:
        end, kind = t, "trail"
    else:
        end, kind = h - 1, "time"
    out = {}
    for n in (1, 2, 3):
        tb2 = np.nonzero(hi[:end + 1] >= fill + n * unit)[0]
        out[f"r{n}"] = 1.0 if (len(tb2) and (kind != "stop" or int(tb2[0]) < s)) else 0.0
    if kind == "stop":
        exit_px, stopped = (stop if s == 0 else min(float(op[s]), stop)), 1.0
    elif kind == "trail":
        exit_px, stopped = (float(op[t + 1]) if t + 1 <= h - 1 else float(cl[t])), 0.0
    else:
        exit_px, stopped = float(cl[h - 1]), 0.0
    mae_px = float(np.min(lo[:end + 1]))
    out.update(R=(exit_px - fill) / unit, ret_pct=100.0 * (exit_px / fill - 1.0), stopped=stopped, mae_R=(mae_px - fill) / unit, mae_pct=100.0 * (mae_px / fill - 1.0), unit_pct=100.0 * unit / fill, hold=float(end + 1))
    return out


def _put(row: dict, p: str, res) -> None:
    for k in RES_KEYS:
        row[f"{p}_{k}"] = nan if res is None else float(res[k])


# ---------------------------------------------------------------------------------------------- collection
def _col(prefix: str, suffix: str = "") -> str:
    return f"{prefix}{suffix}"


def collect(ctx, step: int = STEP, start_bar: int = START_BAR, prog=None, symbols=None, funnel: bool = True) -> dict:
    """One row per (symbol, day) with a valid bar. Columns: the live bucket, the signal-day forward return and MAE, the funnel's conviction (pool / conv, near horizon, as the report scores it) and the trade
    simulations for each stop variant: c* next-open entry (every row), m* as traded (candidates); l_* is variant A on the live Layer 13 card levels and risk cap (candidates)."""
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
    base = ["sym", "date", "month", "atr", "stage", "surf", "state", "bucket", "ttype", "fwd", "mae", "ordered", "filled", "l_status", "l_structural", "pool", "conv", "rs", "fprem", "fday"]
    cols = base + [f"{p}{v[1]}_{k}" for v in VARIANTS for p in ("c", "m") for k in RES_KEYS] + [f"l_{k}" for k in RES_KEYS]
    obj = {"sym", "state", "bucket", "ttype", "l_status"}
    acc = {c: [] for c in cols}
    chunks = {c: [] for c in cols}                                                       # per-symbol numpy chunks: 87 columns of Python floats for 260k rows would cost most of a gigabyte
    diag = {"stage_layer_disagrees": 0, "funnel_rows": 0, "funnel_gate_failed": 0, "funnel_thin_coverage": 0, "funnel_stage_not_ok": 0}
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
                   "surf": 1.0 if trig["status"] in ("ready", "watchlist") else 0.0, "state": "", "bucket": "", "ttype": "", "fwd": fwd, "mae": mae, "ordered": nan, "filled": nan, "l_status": "", "l_structural": nan,
                   "pool": 0.0, "conv": nan,
                   "rs": float(rs[i]) if rs is not None and np.isfinite(rs[i]) else nan, "fprem": nan, "fday": nan}
            c_res = {}
            for name, suf, mult, trail in VARIANTS:
                c_res[name] = simulate(b, j + 1, o1, o1 - mult * atr14, TRAIL_MAX_HOLD if trail else H, b.ema20 if trail else None) if atr14 == atr14 else None
                _put(row, f"c{suf}", c_res[name])
                _put(row, f"m{suf}", None)
            _put(row, "l", None)
            if stage == 2 and funnel:                                                         # the funnel's own pool: gate passed, coverage, Stage 2 (near horizon)
                diag["funnel_rows"] += 1
                res, gate = S.run_funnel(R.LAYER_FNS, ctx, s, i, "near")
                if gate:
                    diag["funnel_gate_failed"] += 1
                else:
                    score, cov, _m = S.conviction(res, "near", "additive")
                    st = res["stage"].detail.get("stage")
                    if st != 2:
                        diag["stage_layer_disagrees"] += 1
                    if score is None or cov < S.MIN_COVERAGE:
                        diag["funnel_thin_coverage"] += 1
                    elif st not in R.STAGE_OK["near"]:
                        diag["funnel_stage_not_ok"] += 1
                    else:
                        row["pool"], row["conv"] = 1.0, float(score)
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
                if k_fill is not None:
                    row["fprem"], row["fday"] = 100.0 * (fill / o1 - 1.0), float(k_fill - j)         # what the buy-stop paid over the next open, and how many sessions after the signal it filled
                if k_fill is not None and atr14 == atr14:
                    for name, suf, mult, trail in VARIANTS:
                        _put(row, f"m{suf}", c_res[name] if trig["status"] == "ready" else simulate(b, k_fill, fill, fill - mult * atr14, TRAIL_MAX_HOLD if trail else H, b.ema20 if trail else None))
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
        for c in cols:
            if acc[c]:
                chunks[c].append(np.array(acc[c], dtype="datetime64[D]") if c == "date" else np.array(acc[c], dtype=object) if c in obj else np.array(acc[c], dtype=np.float64))
                acc[c] = []
        if prog and (si + 1) % 50 == 0:
            prog(f"{si + 1}/{len(syms)} symbols")
    A = {c: (np.concatenate(v) if v else np.array([], dtype="datetime64[D]" if c == "date" else object if c in obj else float)) for c, v in chunks.items()}
    A["tier"] = assign_row_tiers(A)
    A["_diag"] = diag
    return A


def assign_row_tiers(A: dict) -> np.ndarray:
    """The report's tiers, day by day, over the rows that passed the funnel (pool): surge_core.assign_tiers on that day's pool, top 10% A, next 20% B, next 20% C, the rest ''. Rows outside the pool are ''."""
    tier = np.full(len(A["atr"]), "", dtype=object)
    pool, conv, date = A["pool"] == 1.0, A["conv"], A["date"]
    idx = np.flatnonzero(pool)
    if not len(idx):
        return tier
    order = idx[np.argsort(date[idx], kind="stable")]
    d_sorted = date[order]
    cuts = np.flatnonzero(d_sorted[1:] != d_sorted[:-1]) + 1
    for grp in np.split(order, cuts):
        t = S.assign_tiers({int(k): float(conv[k]) for k in grp})
        for k, (tr, _m) in t.items():
            tier[k] = tr or ""
    return tier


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
               mae_pct={"mean": _f(mae_pct.mean()), "median": _f(np.median(mae_pct)), "p10": _f(np.percentile(mae_pct, 10))}, stop_distance_pct_mean=_f(np.asarray(A[f"{p}_unit_pct"], float)[ok].mean()),
               ret_pct_mean=_f(np.asarray(A[f"{p}_ret_pct"], float)[ok].mean()), hold_mean=_f(np.asarray(A[f"{p}_hold"], float)[ok].mean(), 1))
    return out


def delta_key(A: dict, pa: str, ma, pb: str, mb, key: str = "R") -> dict:
    """Mean of `key` (R or ret_pct) of bucket rows (simulation pa) minus the same of control rows (simulation pb), month-block interval, train / test halves."""
    ya, yb = np.asarray(A[f"{pa}_{key}"], float), np.asarray(A[f"{pb}_{key}"], float)
    ia, ib = np.where(np.asarray(ma, bool) & np.isfinite(ya))[0], np.where(np.asarray(mb, bool) & np.isfinite(yb))[0]
    y = np.concatenate([ya[ia], yb[ib]])
    a = np.zeros(len(y), bool)
    a[:len(ia)] = True
    return FU.prop_diff_halves(y, a, ~a, np.concatenate([A["month"][ia], A["month"][ib]]), np.concatenate([A["date"][ia], A["date"][ib]]))


def delta_R(A: dict, pa: str, ma, pb: str, mb) -> dict:
    return delta_key(A, pa, ma, pb, mb, "R")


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


def study_variants(A: dict, M: dict, mid, extra_controls: dict | None = None) -> dict:
    """STUDY 2: the same rows under three stop / exit variants. Each bucket is compared with the control on the SAME variant (every stock at the next open, same stop and exit)."""
    universe = np.isfinite(A["atr"])
    out = {"control": {}, "extra_controls": {}, "buckets": {k: {} for k in M}, "definitions": {"A": "1.5 ATR stop, 20-session exit", "B": "2.5 ATR stop, 20-session exit",
                                                                                              "C": f"2.5 ATR stop, trailing 20EMA exit (first close below the 20EMA after the entry session exits at the next open), max hold {TRAIL_MAX_HOLD}"}}
    for name, suf, _mult, _tr in VARIANTS:
        out["control"][name] = r_block(A, f"c{suf}", universe, mid)
        for cname, cm in (extra_controls or {}).items():
            out["extra_controls"].setdefault(cname, {})[name] = r_block(A, f"c{suf}", cm, mid)
        for k, m in M.items():
            out["buckets"][k][name] = {"as_traded": r_block(A, f"m{suf}", m, mid), "vs_control_R": delta_key(A, f"m{suf}", m, f"c{suf}", universe & ~m, "R"),
                                       "vs_control_ret_pct": delta_key(A, f"m{suf}", m, f"c{suf}", universe & ~m, "ret_pct")}
    return out


def rule_reading(dr) -> dict:
    """The owner's rule on one comparison (E[R] minus control, same entry): above +0.20R with both halves positive = edge. Stated, never a recommendation."""
    al, tr, te = (dr or {}).get("all") or {}, (dr or {}).get("train") or {}, (dr or {}).get("test") or {}
    d, ci, t1, t2 = al.get("delta"), al.get("ci95"), tr.get("delta"), te.get("delta")
    both = bool(t1 is not None and t2 is not None and t1 > 0 and t2 > 0)
    rule = bool(d is not None and d > EDGE_R and both)
    if d is None:
        txt = "no estimate"
    elif rule:
        txt = "meets the +0.20R rule with both halves positive" + (" (interval excludes zero)" if ci and ci[0] > 0 else " (interval includes zero)")
    elif d > EDGE_R:
        txt = "above +0.20R but not in both halves"
    elif ci and ci[0] <= 0 <= ci[1]:
        txt = "indistinguishable from the control in R (the interval includes zero)" + (" - positive but under +0.20R" if d > 0 else "")
    elif d > 0:
        txt = "above the control in R but under +0.20R"
    else:
        txt = "below the control in R"
    return {"delta": d, "ci95": ci, "train": t1, "test": t2, "meets_rule": rule, "reading": txt}


def _paired(A: dict, m, mid) -> dict:
    """On the rows of `m` that have both trades: as traded (buy-stop) minus next open, same row, same stop distance in ATR, same exit. R and % return, month-block interval, halves, and what the order paid."""
    m = np.asarray(m, bool)
    both = m & np.isfinite(A["m_R"]) & np.isfinite(A["c_R"])
    dR, dP = np.asarray(A["m_R"], float) - np.asarray(A["c_R"], float), np.asarray(A["m_ret_pct"], float) - np.asarray(A["c_ret_pct"], float)
    fp, fd = np.asarray(A["fprem"], float)[both], np.asarray(A["fday"], float)[both]
    return {"n": int(both.sum()), "R": mean_ci(dR[both], A["month"][both]), "R_halves": half_means(dR, both, A["month"], A["date"], mid), "ret_pct": mean_ci(dP[both], A["month"][both]),
            "entry_premium_pct": _f(float(np.nanmean(fp)), 3) if np.isfinite(fp).any() else None, "filled_session_1": _f(float(np.nanmean(fd == 1.0)), 3) if len(fd) else None}


def study_entry(A: dict, M: dict, mid) -> dict:
    """TEST 1 (owner, 11 Dec 03:46 IST): the same rows entered at the next open (exactly like the control) instead of the buy-stop at the pivot, 1.5 ATR stop, 20-session exit. Four views per state:
    next_open_all (every row at the next open: the owner's test), as_traded (the buy-stop, rows that filled), filled (the SAME rows that filled, next open vs buy-stop, paired per row: the entry mechanic with the
    selection held fixed) and unfilled (rows the order never filled, at the next open: the selection effect)."""
    universe = np.isfinite(A["atr"])
    out = {}
    for k, m in M.items():
        ctrl = universe & ~m
        ft = m & (np.asarray(A["ordered"], float) == 1.0) & np.isfinite(A["m_R"])
        uf = m & (np.asarray(A["ordered"], float) == 1.0) & (np.asarray(A["filled"], float) == 0.0)
        out[k] = {"rows": int(m.sum()),
                  "next_open_all": r_block(A, "c", m, mid), "next_open_all_vs_control": delta_R(A, "c", m, "c", ctrl),
                  "as_traded": r_block(A, "m", m, mid), "as_traded_vs_control": delta_R(A, "m", m, "c", ctrl),
                  "filled": {"rows": int(ft.sum()), "next_open": r_block(A, "c", ft, mid), "as_traded": r_block(A, "m", ft, mid), "next_open_vs_control": delta_R(A, "c", ft, "c", ctrl), "paired": _paired(A, ft, mid)},
                  "unfilled": {"rows": int(uf.sum()), "next_open": r_block(A, "c", uf, mid), "next_open_vs_control": delta_R(A, "c", uf, "c", ctrl)}}
        out[k]["next_open_reading"] = rule_reading(out[k]["next_open_all_vs_control"])
    return out


def study_simple(A: dict, mid) -> dict:
    """TEST 2 (owner, 11 Dec 03:46 IST): a two-criterion filter, Stage 2 + universe RS percentile above RS_MIN (the engine's own P.rs_pct: 3 / 6 / 12-month return rank), entered at the next open with the same stop and
    exit, against the control and against the 14-layer funnel on the same entry. The funnel references: POOL (passed the gate, coverage, Stage 2: any status), POOL_TOP50 (tiers A+B+C), FUNNEL (the
    live READY / LATE / ARMED / WATCHING / WATCHLIST states) and FUNNEL_TOP50; plus Stage 2 with RS at or below the cut (does the RS criterion add anything to Stage 2)."""
    universe, st2, rs = np.isfinite(A["atr"]), A["stage"] == 2, np.asarray(A["rs"], float)
    simple = st2 & np.isfinite(rs) & (rs > RS_MIN)
    top50 = np.isin(A["tier"], ["A", "B", "C"])
    funnel = np.isin(A["bucket"], ["READY", "LATE", "ARMED", "WATCHING", "WATCHLIST"])
    refs = {"STAGE2": st2, "STAGE2_RS_AT_OR_BELOW": st2 & ~simple, "POOL": A["pool"] == 1.0, "POOL_TOP50": top50, "FUNNEL": funnel, "FUNNEL_TOP50": funnel & top50}
    out = {"rs_min": RS_MIN, "rows": int(simple.sum()), "symbols": int(len(set(A["sym"][simple].tolist()))), "days": int(len(set(A["date"][simple].tolist()))),
           "refs_rows": {n: int(m.sum()) for n, m in refs.items()}, "overlap_with_simple": {n: int((simple & m).sum()) for n, m in refs.items()},
           "forward": {"simple": _fwd_block(A, simple, mid), "vs_universe": AS.halves(A["fwd"], simple, universe & ~simple, A["atr"], A["month"], A["date"]),
                       "vs_stage2_at_or_below": AS.halves(A["fwd"], simple, refs["STAGE2_RS_AT_OR_BELOW"], A["atr"], A["month"], A["date"])},
           "variants": {}, "funnel_as_traded": {"FUNNEL": r_block(A, "m", funnel, mid), "FUNNEL_TOP50": r_block(A, "m", funnel & top50, mid)}}
    for name, suf, _mult, _tr in VARIANTS:
        p = f"c{suf}"
        blk = {"simple": r_block(A, p, simple, mid), "control": r_block(A, p, universe, mid), "vs_control_R": delta_key(A, p, simple, p, universe & ~simple, "R"),
               "vs_control_ret_pct": delta_key(A, p, simple, p, universe & ~simple, "ret_pct"), "refs": {}}
        blk["reading_vs_control"] = rule_reading(blk["vs_control_R"])
        for rn, rm in refs.items():
            blk["refs"][rn] = {"block": r_block(A, p, rm, mid), "vs_control_R": delta_key(A, p, rm, p, universe & ~rm, "R"), "simple_minus_ref_R": delta_key(A, p, simple, p, rm, "R"),
                               "simple_minus_ref_ret_pct": delta_key(A, p, simple, p, rm, "ret_pct")}
        out["variants"][name] = blk
    return out


def study_gate(A: dict, pop=None) -> dict:
    """The exhaustion gate's own value: for each live state, rows that PASSED the gate (the bucket) against rows that FAILED it (they sit in EXCLUDED), 20-session market-adjusted return, ATR-matched.
    Reported, never a recommendation: the owner's constraint is that the thresholds do not change."""
    out = {}
    pop = np.ones(len(A["atr"]), bool) if pop is None else pop
    ex = (A["bucket"] == "EXCLUDED") & pop
    for st, bk in STATE_TO_BUCKET.items():
        passed, failed = (A["bucket"] == bk) & pop, ex & (A["state"] == st)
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
        dr = trd["buckets"][k].get("vs_control_R_as_traded") or {}
        dra, drt, drs = (dr.get("all") or {}), (dr.get("train") or {}), (dr.get("test") or {})
        r_all, r_tr, r_te, r_ci = dra.get("delta"), drt.get("delta"), drs.get("delta"), dra.get("ci95")
        r_rule = bool(r_all is not None and r_all > EDGE_R and r_tr is not None and r_te is not None and r_tr > 0 and r_te > 0)
        out[k] = {"delta_pp_vs_universe": d, "ci95": ci, "train": tr, "test": te, "both_halves_positive": bool(tr is not None and te is not None and tr > 0 and te > 0), "interval_excludes_zero": excl0,
                  "payoff_R": payoff, "expectancy_R": exp, "meets_owner_rule": rule, "reading": reading,
                  "delta_R_vs_control": r_all, "delta_R_ci95": r_ci, "delta_R_train": r_tr, "delta_R_test": r_te, "meets_R_rule": r_rule,
                  "R_reading": ("no estimate" if r_all is None else "meets the +0.20R rule with both halves positive" if r_rule else "above +0.20R but not in both halves" if r_all > EDGE_R else
                                "indistinguishable from the control in R (the interval includes zero)" if (r_ci and r_ci[0] <= 0 <= r_ci[1]) else "above the control in R but under +0.20R" if r_all > 0 else "below the control in R")}
    return out


def population_masks(A: dict) -> dict:
    t = A["tier"]
    return {"ALL": np.ones(len(A["atr"]), bool), "TOP50": np.isin(t, ["A", "B", "C"]), "TIER_A": t == "A"}


def compute(ctx, out: dict, prog=None, step: int = STEP, funnel: bool = True) -> dict:
    t0 = time.time()
    A = collect(ctx, step=step, prog=prog, funnel=funnel)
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
                         pool=int((A["pool"] == 1.0).sum()), tier_A=int((A["tier"] == "A").sum()), tier_B=int((A["tier"] == "B").sum()), tier_C=int((A["tier"] == "C").sum()),
                         ttypes={k: int((A["ttype"] == k).sum()) for k in sorted({str(x) for x in A["ttype"].tolist() if x})})
    out["funnel_diag"] = A["_diag"]
    pops = population_masks(A)
    out["populations"] = {}
    universe = np.isfinite(A["atr"])
    extra = {"POOL": A["pool"] == 1.0, "POOL_TOP50": pops["TOP50"], "POOL_TIER_A": pops["TIER_A"]}                       # the tier alone, any status: does the status add anything to the tier
    out["extra_controls_forward"] = {k: _fwd_block(A, m, mid) for k, m in extra.items()}
    for pname, pm in pops.items():
        Mp = {k: (m & pm) for k, m in M.items()}
        fwd = study_forward(A, Mp, mid)
        trd = study_trades(A, Mp, mid)
        blk = {"rows": int(pm.sum()), "counts": {k: int(m.sum()) for k, m in Mp.items()}, "forward": fwd, "trades": trd, "gate": study_gate(A, pm), "verdict": verdict(fwd, trd)}
        if pname in ("ALL", "TOP50"):
            blk["variants"] = study_variants(A, Mp, mid, extra if pname == "ALL" else None)
        out["populations"][pname] = blk
    out["test1_entry"] = {pname: study_entry(A, {k: (m & pm) for k, m in M.items()}, mid) for pname, pm in pops.items() if pname in ("ALL", "TOP50")}
    out["test2_simple"] = study_simple(A, mid)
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


def _er(tb) -> str:
    return _ex(tb)


def _owner_table(d: dict, pname: str) -> list:
    pb = d["populations"][pname]
    f, t, v = pb["forward"], pb["trades"], pb["verdict"]
    cu, ctl = d["populations"]["ALL"]["forward"]["controls"]["UNIVERSE"], d["populations"]["ALL"]["trades"]["control"]["UNIVERSE_next_open"]
    ce = _er(ctl)
    L = [f"{'Status':10}| {'20d Fwd (mkt-adj.) [95%]':28}| {'E[R]':6}| {'ATR-delta pp [95%] (train/test)':40}| {'Ctrl E[R]':9}| {'E[R] minus control [95%] (train/test)':44}| rows (trades)"]
    for k in BUCKETS + COMBOS:
        fb, tb, vs = f["buckets"][k], t["buckets"][k]["as_traded"], f["buckets"][k]["vs_universe"]
        L.append(f"{k:10}| {_ci(fb['fwd20']):28}| {_er(tb):6}| {_dl(vs):40}| {ce:9}| {_dr(t['buckets'][k]['vs_control_R_as_traded']):44}| {fb['rows']} ({tb['n_trades']})")
    L.append(f"{'Control':10}| {_ci(cu['fwd20']):28}| {ce:6}| {'0':40}| {ce:9}| {'0':44}| {cu['rows']} ({ctl['n_trades']})")
    L.append("   the +0.20R rule (E[R] minus control above +0.20R with both halves positive), per status:")
    for k in ("READY", "LATE", "WATCHING", "WATCHLIST", "FUNNEL", "BROKEN_OUT", "UNBROKEN"):
        r = v[k]
        L.append(f"      {k:10} {('n/a' if r['delta_R_vs_control'] is None else format(r['delta_R_vs_control'], '+.3f'))}R {r['delta_R_ci95']} halves {r['delta_R_train']} / {r['delta_R_test']} -> {r['R_reading']}")
    return L


def _variant_lines(d: dict, pname: str) -> list:
    pb = d["populations"][pname]
    vr = pb["variants"]
    L = [f"{'Status':10}| " + " | ".join(f"{nm}: E[R] / vs ctrl [95%] / mean ret% / stopped / hold" for nm in ("A", "B", "C"))]
    def cell(blk):
        a, dr, dp = blk["as_traded"], blk["vs_control_R"], blk["vs_control_ret_pct"]
        if a["n_trades"] < 5:
            return f"n {a['n_trades']} (too few)"
        al = (dr or {}).get("all") or {}
        ci = al.get("ci95")
        pl = (dp or {}).get("all") or {}
        return (f"{_er(a)} / {('n/a' if al.get('delta') is None else format(al['delta'], '+.3f'))}R" + (f" [{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else "") + f" / {_h({'mean': a['ret_pct_mean']})}%"
                f" (vs ctrl {('n/a' if pl.get('delta') is None else format(pl['delta'], '+.2f'))}pp) / {_p(a['stopped'])} / {a['hold_mean']}d (n {a['n_trades']})")
    for k in BUCKETS + COMBOS:
        L.append(f"{k:10}| " + " | ".join(cell(vr["buckets"][k][nm]) for nm in ("A", "B", "C")))
    cl = []
    for nm in ("A", "B", "C"):
        c = vr["control"][nm]
        cl.append(f"{nm}: E[R] {_er(c)} (ret {_h({'mean': c.get('ret_pct_mean')})}%, stopped {_p(c.get('stopped'))}, hold {c.get('hold_mean')}d, payoff {_pay(c.get('payoff'))}, n {c['n_trades']})")
    L.append(f"{'CONTROL':10}| " + " | ".join(cl))
    for cname, cv in vr.get("extra_controls", {}).items():
        L.append(f"{cname:10}| " + " | ".join(f"{nm}: E[R] {_er(cv[nm])} (ret {_h({'mean': cv[nm].get('ret_pct_mean')})}%, stopped {_p(cv[nm].get('stopped'))}, n {cv[nm]['n_trades']})" for nm in ("A", "B", "C")))
    return L


def _t1_lines(d: dict, pname: str) -> list:
    T = d["test1_entry"][pname]
    L = []
    for k in BUCKETS + COMBOS:
        b = T[k]
        no, at, fi, uf = b["next_open_all"], b["as_traded"], b["filled"], b["unfilled"]
        if no["n_trades"] < 5:
            L.append(f"{k:10}| rows {b['rows']} | next open n {no['n_trades']} (too few)")
            continue
        rd = b["next_open_reading"]
        L.append(f"{k:10}| NEXT OPEN, every row: E[R] {_ci(no['expectancy_R'], '{:+.3f}')} | minus control {_dr(b['next_open_all_vs_control'])} | stopped {_p(no['stopped'])} | mean ret {_h({'mean': no.get('ret_pct_mean')})}% | n {no['n_trades']} | -> {rd['reading']}")
        if at["n_trades"] >= 5:
            L.append(f"{'':10}| AS TRADED (buy-stop, filled rows only): E[R] {_ci(at['expectancy_R'], '{:+.3f}')} | minus control {_dr(b['as_traded_vs_control'])} | stopped {_p(at['stopped'])} | mean ret {_h({'mean': at.get('ret_pct_mean')})}% | n {at['n_trades']}")
        if fi["rows"] >= 5 and fi["next_open"]["n_trades"] >= 5:
            pr = fi["paired"]
            L.append(f"{'':10}| SAME ROWS THAT FILLED (n {fi['rows']}; picked by a later rise to the trigger, so only the PAIRED figure measures the entry price, the next-open figure here is flattered by that selection): next open E[R] {_ci(fi['next_open']['expectancy_R'], '{:+.3f}')} (minus control {_dr(fi['next_open_vs_control'])}) | buy-stop E[R] {_ex(fi['as_traded'])} | "
                     f"paired buy-stop minus next open: R {_ci(pr['R'], '{:+.3f}')} (halves {_h(pr['R_halves']['train'])} / {_h(pr['R_halves']['test'])}), ret {_ci(pr['ret_pct'], '{:+.2f}')}pp | order paid {pr['entry_premium_pct']}% over the next open on average, "
                     f"filled on session 1 for {None if pr['filled_session_1'] is None else round(100 * pr['filled_session_1'])}% of rows")
        if uf["rows"] >= 5 and uf["next_open"]["n_trades"] >= 5:
            L.append(f"{'':10}| ROWS THE ORDER NEVER FILLED (n {uf['rows']}), at the next open: E[R] {_ci(uf['next_open']['expectancy_R'], '{:+.3f}')} | minus control {_dr(b['unfilled']['next_open_vs_control'])} | stopped {_p(uf['next_open']['stopped'])}")
    return L


def _t2_lines(d: dict) -> list:
    T = d["test2_simple"]
    L = [f"simple filter = Stage 2 AND universe RS percentile above {T['rs_min']:.0f} (P.rs_pct: 3 / 6 / 12-month return rank among the {d['span']['symbols']} symbols), entered at the next open | rows {T['rows']} on {T['days']} days, {T['symbols']} symbols",
         "rows per reference: " + ", ".join(f"{n} {r} (overlap with the simple filter {T['overlap_with_simple'][n]})" for n, r in T["refs_rows"].items())]
    fw = T["forward"]
    L.append(f"20d fwd (mkt-adj.) of the simple filter {_ci(fw['simple']['fwd20'])} (halves {_h(fw['simple']['halves']['train'])} / {_h(fw['simple']['halves']['test'])}) | ATR-matched vs the rest of the universe {_dl(fw['vs_universe'])} | vs Stage 2 with RS at or below the cut {_dl(fw['vs_stage2_at_or_below'])}")
    for nm in ("A", "B", "C"):
        v = T["variants"][nm]
        sm, ct = v["simple"], v["control"]
        L += ["", f"-- variant {nm}: {d['populations']['ALL']['variants']['definitions'][nm]}",
              f"{'Row':22}| {'E[R]':8}| {'minus control [95%] (train/test)':44}| stopped | mean ret% | hold | n",
              f"{'SIMPLE (S2 + RS)':22}| {_ex(sm):8}| {_dr(v['vs_control_R']):44}| {_p(sm.get('stopped')):7} | {_h({'mean': sm.get('ret_pct_mean')}):9} | {sm.get('hold_mean')}d | {sm['n_trades']}",
              f"{'CONTROL (any stock)':22}| {_ex(ct):8}| {'0':44}| {_p(ct.get('stopped')):7} | {_h({'mean': ct.get('ret_pct_mean')}):9} | {ct.get('hold_mean')}d | {ct['n_trades']}"]
        for rn, r in v["refs"].items():
            rb = r["block"]
            L.append(f"{rn:22}| {_ex(rb):8}| {_dr(r['vs_control_R']):44}| {_p(rb.get('stopped')):7} | {_h({'mean': rb.get('ret_pct_mean')}):9} | {rb.get('hold_mean')}d | {rb['n_trades']}")
        L.append(f"   the owner's rule on the simple filter vs control: {v['reading_vs_control']['reading']}")
        for rn in ("POOL", "FUNNEL", "FUNNEL_TOP50", "STAGE2_RS_AT_OR_BELOW"):
            r = v["refs"][rn]
            L.append(f"   SIMPLE minus {rn}: R {_dr(r['simple_minus_ref_R'])} | mean ret {_dr(r['simple_minus_ref_ret_pct']).replace('R', 'pp', 1)}")
    for nm in ("FUNNEL", "FUNNEL_TOP50"):
        fb = T["funnel_as_traded"][nm]
        L.append(f"{nm} AS TRADED (buy-stop, variant A) for reference: E[R] {_ci(fb.get('expectancy_R'), '{:+.3f}')} | stopped {_p(fb.get('stopped'))} | n {fb['n_trades']}")
    return L


def render(d: dict) -> str:
    if d.get("state") != "done":
        return f"Surge status study: {d.get('state')} {d.get('error', '')}"
    cn, dg = d["counts"], d["funnel_diag"]
    L = ["SURGE FORWARD RETURNS BY STATUS: ENTRY MECHANIC (test 1), 1-LAYER vs 14-LAYER FILTER (test 2), CONVICTION TIER (study 1) AND STOP-WIDTH SENSITIVITY (study 2), owner's orders of 11 Dec 2026",
         f"generated {d['generated_at']} | {d['rows']} stock-days | {d['span']['symbols']} symbols | {d['span']['days']} signal days {d['span']['first_signal_day']} -> {d['span']['last_signal_day']} | step {d['step']} | "
         f"train/test split {d['split_date']} | {d.get('runtime_sec')} s", "Measurement only. No threshold, state, trigger or level is changed by this study.", "",
         f"counts: {', '.join(f'{k} {n}' for k, n in cn.items() if k != 'ttypes')}", f"funnel (near horizon, Stage 2 rows): {dg}",
         "Definitions: 20d Fwd = next open -> close of j+20 minus the index; E[R] = trades with the stop of variant A (1.5 ATR, 20-session exit), READY/LATE at the next open, un-broken at the report's buy-stop; Control = every stock at the next open "
         "with the same stop and exit; ATR-delta = matched against the rest of the universe; TOP50 = the rows the Trade Desk would surface (tiers A, B, C: the top half of the day's funnel pool by conviction)."]
    if d.get("test1_entry") and d.get("test2_simple"):
        L += ["", "== TEST 1: THE ENTRY MECHANIC (owner's order, 11 Dec 03:46 IST): the same states entered at the NEXT OPEN (exactly like the control) instead of the buy-stop at the pivot; 1.5 ATR stop, 20-session exit",
              "   Decision wording fixed before the run: Test 1 is positive for WATCHING if its next-open E[R] minus the same-entry control is above +0.20R with both halves positive (the owner's rule); positive in sign but under the rule or with an interval "
              "that includes zero is reported as that, not as a flip. The 'same rows that filled' line holds the selection fixed and isolates the entry price through the PAIRED difference; its own next-open E[R] is selected on a later price rise and is not a result."]
        for pname in ("TOP50", "ALL"):
            L += ["", f"-- population {pname}"] + _t1_lines(d, pname)
        L += ["", f"== TEST 2: THE 1-LAYER FILTER vs THE 14-LAYER FUNNEL (owner's order, 11 Dec 03:46 IST): Stage 2 + RS above {d['test2_simple']['rs_min']:.0f}, next open, 1.5 ATR stop (variant A), 20-session exit",
              "   Decision wording fixed before the run: 'matches or beats' the funnel means SIMPLE minus the funnel reference has an interval that includes zero or is positive; if the simple filter AND the funnel are both at the control, the reading is "
              "'no edge in either', not 'simplify'."] + _t2_lines(d)
    for pname, title in (("TOP50", "STUDY 1: TOP 50% BY CONVICTION (tiers A, B, C: the funnel as the Trade Desk shows it)"), ("TIER_A", "TIER A ONLY (top 10%)"), ("ALL", "NO TIER (every Stage 2 row: the earlier study, same rows)")):
        pb = d["populations"][pname]
        L += ["", f"== {title}: {pb['rows']} rows in the population; counts {pb['counts']}"] + _owner_table(d, pname)
    ec = d.get("extra_controls_forward", {})
    vr_all = d["populations"]["ALL"].get("variants", {})
    L += ["", "== DOES THE STATUS ADD ANYTHING TO THE TIER? (the tier alone, any status, entered at the next open; 20-session forward return and E[R] on variants A / B / C)"]
    for nm, blk in ec.items():
        er = (vr_all.get("extra_controls", {}).get(nm) or {})
        L.append(f"{nm:11}| rows {blk['rows']} | 20d fwd {_ci(blk['fwd20'])} (halves {_h(blk['halves']['train'])} / {_h(blk['halves']['test'])}) | E[R] " + " | ".join(f"{v}: {_er(er.get(v) or {})}" for v in ("A", "B", "C")))
    L += ["", "== STUDY 2: STOP-WIDTH SENSITIVITY, same rows, no tier. " + " | ".join(f"{k}: {v}" for k, v in vr_all["definitions"].items()),
          "   E[R] is each variant's own R (not comparable across variants); the mean % return per trade is. 'vs ctrl' = the control on the SAME variant (every stock, next open, same stop and exit)."] + _variant_lines(d, "ALL")
    L += ["", "== STUDY 2 on the TOP 50% by conviction"] + _variant_lines(d, "TOP50")
    for pname in ("TOP50",):
        t = d["populations"][pname]["trades"]
        L += ["", f"== R-MULTIPLES, variant A, population {pname} (as traded)"]
        for k in BUCKETS + COMBOS:
            r = t["buckets"][k]["as_traded"]
            if r["n_trades"] < 5:
                L.append(f"{k:10} n {r['n_trades']} (too few)")
                continue
            L.append(f"{k:10} n {r['n_trades']} | win {_p(r['win_rate'])} avg win {r['avg_win_R']:+.2f}R avg loss {r['avg_loss_R']:+.2f}R payoff {_pay(r['payoff'])} | E[R] {_ci(r['expectancy_R'], '{:+.3f}')} halves {_h(r['halves_R']['train'])}/{_h(r['halves_R']['test'])} | "
                     f"+1R {_p(r['reach_1R'])} +2R {_p(r['reach_2R'])} +3R {_p(r['reach_3R'])} stopped {_p(r['stopped'])} | MAE {r['mae_R']['mean']:+.2f}R / {r['mae_pct']['mean']:+.1f}%")
        L += ["", f"== LIVE CARD LEVELS (Layer 13 structural stops, 6% cap), population {pname}"]
        for k in BUCKETS + COMBOS:
            r, lr = t["buckets"][k]["live_card"], t["buckets"][k]["live_card_rows"]
            if r["n_trades"] < 5:
                L.append(f"{k:10} rows with a card {lr['ok']}, over the cap {lr['over_risk_cap']} | n {r['n_trades']} (too few)")
                continue
            L.append(f"{k:10} rows with a card {lr['ok']}, over the cap {lr['over_risk_cap']} | n {r['n_trades']} | win {_p(r['win_rate'])} E[R] {_ci(r['expectancy_R'], '{:+.3f}')} | vs control {_dr(t['buckets'][k]['vs_control_R_live_card'])}")
    for pname in ("TOP50", "ALL"):
        L += ["", f"== THE EXHAUSTION GATE by state, population {pname}: rows that failed it (now EXCLUDED) minus rows that passed, 20-session market-adjusted return (reported; thresholds not changed)"]
        for k, g in d["populations"][pname]["gate"].items():
            L.append(f"{k:10} passed {g['n_passed']} (mean {g['fwd20_passed']}) | failed {g['n_failed_gate']} (mean {g['fwd20_failed']}) | failed minus passed {_dl(g['failed_minus_passed'])}")
    L += ["", "CAVEATS: today's constituents (survivorship); consecutive days of one stock are one trade seen many times, so rows are not independent trades and the effective sample is far smaller than the row counts (TOP50 statuses "
          "are small); no costs or slippage; about 2.3 years after the warm-up, one regime period; the conviction weights are hand-set design values; daily bars hide the intraday order of stop and target (the stop wins ties); "
          "variant C has no trades in the last 40 sessions (window incomplete), A and B none in the last 20; trailing-EMA exits fill at the next open; Layer 13's levels were never fitted; ATR-matching removes the volatility "
          "difference, not a sector or regime tilt; the stop variants are tried on the data they are judged on, so a winning variant is a hypothesis for a held-out period, not a result.", "Nothing is changed by this study."]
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

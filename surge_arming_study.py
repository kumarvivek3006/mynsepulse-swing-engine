"""
surge_arming_study.py — forward returns by arming criterion and by setup state, and the calibration of three arming thresholds (owner's order of 6 Dec 15:44 IST).
Measurement only: nothing here writes to a signal table, the live scan, the position engine or the Surge report, and no threshold is changed by it. Output: one JSON document in engine_settings
(key surge_arming_study) and `SURGE|ARMSTUDY|` log lines.

Population: every symbol with price history, on every 5th session from bar 260 (the same calendar day for every symbol, as the layer study). At the close of day i the live code is run
exactly as the report runs it (surge_report.classify, surge_arming.measure / assess, the sector rank and regime of that day), so what is measured is what the report would have shown.
Two populations: the UNIVERSE (every stock-day with a valid bar) and the CANDIDATES (Stage 2 and classify() = watchlist, i.e. un-broken and near the high; this is where ARMED lives).
For the composite states the pool is Stage 2 with classify() ready or watchlist. The conviction tier (layers 1-9) is NOT applied: this is a study of the arming layer on top of the stage rule.

Two kinds of return, because an ARMED setup is a resting order, not a market entry:
  forward   next open -> close of session i+h, minus the index over the same stretch (market-adjusted, no costs). The number the spec asks for. The right measure for FRESH and LATE
            (the card says: fill at the next open). For ARMED it ignores that the order fills only if price reaches pivot + 0.25% inside the expiry.
  order     the buy-stop itself: filled on the first of the next ARM_EXPIRY sessions whose high reaches the arm price (at the open if it gaps above it); return = fill -> close of
            fill session + h, minus the index (previous close of the fill session -> same close). Unfilled orders are counted (fill rate) and have no return. The same construction is
            applied to every un-broken candidate, so ARMED is compared with "a buy-stop on any near-the-high Stage 2 stock", not with a market entry.
Horizons h = 10, 20, 60 sessions.

Comparison (every number below): the mean return of group A minus group B, MATCHED on volatility: the difference is taken inside ATR% quintiles of the population and averaged with A's counts as
weights (the Tier 1 control: a group does not look good just because it is more volatile). 95% interval: month-block bootstrap (rows in a month share the market's mood), 1000 resamples.
Also the delta on the train half and the test half (split at the median date of the rows used). Groups under 30 rows are flagged `small`: their interval means little.

Threshold sweeps: volume dry-up 0.6 / 0.7 / 0.8 / 0.9 (and 1.0, which is the universe median, as a reference) and the criterion dropped; ATR rank 20 / 30 / 40 and dropped; proximity 2 / 3 / 5 %.
Each setting redefines ARMED (all the other criteria at their live values). Picking the best of ~15 settings on the same data is a selection: a setting is only worth adopting if it wins on the
TRAIN half AND holds on the TEST half with an interval that excludes zero. The study does not change a threshold; it reports.

Caveats printed every time: the universe is today's constituents (survivorship); windows overlap (hence month blocks); the history is about 3.3 years and 260 bars are spent on warm-up, so
the signal days cover roughly 2.3 years (not 3); one regime period; ARMED may be a handful of rows (read n first); no costs, no stops (a return study, not a trade simulation); the RS criterion
is a percentile at its 6-month high, not an RS line.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

import numpy as np

import surge_arming as AR
import surge_core as S

log = logging.getLogger("surge.armstudy")
KEY = "surge_arming_study"
LOG_PREFIX = "SURGE|ARMSTUDY|"
HZ = (10, 20, 60)
START_BAR = 260
STEP = 5
BOOT_REPS = 1000
HALF_REPS = 500
SMALL_N = 30
NBINS = 5
STATES = AR.STATES
CRIT = AR.CRITERIA
PAIRS = [("armed", "watching"), ("armed", "watchlist"), ("armed", "late"), ("fresh", "late"), ("watching", "watchlist")]
SWEEPS = {"volume_dryup": [0.6, 0.7, 0.8, 0.9, 1.0, None], "atr_contraction": [20, 30, 40, None], "pivot_proximity": [2.0, 3.0, 5.0]}
LIVE = {"volume_dryup": 0.7, "atr_contraction": 30, "pivot_proximity": 3.0}


def _f(x, nd=3):
    try:
        return None if x is None or not np.isfinite(x) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- pure statistics
def atr_bins(atr, q: int = NBINS) -> np.ndarray:
    """Quintile bin of each row's ATR% (edges from the rows given)."""
    atr = np.asarray(atr, float)
    ok = np.isfinite(atr)
    if ok.sum() < q * 5:
        return np.zeros(len(atr), int)
    edges = np.percentile(atr[ok], np.linspace(0, 100, q + 1)[1:-1])
    return np.digitize(np.where(ok, atr, np.nanmedian(atr)), edges)


def _cells(idx, bins, ret, mask, M, B):
    n = np.bincount(idx[mask] * B + bins[mask], minlength=M * B).reshape(M, B).astype(float)
    s = np.bincount(idx[mask] * B + bins[mask], weights=ret[mask], minlength=M * B).reshape(M, B)
    return n, s


def _matched_from_cells(na, sa, nb, sb):
    """Volatility-matched mean difference from per-bin counts and sums (last axis = bins). A's counts are the weights; a bin without both groups is left out."""
    with np.errstate(divide="ignore", invalid="ignore"):
        d = sa / na - sb / nb
        w = np.where((na > 0) & (nb > 0), na, 0.0)
        return (w * np.nan_to_num(d)).sum(-1) / w.sum(-1)


def matched(ret, a, b, atr, month, reps: int = BOOT_REPS, seed: int = 11) -> dict | None:
    """Group A minus group B on `ret`, volatility matched, with a month-block bootstrap interval. a, b: boolean masks over the same rows (disjoint). None when either group has < 5 rows
    with a return."""
    ret = np.asarray(ret, float)
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    ok = np.isfinite(ret) & np.isfinite(np.asarray(atr, float))
    a, b = a & ok, b & ok
    if a.sum() < 5 or b.sum() < 5:
        return None
    m = a | b
    bins = atr_bins(np.asarray(atr, float)[m])
    full_bins = np.zeros(len(ret), int)
    full_bins[m] = bins
    u, inv = np.unique(np.asarray(month)[m], return_inverse=True)
    idx = np.zeros(len(ret), int)
    idx[m] = inv
    M, B = len(u), NBINS
    na, sa = _cells(idx, full_bins, ret, a, M, B)
    nb, sb = _cells(idx, full_bins, ret, b, M, B)
    point = float(_matched_from_cells(na.sum(0), sa.sum(0), nb.sum(0), sb.sum(0)))
    out = {"n_a": int(a.sum()), "n_b": int(b.sum()), "mean_a": _f(ret[a].mean()), "mean_b": _f(ret[b].mean()), "raw_delta": _f(ret[a].mean() - ret[b].mean()), "matched_delta": _f(point),
           "months": int(M), "small": bool(a.sum() < SMALL_N or b.sum() < SMALL_N), "ci95": None}
    if M >= 6 and np.isfinite(point):
        rng = np.random.default_rng(seed)
        pick = rng.integers(0, M, size=(reps, M))
        boot = _matched_from_cells(na[pick].sum(1), sa[pick].sum(1), nb[pick].sum(1), sb[pick].sum(1))
        out["ci95"] = [_f(np.nanpercentile(boot, 2.5)), _f(np.nanpercentile(boot, 97.5))]
    return out


def halves(ret, a, b, atr, month, date) -> dict:
    """matched() on all rows, on the train half (before the median date of the rows with a return) and on the test half."""
    ret = np.asarray(ret, float)
    used = (np.asarray(a, bool) | np.asarray(b, bool)) & np.isfinite(ret)
    if used.sum() < 20:
        return {"all": None, "train": None, "test": None, "mid": None}
    d = np.asarray(date)
    mid = np.sort(d[used])[used.sum() // 2]
    tr, te = d < mid, d >= mid
    return {"mid": str(mid), "all": matched(ret, a, b, atr, month), "train": matched(ret, np.asarray(a, bool) & tr, np.asarray(b, bool) & tr, atr, month, HALF_REPS, 12),
            "test": matched(ret, np.asarray(a, bool) & te, np.asarray(b, bool) & te, atr, month, HALF_REPS, 13)}


def fill_outcome(b, mk, j: int, arm: float, expiry: int, hs=HZ):
    """The buy-stop at `arm` placed after the close of bar j. Returns (sessions until fill, {h: market-adjusted % return from the fill}) or (None, {}) when it does not fill inside
    `expiry` sessions. Fill = max(arm, open) on the first session whose high reaches arm; the return runs to the close of fill session + h, the index from the close before the fill session."""
    for k in range(j + 1, min(j + 1 + expiry, b.n)):
        if b.h[k] >= arm:
            fill = max(arm, float(b.o[k]))
            rets = {}
            for h in hs:
                if k + h < b.n and np.isfinite(mk[k + h]) and np.isfinite(mk[k - 1]) and mk[k - 1] > 0 and fill > 0:
                    rets[h] = 100.0 * (b.c[k + h] / fill - 1.0) - 100.0 * (mk[k + h] / mk[k - 1] - 1.0)
            return k - j, rets
    return None, {}


# ---------------------------------------------------------------------------------------------- collection
def collect(ctx, step: int = STEP, start_bar: int = START_BAR, prog=None, symbols=None) -> dict:
    """One row per (symbol, sampled day) with a valid bar: the live classification and measurements, and the forward and order returns."""
    import e2_regime as RG
    import surge_layers_a as LA
    import surge_report as R
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    days = list(range(start_bar, len(cal) - 1, step))
    rk = P.sector_rank
    rk_arr, rk_col = rk.to_numpy(float), {c: k for k, c in enumerate(rk.columns)}
    n_sec = np.isfinite(rk_arr).sum(1)
    reg = {i: (RG.label(float(P.regime.iloc[i]["score"]))[0] if i < len(P.regime) and np.isfinite(float(P.regime.iloc[i]["score"])) else None) for i in days}
    syms = [s for s in (symbols or P.close.columns) if ctx.bars(s) is not None]
    cols = ["sym", "date", "month", "atr", "stage", "status", "failed", "sessions_ago", "ext_pct", "state", "dist", "atr_rank", "vol_ratio", "lows_rising", "ma", "rs_high", "close_range",
            "sector_rank", "risk_off", "fill_k"] + [f"fwd{h}" for h in HZ] + [f"fill{h}" for h in HZ]
    acc = {c: [] for c in cols}
    nan = float("nan")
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
            srank = None
            if sec in rk_col and n_sec[i] >= 3 and np.isfinite(rk_arr[i, rk_col[sec]]):
                srank = int(rk_arr[i, rk_col[sec]])
            a = AR.assess(b, j, trig, rs_hist, srank, reg[i])
            m = AR.measure(b, j, rs_hist, srank, reg[i])
            row = {"sym": s, "date": cal[i], "month": int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]), "atr": float(b.atr_pct[j]), "stage": nan if stage is None else float(stage),
                   "status": {"ready": 1, "watchlist": 0, "not_actionable": -1}[trig["status"]], "failed": 1.0 if trig.get("failed_breakout") else 0.0,
                   "sessions_ago": float(trig.get("sessions_ago", nan)), "ext_pct": nan if trig["status"] != "ready" else 100.0 * (float(b.c[j]) / float(trig["pivot"]) - 1.0),
                   "state": (a["setup_state"] or "") if trig["status"] in ("ready", "watchlist") else "", "dist": nan if m["distance_to_pivot_pct"] is None else m["distance_to_pivot_pct"],
                   "atr_rank": nan if m["atr_pct_rank"] is None else m["atr_pct_rank"], "vol_ratio": nan if m["volume_ratio"] is None else m["volume_ratio"],
                   "lows_rising": nan if m["lows_rising"] is None else float(m["lows_rising"]), "ma": nan if m["ma_alignment"] is None else float(m["ma_alignment"]),
                   "rs_high": nan if m["rs_at_high"] is None else float(m["rs_at_high"]), "close_range": nan if m["close_range_pct"] is None else m["close_range_pct"],
                   "sector_rank": nan if srank is None else float(srank), "risk_off": 1.0 if reg[i] == "risk_off" else 0.0, "fill_k": nan}
            for h in HZ:
                ok = j + h < b.n and np.isfinite(mk[j + h])
                row[f"fwd{h}"] = 100.0 * (b.c[j + h] / b.o[j + 1] - 1.0) - 100.0 * (mk[j + h] / mk[j] - 1.0) if ok else nan
                row[f"fill{h}"] = nan
            if trig["status"] == "watchlist" and not np.isnan(b.high52[j]):
                arm = AR._tick_up(float(b.high52[j]) * (1.0 + AR.ARM_BUFFER))
                k, rets = fill_outcome(b, mk, j, arm, AR.ARM_EXPIRY_SESSIONS)
                if k is not None:
                    row["fill_k"] = float(k)
                    for h, v in rets.items():
                        row[f"fill{h}"] = float(v)
            for c in cols:
                acc[c].append(row[c])
        if prog and (si + 1) % 50 == 0:
            prog(f"{si + 1}/{len(syms)} symbols")
    return {c: (np.array(v, dtype="datetime64[D]") if c == "date" else np.array(v, dtype=object) if c in ("sym", "state") else np.array(v, dtype=float)) for c, v in acc.items()}


# ---------------------------------------------------------------------------------------------- the criteria and the sweeps on arrays
def crit_arrays(A: dict, prox=None, atr_max=None, vol_dry=None, tight=None, sector_top=None) -> dict:
    """The eight booleans for every row, vectorised, from the stored measurements; thresholds default to the live ones. `known` says which rows had the input at all."""
    prox = AR.PROX_PCT if prox is None else prox
    atr_max = AR.ATR_PCTL_MAX if atr_max is None else atr_max
    vol_dry = AR.VOL_DRY if vol_dry is None else vol_dry
    tight = AR.TIGHT_PCT if tight is None else tight
    sector_top = AR.SECTOR_TOP if sector_top is None else sector_top
    with np.errstate(invalid="ignore"):
        ok = {"pivot_proximity": (A["dist"] > 0) & (A["dist"] <= prox), "atr_contraction": A["atr_rank"] <= atr_max, "volume_dryup": A["vol_ratio"] < vol_dry, "higher_lows": A["lows_rising"] == 1.0,
              "ma_alignment": A["ma"] == 1.0, "rs_leading": A["rs_high"] == 1.0, "tight_closes": A["close_range"] <= tight,
              "sector_regime": (A["sector_rank"] <= sector_top) & ~((AR.REGIME_BLOCKS) & (A["risk_off"] == 1.0))}
    known = {"pivot_proximity": np.isfinite(A["dist"]), "atr_contraction": np.isfinite(A["atr_rank"]), "volume_dryup": np.isfinite(A["vol_ratio"]), "higher_lows": np.isfinite(A["lows_rising"]),
             "ma_alignment": np.isfinite(A["ma"]), "rs_leading": np.isfinite(A["rs_high"]), "tight_closes": np.isfinite(A["close_range"]), "sector_regime": np.isfinite(A["sector_rank"])}
    return {"ok": {k: np.asarray(v, bool) for k, v in ok.items()}, "known": known}


def armed_mask(A: dict, drop=(), **thr) -> np.ndarray:
    """ARMED under the given thresholds: un-broken (classify watchlist), not a failed breakout, every non-dropped criterion true. At the live thresholds this equals state == 'armed'."""
    c = crit_arrays(A, **thr)["ok"]
    m = (A["status"] == 0) & (A["failed"] == 0)
    m &= c["pivot_proximity"]
    for k in CRIT:
        if k != "pivot_proximity" and k not in drop:
            m &= c[k]
    return m


def _stat(A, mask_a, mask_b, key, h):
    return halves(A[f"{key}{h}"], mask_a, mask_b, A["atr"], A["month"], A["date"])


def _fill_rate(A, mask):
    n = int(mask.sum())
    return {"n": n, "fill_rate": _f(np.isfinite(A["fill_k"][mask]).mean()) if n else None, "median_sessions_to_fill": _f(np.nanmedian(A["fill_k"][mask])) if n and np.isfinite(A["fill_k"][mask]).any() else None}


def study_criteria(A: dict) -> dict:
    pools = {"candidates": (A["stage"] == 2) & (A["status"] == 0), "universe": np.isfinite(A["atr"])}
    c = crit_arrays(A)
    out = {}
    for pn, pop in pools.items():
        out[pn] = {}
        for k in CRIT:
            m = pop & c["known"][k]
            out[pn][k] = {"known_share": _f(float(m.sum()) / max(int(pop.sum()), 1)), "pass_share": _f(float((m & c["ok"][k]).sum()) / max(int(m.sum()), 1)),
                          **{f"h{h}": _stat(A, m & c["ok"][k], m & ~c["ok"][k], "fwd", h) for h in HZ}}
    return out


def study_states(A: dict) -> dict:
    s2 = A["stage"] == 2
    pool = s2 & (A["status"] >= 0)
    out = {"counts": {st: int(((A["state"] == st) & s2).sum()) for st in STATES}, "vs_pool": {}, "vs_stage2": {}, "pairs": {}, "order_vs_pool": {}}
    unb = s2 & (A["status"] == 0)
    for st in STATES:
        a = (A["state"] == st) & s2
        out["vs_pool"][st] = {f"h{h}": _stat(A, a, pool & ~a, "fwd", h) for h in HZ}
        out["vs_stage2"][st] = {f"h{h}": _stat(A, a, s2 & ~a, "fwd", h) for h in HZ}
        if st in ("armed", "watching", "watchlist"):
            out["order_vs_pool"][st] = {"fill": _fill_rate(A, a), **{f"h{h}": _stat(A, a, unb & ~a, "fill", h) for h in HZ}}
    for x, y in PAIRS:
        out["pairs"][f"{x}-{y}"] = {f"h{h}": _stat(A, (A["state"] == x) & s2, (A["state"] == y) & s2, "fwd", h) for h in HZ}
    return out


def study_sweeps(A: dict) -> dict:
    unb = (A["stage"] == 2) & (A["status"] == 0)
    out = {}
    for param, values in SWEEPS.items():
        out[param] = []
        for v in values:
            if v is None:
                am = armed_mask(A, drop=(param,)) if param != "pivot_proximity" else None
                if am is None:
                    continue
                label = "dropped"
            else:
                am = armed_mask(A, **{{"volume_dryup": "vol_dry", "atr_contraction": "atr_max", "pivot_proximity": "prox"}[param]: v})
                label = v
            am = am & unb
            row = {"setting": label, "live": LIVE.get(param) == v, "fill": _fill_rate(A, am), "n_armed": int(am.sum())}
            for h in HZ:
                row[f"fwd_h{h}"] = _stat(A, am, unb & ~am, "fwd", h)
                row[f"order_h{h}"] = _stat(A, am, unb & ~am, "fill", h)
            out[param].append(row)
    return out


def verdicts(sw: dict) -> dict:
    """For each parameter: the setting with the best TRAIN-half matched delta (20-session forward return, at least SMALL_N armed rows), and whether the TEST half confirms it with an interval above zero.
    Never a recommendation to change on its own: it states what the data supports."""
    out = {}
    for param, rows in sw.items():
        cands = []
        for r in rows:
            st = (r.get("fwd_h20") or {}).get("train")
            if st and r["n_armed"] >= SMALL_N and st.get("matched_delta") is not None:
                cands.append((st["matched_delta"], r))
        if not cands:
            out[param] = {"best_train": None, "reading": "no setting has 30 or more ARMED rows with a return on the train half: nothing to choose between"}
            continue
        d, r = max(cands, key=lambda t: t[0])
        te = (r.get("fwd_h20") or {}).get("test") or {}
        ci = te.get("ci95")
        confirmed = bool(te.get("matched_delta") is not None and te["matched_delta"] > 0 and ci and ci[0] > 0)
        out[param] = {"best_train": r["setting"], "train_delta": d, "test_delta": te.get("matched_delta"), "test_ci95": ci, "n_armed": r["n_armed"], "live": r["live"], "test_confirms": confirmed,
                      "reading": (f"{param}: best on train is {r['setting']} (matched delta {d:+.2f} pts at 20 sessions); the test half "
                                  + ("confirms it (interval above zero)" if confirmed else "does NOT confirm it (delta or interval not above zero)") + (" and it is the live setting" if r["live"] else " and it differs from the live setting"))}
    return out


def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    t0 = time.time()
    A = collect(ctx, step=step, prog=prog)
    out["rows"] = int(len(A["atr"]))
    s2 = A["stage"] == 2
    out["populations"] = {"universe_rows": int(len(A["atr"])), "stage2_rows": int(s2.sum()), "candidates_unbroken": int((s2 & (A["status"] == 0)).sum()), "ready_rows": int((s2 & (A["status"] == 1)).sum()),
                          "symbols": int(len(set(A["sym"]))), "signal_days": int(len(set(A["date"]))), "first_day": str(A["date"].min()) if len(A["date"]) else None, "last_day": str(A["date"].max()) if len(A["date"]) else None}
    out["consistency"] = {"armed_rows_by_state": int(((A["state"] == "armed")).sum()), "armed_rows_by_vectorised_rule": int((armed_mask(A)).sum()),
                          "mismatches": int(((A["state"] == "armed") != armed_mask(A)).sum())}
    if prog:
        prog("criteria")
    out["criteria"] = study_criteria(A)
    if prog:
        prog("states")
    out["states"] = study_states(A)
    if prog:
        prog("sweeps")
    out["sweeps"] = study_sweeps(A)
    out["verdicts"] = verdicts(out["sweeps"])
    out["distributions"] = {k: {"min": _f(np.nanmin(A[k][(s2) & (A["status"] == 0)])), "median": _f(np.nanmedian(A[k][(s2) & (A["status"] == 0)])), "max": _f(np.nanmax(A[k][(s2) & (A["status"] == 0)]))}
                            for k in ("dist", "vol_ratio", "atr_rank", "close_range") if np.isfinite(A[k][(s2) & (A["status"] == 0)]).any()}
    out["live_thresholds"] = {"prox_pct": AR.PROX_PCT, "atr_pctl_max": AR.ATR_PCTL_MAX, "vol_dry": AR.VOL_DRY, "tight_pct": AR.TIGHT_PCT, "sector_top": AR.SECTOR_TOP, "arm_buffer": AR.ARM_BUFFER, "expiry": AR.ARM_EXPIRY_SESSIONS}
    out["compute_sec"] = round(time.time() - t0)
    return out


# ---------------------------------------------------------------------------------------------- render
def _d(s) -> str:
    if not s:
        return "n/a"
    ci = s.get("ci95")
    return f"{s['matched_delta']:+.2f} [{ci[0]:+.2f},{ci[1]:+.2f}]" if s.get("matched_delta") is not None and ci else (f"{s['matched_delta']:+.2f} [no interval]" if s.get("matched_delta") is not None else "n/a") + \
        ("*" if s.get("small") else "")


def _line(stat3: dict | None) -> str:
    if not stat3 or not stat3.get("all"):
        return "n/a"
    a = stat3["all"]
    return f"n {a['n_a']}/{a['n_b']}{'*' if a.get('small') else ''}  all {_d(a)}  train {_d(stat3.get('train'))}  test {_d(stat3.get('test'))}"


def render(d: dict) -> str:
    L = [f"state {d.get('state')} · {d.get('rows')} rows · {d.get('populations')} · compute {d.get('compute_sec')}s",
         f"live thresholds {d.get('live_thresholds')} · consistency (vectorised ARMED rule vs live assess) {d.get('consistency')}",
         f"measured among un-broken Stage 2 candidates (min/median/max): {d.get('distributions')}",
         "deltas are matched-on-volatility mean differences in percentage points of market-adjusted return, [month-block 95% interval]; * = a group under 30 rows"]
    for pn in ("candidates", "universe"):
        L.append(f"-- criteria, {pn}: pass minus fail, 20-session forward return")
        for k, v in (d.get("criteria", {}).get(pn) or {}).items():
            L.append(f"  {k:16} known {v['known_share']} pass {v['pass_share']} | {_line(v.get('h20'))}")
    st = d.get("states") or {}
    L.append(f"-- states (Stage 2): rows {st.get('counts')}")
    for s in STATES:
        L.append(f"  {s:9} vs pool, 20s: {_line((st.get('vs_pool') or {}).get(s, {}).get('h20'))}")
    for s in STATES:
        L.append(f"  {s:9} vs all Stage 2, 20s: {_line((st.get('vs_stage2') or {}).get(s, {}).get('h20'))}")
    for k, v in (st.get("pairs") or {}).items():
        L.append(f"  pair {k:20} 20s: {_line(v.get('h20'))}   10s: {_line(v.get('h10'))}   60s: {_line(v.get('h60'))}")
    for k, v in (st.get("order_vs_pool") or {}).items():
        L.append(f"  order {k:9} fill {v['fill']} 20s from fill: {_line(v.get('h20'))}")
    L.append("-- threshold sweeps (ARMED redefined; vs the other un-broken Stage 2 candidates)")
    for param, rows in (d.get("sweeps") or {}).items():
        for r in rows:
            L.append(f"  {param:16} {str(r['setting']):8}{' (live)' if r['live'] else '       '} armed {r['n_armed']:4} fill {r['fill']['fill_rate']} | fwd20 {_line(r.get('fwd_h20'))} | order20 {_line(r.get('order_h20'))}")
    L.append("-- readings (train picks, test confirms)")
    for param, v in (d.get("verdicts") or {}).items():
        L.append(f"  {v['reading']}")
    L.append("caveats: survivorship (today's constituents); overlapping windows (month blocks); about 2.3 years of signal days after the 260-bar warm-up; one regime; selection among ~15 settings; "
             "no costs, no stops; RS is a percentile at its 6-month high; the conviction tier is not applied. Nothing was changed by this study.")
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
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only. No threshold is changed by this study."}
    try:
        import e2_backtest as BT
        data = BT.load_from_db(conn)                                  # prices only: the arming criteria need no fundamentals, shareholding or delivery
        ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge arming study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge arming study")
    try:
        if out["state"] == "done":
            log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

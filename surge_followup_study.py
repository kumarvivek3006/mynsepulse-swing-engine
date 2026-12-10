"""
surge_followup_study.py — two measurements ordered by the owner on 10/11 Dec 2026. Measurement only: nothing here writes to a signal table, the live scan, the position engine or the Surge report,
and no threshold, state or trigger is changed by it. Output: one JSON document in engine_settings (key surge_followup_study) and `SURGE|FOLLOWUP|` log lines.

STUDY A — the relaxed-conjunction ARMED study ("6 of 8")
  APPROACHING = un-broken Stage 2 candidate, not a failed breakout, close within APPROACH_PROX_PCT (5%) below the pivot and 6 or 7 of the 8 arming criteria true (the proximity criterion is
                measured at 5% for this state; every other threshold is the live one).
  ARMED       = unchanged (8 of 8 at the live thresholds, within 3%). It is not touched; rows with all 8 at the 5% proximity but outside 3% are neither state and are only counted.
  Compared with WATCHING (the live state: within 8% of the pivot and 4+ criteria) minus the APPROACHING rows, so the two groups are disjoint. Also against every other un-broken Stage 2 candidate.
  Returns: the arming study's own definitions (population, ATR-matched delta, month-block 95% interval, train / test halves): `forward` = next open -> close of session +h, market-adjusted;
  `order` = a buy-stop at the 52-week high +0.25%, filled inside 5 sessions. In percentage points AND in R-equivalent: pp / (1.5 x ATR%), i.e. R measured with a stop at 1.5 ATR, the Layer 13
  near-horizon cap that sets the stop on most rows. There are NO stops in the simulation (a return study). The owner's bar: APPROACHING beats WATCHING by more than 0.5R at 20 sessions with both
  halves positive. The bar is evaluated literally and the interval is printed beside it.

STUDY B — pivot fires, 3 years of daily bars
  Population: every sampled day, every un-broken Stage 2 candidate (classify() = watchlist) that has a trigger: the live selector (surge_trigger_types.select_trigger_type, with the day's 52-week
  range position) gives the trigger price. Rows the live exhaustion gate would remove (near horizon) are listed separately and are not in the headline. The conviction tier is NOT applied.
  A FIRE = the next session's high is above the trigger price (the monitor fires on LTP > trigger; the high is the upper bound of what any poll can see). Gap-up = that session opens above it.
  Entry for return purposes = max(open, trigger price). `held` = the fire session closes above the trigger. Hold at +5 / +20 = the close of session +5 / +20 is above the trigger.
  Failed fires (close at or below the trigger) are split by where they closed: between the report-day close and the trigger, or below the report-day close (the whole move given back).
  The engine has no "entry" level below the trigger; the report-day close is the nearest reference and is stated as such. The arrays are stored so another reference can be applied.
  Day-volume ratio (fire-day volume over the 50-day mean) is only known at the close; it cannot be used to decide at the time of the fire. The pre-fire dry-up ratio is knowable and is reported too.

Caveats, printed every time: the universe is today's constituents (survivorship); overlapping windows (month blocks); about 2.3 years of signal days after the 260-bar warm-up; one regime period;
no costs, no stops, no slippage; fires are measured on daily bars (intraday path unknown); selection among several thresholds is exposed to the same data it was chosen on.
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

log = logging.getLogger("surge.followup")
KEY = "surge_followup_study"
LOG_PREFIX = "SURGE|FOLLOWUP|"
STEP = int(os.environ.get("SURGE_FUSTUDY_STEP", "2"))
APPROACH_PROX_PCT = float(os.environ.get("SURGE_APPROACH_PROX_PCT", "5.0"))
APPROACH_MIN, APPROACH_MAX = 6, 7
R_ATR_MULT = 1.5                      # R-equivalent: stop at 1.5 ATR (Layer 13 near cap)
HZ = AS.HZ
OWNER_BAR_R = 0.5
BOOT_REPS = 1000
SMALL_N = 30
HOLD_H = (5, 20)
VOL_GRID = (0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0)
PRE_VOL_GRID = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
ENTRY_BUFFER = AR.ARM_BUFFER
_f = AS._f


# ---------------------------------------------------------------------------------------------- pure statistics
def wilson(k: int, n: int, z: float = 1.96) -> dict:
    """Proportion with a Wilson 95% interval."""
    if n <= 0:
        return {"k": int(k), "n": int(n), "p": None, "lo": None, "hi": None}
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return {"k": int(k), "n": int(n), "p": _f(p, 4), "lo": _f(c - h, 4), "hi": _f(c + h, 4)}


def prop_diff(y, a, b, month, reps: int = BOOT_REPS, seed: int = 21) -> dict | None:
    """Mean of y in group a minus mean of y in group b (y is 0/1 or any number), with a month-block bootstrap 95% interval. a, b: disjoint boolean masks. None when a group has < 5 rows."""
    y = np.asarray(y, float)
    a, b = np.asarray(a, bool) & np.isfinite(y), np.asarray(b, bool) & np.isfinite(y)
    if a.sum() < 5 or b.sum() < 5:
        return None
    u, inv = np.unique(np.asarray(month)[a | b], return_inverse=True)
    idx = np.zeros(len(y), int)
    idx[a | b] = inv
    M = len(u)
    na, sa = np.bincount(idx[a], minlength=M).astype(float), np.bincount(idx[a], weights=y[a], minlength=M)
    nb, sb = np.bincount(idx[b], minlength=M).astype(float), np.bincount(idx[b], weights=y[b], minlength=M)
    out = {"n_a": int(a.sum()), "n_b": int(b.sum()), "mean_a": _f(y[a].mean(), 4), "mean_b": _f(y[b].mean(), 4), "delta": _f(y[a].mean() - y[b].mean(), 4), "months": int(M),
           "small": bool(a.sum() < SMALL_N or b.sum() < SMALL_N), "ci95": None}
    if M >= 6:
        rng = np.random.default_rng(seed)
        pick = rng.integers(0, M, size=(reps, M))
        with np.errstate(divide="ignore", invalid="ignore"):
            boot = sa[pick].sum(1) / na[pick].sum(1) - sb[pick].sum(1) / nb[pick].sum(1)
        out["ci95"] = [_f(np.nanpercentile(boot, 2.5), 4), _f(np.nanpercentile(boot, 97.5), 4)]
    return out


def prop_diff_halves(y, a, b, month, date) -> dict:
    y = np.asarray(y, float)
    used = (np.asarray(a, bool) | np.asarray(b, bool)) & np.isfinite(y)
    if used.sum() < 20:
        return {"all": None, "train": None, "test": None, "mid": None}
    d = np.asarray(date)
    mid = np.sort(d[used])[used.sum() // 2]
    tr, te = d < mid, d >= mid
    return {"mid": str(mid), "all": prop_diff(y, a, b, month), "train": prop_diff(y, np.asarray(a, bool) & tr, np.asarray(b, bool) & tr, month, 500, 22),
            "test": prop_diff(y, np.asarray(a, bool) & te, np.asarray(b, bool) & te, month, 500, 23)}


# ---------------------------------------------------------------------------------------------- study A: APPROACHING
def approaching_masks(A: dict) -> dict:
    """The disjoint groups, all inside un-broken Stage 2 (status 0, not a failed breakout). `met5` = criteria true when the proximity criterion is measured at APPROACH_PROX_PCT."""
    c5 = AS.crit_arrays(A, prox=APPROACH_PROX_PCT)["ok"]
    met5 = np.zeros(len(A["atr"]), int)
    for k in AS.CRIT:
        met5 += c5[k].astype(int)
    unb = (A["stage"] == 2) & (A["status"] == 0) & (A["failed"] == 0)
    appr = unb & c5["pivot_proximity"] & (met5 >= APPROACH_MIN) & (met5 <= APPROACH_MAX)
    armed = AS.armed_mask(A) & unb
    watching = (A["state"] == "watching") & (A["stage"] == 2)
    return {"unb": unb, "appr": appr, "armed": armed, "met5": met5, "c5": c5, "watching_rest": watching & ~appr, "other_unb": unb & ~appr,
            "watchlist": (A["state"] == "watchlist") & (A["stage"] == 2) & ~appr, "all8_outside3": unb & c5["pivot_proximity"] & (met5 == len(AS.CRIT)) & ~armed}


def to_r(ret_pp, atr_pct):
    """Percentage-point return to R-equivalent: pp / (R_ATR_MULT x ATR%)."""
    return np.asarray(ret_pp, float) / (R_ATR_MULT * np.asarray(atr_pct, float))


def _cmp(A, a, b, key, h, r_units: bool):
    ret = A[f"{key}{h}"]
    if r_units:
        ret = to_r(ret, A["atr"])
    return AS.halves(ret, a, b, A["atr"], A["month"], A["date"])


def meets_bar(h20: dict | None, bar: float = OWNER_BAR_R) -> dict:
    """The owner's rule applied literally to a halves() result in R units: all-sample matched delta above `bar` and both halves positive. The interval is reported, not required."""
    if not h20 or not h20.get("all"):
        return {"meets": False, "reason": "no estimate (a group is under 5 rows with a return)"}
    d = h20["all"].get("matched_delta")
    tr, te = (h20.get("train") or {}).get("matched_delta"), (h20.get("test") or {}).get("matched_delta")
    ci = h20["all"].get("ci95")
    ok = bool(d is not None and d > bar and tr is not None and te is not None and tr > 0 and te > 0)
    why = f"all {d:+.2f}R" if d is not None else "all n/a"
    why += f", train {tr:+.2f}R" if tr is not None else ", train n/a"
    why += f", test {te:+.2f}R" if te is not None else ", test n/a"
    why += f", interval [{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else ", no interval"
    return {"meets": ok, "reason": why, "ci_excludes_zero": bool(ci and (ci[0] > 0 or ci[1] < 0)), "small": bool(h20["all"].get("small"))}


def study_approaching(A: dict) -> dict:
    M = approaching_masks(A)
    appr = M["appr"]
    n_days = len(set(A["date"][appr].tolist())) if appr.any() else 0
    out = {"counts": {"unbroken_stage2": int(M["unb"].sum()), "approaching": int(appr.sum()), "approaching_6": int((appr & (M["met5"] == 6)).sum()), "approaching_7": int((appr & (M["met5"] == 7)).sum()),
                      "armed_live": int(M["armed"].sum()), "all8_outside_3pct": int(M["all8_outside3"].sum()), "watching_rest": int(M["watching_rest"].sum()), "watchlist": int(M["watchlist"].sum()),
                      "symbols_in_approaching": int(len(set(A["sym"][appr].tolist()))), "signal_days_with_approaching": n_days}}
    missing = {}
    for k in AS.CRIT:
        missing[k] = int((appr & ~M["c5"][k]).sum())
    out["criterion_missing_among_approaching"] = missing
    comps = {"vs_watching_rest": (appr, M["watching_rest"]), "vs_other_unbroken": (appr, M["other_unb"]), "vs_watchlist": (appr, M["watchlist"]),
             "approaching_7_vs_6": (appr & (M["met5"] == 7), appr & (M["met5"] == 6))}
    for name, (a, b) in comps.items():
        out[name] = {}
        for h in HZ:
            out[name][f"forward_h{h}_pp"] = _cmp(A, a, b, "fwd", h, False)
            out[name][f"forward_h{h}_R"] = _cmp(A, a, b, "fwd", h, True)
        out[name]["order_h20_pp"] = _cmp(A, a, b, "fill", 20, False)
        out[name]["order_h20_R"] = _cmp(A, a, b, "fill", 20, True)
        out[name]["fill"] = {"approaching": AS._fill_rate(A, a), "comparison": AS._fill_rate(A, b)}
    out["owner_bar"] = {"rule": f"APPROACHING beats WATCHING by more than {OWNER_BAR_R}R at 20 sessions, with both halves positive (R-equivalent = pp / ({R_ATR_MULT} x ATR%), no stops)",
                        "forward_h20_vs_watching_rest": meets_bar(out["vs_watching_rest"]["forward_h20_R"]), "order_h20_vs_watching_rest": meets_bar(out["vs_watching_rest"]["order_h20_R"]),
                        "forward_h20_vs_other_unbroken": meets_bar(out["vs_other_unbroken"]["forward_h20_R"])}
    out["absolute"] = {name: {f"h{h}": {"n": int(np.isfinite(A[f"fwd{h}"][m]).sum()), "mean_pp": _f(np.nanmean(A[f"fwd{h}"][m])) if np.isfinite(A[f"fwd{h}"][m]).any() else None,
                                       "mean_R": _f(np.nanmean(to_r(A[f"fwd{h}"][m], A["atr"][m]))) if np.isfinite(A[f"fwd{h}"][m]).any() else None}
                              for h in HZ} for name, m in (("approaching", appr), ("watching_rest", M["watching_rest"]), ("watchlist", M["watchlist"]), ("other_unbroken", M["other_unb"]))}
    return out


# ---------------------------------------------------------------------------------------------- study B: pivot fires
def fire_row(b, mk, j: int, pivot: float, hs=HOLD_H) -> dict | None:
    """One candidate on bar j with trigger price `pivot`: did session j+1 fire it, and how did it end. `b` needs o, h, c, v, n; `mk` is the index close on the symbol's bars (NaN allowed).
    Returns None when there is no next session or the pivot is not positive."""
    k = j + 1
    if k >= b.n or not (pivot > 0):
        return None
    fired = bool(b.h[k] > pivot)
    out = {"fired": fired, "gap": bool(fired and b.o[k] > pivot)}
    if not fired:
        return out
    fill = max(float(b.o[k]), pivot)
    prior = float(b.c[j])
    cl = float(b.c[k])
    entry = AR._tick_up(pivot * (1.0 + ENTRY_BUFFER))
    out.update(fill=fill, close0=cl, close_pct_vs_pivot=100.0 * (cl / pivot - 1.0), held0=bool(cl > pivot), above_entry0=bool(cl >= entry),
               failed_between=bool(cl <= pivot and cl >= prior), failed_below_prior=bool(cl <= pivot and cl < prior))
    base_ok = k - 1 >= 0 and np.isfinite(mk[k - 1]) and mk[k - 1] > 0

    def mret(h):
        t = k + h
        if t < b.n and base_ok and np.isfinite(mk[t]):
            return 100.0 * (float(b.c[t]) / fill - 1.0) - 100.0 * (float(mk[t]) / float(mk[k - 1]) - 1.0)
        return float("nan")

    out["ret0"] = mret(0)
    # Confirmation entry: the fire session has closed, the order is placed for the next session's open. Index leg from the fire session's close (the close before the entry session).
    for h in hs:
        t = k + 1 + h
        ok = k + 1 < b.n and t < b.n and np.isfinite(mk[k]) and mk[k] > 0 and np.isfinite(mk[t]) and b.o[k + 1] > 0
        out[f"conf_ret{h}"] = (100.0 * (float(b.c[t]) / float(b.o[k + 1]) - 1.0) - 100.0 * (float(mk[t]) / float(mk[k]) - 1.0)) if ok else float("nan")
    out["conf_open_vs_pivot_pct"] = 100.0 * (float(b.o[k + 1]) / pivot - 1.0) if k + 1 < b.n else float("nan")
    for h in hs:
        t = k + h
        out[f"held{h}"] = float(b.c[t] > pivot) if t < b.n else float("nan")
        out[f"ret{h}"] = mret(h)
    lo = max(0, j - 49)
    mean50 = float(np.mean(b.v[lo:j + 1])) if j >= 49 else float("nan")
    out["vol_day_ratio"] = float(b.v[k]) / mean50 if mean50 and mean50 > 0 else float("nan")
    return out


def collect_fires(ctx, A: dict, prog=None) -> dict:
    """Walk the un-broken Stage 2 candidate rows of A, select the live trigger for each, and record the fire outcome. Rows with no trigger price are counted and left out."""
    import surge_exhaustion as EX
    import surge_range as RG
    import surge_trigger_types as TT
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    pos = {d: i for i, d in enumerate(cal)}
    rows = np.where((A["stage"] == 2) & (A["status"] == 0) & (A["failed"] == 0))[0]
    cols = ["sym", "date", "month", "atr", "ttype", "band", "rng", "pivot_dist_pct", "pivot_dist_atr", "exh_pass", "sector", "pre_vol_ratio", "fired", "gap", "held0", "above_entry0", "failed_between",
            "failed_below_prior", "close_pct_vs_pivot", "vol_day_ratio", "ret0", "held5", "held20", "ret5", "ret20", "conf_ret5", "conf_ret20", "conf_open_vs_pivot_pct", "industry"]
    acc = {c: [] for c in cols}
    nan = float("nan")
    skipped = {"no_trigger_price": 0, "no_bar": 0}
    for n_done, r in enumerate(rows):
        s, d = A["sym"][r], A["date"][r]
        b = ctx.bars(s)
        i = pos.get(d)
        j = ctx.bi(s, i) if (b is not None and i is not None) else None
        if j is None or b.date[j] != d:
            skipped["no_bar"] += 1
            continue
        rng = RG.assess(b, j)["range_position_52w"]
        tt = TT.select_trigger_type(b, j, rng)
        pv = tt.get("trigger_price")
        if pv is None:
            skipped["no_trigger_price"] += 1
            continue
        fr = fire_row(b, _market(ctx.data, b), j, float(pv))
        if fr is None:
            skipped["no_bar"] += 1
            continue
        c = float(b.c[j])
        atr = float(b.atr14[j]) if np.isfinite(b.atr14[j]) and b.atr14[j] > 0 else nan
        exh = EX.assess(b, j, "near").get("exhaustion_pass")
        row = {"sym": s, "date": d, "month": A["month"][r], "atr": A["atr"][r], "ttype": tt["trigger_type"], "band": tt["range_band"] or "", "rng": nan if rng is None else float(rng),
               "pivot_dist_pct": 100.0 * (float(pv) / c - 1.0), "pivot_dist_atr": (float(pv) - c) / atr if atr == atr else nan, "exh_pass": 1.0 if exh is not False else 0.0,
               "sector": P.sector_of.get(s) or "", "industry": str(ctx.data.industry.get(s) or "") if getattr(ctx, "data", None) is not None else "", "pre_vol_ratio": A["vol_ratio"][r], "fired": 1.0 if fr["fired"] else 0.0, "gap": 1.0 if fr["gap"] else 0.0}
        for k2 in ("held0", "above_entry0", "failed_between", "failed_below_prior"):
            row[k2] = float(fr[k2]) if fr["fired"] else nan
        row["close_pct_vs_pivot"] = fr.get("close_pct_vs_pivot", nan)
        row["vol_day_ratio"] = fr.get("vol_day_ratio", nan)
        for k2 in ("ret0", "held5", "held20", "ret5", "ret20", "conf_ret5", "conf_ret20", "conf_open_vs_pivot_pct"):
            row[k2] = fr.get(k2, nan) if fr["fired"] else nan
        for c2 in cols:
            acc[c2].append(row[c2])
        if prog and (n_done + 1) % 2000 == 0:
            prog(f"fires {n_done + 1}/{len(rows)} candidate rows")
    F = {c: (np.array(v, dtype="datetime64[D]") if c == "date" else np.array(v, dtype=object) if c in ("sym", "ttype", "band", "sector", "industry") else np.array(v, dtype=float)) for c, v in acc.items()}
    F["_skipped"] = skipped
    F["_candidate_rows"] = int(len(rows))
    return F


def _rate(F, num, den) -> dict:
    den = np.asarray(den, bool)
    num = np.asarray(num, float)
    ok = den & np.isfinite(num)
    return wilson(int((num[ok] == 1.0).sum()), int(ok.sum()))


def _mean(F, key, m) -> dict:
    x = np.asarray(F[key], float)[np.asarray(m, bool)]
    x = x[np.isfinite(x)]
    return {"n": int(len(x)), "mean": _f(x.mean()) if len(x) else None, "median": _f(np.median(x)) if len(x) else None}


def _r_mean(F, key, m) -> dict:
    x = to_r(np.asarray(F[key], float)[np.asarray(m, bool)], F["atr"][np.asarray(m, bool)])
    x = x[np.isfinite(x)]
    return {"n": int(len(x)), "mean_R": _f(x.mean()) if len(x) else None}


def vol_threshold_scan(F, fired, grid, key, label) -> dict:
    """For each threshold on `key`: hold rate above vs below (month-block interval), on all fires and on the train and test halves. Reports the best train threshold and whether test confirms
    (difference above zero with an interval above zero). Never a recommendation: 7 thresholds is a selection."""
    rows = []
    y = F["held0"]
    for t in grid:
        hi = fired & (F[key] >= t)
        lo = fired & (F[key] < t)
        rows.append({"threshold": t, "hold_above": _rate(F, y, hi), "hold_below": _rate(F, y, lo), "diff": prop_diff_halves(y, hi, lo, F["month"], F["date"])})
    best = None
    for r in rows:
        tr = (r["diff"].get("train") or {})
        if tr and not tr.get("small") and tr.get("delta") is not None and (best is None or tr["delta"] > best["diff"]["train"]["delta"]):
            best = r
    verdict = {"best_train_threshold": None, "reading": f"{label}: no threshold has 30+ fires on both sides in the train half"}
    if best:
        te = (best["diff"].get("test") or {})
        ci = te.get("ci95")
        conf = bool(te.get("delta") is not None and te["delta"] > 0 and ci and ci[0] > 0)
        verdict = {"best_train_threshold": best["threshold"], "train_delta": best["diff"]["train"]["delta"], "test_delta": te.get("delta"), "test_ci95": ci, "test_confirms": conf,
                   "reading": f"{label}: best on train is {best['threshold']} (hold-rate difference {best['diff']['train']['delta']:+.3f}); the test half "
                              + ("confirms it (interval above zero)" if conf else "does NOT confirm it")}
    return {"rows": rows, "verdict": verdict}


def study_fires(F: dict) -> dict:
    fired_all = F["fired"] == 1.0
    exh_ok = F["exh_pass"] == 1.0
    pivot_type = F["ttype"] != "reclaim_200ma"
    head = fired_all & exh_ok & pivot_type                      # headline: pivot-type triggers that passed the exhaustion gate
    cand = np.ones(len(F["atr"]), bool)
    out = {"counts": {"candidate_rows_with_trigger": int(len(F["atr"])), "candidate_rows_all": F["_candidate_rows"], "skipped": F["_skipped"], "fires_all": int(fired_all.sum()),
                      "fires_headline": int(head.sum()), "fires_exhaustion_failed": int((fired_all & ~exh_ok).sum()), "fires_reclaim_200ma": int((fired_all & ~pivot_type).sum()),
                      "fire_rate_headline_population": _rate(F, F["fired"], exh_ok & pivot_type & cand),
                      "by_trigger_type": {t: int((fired_all & (F["ttype"] == t)).sum()) for t in sorted(set(F["ttype"].tolist()))},
                      "signal_days": int(len(set(F["date"].tolist()))), "symbols": int(len(set(F["sym"].tolist())))}}

    def block(m, name):
        fl = m
        return {"name": name, "n_fires": int(fl.sum()), "held_close_day0": _rate(F, F["held0"], fl), "held_plus5": _rate(F, F["held5"], fl), "held_plus20": _rate(F, F["held20"], fl),
                "above_entry_close_day0": _rate(F, F["above_entry0"], fl),
                "failed_close_day0": {"n": int((fl & (F["held0"] == 0.0)).sum()), "between_prior_close_and_trigger": _rate(F, F["failed_between"], fl & (F["held0"] == 0.0)),
                                      "below_prior_close": _rate(F, F["failed_below_prior"], fl & (F["held0"] == 0.0))},
                "recovers_above_trigger_by_plus5_given_failed": _rate(F, F["held5"], fl & (F["held0"] == 0.0)), "recovers_above_trigger_by_plus20_given_failed": _rate(F, F["held20"], fl & (F["held0"] == 0.0)),
                "still_above_plus5_given_held": _rate(F, F["held5"], fl & (F["held0"] == 1.0)), "still_above_plus20_given_held": _rate(F, F["held20"], fl & (F["held0"] == 1.0)),
                "return_pp": {"day0": _mean(F, "ret0", fl), "plus5": _mean(F, "ret5", fl), "plus20": _mean(F, "ret20", fl)},
                "return_R": {"day0": _r_mean(F, "ret0", fl), "plus5": _r_mean(F, "ret5", fl), "plus20": _r_mean(F, "ret20", fl)},
                "return_pp_held_day0": {"plus20": _mean(F, "ret20", fl & (F["held0"] == 1.0))}, "return_pp_failed_day0": {"plus20": _mean(F, "ret20", fl & (F["held0"] == 0.0))}}

    out["headline"] = block(head, "pivot-type fires, exhaustion passed")
    out["all_fires"] = block(fired_all, "every fire (any trigger type, exhaustion ignored)")
    out["exhaustion_failed"] = block(fired_all & ~exh_ok, "fires the live gate would have removed")
    out["by_trigger_type"] = {t: block(head & (F["ttype"] == t), t) for t in sorted(set(F["ttype"][head].tolist()))}
    out["by_band"] = {bd: block(head & (F["band"] == bd), bd) for bd in sorted(set(F["band"][head].tolist()))}
    # Q3 gap vs intraday
    gap, intr = head & (F["gap"] == 1.0), head & (F["gap"] == 0.0)
    out["gap_vs_intraday"] = {"gap": block(gap, "gap-up fires (open above the trigger)"), "intraday": block(intr, "intraday fires (open at or below the trigger)"),
                              "hold_day0_diff_gap_minus_intraday": prop_diff_halves(F["held0"], gap, intr, F["month"], F["date"]), "hold_plus20_diff": prop_diff_halves(F["held20"], gap, intr, F["month"], F["date"])}
    # Q4 volume
    out["volume"] = {"fire_day_ratio": vol_threshold_scan(F, head, VOL_GRID, "vol_day_ratio", "fire-day volume / 50-day mean (known only at the close)"),
                     "pre_fire_dryup": vol_threshold_scan(F, head, PRE_VOL_GRID, "pre_vol_ratio", "pre-fire 10/50-day volume ratio (known before the fire; a LOW ratio is the dry-up, so 'above' is the less dry side)"),
                     "buckets": {}}
    edges = [(0, 0.8), (0.8, 1.2), (1.2, 1.5), (1.5, 2.0), (2.0, 99)]
    for lo, hi in edges:
        m = head & np.isfinite(F["vol_day_ratio"]) & (F["vol_day_ratio"] >= lo) & (F["vol_day_ratio"] < hi)
        out["volume"]["buckets"][f"{lo}-{hi}"] = {"held_close_day0": _rate(F, F["held0"], m), "held_plus20": _rate(F, F["held20"], m), "ret20_pp": _mean(F, "ret20", m)}
    out["confirmation"] = study_confirmation(F, head)
    out["three_way"] = three_way(F, head)
    # Q5 sector
    base_rate = _rate(F, F["held0"], head)
    out["sector"] = {"base_rate": base_rate, "by_sector": []}
    names = [s for s in sorted(set(F["sector"][head].tolist())) if s]
    for s in names:
        m = head & (F["sector"] == s)
        if m.sum() >= 10:
            others = head & (F["sector"] != s)
            out["sector"]["by_sector"].append({"sector": s, "held_close_day0": _rate(F, F["held0"], m), "held_plus20": _rate(F, F["held20"], m), "diff_vs_rest": prop_diff(F["held0"], m, others, F["month"], reps=500)})
    out["sector"]["by_sector"].sort(key=lambda r: -(r["held_close_day0"]["n"] or 0))
    ind = F["industry"] if "industry" in F else F["sector"]
    bank = np.array([("bank" in str(s).lower()) for s in ind])
    out["sector"]["by_industry_in_financials"] = []
    for s_ in sorted({str(x) for x in ind[head & (F["sector"] == "Financials")].tolist() if x}):
        mm = head & (ind == s_)
        if mm.sum() >= 10:
            out["sector"]["by_industry_in_financials"].append({"industry": s_, "n_fires": int(mm.sum()), "held_close_day0": _rate(F, F["held0"], mm), "held_plus20": _rate(F, F["held20"], mm)})
    out["sector"]["banks_vs_rest"] = {"bank_sector_labels": sorted({str(s) for s in ind[head & bank].tolist()}), "banks": block(head & bank, "banks (sector label contains 'bank')"),
                                      "rest": block(head & ~bank, "everything else"), "diff_hold_day0": prop_diff_halves(F["held0"], head & bank, head & ~bank, F["month"], F["date"]),
                                      "diff_hold_plus20": prop_diff_halves(F["held20"], head & bank, head & ~bank, F["month"], F["date"])}
    # Q6 ATR
    atr_h = F["atr"]
    edges5 = np.nanpercentile(atr_h[head], [20, 40, 60, 80]) if head.sum() >= 25 else []
    q = np.digitize(atr_h, edges5) if len(edges5) else np.zeros(len(atr_h), int)
    out["atr"] = {"quintile_edges_atr_pct": [_f(x) for x in edges5], "by_quintile": {}}
    for k in range(5 if len(edges5) else 1):
        m = head & (q == k)
        out["atr"]["by_quintile"][str(k + 1)] = {"atr_pct_range": [_f(np.nanmin(atr_h[m])) if m.any() else None, _f(np.nanmax(atr_h[m])) if m.any() else None], "n": int(m.sum()),
                                                 "held_close_day0": _rate(F, F["held0"], m), "held_plus20": _rate(F, F["held20"], m), "ret20_R": _r_mean(F, "ret20", m)}
    if len(edges5):
        out["atr"]["low_vs_high_tercile"] = None
        t = np.nanpercentile(atr_h[head], [33.3, 66.7])
        lowm, highm = head & (atr_h <= t[0]), head & (atr_h >= t[1])
        out["atr"]["low_vs_high_tercile"] = {"edges": [_f(x) for x in t], "low": block(lowm, "lowest ATR tercile"), "high": block(highm, "highest ATR tercile"),
                                             "hold_day0_diff_low_minus_high": prop_diff_halves(F["held0"], lowm, highm, F["month"], F["date"])}
    # distance of the trigger from the report close, in ATR (does a far pivot behave differently)
    pd_ = F["pivot_dist_atr"]
    if np.isfinite(pd_[head]).sum() >= 25:
        e = np.nanpercentile(pd_[head], [33.3, 66.7])
        near, far = head & (pd_ <= e[0]), head & (pd_ >= e[1])
        out["pivot_distance_atr"] = {"edges": [_f(x) for x in e], "near": block(near, "pivot close to the report close"), "far": block(far, "pivot far from the report close"),
                                     "hold_day0_diff_near_minus_far": prop_diff_halves(F["held0"], near, far, F["month"], F["date"])}
    return out


def three_way(F, m) -> dict:
    """The owner's 11 Dec split of fire-session closes: fully reversed (close at or below the trigger), partially reversed (above the trigger but below the +0.25% entry), held (at or above entry)."""
    fl = np.asarray(m, bool)
    n = int(fl.sum())
    held = fl & (F["above_entry0"] == 1.0)
    full = fl & (F["held0"] == 0.0)
    part = fl & (F["held0"] == 1.0) & (F["above_entry0"] == 0.0)
    out = {"n": n, "fully_reversed": wilson(int(full.sum()), n), "partially_reversed": wilson(int(part.sum()), n), "held": wilson(int(held.sum()), n)}
    fr, hd = (out["fully_reversed"]["p"] or 0.0), (out["held"]["p"] or 0.0)
    out["rule_1_confirmation_filter_needed"] = bool(fr > 0.30 and hd < 0.40)
    out["rule_2_fifty_percent_was_misleading"] = bool(fr < 0.10 and hd > 0.60)
    out["note"] = f"fully reversed {100 * fr:.1f}%, held {100 * hd:.1f}%: rule 1 (fully reversed > 30% AND held < 40%) " + ("MET" if out["rule_1_confirmation_filter_needed"] else "NOT met") + \
                  "; rule 2 (fully reversed < 10% AND held > 60%) " + ("MET" if out["rule_2_fifty_percent_was_misleading"] else "NOT met")
    return out


def study_confirmation(F, head) -> dict:
    """What waiting for the fire session's close would have done. Entry = the NEXT session's open (the order is placed after the close), return to the close h sessions after that, market-adjusted
    from the fire session's close. Each confirmation rule is compared, on the same return definition, with the fires that did NOT pass it (the value of the information), and its absolute mean is
    set beside the immediate-entry mean (fill at the trigger during the fire session). No stops, no costs; the fire session's own move is forgone by design."""
    rules = {"close_above_trigger": head & (F["held0"] == 1.0), "close_above_entry_0.25pct": head & (F["above_entry0"] == 1.0),
             "close_above_entry_and_day_volume_1.5x": head & (F["above_entry0"] == 1.0) & (F["vol_day_ratio"] >= 1.5)}
    out = {"immediate_entry": {"n_fires": int(head.sum()), "ret20_pp": _mean(F, "ret20", head), "ret20_R": _r_mean(F, "ret20", head), "ret5_pp": _mean(F, "ret5", head)},
           "all_fires_next_open_entry": {"ret20_pp": _mean(F, "conf_ret20", head), "ret20_R": _r_mean(F, "conf_ret20", head), "ret5_pp": _mean(F, "conf_ret5", head)}, "rules": {}}
    for name, m in rules.items():
        rest = head & ~m
        r = {"n_pass": int(m.sum()), "share_of_fires": _f(m.sum() / max(int(head.sum()), 1), 3), "ret20_pp": _mean(F, "conf_ret20", m), "ret20_R": _r_mean(F, "conf_ret20", m), "ret5_pp": _mean(F, "conf_ret5", m),
             "open_gap_vs_trigger_pct": _mean(F, "conf_open_vs_pivot_pct", m), "still_above_trigger_plus20": _rate(F, F["held20"], m)}
        r["vs_not_passed_pp"] = AS.halves(F["conf_ret20"], m, rest, F["atr"], F["month"], F["date"])
        r["vs_not_passed_R"] = AS.halves(to_r(F["conf_ret20"], F["atr"]), m, rest, F["atr"], F["month"], F["date"])
        r["vs_immediate_entry_all_pp"] = {"immediate_mean": out["immediate_entry"]["ret20_pp"]["mean"], "confirmed_mean": r["ret20_pp"]["mean"]}
        out["rules"][name] = r
    return out


# ---------------------------------------------------------------------------------------------- orchestration
def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    t0 = time.time()
    A = AS.collect(ctx, step=step, prog=prog)
    out["step"] = step
    out["rows"] = int(len(A["atr"]))
    s2 = A["stage"] == 2
    out["populations"] = {"universe_rows": int(len(A["atr"])), "stage2_rows": int(s2.sum()), "candidates_unbroken": int((s2 & (A["status"] == 0)).sum()), "symbols": int(len(set(A["sym"]))),
                          "signal_days": int(len(set(A["date"]))), "first_day": str(A["date"].min()) if len(A["date"]) else None, "last_day": str(A["date"].max()) if len(A["date"]) else None}
    if prog:
        prog("study A: approaching")
    out["approaching"] = study_approaching(A)
    if prog:
        prog("study B: collecting fires")
    F = collect_fires(ctx, A, prog=prog)
    if prog:
        prog("study B: statistics")
    out["fires"] = study_fires(F)
    out["compute_sec"] = round(time.time() - t0)
    return out


# ---------------------------------------------------------------------------------------------- render
def _p(w) -> str:
    return "n/a" if not w or w.get("p") is None else f"{100 * w['p']:.1f}% ({w['k']}/{w['n']}) [{100 * w['lo']:.1f},{100 * w['hi']:.1f}]"


def _dp(s) -> str:
    if not s:
        return "n/a"
    ci = s.get("ci95")
    return f"{100 * s['delta']:+.1f}pp" + (f" [{100 * ci[0]:+.1f},{100 * ci[1]:+.1f}]" if ci else " [no interval]") + f" n {s['n_a']}/{s['n_b']}" + ("*" if s.get("small") else "")


def _dph(h) -> str:
    return f"all {_dp(h.get('all'))} | train {_dp(h.get('train'))} | test {_dp(h.get('test'))}" if h and h.get("all") else "n/a"


def _blk(b) -> list[str]:
    fb = b["failed_close_day0"]
    return [f"  {b['name']}: {b['n_fires']} fires",
            f"    held above the trigger at the close: {_p(b['held_close_day0'])} | above the +0.25% entry at the close: {_p(b['above_entry_close_day0'])}",
            f"    still above at +5 sessions: {_p(b['held_plus5'])} | at +20: {_p(b['held_plus20'])}",
            f"    failed at the close ({fb['n']}): closed between the report-day close and the trigger {_p(fb['between_prior_close_and_trigger'])}; below the report-day close {_p(fb['below_prior_close'])}",
            f"    given failed: back above the trigger at +5 {_p(b['recovers_above_trigger_by_plus5_given_failed'])}, at +20 {_p(b['recovers_above_trigger_by_plus20_given_failed'])}; "
            f"given held: still above at +5 {_p(b['still_above_plus5_given_held'])}, at +20 {_p(b['still_above_plus20_given_held'])}",
            f"    market-adjusted return from max(open,trigger): day0 {b['return_pp']['day0']} | +5 {b['return_pp']['plus5']} | +20 {b['return_pp']['plus20']} (pp); R-equivalent {b['return_R']['plus20']} at +20 | "
            f"+20 pp if held {b['return_pp_held_day0']['plus20']['mean']} vs failed {b['return_pp_failed_day0']['plus20']['mean']}"]


def _cl(h) -> str:
    if not h or not h.get("all"):
        return "n/a"
    a = h["all"]
    return f"n {a['n_a']}/{a['n_b']}{'*' if a.get('small') else ''} all {AS._d(a)} train {AS._d(h.get('train'))} test {AS._d(h.get('test'))}"


def render(d: dict) -> str:
    L = [f"state {d.get('state')} · step {d.get('step')} · {d.get('rows')} rows · {d.get('populations')} · compute {d.get('compute_sec')}s",
         "CAVEATS: survivorship (today's constituents); overlapping windows (month-block intervals); ~2.3 years of signal days; one regime period; no costs, no stops, no slippage; daily bars only (intraday path unknown);"
         " conviction tier not applied; thresholds scanned on the same data (a selection). * = a group under 30 rows. No threshold, state or trigger is changed by this study."]
    a = d.get("approaching") or {}
    L += ["", "=== STUDY A: APPROACHING (6-7 of 8 criteria, within %.0f%% of the pivot) vs WATCHING ===" % APPROACH_PROX_PCT, f"counts: {a.get('counts')}",
          f"criterion failing among APPROACHING rows (a row can fail one or two): {a.get('criterion_missing_among_approaching')}"]
    for name in ("vs_watching_rest", "vs_other_unbroken", "vs_watchlist", "approaching_7_vs_6"):
        v = a.get(name) or {}
        L.append(f"-- {name} (matched on ATR%, month-block 95%, pp = percentage points market-adjusted; R = pp / (1.5 x ATR%))")
        for h in d_hz():
            L.append(f"   forward {h:>2}s  pp: {_cl(v.get(f'forward_h{h}_pp'))}")
            L.append(f"   forward {h:>2}s   R: {_cl(v.get(f'forward_h{h}_R'))}")
        L.append(f"   order   20s  pp: {_cl(v.get('order_h20_pp'))}")
        L.append(f"   order   20s   R: {_cl(v.get('order_h20_R'))} | fill rates {v.get('fill')}")
    ob = a.get("owner_bar") or {}
    L.append(f"OWNER'S BAR — {ob.get('rule')}")
    for k in ("forward_h20_vs_watching_rest", "order_h20_vs_watching_rest", "forward_h20_vs_other_unbroken"):
        x = ob.get(k) or {}
        L.append(f"   {k}: {'MEETS' if x.get('meets') else 'does NOT meet'} — {x.get('reason')} (interval excludes zero: {x.get('ci_excludes_zero')}{', small sample' if x.get('small') else ''})")
    L.append(f"absolute 20-session means: {(a.get('absolute') or {})}")
    f = d.get("fires") or {}
    L += ["", "=== STUDY B: PIVOT FIRES ===", f"counts: {f.get('counts')}"]
    tw = f.get("three_way") or {}
    if tw:
        L += ["-- OWNER'S THREE-WAY SPLIT of the fire-session close (headline population)", f"   fully reversed (close at or below the trigger): {_p(tw['fully_reversed'])}",
              f"   partially reversed (above the trigger, below the +0.25% entry): {_p(tw['partially_reversed'])}", f"   held (at or above the +0.25% entry): {_p(tw['held'])}", f"   {tw['note']}"]
    L += _blk(f["headline"]) if f.get("headline") else []
    L += _blk(f["all_fires"]) if f.get("all_fires") else []
    L += _blk(f["exhaustion_failed"]) if f.get("exhaustion_failed") else []
    L.append("-- by trigger type (headline population)")
    for t, b in (f.get("by_trigger_type") or {}).items():
        L += _blk(b)
    L.append("-- by range band (headline population)")
    for t, b in (f.get("by_band") or {}).items():
        L += _blk(b)
    g = f.get("gap_vs_intraday") or {}
    L += ["-- Q3 gap-up vs intraday fires"] + _blk(g["gap"]) + _blk(g["intraday"]) if g else []
    if g:
        L += [f"   hold at close, gap minus intraday: {_dph(g['hold_day0_diff_gap_minus_intraday'])}", f"   hold at +20, gap minus intraday: {_dph(g['hold_plus20_diff'])}"]
    v = f.get("volume") or {}
    L.append("-- Q4 volume")
    for key in ("fire_day_ratio", "pre_fire_dryup"):
        sc = v.get(key) or {}
        for r in sc.get("rows", []):
            L.append(f"   {key} >= {r['threshold']}: hold above {_p(r['hold_above'])} vs below {_p(r['hold_below'])} | {_dph(r['diff'])}")
        L.append(f"   VERDICT {(sc.get('verdict') or {}).get('reading')}")
    for k, b in (v.get("buckets") or {}).items():
        L.append(f"   fire-day volume x{k}: held at close {_p(b['held_close_day0'])}, above at +20 {_p(b['held_plus20'])}, +20 pp {b['ret20_pp']}")
    s = f.get("sector") or {}
    L += ["-- Q5 sector", f"   base rate {_p(s.get('base_rate'))}"]
    for r in s.get("by_sector", []):
        L.append(f"   {r['sector'][:28]:28} held at close {_p(r['held_close_day0'])} | +20 {_p(r['held_plus20'])} | vs rest {_dp(r['diff_vs_rest'])}")
    br = s.get("banks_vs_rest")
    if br:
        L += [f"   bank labels matched: {br['bank_sector_labels']}"] + _blk(br["banks"]) + _blk(br["rest"]) + [f"   banks minus rest, hold at close: {_dph(br['diff_hold_day0'])}",
                                                                                                           f"   banks minus rest, hold at +20: {_dph(br['diff_hold_plus20'])}"]
    for r in s.get("by_industry_in_financials", []):
        L.append(f"   Financials / {r['industry'][:30]:30} n {r['n_fires']}: held at close {_p(r['held_close_day0'])} | +20 {_p(r['held_plus20'])}")
    cf = f.get("confirmation") or {}
    if cf:
        L += ["-- CONFIRMATION (wait for the fire session's close, enter the next open; return to +20 after that, market-adjusted from the fire close)",
              f"   immediate entry (fill at the trigger during the fire session): n {cf['immediate_entry']['n_fires']} +20 {cf['immediate_entry']['ret20_pp']} R {cf['immediate_entry']['ret20_R']}",
              f"   every fire entered at the next open regardless: +20 {cf['all_fires_next_open_entry']['ret20_pp']} R {cf['all_fires_next_open_entry']['ret20_R']}"]
        for name, r in cf.get("rules", {}).items():
            L += [f"   rule {name}: passes {r['n_pass']} ({100 * (r['share_of_fires'] or 0):.0f}% of fires) | +20 {r['ret20_pp']} R {r['ret20_R']} | +5 {r['ret5_pp']} | next-open gap vs trigger {r['open_gap_vs_trigger_pct']}",
                  f"      passed minus not-passed, +20 pp: {_cl(r['vs_not_passed_pp'])}", f"      passed minus not-passed, +20 R : {_cl(r['vs_not_passed_R'])}"]
    at = f.get("atr") or {}
    L += ["-- Q6 ATR", f"   quintile edges (ATR%): {at.get('quintile_edges_atr_pct')}"]
    for k, r in (at.get("by_quintile") or {}).items():
        L.append(f"   Q{k} ATR% {r['atr_pct_range']} n {r['n']}: held at close {_p(r['held_close_day0'])} | +20 {_p(r['held_plus20'])} | +20 R {r['ret20_R']}")
    lh = at.get("low_vs_high_tercile")
    if lh:
        L.append(f"   low minus high ATR tercile, hold at close: {_dph(lh['hold_day0_diff_low_minus_high'])}")
    pdn = f.get("pivot_distance_atr")
    if pdn:
        L.append(f"-- pivot distance (ATR) edges {pdn['edges']}: near minus far, hold at close: {_dph(pdn['hold_day0_diff_near_minus_far'])}")
    return "\n".join(L)


def d_hz():
    return HZ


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
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only. No threshold, state or trigger is changed by this study."}
    try:
        import e2_backtest as BT
        data = BT.load_from_db(conn)
        ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge follow-up study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge follow-up study")
    try:
        if out["state"] == "done":
            log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

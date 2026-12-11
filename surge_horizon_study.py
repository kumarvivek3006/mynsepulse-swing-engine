"""
surge_horizon_study.py — the three-desks study (owner's orders of 11 Dec 2026, 11:37 IST and the 13:50 IST hybrid: the Research Engine gates in front of the desks). MEASUREMENT ONLY: nothing live is read or changed.
Every desk is reported WITH the Research Engine (the gated line, against gated controls) and WITHOUT it (the 11:37 build, against all controls), so the effect of the gates is visible.

For every (symbol, signal day) the router (surge_horizons.route) decides whether D (Event Desk), A or B (Trend Desk) or C (Core Desk) fired and which steps of that desk's sequence pass. A READY row is traded on the daily
bars by its desk's rules, each on its own holding window: Event 20 sessions (buy-stop over the gap day's high with no chasing, stop = gap-day low - 0.5 ATR, 50% out at T1 and 50% trailed on the 10EMA), Trend 120 (A at the
next open, B on the break of the reversal candle's high; stops below the base low / the 50EMA by 0.5 ATR; trail on the 50EMA, no target), Core 500 (multi-year base - 0.5 ATR, trail on the 150-session average, no
target). Reported per desk: E[R], WIN RATE, mean return, exits, against a control (every third signal day, same stage, weekly-trend and liquidity filters, next open, same stop / exit construction), with both halves and
the owner's rule (E[R] minus the control above +0.20R, both halves positive). Event also reports the next-open entry (the 11:15 version) and D without the pivot-break requirement. E[R] is on MATURE trades only (the
whole window of data after entry). A signal = the first row of a streak (10-session cooldown). Also: a Risk/Reward ranking check and exhaustion-v2 flags as a split. The Core Desk is NOT RUN when the fundamentals /
promoter history is missing (a flagged data gap) or fewer than 30 gate-passing trades are mature.
"""
from __future__ import annotations

import json
import re
import logging
import os
import time
from datetime import datetime, timezone

import numpy as np

import surge_horizons as HZ
import surge_status_study as SS

log = logging.getLogger("surge.horizonstudy")
KEY = "surge_horizon_study"
LOG_PREFIX = "SURGE|HORIZON|"
STEP = int(os.environ.get("SURGE_HZSTUDY_STEP", "1"))
CTRL_STEP = int(os.environ.get("SURGE_HZSTUDY_CTRL_STEP", "3"))
COOLDOWN = int(os.environ.get("SURGE_HZSTUDY_COOLDOWN", "10"))
START_BAR = SS.START_BAR
EDGE_R = SS.EDGE_R
HORIZONS = ("near", "medium", "long")
DESKS = ("event", "trend", "core", "none")
CORE_MIN_TRADES = int(os.environ.get("SURGE_HZSTUDY_CORE_MIN", "30"))                  # fewer mature, filter-passing Core trades than this: no E[R] is printed
nan = float("nan")
NUM = ("ret1", "ret2", "ret3", "t1_pct", "R1", "R2", "R3", "Rb1", "Rb2", "risk_pct", "riskb_pct", "rr_t1", "hold1", "hold2", "hold3", "open1", "open2", "open3", "t1hit", "stop1", "size", "runway", "fprem", "rs",
       "hidden", "stealth", "mature", "first", "exh", "capped", "rr_plan", "gate")


def _stage_ok(arch: str, stg, early: bool) -> bool:
    if stg is None:
        return False
    if arch in ("A", "B", "E"):
        return stg == 2
    if arch == "D":
        return stg in (1, 2)
    return stg == 1 or (stg == 2 and early)


def _trade(b, j: int, pl: dict, mode: str, trigger=None, expiry=None, cancel_below=None, no_chase=None):
    """(entry session, fill, result dict) or (None, None, why). Two entries: `buy_stop` (the Event gap-day-high stop and the Trend reversal-candle-high stop, with expiry, cancelled if the stop level trades first, and no
    chasing) or `next_open`. EVENT: 50% out at T1, the other 50% trailed on the 10EMA (the result's R2), stop or the 20-session window otherwise. TREND and CORE: no target; the stop, the trail (50EMA / 150-session
    average) and the holding window (120 / 500 sessions) only (R1)."""
    if mode == "buy_stop":
        k, fill = HZ.buy_stop_fill(b, j, trigger, int(expiry or HZ.EXPIRY), cancel_below, no_chase)
        if k is None:
            return None, None, "unfilled"
    else:
        if j + 1 >= b.n or not b.o[j + 1] > 0:
            return None, None, "no_bar"
        k, fill = j + 1, float(b.o[j + 1])
        if no_chase is not None and fill > no_chase:
            return None, None, "unfilled"
    desk = pl.get("desk")
    if pl.get("arch") == "A":                                                       # a breakout stop is at most A_MAX_STOP_PCT below what was actually paid, not below the signal-day close
        cap = HZ._tick(fill * (1.0 - HZ.A_MAX_STOP_PCT / 100.0))
        if pl["stop"] < cap:
            pl = dict(pl, stop=cap, stop_capped=True)
    t1 = None if desk in ("trend", "core") else pl["t1"]
    if not pl["stop"] < fill or (t1 is not None and not fill < t1):
        return None, None, "levels"
    r = HZ.simulate_trade(b, k, fill, pl["stop"], t1, pl["trail"], unconfirmed_close=False, max_hold=pl.get("max_hold"))
    if r is None:
        return None, None, "levels"
    r["runway"] = b.n - 1 - k
    r["fprem"] = 100.0 * (fill / float(b.o[j + 1]) - 1.0) if j + 1 < b.n else nan
    r["R3"], r["kind3"], r["hold3"], r["open3"] = nan, "", nan, nan
    r["rr_plan"] = nan if pl.get("rr_t1") is None else float(pl["rr_t1"])
    r["capped"] = bool(pl.get("stop_capped"))
    if t1 is None:
        r["rr_t1"] = nan
    return k, fill, r


def _row(s, i, cal, arch, pl, r, alt, extra) -> dict:
    mh = pl.get("max_hold") or HZ.RUNWAY[pl["horizon"]]
    d = {"sym": s, "date": cal[i], "month": int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]), "arch": arch, "desk": pl.get("desk") or "none", "horizon": pl["horizon"], "R1": r["R1"], "R2": r["R2"], "R3": r["R3"],
         "kind1": r["kind1"], "kind2": r["kind2"], "kind3": r["kind3"], "risk_pct": r["risk_pct"], "riskb_pct": nan if alt is None else alt["risk_pct"], "rr_t1": r["rr_t1"], "hold1": r["hold1"], "hold2": r["hold2"],
         "hold3": r["hold3"], "open1": r["open1"], "open2": r["open2"], "open3": r["open3"], "t1hit": r["t1hit"], "stop1": 1.0 if r["kind1"] == "stop" else 0.0, "ret1": r["R1"] * r["risk_pct"],
         "ret2": r["R2"] * r["risk_pct"], "ret3": r["R3"] * r["risk_pct"], "t1_pct": r["rr_t1"] * r["risk_pct"], "runway": r["runway"], "fprem": r["fprem"], "capped": 1.0 if (pl.get("stop_capped") or r.get("capped")) else 0.0,
         "Rb1": nan if alt is None else alt["R1"], "Rb2": nan if alt is None else alt["R2"], "rr_plan": r["rr_plan"], "t1_basis": pl["t1_basis"], "mature": 1.0 if r["runway"] + 1 >= mh else 0.0, "var": "primary"}
    d.update(extra)
    return d


def collect(ctx, step: int = STEP, start_bar: int = START_BAR, ctrl_step: int = CTRL_STEP, prog=None, symbols=None) -> dict:
    import e2_regime as RG
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    days = list(range(start_bar, len(cal) - 1, step))
    rk = P.sector_rank
    rk_arr, rk_col = rk.to_numpy(float), {c: k for k, c in enumerate(rk.columns)}
    n_sec = np.isfinite(rk_arr).sum(1)
    reg = {i: (RG.label(float(P.regime.iloc[i]["score"]))[0] if i < len(P.regime) and np.isfinite(float(P.regime.iloc[i]["score"])) else None) for i in days}
    syms = [s for s in (symbols or P.close.columns) if ctx.bars(s) is not None]
    sig: list[dict] = []
    con: list[dict] = []
    diag = {"rows_seen": 0, "routed": 0, "unfilled": 0, "levels_invalid": 0, "no_plan": 0, "delivery_known_symbols": 0, "by_arch_routed": {a: 0 for a in HZ.ARCHETYPES}, "also": {},
            "core": {"routed": 0, "gated": 0, "gated_would_have_passed": 0, "data_gap": 0, "hard_filter_failed": 0, "passed": 0, "blocked": 0, "gap_reasons": {}, "fail_reasons": {}}, "stop_capped_signals": 0,
            "blocked": {"event": {}, "trend": {}, "core": {}}, "gated": {"event": {}, "trend": {}, "core": {}}, "gated_rows": 0, "debt": {"known": 0, "unknown": 0, "over_limit": 0, "exempt_or_ok": 0}, "gate_missing": {}, "earnings_calendar_symbols": 0, "earnings_blocked_rows": 0, "turnover_blocked_rows": 0}
    ev_all = getattr(ctx.data, "events", None) or {}
    de_vals: list[float] = []
    for si, s in enumerate(syms):
        b = ctx.bars(s)
        mk = _market(ctx.data, b)
        rs = P.rs_pct[s].to_numpy(float) if s in P.rs_pct.columns else None
        sec = P.sector_of.get(s)
        dv = ctx.deliv(s)
        evs = ev_all.get(s)
        diag["delivery_known_symbols"] += 1 if dv is not None else 0
        diag["earnings_calendar_symbols"] += 1 if (evs is not None and len(evs)) else 0
        last: dict = {}
        for i in days:
            j = ctx.bi(s, i)
            if j is None or b.date[j] != cal[i] or np.isnan(b.atr14[j]) or j + 1 >= b.n or b.o[j + 1] <= 0:
                continue
            diag["rows_seen"] += 1
            stg = HZ.stage(b, j)
            rsv = float(rs[i]) if rs is not None and np.isfinite(rs[i]) else nan
            sr = float(rk_arr[i, rk_col[sec]]) if sec in rk_col and np.isfinite(rk_arr[i, rk_col[sec]]) else None
            rt = HZ.route(b, j, ctx=ctx, sym=s, i=i, rs_pct=rsv, sector_rank=sr, n_sectors=int(n_sec[i]), regime=reg.get(i), index_close=mk, stage_info=stg, events=evs)
            if rt is not None:
                diag["routed"] += 1
                arch = rt["archetype"]
                diag["by_arch_routed"][arch] += 1
                for a in rt["also"]:
                    diag["also"][f"{arch}+{a}"] = diag["also"].get(f"{arch}+{a}", 0) + 1
                desk = rt["desk"] or "none"
                exh = bool(rt["exhaustion"]["blocked"])
                pop = {"READY": "READY", "DATA_GAP": "GAP", "WATCHLIST": "FAIL", "BLOCKED": "BLK", "GATED": "GATED"}[rt["status"]]
                gt = rt["gates"]
                if gt is not None:
                    dd = gt["debt_equity"]
                    diag["debt"]["known" if np.isfinite(dd) else "unknown"] += 1
                    if np.isfinite(dd) and len(de_vals) < 20000:
                        de_vals.append(float(dd))
                    diag["debt"]["over_limit"] += 1 if (np.isfinite(dd) and dd > HZ.MAX_DEBT_EQUITY) else 0
                    for m_ in gt["missing"]:
                        diag["gate_missing"][m_] = diag["gate_missing"].get(m_, 0) + 1
                if pop == "GATED":
                    diag["gated_rows"] += 1
                    for rr_ in rt["status_reason"]:
                        k_ = re.sub(r"[0-9]+(\.[0-9]+)?", "N", rr_)
                        dgd = diag["gated"].get(rt["desk"] or "none", {})
                        dgd[k_] = dgd.get(k_, 0) + 1
                    pop = "UNGATED" if rt["ungated_status"] == "READY" else "GATEFAIL"      # UNGATED: the desk alone would have signalled; traded only for the no-gates line
                if pop == "BLK" and rt["d_nopivot"]:
                    pop = "NOPIV"                                                    # a gap day that only lacks the pivot break: traded for the sensitivity line, never a signal
                if rt["turnover_cr"] is not None and rt["turnover_cr"] * 1e7 <= HZ.MIN_TURNOVER:
                    diag["turnover_blocked_rows"] += 1
                if rt["earnings_within_3d"]:
                    diag["earnings_blocked_rows"] += 1
                if desk == "core":
                    dc = diag["core"]
                    dc["routed"] += 1
                    if pop in ("UNGATED", "GATEFAIL"):
                        dc["gated"] += 1
                        dc["gated_would_have_passed"] += 1 if pop == "UNGATED" else 0
                    else:
                        dc[{"READY": "passed", "GAP": "data_gap", "FAIL": "hard_filter_failed", "BLK": "blocked"}[pop]] += 1
                    for rr_ in (rt["core"]["data_gap"] if pop == "GAP" else (rt["core"]["fails"] if pop == "FAIL" else [])):
                        dc["gap_reasons" if pop == "GAP" else "fail_reasons"][rr_] = dc["gap_reasons" if pop == "GAP" else "fail_reasons"].get(rr_, 0) + 1
                if pop in ("BLK", "NOPIV", "FAIL", "GAP") and desk in diag["blocked"]:
                    for rr_ in (rt["status_reason"] or ["?"]):
                        diag["blocked"][desk][rr_] = diag["blocked"][desk].get(rr_, 0) + 1
                pl = rt["plan"]
                key = (arch, pop)
                first = key not in last or i - last[key] >= COOLDOWN
                last[key] = i
                if pl is None:
                    diag["no_plan"] += 1
                elif pop in ("GAP", "FAIL", "BLK", "GATEFAIL"):
                    pass                                                            # not evaluated / failed a gate / blocked: no trade is simulated
                else:
                    en = rt["entry"]
                    variants = [("primary", en["mode"], en["trigger"], en["expiry"], en["cancel_below"], en["no_chase_above"], pl)]
                    if arch == "D" and pop == "READY":                              # the 11:15 entry as a second line: the next open, still never chasing a further 5%
                        pl_o = HZ.plan(b, j, "D", float(b.c[j]), rt["info"])
                        if pl_o is not None:
                            variants.append(("open", "next_open", None, None, None, en["no_chase_above"], pl_o))
                    for var, mode, trig, expiry, canc, nochase, pl_v in variants:
                        k, fill, r = _trade(b, j, pl_v, mode, trig, expiry, canc, nochase)
                        if k is None:
                            diag["unfilled" if r == "unfilled" else "levels_invalid"] += 1
                            continue
                        if pl_v.get("stop_capped") and first and pop == "READY" and var == "primary":
                            diag["stop_capped_signals"] += 1
                        row = _row(s, i, cal, arch, pl_v, r, None, {"pop": pop, "first": 1.0 if first else 0.0, "size": rt["size"]["size_r"],
                                                                    "hidden": 1.0 if rt["hidden_strength"] else 0.0, "stealth": 1.0 if rt["stealth"]["stealth"] else 0.0, "rs": rsv, "exh": 1.0 if exh else 0.0,
                                                                    "dv_known": 1.0 if dv is not None else 0.0, "entry": mode, "gate": 1.0 if pop != "UNGATED" else 0.0})
                        row["var"] = var
                        sig.append(row)
            if (i - start_bar) % ctrl_step == 0 and stg[0] is not None and HZ.weekly_ok(b, j) and HZ.turnover(b, j) > HZ.MIN_TURNOVER:      # the control passes the same common filters (weekly trend, liquidity)
                c_ = float(b.c[j])
                cg = 1.0 if HZ.research_gates(b, j, ctx, s, i, "near")["passed"] else 0.0                                   # and carries whether it passes the Research Engine (the gated line compares against gated controls)
                for arch in ("A", "B", "C", "D"):
                    if not _stage_ok(arch, stg[0], stg[1]):
                        continue
                    pl = HZ.plan(b, j, arch, c_, None)
                    if pl is None:
                        continue
                    k, fill, r = _trade(b, j, pl, "next_open")
                    if k is None:
                        continue
                    con.append(_row(s, i, cal, arch, pl, r, None, {"pop": "CONTROL", "first": 1.0, "size": 1.0, "hidden": nan, "rs": rsv, "dv_known": nan, "stealth": nan, "exh": nan, "entry": "next_open", "gate": cg}))
        if prog and si % 50 == 0:
            prog(f"{si}/{len(syms)} symbols, {len(sig)} signal rows, {len(con)} control rows")
    if de_vals:
        diag["debt"]["quantiles_p10_p50_p90_p99"] = [round(float(x), 2) for x in np.percentile(de_vals, [10, 50, 90, 99])]
    return {"sig": _arr(sig), "con": _arr(con), "diag": diag, "n_syms": len(syms), "days": days, "cal": cal}


STRCOLS = ("sym", "arch", "desk", "horizon", "pop", "kind1", "kind2", "kind3", "t1_basis", "entry", "var")


def _arr(rows: list[dict]) -> dict:
    if not rows:
        return {**{k: np.array([], dtype=object) for k in STRCOLS}, **{k: np.array([]) for k in NUM + ("month", "dv_known")}, "date": np.array([], dtype="datetime64[D]")}
    out = {}
    for k in rows[0]:
        v = [r.get(k) for r in rows]
        out[k] = np.array(v, dtype="datetime64[D]") if k == "date" else (np.array(v, dtype=object) if k in STRCOLS else np.array(v, float))
    return out


# ---------------------------------------------------------------------------------------------- statistics
def _f(x, nd=3):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def diff_ci(ys, ms, yc, mc, reps: int = SS.BOOT_REPS, seed: int = 41) -> dict:
    """Mean(signal) - mean(control), the two samples resampled by month together (a month-block bootstrap, the same months drawn for both)."""
    ys, yc = np.asarray(ys, float), np.asarray(yc, float)
    oks, okc = np.isfinite(ys), np.isfinite(yc)
    out = {"diff": None, "ci95": None, "n_sig": int(oks.sum()), "n_con": int(okc.sum())}
    if oks.sum() < 5 or okc.sum() < 5:
        return out
    ms, mc = np.asarray(ms)[oks], np.asarray(mc)[okc]
    u = np.unique(np.concatenate([ms, mc]))
    si, ci = np.searchsorted(u, ms), np.searchsorted(u, mc)
    M = len(u)
    cs, ss = np.bincount(si, minlength=M).astype(float), np.bincount(si, weights=ys[oks], minlength=M)
    cc, sc = np.bincount(ci, minlength=M).astype(float), np.bincount(ci, weights=yc[okc], minlength=M)
    out["diff"] = _f(ys[oks].mean() - yc[okc].mean(), 4)
    if M >= 6:
        pick = np.random.default_rng(seed).integers(0, M, size=(reps, M))
        with np.errstate(divide="ignore", invalid="ignore"):
            boot = ss[pick].sum(1) / cs[pick].sum(1) - sc[pick].sum(1) / cc[pick].sum(1)
        boot = boot[np.isfinite(boot)]
        if len(boot) > 50:
            out["ci95"] = [_f(np.percentile(boot, 2.5), 4), _f(np.percentile(boot, 97.5), 4)]
    return out


def _med(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return _f(np.median(x), 2) if len(x) else None


def _pct(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return None if not len(x) else _f(100.0 * x.mean(), 1)


def group_block(S: dict, C: dict, ms, mc, mid, models=(1, 2, 3)) -> dict:
    """One group: signals (first of a streak) against its control. ms / mc are boolean masks over the signal / control arrays; the mature filter is applied inside."""
    ms = np.asarray(ms, bool) & (S["first"] == 1.0)
    mat = ms & (S["mature"] == 1.0)
    cmat = np.asarray(mc, bool) & (C["mature"] == 1.0)
    blk = {"signals": int(ms.sum()), "mature": int(mat.sum()), "control_mature": int(cmat.sum()), "symbols": int(len(set(S["sym"][ms].tolist()))), "open_end_pct": _pct(S["open1"][mat]) if mat.any() else None,
           "t1_hit_pct": _pct(S["t1hit"][mat]) if mat.any() else None, "stop_out_pct": _pct(S["stop1"][mat]) if mat.any() else None, "median_stop_distance_pct": _med(S["risk_pct"][mat]),
           "median_rr_to_t1": _med(S["rr_t1"][mat]), "median_t1_distance_pct": _med(S["t1_pct"][mat]),
           "exit_kinds_m1": {k: _pct((S["kind1"][mat] == k).astype(float)) for k in sorted({str(x) for x in S["kind1"][mat].tolist()})} if mat.any() else {}, "median_hold_m1": _med(S["hold1"][mat]), "median_hold_m2": _med(S["hold2"][mat]), "median_hold_m3": _med(S["hold3"][mat]), "stop_capped_pct": _pct(S["capped"][mat]) if mat.any() else None,
           "exit_kinds_m2": {k: _pct((S["kind2"][mat] == k).astype(float)) for k in sorted({str(x) for x in S["kind2"][mat].tolist()})} if mat.any() else {},
           "exit_kinds_m3": {k: _pct((S["kind3"][mat] == k).astype(float)) for k in sorted({str(x) for x in S["kind3"][mat].tolist()} - {""})} if mat.any() else {}, "median_fill_premium_pct": _med(S["fprem"][mat]),
           "t1_basis": {k: int((S["t1_basis"][mat] == k).sum()) for k in sorted({str(x) for x in S["t1_basis"][mat].tolist()})} if mat.any() else {}, "hidden_strength_pct": _pct(S["hidden"][mat]) if mat.any() else None, "stealth_accumulation_pct": _pct(S["stealth"][mat]) if mat.any() else None,
           "delivery_known_pct": _pct(S["dv_known"][mat]) if mat.any() and "dv_known" in S else None}
    for m in models:
        y, yc = S[f"R{m}"], C[f"R{m}"]
        if not np.isfinite(y[mat]).any():
            continue
        tb = SS.mean_ci(y[mat], S["month"][mat])
        tc = SS.mean_ci(yc[cmat], C["month"][cmat])
        d = diff_ci(y[mat], S["month"][mat], yc[cmat], C["month"][cmat])
        hs = SS.half_means(y, mat, S["month"], S["date"], mid)
        hc = SS.half_means(yc, cmat, C["month"], C["date"], mid)
        halves = {"train": _f(None if hs["train"]["mean"] is None or hc["train"]["mean"] is None else hs["train"]["mean"] - hc["train"]["mean"], 3),
                  "test": _f(None if hs["test"]["mean"] is None or hc["test"]["mean"] is None else hs["test"]["mean"] - hc["test"]["mean"], 3),
                  "sig_train": hs["train"]["mean"], "sig_test": hs["test"]["mean"], "n_train": hs["train"]["n"], "n_test": hs["test"]["n"]}
        w = S["size"][mat]
        okw = np.isfinite(y[mat]) & (w > 0)
        blk[f"M{m}"] = {"mean_return_pct": SS.mean_ci(S[f"ret{m}"][mat], S["month"][mat], 200)["mean"], "E_R": tb["mean"], "ci95": tb["ci95"], "median": tb["median"], "win_pct": _pct((y[mat] > 0).astype(float)) if mat.any() else None, "control_E_R": tc["mean"], "minus_control": d, "halves": halves,
                        "size_weighted_E_R": _f((w[okw] * y[mat][okw]).sum() / w[okw].sum(), 3) if okw.any() else None,
                        "rule": ("PASS" if (d["diff"] is not None and d["diff"] > EDGE_R and halves["train"] is not None and halves["test"] is not None and halves["train"] > 0 and halves["test"] > 0) else
                                 ("NO ESTIMATE" if d["diff"] is None else "NOT MET"))}
    if mat.any() and np.isfinite(S["Rb1"][mat]).any():
        blk["buffer_0p5_atr"] = {f"M{m}": SS.mean_ci(S[f"Rb{m}"][mat], S["month"][mat])["mean"] for m in (1, 2)}
        blk["buffer_0p5_atr"]["median_stop_distance_pct"] = _med(S["riskb_pct"][mat])
    return blk


def ranking_check(S, ms, mid, rk="R1") -> dict:
    """Hard gates followed by Risk/Reward ranking (the order of 11:15 IST): within a desk, the signals above and below the median reward:risk to the first structural target, compared on E[R]. Descriptive, not a filter."""
    mat = np.asarray(ms, bool) & (S["first"] == 1.0) & (S["mature"] == 1.0) & np.isfinite(S["rr_plan"])
    if mat.sum() < 20:
        return {"n": int(mat.sum())}
    cut = float(np.median(S["rr_plan"][mat]))
    hi, lo = mat & (S["rr_plan"] >= cut), mat & (S["rr_plan"] < cut)
    th, tl = SS.mean_ci(S[rk][hi], S["month"][hi], 300), SS.mean_ci(S[rk][lo], S["month"][lo], 300)
    d = diff_ci(S[rk][hi], S["month"][hi], S[rk][lo], S["month"][lo])
    return {"n": int(mat.sum()), "median_rr": _f(cut, 2), "top_half_E_R": th["mean"], "top_half_win_pct": _pct((S[rk][hi] > 0).astype(float)), "bottom_half_E_R": tl["mean"], "bottom_half_win_pct": _pct((S[rk][lo] > 0).astype(float)), "top_minus_bottom": d}


def study(A: dict, mid) -> dict:
    """Per desk, each on its own holding period, each WITH the Research Engine in front (the owner's hybrid of 13:50 IST: quality, liquidity and trend gates; the control is gated the same way) and, as a second line,
    WITHOUT it (the 11:37 build: every setup that passes the desk's own steps; the control is every control row). EVENT (D): 50% out at T1, 50% trailed on the 10EMA, 20 sessions; the entry is a buy-stop over the gap
    day's high with no chasing (a third line enters at the next open, a fourth drops the pivot-break requirement). TREND (A, B): trail on the 50EMA, 120 sessions; B also needs RS above 80. CORE (C): the sequence of
    gates, trail on the 150-session average, 500 sessions: printed only when at least CORE_MIN_TRADES gate-passing trades are mature; fewer than 8 quarters of fundamentals is flagged as a data gap and the test is not run."""
    S, C = A["sig"], A["con"]
    out = {"split_date": str(mid), "desks": {}}
    pop, prim = S["pop"], S["var"] == "primary"
    gated_s = np.isin(pop, ["READY"])                       # passed the Research Engine and the desk
    open_s = np.isin(pop, ["READY", "UNGATED"])             # the desk alone
    cg = C["gate"] == 1.0
    call = np.ones(len(C["arch"]), bool)

    def g(am, models, ungated=False, extra=None):
        ms = (S["arch"] == am[0]) if isinstance(am, str) else np.isin(S["arch"], list(am))
        mc = (C["arch"] == am[0]) if isinstance(am, str) else np.isin(C["arch"], list(am))
        m = ms & (open_s if ungated else gated_s) & prim
        if extra is not None:
            m = m & extra
        return group_block(S, C, m, mc & (call if ungated else cg), mid, models)

    ev = {"D": g("D", (2,)), "D_exhaustion_flagged": g("D", (2,), extra=(S["exh"] == 1.0)), "D_not_flagged": g("D", (2,), extra=(S["exh"] == 0.0)), "D_no_gates": g("D", (2,), ungated=True)}
    m_open = (S["arch"] == "D") & gated_s & (S["var"] == "open")
    ev["D_next_open"] = group_block(S, C, m_open, (C["arch"] == "D") & cg, mid, (2,))
    ev["D_no_pivot_requirement"] = group_block(S, C, (S["arch"] == "D") & np.isin(pop, ["READY", "NOPIV"]) & prim, (C["arch"] == "D") & cg, mid, (2,))
    ev["ranking"] = ranking_check(S, (S["arch"] == "D") & gated_s & prim, mid, "R2")
    out["desks"]["event"] = ev
    tr = {}
    for a in ("A", "B"):
        tr[a] = g(a, (1,))
        tr[a + "_no_gates"] = g(a, (1,), ungated=True)
        tr[a + "_exhaustion_flagged"] = g(a, (1,), extra=(S["exh"] == 1.0))
    tr["A+B"] = g(("A", "B"), (1,))
    tr["A+B_no_gates"] = g(("A", "B"), (1,), ungated=True)
    tr["ranking"] = ranking_check(S, np.isin(S["arch"], ["A", "B"]) & gated_s & prim, mid, "R1")
    out["desks"]["trend"] = tr
    dc = A["diag"]["core"]
    ready = g("C", (1,))
    core = {"counts": {"READY": dc["passed"], "GAP": dc["data_gap"], "FAIL": dc["hard_filter_failed"], "BLOCKED": dc["blocked"], "GATED": dc["gated"], "GATED_but_desk_ok": dc["gated_would_have_passed"]}, "routed_rows": dc, "ready": ready,
            "no_gates": g("C", (1,), ungated=True), "note": None}
    after_gates = dc["passed"] + dc["data_gap"] + dc["hard_filter_failed"] + dc["blocked"]
    if ready.get("mature", 0) < CORE_MIN_TRADES or dc["data_gap"] > 0.5 * max(after_gates, 1):
        core["ready"] = {k: v for k, v in ready.items() if k in ("signals", "mature", "symbols")}
        core["note"] = (f"NOT RUN: of {after_gates} Core setups (200-day reclaim on 1.5x volume) that passed the Research Engine, {dc['data_gap']} lack 8 quarters of fundamentals or a promoter history (a DATA GAP, flagged); "
                        f"{dc['passed']} passed every gate, of which {ready.get('mature', 0)} have the 500-session runway; at least {CORE_MIN_TRADES} are needed to print an E[R].")
    out["desks"]["core"] = core
    return out


# ---------------------------------------------------------------------------------------------- run and render
def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    t0 = time.time()
    A = collect(ctx, step=step, prog=prog)
    S = A["sig"]
    used = S["date"][S["mature"] == 1.0] if len(S["date"]) else S["date"]
    mid = np.sort(used)[len(used) // 2] if len(used) else (A["cal"][0] if len(A["cal"]) else np.datetime64("2000-01-01"))
    out["step"], out["ctrl_step"], out["cooldown"], out["collect_sec"] = step, CTRL_STEP, COOLDOWN, round(time.time() - t0)
    out["span"] = {"first_signal_day": str(A["cal"][A["days"][0]]) if A["days"] else None, "last_signal_day": str(A["cal"][A["days"][-1]]) if A["days"] else None, "symbols": A["n_syms"]}
    out["diag"] = A["diag"]
    out["signal_rows"], out["control_rows"] = int(len(S["arch"])), int(len(A["con"]["arch"]))
    out["settings"] = {"buffers_atr": dict(HZ.BUF_ATR), "runway_sessions": dict(HZ.RUNWAY), "ready_vol": HZ.READY_VOL, "pivot_offset_pct": HZ.PIVOT_OFFSET_PCT, "gap_pct": HZ.GAP_PCT, "gap_vol_x": HZ.GAP_VOL_X}
    out.update(study(A, mid))
    out["compute_sec"] = round(time.time() - t0)
    return out


def _e(m) -> str:
    if not m or m.get("E_R") is None:
        return "n/a"
    ci = m.get("ci95")
    return f"{m['E_R']:+.3f}R" + (f" [{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else "")


def _d(m) -> str:
    d = (m or {}).get("minus_control") or {}
    if d.get("diff") is None:
        return "n/a"
    ci = d.get("ci95")
    h = m["halves"]
    hh = f"{h['train']:+.2f}/{h['test']:+.2f}" if h["train"] is not None and h["test"] is not None else "n/a"
    return f"{d['diff']:+.3f}R" + (f" [{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else "") + f" halves {hh} -> {m['rule']}"


def _g(blk: dict, label: str = "Exit", mk: str = "M1") -> list[str]:
    if not blk or not blk.get("signals"):
        return ["    no signals"]
    if "stop_out_pct" not in blk:
        return [f"    signals {blk['signals']} ({blk.get('symbols')} symbols), mature {blk.get('mature')}: not evaluated"]
    kinds = blk["exit_kinds_m2"] if mk == "M2" else blk["exit_kinds_m1"]
    L = [f"    signals {blk['signals']} ({blk['symbols']} symbols), mature {blk['mature']}, control mature {blk['control_mature']}; T1 reached {blk['t1_hit_pct']}%; "
         f"median stop distance {blk['median_stop_distance_pct']}%" + (f" (the 8% cap was used on {blk['stop_capped_pct']}%)" if blk.get("stop_capped_pct") else "") +
         (f", median reward:risk to the first target {blk['median_rr_to_t1']} (target {blk['median_t1_distance_pct']}% away)" if blk.get("median_rr_to_t1") is not None else "") +
         f", exits {kinds}, median hold {blk['median_hold_m2'] if mk == 'M2' else blk['median_hold_m1']} sessions, still marked open at data end {blk['open_end_pct']}%"]
    x = blk.get(mk)
    if x:
        L.append(f"    {label}: E[R] {_e(x)}, WIN RATE {x['win_pct']}%, mean return {x['mean_return_pct']}% per trade, control {x['control_E_R']}, minus control {_d(x)}; size-weighted E[R] {x['size_weighted_E_R']}")
    return L


def _rk(r: dict) -> list[str]:
    if not r or "top_half_E_R" not in r:
        return [f"  Risk/Reward ranking check: too few mature signals ({(r or {}).get('n', 0)})"]
    d = r["top_minus_bottom"]
    ci = d.get("ci95")
    return [f"  Risk/Reward ranking check (median reward:risk {r['median_rr']}, n {r['n']}): top half E[R] {r['top_half_E_R']:+.3f}R (win {r['top_half_win_pct']}%), bottom half {r['bottom_half_E_R']:+.3f}R (win {r['bottom_half_win_pct']}%), "
            f"top minus bottom {d['diff']:+.3f}R" + (f" [{ci[0]:+.2f},{ci[1]:+.2f}]" if ci else "")]


def render(d: dict) -> str:
    L = ["# Three desks study (11 Dec 2026, owner's architecture of 11:37 IST): measurement only, nothing live changed", "",
         f"Signal days {d['span']['first_signal_day']} to {d['span']['last_signal_day']}, {d['span']['symbols']} symbols; {d['signal_rows']:,} routed trade rows, {d['control_rows']:,} control rows (every {d['ctrl_step']}rd signal day); split at {d['split_date']}.",
         f"Router diagnostics: {json.dumps(d['diag'], default=str)}",
         "Reading rule (fixed before the run): E[R] minus the control's above +0.20R with both halves positive. Each desk is measured on its own holding window: Event 20 sessions, Trend 120, Core 500; a trade ends at its stop, "
         "its target, its trail, or the last close of the window. E[R] is on MATURE trades only (the whole window of data after entry). A signal = the first row of a streak (10-session cooldown). "
         "Every setup passes the RESEARCH ENGINE first (owner's hybrid, 13:50 IST): the 14-layer quality gate (promoter holding, pledge, ASM / GSM, median turnover; plus debt / equity at or under " + f"{HZ.MAX_DEBT_EQUITY:g}" + " except banks and finance companies), turnover above Rs 5 crore, "
         "the close above the 200-day average (Trend and Core only: not the Event Desk, owner's call of 13:58); and the weekly trend (close above the 30-week average, the 150-session average standing in). The control passes the same weekly-trend and liquidity filters, and the gated line is compared with gated controls only. "
         "Trend B also needs RS above the 80th percentile.", f"Research Engine: {d['diag']['gated_rows']:,} routed setups were stopped by it; reasons by desk {json.dumps(d['diag']['gated'])}; debt / equity known on {d['diag']['debt']['known']:,} routed rows, unknown on {d['diag']['debt']['unknown']:,}, over the limit on {d['diag']['debt']['over_limit']:,}; data missing in the quality gate {json.dumps(d['diag']['gate_missing'])}", ""]
    ds = d["desks"]
    L += ["## EVENT DESK (20 sessions): D gap > 4% on > 5x volume, closing above the prior 20-session high; buy-stop over the gap day's high (daily proxy of the 15-minute high), no entry more than 5% over the gap-day close; stop = gap-day low - 0.5 ATR; 50% out at T1 (structural resistance), 50% trailed on the 10EMA"]
    lab = "50% at T1 + 50% on the 10EMA trail"
    L += ["  All D signals (primary entry, WITH the Research Engine):"] + _g(ds["event"]["D"], lab, "M2")
    L += ["  WITHOUT the Research Engine (the 11:37 build; control ungated):"] + _g(ds["event"]["D_no_gates"], lab, "M2")
    L += ["  of which exhaustion v2 would have flagged (a flag only):"] + _g(ds["event"]["D_exhaustion_flagged"], lab, "M2")
    L += ["  of which not flagged:"] + _g(ds["event"]["D_not_flagged"], lab, "M2")
    L += ["  Sensitivity, same exits, entry at the NEXT OPEN (the 11:15 entry; still no chase above +5%):"] + _g(ds["event"]["D_next_open"], lab, "M2")
    L += ["  Sensitivity, without the pivot-break requirement:"] + _g(ds["event"]["D_no_pivot_requirement"], lab, "M2")
    L += _rk(ds["event"]["ranking"])
    L += ["", "## TREND DESK (120 sessions): A base breakout (close above the 52-week high on > 1.5x volume; stop = base low - 0.5 ATR, max 8%; buy next open) and B pullback to the 50EMA inside the 38.2-61.8% Fibonacci zone on a reversal candle "
          "(buy-stop at the break of the candle's high; stop = 50EMA - 0.5 ATR); exit: trail on the 50EMA only; no entry with results within 3 days (where a results calendar exists)"]
    for k, t in (("A+B", "A and B together (WITH the Research Engine)"), ("A+B_no_gates", "A and B together WITHOUT the Research Engine"), ("A", "A Base breakout"), ("A_no_gates", "A without the Research Engine"), ("B", "B Pullback to the 50EMA (with RS > 80)"), ("B_no_gates", "B without the Research Engine"), ("A_exhaustion_flagged", "A, of which exhaustion v2 would have flagged"), ("B_exhaustion_flagged", "B, of which exhaustion v2 would have flagged")):
        L += [f"  {t}:"] + _g(ds["trend"][k], "Trail on the 50EMA")
    L += _rk(ds["trend"]["ranking"])
    c = ds["core"]
    L += ["", "## CORE DESK (500 sessions): C Wyckoff. Sequence: fundamentals (8 quarters, revenue and profit growth > 20%) -> promoter stable / rising -> above the 30-week average -> OBV rising while price is flat; trigger the 200-day reclaim on > 1.5x volume; "
          "stop = the multi-year base - 0.5 ATR (a base wider than 15% halves the size); exit: trail on the 150-session average only",
          f"  Counts (all routed rows): passed every gate {c['counts']['READY']}, data gap {c['counts']['GAP']}, failed a gate {c['counts']['FAIL']}, blocked (earnings) {c['counts']['BLOCKED']}, stopped by the Research Engine {c['counts']['GATED']} (of which {c['counts']['GATED_but_desk_ok']} would have passed the desk alone); {json.dumps(c['routed_rows'])}"]
    if c.get("note"):
        L.append("  " + c["note"])
    else:
        L += ["  Gate-passing C signals (WITH the Research Engine):"] + _g(c["ready"], "Trail on the 150-session average")
        L += ["  WITHOUT the Research Engine:"] + _g(c["no_gates"], "Trail on the 150-session average")
    L += ["", "Limits: the history is about 2.3 years, so a 500-session Core measurement has almost no runway and Trend (120 sessions) only about 1.6 years of signals; the order's 15-minute-high trigger and the earnings / news catalyst for D cannot be tested on daily bars "
          "(the entry is a daily-bar proxy, a later and dearer one); the weekly 30MA is the 150-session average; the results-date filter works only where events_calendar has rows for the symbol; the design was written after the owner saw this data, "
          "so the second half (from the split date) is the only fair reading; where the order was silent the defaults are in the surge_horizons.py docstring."]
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
    import e2_backtest as BT
    import e2_t1study as T1
    import surge_data as SD
    own = conn is None
    conn = conn or connect()
    t0 = time.time()
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only. No threshold, state, trigger, level or card is changed by this study."}
    try:
        data = BT.load_from_db(conn)
        panels = BT.build_panels(data)
        ctx = SD.SurgeCtx(panels=panels, data=data, fund=SD.load_fundamentals(conn), share=SD.load_shareholding(conn), delivery=T1.load_delivery(conn, list(panels.close.columns), panels.cal[0].date()))
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge horizon study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge horizon study")
    try:
        if out["state"] == "done":
            log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

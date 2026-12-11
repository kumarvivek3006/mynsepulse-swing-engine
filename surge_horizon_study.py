"""
surge_horizon_study.py — the three-desks study (owner's final architecture of 11 Dec 2026 11:15 IST). MEASUREMENT ONLY: nothing live is read or changed.

For every (symbol, signal day) the router (surge_horizons.route) decides whether D (Event Desk), A or B (Trend Desk) or C (Core Desk) fired and, for C, whether the three gates pass. A routed row is traded on the daily bars
by its desk's rules, each on its own holding window: Event 20 sessions (stop = gap-day low, full exit at T1, no trail), Trend 120 (stop below the base low / 0.5 ATR below the 50EMA, trail on the 50EMA, no target),
Core 500 (stop = the multi-year base, trail on the 150-session average, no target). A trade ends at its stop, target (Event), trail, or the last close of its window. Reported per desk: E[R], WIN RATE, mean return, stop-out
share, exits, against a control (every third signal day, same stage, next open, same stop / exit construction), with both halves and the owner's rule (E[R] minus the control above +0.20R, both halves positive).
E[R] is on MATURE trades only (the whole window of data after entry). A signal = the first row of a streak (10-session cooldown). Also: a Risk/Reward ranking check (top half against bottom half by reward:risk to the first
structural target) and exhaustion-v2 flags as a split. The Core Desk is NOT RUN when the fundamentals / promoter history is missing (a flagged data gap) or fewer than 30 gate-passing trades are mature.
"""
from __future__ import annotations

import json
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
       "hidden", "stealth", "mature", "first", "exh", "capped", "rr_plan")


def _stage_ok(arch: str, stg, early: bool) -> bool:
    if stg is None:
        return False
    if arch in ("A", "B", "E"):
        return stg == 2
    if arch == "D":
        return stg in (1, 2)
    return stg == 1 or (stg == 2 and early)


def _trade(b, j: int, pl: dict, mode: str, trigger=None):
    """(entry session, fill, result dict) or (None, None, why). EVENT: full exit at T1, no trail, stop or the 20-session window otherwise. TREND and CORE: no target; the stop, the trail (50EMA / 150-session average)
    and the holding window (120 / 500 sessions) only. The result's R1 is that desk's own exit; R2 and R3 are not used."""
    if mode == "buy_stop":
        k, fill = HZ.buy_stop_fill(b, j, trigger)
        if k is None:
            return None, None, "unfilled"
        conf = bool(np.isfinite(b.relvol[k]) and b.relvol[k] > HZ.READY_VOL)
    else:
        if j + 1 >= b.n or not b.o[j + 1] > 0:
            return None, None, "no_bar"
        k, fill, conf = j + 1, float(b.o[j + 1]), True
    desk = pl.get("desk")
    if pl.get("arch") == "A":                                                       # a breakout stop is at most A_MAX_STOP_PCT below what was actually paid, not below the signal-day close
        cap = HZ._tick(fill * (1.0 - HZ.A_MAX_STOP_PCT / 100.0))
        if pl["stop"] < cap:
            pl = dict(pl, stop=cap, stop_capped=True)
    t1 = None if desk in ("trend", "core") else pl["t1"]
    if not pl["stop"] < fill or (t1 is not None and not fill < t1):
        return None, None, "levels"
    r = HZ.simulate_trade(b, k, fill, pl["stop"], t1, pl["trail"], unconfirmed_close=not conf, max_hold=pl.get("max_hold"))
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


def _alt(b, j: int, arch: str, ref: float, info, mode: str, trigger):
    """The same trade with a 0.5 ATR buffer under the stop (D and E, where the order's own stop is the low of the day): the anti-stop-hunt sensitivity."""
    old = HZ.BUF_ATR[arch]
    HZ.BUF_ATR[arch] = max(old, 0.5)
    try:
        pl = HZ.plan(b, j, arch, ref, info)
    finally:
        HZ.BUF_ATR[arch] = old
    if pl is None:
        return None
    k, fill, r = _trade(b, j, pl, mode, trigger)
    return None if k is None else r


def _row(s, i, cal, arch, pl, r, alt, extra) -> dict:
    mh = pl.get("max_hold") or HZ.RUNWAY[pl["horizon"]]
    d = {"sym": s, "date": cal[i], "month": int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]), "arch": arch, "desk": pl.get("desk") or "none", "horizon": pl["horizon"], "R1": r["R1"], "R2": r["R2"], "R3": r["R3"],
         "kind1": r["kind1"], "kind2": r["kind2"], "kind3": r["kind3"], "risk_pct": r["risk_pct"], "riskb_pct": nan if alt is None else alt["risk_pct"], "rr_t1": r["rr_t1"], "hold1": r["hold1"], "hold2": r["hold2"],
         "hold3": r["hold3"], "open1": r["open1"], "open2": r["open2"], "open3": r["open3"], "t1hit": r["t1hit"], "stop1": 1.0 if r["kind1"] == "stop" else 0.0, "ret1": r["R1"] * r["risk_pct"],
         "ret2": r["R2"] * r["risk_pct"], "ret3": r["R3"] * r["risk_pct"], "t1_pct": r["rr_t1"] * r["risk_pct"], "runway": r["runway"], "fprem": r["fprem"], "capped": 1.0 if (pl.get("stop_capped") or r.get("capped")) else 0.0,
         "Rb1": nan if alt is None else alt["R1"], "Rb2": nan if alt is None else alt["R2"], "rr_plan": r["rr_plan"], "t1_basis": pl["t1_basis"], "mature": 1.0 if r["runway"] + 1 >= mh else 0.0}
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
            "core": {"routed": 0, "data_gap": 0, "hard_filter_failed": 0, "passed": 0, "gap_reasons": {}, "fail_reasons": {}}, "stop_capped_signals": 0}
    for si, s in enumerate(syms):
        b = ctx.bars(s)
        mk = _market(ctx.data, b)
        rs = P.rs_pct[s].to_numpy(float) if s in P.rs_pct.columns else None
        sec = P.sector_of.get(s)
        dv = ctx.deliv(s)
        diag["delivery_known_symbols"] += 1 if dv is not None else 0
        last: dict = {}
        for i in days:
            j = ctx.bi(s, i)
            if j is None or b.date[j] != cal[i] or np.isnan(b.atr14[j]) or j + 1 >= b.n or b.o[j + 1] <= 0:
                continue
            diag["rows_seen"] += 1
            stg = HZ.stage(b, j)
            rsv = float(rs[i]) if rs is not None and np.isfinite(rs[i]) else nan
            sr = float(rk_arr[i, rk_col[sec]]) if sec in rk_col and np.isfinite(rk_arr[i, rk_col[sec]]) else None
            rt = HZ.route(b, j, ctx=ctx, sym=s, i=i, rs_pct=rsv, sector_rank=sr, n_sectors=int(n_sec[i]), regime=reg.get(i), index_close=mk, stage_info=stg)
            if rt is not None:
                diag["routed"] += 1
                arch = rt["archetype"]
                diag["by_arch_routed"][arch] += 1
                for a in rt["also"]:
                    diag["also"][f"{arch}+{a}"] = diag["also"].get(f"{arch}+{a}", 0) + 1
                desk = rt["desk"] or "none"
                exh = bool(rt["exhaustion"]["blocked"])
                pop = "READY"
                if desk == "core":
                    pop = {"READY": "READY", "DATA_GAP": "GAP", "WATCHLIST": "FAIL"}[rt["status"]]
                    dc = diag["core"]
                    dc["routed"] += 1
                    dc[{"READY": "passed", "GAP": "data_gap", "FAIL": "hard_filter_failed"}[pop]] += 1
                    for rr_ in (rt["core"]["data_gap"] if pop == "GAP" else (rt["core"]["fails"] if pop == "FAIL" else [])):
                        dc["gap_reasons" if pop == "GAP" else "fail_reasons"][rr_] = dc["gap_reasons" if pop == "GAP" else "fail_reasons"].get(rr_, 0) + 1
                pl = rt["plan"]
                key = (arch, pop)
                first = key not in last or i - last[key] >= COOLDOWN
                last[key] = i
                if pl is None:
                    diag["no_plan"] += 1
                elif pop in ("GAP", "FAIL"):
                    pass                                                            # the Core Desk is not evaluated without 8 quarters of fundamentals: no trade is simulated
                else:
                    trig = rt["info"].get("trigger") if rt["entry_mode"] == "buy_stop" else None
                    k, fill, r = _trade(b, j, pl, rt["entry_mode"], trig)
                    if k is None:
                        diag["unfilled" if r == "unfilled" else "levels_invalid"] += 1
                    else:
                        alt = None
                        if pl.get("stop_capped") and first and pop == "READY":
                            diag["stop_capped_signals"] += 1
                        sig.append(_row(s, i, cal, arch, pl, r, alt, {"pop": pop, "first": 1.0 if first else 0.0, "size": rt["size"]["size_r"],
                                                                       "hidden": 1.0 if rt["hidden_strength"] else 0.0, "stealth": 1.0 if rt["stealth"]["stealth"] else 0.0, "rs": rsv, "exh": 1.0 if exh else 0.0,
                                                                       "dv_known": 1.0 if dv is not None else 0.0, "entry": rt["entry_mode"]}))
            if (i - start_bar) % ctrl_step == 0 and stg[0] is not None:
                c_ = float(b.c[j])
                for arch in ("A", "B", "C", "D"):
                    if not _stage_ok(arch, stg[0], stg[1]):
                        continue
                    pl = HZ.plan(b, j, arch, c_, None)
                    if pl is None:
                        continue
                    k, fill, r = _trade(b, j, pl, "next_open")
                    if k is None:
                        continue
                    alt = None
                    con.append(_row(s, i, cal, arch, pl, r, alt, {"pop": "CONTROL", "first": 1.0, "size": 1.0, "hidden": nan, "rs": rsv, "dv_known": nan, "stealth": nan, "exh": nan, "entry": "next_open"}))
        if prog and si % 50 == 0:
            prog(f"{si}/{len(syms)} symbols, {len(sig)} signal rows, {len(con)} control rows")
    return {"sig": _arr(sig), "con": _arr(con), "diag": diag, "n_syms": len(syms), "days": days, "cal": cal}


STRCOLS = ("sym", "arch", "desk", "horizon", "pop", "kind1", "kind2", "kind3", "t1_basis", "entry")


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


def ranking_check(S, ms, mid) -> dict:
    """Hard gates followed by Risk/Reward ranking (the order of 11:15 IST): within a desk, the signals above and below the median reward:risk to the first structural target, compared on E[R]. Descriptive, not a filter."""
    mat = np.asarray(ms, bool) & (S["first"] == 1.0) & (S["mature"] == 1.0) & np.isfinite(S["rr_plan"])
    if mat.sum() < 20:
        return {"n": int(mat.sum())}
    cut = float(np.median(S["rr_plan"][mat]))
    hi, lo = mat & (S["rr_plan"] >= cut), mat & (S["rr_plan"] < cut)
    th, tl = SS.mean_ci(S["R1"][hi], S["month"][hi], 300), SS.mean_ci(S["R1"][lo], S["month"][lo], 300)
    d = diff_ci(S["R1"][hi], S["month"][hi], S["R1"][lo], S["month"][lo])
    return {"n": int(mat.sum()), "median_rr": _f(cut, 2), "top_half_E_R": th["mean"], "top_half_win_pct": _pct((S["R1"][hi] > 0).astype(float)), "bottom_half_E_R": tl["mean"], "bottom_half_win_pct": _pct((S["R1"][lo] > 0).astype(float)), "top_minus_bottom": d}


def study(A: dict, mid) -> dict:
    """Per desk, each on its own holding period. EVENT: D, full exit at T1, 20-session window. TREND: A and B, trail on the 50EMA, 120-session window. CORE: C, the three gates, trail on the 150-session average, 500-session
    window: printed only when at least CORE_MIN_TRADES filter-passing trades are mature; fewer than 8 quarters of fundamentals is flagged as a data gap and the test is not run."""
    S, C = A["sig"], A["con"]
    out = {"split_date": str(mid), "desks": {}}
    pop = S["pop"]
    ev_m = (S["arch"] == "D") & (pop == "READY")
    out["desks"]["event"] = {"D": group_block(S, C, ev_m, C["arch"] == "D", mid, (1,)), "D_exhaustion_flagged": group_block(S, C, ev_m & (S["exh"] == 1.0), C["arch"] == "D", mid, (1,)),
                             "D_not_flagged": group_block(S, C, ev_m & (S["exh"] == 0.0), C["arch"] == "D", mid, (1,)), "ranking": ranking_check(S, ev_m, mid)}
    tr = {}
    for a in ("A", "B"):
        tr[a] = group_block(S, C, (S["arch"] == a) & (pop == "READY"), C["arch"] == a, mid, (1,))
        tr[a + "_exhaustion_flagged"] = group_block(S, C, (S["arch"] == a) & (pop == "READY") & (S["exh"] == 1.0), C["arch"] == a, mid, (1,))
    tm = np.isin(S["arch"], ["A", "B"]) & (pop == "READY")
    tr["A+B"] = group_block(S, C, tm, np.isin(C["arch"], ["A", "B"]), mid, (1,))
    tr["ranking"] = ranking_check(S, tm, mid)
    out["desks"]["trend"] = tr
    cm = (S["arch"] == "C")
    dc = A["diag"]["core"]
    core = {"counts": {"READY": dc["passed"], "GAP": dc["data_gap"], "FAIL": dc["hard_filter_failed"]}, "routed_rows": dc, "ready": group_block(S, C, cm & (pop == "READY"), C["arch"] == "C", mid, (1,)), "note": None}
    if core["ready"].get("mature", 0) < CORE_MIN_TRADES or dc["data_gap"] > 0.5 * max(dc["routed"], 1):
        core["ready"] = {k: v for k, v in core["ready"].items() if k in ("signals", "mature", "symbols")}
        core["note"] = (f"NOT RUN: {dc['data_gap']} of {dc['routed']} Core setups (200-day reclaim, Stage 1 to 2) lack 8 quarters of fundamentals or a promoter history: a DATA GAP, flagged. {dc['passed']} passed all three gates, "
                        f"of which {core['ready'].get('mature', 0)} have the 500-session runway; at least {CORE_MIN_TRADES} are needed to print an E[R].")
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


def _g(blk: dict, label: str = "Exit") -> list[str]:
    if not blk or not blk.get("signals"):
        return ["    no signals"]
    if "stop_out_pct" not in blk:
        return [f"    signals {blk['signals']} ({blk.get('symbols')} symbols), mature {blk.get('mature')}: not evaluated"]
    L = [f"    signals {blk['signals']} ({blk['symbols']} symbols), mature {blk['mature']}, control mature {blk['control_mature']}; stopped {blk['stop_out_pct']}%, T1 reached {blk['t1_hit_pct']}%; "
         f"median stop distance {blk['median_stop_distance_pct']}%" + (f" (the 8% cap was used on {blk['stop_capped_pct']}%)" if blk.get("stop_capped_pct") else "") +
         (f", median reward:risk to the first target {blk['median_rr_to_t1']} (target {blk['median_t1_distance_pct']}% away)" if blk.get("median_rr_to_t1") is not None else "") +
         f", exits {blk['exit_kinds_m1']}, median hold {blk['median_hold_m1']} sessions, still marked open at data end {blk['open_end_pct']}%"]
    x = blk.get("M1")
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
    L = ["# Three desks study (11 Dec 2026, owner's final architecture of 11:15 IST): measurement only, nothing live changed", "",
         f"Signal days {d['span']['first_signal_day']} to {d['span']['last_signal_day']}, {d['span']['symbols']} symbols; {d['signal_rows']:,} routed trade rows, {d['control_rows']:,} control rows (every {d['ctrl_step']}rd signal day); split at {d['split_date']}.",
         f"Router diagnostics: {json.dumps(d['diag'], default=str)}",
         "Reading rule (fixed before the run): E[R] minus the control's above +0.20R with both halves positive. Each desk is measured on its own holding window: Event 20 sessions, Trend 120, Core 500; a trade ends at its stop, "
         "its target (Event only), its trail, or the last close of the window. E[R] is on MATURE trades only (the whole window of data after entry). A signal = the first row of a streak (10-session cooldown).", ""]
    ds = d["desks"]
    L += ["## EVENT DESK (20 sessions): D episodic pivot. Gap > 4% on > 5x volume, buy next open, stop = gap-day low (no buffer), full exit at T1, no trailing"]
    L += ["  All D signals:"] + _g(ds["event"]["D"], "Full exit at T1")
    L += ["  of which exhaustion v2 would have flagged (a flag only):"] + _g(ds["event"]["D_exhaustion_flagged"], "Full exit at T1")
    L += ["  of which not flagged:"] + _g(ds["event"]["D_not_flagged"], "Full exit at T1")
    L += _rk(ds["event"]["ranking"])
    L += ["", "## TREND DESK (120 sessions): A base breakout (today's close above the 52-week high on > 1.5x volume) and B pullback to the 50EMA on a reversal candle; buy next open; stop: A below the base low minus 0.5 ATR, max 8%; B 0.5 ATR below the 50EMA; exit: trail on the 50EMA only"]
    for k, t in (("A+B", "A and B together"), ("A", "A Base breakout"), ("B", "B Pullback to the 50EMA"), ("A_exhaustion_flagged", "A, of which exhaustion v2 would have flagged"), ("B_exhaustion_flagged", "B, of which exhaustion v2 would have flagged")):
        L += [f"  {t}:"] + _g(ds["trend"][k], "Trail on the 50EMA")
    L += _rk(ds["trend"]["ranking"])
    c = ds["core"]
    L += ["", "## CORE DESK (500 sessions): C Wyckoff. Gate 1 the 200-day average reclaimed (Stage 1 to 2); gate 2 promoter stable / rising and revenue / profit growth > 20%; gate 3 OBV rising while price is flat; stop = the multi-year base, no ATR; exit: trail on the 150-session average only",
          f"  Counts (first rows of a streak): passed all gates {c['counts']['READY']}, data gap {c['counts']['GAP']}, failed a gate {c['counts']['FAIL']}; all routed rows: {json.dumps(c['routed_rows'])}"]
    if c.get("note"):
        L.append("  " + c["note"])
    else:
        L += ["  Gate-passing C signals:"] + _g(c["ready"], "Trail on the 150-session average")
    L += ["", "Limits: the history is about 2.3 years, so a 500-session Core measurement has almost no runway and Trend (120 sessions) only about 1.6 years of signals; the 15-minute-high trigger for D and the earnings / news catalyst cannot be tested on daily bars; "
          "the design was written after the owner saw this data, so the second half (from the split date) is the only fair reading; where the order was silent the defaults are in the surge_horizons.py docstring."]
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

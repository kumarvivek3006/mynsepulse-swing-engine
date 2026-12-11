"""
surge_horizon_study.py: the three-desks study, WEIGHTED INSTITUTIONAL build (owner's order of 11 Dec 2026, 17:02 IST, on the 11:37 sequences). MEASUREMENT ONLY: nothing live is read or changed.
No setup is blocked for quality, sector or fundamentals: each is taken and sized (quality x sector x regime). Hard blocks: turnover under Rs 5 crore, the 200-day average (not the Event Desk), the desk's own technical steps
and a true VSA upthrust. All five archetypes route: D -> Event (20 sessions), A / B / E -> Trend (120 sessions, trail on the 100-day average, stops base low - 1.5 ATR for A capped at 15%), C -> Core (500 sessions).
Reported per desk: E[R], WIN RATE, mean return, exits, against a control (every third signal day, same weekly-trend, liquidity and 200-day filters, next open, same stop / exit construction), both halves and the owner's
rule (E[R] minus the control above +0.20R, both halves positive). Split by the quality modifier; sensitivity lines for the VSA gate, the Event next-open entry, no pivot requirement and the Core footprint. E[R] is on
MATURE trades only; Core also gets an INDICATIVE line (open trades marked at the last close) because the data has too little runway for 500 sessions.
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
       "hidden", "stealth", "mature", "first", "exh", "capped", "rr_plan", "q")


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
    if desk == "trend":                                                             # a Trend Desk stop is at most A_MAX_STOP_PCT (15%) below what was actually paid, not below the signal-day close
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
    diag = {"rows_seen": 0, "routed": 0, "unfilled": 0, "levels_invalid": 0, "no_plan": 0, "delivery_known_symbols": 0, "by_arch_routed": {a: 0 for a in HZ.ARCHETYPES}, "also": {}, "status": {}, "stop_capped_signals": 0,
            "blocked": {"event": {}, "trend": {}, "core": {}}, "hard_gate": {"event": {}, "trend": {}, "core": {}}, "quality": {"full": 0, "half": 0, "reasons": {}, "missing": {}},
            "debt": {"known": 0, "unknown": 0, "over_limit": 0}, "earnings_calendar_symbols": 0, "earnings_blocked_rows": 0, "exhaustion_blocked_rows": 0}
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
                diag["status"][f"{desk}:{rt['status']}"] = diag["status"].get(f"{desk}:{rt['status']}", 0) + 1
                pop = {"READY": "READY", "BLOCKED": "BLK", "GATED": "HARDGATE"}[rt["status"]]
                qs = rt["quality"]
                dd = qs["debt_equity"]
                diag["debt"]["known" if np.isfinite(dd) else "unknown"] += 1
                if np.isfinite(dd) and len(de_vals) < 20000:
                    de_vals.append(float(dd))
                diag["debt"]["over_limit"] += 1 if (np.isfinite(dd) and dd > HZ.MAX_DEBT_EQUITY) else 0
                if rt["status"] == "READY":
                    dq = diag["quality"]
                    dq["full" if qs["full"] else "half"] += 1
                    for x_ in qs["reasons"]:
                        k_ = re.sub(r"[0-9]+(\.[0-9]+)?", "N", x_)
                        dq["reasons"][k_] = dq["reasons"].get(k_, 0) + 1
                    for m_ in qs["missing"]:
                        dq["missing"][m_] = dq["missing"].get(m_, 0) + 1
                if pop == "HARDGATE":
                    for rr_ in rt["status_reason"]:
                        dgd = diag["hard_gate"].setdefault(desk, {})
                        dgd[rr_] = dgd.get(rr_, 0) + 1
                if pop == "BLK" and rt["d_nopivot"]:
                    pop = "NOPIV"                                                    # a gap day that only lacks the pivot break: traded for the sensitivity line, never a signal
                elif pop == "BLK" and rt["exh_only"]:
                    pop = "EXH"                                                      # blocked ONLY by the VSA upthrust: traded for the sensitivity line (what the exhaustion gate costs or saves), never a signal
                    diag["exhaustion_blocked_rows"] += 1
                elif pop == "BLK" and rt["core_nofoot"]:
                    pop = "NOFOOT"                                                   # a Core setup that only lacks the OBV accumulation footprint: sensitivity line
                if rt["earnings_within_3d"]:
                    diag["earnings_blocked_rows"] += 1
                if pop in ("BLK", "NOPIV", "EXH", "NOFOOT") and desk in diag["blocked"]:
                    for rr_ in (rt["status_reason"] or ["?"]):
                        diag["blocked"][desk][rr_] = diag["blocked"][desk].get(rr_, 0) + 1
                pl = rt["plan"]
                key = (arch, pop)
                first = key not in last or i - last[key] >= COOLDOWN
                last[key] = i
                if pl is None:
                    diag["no_plan"] += 1
                elif pop in ("BLK", "HARDGATE"):
                    pass                                                            # blocked or hard-gated (liquidity / trend): no trade is simulated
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
                                                                    "dv_known": 1.0 if dv is not None else 0.0, "entry": mode, "q": rt["quality"]["mod"]})
                        row["var"] = var
                        sig.append(row)
            if (i - start_bar) % ctrl_step == 0 and stg[0] is not None and HZ.weekly_ok(b, j) and HZ.turnover(b, j) > HZ.MIN_TURNOVER:      # the control passes the same common filters (weekly trend, liquidity)
                c_ = float(b.c[j])
                above200 = bool(np.isfinite(b.sma200[j]) and c_ > b.sma200[j])                                              # and the 200-day hard gate on the desks that have it (every desk but Event)
                for arch in ("A", "B", "C", "D", "E"):
                    if not _stage_ok(arch, stg[0], stg[1]) or (arch != "D" and not above200):
                        continue
                    pl = HZ.plan(b, j, arch, c_, None)
                    if pl is None:
                        continue
                    k, fill, r = _trade(b, j, pl, "next_open")
                    if k is None:
                        continue
                    con.append(_row(s, i, cal, arch, pl, r, None, {"pop": "CONTROL", "first": 1.0, "size": 1.0, "hidden": nan, "rs": rsv, "dv_known": nan, "stealth": nan, "exh": nan, "entry": "next_open", "q": nan}))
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


def group_block(S: dict, C: dict, ms, mc, mid, models=(1, 2, 3), mature_only: bool = True) -> dict:
    """One group: signals (first of a streak) against its control. ms / mc are boolean masks over the signal / control arrays; the mature filter is applied inside."""
    ms = np.asarray(ms, bool) & (S["first"] == 1.0)
    mat = ms & (S["mature"] == 1.0) if mature_only else ms & np.isfinite(S["R1"])                  # mature_only=False: a trade still open at the end of the data is marked at the last close (indicative only)
    cmat = np.asarray(mc, bool) & (C["mature"] == 1.0) if mature_only else np.asarray(mc, bool) & np.isfinite(C["R1"])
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
    """Per desk, each on its own holding period (owner's weighted-institutional order of 11 Dec 17:02 IST). No setup is blocked for quality, sector or fundamentals: every READY setup is taken, SIZED by quality x sector x regime;
    the headline E[R] is every setup at 1R, `size_weighted_E_R` is the sized book. Hard blocks: liquidity (a stock under Rs 5 crore turnover is never traded), the 200-day average (not the Event Desk), the desk's own
    technical steps, the VSA upthrust. EVENT (D): 50% out at T1, 50% trailed on the 10EMA, 20 sessions (a buy-stop over the gap day's high; sensitivity lines: next open, no pivot-break requirement, with the exhaustion gate
    off). TREND (A, B, E): stop below the base / 50EMA / pocket-pivot low, trail on the 100-day average, 120 sessions. CORE (C): 200-day reclaim, trail on the 150-session average, 500 sessions: with at most ~85 sessions of
    signal runway left in the data, an `indicative` line marks still-open trades at the last close. Each desk is split by the quality modifier (1.0 vs 0.5). The control passes the same weekly-trend, liquidity and 200-day filters."""
    S, C = A["sig"], A["con"]
    out = {"split_date": str(mid), "desks": {}}
    pop, prim = S["pop"], S["var"] == "primary"
    ready_s = pop == "READY"

    def g(am, models, pops=("READY",), extra=None, mature_only=True):
        ms = (S["arch"] == am[0]) if isinstance(am, str) else np.isin(S["arch"], list(am))
        mc = (C["arch"] == am[0]) if isinstance(am, str) else np.isin(C["arch"], list(am))
        m = ms & np.isin(pop, list(pops)) & prim
        if extra is not None:
            m = m & extra
        return group_block(S, C, m, mc, mid, models, mature_only)

    q1, q5 = (S["q"] == 1.0), (S["q"] < 1.0)
    ev = {"D": g("D", (2,)), "D_quality_1": g("D", (2,), extra=q1), "D_quality_half": g("D", (2,), extra=q5), "D_exhaustion_blocked": g("D", (2,), pops=("EXH",)), "D_exhaustion_gate_off": g("D", (2,), pops=("READY", "EXH"))}
    m_open = (S["arch"] == "D") & ready_s & (S["var"] == "open")
    ev["D_next_open"] = group_block(S, C, m_open, C["arch"] == "D", mid, (2,))
    ev["D_no_pivot_requirement"] = group_block(S, C, (S["arch"] == "D") & np.isin(pop, ["READY", "NOPIV"]) & prim, C["arch"] == "D", mid, (2,))
    ev["ranking"] = ranking_check(S, (S["arch"] == "D") & ready_s & prim, mid, "R2")
    out["desks"]["event"] = ev
    tr = {}
    for a in ("A", "B", "E"):
        tr[a] = g(a, (1,))
        tr[a + "_exhaustion_blocked"] = g(a, (1,), pops=("EXH",))
    tr["A+B+E"] = g(("A", "B", "E"), (1,))
    tr["A+B+E_quality_1"] = g(("A", "B", "E"), (1,), extra=q1)
    tr["A+B+E_quality_half"] = g(("A", "B", "E"), (1,), extra=q5)
    tr["A+B+E_exhaustion_gate_off"] = g(("A", "B", "E"), (1,), pops=("READY", "EXH"))
    tr["ranking"] = ranking_check(S, np.isin(S["arch"], ["A", "B", "E"]) & ready_s & prim, mid, "R1")
    out["desks"]["trend"] = tr
    core = {"C": g("C", (1,)), "C_quality_1": g("C", (1,), extra=q1), "C_quality_half": g("C", (1,), extra=q5), "C_no_footprint_requirement": g("C", (1,), pops=("READY", "NOFOOT")), "note": None}
    core["indicative"] = g("C", (1,), mature_only=False)
    core["indicative_no_footprint"] = g("C", (1,), pops=("READY", "NOFOOT"), mature_only=False)
    if core["C"].get("mature", 0) < CORE_MIN_TRADES:
        core["note"] = (f"Only {core['C'].get('mature', 0)} Core trades have the full 500-session runway in this data (need {CORE_MIN_TRADES}): the mature E[R] is not printed. The INDICATIVE line marks trades still open at the last close "
                        f"and is NOT a 500-session result.")
        core["C"] = {k: v for k, v in core["C"].items() if k in ("signals", "mature", "symbols")}
        for k in ("C_quality_1", "C_quality_half", "C_no_footprint_requirement"):
            core[k] = {kk: vv for kk, vv in core[k].items() if kk in ("signals", "mature", "symbols")}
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
         f"median stop distance {blk['median_stop_distance_pct']}%" + (f" (the stop cap was used on {blk['stop_capped_pct']}%)" if blk.get("stop_capped_pct") else "") +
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
    dg = d["diag"]
    L = ["# Three desks study, WEIGHTED INSTITUTIONAL build (11 Dec 2026, owner's order of 17:02 IST): measurement only, nothing live changed", "",
         f"Signal days {d['span']['first_signal_day']} to {d['span']['last_signal_day']}, {d['span']['symbols']} symbols; {d['signal_rows']:,} routed trade rows, {d['control_rows']:,} control rows (every {d['ctrl_step']}rd signal day); split at {d['split_date']}.",
         f"Router diagnostics: {json.dumps(dg, default=str)}",
         "Reading rule (fixed before the run): E[R] minus the control's above +0.20R with both halves positive. Each desk is measured on its own holding window: Event 20 sessions, Trend 120, Core 500; a trade ends at its stop, "
         "its target, its trail, or the last close of the window. E[R] is on MATURE trades only (the whole window of data after entry). A signal = the first row of a streak (10-session cooldown). "
         "NO setup is blocked for quality, sector or fundamentals: each is taken and SIZED, Size = 1.0R x Quality x Sector x Regime (quality 1.0 when it passes the quality layer, debt / equity <= " + f"{HZ.MAX_DEBT_EQUITY:g}" + " (not banks / finance) and 8 quarters of fundamentals exist, else 0.5; "
         "sector top 3 1.0, bottom 3 0.5 unless RS > 80; risk-off regime 0.5). The headline E[R] below is EVERY setup at 1R; `size-weighted` is the sized book. Hard blocks only: turnover under Rs 5 crore (size 0.0), the close under the 200-day average "
         "(Trend and Core; not the Event Desk), the desk's own steps (weekly trend above the 30-week average; Trend B RS > 80; Core OBV footprint) and a true VSA upthrust (new 20-session high, closing in the bottom quarter of the day's range on > 2x volume, in the last 3 sessions; no RSI). "
         "The control passes the same weekly-trend, liquidity and 200-day filters.",
         f"Sizes: {dg['quality']['full']:,} READY setups at quality 1.0 and {dg['quality']['half']:,} at 0.5; reasons {json.dumps(dg['quality']['reasons'])}; data missing {json.dumps(dg['quality']['missing'])}; debt / equity known on {dg['debt']['known']:,} routed rows, unknown on {dg['debt']['unknown']:,}, over the limit on {dg['debt']['over_limit']:,}. "
         f"Hard-gate blocks by desk {json.dumps(dg['hard_gate'])}; VSA-upthrust blocks {dg['exhaustion_blocked_rows']:,}", ""]
    ds = d["desks"]
    L += ["## EVENT DESK (20 sessions): D gap > 4% on > 5x volume, closing above the prior 20-session high; buy-stop over the gap day's high (daily proxy of the 15-minute high), no entry more than 5% over the gap-day close; stop = gap-day low - 0.5 ATR; 50% out at T1 (structural resistance), 50% trailed on the 10EMA"]
    lab = "50% at T1 + 50% on the 10EMA trail"
    L += ["  All D signals (every setup at 1R):"] + _g(ds["event"]["D"], lab, "M2")
    L += ["  of which quality 1.0 (full size):"] + _g(ds["event"]["D_quality_1"], lab, "M2")
    L += ["  of which quality 0.5 (half size: failed quality or fewer than 8 quarters of data):"] + _g(ds["event"]["D_quality_half"], lab, "M2")
    L += ["  Setups the VSA upthrust gate BLOCKED (traded only to show what the gate does):"] + _g(ds["event"]["D_exhaustion_blocked"], lab, "M2")
    L += ["  With the VSA gate switched off (signals + the blocked):"] + _g(ds["event"]["D_exhaustion_gate_off"], lab, "M2")
    L += ["  Sensitivity, same exits, entry at the NEXT OPEN (the 11:15 entry; still no chase above +5%):"] + _g(ds["event"]["D_next_open"], lab, "M2")
    L += ["  Sensitivity, without the pivot-break requirement:"] + _g(ds["event"]["D_no_pivot_requirement"], lab, "M2")
    L += _rk(ds["event"]["ranking"])
    L += ["", "## TREND DESK (120 sessions): A base breakout (close above the 52-week high on > 1.5x volume; next open; stop = base low - 1.5 ATR, at most 15% below the price), B pullback to the 50EMA inside the 38.2-61.8% Fibonacci zone on a reversal candle with RS > 80 "
          "(buy-stop at the candle high; stop = 50EMA - 0.5 ATR), E pocket pivot (next open; stop = its low - 0.5 ATR); exit: trail on the 20-week (100-session) average only; no entry with results within 3 days (where a results calendar exists)"]
    for k, t in (("A+B+E", "A, B and E together (every setup at 1R)"), ("A+B+E_quality_1", "A, B, E at quality 1.0"), ("A+B+E_quality_half", "A, B, E at quality 0.5"), ("A", "A Base breakout"), ("B", "B Pullback to the 50EMA (RS > 80)"), ("E", "E Pocket pivot"),
                 ("A+B+E_exhaustion_gate_off", "A, B, E with the VSA gate switched off (signals + the blocked)"), ("A_exhaustion_blocked", "A setups the VSA gate blocked"), ("B_exhaustion_blocked", "B setups the VSA gate blocked"), ("E_exhaustion_blocked", "E setups the VSA gate blocked")):
        L += [f"  {t}:"] + _g(ds["trend"][k], "Trail on the 100-day average")
    L += _rk(ds["trend"]["ranking"])
    c = ds["core"]
    L += ["", "## CORE DESK (500 sessions): C Wyckoff. Trigger: the 200-day reclaim on > 1.5x volume from Stage 1 / early Stage 2, above the 30-week average, with OBV rising while price is flat; fundamentals (8 quarters, growth > 20%) and promoter holding SIZE it (0.5 when they fail or are missing); "
          "stop = the multi-year base - 0.5 ATR (a base wider than 15% halves the size); exit: trail on the 150-session average only"]
    if c.get("note"):
        L.append("  " + c["note"])
    L += ["  Core signals (every setup at 1R):"] + _g(c["C"], "Trail on the 150-session average")
    L += ["  at quality 1.0:"] + _g(c["C_quality_1"], "Trail on the 150-session average")
    L += ["  at quality 0.5:"] + _g(c["C_quality_half"], "Trail on the 150-session average")
    L += ["  Sensitivity, without the OBV footprint requirement:"] + _g(c["C_no_footprint_requirement"], "Trail on the 150-session average")
    L += ["  INDICATIVE, trades still open at the end of the data marked at the last close (not a 500-session result):"] + _g(c["indicative"], "Marked at the last close")
    L += ["  INDICATIVE, without the footprint requirement:"] + _g(c["indicative_no_footprint"], "Marked at the last close")
    L += ["", "Limits: the history is about 2.3 years, so a 500-session Core measurement has almost no runway and Trend (120 sessions) only about 1.6 years of signals; the order's 15-minute-high trigger and the earnings / news catalyst for D cannot be tested on daily bars "
          "(the entry is a daily-bar proxy, a later and dearer one); the weekly 30MA is the 150-session average; the results-date filter works only where events_calendar has rows for the symbol; fundamentals are thin in the data (see the sizes line), so most setups size at 0.5; "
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

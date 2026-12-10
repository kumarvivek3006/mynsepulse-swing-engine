"""
surge_horizon_study.py — the 5-archetype / 3-horizon study (owner's order of 11 Dec 2026 04:38 IST). MEASUREMENT ONLY: nothing live is read or changed, no threshold, state, level or card is touched.

For every (symbol, signal day) with a valid bar the router (surge_horizons.route) decides which archetype A-E, if any, fired. A routed row is traded on the daily bars by its own structural plan:
entry (next open, or a buy-stop at the pivot + 0.25% valid 5 sessions for a pending breakout), the archetype's structural stop, T1, the horizon's trailing exit. The same trade is scored under both exit models:
  Model 1  the whole position exits at T1 (or the stop / the trail, whichever comes first)
  Model 2  half exits at T1, the other half is trailed (Near: 10EMA, Medium: 50EMA, Long: the 150-session average); the stop stays
Rows are grouped by archetype and by horizon. Populations:
  READY      HIGH + STEALTH conviction, not blocked by exhaustion v2 (the engine's would-be signals; the headline, with the size-weighted E[R])
  HIGH       delivery above 1.5x, OBV at a high or promoter up: 1.0R        STEALTH  a good setup without that footprint: 0.5R
  NONE       0R, watchlist only (volume under average and OBV flat; B without delivery / OBV evidence; C failing the promoter / institutions / fundamentals hard filter)
  EXH        blocked by exhaustion v2, whatever the conviction
CONTROL (per archetype and horizon): every stock-day (every CTRL_STEP-th signal day) in the archetype's required stage, entered at the next open, with that archetype's stop / T1 / trail built from the bars alone.
A signal stands for the FIRST row of a streak: a repeat of the same archetype on the same stock within COOLDOWN sessions is not a new signal.
Reading rule, fixed before the run (the owner's of 11 Dec 02:55 IST): a group has an edge only when its E[R] minus its control's E[R] is above +0.20R, with both halves (split at the median signal day) positive.
E[R] is reported on MATURE trades only: those with at least RUNWAY[horizon] sessions of data after entry (Near 63, Medium 126, Long 252), so a trade is not judged before its horizon has elapsed; trades still open at the
end are marked at the last close. The history is about 2.3 years: Medium is thin and Long cannot be validated; the report says so per group.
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
POPS = ("READY", "HIGH", "STEALTH", "NONE", "EXH")
HORIZONS = ("near", "medium", "long")
nan = float("nan")
NUM = ("ret1", "ret2", "t1_pct", "R1", "R2", "Rb1", "Rb2", "risk_pct", "riskb_pct", "rr_t1", "hold1", "hold2", "open1", "open2", "t1hit", "stop1", "size", "runway", "fprem", "rs", "hidden", "stealth", "mature", "first")


def _stage_ok(arch: str, stg, early: bool) -> bool:
    if stg is None:
        return False
    if arch in ("A", "B", "E"):
        return stg == 2
    if arch == "D":
        return stg in (1, 2)
    return stg == 1 or (stg == 2 and early)


def _trade(b, j: int, pl: dict, mode: str, trigger=None):
    """(entry session, fill, result dict) or (None, None, why)."""
    if mode == "buy_stop":
        k, fill = HZ.buy_stop_fill(b, j, trigger)
        if k is None:
            return None, None, "unfilled"
        conf = bool(np.isfinite(b.relvol[k]) and b.relvol[k] > HZ.READY_VOL)
    else:
        if j + 1 >= b.n or not b.o[j + 1] > 0:
            return None, None, "no_bar"
        k, fill, conf = j + 1, float(b.o[j + 1]), True
    if not (pl["stop"] < fill < pl["t1"]):
        return None, None, "levels"
    r = HZ.simulate_trade(b, k, fill, pl["stop"], pl["t1"], pl["trail"], unconfirmed_close=not conf)
    if r is None:
        return None, None, "levels"
    r["runway"] = b.n - 1 - k
    r["fprem"] = 100.0 * (fill / float(b.o[j + 1]) - 1.0) if j + 1 < b.n else nan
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
    d = {"sym": s, "date": cal[i], "month": int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]), "arch": arch, "horizon": pl["horizon"], "R1": r["R1"], "R2": r["R2"], "kind1": r["kind1"], "kind2": r["kind2"],
         "risk_pct": r["risk_pct"], "riskb_pct": nan if alt is None else alt["risk_pct"], "rr_t1": r["rr_t1"], "hold1": r["hold1"], "hold2": r["hold2"], "open1": r["open1"], "open2": r["open2"],
         "t1hit": r["t1hit"], "stop1": 1.0 if r["kind1"] == "stop" else 0.0, "ret1": r["R1"] * r["risk_pct"], "ret2": r["R2"] * r["risk_pct"], "t1_pct": r["rr_t1"] * r["risk_pct"], "runway": r["runway"], "fprem": r["fprem"],
         "Rb1": nan if alt is None else alt["R1"], "Rb2": nan if alt is None else alt["R2"], "t1_basis": pl["t1_basis"],
         "mature": 1.0 if r["runway"] >= HZ.RUNWAY[pl["horizon"]] else 0.0}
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
    diag = {"rows_seen": 0, "routed": 0, "unfilled": 0, "levels_invalid": 0, "no_plan": 0, "delivery_known_symbols": 0, "by_arch_routed": {a: 0 for a in HZ.ARCHETYPES}, "also": {}, "none_reasons": {}}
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
                diag["by_arch_routed"][rt["archetype"]] += 1
                for a in rt["also"]:
                    diag["also"][f"{rt['archetype']}+{a}"] = diag["also"].get(f"{rt['archetype']}+{a}", 0) + 1
                cv = rt["conviction"]
                pop = "EXH" if rt["exhaustion"]["blocked"] else (("HIGH" if cv["size_r"] >= 1.0 else "STEALTH") if cv["passed"] else "NONE")
                if pop == "NONE":
                    for rs_ in rt["conviction"]["blocked_because"]:
                        kk = f"{rt['archetype']}: {rs_}"
                        diag["none_reasons"][kk] = diag["none_reasons"].get(kk, 0) + 1
                pl = rt["plan"]
                key = (rt["archetype"], pop)
                first = key not in last or i - last[key] >= COOLDOWN
                last[key] = i
                if pl is None:
                    diag["no_plan"] += 1
                else:
                    trig = rt["info"].get("trigger") if rt["entry_mode"] == "buy_stop" else None
                    k, fill, r = _trade(b, j, pl, rt["entry_mode"], trig)
                    if k is None:
                        diag["unfilled" if r == "unfilled" else "levels_invalid"] += 1
                    else:
                        alt = _alt(b, j, rt["archetype"], pl["ref"], rt["info"], rt["entry_mode"], trig) if rt["archetype"] in ("D", "E") else None
                        sig.append(_row(s, i, cal, rt["archetype"], pl, r, alt, {"pop": pop, "first": 1.0 if first else 0.0, "size": (cv["size_r"] if cv["passed"] else 1.0) * rt["sector_regime"]["size_r"], "hidden": 1.0 if rt["hidden_strength"] else 0.0, "stealth": 1.0 if rt["stealth"]["stealth"] else 0.0, "rs": rsv,
                                                                                 "dv_known": 1.0 if dv is not None else 0.0, "entry": rt["entry_mode"]}))
            if (i - start_bar) % ctrl_step == 0 and stg[0] is not None:
                c_ = float(b.c[j])
                for arch in HZ.ARCHETYPES:
                    if not _stage_ok(arch, stg[0], stg[1]):
                        continue
                    pl = HZ.plan(b, j, arch, c_, None)
                    if pl is None:
                        continue
                    k, fill, r = _trade(b, j, pl, "next_open")
                    if k is None:
                        continue
                    alt = _alt(b, j, arch, c_, None, "next_open", None) if arch in ("D", "E") else None
                    con.append(_row(s, i, cal, arch, pl, r, alt, {"pop": "CONTROL", "first": 1.0, "size": 1.0, "hidden": nan, "rs": rsv, "dv_known": nan, "stealth": nan, "entry": "next_open"}))
        if prog and si % 50 == 0:
            prog(f"{si}/{len(syms)} symbols, {len(sig)} signal rows, {len(con)} control rows")
    return {"sig": _arr(sig), "con": _arr(con), "diag": diag, "n_syms": len(syms), "days": days, "cal": cal}


def _arr(rows: list[dict]) -> dict:
    if not rows:
        return {k: np.array([]) for k in ("sym", "date", "month", "arch", "horizon", "pop", "kind1", "kind2", "t1_basis", "entry") + NUM}
    out = {}
    for k in rows[0]:
        v = [r.get(k) for r in rows]
        out[k] = np.array(v, dtype="datetime64[D]") if k == "date" else (np.array(v, dtype=object) if k in ("sym", "arch", "horizon", "pop", "kind1", "kind2", "t1_basis", "entry") else np.array(v, float))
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


def group_block(S: dict, C: dict, ms, mc, mid, models=(1, 2)) -> dict:
    """One group: signals (first of a streak) against its control. ms / mc are boolean masks over the signal / control arrays; the mature filter is applied inside."""
    ms = np.asarray(ms, bool) & (S["first"] == 1.0)
    mat = ms & (S["mature"] == 1.0)
    cmat = np.asarray(mc, bool) & (C["mature"] == 1.0)
    blk = {"signals": int(ms.sum()), "mature": int(mat.sum()), "control_mature": int(cmat.sum()), "symbols": int(len(set(S["sym"][ms].tolist()))), "open_end_pct": _pct(S["open1"][mat]) if mat.any() else None,
           "t1_hit_pct": _pct(S["t1hit"][mat]) if mat.any() else None, "stop_out_pct": _pct(S["stop1"][mat]) if mat.any() else None, "median_stop_distance_pct": _med(S["risk_pct"][mat]),
           "median_rr_to_t1": _med(S["rr_t1"][mat]), "median_t1_distance_pct": _med(S["t1_pct"][mat]),
           "exit_kinds_m1": {k: _pct((S["kind1"][mat] == k).astype(float)) for k in sorted({str(x) for x in S["kind1"][mat].tolist()})} if mat.any() else {}, "median_hold_m1": _med(S["hold1"][mat]), "median_hold_m2": _med(S["hold2"][mat]), "median_fill_premium_pct": _med(S["fprem"][mat]),
           "t1_basis": {k: int((S["t1_basis"][mat] == k).sum()) for k in sorted({str(x) for x in S["t1_basis"][mat].tolist()})} if mat.any() else {}, "hidden_strength_pct": _pct(S["hidden"][mat]) if mat.any() else None, "stealth_accumulation_pct": _pct(S["stealth"][mat]) if mat.any() else None,
           "delivery_known_pct": _pct(S["dv_known"][mat]) if mat.any() and "dv_known" in S else None}
    for m in models:
        y, yc = S[f"R{m}"], C[f"R{m}"]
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
        blk["buffer_0p5_atr"] = {f"M{m}": SS.mean_ci(S[f"Rb{m}"][mat], S["month"][mat])["mean"] for m in models}
        blk["buffer_0p5_atr"]["median_stop_distance_pct"] = _med(S["riskb_pct"][mat])
    return blk


def study(A: dict, mid) -> dict:
    S, C = A["sig"], A["con"]
    out = {"split_date": str(mid), "populations": {}}
    for pop in POPS:
        mp = np.isin(S["pop"], ["HIGH", "STEALTH"]) if pop == "READY" else (S["pop"] == pop)
        pb = {"ALL": group_block(S, C, mp, np.ones(len(C["arch"]), bool), mid), "by_archetype": {}, "by_horizon": {}, "by_archetype_horizon": {}}
        for a in HZ.ARCHETYPES:
            pb["by_archetype"][a] = group_block(S, C, mp & (S["arch"] == a), C["arch"] == a, mid)
            for h in HORIZONS:
                ms, mc = mp & (S["arch"] == a) & (S["horizon"] == h), (C["arch"] == a) & (C["horizon"] == h)
                if (ms & (S["first"] == 1.0)).any():
                    pb["by_archetype_horizon"][f"{a}|{h}"] = group_block(S, C, ms, mc, mid)
        for h in HORIZONS:
            pb["by_horizon"][h] = group_block(S, C, mp & (S["horizon"] == h), C["horizon"] == h, mid)
        out["populations"][pop] = pb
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


def _g(blk: dict) -> list[str]:
    if not blk or not blk.get("signals"):
        return ["    no signals"]
    L = [f"    signals {blk['signals']} ({blk['symbols']} symbols), mature {blk['mature']}, control mature {blk['control_mature']}; stopped {blk['stop_out_pct']}%, T1 reached {blk['t1_hit_pct']}%, still open at data end {blk['open_end_pct']}%; "
         f"median stop distance {blk['median_stop_distance_pct']}%, median reward:risk to T1 {blk['median_rr_to_t1']} (T1 {blk['median_t1_distance_pct']}% away), exits M1 {blk['exit_kinds_m1']}, median hold M1 {blk['median_hold_m1']} / M2 {blk['median_hold_m2']} sessions"]
    for m, nm in ((1, "Model 1 full exit at T1"), (2, "Model 2 half at T1, half trailed")):
        x = blk.get(f"M{m}")
        if not x:
            continue
        L.append(f"    {nm}: E[R] {_e(x)}, mean return {x['mean_return_pct']}% per trade, win {x['win_pct']}%, control {x['control_E_R']}, minus control {_d(x)}; size-weighted E[R] {x['size_weighted_E_R']}")
    if "buffer_0p5_atr" in blk:
        b = blk["buffer_0p5_atr"]
        L.append(f"    with a 0.5 ATR buffer under the stop (anti-hunt sensitivity, stop distance {b['median_stop_distance_pct']}%): Model 1 E[R] {b['M1']}, Model 2 {b['M2']}")
    return L


def render(d: dict) -> str:
    L = ["# 5-archetype / 3-horizon study (11 Dec 2026): measurement only, nothing live changed", "",
         f"Signal days {d['span']['first_signal_day']} to {d['span']['last_signal_day']}, {d['span']['symbols']} symbols; {d['signal_rows']:,} routed trade rows, {d['control_rows']:,} control rows (every {d['ctrl_step']}rd signal day); split at {d['split_date']}.",
         f"Router diagnostics: {json.dumps(d['diag'], default=str)}",
         "Reading rule (fixed before the run): E[R] minus the control's above +0.20R with both halves positive. E[R] on mature trades only (runway: Near 63, Medium 126, Long 252 sessions after entry). A signal is the first row of a streak (10-session cooldown)."]
    names = {"A": "A Breakout", "B": "B Pullback", "C": "C Wyckoff accumulation", "D": "D Episodic pivot", "E": "E Pocket pivot"}
    for pop, title in (("READY", "READY: HIGH (1.0R) and STEALTH (0.5R) conviction together, not exhausted (the would-be signals; size-weighted E[R] shown)"), ("HIGH", "HIGH conviction (1.0R): delivery, OBV high or promoter up"),
                       ("STEALTH", "STEALTH conviction (0.5R): a good setup without the footprint"), ("NONE", "NO conviction (0R, watchlist only): retail trap, or B / C requirement not met"), ("EXH", "EXH: blocked by exhaustion v2 (VSA upthrust or volume climax)")):
        pb = d["populations"][pop]
        L += ["", f"## {title}", "", "All archetypes:"] + _g(pb["ALL"])
        L += ["", "By archetype:"]
        for a in HZ.ARCHETYPES:
            L += [f"  {names[a]}"] + _g(pb["by_archetype"][a])
        L += ["", "By horizon:"]
        for h in HORIZONS:
            L += [f"  {HZ.HLABEL[h]}"] + _g(pb["by_horizon"][h])
        L += ["", "By archetype and horizon:"]
        for k, v in pb["by_archetype_horizon"].items():
            a, h = k.split("|")
            L += [f"  {names[a]} / {HZ.HLABEL[h]}"] + _g(v)
    L += ["", "Limits: the history is about 2.3 years, so Medium (3-12 months) is thin and Long (1-3+ years) cannot be validated here; the 15-minute-high trigger for D and the earnings / news catalyst cannot be tested on daily bars; "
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

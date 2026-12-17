"""
surge_v3c_replay.py — VALIDATION OF v3 AS A WHOLE, offline (owner's order of 17 Dec 2026 17:25 IST, item 3). Research only: NOTHING live imports this module.

For each report day the PRODUCTION `surge_report.compute` runs on the data as of that day with SURGE_V3C=shadow, so the v3 records are exactly what the live shadow would log. Every surfaced row is
then simulated with the harness (daily bars, costs STT 0.1% each side, DP Rs 15.34 per sell day, GST 18%, slippage 0.10% / 0.20% under Rs 10 crore turnover = H.IndianDelivery("owner")) under:
    v2          the live plan (live levels at the fill, the horizon cap applied at the fill, exit variant A: half at T1, the rest on the ladder), the baseline of the whole study
    nocap       the live levels WITHOUT the cap at the fill (isolates what the cap removes)
    k0.5..k2.0  Layer 13's stop minus k ATR, no cap (the calibration of the per-desk buffer)
    tag_stop    the setup tag's stop (the owner's 17 Dec buffers) with Layer 13's targets
    tag_full    the tag's stop and the tag's own T1 / T2
    wider       the lower of the tag stop and Layer 13 - k_desk ATR
    v3          the shipped plan (`surge_v3c.plan_v3`) with the stage rule's tighter T1
    v3_nostage  the same without the tighter T1
and matched PLACEBO controls (same date, industry, ATR and turnover quintile, not a surfaced row) are simulated with the v3 trade's stop distance in ATR and its T1 / T2 in R, entering on the next
open, the same exit policy and the same costs. The row's v3 record (size, regime, stage rule, thirds, arming, features, Layer 6) is kept for the per-desk / regime / tier / year tables.
ENTRY MECHANICS ARE HELD AT THE LIVE RULE (the trigger and its fill): every entry variant failed in the Phase 2 study, so v3's archetype entry is read as the tag's reference price only.
HONEST LIMITS: the universe is today's 533 symbols (no delisted names, survivorship); fundamentals / shareholding are thin before 2023; rows overlap across days (intervals are month-block
bootstraps); the live row set (switches as live) is what v3 re-sizes and re-levels, so rows v3 would ADD are not here; rows the live cap rejects are not simulated.
"""
from __future__ import annotations

import os
import pickle
import sys
import time
import zlib

import numpy as np

os.environ["SURGE_V3C"] = "shadow"
os.environ.setdefault("SURGE_V3_LEVELS", "off")
import e2_features as F
import surge_harness as H
import surge_report as R
import surge_sq_study as SQ
import surge_v3_csv as CV
import surge_v3_minibt as MB
import surge_v3c as V

K_GRID = (0.5, 1.0, 1.5, 2.0)
N_CONTROLS = 2


def _trig(row: dict, j: int) -> dict:
    trig = dict(row.get("trigger") or {"status": "watchlist"})
    trig.setdefault("status", row.get("status") or "watchlist")
    if "bar" not in trig and trig.get("sessions_ago") is not None:
        trig["bar"] = j - int(trig["sessions_ago"])
    return trig


def signal_with(row: dict, b, as_of, hn: str, fn):
    """The row's signal (the live entry mechanics) whose levels at the fill are fn(entry, base_levels) with the horizon cap NOT applied. fn returns a levels dict or None."""
    sg = H.signal_from_row(row, b, as_of, hn, recompute=False)
    if sg is None:
        return None
    j = sg.idx
    trig = _trig(row, j)

    def levels_fn(entry, _b=b, _j=j, _hn=hn, _t=trig, _fn=fn):
        lv, _info = R.levels_for(_b, _j, entry, _hn, _t)
        if lv is None:
            return None, "no_levels_at_new_entry"
        base = {"stop": lv["stop_price"], "t1": lv["t1_price"], "t2": lv["t2_price"], "time_stop_sessions": lv.get("time_stop_sessions")}
        out = _fn(entry, base) if _fn is not None else base
        return out if out else (None, "variant_invalid")
    sg.levels_fn = levels_fn
    return SQ.memo_levels(sg)


def _sane(entry, stop, t1, t2, lv):
    """A tag's targets are used only when they sit above the fill (T1) and in order (T2 above T1); otherwise Layer 13's."""
    t1 = t1 if (t1 is not None and t1 > entry) else lv["t1"]
    t2 = t2 if (t2 is not None and t2 > t1) else (lv["t2"] if lv["t2"] > t1 else t1 + 0.5 * (t1 - entry))
    return t1, t2


def variants(rec: dict, atr: float) -> dict:
    """name -> fn(entry, base_levels) for one row's v3 record."""
    plan = rec.get("plan") or {}
    desk = rec.get("desk") or "trend"
    kd = V.STOP_K[desk]
    stop_tag = plan.get("stop_tag")
    src = str(plan.get("source") or "")
    sr = rec.get("stage_rule") or {}
    scale = sr.get("target_scale", 1.0)

    def ks(k):
        return lambda e, lv: {**lv, "stop": lv["stop"] - k * atr}

    def tag_stop(e, lv):
        return {**lv, "stop": stop_tag if stop_tag is not None else lv["stop"] - kd * atr}

    def tag_full(e, lv):
        if stop_tag is None:
            return {**lv, "stop": lv["stop"] - kd * atr}
        t1, t2 = _sane(e, stop_tag, plan.get("v3_t1") if src.startswith("tag") else None, plan.get("v3_t2") if src.startswith("tag") else None, lv)
        return {**lv, "stop": stop_tag, "t1": t1, "t2": t2}

    def wider(e, lv):
        s1 = lv["stop"] - kd * atr
        return {**lv, "stop": min(s1, stop_tag) if stop_tag is not None else s1}

    def v3(e, lv, staged=True):
        if src.startswith("tag"):
            t1, t2 = _sane(e, plan["v3_stop"], plan.get("v3_t1"), plan.get("v3_t2"), lv)
            out = {**lv, "stop": plan["v3_stop"], "t1": t1, "t2": t2}
        else:
            out = {**lv, "stop": lv["stop"] - kd * atr}
        if staged and scale != 1.0:
            out["t1"] = e + scale * (out["t1"] - e)
            if out["t2"] <= out["t1"]:
                out["t2"] = out["t1"] + 0.5 * (out["t1"] - e)
        return out

    v = {"nocap": None, **{f"k{k}": ks(k) for k in K_GRID}, "tag_stop": tag_stop, "tag_full": tag_full, "wider": wider, "v3": v3, "v3_nostage": lambda e, lv: v3(e, lv, False)}
    return v


# ---------------------------------------------------------------------------------------------- the placebo controls
def universe_attrs(full_bars: dict, industry: dict, as_of) -> dict:
    d64 = np.datetime64(as_of, "D")
    out = {}
    for s, b in full_bars.items():
        if b is None:
            continue
        j = int(np.searchsorted(b.date, d64, side="right")) - 1
        if j < 260 or j + 2 >= b.n or not np.isfinite(b.atr_pct[j]):
            continue
        if (d64 - b.date[j]).astype(int) > 5:
            continue
        out[s] = {"j": j, "atr_pct": float(b.atr_pct[j]), "liq": H.turnover_cr(b, j), "ind": industry.get(s)}
    return out


def _q(vals: list, x: float, n: int = 5) -> int:
    e = np.nanpercentile(vals, np.linspace(0, 100, n + 1)[1:-1])
    return int(np.searchsorted(e, x))


def pick_controls(attrs: dict, surfaced: set, sym: str, day: str, k: int = N_CONTROLS) -> list:
    """k controls matched on date, industry, ATR% quintile and turnover quintile (relaxed in that order when no match), never a surfaced row. Deterministic in (day, symbol)."""
    me = attrs.get(sym)
    if me is None or me["liq"] is None:
        return []
    atrs = [a["atr_pct"] for a in attrs.values()]
    liqs = [a["liq"] for a in attrs.values() if a["liq"] is not None]
    qa, ql = _q(atrs, me["atr_pct"]), _q(liqs, me["liq"])
    pool = [(s, a) for s, a in attrs.items() if s not in surfaced and a["liq"] is not None]
    rng = np.random.default_rng(zlib.crc32(f"{day}|{sym}".encode()))
    for level in range(4):
        cand = [s for s, a in pool if (level >= 3 or a["ind"] == me["ind"] or me["ind"] is None) and (level >= 2 or _q(atrs, a["atr_pct"]) == qa) and (level >= 1 or _q(liqs, a["liq"]) == ql)]
        if len(cand) >= k:
            return [cand[i] for i in rng.choice(len(cand), k, replace=False)] + [level]
    return []


def control_trade(b, j: int, as_of, hn: str, m_atr: float, r1: float, r2: float, ts, cost):
    """A placebo on the next open: the stop m_atr x the control's own ATR below the fill, T1 / T2 at r1 / r2 R, the same exit policy and costs."""
    atr = float(b.atr14[j])
    if not np.isfinite(atr) or atr <= 0:
        return None

    def levels_fn(entry, _m=m_atr, _a=atr, _r1=r1, _r2=r2, _ts=ts):
        d = _m * _a
        return {"stop": entry - d, "t1": entry + _r1 * d, "t2": entry + _r2 * d, "time_stop_sessions": _ts}
    sg = H.Signal(b.symbol, j, b.date[j], float(b.c[j]) - m_atr * atr, entry_stop=None, t1=float(b.c[j]) + r1 * m_atr * atr, t2=float(b.c[j]) + r2 * m_atr * atr, horizon=hn, liq_cr=H.turnover_cr(b, j), levels_fn=levels_fn,
                  detector="placebo")
    return SQ.pack(H.simulate(b, sg, H.SurgeL13Policy.variant("A"), cost))


# ---------------------------------------------------------------------------------------------- one report day
def process_day(cx, full_bars: dict, industry: dict, cost, as_of_label=None) -> list:
    V.begin()
    out = R.compute(cx)
    as_of = out["as_of"]
    day = str(as_of)[:10]
    recs_v3 = dict(V.COLLECT)
    rows = {(hn, r["symbol"]): r for hn, hz in out["horizons"].items() for r in hz["ready"] + hz["watchlist"]}
    surfaced = {s for (_hn, s) in rows}
    attrs = universe_attrs(full_bars, industry, as_of)
    pol = H.SurgeL13Policy.variant("A")
    recs = []
    for (hn, sym), row in rows.items():
        b = full_bars.get(sym)
        v3r = recs_v3.get((hn, sym, "row"))
        if b is None or v3r is None:
            continue
        try:
            sg0 = H.signal_from_row(row, b, as_of, hn)
            if sg0 is None:
                continue
            j = sg0.idx
            atr = float(b.atr14[j])
            rec = {"day": day, "symbol": sym, "horizon": hn, "status": row.get("status"), "tier": row.get("tier"), "score": row.get("score"), "trigger_type": row.get("trigger_type"), "setup_state": row.get("setup_state"),
                   "stage": row.get("stage"), "liq_cr": sg0.liq_cr, "atr_pct": float(b.atr_pct[j]), "ind": industry.get(sym), "live_size_r": row.get("size_multiple"), "entry_price": row.get("entry_price"),
                   "risk_pct": row.get("risk_pct"), "j": j, "v3": {k: v3r.get(k) for k in ("primary_tag", "tags", "desk", "class", "plan", "cap", "regime", "stage_rule", "alloc", "v3_size_r", "v3_size_r_alt_riskoff", "l6",
                                                                                                "arm", "conf", "features", "card_text")}}
            vs = V.vsa_defer(b, j)                                                                      # the re-arm reads bars AFTER the report day: the replay's measurement only
            rec["v3"]["vsa"] = vs
            e0 = min(b.n - 1, j + 20)
            rec["fwd20"] = float(b.c[e0] / b.c[j] - 1.0) if e0 > j else None
            tr0 = H.simulate(b, SQ.memo_levels(sg0), pol, cost)
            rec["base"] = SQ.pack(tr0)                                                                  # v2: the live plan, cap at the fill
            fns = variants(v3r, atr)
            rec["var"], rec["var_levels"] = {}, {}
            for name, fn in fns.items():
                sg = signal_with(row, b, as_of, hn, fn)
                tr = H.simulate(b, sg, pol, cost)
                rec["var"][name] = SQ.pack(tr)
                if name == "v3" and not tr.skipped:
                    rec["var_levels"][name] = {k: tr.levels.get(k) for k in ("stop", "t1", "t2", "ts")}
            rec["ctrl2"] = []                                                                           # placebo controls for the v2 geometry (the same matching, the v2 stop distance and targets)
            tb = rec["base"]
            if tb[2] and tr0.levels.get("t1") and tb[10] > tb[11] and np.isfinite(atr) and atr > 0:
                d0 = tb[10] - tb[11]
                pc0 = pick_controls(attrs, surfaced, sym, day)
                if pc0:
                    for cs in pc0[:-1]:
                        rec["ctrl2"].append((cs, control_trade(full_bars[cs], attrs[cs]["j"], as_of, hn, d0 / atr, (tr0.levels["t1"] - tb[10]) / d0, (tr0.levels["t2"] - tb[10]) / d0, tr0.levels.get("ts"), cost)))
            t = rec["var"]["v3"]
            lv = rec["var_levels"].get("v3")
            rec["ctrl"] = []
            if t[2] and lv and lv.get("t1") and lv.get("stop") and t[10] > t[11] and (v3r.get("v3_size_r") or 0) > 0 and np.isfinite(atr) and atr > 0:
                d = t[10] - t[11]
                m_atr, r1, r2 = d / atr, (lv["t1"] - t[10]) / d, (lv["t2"] - t[10]) / d
                pc = pick_controls(attrs, surfaced, sym, day)
                if pc:
                    rec["ctrl_level"] = pc[-1]
                    for cs in pc[:-1]:
                        cb = full_bars[cs]
                        rec["ctrl"].append((cs, control_trade(cb, attrs[cs]["j"], as_of, hn, m_atr, r1, r2, lv.get("ts"), cost)))
        except Exception as exc:                                                                         # noqa: BLE001
            rec = {"error": f"{type(exc).__name__}: {exc}", "symbol": sym, "day": day, "horizon": hn}
        recs.append(rec)
    return recs


def collect_chunk(ctx_dir: str, dates: list, out_path: str, progress_every: int = 10) -> int:
    ctx = CV.load_ctx(ctx_dir)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    industry = dict(getattr(ctx.data, "industry", {}) or {})
    cost = H.IndianDelivery("owner")
    recs, t0 = [], time.time()
    for di, d in enumerate(dates):
        recs += process_day(MB.ctx_at(ctx, d), full_bars, industry, cost)
        if (di + 1) % progress_every == 0:
            print(f"[{os.path.basename(out_path)}] {di + 1}/{len(dates)} dates, {len(recs)} rows, {time.time() - t0:.0f}s", flush=True)
            with open(out_path + ".part", "wb") as f:
                pickle.dump(recs, f)
    with open(out_path, "wb") as f:
        pickle.dump(recs, f)
    return len(recs)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--start", default="2019-12-02")
    ap.add_argument("--end", default="2026-12-14")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    ds = SQ.report_dates(a.dir, a.start, a.end, a.stride)[a.part::a.parts]
    if a.limit:
        ds = ds[:a.limit]
    print("dates", len(ds), flush=True)
    print("rows", collect_chunk(a.dir, ds, a.out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

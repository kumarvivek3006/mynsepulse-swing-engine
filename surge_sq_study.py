"""
surge_sq_study.py — PHASE 2 SIGNAL-QUALITY DIAGNOSIS on the extended history (offline, read-only; NOTHING live imports this module).

Owner's order of 17 Dec 2026 14:37 IST. Event-driven mini-backtests of the live Surge rows (switches off = the 79e24f4 row set, as surge_v3_minibt) and of the Event desk, on the extended price
history (2018-12-17 .. 2026-12-16, 533 symbols; fundamentals / shareholding / delivery are thin before 2023, so layers that need them are measured only where they exist).

  collect_chunk(dates)   one worker: for each report day, every surfaced row (ready + watchlist, three horizons) is simulated under the baseline and under every variant of sections A (entry),
                         B (stop width), C (targets / exits / ladder / time stop); the row's layer readings are kept for section D. Returns compact records.
  event_desk(ctx)        section E: the 11 Dec Event desk (gap > 4% on > 5x volume, close above the 20-session high, buy-stop over the gap-day high) re-run with the baseline cost profile.
  main(...)              CLI: collect | event | all. Writes pickles under --out.

COSTS (the order): STT 0.1% on each side, DP Rs 15.34 per sell day, GST 18% on DP, slippage 0.10% (0.20% when the 20-day median turnover is under Rs 10 crore) = H.IndianDelivery("owner").
FILL RULES on daily bars (as the harness): a buy-stop fills at max(trigger, open); stop first when stop and target sit in one bar; a stop below the open fills at the open (gap).
SPLIT: selection half report days <= 2023-06-30, confirmation half >= 2023-08-01 (the 20-session embargo is the July gap). The rule: a variant is a finding only when it has the same sign in both halves.
HONEST LIMITS: rows overlap across days (intervals are month-block bootstraps, wider than trade-level); survivorship (today's universe, no delisted names); fundamentals / shareholding are sparse before
2023 so quality / smart-money layers are partly blind there; T2 / T1-extension variants are the multiples named in each variant's label, not a re-derived structure.
"""
from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np

import e2_features as F
import surge_harness as H
import surge_l10 as L10
import surge_l11 as L11
import surge_report as R
import surge_taxonomy as TX
import surge_v3_csv as CV
import surge_v3_minibt as MB

SPLIT_SEL_END = "2023-06-30"
SPLIT_CONF_START = "2023-08-01"
WINDOW = 5                                    # sessions a re-timed entry may take (the live buy-stop rests 5 sessions when armed)


# ---------------------------------------------------------------------------------------------- policies
class LadderPolicy(H.SurgeL13Policy):
    """SurgeL13Policy with its own R-ladder. Rung = (R, kind, spec): kind be_half | trail | lock15; spec for a trail: int N = N-day EMA, "swingN" = lowest low of the last N bars,
    "smaN" = N-day simple average (150 = the 30-week stand-in)."""

    def __init__(self, ladder=None, partials=None, time_stop_r=1.0, max_hold_mult=1.5, time_stop=None, name="ladder", flat_at_ts=False, after_t1=None):
        super().__init__(partials=partials, time_stop_r=time_stop_r, max_hold_mult=max_hold_mult, time_stop=time_stop)
        self.ladder = tuple(ladder if ladder is not None else H.LADDER)
        self.name = name
        self.flat_at_ts = flat_at_ts
        self.after_t1 = after_t1                                   # trail spec armed on the bar T1 is reached (the stop then trails from the next bar)

    def sells(self, st, b, t, entry, R_, tg, tr):
        out = []
        for key, frac in self.partials:
            if key not in st["done"] and b.h[t] >= tg[key]:
                out.append((max(tg[key], float(b.o[t])), frac, key.upper()))
                st["done"].add(key)
        pending = None
        if self.after_t1 is not None and "t1" in st["done"] and st["trail"] is None:
            st["trail"], st["armed"] = self.after_t1, True
        while st["rungs"] < len(self.ladder) and b.h[t] >= entry + self.ladder[st["rungs"]][0] * R_:
            r, kind, span = self.ladder[st["rungs"]]
            st["rungs"] += 1
            st["armed"] = True
            if kind == "be_half":
                pending = max(pending or 0.0, entry + 0.5 * R_)
            elif kind == "trail":
                st["trail"] = span
            else:
                pending = max(pending or 0.0, entry + 15.0 * R_)
                st["trail"] = span
        return out, pending

    def next_stop(self, st, b, t, entry, R_, stop_now, pending, hh_close):
        if pending is not None:
            stop_now = max(stop_now, pending)
        sp = st["trail"]
        if sp is not None:
            if isinstance(sp, str) and sp.startswith("swing"):
                n = int(sp[5:] or 5)
                v = float(np.min(b.l[max(0, t - n + 1):t + 1]))
            elif isinstance(sp, str) and sp.startswith("sma"):
                n = int(sp[3:])
                v = float(np.mean(b.c[t - n + 1:t + 1])) if t >= n - 1 else np.nan
            else:
                v = float(H._ema_cached(b, int(sp))[t])
            if np.isfinite(v):
                stop_now = max(stop_now, v)
        return stop_now

    def time_stop(self, st, k, b, t, entry, R_, extra):
        if self.flat_at_ts:
            return k == extra["ts"]
        return k == extra["ts"] and b.c[t] < entry + self.time_stop_r * R_


def swing_or_20(spec="swing5"):
    """TRAIL_3R as 'swing low or 20-EMA, whichever is higher' is built as two trails by next_stop of the max; implemented as the swing trail here (the 20-EMA rung is the base)."""
    return spec


BASE_LADDER = tuple(H.LADDER)


def ladder_with(i: int, new: tuple) -> tuple:
    L = list(BASE_LADDER)
    L[i] = new
    return tuple(L)


# ---------------------------------------------------------------------------------------------- level wrappers
def memo_levels(sg):
    """Cache the recomputed levels per entry price (many variants share a fill)."""
    fn, cache = sg.levels_fn, {}

    def f(entry, _fn=fn, _c=cache):
        k = round(float(entry), 4)
        if k not in _c:
            _c[k] = _fn(entry)
        return _c[k]
    sg.levels_fn = f
    return sg


def with_levels(sg, tweak):
    """A copy of the signal whose levels are tweak(entry, base_levels) (None -> invalid)."""
    import copy
    s2 = copy.copy(sg)
    base = sg.levels_fn

    def f(entry, _b=base, _t=tweak):
        lv = _b(entry)
        if not isinstance(lv, dict):
            return lv
        out = _t(entry, dict(lv))
        return out if out is not None else (None, "tweak_invalid")
    s2.levels_fn = f
    return s2


# ---------------------------------------------------------------------------------------------- entry-timing fills (section A)
def _ema10(b):
    return H._ema_cached(b, 10)


def fill_next_open(b, sig, sbp):
    e = sig.idx + 1
    return (e, float(b.o[e]), "next_open") if e < b.n else (None, None, "no_next_bar")


def fill_delay1(b, sig, sbp):
    e = sig.idx + 2
    return (e, float(b.o[e]), "delay1") if e < b.n else (None, None, "no_next_bar")


def _ref_level(sig, b):
    return float(sig.entry_stop) if sig.entry_stop is not None else float(b.c[sig.idx])


def fill_pb10(b, sig, sbp):
    """Pullback to the 10-EMA and a reclaim: first bar in the window whose low touches the 10-EMA and whose close is back above it; enter at the next open."""
    em = _ema10(b)
    for t in range(sig.idx + 1, min(sig.idx + 1 + WINDOW, b.n - 1)):
        if np.isfinite(em[t]) and b.l[t] <= em[t] < b.c[t]:
            return t + 1, float(b.o[t + 1]), "pb10_reclaim"
    return None, None, "never_triggered"


def fill_close_confirm(b, sig, sbp):
    """Enter at the next open after the first close at or above the reference (trigger) level inside the window."""
    lvl = _ref_level(sig, b)
    for t in range(sig.idx + 1, min(sig.idx + 1 + WINDOW, b.n - 1)):
        if b.c[t] >= lvl:
            return t + 1, float(b.o[t + 1]), "close_confirm"
    return None, None, "never_triggered"


def fill_pb_atr(b, sig, sbp, frac=0.5):
    """Buy limit half an ATR under the reference level, resting the window; a gap through the limit fills at the open."""
    atr = float(b.atr14[sig.idx])
    if not np.isfinite(atr):
        return None, None, "no_atr"
    lvl = _ref_level(sig, b) - frac * atr
    for t in range(sig.idx + 1, min(sig.idx + 1 + WINDOW, b.n)):
        if b.l[t] <= lvl:
            return t, min(lvl, float(b.o[t])), "pb_atr"
    return None, None, "never_triggered"


ENTRY_MODES = {"actual": None, "next_open": fill_next_open, "delay1": fill_delay1, "pb10ema": fill_pb10, "close_confirm": fill_close_confirm, "pb_0.5atr": fill_pb_atr}


def sim(b, sg, policy, cost, fill=None):
    """H.simulate with an optional replacement fill rule."""
    if fill is None:
        return H.simulate(b, sg, policy, cost)
    orig = H._find_fill
    H._find_fill = fill
    try:
        return H.simulate(b, sg, policy, cost)
    finally:
        H._find_fill = orig


def pack(tr):
    """Compact result: (net R, gross R, filled, reason, bars, entry_idx, mfe_r, mae_r, risk_frac, hit_t1, entry, stop0, exit_idx)."""
    if tr.skipped:
        return (None, None, 0, tr.skipped, 0, -1, 0.0, 0.0, 0.0, 0, 0.0, 0.0, -1)
    t1 = int(any(x[3] == "T1" for x in tr.exits))
    return (float(tr.r), float(tr.r_gross), 1, tr.reason, int(tr.bars), int(tr.entry_idx), float(tr.mfe_r), float(tr.mae_r), float(tr.risk_frac), t1, float(tr.entry), float(tr.stop0), int(tr.exit_idx))


# ---------------------------------------------------------------------------------------------- variants
def exit_variants():
    """name -> (policy, levels tweak or None). Base = partial variant A (50% T1 + 50% trail), time stop 1.5x, the harness ladder."""
    V = {}
    V["base_A"] = (H.SurgeL13Policy.variant("A"), None)
    V["exit_B_50T1_25T2_25trail"] = (H.SurgeL13Policy.variant("B"), None)
    V["exit_C_50T2_50trail"] = (H.SurgeL13Policy.variant("C"), None)
    for m in (1.272, 1.618, 2.0):                                                         # T2 at m x the entry->T1 distance (approximation of the Fibonacci extension of the first leg)
        V[f"T2_{m}x_B"] = (H.SurgeL13Policy.variant("B"), (lambda e, lv, m=m: {**lv, "t2": max(lv["t1"] * 1.0000001, e + m * (lv["t1"] - e))}))
    for k in (1.5, 2.0, 3.0):                                                             # TARGET_EXTENSION: T1 (and T2) distances scaled by k; k = 1 is the base
        V[f"t1_ext_{k}x"] = (H.SurgeL13Policy.variant("A"), (lambda e, lv, k=k: {**lv, "t1": e + k * (lv["t1"] - e), "t2": max(e + k * (lv["t1"] - e) * 1.0001, e + k * (lv["t2"] - e))}))
    V["trail3R_20ema"] = (LadderPolicy(ladder_with(1, (3.0, "trail", 20)), name="l20"), None)           # = base ladder, kept as an explicit control
    V["trail3R_swing5"] = (LadderPolicy(ladder_with(1, (3.0, "trail", "swing5")), name="lsw"), None)
    V["trail3R_swing10"] = (LadderPolicy(ladder_with(1, (3.0, "trail", "swing10")), name="lsw10"), None)
    V["trail10R_5ema"] = (LadderPolicy(ladder_with(3, (10.0, "trail", 5)), name="l5"), None)
    V["trail10R_8ema"] = (LadderPolicy(ladder_with(3, (10.0, "trail", 8)), name="l8"), None)
    V["trail20R_30wma"] = (LadderPolicy(ladder_with(4, (20.0, "trail", "sma150")), name="l30w"), None)
    V["trail20R_lock15_8ema"] = (LadderPolicy(ladder_with(4, (20.0, "lock15", 8)), name="l15"), None)
    V["trail_after_T1_10ema"] = (LadderPolicy(name="a10", after_t1=10), None)                 # trail armed when T1 fills; the ladder rungs still apply above it
    V["trail_after_T1_20ema"] = (LadderPolicy(name="a20", after_t1=20), None)
    V["trail_after_T1_swing5"] = (LadderPolicy(name="asw", after_t1="swing5"), None)
    V["time_stop_1.5x"] = (H.SurgeL13Policy.variant("A", max_hold_mult=1.5), None)
    V["time_stop_2.0x"] = (H.SurgeL13Policy.variant("A", max_hold_mult=2.0), None)
    V["time_stop_1.0x"] = (H.SurgeL13Policy.variant("A", max_hold_mult=1.0), None)
    return V


STOP_BUFFERS = (0.25, 0.5, 0.75, 1.0, 1.5)


def process_row(b, row, hn, as_of, cost, EV, ix):
    """All simulations of one surfaced row. Returns the record or None."""
    sg = H.signal_from_row(row, b, as_of, hn)
    if sg is None or sg.levels_fn is None:
        return None
    memo_levels(sg)
    rec = {"day": str(as_of)[:10], "symbol": row["symbol"], "horizon": hn, "status": row.get("status"), "trigger_type": row.get("trigger_type"), "setup_state": row.get("setup_state"),
           "tier": row.get("tier"), "score": row.get("score"), "j": int(sg.idx), "liq_cr": sg.liq_cr, "entry_price": row.get("entry_price"), "stop_price": row.get("stop_price"),
           "t1_price": row.get("t1_price"), "rr_to_t1": row.get("rr_to_t1"), "risk_pct": row.get("risk_pct"), "ext_pct": row.get("extension_pct"), "ssb": row.get("sessions_since_breakout"),
           "atr14": row.get("atr14"), "sector": row.get("sector_name"), "stage": row.get("stage"), "rsi": row.get("rsi_14"), "range_pos": row.get("range_position_52w"),
           "arming_met": row.get("arming_criteria_met"), "trigger_relvol": (row.get("trigger") or {}).get("relvol"), "range_band": row.get("range_band")}
    lb = row.get("layer_breakdown") or {}
    rec["layers"] = {n: (v or {}).get("score") for n, v in lb.items()}
    pol_a = H.SurgeL13Policy.variant("A")
    # ---- baseline + section A (entry timing), exits = base A
    rec["entry"] = {}
    for name, fn in ENTRY_MODES.items():
        rec["entry"][name] = pack(sim(b, sg, pol_a, cost, fn))
    base = rec["entry"]["actual"]
    rec["base"] = base
    # ---- the primary-tag taxonomy and the Layer 10 / 11 readings (section D); computed on the bars as of the report day
    j = sg.idx
    try:
        a10 = L10.assess(b, j, ix)
        a11 = L11.assess(b, j, row.get("entry_price"))
        rec["l10"], rec["l11"], rec["obv_agree"] = a10["score"], a11["score"], a10["detail"].get("obv_agreement")
        rec["l10_parts"], rec["l11_parts"] = a10["parts"], a11["parts"]
    except Exception:                                              # noqa: BLE001
        rec["l10"] = rec["l11"] = rec["obv_agree"] = None
    try:
        rs_pct = (lb.get("rs") or {}).get("score")
        tax = TX.assess(b, j, hn, R.RISK_CAP, rs_pct=rs_pct)
        rec["tags"] = [t["tag"] for t in tax["tags"]]
        rec["primary_tag"] = tax["primary"]
    except Exception:                                              # noqa: BLE001
        rec["tags"], rec["primary_tag"] = [], None
    rec["relvol20"] = float(b.relvol20[j]) if np.isfinite(b.relvol20[j]) else None
    if base[2] == 0:                                                # unfilled under the live rule: stop-width and exit variants are measured on filled rows only
        rec["stopbuf"], rec["exitv"] = {}, {}
        return rec
    # ---- section B: stop width (levels' stop lowered by k x ATR14 at the report day), same fill, same exits
    atr = float(b.atr14[j])
    rec["stopbuf"] = {}
    if np.isfinite(atr):
        for k in STOP_BUFFERS:
            sgk = with_levels(sg, lambda e, lv, k=k: {**lv, "stop": lv["stop"] - k * atr})
            rec["stopbuf"][k] = pack(H.simulate(b, sgk, pol_a, cost))
    # ---- section C: exits, targets, ladder, time stop
    rec["exitv"] = {}
    for name, (pol, tweak) in EV.items():
        sgv = sg if tweak is None else with_levels(sg, tweak)
        tr = H.simulate(b, sgv, pol, cost)
        rec["exitv"][name] = pack(tr)
    # ---- the path facts for the stop attribution and the capture ratio (baseline fill)
    e = base[5]
    ts = int(row.get("time_stop_sessions") or H.TIME_STOP_DEFAULT.get(hn, 40))
    hi = min(b.n - 1, e + ts)
    rec["path"] = {"e": e, "hi_max": float(np.max(b.h[e:hi + 1])), "close_after": [float(x) for x in b.c[e:min(b.n, e + ts + 13)]], "ts": ts}
    return rec


# ---------------------------------------------------------------------------------------------- collection
def collect_chunk(ctx_dir: str, dates: list, out_path: str, progress_every: int = 20) -> int:
    ctx = CV.load_ctx(ctx_dir)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    ix = ctx.data.index_close
    cost = H.IndianDelivery("owner")
    EV = exit_variants()
    recs, t0 = [], time.time()
    for di, d in enumerate(dates):
        cx = MB.ctx_at(ctx, d)
        out = R.compute(cx)
        for hn, hz in out["horizons"].items():
            for row in hz["ready"] + hz["watchlist"]:
                b = full_bars.get(row["symbol"])
                if b is None:
                    continue
                try:
                    r = process_row(b, row, hn, out["as_of"], cost, EV, ix)
                except Exception as exc:                          # noqa: BLE001
                    r = {"error": f"{type(exc).__name__}: {exc}", "symbol": row.get("symbol"), "day": str(d)[:10], "horizon": hn}
                if r is not None:
                    recs.append(r)
        if (di + 1) % progress_every == 0:
            print(f"[{os.path.basename(out_path)}] {di + 1}/{len(dates)} dates, {len(recs)} rows, {time.time() - t0:.0f}s", flush=True)
            with open(out_path + ".part", "wb") as f:
                pickle.dump(recs, f)
    with open(out_path, "wb") as f:
        pickle.dump(recs, f)
    return len(recs)


# ---------------------------------------------------------------------------------------------- section E: the Event desk
class EventPolicy(LadderPolicy):
    """Event desk exits: 50% at T1, the rest trailed on the 10-EMA from the T1 touch, out after 20 sessions."""

    def __init__(self):
        super().__init__(ladder=((1.0, "trail", 10),), partials=(("t1", 0.5),), name="event_desk", flat_at_ts=True)


def event_signals(b, gap_pct=0.04, vol_x=5.0, tick=0.05, expiry=2, max_chase=0.05, atr_mult=0.5, t1_r=1.0, mode="buystop"):
    """Gap-day detector on one symbol's bars: open >= prior close x (1+gap), volume >= vol_x x the prior 20-day average, close above the prior 20-session high. Returns Signals."""
    out = []
    n = b.n
    for j in range(25, n - 3):
        pc = float(b.c[j - 1])
        if not pc > 0:
            continue
        if b.o[j] < pc * (1 + gap_pct):
            continue
        av = float(np.mean(b.v[j - 20:j]))
        if not (av > 0 and b.v[j] >= vol_x * av):
            continue
        if not b.c[j] > float(np.max(b.h[j - 20:j])):
            continue
        atr = float(b.atr14[j])
        if not np.isfinite(atr):
            continue
        stop = float(b.l[j]) - atr_mult * atr
        trig = float(b.h[j]) + tick
        if trig > float(b.c[j]) * (1 + max_chase) and mode == "buystop":
            pass                                                   # the fill-chase refusal is applied at the fill (below), not here
        sg = H.Signal(b.symbol, j, b.date[j], stop, entry_stop=(trig if mode == "buystop" else None), entry_expiry=expiry, horizon="near", liq_cr=H.turnover_cr(b, j),
                      detector="event_desk", meta={"gap_close": float(b.c[j])})

        def lv(entry, _stop=stop, _t=t1_r):
            if entry <= _stop:
                return None, "entry_below_stop"
            r_ = entry - _stop
            return {"stop": _stop, "t1": entry + _t * r_, "t2": entry + 2 * _t * r_, "time_stop_sessions": 20}
        sg.levels_fn = lv
        out.append(sg)
    return out


def event_desk(ctx_dir: str, out_path: str) -> dict:
    ctx = CV.load_ctx(ctx_dir)
    cost_net = H.IndianDelivery("owner")
    cost_gross = H.FlatCost(cost_rt=0.0, slip=0.0)
    pol = EventPolicy()
    res = {"rows": []}
    for s, df in ctx.data.frames.items():
        b = F.compute_features(s, df)
        if b is None:
            continue
        for mode in ("buystop", "next_open"):
            for sg in event_signals(b, mode=mode):
                if mode == "buystop":
                    # refuse a fill more than 5% over the gap-day close
                    orig = H._find_fill

                    def ff(bb, ss, sbp, _o=orig):
                        e, px, leg = _o(bb, ss, sbp)
                        if e is not None and px > ss.meta["gap_close"] * 1.05:
                            return None, None, "chase_refused"
                        return e, px, leg
                    H._find_fill = ff
                    try:
                        tn, tg_ = H.simulate(b, sg, pol, cost_net), H.simulate(b, sg, pol, cost_gross)
                    finally:
                        H._find_fill = orig
                else:
                    e = sg.idx + 1
                    if float(b.o[e]) > sg.meta["gap_close"] * 1.05:
                        continue
                    tn, tg_ = H.simulate(b, sg, pol, cost_net), H.simulate(b, sg, pol, cost_gross)
                res["rows"].append({"mode": mode, "symbol": s, "day": str(sg.date)[:10], "net": pack(tn), "gross": pack(tg_), "liq_cr": sg.liq_cr})
    with open(out_path, "wb") as f:
        pickle.dump(res, f)
    return {"rows": len(res["rows"])}


# ---------------------------------------------------------------------------------------------- section B, second pass: how wide? (buffers to 3 ATR and pure ATR stops from the fill)
STOP_BUFFERS2 = (1.0, 1.5, 2.0, 2.5, 3.0)
ATR_STOPS = (1.5, 2.0, 2.5, 3.0)


def process_row_stops(b, row, hn, as_of, cost):
    sg = H.signal_from_row(row, b, as_of, hn)
    if sg is None or sg.levels_fn is None:
        return None
    memo_levels(sg)
    pol = H.SurgeL13Policy.variant("A")
    base = pack(H.simulate(b, sg, pol, cost))
    if not base[2]:
        return None
    j = sg.idx
    atr = float(b.atr14[j])
    if not np.isfinite(atr):
        return None
    rec = {"day": str(as_of)[:10], "symbol": row["symbol"], "horizon": hn, "tier": row.get("tier"), "status": row.get("status"), "trigger_type": row.get("trigger_type"),
           "liq_cr": sg.liq_cr, "base": base, "buf": {}, "atrstop": {}, "atr_pct": atr / float(b.c[j])}
    for k in STOP_BUFFERS2:
        rec["buf"][k] = pack(H.simulate(b, with_levels(sg, lambda e, lv, k=k: {**lv, "stop": lv["stop"] - k * atr}), pol, cost))
    for m in ATR_STOPS:
        rec["atrstop"][m] = pack(H.simulate(b, with_levels(sg, lambda e, lv, m=m: {**lv, "stop": min(lv["stop"], e - m * atr)}), pol, cost))   # the wider of the structural stop and m ATR from the fill
    return rec


def collect_stops(ctx_dir: str, dates: list, out_path: str) -> int:
    ctx = CV.load_ctx(ctx_dir)
    full_bars = {s: F.compute_features(s, df) for s, df in ctx.data.frames.items()}
    cost = H.IndianDelivery("owner")
    recs, t0 = [], time.time()
    for di, d in enumerate(dates):
        out = R.compute(MB.ctx_at(ctx, d))
        for hn, hz in out["horizons"].items():
            for row in hz["ready"] + hz["watchlist"]:
                b = full_bars.get(row["symbol"])
                if b is None:
                    continue
                try:
                    r = process_row_stops(b, row, hn, out["as_of"], cost)
                except Exception as exc:                          # noqa: BLE001
                    r = {"error": f"{type(exc).__name__}: {exc}"}
                if r is not None:
                    recs.append(r)
        if (di + 1) % 40 == 0:
            print(f"[stops {os.path.basename(out_path)}] {di + 1}/{len(dates)} {len(recs)} rows {time.time() - t0:.0f}s", flush=True)
    with open(out_path, "wb") as f:
        pickle.dump(recs, f)
    return len(recs)


# ---------------------------------------------------------------------------------------------- CLI
def report_dates(ctx_dir: str, start="2019-12-02", end="2026-12-14", stride=3):
    ctx = CV.load_ctx(ctx_dir)
    idx = ctx.data.index_close.index
    d = [x for x in idx if str(x.date()) >= start and str(x.date()) <= end]
    return [str(x.date()) for x in d[::stride]]


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dates", "collect", "event", "stops"])
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--start", default="2019-12-02")
    ap.add_argument("--end", default="2026-12-14")
    a = ap.parse_args(argv)
    if a.cmd == "dates":
        print(len(report_dates(a.dir, a.start, a.end, a.stride)))
    elif a.cmd == "collect":
        ds = report_dates(a.dir, a.start, a.end, a.stride)
        mine = ds[a.part::a.parts]
        print("dates", len(mine), flush=True)
        print("rows", collect_chunk(a.dir, mine, a.out), flush=True)
    elif a.cmd == "stops":
        ds = report_dates(a.dir, a.start, a.end, a.stride)
        print("rows", collect_stops(a.dir, ds[a.part::a.parts], a.out), flush=True)
    else:
        print(event_desk(a.dir, a.out))


if __name__ == "__main__":
    main(sys.argv[1:])

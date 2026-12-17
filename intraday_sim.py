"""
INTRADAY SIMULATION OF THE EVENT DESK from the 15-minute store (owner's ruling of 17 Dec 2026 22:07 IST, R-100 item 6). RESEARCH ONLY: reads `ohlcv_daily` and `min15_sessions`, writes one JSON row to `research_results`
(self-creating) and one log line `INTRADAY|SIM|{...}`. Nothing live reads it. INTRADAY_SIM=off disables; =force re-runs even when nothing changed.

The question. The Event-desk replay (783 signals, 338 filled on the 11 Dec / 17 Dec runs) used DAILY bars: a buy-stop over the gap-day high fills at max(trigger, open) on the first day whose high reaches it, and on every later day
the stop is tested BEFORE the targets whenever both lie inside the day's range. Three things the daily bar cannot see are measured here on the sessions the 15-minute store holds:
  1. fill accuracy: the fill price from the first 15-minute bar whose high reaches the trigger, max(trigger, that bar's open), against the daily assumption; the time of day of the fills;
  2. the entry day: the daily bar tests the stop against the whole day's low, including the part of the day BEFORE the buy-stop was triggered. Intraday, only the bars from the fill bar on count;
  3. stop-versus-target sequence: on a day whose range holds both the live stop and T1, which came first (daily rule: stop first; the 15-minute order: counted here), and the stop / T1 / trail outcome that follows.
The whole trade is then re-simulated with the daily policy unchanged (50% at T1, the rest trailed on the 10-EMA from the T1 touch, 20-session time stop, the same costs) except that on a session the store holds the stop and the T1 / ladder
touches are evaluated bar by bar (stop before target INSIDE one 15-minute bar, the daily rule's conservative order). Days the store does not hold are simulated on the daily bar exactly as before. Paired by signal.

Data reconciliation. The store holds the raw 15-minute prices and the daily table the adjusted ones: a session is used only when, after one scale factor (daily close / last 15-minute close), the session's high and low agree with the daily bar within 1.0%
and the open within 2.0%; otherwise the day counts as `rejected_recon` and is simulated on the daily bar. Both the counts and the share are reported.
Caveats stated in the output: the 15-minute store covers the windows in `min15_wanted.csv` only (not whole trades); the universe is today's (survivors); a 15-minute bar can still hold both the stop and the target (stop first, as the daily rule).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, datetime, timedelta

import numpy as np

log = logging.getLogger("intraday_sim")
_lock = threading.Lock()
NAME = "intraday_sim_event_desk"
HI_LO_TOL, OPEN_TOL = 0.010, 0.020
DDL = ["""create table if not exists research_results (name text primary key, as_of date not null, payload jsonb not null, created_at timestamptz not null default now())""",
       "alter table research_results enable row level security"]


def mode(env=None) -> str:
    return ((os.environ if env is None else env).get("INTRADAY_SIM", "on") or "on").strip().lower()


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


# ---------------------------------------------------------------------------------------------- reconciliation
def reconcile(day, bo: float, bh: float, bl: float, bc: float):
    """day = dict(t, o, h, l, c) numpy arrays of one 15-minute session. Returns the scaled day when it agrees with the daily bar, else None."""
    if day is None or len(day["t"]) < 5 or not (bc > 0):
        return None
    last = float(day["c"][-1])
    if not last > 0:
        return None
    s = bc / last
    hi, lo, op = float(np.max(day["h"])) * s, float(np.min(day["l"])) * s, float(day["o"][0]) * s
    if abs(hi / bh - 1) > HI_LO_TOL or abs(lo / bl - 1) > HI_LO_TOL or abs(op / bo - 1) > OPEN_TOL:
        return None
    return {"t": day["t"], "o": day["o"] * s, "h": day["h"] * s, "l": day["l"] * s, "c": day["c"] * s}


def bucket(minute: int) -> str:
    if minute < 10 * 60:
        return "09:15-10:00"
    if minute < 12 * 60:
        return "10:00-12:00"
    if minute < 14 * 60 + 30:
        return "12:00-14:30"
    return "14:30-15:30"


# ---------------------------------------------------------------------------------------------- the simulator (a copy of surge_harness.simulate with the day loop made bar-aware)
def simulate_i(b, sig, policy, cost, intra: dict, chase: float = 1.05):
    """Returns (HTrade, info). `intra` = {np.datetime64[D]: reconciled day}. With an empty `intra` the result equals harness.simulate (tested)."""
    import surge_harness as H
    M = H.M
    if not b.h.flags.writeable:                                                          # pandas may hand out a read-only view; the day's high is raised bar by bar and restored
        b.h = np.array(b.h, float)
    sizing = getattr(cost, "sizing", None) or H.Sizing()
    liq = sig.liq_cr
    s_in, s_out = cost.slip_in(liq), cost.slip_out(liq)
    tr = H.HTrade(b.symbol, sig.detector, sig.idx, sig.date, family=sig.family, quality=sig.quality, score=sig.score, sector=sig.sector, meta=sig.meta, policy=policy.name, cost_model=cost.name)
    info = {"fill_k": None, "fill_minute": None, "fill_px_daily": None, "fill_px_intra": None, "fill_mismatch": False, "intraday_days": 0, "daily_days": 0,
            "entry_day_prefill_stop_daily": False, "seq": []}
    e0 = sig.idx + 1
    if e0 >= b.n:
        tr.skipped = "no_next_bar"
        return tr, info
    trig = float(sig.entry_stop)
    e, ref_open, fill_k = None, None, None
    for t in range(e0, min(sig.idx + 1 + int(sig.entry_expiry), b.n)):
        if b.h[t] < trig:
            continue
        info["fill_px_daily"] = max(trig, float(b.o[t]))
        day = intra.get(b.date[t])
        if day is not None:
            ks = np.nonzero(day["h"] >= trig)[0]
            if len(ks):
                fill_k = int(ks[0])
                ref_open = max(trig, float(day["o"][fill_k]))
                info["fill_minute"] = int(day["t"][fill_k])
            else:
                info["fill_mismatch"] = True
        if ref_open is None:
            ref_open = info["fill_px_daily"]
        e = t
        break
    if e is None:
        tr.skipped = "never_triggered"
        return tr, info
    info["fill_px_intra"], info["fill_k"] = ref_open, fill_k
    if ref_open > sig.meta["gap_close"] * chase:
        tr.skipped = "chase_refused"
        return tr, info
    entry = ref_open * (1 + s_in)
    if M._locked(b, e):
        tr.skipped = "entry_bar_circuit_locked"
        return tr, info
    stop, floored, skip, extra = policy.init(b, sig, entry, ref_open)
    if skip:
        tr.skipped = skip
        return tr, info
    R = entry - stop
    tr.entry_idx, tr.entry_date, tr.entry, tr.stop0 = e, b.date[e], entry, stop
    tr.risk_frac, tr.floored = R / entry, floored
    tg = policy.targets(sig, entry, R, extra)
    tr.levels = {"stop": stop, **tg, "leg": "buy_stop", **{k: v for k, v in extra.items() if k not in tg}}
    st = policy.new_state()
    max_hold = policy.max_hold(sig, extra)
    rem, stop_now, realised = 1.0, stop, 0.0
    marks, mfe, mae = [], 0.0, 0.0
    flatten_next = None
    hh_close = entry
    last = min(b.n - 1, e + max_hold)
    sell_days: list = []

    def leave(t: int, px: float, frac: float, reason: str) -> None:
        nonlocal rem, realised
        px = px * (1 - s_out)
        tr.exits.append((int(t), float(px), float(frac), reason))
        sell_days.append(b.date[t])
        realised += frac * (px / entry - 1.0)
        rem -= frac

    for t in range(e, last + 1):
        k = t - e + 1
        if t > e and (b.date[t] - b.date[t - 1]).astype(int) > M.HALT_GAP_DAYS and flatten_next is None:
            leave(t, float(b.o[t]), rem, "halt_gap_exit")
            tr.reason = "halt_gap_exit"
            break
        if flatten_next is not None:
            leave(t, float(b.o[t]), rem, flatten_next)
            tr.reason = flatten_next
            break
        locked = M._locked(b, t)
        if t > e and b.o[t] <= stop_now and not locked:
            leave(t, float(b.o[t]), rem, "stop_gap")
            tr.reason = "stop_gap"
            break
        pending = None
        if not locked:
            day = intra.get(b.date[t])
            if day is None:
                info["daily_days"] += 1
                if b.l[t] <= stop_now:
                    leave(t, stop_now, rem, "stop")
                    tr.reason = policy.stop_reason(st)
                    break
                sells, pending = policy.sells(st, b, t, entry, R, tg, tr)
                for px, frac, why in sells:
                    leave(t, px, frac, why)
            else:
                info["intraday_days"] += 1
                k0 = fill_k if (t == e and fill_k is not None) else 0
                t1_open = "t1" in tg and "t1" not in st["done"]
                if t == e and b.l[t] <= stop_now and fill_k is not None and not np.any(day["l"][k0:] <= stop_now):
                    info["entry_day_prefill_stop_daily"] = True               # the daily bar would have stopped the trade on a low made before the buy-stop was triggered
                ks = np.nonzero(day["l"][k0:] <= stop_now)[0]
                kt = np.nonzero(day["h"][k0:] >= tg["t1"])[0] if t1_open else np.array([], int)
                if len(ks) and len(kt):
                    info["seq"].append("t1_first" if kt[0] < ks[0] else "same_bar" if kt[0] == ks[0] else "stop_first")
                saved_h = float(b.h[t])
                run_hi, exited = -np.inf, False
                try:
                    for kk in range(k0, len(day["t"])):
                        bo, bh, bl = float(day["o"][kk]), float(day["h"][kk]), float(day["l"][kk])
                        if bl <= stop_now:
                            leave(t, min(stop_now, bo), rem, "stop")
                            tr.reason = policy.stop_reason(st)
                            exited = True
                            break
                        if bh > run_hi:
                            run_hi = bh
                            b.h[t] = run_hi
                            sells, pend = policy.sells(st, b, t, entry, R, tg, tr)
                            for px, frac, why in sells:
                                leave(t, px, frac, why)
                            if pend is not None:
                                pending = max(pending or 0.0, pend)
                finally:
                    b.h[t] = saved_h
                if exited:
                    break
        else:
            flatten_next = "circuit_exit"
        r_hi, r_lo = (b.h[t] - entry) / R, (b.l[t] - entry) / R
        mfe, mae = max(mfe, r_hi), min(mae, r_lo)
        marks.append(realised + rem * (b.c[t] / entry - 1.0))
        hh_close = max(hh_close, float(b.c[t]))
        stop_now = policy.next_stop(st, b, t, entry, R, stop_now, pending, hh_close)
        if rem > 1e-9 and flatten_next is None:
            if policy.time_stop(st, k, b, t, entry, R, extra):
                flatten_next = "time_stop"
        if t == last and rem > 1e-9:
            leave(t, float(b.c[t]), rem, "open_at_end" if t == b.n - 1 and k < max_hold else "max_hold")
            tr.reason = tr.exits[-1][3]
            tr.open_at_end = (t == b.n - 1 and k < max_hold)
        if rem <= 1e-9:
            break
    if rem > 1e-9:
        t = len(marks) + e - 1
        leave(t, float(b.c[t]), rem, "open_at_end")
        tr.reason, tr.open_at_end = "open_at_end", True
    tr.exit_idx = tr.exits[-1][0]
    tr.exit_date = b.date[tr.exit_idx]
    tr.bars = tr.exit_idx - e + 1
    if not tr.reason:
        tr.reason = tr.exits[-1][3]
    notional = sizing.notional(tr.risk_frac) if tr.risk_frac > 0 else None
    ch = cost.charges(entry, tr.exits, sell_days, notional)
    tr.gross_ret, tr.cost_frac, tr.cost_detail, tr.notional = realised, ch["total_frac"], ch, notional
    tr.ret = realised - tr.cost_frac
    tr.r = tr.ret / tr.risk_frac if tr.risk_frac > 0 else 0.0
    tr.r_gross = realised / tr.risk_frac if tr.risk_frac > 0 else 0.0
    tr.mfe_r, tr.mae_r = float(mfe), float(mae)
    tr.marks = np.array(marks, float)
    tr.mark_dates = b.date[e:e + len(tr.marks)]
    return tr, info


# ---------------------------------------------------------------------------------------------- statistics
def boot_ci(x, months, n=2000, seed=0):
    """Mean and a 95% month-block bootstrap interval."""
    x = np.asarray(x, float)
    if len(x) == 0:
        return {"n": 0, "mean": None, "lo": None, "hi": None}
    ms = sorted(set(months))
    idx = {m: np.array([i for i, mm in enumerate(months) if mm == m]) for m in ms}
    rng = np.random.default_rng(seed)
    means = []
    for _ in range(n):
        pick = rng.integers(0, len(ms), len(ms))
        sel = np.concatenate([idx[ms[p]] for p in pick])
        means.append(float(np.mean(x[sel])))
    return {"n": int(len(x)), "mean": round(float(np.mean(x)), 4), "lo": round(float(np.percentile(means, 2.5)), 4), "hi": round(float(np.percentile(means, 97.5)), 4)}


def summarise(recs: list, counts: dict) -> dict:
    """recs: one dict per signal that filled under the daily rule: {symbol, day, daily:{r,reason}, intra:{r,reason}|None, info}."""
    out = {"counts": counts}
    filled = [r for r in recs if r["daily"]["filled"]]
    cov = [r for r in filled if r["info"]["intraday_days"] > 0 and r["info"].get("fill_k") is not None]
    out["signals_filled_daily"] = len(filled)
    out["with_intraday_fill_day"] = len(cov)
    out["fill_mismatch"] = sum(1 for r in filled if r["info"]["fill_mismatch"])
    if cov:
        d = np.array([r["info"]["fill_px_intra"] / r["info"]["fill_px_daily"] - 1 for r in cov])
        out["fill_price_intra_vs_daily"] = {"mean_pct": round(float(np.mean(d)) * 100, 4), "p95_abs_pct": round(float(np.percentile(np.abs(d), 95)) * 100, 4), "share_over_0.1pct": round(float(np.mean(np.abs(d) > 0.001)), 4)}
        bk: dict = {}
        for r in cov:
            bk[bucket(r["info"]["fill_minute"])] = bk.get(bucket(r["info"]["fill_minute"]), 0) + 1
        out["fill_time_of_day"] = bk
        out["first_bar_fills"] = round(float(np.mean([r["info"]["fill_k"] == 0 for r in cov])), 4)
        out["entry_day_prefill_stop_daily"] = int(sum(1 for r in cov if r["info"]["entry_day_prefill_stop_daily"]))
        seq: dict = {}
        for r in cov:
            for s in r["info"]["seq"]:
                seq[s] = seq.get(s, 0) + 1
        out["stop_vs_t1_same_day"] = seq
        xs = [r["intra"]["r"] - r["daily"]["r"] for r in cov]
        mo = [r["day"][:7] for r in cov]
        out["paired_delta_R_covered"] = boot_ci(xs, mo)
        out["daily_R_covered"] = boot_ci([r["daily"]["r"] for r in cov], mo)
        out["intraday_R_covered"] = boot_ci([r["intra"]["r"] for r in cov], mo)
        out["exit_mix_daily"] = _mix([r["daily"]["reason"] for r in cov])
        out["exit_mix_intraday"] = _mix([r["intra"]["reason"] for r in cov])
        out["trades_changed"] = int(sum(1 for r in cov if abs(r["intra"]["r"] - r["daily"]["r"]) > 1e-9))
        out["intraday_day_share"] = round(sum(r["info"]["intraday_days"] for r in cov) / max(1, sum(r["info"]["intraday_days"] + r["info"]["daily_days"] for r in cov)), 4)
    if filled:
        mo = [r["day"][:7] for r in filled]
        out["paired_delta_R_all_filled"] = boot_ci([(r["intra"] or r["daily"])["r"] - r["daily"]["r"] for r in filled], mo)
        out["daily_R_all_filled"] = boot_ci([r["daily"]["r"] for r in filled], mo)
    return out


def _mix(reasons: list) -> dict:
    o: dict = {}
    for x in reasons:
        o[x] = o.get(x, 0) + 1
    return dict(sorted(o.items(), key=lambda kv: -kv[1]))


# ---------------------------------------------------------------------------------------------- the run
def load_intraday(conn, symbols) -> dict:
    out: dict = {}
    with conn.cursor() as cur:
        cur.execute("select symbol, trade_date, t, o, h, l, c from min15_sessions where symbol = any(%s) order by symbol, trade_date", (list(symbols),))
        for s, d, t, o, h, l, c in cur.fetchall():
            out.setdefault(s, {})[np.datetime64(d, "D")] = {"t": np.array(t, int), "o": np.array(o, float), "h": np.array(h, float), "l": np.array(l, float), "c": np.array(c, float)}
    return out


def run(conn, window_bars: int = 1000) -> dict:
    import e2_backtest as BT
    import e2_features as F
    import surge_harness as H
    import surge_sq_study as SQ
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("select count(*) from min15_sessions")
        n_sessions = cur.fetchone()[0]
    data = BT.load_from_db(conn, window_bars)
    intra_raw = load_intraday(conn, data.frames.keys())
    cost, pol = H.IndianDelivery("owner"), SQ.EventPolicy()
    counts = {"symbols": 0, "signals": 0, "days_raw": 0, "days_ok": 0, "days_rejected_recon": 0, "min15_sessions": int(n_sessions)}
    recs = []
    orig = H._find_fill
    for s, df in data.frames.items():
        b = F.compute_features(s, df)
        if b is None:
            continue
        counts["symbols"] += 1
        iraw = intra_raw.get(s, {})
        intra = {}
        pos = {d: i for i, d in enumerate(b.date)}
        for d, day in iraw.items():
            i = pos.get(d)
            counts["days_raw"] += 1
            if i is None:
                continue
            ok = reconcile(day, float(b.o[i]), float(b.h[i]), float(b.l[i]), float(b.c[i]))
            if ok is None:
                counts["days_rejected_recon"] += 1
            else:
                counts["days_ok"] += 1
                intra[d] = ok
        for sg in SQ.event_signals(b, mode="buystop"):
            counts["signals"] += 1

            def ff(bb, ss, sbp, _o=orig):
                e, px, leg = _o(bb, ss, sbp)
                if e is not None and px > ss.meta["gap_close"] * 1.05:
                    return None, None, "chase_refused"
                return e, px, leg
            H._find_fill = ff
            try:
                td = H.simulate(b, sg, pol, cost)
            finally:
                H._find_fill = orig
            ti, info = simulate_i(b, sg, pol, cost, intra)
            recs.append({"symbol": s, "day": str(sg.date)[:10], "daily": {"filled": not td.skipped, "r": None if td.skipped else float(td.r), "reason": td.skipped or td.reason},
                         "intra": None if ti.skipped else {"r": float(ti.r), "reason": ti.reason}, "info": info})
    for r in recs:                                                                       # a signal the daily rule fills must fill intraday as well (it can differ only through the chase refusal at a different price)
        if r["daily"]["filled"] and r["intra"] is None:
            r["intra"] = {"r": 0.0, "reason": "refused_intraday"}
    res = summarise(recs, counts)
    res["generated_at"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    res["caveat"] = "15-minute store covers the min15_wanted windows only; survivor universe; stop before target inside one 15-minute bar"
    with conn.cursor() as cur:
        cur.execute("insert into research_results (name, as_of, payload) values (%s,%s,%s) on conflict (name) do update set as_of = excluded.as_of, payload = excluded.payload, created_at = now()",
                    (NAME, datetime.utcnow().date(), json.dumps(res, default=str)))
    conn.commit()
    log.info("INTRADAY|SIM|%s", json.dumps(res, default=str, separators=(",", ":")))
    return res


def _should_run(conn) -> bool:
    if mode() == "off":
        return False
    if mode() == "force":
        return True
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("select payload->'counts'->>'min15_sessions' from research_results where name = %s", (NAME,))
        r = cur.fetchone()
        cur.execute("select count(*) from min15_sessions")
        now = cur.fetchone()[0]
    return r is None or r[0] is None or now > 1.1 * float(r[0])


def run_job() -> dict:
    if mode() == "off":
        return {"skipped": "INTRADAY_SIM=off"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import ingest
        conn = ingest.connect()
        try:
            if not _should_run(conn):
                return {"skipped": "already done for this store size"}
            return run(conn)
        except Exception:
            log.exception("INTRADAY|SIM|ERROR")
            raise
        finally:
            conn.close()
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if mode() == "off":
        log.info("intraday_sim not scheduled (INTRADAY_SIM=off)")
        return
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=30), timezone=ist), args=["intraday_sim", run_job], id="intraday_sim_once", replace_existing=True, misfire_grace_time=1800)
    log.info("Scheduled intraday_sim (INTRADAY_SIM=%s): once 30 minutes after start (skipped when the store has not grown 10%% since the last run)", mode())

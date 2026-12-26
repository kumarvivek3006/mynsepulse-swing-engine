"""
R-196 STUDY JOB (owner, 26 Dec 2026 12:34 IST: "check if these structures work well on shorter timeframes (1 hour, 4 hours) for ultra short term trades like
for intraday to 5 days"). Research only: writes NOTHING to the database; nothing in the live path reads it. Off unless R196_TF_STUDY=on; then it runs once,
4 minutes after the process starts, in a separate low-priority process (os.nice 19) with a small worker pool, so the live scheduler is not slowed.

Data: Upstox V3 1-hour candles (one quarter per request, Jan 2022 on; the Analytics Token; R196_SLEEP between requests) for the symbols in
r196_symbols.csv (today's liquid universe). 4-hour bars are built from them per session: 09:15-13:15 and 13:15-15:30.
Volume is divided by its normal level for that time of day (the mean of the same hourly slot over the prior 20 sessions), so the volume rules are not fooled by
the intraday U-shape. Dates passed to the feature code are a synthetic bar calendar (one business day per bar): bar-count indicators are exact; the zone pullback's
weekly / monthly Fib pivots become pivots of 5- / 21-bar blocks (a stated limit).

Rules: the live detectors with the live switches (SURGE_UNIFIED=on, SURGE_U_TARGETS=v2, SURGE_PULLBACK_ZONE=v2, SURGE_SETUP_FIX=BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT),
counted in bars. Ultra-short harness: horizon 5 trading days (35 one-hour bars / 10 four-hour bars), risk limit 'near' (10 %), min R:R per setup, structural
levels v2 from the same bars, chase rule, buy-stop valid 3 bars (a gap > 3 % = no entry), smart-money setups fill on a bar close at or above the buy-stop,
ladder exit with the time exit at the horizon, cooldown per setup in bars. Base breakout: SW_BASE_BREAKOUT candidate ('near'), buy-stop on the bar high.
Output (log): R196|T|<json list of trades: [setup, tf, symbol, bar time, gross R, cost fraction fill/R, risk %, bars held, exit]> and R196|SUMMARY|<json>.
Net R at any cost = gross R - cost x (fill / R).
"""
from __future__ import annotations

import csv
import json
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote

log = logging.getLogger(__name__)
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "r196_symbols.csv")
_lock = threading.Lock()
LIVE_ENV = {"SURGE_UNIFIED": "on", "SURGE_U_TARGETS": "v2", "SURGE_PULLBACK_ZONE": "v2", "SURGE_SETUP_FIX": "BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT"}
TF = {"1h": {"H": 35, "slots": 7}, "4h": {"H": 10, "slots": 2}}
SETUPS = ("BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "PULLBACK", "BO_PULLBACK", "WYCKOFF_ACC", "BO_FVG")
SMART = {"BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "BO_FVG"}


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("R196_TF_STUDY", "off") or "off").strip().lower() == "on"


def quarters(a: date, b: date):
    y, q = a.year, (a.month - 1) // 3
    while True:
        s = date(y, 3 * q + 1, 1)
        if s > b:
            return
        e = (date(y + (q == 3), 1 if q == 3 else 3 * q + 4, 1) - timedelta(days=1))
        yield s, min(e, b)
        y, q = (y + 1, 0) if q == 3 else (y, q + 1)


def parse_hourly(payload: dict) -> list:
    """Upstox candles [ts, o, h, l, c, v, oi] -> sorted [(datetime naive IST, o, h, l, c, v)] inside 09:15-15:30."""
    out = []
    for cd in ((payload or {}).get("data") or {}).get("candles") or []:
        ts = datetime.fromisoformat(str(cd[0])).replace(tzinfo=None)
        if (ts.hour, ts.minute) < (9, 15) or (ts.hour, ts.minute) > (15, 30):
            continue
        out.append((ts, float(cd[1]), float(cd[2]), float(cd[3]), float(cd[4]), float(cd[5] or 0.0)))
    return sorted(set(out))


def bars(hourly: list, tf: str):
    """1h bars as fetched; 4h bars aggregated per session (09:15-13:15, 13:15-15:30). Returns a DataFrame with ts, open, high, low, close, volume, slot."""
    import pandas as pd
    df = pd.DataFrame(hourly, columns=["ts", "open", "high", "low", "close", "volume"])
    if df.empty:
        return df
    df["d"] = df.ts.dt.date
    if tf == "1h":
        df["slot"] = df.groupby("d").cumcount()
        return df
    df["half"] = ((df.ts.dt.hour * 60 + df.ts.dt.minute) >= 13 * 60 + 15).astype(int)
    g = df.groupby(["d", "half"], sort=True)
    out = g.agg(ts=("ts", "first"), open=("open", "first"), high=("high", "max"), low=("low", "min"), close=("close", "last"), volume=("volume", "sum")).reset_index()
    out["slot"] = out["half"]
    return out[["ts", "open", "high", "low", "close", "volume", "slot", "d"]]


def tod_volume(df):
    """Volume / the mean of the same slot over the prior 20 sessions (min 5), x 1e6: the time-of-day effect removed, point in time."""
    import numpy as np
    v = df["volume"].astype(float)
    m = v.groupby(df["slot"]).transform(lambda s: s.shift(1).rolling(20, min_periods=5).mean())
    adj = (v / m) * 1e6
    return adj.replace([np.inf, -np.inf], np.nan)


def simulate(symbol: str, hourly: list, tf: str) -> list:
    """All setups on one symbol and timeframe; returns compact trade rows."""
    import numpy as np
    import pandas as pd
    os.environ.update(LIVE_ENV)
    import e2_features as F
    from surge_setup_v2 import unified as U, exits as X, swing_family as SF
    from surge_setup_v2 import bos_retest, order_block, liquidity_sweep, pullback, bo_pullback, wyckoff_acc, bo_fvg
    from surge_setup_v2.pivot_detector import Pivots
    from surge_setup_v2.definitions import SPEC, CHASE_MAX
    from surge_setup_v2.orchestrator import chase_ok
    mods = {m.NAME: m for m in (bos_retest, order_block, liquidity_sweep, pullback, bo_pullback, wyckoff_acc, bo_fvg)}
    df = bars(hourly, tf)
    if len(df) < 400:
        return []
    df["vadj"] = tod_volume(df)
    df = df[df["vadj"].notna()].reset_index(drop=True)
    if len(df) < 400:
        return []
    cal = pd.bdate_range("2000-01-03", periods=len(df)).date
    inp = pd.DataFrame({"trade_date": cal, "open": df.open.values, "high": df.high.values, "low": df.low.values, "close": df.close.values, "volume": df.vadj.values})
    b = F.compute_features(symbol, inp)
    P = Pivots(b)
    H = TF[tf]["H"]
    ts = df.ts.values
    rows = []

    def walk(k, fill, st, lv):
        R = fill - st
        if R <= 0:
            return None
        if b.c[k] < st:
            return (float(b.c[k]) - fill) / R, 0, "fill_bar"
        row = {"fill_price": fill, "stop0": st, "stop_now": st, "rung": 0.0, "sessions_held": 0, "max_r": 0.0, "horizon": H, "t1": lv.get("t1"), "t2": lv.get("t2")}
        for q in range(k + 1, b.n):
            ch = X.step(row, b, q)
            row.update(ch)
            if ch.get("state") == "CLOSED":
                return ch["net_r"] + X.COST_FRAC * fill / R, ch["sessions_held"], ch["exit_reason"]
            if q - k >= H:                                                                # ultra-short: never held past 5 trading days
                return (float(b.c[q]) - fill) / R, q - k, "horizon_5d"
        return (float(b.c[b.n - 1]) - fill) / R, b.n - 1 - k, "open_at_end"

    def trade(name, c, t, smart, min_rr):
        own = [(c["t1_struct"], c.get("t1_name") or "structural target")] if c.get("t1_struct") is not None else []
        pool, proj = U.target_pools(b, P, t, c["entry"], own)
        lv = U.levels(c["entry"], c["stop"], 20, min_rr, pool, c.get("leg"), proj)
        if "reject" in lv or not chase_ok(c["entry"], c["close"]):
            return None, True
        e, st = float(c["entry"]), float(c["stop"])
        for k in range(t + 1, min(t + 4, b.n)):
            if b.o[k] > e * 1.03:
                return None, False
            if smart:
                if b.c[k] < e:
                    continue
                fill = float(b.c[k])
            else:
                if b.h[k] < e:
                    continue
                fill = max(float(b.o[k]), e)
            w = walk(k, fill, st, lv)
            if w is None:
                return None, False
            g, held, ex = w
            return [name, tf, symbol, str(ts[t])[:16], round(g, 4), round(fill / (fill - st), 3), round(100 * (fill - st) / fill, 2), int(held), ex], False
        return None, False

    last = {n: -999 for n in list(mods) + ["SW_BASE_BREAKOUT"]}
    for t in range(260, b.n - 1):
        for name, m in mods.items():
            if t - last[name] < SPEC[name]["cool"]:
                continue
            try:
                c = m.evaluate(b, t, P, None)
            except Exception:                                                             # noqa: BLE001
                continue
            if not c or c.get("stage") != "ARMED":
                continue
            r, gated = trade(name, c, t, name in SMART, SPEC[name]["min_rr"])
            if not gated:
                last[name] = t                                                            # live: only a stored ARMED row starts the cooldown
            if r:
                rows.append(r)
        if t - last["SW_BASE_BREAKOUT"] >= 10:
            try:
                c = SF.candidate(b, t, P, "near", {})
            except Exception:                                                             # noqa: BLE001
                c = {}
            if c.get("stage") == "ARMED":
                r, gated = trade("SW_BASE_BREAKOUT", {**c, "close": float(b.c[t])}, t, False, SF.MIN_RR)
                if not gated:
                    last["SW_BASE_BREAKOUT"] = t
                if r:
                    rows.append(r)
    return rows


def _work(args):
    sym, hourly = args
    try:
        os.nice(19)
    except Exception:                                                                     # noqa: BLE001
        pass
    out = []
    for tf in TF:
        try:
            out += simulate(sym, hourly, tf)
        except Exception as exc:                                                          # noqa: BLE001
            out.append(["ERROR", tf, sym, type(exc).__name__, 0, 0, 0, 0, str(exc)[:80]])
    return sym, out


def runner(env: dict, get=None, keys=None, syms=None, end=None) -> dict:
    """The separate process: fetch symbol by symbol, simulate in a pool, log trades in batches. get / keys / syms / end are for tests."""
    logging.basicConfig(level=logging.INFO)
    try:
        os.nice(19)
    except Exception:                                                                     # noqa: BLE001
        pass
    import multiprocessing as mp
    import min15_store as M
    tok = M.token(env)
    tot = {"symbols": 0, "requests": 0, "ok": 0, "failed": 0, "no_key": 0, "trades": 0, "errors": 0, "stopped": None}
    if not tok:
        tot["stopped"] = "no_token"
        log.info("R196|SUMMARY|%s", json.dumps(tot))
        return tot
    syms = syms if syms is not None else [r["symbol"] for r in csv.DictReader(open(FILE))]
    if keys is None:
        import ingest
        conn = ingest.connect()
        try:
            with conn.cursor() as cur:
                cur.execute("select symbol, upstox_instrument_key from symbols where upstox_instrument_key is not null")
                keys = dict(cur.fetchall())
        finally:
            conn.close()
    get = get or M._default_get
    headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    pause = float(env.get("R196_SLEEP", "0.25"))
    end = end or min(date.today(), date(2026, 12, 24))
    pool = mp.get_context("spawn").Pool(int(env.get("R196_WORKERS", "4")))
    pending, buf = [], []

    def drain(block=False):
        nonlocal buf
        for p in list(pending):
            if block or p.ready():
                sym, rows = p.get()
                pending.remove(p)
                for r in rows:
                    if r[0] == "ERROR":
                        tot["errors"] += 1
                        log.info("R196|ERR|%s", json.dumps(r))
                        continue
                    tot["trades"] += 1
                    buf.append(r)
                    if len(buf) >= 60:
                        log.info("R196|T|%s", json.dumps(buf))
                        buf = []

    for sym in syms:
        key = keys.get(sym)
        if key is None:
            tot["no_key"] += 1
            continue
        hourly = []
        for a, b in quarters(date(2022, 1, 1), end):
            url = f"{M.BASE}/v3/historical-candle/{quote(key, safe='')}/hours/1/{b.isoformat()}/{a.isoformat()}"
            tot["requests"] += 1
            try:
                resp = get(url, headers)
                code, body = resp.status_code, resp.text
            except Exception as exc:                                                      # noqa: BLE001
                code, body = -1, type(exc).__name__
            if code in (401, 403):
                tot["stopped"] = f"http_{code}"
                break
            if code == 429:
                time.sleep(30)
                continue
            if code != 200:
                tot["failed"] += 1
            else:
                try:
                    hourly += parse_hourly(json.loads(body))
                    tot["ok"] += 1
                except Exception:                                                         # noqa: BLE001
                    tot["failed"] += 1
            time.sleep(pause)
        if tot["stopped"]:
            break
        tot["symbols"] += 1
        pending.append(pool.apply_async(_work, ((sym, hourly),)))
        drain()
        if tot["symbols"] % 25 == 0:
            log.info("R196|PROGRESS|%s", json.dumps({**tot, "pending": len(pending)}))
    drain(block=True)
    pool.close()
    pool.join()
    if buf:
        log.info("R196|T|%s", json.dumps(buf))
    log.info("R196|SUMMARY|%s", json.dumps(tot))
    return tot


def run_job() -> dict:
    if not enabled():
        return {"skipped": "R196_TF_STUDY is not on"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import multiprocessing as mp
        p = mp.get_context("spawn").Process(target=runner, args=(dict(os.environ),), daemon=False, name="r196_timeframes")
        p.start()
        log.info("R196|STARTED pid=%s", p.pid)
        return {"started": p.pid}
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("r196_timeframes not scheduled (R196_TF_STUDY is not on)")
        return
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=4), timezone=ist), args=["r196_timeframes", run_job], id="r196_timeframes_once",
                      replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled r196_timeframes once, 4 minutes after start (R196_TF_STUDY=on)")

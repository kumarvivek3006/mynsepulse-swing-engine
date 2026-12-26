"""
R-192 VALIDATION JOB (owner, 26 Dec 2026 09:56 IST: build the base breakout's live volume check and replay it on 15-minute data before it goes live). Research only:
it writes NOTHING to the database and nothing in the live path reads it. Off unless R192_PACE_REPLAY=on; then it runs once, 4 minutes after the process starts.

Input: r192_pace_signals.csv (repository; built locally from the R-190c replay): every Swing base breakout signal (arm within 3 %) that passed the levels and the
chase rule, 2019-2026, one row per (signal, valid day 1..5) with the adjusted buy-stop, stop, the day's adjusted high and volume, and the 50-day average volume.

For each (symbol, month) it fetches Upstox V3 15-minute candles (one month per request, the Analytics Token, MIN15_SLEEP between requests; the same calls and
rules as min15_store), and per signal walks its valid days bar by bar:
  scale  price factor = Upstox day high / our adjusted day high; volume factor = Upstox day volume / our day volume (Upstox prices are not adjusted)
  gap    the day's first open above the buy-stop x 1.03 = no entry (as live)
  pace   at each 15-minute bar close (the live poll): close >= buy-stop, close <= buy-stop x 1.03, at least surge_l12.MIN_FRAC of a day's volume due, and
         volume so far / (50-day average x surge_l12.day_fraction) >= swing_family.VOL_CONFIRM -> fill at that close
  plain  for comparison: the first bar whose high reaches the buy-stop (fill at max(open, buy-stop)) - should match the daily replay's buy-stop fill
Output: log lines R192|PACE|<json list of up to 25 signals> and R192|SUMMARY|<json>. Prices are reported in the adjusted scale. The token is never logged.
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
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "r192_pace_signals.csv")
_lock = threading.Lock()


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("R192_PACE_REPLAY", "off") or "off").strip().lower() == "on"


def load(text: str) -> dict:
    """sid -> {symbol, signal_date, entry, stop, days: [{day, n, day_high, day_volume, avg50}]}"""
    sig: dict = {}
    for r in csv.DictReader(text.splitlines()):
        s = sig.setdefault(int(r["sid"]), {"sid": int(r["sid"]), "symbol": r["symbol"], "signal_date": r["signal_date"], "entry": float(r["entry"]), "stop": float(r["stop"]), "days": []})
        s["days"].append({"day": date.fromisoformat(r["day"]), "n": int(r["n"]), "day_high": float(r["day_high"]), "day_volume": float(r["day_volume"]),
                          "avg50": float(r["avg50"]) if r["avg50"] not in ("", None) else None})
    for s in sig.values():
        s["days"].sort(key=lambda x: x["n"])
    return sig


def walk(s: dict, sessions: dict, vol_x: float, min_frac: float, frac_at) -> dict:
    """One signal over its valid days. sessions: trade_date -> {"t", "o", "h", "l", "c", "v"} (15-minute bars, minutes since midnight IST, bar start)."""
    out = {"sid": s["sid"], "symbol": s["symbol"], "signal_date": s["signal_date"]}
    plain_done = False
    for d in s["days"]:
        x = sessions.get(d["day"])
        if not x or not x["t"]:
            out.setdefault("missing_days", []).append(d["n"])
            continue
        hi_u, vol_u = max(x["h"]), float(sum(x["v"]))
        if d["day_high"] <= 0 or d["day_volume"] <= 0 or vol_u <= 0:
            out.setdefault("missing_days", []).append(d["n"])
            continue
        pf, vf = hi_u / d["day_high"], vol_u / d["day_volume"]
        e = s["entry"] * pf
        if not plain_done:
            for j in range(len(x["t"])):
                if x["h"][j] >= e:
                    if not (j == 0 and x["o"][0] > e * 1.03):
                        out.update({"plain_n": d["n"], "plain_min": x["t"][j], "plain_price": round(max(x["o"][j], e) / pf, 4)})
                    plain_done = True
                    break
        if x["o"][0] > e * 1.03:
            out.update({"result": "gap_over_3pct", "n": d["n"], "pf": round(pf, 6), "vf": round(vf, 4)})
            return out
        if d["avg50"] is None:
            continue
        avg = d["avg50"] * vf
        cum = 0.0
        best = None
        for j in range(len(x["t"])):
            cum += x["v"][j]
            end = x["t"][j] + 15
            frac = frac_at(end)
            if frac < min_frac:
                continue
            pace = cum / (avg * frac)
            c = x["c"][j]
            if c >= e:
                best = max(best or 0.0, pace)
            if e <= c <= e * 1.03 and pace >= vol_x:
                out.update({"result": "fill", "n": d["n"], "min": end, "price": round(c / pf, 4), "pace": round(pace, 3), "pf": round(pf, 6), "vf": round(vf, 4)})
                return out
        if best is not None:
            out.setdefault("unconfirmed", []).append([d["n"], round(best, 3)])
    out.setdefault("result", "not_triggered")
    return out


def run(conn, text: str | None = None, get=None, env=None, sleep=time.sleep) -> dict:
    import min15_store as M
    import surge_l12 as L12
    from surge_setup_v2.swing_family import VOL_CONFIRM
    env = os.environ if env is None else env
    get = get or M._default_get
    tot = {"signals": 0, "pairs": 0, "requests": 0, "ok": 0, "failed": 0, "no_key": 0, "stopped": None}
    tok = M.token(env)
    if not tok:
        tot["stopped"] = "no_token"
        log.info("R192|SUMMARY|%s", json.dumps(tot))
        return tot
    sig = load(text if text is not None else open(FILE).read())
    tot["signals"] = len(sig)
    by_sym: dict = {}
    for s in sig.values():
        by_sym.setdefault(s["symbol"], []).append(s)
    with conn.cursor() as cur:
        cur.execute("select symbol, upstox_instrument_key from symbols where upstox_instrument_key is not null")
        keys = dict(cur.fetchall())
    headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    pause = float(env.get("MIN15_SLEEP", "0.3"))

    def frac_at(minute: int) -> float:
        return L12.day_fraction(datetime(2000, 1, 3, minute // 60, minute % 60))

    results, buf = [], []
    for sym in sorted(by_sym):
        days = sorted({d["day"] for s in by_sym[sym] for d in s["days"]})
        windows = [(d, d) for d in days]
        key = keys.get(sym.split("~")[0])
        sessions: dict = {}
        if key is None:
            tot["no_key"] += 1
        else:
            for m in M.months_needed(windows):
                tot["pairs"] += 1
                a, b = M.month_range(m)
                url = f"{M.BASE}/v3/historical-candle/{quote(key, safe='')}/minutes/15/{b.isoformat()}/{a.isoformat()}"
                tot["requests"] += 1
                try:
                    resp = get(url, headers)
                    code, body = resp.status_code, getattr(resp, "text", "")
                except Exception as exc:                                                  # noqa: BLE001
                    code, body = -1, type(exc).__name__
                if code in (401, 403, 429):
                    tot["stopped"] = f"http_{code}"
                    log.error("R192|ERROR status=%s: the run stops", code)
                    break
                if code != 200:
                    tot["failed"] += 1
                    sleep(pause)
                    continue
                try:
                    sessions.update(M.parse_candles(json.loads(body), windows))
                    tot["ok"] += 1
                except Exception:                                                         # noqa: BLE001
                    tot["failed"] += 1
                sleep(pause)
        if tot["stopped"]:
            break
        for s in by_sym[sym]:
            r = walk(s, sessions, VOL_CONFIRM, L12.MIN_FRAC, frac_at) if key is not None else {"sid": s["sid"], "symbol": sym, "result": "no_key"}
            results.append(r)
            buf.append(r)
            if len(buf) >= 25:
                log.info("R192|PACE|%s", json.dumps(buf, default=str))
                buf = []
    if buf:
        log.info("R192|PACE|%s", json.dumps(buf, default=str))
    for k in ("fill", "not_triggered", "gap_over_3pct", "no_key"):
        tot[k] = sum(1 for r in results if r.get("result") == k)
    tot["plain_fills"] = sum(1 for r in results if r.get("plain_n"))
    tot["with_missing_days"] = sum(1 for r in results if r.get("missing_days"))
    log.info("R192|SUMMARY|%s", json.dumps(tot))
    return tot


def run_job() -> dict:
    if not enabled():
        return {"skipped": "R192_PACE_REPLAY is not on"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import ingest
        conn = ingest.connect()
        try:
            return run(conn)
        finally:
            conn.close()
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("r192_pace_replay not scheduled (R192_PACE_REPLAY is not on)")
        return
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=4), timezone=ist), args=["r192_pace_replay", run_job], id="r192_pace_replay_once",
                      replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled r192_pace_replay once, 4 minutes after start (R192_PACE_REPLAY=on)")

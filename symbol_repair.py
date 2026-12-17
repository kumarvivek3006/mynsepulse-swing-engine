"""
SYMBOL KEY REPAIR (Phase 3 item 1, owner order of 17 Dec 2026): a symbol whose NSE ISIN changed (a face-value split changes the ISIN) keeps asking Upstox for the OLD instrument key, which stops
answering from the ex-date, so its bars stop. JSWDULUX is the case: sub-division from Rs 10 to Re 1 (1:10), ex-date 22 Oct 2026, ISIN INE133A01011 -> INE133A01029 (NSE circular 1881/2026,
Download Ref NSE/CML/77001). The stored last bar is 21 Oct 2026.

What it does, per symbol in the override map (built-in JSWDULUX=INE133A01029; SYMBOL_ISIN_OVERRIDES="SYM=ISIN,SYM=ISIN" adds or replaces):
  1. reads the symbols row; absent -> skipped and reported. Already on the new key and ISIN -> `already_current` (nothing fetched).
  2. checks that the NEW key (NSE_EQ|<ISIN>) is in the Upstox instrument master with the same trading symbol. Not there -> nothing changes, reported (`key_not_in_master`).
  3. fetches daily candles from the last stored bar to today with the new key. Nothing back -> nothing changes (`no_data`), so a later run tries again.
  4. SEAM: the fetched bar on the last stored date is compared with the stored bar. factor = stored close / fetched close. factor ~ 1 means Upstox serves unadjusted history (the post-split bars
     are then a true price break of about 1:10 against the stored history); factor ~ 10 means Upstox adjusts the old bars. Both are recorded in a `symbol_key_repair` flag with the factor, because the
     owner decides what to do about the break. NOTHING is stitched or rescaled here: only bars strictly NEWER than the last stored bar are inserted (ON CONFLICT DO NOTHING), an existing bar is never touched.
  5. only after the bars are in, the symbols row gets the new key and ISIN (so the daily ingest follows the new key from now on).
Never raises into the scheduler; every failure is logged at ERROR with the class name. Switch: SYMBOL_REPAIR=off|on (default on: the owner ordered the re-ingest). Idempotent: a repaired symbol is skipped.
The module is research-free data maintenance: it touches only `symbols` (one row per symbol in the map), `ohlcv_daily` (newer bars) and `data_flags` (one row), never the report path.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta

log = logging.getLogger(__name__)

DEFAULT_OVERRIDES = {"JSWDULUX": "INE133A01029"}
KIND = "symbol_key_repair"


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("SYMBOL_REPAIR", "on") or "on").strip().lower() != "off"


def overrides(env=None) -> dict:
    """Built-in map plus SYMBOL_ISIN_OVERRIDES. A malformed pair is logged and ignored, never fatal."""
    env = os.environ if env is None else env
    out = dict(DEFAULT_OVERRIDES)
    for pair in (env.get("SYMBOL_ISIN_OVERRIDES") or "").split(","):
        pair = pair.strip()
        if not pair:
            continue
        sym, _, isin = pair.partition("=")
        sym, isin = sym.strip().upper(), isin.strip().upper()
        if sym and len(isin) == 12 and isin.startswith("IN") and isin.isalnum():
            out[sym] = isin
        else:
            log.error("SYMBOL|REPAIR|BAD_OVERRIDE ignored %r (want SYMBOL=ISIN with a 12-character ISIN)", pair)
    return out


def _rows(candles) -> list:
    out = []
    for c in candles or []:
        ts = c[0][:10] if isinstance(c[0], str) else None
        if ts:
            out.append((ts, c[1], c[2], c[3], c[4], int(c[5] or 0)))
    return out


def repair_symbol(conn, client, master, symbol: str, isin: str, today: date | None = None) -> dict:
    """One symbol. Returns {"symbol", "status", ...}. Status: already_current | symbol_missing | key_not_in_master | no_data | repaired | failed."""
    import data_integrity as DI
    today = today or date.today()
    new_key = f"NSE_EQ|{isin}"
    res = {"symbol": symbol, "new_key": new_key}
    with conn.cursor() as cur:
        cur.execute("select upstox_instrument_key, isin from symbols where symbol = %s", (symbol,))
        row = cur.fetchone()
        if row is None:
            return {**res, "status": "symbol_missing"}
        old_key, old_isin = row
        if old_key == new_key and old_isin == isin:
            return {**res, "status": "already_current"}
        cur.execute("select max(trade_date) from ohlcv_daily where symbol = %s", (symbol,))
        last = cur.fetchone()[0]
    res["old_key"], res["last_stored_bar"] = old_key, str(last) if last else None
    inst = getattr(master, "_by_key", {}).get(new_key)
    if inst is None or (inst.trading_symbol or "").upper() != symbol:
        log.error("SYMBOL|REPAIR|%s the new key %s is not in the instrument master under this trading symbol -> nothing changed", symbol, new_key)
        return {**res, "status": "key_not_in_master"}
    start = (last if last else today - timedelta(days=365 * 3))
    failed: list = []
    rows = _rows(client.historical_daily(new_key, start, today, label=symbol, failures=failed))
    if failed or not rows:
        log.error("SYMBOL|REPAIR|%s no usable candles for %s from %s (failed=%s) -> nothing changed; the next run tries again", symbol, new_key, start, bool(failed))
        return {**res, "status": "no_data"}
    newer = [r for r in rows if not last or r[0] > str(last)]
    if not newer:
        log.error("SYMBOL|REPAIR|%s the new key returns no bar after %s -> nothing changed", symbol, last)
        return {**res, "status": "no_data"}
    seam = [r for r in rows if last and r[0] == str(last)]
    factor = None
    if seam and last and float(seam[0][4]) > 0:
        with conn.cursor() as cur:
            cur.execute("select close from ohlcv_daily where symbol = %s and trade_date = %s", (symbol, last))
            st = cur.fetchone()
        if st:
            factor = round(float(st[0]) / float(seam[0][4]), 5)
    with conn.cursor() as cur:
        cur.executemany("""insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume) values (%s,%s,%s,%s,%s,%s,%s)
                           on conflict (symbol, trade_date) do nothing""", [(symbol, *r) for r in newer])
        cur.execute("update symbols set upstox_instrument_key = %s, isin = %s, updated_at = now() where symbol = %s", (new_key, isin, symbol))
    DI.ensure_schema(conn)
    DI._flag(conn, KIND, symbol, date.fromisoformat(newer[0][0]), date.fromisoformat(newer[-1][0]), "isin_change_key_repaired",
             {"old_key": old_key, "new_key": new_key, "last_stored_bar": str(last) if last else None, "bars_added": len(newer),
              "seam_factor_stored_over_fetched": factor,
              "reading": ("unadjusted history: a real price break sits between the stored bars and the new ones" if factor is not None and abs(factor - 1) <= 0.01
                          else "the fetched history is adjusted for the corporate action (factor != 1): the stored older bars are on the old scale" if factor is not None
                          else "seam not checkable (the fetch did not return the last stored bar)")})
    conn.commit()
    log.info("SYMBOL|REPAIR|%s repaired: %s -> %s, %d bars added (%s .. %s), seam factor %s", symbol, old_key, new_key, len(newer), newer[0][0], newer[-1][0], factor)
    return {**res, "status": "repaired", "bars_added": len(newer), "first_new_bar": newer[0][0], "last_new_bar": newer[-1][0], "seam_factor": factor}


def repair_all(conn, client, master, mapping: dict | None = None, today: date | None = None) -> list:
    out = []
    for sym, isin in sorted((mapping if mapping is not None else overrides()).items()):
        try:
            out.append(repair_symbol(conn, client, master, sym, isin, today))
        except Exception as exc:                                                  # noqa: BLE001
            try:
                conn.rollback()
            except Exception:                                                     # noqa: BLE001
                pass
            log.error("SYMBOL|REPAIR|%s failed: %s", sym, type(exc).__name__)
            out.append({"symbol": sym, "status": "failed", "error": type(exc).__name__})
    return out


def run_repair() -> dict:
    """Scheduler entry. Waits (logged at ERROR, retried Mon-Fri 20:05 IST) when there is no valid Upstox token. Finished = every symbol repaired or already current."""
    if not enabled():
        return {"skipped": "SYMBOL_REPAIR=off"}
    import ingest
    from upstox_client import InstrumentMaster, TokenStore, UpstoxClient
    store = TokenStore()
    if store.valid_token() is None:
        log.error("SYMBOL|REPAIR|ERROR no valid Upstox token (expires 03:30 IST daily): waiting for the next login; retried Mon-Fri 20:05 IST")
        return {"status": "waiting_for_token"}
    master = InstrumentMaster()
    master.load()
    conn = ingest.connect()
    try:
        results = repair_all(conn, UpstoxClient(store=store), master)
    finally:
        conn.close()
    log.info("SYMBOL|REPAIR|SUMMARY %s", ";".join(f"{r['symbol']}={r['status']}" for r in results))
    return {"results": results}


def schedule(scheduler, guarded, ist) -> None:
    """Once ~3 minutes after the process starts, then Mon-Fri 20:05 IST. Idempotent, so a repeat run only says `already_current`."""
    if not enabled():
        log.info("symbol_repair not scheduled (SYMBOL_REPAIR=off)")
        return
    from datetime import datetime
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=3), timezone=ist), args=["symbol_repair", run_repair], id="symbol_repair_once", replace_existing=True, misfire_grace_time=3600)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=20, minute=5, timezone=ist), args=["symbol_repair", run_repair], id="symbol_repair", replace_existing=True,
                      misfire_grace_time=3600, coalesce=True, max_instances=1)
    log.info("Scheduled symbol_repair (SYMBOL_REPAIR=on): once at start + Mon-Fri 20:05 IST")

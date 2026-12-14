"""
surge_live.py — live LTP for the Surge cards on the Trade Desk (owner's review of 6 Dec, finding 1).

READ-ONLY. The desk's surge cards come from the stored end-of-day report and have no signals row, so /signals/live (which quotes only signals in pending / triggered) has nothing for them. This
reads the symbols of the stored report (ready + watchlist, all horizons), asks Upstox for their quotes in one batched call and returns last price and day change. It writes nothing, changes no
level and reads no layer. Outside market hours Upstox returns the last traded price (the previous close): reported honestly through `is_live`, as /signals/live does.

A 20 s in-process cache keyed by the report's as-of day and the symbol set means several open tabs, or the 60 s poll of a few devices, cost one broker call per 20 s, not one each.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

log = logging.getLogger("surge.live")
IST = timezone(timedelta(hours=5, minutes=30))
CACHE_SECONDS = 20
import os

# Cap on symbols priced per call (open-trade symbols come first). 150 default; the Upstox quote call batches 100 keys, so 400 is 4 requests per refresh. Raise via SURGE_LIVE_MAX_SYMBOLS (15 Dec: D1 conversions and COILING widen the lists).
MAX_SYMBOLS = int(os.environ.get("SURGE_LIVE_MAX_SYMBOLS", "150") or 150)
_cache: dict = {"key": None, "at": 0.0, "payload": None}


def report_symbols(report: dict | None, extra=()) -> list[str]:
    """Distinct symbols on the stored report's ready and watchlist lists, ready first, capped. `extra` (the symbols of open trades, 15 Dec) come FIRST so the cap can never drop one: an open
    trade needs a live price whether or not today's report still lists the symbol."""
    seen: dict[str, None] = {}
    for s in extra or ():
        if s:
            seen.setdefault(str(s), None)
    if not report:
        return list(seen)[:MAX_SYMBOLS]
    for status in ("ready", "watchlist", "background"):                                  # the Background pool is quoted too (R-78)
        for h in (report.get("horizons") or {}).values():
            for r in h.get(status) or []:
                s = r.get("symbol")
                if s:
                    seen.setdefault(str(s), None)
    return list(seen)[:MAX_SYMBOLS]


def market_open(now: datetime) -> bool:
    return now.weekday() < 5 and 9 * 60 + 15 <= now.hour * 60 + now.minute <= 15 * 60 + 45


def parse_quotes(rows: list[tuple[str, str]], quotes: dict) -> tuple[list[dict], list[str]]:
    """rows: (symbol, instrument_key). Upstox keys the response by 'NSE_EQ:SYMBOL', not by instrument key; each quote carries instrument_token, so index on that (as /signals/live does)."""
    by_token: dict[str, dict] = {}
    by_symbol: dict[str, dict] = {}
    for response_key, value in (quotes or {}).items():
        if not isinstance(value, dict):
            continue
        token = value.get("instrument_token") or value.get("instrument_key")
        if token:
            by_token[token] = value
        name = value.get("symbol") or str(response_key).split(":")[-1]
        if name:
            by_symbol[str(name).upper()] = value
    out, unmatched = [], []
    for symbol, key in rows:
        q = by_token.get(key) or by_symbol.get(symbol.upper()) or {}
        ltp = q.get("last_price") or q.get("ltp")
        if ltp is None:
            unmatched.append(symbol)
            continue
        ltp = float(ltp)
        prev = q.get("close_price") or (q.get("ohlc") or {}).get("close")
        out.append({"symbol": symbol, "ltp": round(ltp, 2), "prev_close": round(float(prev), 2) if prev else None,
                    "change_pct": round((ltp / float(prev) - 1) * 100, 2) if prev else None})
    return out, unmatched


def build(report: dict | None, key_rows: list[tuple[str, str]], fetch_quotes, now: datetime | None = None, use_cache: bool = True, extra_symbols=()) -> dict:
    """fetch_quotes(list[instrument_key]) -> dict. Never raises: a failed fetch is reported in `error` and the cards keep their stored levels."""
    now = now or datetime.now(IST)
    syms = report_symbols(report, extra_symbols)
    cache_key = (str((report or {}).get("as_of")), tuple(sorted(s for s, _ in key_rows)))
    if use_cache and _cache["key"] == cache_key and time.time() - _cache["at"] < CACHE_SECONDS and _cache["payload"] is not None:
        return {**_cache["payload"], "cached": True}
    error, quotes = None, {}
    if key_rows:
        try:
            quotes = fetch_quotes([k for _, k in key_rows])
        except Exception as exc:                                                    # noqa: BLE001
            error = str(exc)[:200]
            log.warning("Surge live quote fetch failed: %s", error)
    out, unmatched = parse_quotes(key_rows, quotes)
    no_key = [s for s in syms if s not in {r[0] for r in key_rows}]
    mo = market_open(now)
    payload = {"is_live": bool(mo and not error and out), "market_open": mo, "as_of": now.isoformat(), "error": error, "report_as_of": (report or {}).get("as_of"),
               "requested": len(syms), "matched": len(out), "unmatched": (unmatched + no_key)[:10], "quotes": out, "cached": False}
    if unmatched or no_key:
        log.warning("Surge live: no quote for %d/%d symbols: %s", len(unmatched) + len(no_key), len(syms), (unmatched + no_key)[:10])
    if not error:
        _cache.update(key=cache_key, at=time.time(), payload=payload)
    return payload

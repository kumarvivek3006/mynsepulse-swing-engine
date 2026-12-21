"""
surge_triggers.py — INTRADAY TRIGGER MONITOR for the Surge report (owner's order of 7 Dec 2026, 12:51 IST).

The Surge funnel classifies once, at the 19:30 postclose run, so a WATCHLIST or ARMED stock that breaks out during the session stays on the Trade Desk's watchlist until
the evening: a nine-hour gap in which the breakout is invisible. This module closes it from the engine side, with no front-end change.

Every 15 minutes between 09:15 and 15:30 IST (Mon-Fri, holidays skipped) it:
  1. reads the stored report (the last completed session's), takes its WATCHLIST rows (un-broken: watchlist / watching / armed) and quotes them in one batched Upstox call;
  2. a row TRIGGERS when LTP > its trigger price: the report row's trigger_price, which for a watchlist row is the 52-week-high pivot and for an ARMED row is the buy-stop
     (pivot + 0.25%) — the same level the card already shows;
  3. on a trigger it locks entry = the actual LTP (tick-rounded), recomputes stop / T1 / T2 / R:R from that entry with the SAME level code the funnel uses (surge_report.levels_for,
     so Layer 13's structural stops are reused, not changed), records the day's volume so far against the 50-day average, and persists one row in `surge_state`;
  4. a row that already triggered is tracked, not re-triggered: its entry stays locked; `reverted` follows the live price (LTP back below the trigger) and `late_trigger`
     marks a trigger first seen at the 15:15 or 15:30 poll (the crossing happened after 15:00).
/jobs/surge-report then MERGES the surge_state rows over the stored end-of-day report (merge below): a triggered row moves from the watchlist to READY with its new levels. The
EOD funnel is not touched, and the 19:30 run still decides the next day's report from the completed bar.

TWO LEGS (owner's order of 7 Dec 2026 20:35 IST). Every watchlist row is polled (watchlist / watching / armed, all horizons). A row whose trigger type is the pullback (70-100% of the range) has two legs and
fires on EITHER: (1) PIVOT BREAK, LTP above the recent pivot (the row's trigger_price); (2) PULLBACK-RECLAIM, the stock has touched the 20EMA and LTP is above the reclaim level (20EMA + 0.25 ATR). The touch is
stateful: it is detected from the quote's day low (ohlc.low <= 20EMA) or LTP <= 20EMA, or it was already true at the report (last close <= 20EMA), and it is PERSISTED in surge_state (state WATCHING,
pullback_touched_at) so a dip between two 15-minute polls, or a restart, is not forgotten. Every other row has the single pivot leg (an ARMED row's is its buy-stop). The volume dry-up in the pullback
wording is NOT checked intraday (a partial-day volume against a full-day average would be meaningless); the leg is price-only. The quote's ohlc.low is used best-effort and its availability is reported in the heartbeat.

TOUCH DETECTION (owner's order of 7 Dec 21:11 IST), reported as touch_detection_method: 'ohlc_low' when the quote carries the day's low (ohlc.low <= 20EMA); else 'daily_low_fallback': some LTP of the last
5 polls was under yesterday's (the report bar's) daily low from ohlcv_daily AND the current LTP is within 1% of the 20EMA; else 'ltp_only' (LTP <= 20EMA at a poll). An LTP at or under the 20EMA is a
touch under every method, and a row whose report close was already at or under the 20EMA is 'report_close'. The last 5 LTPs per symbol live in engine_settings key surge_trigger_ltps (today's polls only). The
heartbeat logs the raw quote keys (quote_keys, ohlc_keys) so the real Upstox shape is on record.

Not changed anywhere: funnel classification, ARMED detection, Layer 13, the exhaustion gate's rules. Writes only `surge_state` and the heartbeat key engine_settings.surge_trigger_check.
Switch: SURGE_TRIGGER_MODE=on|off (default on). off = no cron, the check endpoint refuses, the report merge is skipped.

Edge cases (tested): gap-up at the open -> triggers on the first poll, entry = that first quote; trigger then back below by 15:30 -> stays READY, reverted=true, card text "Triggered but
reverted — entry valid only if close above ₹X"; trigger at the 15:15 / 15:30 poll -> late_trigger=true, "Fired in last 15 min — verify close behavior"; restart -> state is in the table
and a fired row is never re-fired; several stocks crossing in one poll all move together. A trigger whose recomputed risk exceeds the horizon cap (or has no usable levels) is recorded but NOT
promoted to READY — the funnel's own risk-cap rule applies to the new entry. A stock the exhaustion gate fails is routed to skipped_exhausted instead of READY, exactly as the funnel
would route a fresh breakout, using its end-of-day exhaustion values.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time as time_mod
from datetime import date, datetime, time as dtime, timedelta, timezone

import numpy as np

log = logging.getLogger("surge.triggers")
IST = timezone(timedelta(hours=5, minutes=30))
MODE = os.environ.get("SURGE_TRIGGER_MODE", "on").strip().lower()
if MODE not in ("on", "off"):
    log.error("SURGE_TRIGGER_MODE=%r is not on|off; using off", MODE)
    MODE = "off"
OPEN = dtime(9, 15)
CLOSE = dtime(15, 30)
LATE_FROM = dtime(*(int(x) for x in os.environ.get("SURGE_TRIGGER_LATE_FROM", "15:15").split(":")))
GAP_UNTIL = dtime(9, 20)                    # a trigger seen on a poll up to here crossed at the open
MAX_REPORT_AGE_DAYS = 7
HEARTBEAT_KEY = "surge_trigger_check"
LTPS_KEY = "surge_trigger_ltps"
LTP_HISTORY = 5                              # polls of LTP kept per symbol for the daily-low fallback
FALLBACK_NEAR_EMA_PCT = 1.0                  # the fallback needs the current LTP within this % of the 20EMA
STATES = ("WATCHLIST", "ARMED", "READY", "LATE", "WATCHING")
BARS_LOOKBACK = 700

DDL = """
create table if not exists surge_state (
    symbol                text        not null,
    report_date           date        not null,
    horizon               text        not null,
    state                 text        not null,
    state_changed_at      timestamptz not null default now(),
    eod_state             text,
    trigger_kind          text,
    trigger_price         numeric,
    entry_price           numeric,
    stop_price            numeric,
    t1_price              numeric,
    t2_price              numeric,
    trigger_fired_at      timestamptz,
    trigger_volume_ratio  numeric,
    reverted              boolean     not null default false,
    late_trigger          boolean     not null default false,
    fired_at_open         boolean     not null default false,
    risk_cap_violated     boolean     not null default false,
    levels                jsonb,
    note                  text,
    last_ltp              numeric,
    last_checked_at       timestamptz,
    primary key (symbol, report_date, horizon)
);
create index if not exists surge_state_fired_idx on surge_state (trigger_fired_at);
alter table surge_state add column if not exists pullback_touched_at timestamptz;
alter table surge_state add column if not exists trigger_leg text;
alter table surge_state add column if not exists touch_method text;
"""
NUMERIC = ("trigger_price", "entry_price", "stop_price", "t1_price", "t2_price", "trigger_volume_ratio", "last_ltp")
COLS = ("symbol", "report_date", "horizon", "state", "state_changed_at", "eod_state", "trigger_kind", "trigger_price", "entry_price", "stop_price", "t1_price", "t2_price",
        "trigger_fired_at", "trigger_volume_ratio", "reverted", "late_trigger", "fired_at_open", "risk_cap_violated", "levels", "note", "last_ltp", "last_checked_at", "pullback_touched_at", "trigger_leg", "touch_method")


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def _px(x) -> str:
    return f"{x:,.2f}"


def _jsonable(x):
    return json.loads(json.dumps(x, default=str))


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def in_window(now: datetime) -> bool:
    """09:15 - 15:30 IST, Mon-Fri, to the minute. (Holidays are the caller's check: the calendar needs the database.)"""
    now = now.astimezone(IST)
    return now.weekday() < 5 and OPEN <= now.time().replace(second=0, microsecond=0) <= CLOSE


def is_late(now: datetime) -> bool:
    """A trigger first seen at the 15:15 or 15:30 poll crossed after 15:00 (the polls are 15 minutes apart)."""
    return now.astimezone(IST).time().replace(second=0, microsecond=0) >= LATE_FROM


def is_open_poll(now: datetime) -> bool:
    return now.astimezone(IST).time().replace(second=0, microsecond=0) <= GAP_UNTIL


# ---------------------------------------------------------------------------------------------- what to watch, and when it fires (pure)
def usable_report(report: dict | None, now: datetime) -> tuple[date | None, str | None]:
    """(as_of, None) when the stored report can be monitored today, else (None, reason). The report must be a finished one from BEFORE today: a report whose as_of is today already
    contains today's close, so there is nothing left to watch intraday."""
    if not report:
        return None, "no_report"
    if report.get("state") != "done":
        return None, f"report_state_{report.get('state')}"
    try:
        as_of = date.fromisoformat(str(report.get("as_of"))[:10])
    except ValueError:
        return None, "report_as_of_unreadable"
    today = now.astimezone(IST).date()
    if as_of >= today:
        return None, "report_is_current_day"
    if (today - as_of).days > MAX_REPORT_AGE_DAYS:
        return None, "report_stale"
    return as_of, None


def monitored(report: dict) -> list[dict]:
    """One item per WATCHLIST row of the report, any horizon: {symbol, horizon, kind, trigger_price, eod_state, row, pullback}. kind 'armed_buystop' for an ARMED row (its trigger is the buy-stop), else
    'breakout' (the pivot). `pullback` is {ema20, reclaim, touched_at_report} for a pullback-type row (the second leg) and None otherwise. Rows without a usable trigger price are left out."""
    out = []
    for hn, h in (report.get("horizons") or {}).items():
        for r in (h.get("watchlist") or []) + (h.get("background") or []):             # R-78: the Background pool is watched too, so a trigger from it is promoted the minute it fires
            sym = r.get("symbol")
            tp = _f(r.get("trigger_price")) or _f(r.get("entry_price"))
            if not sym or tp is None or tp <= 0:
                continue
            if r.get("trigger_monitor") is False:                                       # an explicit opt-out of the monitor
                continue
            ss = r.get("setup_state")
            pb = None
            z = r.get("pullback_zone") or {}
            if ss != "armed" and r.get("trigger_type") == "pullback_20ema" and _f(z.get("ema20")) and _f(z.get("reclaim")):
                lc = _f(r.get("last_close"))
                pb = {"ema20": _f(z["ema20"]), "reclaim": _f(z["reclaim"]), "touched_at_report": bool(lc is not None and lc <= _f(z["ema20"]))}
            out.append({"symbol": str(sym), "horizon": str(r.get("horizon") or hn), "kind": "armed_buystop" if ss == "armed" else "breakout", "trigger_price": tp,
                        "eod_state": {"armed": "ARMED", "watching": "WATCHING"}.get(ss, "WATCHLIST"), "row": r, "pullback": pb})
    return out


def touch_method_for(low: float | None, daily_low: float | None, hist: list | None) -> str:
    """Which detection applies to a symbol on this poll: the quote's day low, else the daily-low fallback (needs yesterday's low and some LTP history), else LTP only."""
    if low is not None:
        return "ohlc_low"
    if daily_low is not None and hist:
        return "daily_low_fallback"
    return "ltp_only"


def evaluate(item: dict, ltp: float | None, prior: dict | None, now: datetime, low: float | None = None, daily_low: float | None = None, hist: list | None = None) -> dict:
    """Decide what this poll does for one item. prior = its surge_state row if it has one (a fired row, or a row that only records the pullback touch). low = the day's low so far, if the quote has it.
      no_quote  nothing known, nothing changed
      wait      neither leg is met
      touch     the 20EMA was touched for the first time (persist it); the reclaim is not there yet
      fire      a leg is met and the row has not fired: leg 'pivot_break' (LTP above the pivot) or 'pullback_reclaim' (touched, and LTP above the reclaim); entry = the tick-rounded LTP
      track     already fired: only the live reverted flag moves (the entry never does)"""
    tp = item["trigger_price"]
    if prior is not None and prior.get("trigger_fired_at") is not None:
        ref = prior.get("trigger_price") or tp                                          # the fired leg's own price
        if ltp is None:
            return {"action": "track", "reverted": None}
        return {"action": "track", "reverted": bool(ltp < ref)}
    if ltp is None:
        return {"action": "no_quote"}
    if ltp > tp:                                                                         # the pivot leg wins when both are met
        return {"action": "fire", "leg": "pivot_break", "price": tp, "entry": _tick(ltp), "late": is_late(now), "at_open": is_open_poll(now)}
    pb = item.get("pullback")
    if pb:
        recorded = prior is not None and prior.get("pullback_touched_at") is not None
        method = touch_method_for(low, daily_low, hist)
        ema = pb["ema20"]
        if ltp <= ema:
            seen_now = True                                                              # an LTP at or under the 20EMA is a touch under every method
        elif method == "ohlc_low":
            seen_now = 0 < low <= ema and low <= ltp
        elif method == "daily_low_fallback":
            seen_now = min(list(hist) + [ltp]) < daily_low and abs(ltp / ema - 1.0) * 100.0 <= FALLBACK_NEAR_EMA_PCT
        else:
            seen_now = False
        touched = pb["touched_at_report"] or recorded or seen_now
        used = (prior or {}).get("touch_method") if recorded and not seen_now else ("report_close" if pb["touched_at_report"] and not seen_now else method)
        if touched and ltp > pb["reclaim"]:
            return {"action": "fire", "leg": "pullback_reclaim", "price": pb["reclaim"], "entry": _tick(ltp), "late": is_late(now), "at_open": is_open_poll(now), "method": used}
        if seen_now and not recorded and not pb["touched_at_report"]:
            return {"action": "touch", "method": method}
    return {"action": "wait"}


def volume_ratio(day_volume, b, j) -> float | None:
    """Volume traded so far today over the 50-session average of completed days ending at bar j. PARTIAL-DAY: a 10:00 trigger is measured against a whole day's average, so it reads low by
    construction; compare it with the poll time, not with the funnel's full-day relvol."""
    if day_volume is None or b is None or j is None or j < 49:
        return None
    avg = float(np.mean(b.v[j - 49:j + 1]))
    return round(float(day_volume) / avg, 2) if avg > 0 else None


def fire_levels(item: dict, entry: float, b, j) -> tuple[dict | None, str | None]:
    """Levels for the new entry through the funnel's own function. (pack, None) or (None, reason). pack = {lv, method, phase1, fallback}. Returns None with a reason when the risk
    would exceed the horizon cap (the funnel rejects such rows) or no levels exist."""
    import surge_report as R
    hn = item["horizon"]
    if hn not in R.STOP_ATR:
        return None, f"unknown_horizon_{hn}"
    trig = dict(item["row"].get("trigger") or {"status": "watchlist"})
    lv, lvi = R.levels_for(b, j, entry, hn, trig)
    if lv is None:
        return None, "no_levels_at_new_entry"
    live = None
    rl = item["row"].get("v3c_live")
    if rl and rl.get("source") == "tag_levels":                                         # R-119 SURGE_TAG_LEVELS=on: the fire's levels are the tag's own at the fire's entry
        import surge_taglv as TL
        lv2, ti = TL.apply(lv, b, j, hn, R.RISK_CAP, None, False, None)
        if ti is not None:
            live = {**rl, **{k: ti[k] for k in ("l13_stop", "l13_risk_pct", "stop", "t1", "t2", "risk_pct", "over_live_cap", "l13_over_cap", "sizedown_factor", "notional_x", "tag")}, "at_fire": True}
            lv = lv2
    elif rl:                                                                            # SURGE_V3C_STOP=on: the report row carried the wider Trend-desk stop, so the fire's levels get the same buffer (and the cap is a size-down)
        import surge_v3c as V3C
        if V3C.modes().get("stop") == "on":
            w = V3C.widen_levels(lv, b, j, hn, float(rl.get("k_atr") or V3C.STOP_K["trend"]))
            if w is not None:
                cap = R.RISK_CAP[hn]
                live = {**rl, "l13_stop": lv["stop_price"], "l13_risk_pct": lv.get("risk_pct"), "stop": w["stop_price"], "risk_pct": w["risk_pct"], "over_live_cap": bool(w["risk_pct"] > cap),
                        "l13_over_cap": bool(lv.get("risk_pct") is not None and lv["risk_pct"] > cap), "sizedown_factor": round(min(1.0, cap / w["risk_pct"]), 3) if w["risk_pct"] else 1.0,
                        "notional_x": round(float(lv["risk_pct"]) / w["risk_pct"], 3) if w["risk_pct"] and lv.get("risk_pct") else None, "at_fire": True}
                lv = w
    pack = _jsonable({"lv": lv, "v3c_live": live, "method": lvi["method"], "fallback": lvi["fallback"],
                      "phase1": {k: lvi["phase1"][k] for k in ("stop_price", "t1_price", "t2_price", "risk_pct", "rr_to_t1", "stop_basis")} if lvi["method"] == "structural" and lvi["phase1"] else None})
    if live is None and lv["risk_pct"] > R.RISK_CAP[hn]:
        return pack, f"risk {lv['risk_pct']}% exceeds the {hn} cap of {R.RISK_CAP[hn]}% at the new entry"
    return pack, None


# ---------------------------------------------------------------------------------------------- storage
_ensured: set = set()
_ensure_lock = threading.Lock()
ENSURE_LOCK_ID = 7001042                      # pg advisory lock id for the surge_state DDL


class PgStore:
    """surge_state and the heartbeat, over a psycopg connection. The table creates itself (the owner runs no SQL)."""

    def __init__(self, conn):
        self.conn = conn

    def _ensure_key(self) -> str:
        """One key per database. A connection without .info (the test doubles) is keyed by itself, so a fresh double always runs the DDL."""
        info = getattr(self.conn, "info", None)
        try:
            return f"{info.host}:{info.port}/{info.dbname}"
        except AttributeError:
            return f"conn:{id(self.conn)}"

    def ensure(self) -> None:
        """Self-creating (the owner runs no SQL). ONCE PER PROCESS AND DATABASE: it used to run at every merged_report request, and two concurrent requests deadlocked on the table lock
        (14 Dec 09:55 IST, psycopg DeadlockDetected, the end-of-day report was served unchanged for that request). The advisory lock serialises the first run across processes; a deadlock on it
        is rolled back and retried, never raised."""
        key = self._ensure_key()
        if key in _ensured:
            return
        with _ensure_lock:
            if key in _ensured:
                return
            last = None
            for attempt in range(3):
                try:
                    with self.conn.cursor() as cur:
                        if self._has_advisory():
                            cur.execute("select pg_advisory_xact_lock(%s)", (ENSURE_LOCK_ID,))
                        cur.execute(DDL)
                    self.conn.commit()
                    _ensured.add(key)
                    return
                except Exception as exc:                                                    # noqa: BLE001
                    last = exc
                    try:
                        self.conn.rollback()
                    except Exception:                                                       # noqa: BLE001
                        pass
                    if "Deadlock" not in type(exc).__name__ and "deadlock" not in str(exc).lower():
                        raise
                    log.warning("surge_state DDL deadlock (attempt %s of 3); retrying", attempt + 1)
            raise last

    def _has_advisory(self) -> bool:
        return getattr(self.conn, "info", None) is not None

    def _rows(self, cur) -> list[dict]:
        names = [d[0] for d in cur.description]
        out = []
        for r in cur.fetchall():
            d = dict(zip(names, r))
            for k in NUMERIC:
                d[k] = _f(d.get(k))
            if isinstance(d.get("levels"), str):
                d["levels"] = json.loads(d["levels"])
            out.append(d)
        return out

    def states(self, report_date: date) -> dict:
        with self.conn.cursor() as cur:
            cur.execute(f"select {', '.join(COLS)} from surge_state where report_date = %s", (report_date,))
            return {(d["symbol"], d["horizon"]): d for d in self._rows(cur)}

    def fired_on(self, day: date) -> list[dict]:
        """Triggers whose crossing was seen on this IST calendar day (any report_date): lets the evening report say which of its READY rows had fired intraday."""
        with self.conn.cursor() as cur:
            cur.execute(f"select {', '.join(COLS)} from surge_state where trigger_fired_at is not null and (trigger_fired_at at time zone 'Asia/Kolkata')::date = %s", (day,))
            return self._rows(cur)

    def insert_fire(self, rec: dict) -> bool:
        vals = [json.dumps(rec[c], default=str) if c == "levels" and rec[c] is not None else rec[c] for c in COLS]
        ph = ", ".join("%s::jsonb" if c == "levels" else "%s" for c in COLS)
        with self.conn.cursor() as cur:
            sets = ", ".join(f"{c} = excluded.{c}" for c in COLS if c not in ("symbol", "report_date", "horizon", "pullback_touched_at"))
            cur.execute(f"insert into surge_state ({', '.join(COLS)}) values ({ph}) on conflict (symbol, report_date, horizon) do update set {sets}, "          # a touch-only row is upgraded to the fired row; a fired row never is
                        f"pullback_touched_at = coalesce(surge_state.pullback_touched_at, excluded.pullback_touched_at) where surge_state.trigger_fired_at is null", vals)
            n = cur.rowcount
        self.conn.commit()
        return n == 1

    def touch(self, symbol: str, report_date: date, horizon: str, eod_state: str, ltp: float, now: datetime, method: str | None = None) -> None:
        """Record the first touch of the 20EMA (state WATCHING, nothing fired). Idempotent: the first touch time and method are kept."""
        with self.conn.cursor() as cur:
            cur.execute("insert into surge_state (symbol, report_date, horizon, state, eod_state, pullback_touched_at, touch_method, last_ltp, last_checked_at) values (%s, %s, %s, 'WATCHING', %s, %s, %s, %s, %s) "
                        "on conflict (symbol, report_date, horizon) do update set touch_method = case when surge_state.pullback_touched_at is null then excluded.touch_method else surge_state.touch_method end, "
                        "pullback_touched_at = coalesce(surge_state.pullback_touched_at, excluded.pullback_touched_at) "
                        "where surge_state.trigger_fired_at is null", (symbol, report_date, horizon, eod_state, now, method, ltp, now))
        self.conn.commit()

    def daily_lows(self, symbols: list[str], as_of: date) -> dict:
        """symbol -> the adjusted daily low of the report's bar (yesterday's low from the intraday point of view), for the daily-low fallback."""
        with self.conn.cursor() as cur:
            cur.execute("select symbol, adj_low from ohlcv_daily where trade_date = %s and symbol = any(%s)", (as_of, symbols))
            return {r[0]: _f(r[1]) for r in cur.fetchall() if _f(r[1]) is not None}

    def read_ltps(self) -> dict:
        with self.conn.cursor() as cur:
            cur.execute("select value from engine_settings where key = %s", (LTPS_KEY,))
            r = cur.fetchone()
        return {} if not r else (r[0] if isinstance(r[0], dict) else json.loads(r[0]))

    def write_ltps(self, blob: dict) -> None:
        with self.conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) on conflict (key) do update set value = excluded.value, updated_at = now()",
                        (LTPS_KEY, json.dumps(blob, default=str)))
        self.conn.commit()

    def track(self, symbol: str, report_date: date, horizon: str, ltp: float, reverted: bool | None, now: datetime) -> None:
        with self.conn.cursor() as cur:
            cur.execute("update surge_state set last_ltp = %s, last_checked_at = %s, reverted = coalesce(%s, reverted) where symbol = %s and report_date = %s and horizon = %s",
                        (ltp, now, reverted, symbol, report_date, horizon))
        self.conn.commit()

    def heartbeat(self, summary: dict) -> None:
        with self.conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) on conflict (key) do update set value = excluded.value, updated_at = now()",
                        (HEARTBEAT_KEY, json.dumps(summary, default=str)))
        self.conn.commit()

    def read_heartbeat(self) -> dict | None:
        with self.conn.cursor() as cur:
            cur.execute("select value from engine_settings where key = %s", (HEARTBEAT_KEY,))
            r = cur.fetchone()
        return None if not r else (r[0] if isinstance(r[0], dict) else json.loads(r[0]))

    def instrument_keys(self, symbols: list[str]) -> list[tuple[str, str]]:
        with self.conn.cursor() as cur:
            cur.execute("select symbol, upstox_instrument_key from symbols where symbol = any(%s) and upstox_instrument_key is not null", (symbols,))
            return [(r[0], r[1]) for r in cur.fetchall()]

    def bars_for(self, symbol: str, as_of: date):
        """(Bars, index of the as_of bar) from the stored adjusted daily history up to the report's day. (None, reason) when it cannot be built."""
        import pandas as pd
        import e2_features as F
        with self.conn.cursor() as cur:
            cur.execute("select trade_date, adj_open, adj_high, adj_low, adj_close, volume from ohlcv_daily where symbol = %s and trade_date <= %s order by trade_date desc limit %s",
                        (symbol, as_of, BARS_LOOKBACK))
            rows = cur.fetchall()[::-1]
        if len(rows) < F.MIN_BARS:
            return None, f"only_{len(rows)}_bars"
        df = pd.DataFrame(rows, columns=["trade_date", "open", "high", "low", "close", "volume"])
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        for c in ("open", "high", "low", "close", "volume"):
            df[c] = df[c].astype(float)
        b = F.compute_features(symbol, df)
        if b is None:
            return None, "features_unavailable"
        j = len(df) - 1
        if b.date[j] != np.datetime64(as_of, "D"):
            return None, f"no_bar_on_{as_of}"
        return b, j


def _quote_map(key_rows: list[tuple[str, str]], quotes: dict) -> dict:
    """symbol -> its raw quote dict, matched the way surge_live.parse_quotes matches prices."""
    by_token, by_symbol = {}, {}
    for response_key, v in (quotes or {}).items():
        if not isinstance(v, dict):
            continue
        tok = v.get("instrument_token") or v.get("instrument_key")
        if tok:
            by_token[tok] = v
        by_symbol[str(v.get("symbol") or str(response_key).split(":")[-1]).upper()] = v
    return {sym: (by_token.get(key) or by_symbol.get(sym.upper()) or {}) for sym, key in key_rows}


def _volumes(key_rows: list[tuple[str, str]], quotes: dict) -> dict:
    """symbol -> day volume so far."""
    out = {}
    for sym, q in _quote_map(key_rows, quotes).items():
        vol = q.get("volume")
        if vol is not None:
            out[sym] = _f(vol)
    return out


def _lows(key_rows: list[tuple[str, str]], quotes: dict) -> dict:
    """symbol -> the day's low so far (quote ohlc.low), where the quote carries a positive one. Used only to catch a touch of the 20EMA between two polls."""
    out = {}
    for sym, q in _quote_map(key_rows, quotes).items():
        o = q.get("ohlc")
        v = _f(o.get("low")) if isinstance(o, dict) else None
        if v is not None and v > 0:
            out[sym] = v
    return out


def _l12_gate(it: dict, d: dict, pack, note, b, j, day_volume, now: datetime, as_of, mode: str):
    """Layer 12 completion (surge_l12.py) for one fire the monitor is about to record. off: nothing. shadow: compute and LOG only (returns None, so nothing changes).
    on: returns the verdict; a verdict that is not `triggered` stops the insert (NOT TRIGGERED, reason logged). An error inside Layer 12 under `on` is NOT TRIGGERED too (loud, never a pass)."""
    if mode == "off":
        return None
    import surge_l12 as L12
    import surge_v3 as V3
    try:
        v = L12.fire_verdict(it, d, pack, note, b, j, day_volume, now, as_of, now.astimezone(IST).date())
    except Exception as exc:                                                            # noqa: BLE001
        log.exception("layer 12 verdict for %s/%s failed", it["symbol"], it["horizon"])
        v = {"triggered": False, "reasons": ["l12_error"], "error": f"{type(exc).__name__}: {exc}"[:120]}
    V3.emit("L12", {"mode": mode, "symbol": it["symbol"], "horizon": it["horizon"], "leg": d.get("leg"), "entry": d.get("entry"), "at": now.isoformat(), "triggered": v["triggered"], "reasons": v["reasons"],
                    "volume": v.get("volume"), "validity": v.get("validity"), "levels": v.get("levels"), "live_outcome": "promoted" if (pack is not None and note is None) else "recorded_not_promoted"})
    return v if mode == "on" else None


# ---------------------------------------------------------------------------------------------- one poll
def poll(report: dict, store, key_rows: list[tuple[str, str]], fetch_quotes, now: datetime, bars_for=None) -> dict:
    """One monitoring poll against the stored report. Returns the summary that is also written to the heartbeat. RAISES when there was something to watch and no quote came back, or the
    quote call itself failed (a dead token must show as a failed slot, not as a quiet market)."""
    import surge_live as SL
    as_of, why = usable_report(report, now)
    if as_of is None:
        return {"status": "skipped", "reason": why, "at": now.isoformat()}
    items = monitored(report)
    if not items:
        return {"status": "ok", "at": now.isoformat(), "report_as_of": str(as_of), "monitored": 0, "quotes": 0, "fired": [], "tracked": 0, "reverted": 0, "missing": []}
    t_poll = time_mod.perf_counter()
    wanted = {i["symbol"] for i in items}
    rows = [(s, k) for s, k in key_rows if s in wanted]
    t_q = time_mod.perf_counter()
    quotes = fetch_quotes([k for _, k in rows]) if rows else {}
    quotes_ms = round((time_mod.perf_counter() - t_q) * 1000.0, 1)
    parsed, unmatched = SL.parse_quotes(rows, quotes)
    ltp = {q["symbol"]: q["ltp"] for q in parsed}
    vols = _volumes(rows, quotes)
    lows = _lows(rows, quotes)
    no_key = sorted(wanted - {s for s, _ in rows})
    if not ltp:
        raise RuntimeError(f"surge_trigger_no_quotes: 0 of {len(wanted)} symbols quoted ({len(no_key)} without an instrument key)")
    prior = store.states(as_of)
    pb_syms = sorted({i["symbol"] for i in items if i.get("pullback")})
    day = str(now.astimezone(IST).date())
    try:                                                                                 # the daily-low fallback's inputs; a failure leaves the symbols on ltp_only, loudly
        blob = store.read_ltps() if hasattr(store, "read_ltps") else {}
        hist = blob.get("ltps", {}) if blob.get("day") == day else {}
        dlows = store.daily_lows(pb_syms, as_of) if pb_syms and hasattr(store, "daily_lows") else {}
    except Exception:                                                                    # noqa: BLE001
        log.exception("fallback inputs (ltp history / daily lows) unavailable")
        hist, dlows = {}, {}
    bars_for = bars_for or (lambda sym: store.bars_for(sym, as_of))
    cache: dict = {}
    fired, tracked, reverted, problems, touches = [], 0, 0, [], []
    import surge_v3 as V3
    l12_mode = V3.resolve("l12")
    l12_blocked: list[dict] = []
    methods = {"ohlc_low": 0, "daily_low_fallback": 0, "ltp_only": 0}
    qmap = _quote_map(rows, quotes)
    quote_keys = sorted({k for q in qmap.values() for k in q})
    ohlc_keys = sorted({k for q in qmap.values() if isinstance(q.get("ohlc"), dict) for k in q["ohlc"]})
    for it in items:
        sym, hn = it["symbol"], it["horizon"]
        px = ltp.get(sym)
        p = prior.get((sym, hn))
        h5 = list(hist.get(sym) or [])[-LTP_HISTORY:]
        if it.get("pullback") and px is not None:
            methods[touch_method_for(lows.get(sym), dlows.get(sym), h5)] += 1
        d = evaluate(it, px, p, now, lows.get(sym), dlows.get(sym), h5)
        if d["action"] == "touch":
            store.touch(sym, as_of, hn, it["eod_state"], px, now, d.get("method"))
            touches.append(f"{sym}/{hn}")
            continue
        if d["action"] == "track":
            tracked += 1
            reverted += 1 if (d["reverted"] if d["reverted"] is not None else p.get("reverted")) else 0
            if px is not None:
                store.track(sym, as_of, hn, px, d["reverted"], now)
            continue
        if d["action"] != "fire":
            continue
        if sym not in cache:
            try:
                cache[sym] = bars_for(sym)
            except Exception as exc:                                                    # noqa: BLE001
                log.exception("bars for %s failed", sym)
                cache[sym] = (None, f"{type(exc).__name__}: {exc}"[:120])
        b, j = cache[sym]
        pack, note, vr = None, None, None
        if b is None:
            note = f"levels_unavailable: {j}"
        else:
            try:
                pack, note = fire_levels(it, d["entry"], b, j)
                vr = volume_ratio(vols.get(sym), b, j)
            except Exception as exc:                                                    # noqa: BLE001
                log.exception("levels for %s/%s failed", sym, hn)
                pack, note = None, f"levels_failed: {type(exc).__name__}"
        v3 = _l12_gate(it, d, pack, note, b, j, vols.get(sym), now, as_of, l12_mode)
        if v3 is not None and not v3["triggered"]:                                      # Layer 12 `on`: NOT TRIGGERED, nothing is written, the next poll asks again
            l12_blocked.append({"symbol": sym, "horizon": hn, "leg": d["leg"], "reasons": v3["reasons"]})
            try:                                                                        # comparator: the READY row 79e24f4 would have written for this fire
                import surge_v3_cmp as CMP
                lv_ = (pack or {}).get("lv") or {}
                CMP.trigger_blocked([l12_blocked[-1]], {(sym, hn): {"entry_price": d["entry"], "trigger_price": d["price"], "stop_price": lv_.get("stop_price") if pack else None,
                                                                     "t1_price": lv_.get("t1_price") if pack else None, "t2_price": lv_.get("t2_price") if pack else None, "note": note}})
            except Exception:                                                           # noqa: BLE001
                log.exception("comparator (trigger) failed")
            problems.append(f"{sym}/{hn}: NOT TRIGGERED ({', '.join(v3['reasons'])})")
            continue
        ok = pack is not None and note is None
        lv = (pack or {}).get("lv") or {}
        rec = {"symbol": sym, "report_date": as_of, "horizon": hn, "state": "READY", "state_changed_at": now, "eod_state": it["eod_state"], "trigger_kind": it["kind"] if d["leg"] == "pivot_break" else "pullback_reclaim",
               "trigger_price": d["price"], "entry_price": d["entry"], "stop_price": lv.get("stop_price") if pack else None, "t1_price": lv.get("t1_price") if pack else None,
               "t2_price": lv.get("t2_price") if pack else None, "trigger_fired_at": now, "trigger_volume_ratio": vr, "reverted": False, "late_trigger": d["late"], "fired_at_open": d["at_open"],
               "risk_cap_violated": bool(pack is not None and note is not None), "levels": pack, "note": note, "last_ltp": px, "last_checked_at": now,
               "pullback_touched_at": (p or {}).get("pullback_touched_at"), "trigger_leg": d["leg"], "touch_method": d.get("method")}
        if store.insert_fire(rec):
            if ok and getattr(store, "conn", None) is not None:                         # Item 9a: the locked history row (SURGE_V3_LEVELS shadow / on); add-only, never raises
                import surge_levels as LV
                LV.record_fire(store.conn, rec)
                import surge_trades as TR                                               # Item 9b: the algorithmic shadow trade (SURGE_V3_TRADES, default off); add-only, never raises
                TR.register_fire(store.conn, rec)
            if (it["row"].get("triage") or {}).get("state") == "background":           # R-78: the audit line of an intraday promotion from the Background pool
                log.info("SURGE|TRIAGE|INTRADAY|%s", json.dumps({"symbol": sym, "horizon": hn, "trigger": rec["trigger_kind"], "leg": d["leg"], "trigger_price": d["price"], "ltp": px, "time": now.isoformat(timespec="seconds"),
                                                                    "promoted": ok, "previous": "background"}, sort_keys=True, separators=(",", ":"), default=str))
            fired.append({"symbol": sym, "horizon": hn, "kind": rec["trigger_kind"], "leg": d["leg"], "trigger_price": d["price"], "ltp": px, "entry": d["entry"], "late": d["late"], "at_open": d["at_open"],
                          "promoted": ok, "note": note, "volume_ratio": vr})
        if note:
            problems.append(f"{sym}/{hn}: {note}")
    try:                                                                                 # keep the last LTP_HISTORY polls of every polled symbol, today's only
        if hasattr(store, "write_ltps"):
            store.write_ltps({"day": day, "ltps": {s: (list(hist.get(s) or []) + [px])[-LTP_HISTORY:] for s, px in ltp.items() if px is not None}})
    except Exception:                                                                    # noqa: BLE001
        log.exception("could not store the ltp history")
    top = max(methods, key=lambda m: (methods[m], m == "ohlc_low", m == "daily_low_fallback")) if any(methods.values()) else None
    return {"status": "ok", "at": now.isoformat(), "report_as_of": str(as_of), "monitored": len(items), "symbols": len(wanted), "quotes": len(ltp), "missing": (unmatched + no_key)[:20],
            "touch_detection_method": top, "touch_methods": methods, "quote_keys": quote_keys, "ohlc_keys": ohlc_keys, "ohlc_low_present": len(lows), "daily_lows_loaded": len(dlows),
            "legs": {"pivot": len(items), "pullback": sum(1 for i in items if i.get("pullback")), "triggers_watched": len(items) + sum(1 for i in items if i.get("pullback"))},
            "timing": {"quotes_ms": quotes_ms, "poll_ms": round((time_mod.perf_counter() - t_poll) * 1000.0, 1), "instruments_requested": len(rows)},
            "low_quotes": len(lows), "new_touches": touches[:20], "fired": fired, "tracked": tracked, "reverted": reverted, "problems": problems[:20],
            **({"l12_blocked": l12_blocked[:20]} if l12_mode == "on" else {})}


def run(conn, fetch_quotes, now: datetime | None = None, report: dict | None = None) -> dict:
    """The scheduled / manual entry point. Outside the session it refuses (a quote before 09:15 or after 15:30 is the previous close, and must never fire a trigger)."""
    now = (now or datetime.now(IST)).astimezone(IST)
    if MODE != "on":
        return {"status": "skipped", "reason": "mode_off", "at": now.isoformat()}
    if not in_window(now):
        return {"status": "skipped", "reason": "outside_market_hours", "at": now.isoformat()}
    import surge_report as R
    store = PgStore(conn)
    store.ensure()
    if report is None:
        report = R.read_latest(conn)
    key_rows = []
    as_of, why = usable_report(report, now)
    if as_of is not None:
        syms = sorted({i["symbol"] for i in monitored(report)})
        key_rows = store.instrument_keys(syms) if syms else []
    out = poll(report, store, key_rows, fetch_quotes, now)
    try:
        store.heartbeat(out)
    except Exception:                                                                   # noqa: BLE001
        conn.rollback()
        log.exception("could not store the trigger-check heartbeat")
    for f in out.get("fired") or []:
        log.warning("SURGE|TRIGGER|FIRED %s/%s ltp %s entry %s (%s %s %s)%s%s%s", f["symbol"], f["horizon"], f["ltp"], f["entry"], f.get("leg"), f["kind"], f["trigger_price"],
                    " LATE" if f["late"] else "", " AT-OPEN" if f["at_open"] else "", f" NOT-PROMOTED: {f['note']}" if f["note"] else "")
    log.info("SURGE|TRIGGER|CHECK %s", json.dumps({k: v for k, v in out.items() if k not in ("fired",)}, default=str))
    return out


# ---------------------------------------------------------------------------------------------- merge into the report (pure)
def _ist(dt):
    return dt.astimezone(IST) if isinstance(dt, datetime) else dt


def _flags(status: str, st: dict | None, now: datetime) -> dict:
    """The intraday fields every row carries. status: pending | fired_intraday | fired_eod."""
    f = {"intraday_trigger_status": status, "trigger_fired_at": None, "reverted": False, "late_trigger": False, "minutes_since_trigger": None, "intraday_note": None}
    if st is None or st.get("trigger_fired_at") is None:
        return f
    at = _ist(st["trigger_fired_at"])
    f.update(trigger_fired_at=at.isoformat(), reverted=bool(st.get("reverted")), late_trigger=bool(st.get("late_trigger")))
    n = now.astimezone(IST)
    if at.date() == n.date():
        end = min(n, datetime.combine(n.date(), CLOSE, tzinfo=IST))
        f["minutes_since_trigger"] = max(0, int((end - at).total_seconds() // 60))
    notes = []
    if st.get("reverted"):
        notes.append(f"Triggered but reverted — entry valid only if close above ₹{_px(st['trigger_price'])}")
    if st.get("late_trigger"):
        notes.append("Fired in last 15 min — verify close behavior")
    if st.get("fired_at_open"):
        notes.append("Opened above the trigger (gap-up): entry is the first quote")
    if st.get("note"):
        notes.append(st["note"])
    f["intraday_note"] = "; ".join(notes) or None
    return f


def promote(row: dict, st: dict, now: datetime) -> dict:
    """The READY row a triggered watchlist row becomes: the original's identity and scores, the recomputed entry / stop / targets, labels that say when and at what price it triggered."""
    import surge_report as R
    pack = st["levels"]
    lv = pack["lv"]
    new = {**row, **lv}
    if pack.get("v3c_live"):                                                            # SURGE_V3C_STOP=on: the fire's own widened levels replace the report-time record (the row's size is as the report sized it)
        new["v3c_live"] = pack["v3c_live"]
    fired = _ist(st["trigger_fired_at"])
    entry, trig_px = st["entry_price"], st["trigger_price"]
    new["levels_method"] = pack["method"]
    new["l13_fallback"] = pack.get("fallback")
    new["trail_plan"] = lv.get("trail_plan_text") if pack["method"] == "structural" else R.TRAIL_PLAN
    if pack["method"] == "structural" and pack.get("phase1"):
        new["phase1_levels"] = pack["phase1"]
    new.pop("l13", None)
    new.update(status="ready", setup_state="fresh", trigger_status="confirmed", fill_status="on_trigger", fill_estimate="on_trigger", trigger_date=str(fired.date()), fill_date=str(fired.date()),
               trigger_price=trig_px, estimated_fill=entry, fill_price_estimate=entry, breakout_pivot=trig_px, sessions_since_breakout=0,
               extension_pct=round(100.0 * (entry / trig_px - 1.0), 2) if trig_px else None, risk_pct_cap_violated=False,
               trigger_label=f"Trigger: ₹{_px(trig_px)} crossed {fired:%H:%M} IST (intraday)", fill_label=f"Fill: ₹{_px(entry)} (LTP at trigger, intraday)",
               trigger_volume_ratio=st.get("trigger_volume_ratio"), trigger_leg=st.get("trigger_leg") or "pivot_break", trigger_type="breakout_confirmed", trigger_group="ready", trigger_monitor=False)
    try:                                                                                # Item 9a: the fire lock IS the original; no trail is applied until Item 9b (SURGE_V3_LEVELS on)
        import surge_levels as LV
        if LV.mode() == "on":
            e_, s_, t1_, t2_ = (new.get(k) for k in ("entry_price", "stop_price", "t1_price", "t2_price"))
            new.update(LV.original_fields(e_, s_, t1_, t2_, "intraday_fire", fired.date()), **LV.current_fields(e_, s_, t1_, t2_, "original_untrailed"), **LV.where_now(e_, s_, st.get("last_ltp")))
    except Exception:                                                                   # noqa: BLE001
        log.exception("SURGE|LEVELS|ERROR promote annotation")
    flags = _flags("fired_intraday", st, now)
    pull = new["trigger_leg"] == "pullback_reclaim"
    if pull:
        tt = _ist(st["pullback_touched_at"]) if st.get("pullback_touched_at") else None
        new.update(trigger_type="pullback_reclaim_confirmed", trigger_label=f"Trigger: 20EMA reclaimed above ₹{_px(trig_px)} at {fired:%H:%M} IST (intraday)")
        base = (f"Pullback to the 20EMA{f' (touched {tt:%H:%M} IST)' if tt else ' (already at the report close)'} and reclaimed above ₹{_px(trig_px)} at {fired:%H:%M} IST; "
                f"entry ₹{_px(entry)} (LTP at trigger), stop and targets recomputed from it.")
    else:
        base = f"Triggered intraday {fired:%H:%M} IST above ₹{_px(trig_px)}; entry ₹{_px(entry)} (LTP at trigger), stop and targets recomputed from it."
    new["trigger_condition"] = base + (f" {flags['intraday_note']}." if flags["intraday_note"] else "") + (f" {row['size_note']}" if row.get("size_note") else "")
    new.update(flags)
    return new


def merge(report: dict | None, states: dict, carry: list | None = None, now: datetime | None = None, heartbeat: dict | None = None) -> dict | None:
    """The stored end-of-day report with the intraday triggers laid over it. Returns a new dict; the input is not modified.
    states: (symbol, horizon) -> surge_state row for THIS report's date. carry: surge_state rows whose crossing happened on this report's own session day (the evening report, whose READY rows
    include the stocks that triggered intraday).
      - a watchlist row with a fired state moves to READY with the recomputed levels, unless its new risk exceeds the cap or it has no levels (stays on the watchlist, flagged),
        or the exhaustion gate fails it (moves to skipped_exhausted instead, as the funnel would route a fresh breakout);
      - every other row gets intraday_trigger_status: ready rows 'fired_eod' (or 'fired_intraday' when the crossing was seen intraday that day), watchlist rows 'pending'.
    Counts and the summary are kept consistent with the moved rows."""
    if not report:
        return report
    import surge_report as R
    now = (now or datetime.now(IST)).astimezone(IST)
    out = copy.deepcopy(report)
    carried = {(c["symbol"], c["horizon"]): c for c in (carry or [])}
    promoted = held = exhausted = 0
    for hn, h in (out.get("horizons") or {}).items():
        ready, watch, skipped = list(h.get("ready") or []), [], list(h.get("skipped_exhausted") or [])
        bg_in, bg_keep = list(h.get("background") or []), []
        excl = list(h.get("excluded") or []) if "excluded" in h else None                 # present when the trigger-type layer is on: skipped_exhausted and excluded are the same list
        c = h.setdefault("counts", {})
        for r in (h.get("watchlist") or []) + bg_in:
            from_bg = (r.get("triage") or {}).get("state") == "background"
            st = states.get((r.get("symbol"), str(r.get("horizon") or hn)))
            if st is None or st.get("trigger_fired_at") is None:
                r.update(_flags("pending", None, now))
                if st is not None and st.get("pullback_touched_at") is not None:       # touched the 20EMA today, the reclaim has not come yet
                    tt = _ist(st["pullback_touched_at"])
                    r["pullback_touched_at"] = tt.isoformat()
                    rc = (r.get("pullback_zone") or {}).get("reclaim")
                    r["intraday_note"] = f"Pulled back to the 20EMA by {tt:%H:%M} IST" + (f" — waiting for a reclaim above ₹{_px(rc)}" if rc else "")
                (bg_keep if from_bg else watch).append(r)
                continue
            old = r.get("setup_state")
            usable = st.get("levels") is not None and not st.get("risk_cap_violated")
            if not usable:
                r.update(_flags("fired_intraday", st, now))
                (bg_keep if from_bg else watch).append(r)
                held += 1
                continue
            new = promote(r, st, now)
            if from_bg:                                                                 # R-78: a Background row that fired intraday is promoted to Core / READY TO ENTER at once
                new["triage"] = {"state": "core", "reason": "intraday fire", "reasons": ["intraday fire"], "promoted_on": str(now.date()), "promoted_at": now.isoformat(timespec="seconds"), "previous": "background",
                                 "trigger_leg": st.get("trigger_leg")}
                c["background"] = max(0, c.get("background", 0) - 1)
                (c.setdefault("triage", {}))["intraday_promoted"] = c.get("triage", {}).get("intraday_promoted", 0) + 1
            if R.EXH_MODE == "on" and new.get("exhaustion_pass") is False:
                if excl is not None:
                    import surge_trigger_types as TT
                    new = TT.apply_exclusion(new, TT.exclusion(new, True))
                    excl.append(new)
                    c["excluded"] = c.get("excluded", 0) + 1
                    c["excluded_exhausted"] = c.get("excluded_exhausted", 0) + 1
                skipped.append(new)
                exhausted += 1
                c["skipped_exhausted"] = c.get("skipped_exhausted", 0) + 1
            else:
                ready.append(new)
                promoted += 1
                c["ready"] = c.get("ready", 0) + 1
                c["setup_fresh"] = c.get("setup_fresh", 0) + 1
            if not from_bg:
                c["watchlist"] = max(0, c.get("watchlist", 0) - 1)
            if old and f"setup_{old}" in c:
                c[f"setup_{old}"] = max(0, c[f"setup_{old}"] - 1)
        for r in ready:
            if r.get("intraday_trigger_status") == "fired_intraday":
                continue
            cs = carried.get((r.get("symbol"), str(r.get("horizon") or hn)))
            r.update(_flags("fired_intraday", cs, now) if cs is not None else _flags("fired_eod", None, now))
        ready.sort(key=lambda r: -(r.get("score") or 0))
        skipped.sort(key=lambda r: -(r.get("score") or 0))
        h["ready"], h["watchlist"], h["skipped_exhausted"] = ready, watch, skipped
        if "background" in h:
            h["background"] = bg_keep
        if excl is not None:
            excl.sort(key=lambda r: -(r.get("score") or 0))
            h["excluded"] = excl
    out["summary"] = R.summary(out)
    hb_method = (heartbeat or {}).get("touch_detection_method")
    for h in (out.get("horizons") or {}).values():
        for r in (h.get("watchlist") or []) + (h.get("ready") or []):
            if r.get("pullback_zone") or r.get("trigger_leg") == "pullback_reclaim":
                st = states.get((r.get("symbol"), str(r.get("horizon"))))
                r["touch_detection_method"] = (st or {}).get("touch_method") or hb_method
    out["intraday"] = {"merged": True, "touch_detection_method": hb_method, "fired_states": len(states), "promoted": promoted, "held_on_watchlist": held, "routed_to_skipped_exhausted": exhausted, "last_check": heartbeat}
    return out


def merged_report(conn, report: dict | None, now: datetime | None = None) -> dict | None:
    """The report as /jobs/surge-report serves it. NEVER raises: any failure returns the untouched end-of-day report with the reason under `intraday`, so the endpoint's existing
    behaviour is the floor."""
    if not report or MODE != "on":
        return report
    now = (now or datetime.now(IST)).astimezone(IST)
    try:
        store = PgStore(conn)
        store.ensure()
        try:
            ref = date.fromisoformat(str(report.get("as_of"))[:10])
        except ValueError:
            return {**report, "intraday": {"merged": False, "error": "report_as_of_unreadable"}}
        states = store.states(ref)
        carry = [c for c in store.fired_on(ref) if c["report_date"] != ref]
        return merge(report, states, carry, now, store.read_heartbeat())
    except Exception as exc:                                                            # noqa: BLE001
        log.exception("surge report merge failed; the end-of-day report is served unchanged")
        try:
            conn.rollback()
        except Exception:                                                               # noqa: BLE001
            pass
        return {**report, "intraday": {"merged": False, "error": f"{type(exc).__name__}: {exc}"[:200]}}

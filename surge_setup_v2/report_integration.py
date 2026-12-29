"""
Switches, the route payload (setup_v2_* namespace) and the scheduling of setup v2. The Surge report itself is NOT modified: v2 runs its own daily job and serves
its own endpoint (/jobs/surge-setups-v2), so the report payload and its golden hash cannot change whatever the switches say.

SURGE_SETUP_V2_ENGINE = off | shadow | live_ui (default off). SURGE_SETUP_V2_<SETUP> = off | shadow | live_ui | retired | watch_only overrides the master per setup (unset = follow the master; retired = no new signals, open rows still managed and shown, R-184; watch_only = detected and shown 0R, never stored ARMED, R-191).
SURGE_SETUP_V2_UI = off | on (default off): the page shows rows only when this is on AND the row's setup runs in live_ui. There is no execute mode: display only.
Jobs: daily scan once 10 minutes after start and Mon-Fri 19:50 IST; trigger poll every 15 minutes 09:15-15:30 IST (live_ui setups only).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta

from . import SETUPS
from .orchestrator import SWITCH_KEY

log = logging.getLogger("surge.setup_v2")
MODES = ("off", "shadow", "live_ui", "retired", "watch_only")   # R-184: retired = no new signals; its ARMED / FIRED rows are still polled, advanced and shown until they close.
                                                                  # R-191: watch_only = detected and shown as 0R watch-only cards, never stored ARMED (open rows still managed)
_scan_lock, _poll_lock = threading.Lock(), threading.Lock()


def master(env=None) -> str:
    v = ((os.environ if env is None else env).get("SURGE_SETUP_V2_ENGINE", "off") or "off").strip().lower()
    return v if v in MODES else "off"


def setup_mode(name: str, env=None) -> str:
    e = os.environ if env is None else env
    v = (e.get(f"SURGE_SETUP_V2_{SWITCH_KEY[name]}") or "").strip().lower()
    return v if v in MODES else master(e)


def modes(env=None) -> dict:
    from . import unified as U
    names = SETUPS + (("SW_BASE_BREAKOUT",) if U.on(env) else ())                    # R-163: the Swing family joins under SURGE_UNIFIED=on (own override SURGE_SETUP_V2_SWING)
    return {n: setup_mode(n, env) for n in names}


def enabled(env=None) -> dict:
    return {n: m for n, m in modes(env).items() if m != "off"}


def ui_on(env=None) -> bool:
    return ((os.environ if env is None else env).get("SURGE_SETUP_V2_UI", "off") or "off").strip().lower() == "on"


# ------------------------------------------------------------------ jobs
GENERATION = [0]          # R-176: bumped after every scan and poll; the page cache in surge_routes rebuilds when it changes (so a longer cache never hides a fire)


def scan_job() -> dict:
    en = enabled()
    if not en:
        return {"skipped": "all setups off"}
    if not _scan_lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        from ingest import connect
        import surge_data as SD
        from . import watchlist_flow as WF
        conn = connect()
        try:
            ctx = SD.build_ctx(conn)
            return WF.daily_scan(conn, ctx, en)
        finally:
            conn.close()
            GENERATION[0] += 1
    finally:
        _scan_lock.release()


def fund_job() -> dict:
    if not enabled():
        return {"skipped": "all setups off"}
    from ingest import connect
    from . import upstox_fundamentals as UF
    conn = connect()
    try:
        out = UF.collect(conn)
        from . import watchlist_flow as WF
        if WF.series_daily_on():                                                        # R-181: today's trading series (EQ / BE / BZ ...) from the NSE bhavcopy
            try:
                from nse_client import NSEClient
                out = {**(out if isinstance(out, dict) else {}), "series": WF.sync_series(conn, NSEClient()._get_csv, datetime.now(WF.IST).date())}
            except Exception:                                                           # noqa: BLE001
                conn.rollback()
                log.exception("SURGE|SETUPV2|SERIES daily series sync failed: the monthly symbols list stays the source")
        return out
    finally:
        conn.close()


def intraday_15m(cl, key: str) -> list:
    """R-202 (owner 29 Dec 2026, ENGINERSIN over its buy-stop but never fired): today's 15-minute candles, newest first. From R-163 to here the poll was given
    UpstoxClient.intraday_today, which is ONE daily bar, so no 15-minute confirmation could ever pass and every smart-money setup waited for the daily close."""
    return ((cl._get(f"/v3/historical-candle/intraday/{key}/minutes/15") or {}).get("data") or {}).get("candles") or []


def poll_job() -> dict:
    from . import watchlist_flow as WF
    live = [n for n, m in modes().items() if m in ("live_ui", "retired", "watch_only")]   # R-184 / R-191: a retired or watch-only setup's armed rows still fill / expire
    now = datetime.now(WF.IST)
    if not live:
        return {"skipped": "no live_ui setup"}
    late = WF.in_late_window(now)                                                       # R-202: 15:30-16:00, only the 15-minute confirmations of today's completed bars
    if not (WF.in_window(now) or late):
        return {"skipped": "outside_market_hours"}
    if not _poll_lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        from ingest import connect
        conn = connect()
        try:
            try:
                import market_calendar as MC
                if MC.is_trading_holiday(conn, now.date()):
                    return {"skipped": "holiday"}
            except Exception:                                                          # noqa: BLE001
                conn.rollback()
            from upstox_client import TokenStore, UpstoxClient
            store = TokenStore()
            if store.valid_token() is None:
                raise RuntimeError("token_invalid")
            cl = UpstoxClient(store=store)
            from . import unified as U
            return WF.poll(conn, cl.quotes, now, live, fetch_candles=(lambda k: intraday_15m(cl, k)) if U.on() else None, late=late)
        finally:
            conn.close()
            GENERATION[0] += 1
    finally:
        _poll_lock.release()


def poll_every(env=None) -> int:
    """28 Dec 2026 (owner: an armed card showed the price past the buy-stop while the row waited for the next 15-minute check): SURGE_POLL_MINUTES = 5, 10 or 15
    (unset / anything else = 15, as before). Only how often the armed rows are checked; the fill rules are unchanged."""
    v = ((os.environ if env is None else env).get("SURGE_POLL_MINUTES") or "").strip()
    return int(v) if v in ("5", "10", "15") else 15


def poll_minutes_cron(env=None) -> str:
    n = poll_every(env)
    return ",".join(str(m) for m in range(0, 60, n))


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("surge_setup_v2 not scheduled (SURGE_SETUP_V2_ENGINE=off, no setup override)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=10), timezone=ist), args=["surge_setup_v2_scan", scan_job], id="surge_setup_v2_scan_once",
                      replace_existing=True, misfire_grace_time=900)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=19, minute=50, timezone=ist), args=["surge_setup_v2_scan", scan_job], id="surge_setup_v2_scan_daily",
                      replace_existing=True, misfire_grace_time=1800)
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=3), timezone=ist), args=["surge_setup_v2_fund", fund_job], id="surge_setup_v2_fund_once",
                      replace_existing=True, misfire_grace_time=900)
    scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour=18, minute=45, timezone=ist), args=["surge_setup_v2_fund", fund_job], id="surge_setup_v2_fund_daily",
                      replace_existing=True, misfire_grace_time=1800)
    if any(m == "live_ui" for m in modes().values()):
        scheduler.add_job(guarded, CronTrigger(day_of_week="mon-fri", hour="9-15", minute=poll_minutes_cron(), timezone=ist), args=["surge_setup_v2_poll", poll_job],
                          id="surge_setup_v2_poll", replace_existing=True, misfire_grace_time=300)
    log.info("Scheduled surge_setup_v2 (modes %s, ui %s): Upstox fundamentals once 3 minutes after start + Mon-Fri 18:45 IST; scan once 10 minutes after start + Mon-Fri 19:50 IST; poll %s", modes(), ui_on(),
             f"every {poll_every()} minutes 09:15-15:30 IST" if any(m == "live_ui" for m in modes().values()) else "off (no live_ui setup)")


# ------------------------------------------------------------------ route payload (setup_v2_* namespace)
_META = ("setup_v2_engine", "setup_v2_ui", "setup_v2_switches", "setup_v2_visible_setups", "setup_v2_as_of", "setup_v2_heartbeat", "setup_v2_note")
VIEWS = {                                                                              # R-162: what each Surge Desk page reads; every view carries the meta keys
    "desk": ("setup_v2_armed", "setup_v2_fired"),
    "open": ("setup_v2_fired", "setup_v2_closed"),
    "forming": ("setup_v2_forming",),
    "skipped": ("setup_v2_rejected", "setup_v2_skipped"),
    "activity": ("setup_v2_activity", "setup_v2_daily", "setup_v2_closed"),
    "health": ("setup_v2_daily",),
    "performance": ("setup_v2_fired", "setup_v2_closed", "setup_v2_performance"),          # R-163: the edge-meter dashboard
}


def slice_payload(full: dict, view: str = "") -> dict:
    """One page's slice of read_payload(); the row lists it leaves out are sent empty (so an older site still reads every key). No view = everything."""
    if not view:
        return full
    keep = set(_META) | set(VIEWS[view])
    out = {k: (v if k in keep else ([] if isinstance(v, list) else (None if k == "setup_v2_performance" else v))) for k, v in full.items()}
    out["setup_v2_view"] = view
    return out


def read_payload(conn, days: int = 5) -> dict:
    """What /surge/setups-v2 shows. Rows only for live_ui setups and only with SURGE_SETUP_V2_UI=on; shadow rows stay in the tables."""
    md = modes()
    vis = [n for n, m in md.items() if m in ("live_ui", "retired", "watch_only")] if ui_on() else []   # R-184 / R-191: retired and watch-only setups stay visible
    out = {"setup_v2_engine": master(), "setup_v2_ui": "on" if ui_on() else "off", "setup_v2_switches": md, "setup_v2_visible_setups": vis, "setup_v2_as_of": None,
           "setup_v2_armed": [], "setup_v2_fired": [], "setup_v2_closed": [], "setup_v2_forming": [], "setup_v2_rejected": [], "setup_v2_skipped": [], "setup_v2_heartbeat": {},
           "setup_v2_activity": [], "setup_v2_daily": [],
           "setup_v2_note": "Forward monitoring test. Display only: the engine never places an order. Place any order yourself on your broker."}
    with conn.cursor() as cur:
        cur.execute("select to_regclass('surge_setup_v2_state')")
        if cur.fetchone()[0] is None:
            return out
        cur.execute("select key, at, body from surge_setup_v2_heartbeat")
        out["setup_v2_heartbeat"] = {k: {"at": str(a), **(b or {})} for k, a, b in cur.fetchall()}
        if not vis:
            return out
        cols = ("symbol", "setup", "setup_date", "state", "as_of", "entry", "stop0", "stop_now", "t1", "t2", "inval", "rr", "size_r", "soft_score", "horizon", "valid", "sessions_waited",
                "fired_at", "fired_price", "fire_source", "fill_price", "fill_kind", "fill_date", "t1_hit", "t2_hit", "sessions_held", "exit_price", "exit_reason", "exit_date", "realized_r", "reason", "detail")
        from . import unified as U
        from . import watchlist_flow as WF
        if U.on() and WF.state_has_unified_cols(conn):                                   # R-163 columns; R-165: the read path never runs DDL (it deadlocked the scan)
            cols = cols + ("rung", "max_r", "net_r", "ltf_pending")
        cur.execute(f"select {', '.join(cols)}, updated_at from surge_setup_v2_state where setup = any(%s) and (state in ('ARMED', 'FIRED') or as_of >= current_date - %s) "
                    "order by updated_at desc, symbol", (vis, max(days, 60)))
        from . import card_row as CR
        for r in cur.fetchall():
            d = {k: (str(v) if k in ("setup_date", "as_of", "fill_date", "exit_date", "fired_at", "updated_at") and v is not None else v) for k, v in zip(cols + ("updated_at",), r)}
            det = d.get("detail") if isinstance(d.get("detail"), dict) else (json.loads(d["detail"]) if isinstance(d.get("detail"), str) else {})
            row = dict(det.get("surge_row") or {}) or None
            d["detail"] = {k: det.get(k) for k in ("candle", "t1_rule") if det.get(k) is not None}     # R-176: the site reads only these two; the full record stays in the table
            if row is not None:
                row["arm_expiry_sessions"] = max(0, (d.get("valid") or 0) - (d.get("sessions_waited") or 0)) if d["state"] == "ARMED" else row.get("arm_expiry_sessions")
                if d["state"] in ("FIRED", "CLOSED"):
                    row.update({"status": "ready", "trigger_status": "confirmed", "fill_status": "filled" if d.get("fill_price") else None, "fill_date": d.get("fill_date"),
                                "trigger_date": d.get("fill_date"), "fill_price_estimate": d.get("fill_price"), "estimated_fill": d.get("fill_price")})
            d["surge_row"] = row
            if d["state"] in ("FIRED", "CLOSED"):
                d["surge_trade"] = CR.surge_trade(d, row)
            key = {"ARMED": "setup_v2_armed", "FIRED": "setup_v2_fired", "CLOSED": "setup_v2_closed", "INVALIDATED": "setup_v2_skipped"}.get(d["state"])
            if key:
                out[key].append(d)
            if d["as_of"] is not None and len(out["setup_v2_activity"]) < 200:
                out["setup_v2_activity"].append({k: d[k] for k in ("symbol", "setup", "setup_date", "state", "as_of", "updated_at", "fired_at", "fired_price", "fill_price",
                                                                    "exit_reason", "exit_date", "realized_r", "reason", "entry")})
        cur.execute("select as_of, setup, stage, count(*) from surge_setup_v2_signals where as_of in (select distinct as_of from surge_setup_v2_signals order by as_of desc limit 15) "
                    "group by 1, 2, 3 order by 1 desc, 2, 3")
        for a_, st_, stg, n_ in cur.fetchall():
            out["setup_v2_daily"].append({"as_of": str(a_), "setup": st_, "stage": stg, "n": int(n_)})
        cur.execute("select max(as_of) from surge_setup_v2_signals")
        last = cur.fetchone()[0]
        out["setup_v2_as_of"] = None if last is None else str(last)
        if last is not None:
            cur.execute("select symbol, setup, stage, reasons, waiting, entry, stop, t1, rr, detail from surge_setup_v2_signals where as_of = %s and setup = any(%s) and stage in ('FORMING', 'REJECTED') "
                        "order by setup, symbol", (last, vis))
            for s, st, stg, rs, w, e, sp, t1, rr, det in cur.fetchall():
                dd = det if isinstance(det, dict) else (json.loads(det) if isinstance(det, str) else {})
                row = {"symbol": s, "setup": st, "stage": stg, "reasons": rs, "waiting": w, "entry": e, "stop": sp, "t1": t1, "rr": rr, "surge_row": dd.get("surge_row")}
                out["setup_v2_forming" if stg == "FORMING" else "setup_v2_rejected"].append(row)
    from . import unified as U
    if U.on():
        try:
            from . import edge_meter as EM
            out["setup_v2_performance"] = EM.summary(conn)
        except Exception:                                                               # noqa: BLE001
            conn.rollback()
            log.exception("SURGE|SETUPV2|EDGE summary failed")
            out["setup_v2_performance"] = {"groups": [], "rows": [], "note": "edge meter not readable"}
        try:
            import corp_announcements as CA
            out["setup_v2_news"] = CA.status(conn)
        except Exception:                                                               # noqa: BLE001
            conn.rollback()
            out["setup_v2_news"] = {"mode": "unavailable"}
        out["setup_v2_unified"] = True
    return out

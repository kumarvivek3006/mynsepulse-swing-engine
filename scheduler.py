"""
Scan scheduler.

Runs in-process rather than as Railway cron jobs, because a cron service
would need its own container and Railway volumes attach to exactly one
service — and the Upstox token lives on this one's volume.

Three slots, each with a different job:

  08:15  premarket   Refresh data, then publish the ARMED WATCHLIST — the
                     setups coiling under a pivot, with entry triggers to
                     place as resting stop orders before the open. This is
                     the slot that matters. A stop order above the pivot
                     cannot miss the breakout; a scan cannot be fast
                     enough to catch it.

  15:00  intraday    Evaluate today's forming bar so a breakout confirming
                     now can be acted on in the last half hour, rather
                     than a day late.

  15:45  postclose   Definitive scan on the completed daily bar. Supersedes
                     the day's earlier runs and arms tomorrow.

Weekends are skipped. Exchange holidays are not enumerated — on a holiday
there is no fresh bar, and the scan simply reproduces the previous
session rather than inventing anything.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from upstox_client import IST

log = logging.getLogger(__name__)

SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "true").lower() == "true"
PREMARKET_TIME = os.environ.get("PREMARKET_TIME_IST", "08:15")
# Hourly through the session. The first is at 10:00, not 09:15 — a bar
# forty-five minutes old carries enough volume for the confirmation test
# to mean something, whereas one five minutes old does not.
INTRADAY_HOURS = os.environ.get("INTRADAY_SCAN_HOURS", "10,11,12,13,14,15")
# Upstox does not publish the completed daily candle at 15:30. It appears a
# few hours later. Running the definitive scan at 15:45 fetched nothing, so
# the newest bar stayed a day behind and the scan silently analysed the
# PREVIOUS session — which is exactly what was observed.
POSTCLOSE_TIME = os.environ.get("POSTCLOSE_SCAN_IST", "18:30")

# Monthly maintenance jobs. Each is independently switchable.
UNIVERSE_SYNC_ENABLED = os.environ.get("UNIVERSE_SYNC_ENABLED", "true").lower() == "true"
HOLIDAY_SYNC_ENABLED = os.environ.get("HOLIDAY_SYNC_ENABLED", "true").lower() == "true"

# Fundamentals refresh. Indian companies file quarterly results over the ~45
# days after quarter end (60 for the March quarter), so new data arrives
# staggered across five-odd weeks in Jan-Feb, Apr-May, Jul-Aug and Oct-Nov. A
# single quarterly run would catch only the early filers; a weekly Saturday run
# inside those months picks up the rest and does nothing useful (and costs
# nothing important) outside them.
# Data-quality report, weekdays after postclose (18:30 scan finishes ~18:40).
# Needs no Upstox token: it only reads what is already stored.
DATA_QUALITY_ENABLED = os.environ.get("DATA_QUALITY_ENABLED", "true").lower() == "true"
DATA_QUALITY_TIME = os.environ.get("DATA_QUALITY_TIME_IST", "19:00")

FUNDAMENTALS_REFRESH_ENABLED = os.environ.get(
    "FUNDAMENTALS_REFRESH_ENABLED", "true").lower() == "true"
FUNDAMENTALS_REFRESH_MONTHS = os.environ.get(
    "FUNDAMENTALS_REFRESH_MONTHS", "1,2,4,5,7,8,10,11")
# Friday evening, not Saturday morning: the Upstox path needs a valid token,
# which exists only after the daily manual login (it expires 03:30 IST), and
# 19:30 is an hour after postclose, when one is known to be valid on a working
# day. A missing token fails the slot loudly, exactly as the scans do.
FUNDAMENTALS_REFRESH_TIME = os.environ.get("FUNDAMENTALS_REFRESH_TIME_IST", "19:30")
# More than this share of the universe failing is a broken source, not noise.
FUNDAMENTALS_MAX_FAIL_PCT = float(os.environ.get("FUNDAMENTALS_MAX_FAIL_PCT", "20"))

_scheduler: BackgroundScheduler | None = None
_last_runs: dict[str, dict] = {}


def _scan_or_shadow(mode: str) -> dict:
    """
    The one place a scheduled slot decides WHICH engine publishes (engine_mode.py).
      ENGINE_MODE=legacy   (default) the original scan, exactly as before.
      ENGINE_MODE=engine2  Engine 2 publishes from its own slots; this slot keeps its data loading but runs
                           the original scan in SHADOW (rolled back, recorded for the week-1 comparison).
    """
    import engine_mode
    if not engine_mode.is_engine2():
        from scan import run_scan
        return run_scan(mode=mode)
    import e2_legacy_shadow
    return e2_legacy_shadow.run_slot(mode)


def _record(slot: str, status: str, detail: dict | None = None) -> None:
    _last_runs[slot] = {
        "status": status,
        "at": datetime.now(IST).isoformat(),
        "detail": detail or {},
    }


def _guarded(slot: str, fn) -> None:
    """A failing slot must never kill the scheduler thread."""
    log.info("Scheduled slot starting: %s", slot)
    try:
        result = fn()
        _record(slot, "success", result if isinstance(result, dict) else None)
        log.info("Slot %s finished", slot)
    except Exception as exc:
        _record(slot, "failed", {"error": str(exc)[:400]})
        log.exception("Slot %s failed", slot)
        # _last_runs is memory-only — a restart clears it, and this was
        # the only record of the failure existing anywhere. A short-lived
        # connection opened only on this (rare) path persists it to
        # ingestion_runs, visible in the DB rather than stderr alone.
        try:
            from ingest import connect, _run_log
            conn = connect()
            try:
                _run_log(conn, slot, "failed", 0, str(exc)[:500])
            finally:
                conn.close()
        except Exception:
            log.exception("Also failed to persist %s failure to ingestion_runs", slot)


# ---------------------------------------------------------------------
def _premarket() -> dict:
    """
    Refresh the inputs that change overnight, then arm the watchlist.

    Surveillance and corporate actions move daily and both can disqualify
    a setup, so they are refreshed before anything is published. Prices
    are not re-fetched — yesterday's close is already stored.
    """
    from nse_client import NSEClient
    from ingest import connect, sync_corporate_actions, sync_surveillance
    from scan import run_scan

    nse = NSEClient()
    conn = connect()
    try:
        try:
            sync_surveillance(conn, nse)
        except Exception as exc:
            log.warning("Premarket surveillance refresh failed: %s", exc)
        try:
            sync_corporate_actions(conn, nse, years=1)
        except Exception as exc:
            log.warning("Premarket corporate actions refresh failed: %s", exc)
    finally:
        conn.close()

    return _scan_or_shadow("premarket")


def _skip_today(mode: str) -> dict | None:
    """
    A result dict if this slot should not run today, else None.

    Exists because the token checks below run BEFORE run_scan(), and
    run_scan() is where the holiday guard lives. On a weekday market
    holiday with an expired token — which is every weekday holiday, since
    nobody logs in to Upstox for a closed market — the token check won and
    reported failure. 2 Oct 2026 (Gandhi Jayanti): the 08:21 IST premarket
    slot logged "Holiday ... no scan", then six intraday slots and the
    postclose each raised token_invalid. Seven false failures, and a
    warning that cries wolf on ~14 weekdays a year trains the operator to
    ignore it on the day it is real.

    The result shape matches run_scan's own skip results, so a skip looks
    identical in _last_runs whichever layer made it.

    Deliberately NOT swallowed: if the calendar lookup itself fails, the
    exception propagates and _guarded records the slot as failed. Skipping
    silently on a lookup error would be the same silent-failure class this
    check exists to close.
    """
    from ingest import connect
    from market_calendar import holiday_description, is_muhurat, is_trading_holiday

    today = datetime.now(IST).date()
    conn = connect()
    try:
        if is_trading_holiday(conn, today):
            return {"as_of": str(today), "mode": mode,
                    "status": "skipped_holiday",
                    "reason": holiday_description(conn, today) or "market holiday",
                    "signals": 0, "universe": 0}
        # Muhurat is a real ~1 hour evening session. run_scan() skips the
        # intraday slot on it; that skip is behind the token check too.
        if mode == "intraday" and is_muhurat(conn, today):
            return {"as_of": str(today), "mode": mode,
                    "status": "skipped_muhurat_intraday",
                    "signals": 0, "universe": 0}
        return None
    finally:
        conn.close()


def _intraday() -> dict:
    from scan import run_scan
    from upstox_client import TokenStore

    # Holiday / Muhurat guard FIRST — before the token check. See _skip_today.
    skipped = _skip_today("intraday")
    if skipped is not None:
        log.info("Intraday slot skipped: %s", skipped.get("reason") or skipped["status"])
        return skipped

    # Intraday's Upstox dependency is entirely inside _forming_bar()
    # (scan.py) via client.intraday_today() — a path ensure_bars_current()
    # never touches, since intraday explicitly skips it. Without this,
    # an expired token here failed per-symbol inside the scan with no
    # upfront signal, and _guarded() recorded the slot "success" regardless.
    #
    # RAISES rather than degrading gracefully: unlike premarket, intraday
    # has no meaningful fallback — its entire purpose is today's forming
    # bar. Caught by _guarded(), which correctly marks the slot "failed".
    if TokenStore().valid_token() is None:
        raise RuntimeError("token_invalid")

    return _scan_or_shadow("intraday")


def _postclose() -> dict:
    """
    Fetch the completed session's bars and delivery data, then run the
    definitive scan.

    Delivery is refreshed here rather than as a separate job the user has
    to remember. A failure is logged and swallowed — delivery feeds a
    diagnostic and an opt-in path, so it must never stop the scan that
    produces the actual signals.
    """
    from ingest import (backfill_prices, connect, sync_delivery, sync_indices,
                        sync_today_from_intraday)
    from nse_client import NSEClient
    from upstox_client import InstrumentMaster, TokenStore, UpstoxClient
    from scan import run_scan

    # Holiday guard FIRST — before the token check, and before any Upstox
    # call. See _skip_today. Skipping the whole slot on a holiday also stops
    # sync_indices/backfill_prices hunting for bars a closed market never
    # produced, which is what this slot did on holidays before the token
    # check existed.
    skipped = _skip_today("postclose")
    if skipped is not None:
        log.info("Postclose slot skipped: %s", skipped.get("reason") or skipped["status"])
        return skipped

    # Checked BEFORE sync_indices/backfill_prices — both run ahead of
    # run_scan() and are entirely Upstox-dependent. Without this, a dead
    # token meant backfill_prices caught each of 500 per-symbol failures
    # and continued (documented in ensure_bars_current's own comment),
    # returning silently with zero bars gained — indistinguishable from a
    # quiet day. RAISES: postclose has no meaningful fallback either.
    if TokenStore().valid_token() is None:
        raise RuntimeError("token_invalid")

    client, master = UpstoxClient(), InstrumentMaster()
    conn = connect()
    try:
        sync_indices(conn, client, master)
        backfill_prices(conn, client)
        # Today's completed bar comes from the intraday endpoint; the
        # historical endpoint will not have it until tomorrow.
        try:
            sync_today_from_intraday(conn, client)
        except Exception as exc:
            log.warning("Today's bar from intraday failed: %s", exc)
        try:
            sync_delivery(conn, NSEClient())
        except Exception as exc:
            log.warning("Delivery refresh failed (non-fatal): %s", exc)
    finally:
        conn.close()

    return _scan_or_shadow("postclose")


def _surge_trigger_job() -> dict:
    """
    Every 15 minutes, 09:15-15:30 IST, Mon-Fri: the Surge intraday trigger monitor (surge_triggers.py,
    owner's order of 7 Dec 2026). The cron fires on the quarter hours of 09:00-15:45; the module itself
    refuses anything outside 09:15-15:30, so 26 polls a day do real work.

    Holiday guard first (a closed market has no login and no live quote), then the token check, which RAISES
    like the scans do: a dead token must show as a failed slot, not as a quiet market with no triggers.
    Writes only surge_state and the heartbeat key; never touches the scans or the published signals.
    """
    from ingest import connect
    from upstox_client import TokenStore, UpstoxClient
    import surge_triggers as ST

    now = datetime.now(IST)
    if not ST.in_window(now):
        return {"status": "skipped", "reason": "outside_market_hours"}
    skipped = _skip_today("surge_trigger")
    if skipped is not None:
        return skipped
    store = TokenStore()
    if store.valid_token() is None:
        raise RuntimeError("token_invalid")
    client = UpstoxClient(store=store)
    conn = connect()
    try:
        return ST.run(conn, client.quotes, now)
    finally:
        conn.close()


def _surge_trades_job() -> dict:
    """Item 9b, Mon-Fri 19:40 IST (after the 19:30 report): move every open Surge trade's stop by the R-ladder over the day's new bar. Database only, no Upstox token. Writes surge_trades and surge_trade_events."""
    from ingest import connect
    import surge_trades as TR

    conn = connect()
    try:
        return TR.update_all(conn)
    finally:
        conn.close()


def _surge_trades_cleanup_job() -> dict:
    """Owner ruling 3 (19 Dec): close the size-0 and the second-open algorithmic trades (reason size_zero_not_tradeable / duplicate_superseded), keep their history. Idempotent: it runs once after
    every start and again before each daily ladder; a second run finds nothing. Database only."""
    from ingest import connect
    import surge_trades as TR

    conn = connect()
    try:
        return TR.cleanup(conn)
    finally:
        conn.close()


def _sync_universe_job() -> dict:
    """
    Monthly refresh of the Nifty 500 universe, first Saturday 06:00 IST.

    sync_universe was only ever reachable through cold_start (a manual
    route), so the universe silently stopped refreshing — last run 18 Sep —
    and listings, delistings and ticker renames accumulated unseen between
    index rebalances.

    Needs NO Upstox token, which matters: this runs on a Saturday, hours
    after the 03:30 IST expiry, with no weekend login. NSE supplies the
    constituents; the Upstox instrument master is a public file.

    A refusal (more than MAX_UNIVERSE_RETIREMENTS keys changing owner, or
    under 90% of constituents resolving) is NOT caught here. It propagates
    to _guarded, which records the slot as failed in _last_runs and
    persists it to ingestion_runs. A sync that skipped its writes and
    reported success would be the silent-failure class this build has spent
    its whole length closing. Nothing is written before the refusal.

    New symbols have no bars until Monday's postclose, where backfill_prices
    fetches their full history by instrument key; until then they appear as
    insufficient_history, which is harmless.
    """
    from ingest import _run_log, connect, sync_universe
    from nse_client import NSEClient
    from upstox_client import InstrumentMaster

    conn = connect()
    try:
        n = sync_universe(conn, NSEClient(), InstrumentMaster())
        _run_log(conn, "sync_universe", "success", n)
        return {"symbols": n}
    except Exception:
        conn.rollback()
        raise                      # _guarded records and persists the failure
    finally:
        conn.close()


def _fundamentals_problem(name: str, result: dict, n_symbols: int,
                          max_fail_pct: float = FUNDAMENTALS_MAX_FAIL_PCT) -> str | None:
    """
    Why a sync that returned normally should still count as a failure, or None.

    The underlying syncs raise when they write NOTHING, but a source that
    degrades to answering 30% of symbols writes plenty and reports success,
    which is how stale Gate 2 data goes unnoticed. Pure function so the rule
    is testable.
    """
    if result.get("error"):
        return f"{name}: {result['error']}"
    if not result.get("written"):
        return f"{name}: wrote no rows"
    failed = int(result.get("failed", 0))
    if n_symbols and 100.0 * failed / n_symbols > max_fail_pct:
        return (f"{name}: {failed}/{n_symbols} symbols failed "
                f"({100.0 * failed / n_symbols:.0f}% > {max_fail_pct:.0f}%)")
    return None


def _refresh_fundamentals_job() -> dict:
    """
    Results-season fundamentals refresh, Fridays 19:30 IST in Jan, Feb, Apr,
    May, Jul, Aug, Oct, Nov.

    Until now NOTHING refreshed fundamentals: no scheduled path existed. Gate 2
    vetoed ~29 names a day on whatever the last manual run left, and 13 names
    reached it with no fundamentals at all.

    SOURCE follows the existing UPSTOX_FUNDAMENTALS_ENABLED switch (live: true).
    That flag was defined but read by nothing; this is its first consumer.
      true  -> Upstox (the intended source: the NSE path's newest quarter was
               21 months stale and carried no FII/DII). Needs a valid token.
      false -> the NSE path, which needs none.
    The source is never chosen automatically and never switched silently: a
    quiet fall-back from one source to the other is how two data definitions
    end up mixed under one column. A dead token raises.

    Both syncs always run. Failures are collected and raised together at the
    end so _guarded records the slot as failed and persists it to
    ingestion_runs; a refresh that half-worked must not report success.
    """
    # Holiday guard FIRST, before the token check: a Friday market holiday has
    # no daily login, so the token check would report a false failure. See
    # _skip_today (2 Oct 2026: seven false token_invalid failures).
    skipped = _skip_today("refresh_fundamentals")
    if skipped is not None:
        log.info("Fundamentals refresh skipped: %s", skipped.get("reason") or skipped["status"])
        return skipped

    import fundamentals as F
    from ingest import _run_log, connect

    use_upstox = F.UPSTOX_FUNDAMENTALS_ENABLED
    if use_upstox:
        from upstox_client import TokenStore, UpstoxClient
        if TokenStore().valid_token() is None:
            raise RuntimeError("token_invalid")
        client = UpstoxClient()
        jobs = (("sync_shareholding_upstox", lambda c: F.sync_shareholding_upstox(c, client)),
                ("sync_quarterly_results_upstox", lambda c: F.sync_quarterly_results_upstox(c, client)))
    else:
        jobs = (("sync_shareholding", F.sync_shareholding),
                ("sync_quarterly_results", F.sync_quarterly_results))

    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*) from symbols where is_active "
                        "and coalesce(series,'') <> 'INDEX'")
            n_symbols = int(cur.fetchone()[0])

        out, problems = {"symbols": n_symbols,
                         "source": "upstox" if use_upstox else "nse"}, []
        for name, fn in jobs:
            try:
                res = fn(conn)
            except Exception as exc:
                conn.rollback()
                _run_log(conn, name, "failed", 0, str(exc)[:500])
                problems.append(f"{name}: {str(exc)[:200]}")
                continue
            problem = _fundamentals_problem(name, res, n_symbols)
            _run_log(conn, name, "failed" if problem else "success",
                     res.get("written", 0), problem)
            out[name] = {k: res.get(k) for k in ("written", "failed", "empty")}
            if problem:
                problems.append(problem)
        if problems:
            raise RuntimeError("fundamentals_refresh_degraded: " + "; ".join(problems))
        # One summary row under THIS slot's own name. The two syncs log under
        # their own names, which a manual /jobs/fundamentals run shares, so
        # only this row proves the scheduled slot (new code) ran.
        _run_log(conn, "refresh_fundamentals", "success",
                 sum(int((out.get(n) or {}).get("written") or 0) for n, _ in jobs),
                 f"source={out['source']}")
        return out
    finally:
        conn.close()


def _data_quality_job() -> dict:
    """
    Weekdays 19:00 IST: stale bars, interior gaps, bad ticks, per-symbol
    fundamentals staleness, over the scan universe. REPORT-ONLY: it never
    filters or blocks a scan.

    The full report is stored (engine_settings.data_quality_latest) BEFORE any
    raise, so the detail is readable the moment the slot is marked failed.
    A CRITICAL finding raises, which _guarded records as a failed slot and
    persists to ingestion_runs (it does the logging, so this job does not log
    the failure a second time). Warnings return normally with the counts.
    """
    skipped = _skip_today("data_quality")
    if skipped is not None:
        log.info("Data-quality slot skipped: %s", skipped.get("reason") or skipped["status"])
        return skipped

    import json
    import data_quality
    from ingest import _run_log, connect

    conn = connect()
    try:
        rep = data_quality.run_checks(conn)
        with conn.cursor() as cur:
            cur.execute(
                "insert into engine_settings (key, value, updated_at) values "
                "('data_quality_latest', %s::jsonb, now()) "
                "on conflict (key) do update set value = excluded.value, updated_at = now()",
                (json.dumps(rep, default=str),))
        conn.commit()
        if rep["severity"] == "critical":
            raise RuntimeError("data_quality_critical: " + "; ".join(rep["critical"])[:400])
        _run_log(conn, "data_quality", "success", rep["universe"],
                 "; ".join(rep["warnings"])[:500] or None)
        _probe_once(conn)
        return {"severity": rep["severity"], "universe": rep["universe"],
                "warnings": rep["warnings"]}
    finally:
        conn.close()


def _probe_once(conn) -> None:
    """
    Step 1.5, hands-off: the first evening this slot runs with a valid Upstox
    token, probe historical intraday availability and store the verdict. Runs
    once (a stored verdict is kept). It must never fail the data-quality slot
    or hide its report, so every error is logged and swallowed; the status
    endpoint shows "pending" until a verdict exists.
    """
    try:
        import data_probe
        data_probe.probe_once(conn)
    except Exception:
        conn.rollback()
        log.exception("Intraday probe did not complete (will retry next evening)")


def _sync_holidays_job() -> dict:
    """
    Monthly market-holiday refresh, first Monday 06:00 IST.

    Upstox's holidays endpoint returns the CURRENT YEAR ONLY, so without this
    the calendar cannot learn next year's holidays, and the holiday guard
    would let a scan run against a closed market on 1 Jan onward.

    An empty result, or one that came from the bundled fallback instead of
    the API, is raised rather than reported as success. The fallback holds
    only the five fixed-date holidays, so a run that "succeeded" on it would
    look healthy while the lunar dates (Holi, Diwali, Eid ...) went stale.
    The rows are already committed when this raises; only the run record is
    affected.
    """
    from ingest import _run_log, connect
    from market_calendar import sync_holidays

    conn = connect()
    try:
        result = sync_holidays(conn)
        fetched, source = result.get("fetched", 0), result.get("source")
        if not fetched:
            raise RuntimeError(f"holiday_sync_empty: source={source}")
        if source != "upstox_api":
            raise RuntimeError(f"holiday_sync_degraded: source={source}, "
                               f"{fetched} rows (fixed-date holidays only)")
        _run_log(conn, "sync_holidays", "success", fetched)
        return result
    finally:
        conn.close()


def _postclose_catchup_job() -> dict:
    """R-161 (owner's go, 23 Dec 2026 19:2x IST): run the postclose slot once more when today's bars are missing after 18:30 on a weekday (a restart inside the slot
    killed it on 23 Dec), then the engine-2 postclose, the Surge report and the setup v2 scan, in that order. Does nothing when the bars are current."""
    import json
    from ingest import connect
    d = datetime.now(IST).date()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("select max(trade_date) from ohlcv_daily")
            last = cur.fetchone()[0]
    finally:
        conn.close()
    if last is not None and last >= d:
        return {"skipped": f"bars current ({last})"}
    log.warning("POSTCLOSE|CATCHUP latest bar %s on %s: re-running postclose", last, d)
    out = {"latest_bar_before": str(last), "postclose": _postclose()}
    j = _scheduler.get_job("engine2_postclose") if _scheduler is not None else None
    if j is not None:
        j.func(*j.args)
        out["engine2_postclose"] = "ran"
    try:
        import e2_service
        out["surge_report"] = e2_service._surge_report_if_idle("catchup")
    except Exception:                                 # noqa: BLE001
        log.exception("POSTCLOSE|CATCHUP surge report not started")
    try:
        from surge_setup_v2 import report_integration as SV2
        out["setup_v2_scan"] = SV2.scan_job()
    except Exception:                                 # noqa: BLE001
        log.exception("POSTCLOSE|CATCHUP setup v2 scan failed")
    log.info("POSTCLOSE|CATCHUP %s", json.dumps(out, default=str)[:1500])
    return out


def _schedule_postclose_catchup() -> None:
    if (os.environ.get("POSTCLOSE_CATCHUP", "on") or "on").strip().lower() == "off":
        log.info("postclose catch-up not scheduled (POSTCLOSE_CATCHUP=off)")
        return
    now = datetime.now(IST)
    hh, mm = (int(x) for x in POSTCLOSE_TIME.split(":"))
    if now.weekday() >= 5 or (now.hour, now.minute) < (hh, mm):
        return
    from apscheduler.triggers.date import DateTrigger
    _scheduler.add_job(_guarded, DateTrigger(run_date=now + timedelta(minutes=2), timezone=IST), args=["postclose_catchup", _postclose_catchup_job],
                       id="postclose_catchup", replace_existing=True, misfire_grace_time=900)
    log.info("Scheduled postclose catch-up check 2 minutes after start (runs only if today's bars are missing)")


SLOTS = {
    "premarket": (PREMARKET_TIME, _premarket),
    "postclose": (POSTCLOSE_TIME, _postclose),
}


# ---------------------------------------------------------------------
# Kill switch
#
# Persistent via a row in engine_settings, not a flag file. engine_settings
# is already the established pattern in this codebase for exactly this
# kind of small persistent engine state (last_scan_summary uses it the
# same way) — queryable through the same Supabase interface already used
# for everything else here, and introduces no new dependency: the kill
# endpoint already needs DB access to do anything.
#
# DB read failure at start() defaults to STARTING, not staying killed.
# The DB being briefly unreachable at boot must not silently leave the
# whole engine dark with no scan running and no visible reason — that is
# a worse failure mode than the rare case of an intended kill not
# surviving a startup race with a DB outage.
# ---------------------------------------------------------------------
def _kill_switch_active(conn=None) -> bool:
    own_conn = conn is None
    try:
        # Connection acquisition moved INSIDE the try. It was outside on
        # the first pass — tested directly, and a connect() failure
        # propagated straight out uncaught instead of degrading to "not
        # killed", which is the entire point of this function on a DB
        # outage.
        if own_conn:
            from ingest import connect
            conn = connect()
        # The read itself lives in ingest.kill_switch_active so scan.py and
        # this module cannot drift apart. Only connection handling stays here.
        from ingest import kill_switch_active
        return kill_switch_active(conn)
    except Exception:
        log.exception("Kill-switch check failed — defaulting to NOT killed "
                      "(starting the scheduler rather than staying dark)")
        return False
    finally:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _token_source() -> str:
    """analytics | daily_login | none for the SURGE|SWITCHES line: which token the engine would use right now (never the token itself)."""
    try:
        from upstox_client import TokenStore
        return TokenStore().source()
    except Exception:                                 # noqa: BLE001
        log.exception("SURGE|SWITCHES token_source could not be read")
        return "unknown"


def start() -> BackgroundScheduler | None:
    global _scheduler
    if not SCHEDULER_ENABLED:
        log.info("Scheduler disabled by SCHEDULER_ENABLED")
        return None
    if _scheduler is not None:
        return _scheduler
    if _kill_switch_active():
        log.warning("Kill switch active — scheduler NOT started. "
                   "POST /jobs/kill-switch/reset to clear.")
        return None

    _scheduler = BackgroundScheduler(timezone=IST)
    try:                                              # one line with the effective Surge switch states (read in this process, only these names): how a deploy is verified without reading the variable list
        import json as _json
        import surge_confluence, surge_d1_live, surge_l12, surge_legs, surge_report, surge_trades, surge_triage, surge_v3
        log.info("SURGE|SWITCHES|%s", _json.dumps({"phase1": surge_v3.master(), "trades": surge_trades.mode(), "d1_live": surge_d1_live.modes(),
                                                   "d1_master": os.environ.get("SURGE_P0_D1_LIVE", "off") or "off", "d1_warn_legs": list(surge_d1_live.warn_legs()),
                                                   "confluence_weight": surge_confluence.weight(), "max_rows": surge_report.MAX_ROWS, "coiling": surge_v3.effective("coiling"), "late": surge_v3.effective("late"),
                                                   "triage": surge_triage.mode(), "invalid_gate": surge_legs.mode(), "invalid_cap": "on" if surge_legs.cap_invalid() else "off",
                                                   "token_source": _token_source(),
                                                   "volume": {"pace": surge_l12.VOL_X, "pace_event": surge_l12.EVENT_VOL_X, "hard_deadline": surge_l12.VOLUME_HARD_DEADLINE.strftime("%H:%M"),
                                                              "pause_on_volume": surge_l12.VALIDITY_PAUSE_ON_VOLUME, "u_curve_points": len(surge_l12.U_CURVE), "u_curve_default": surge_l12.U_CURVE == surge_l12.DEFAULT_U_CURVE}},
                                                  sort_keys=True, separators=(",", ":")))
    except Exception:                                 # noqa: BLE001
        log.exception("SURGE|SWITCHES line failed (scheduler unaffected)")
    try:                                              # Analytics Token diagnostic (R-65): only when the Analytics Token variable is set; three read-only GETs once per process in a daemon thread
        import surge_token_diag
        surge_token_diag.start_background()
        surge_token_diag.start_background_min15()                 # Phase 3 item 3 (17 Dec): two read-only 15-minute history probes, once per process
    except Exception:                                 # noqa: BLE001
        log.exception("SURGE|TOKEN diagnostic could not start (scheduler unaffected)")
    try:                                              # R-125 (22 Dec): read-only Upstox data probe, once per process; UPSTOX_PROBE off by default (nothing runs, nothing is logged)
        import upstox_probe
        upstox_probe.start_background(upstox_probe.sample_from_db)
    except Exception:                                 # noqa: BLE001
        log.exception("UPSTOX|PROBE could not start (scheduler unaffected)")
    for slot, (hhmm, fn) in SLOTS.items():
        hour, minute = (int(x) for x in hhmm.split(":"))
        _scheduler.add_job(
            _guarded, CronTrigger(day_of_week="mon-fri", hour=hour, minute=minute,
                                  timezone=IST),
            args=[slot, fn], id=slot, replace_existing=True,
            misfire_grace_time=900,   # a restart near the slot still runs it
            coalesce=True,            # never run a backlog twice
            max_instances=1,
        )
        log.info("Scheduled %s at %s IST (Mon-Fri)", slot, hhmm)

    # Hourly intraday scans. A run that cannot see the market raises
    # ScanAborted and leaves existing signals alone, so a holiday costs
    # nothing.
    hours = [h.strip() for h in INTRADAY_HOURS.split(",") if h.strip()]
    if hours:
        _scheduler.add_job(
            _guarded,
            CronTrigger(day_of_week="mon-fri", hour=",".join(hours), minute=0,
                        timezone=IST),
            args=["intraday", _intraday], id="intraday", replace_existing=True,
            misfire_grace_time=600, coalesce=True, max_instances=1,
        )
        log.info("Scheduled intraday hourly at %s:00 IST (Mon-Fri)",
                 ", ".join(hours))

    # Monthly maintenance. APScheduler AND-s day with day_of_week (Unix cron
    # ORs them), so "day 1-7 + Saturday" is exactly the first Saturday and
    # /jobs/schedule reports the true next run instead of a misleading weekly
    # one. misfire_grace_time is 6h: a deploy landing on the 06:00 slot must
    # not push a monthly job out by a whole month.
    if UNIVERSE_SYNC_ENABLED:
        _scheduler.add_job(
            _guarded,
            CronTrigger(day="1-7", day_of_week="sat", hour=6, minute=0,
                        timezone=IST),
            args=["sync_universe", _sync_universe_job], id="sync_universe",
            replace_existing=True, misfire_grace_time=21600,
            coalesce=True, max_instances=1,
        )
        log.info("Scheduled sync_universe first Saturday 06:00 IST")

    if HOLIDAY_SYNC_ENABLED:
        _scheduler.add_job(
            _guarded,
            CronTrigger(day="1-7", day_of_week="mon", hour=6, minute=0,
                        timezone=IST),
            args=["sync_holidays", _sync_holidays_job], id="sync_holidays",
            replace_existing=True, misfire_grace_time=21600,
            coalesce=True, max_instances=1,
        )
        log.info("Scheduled sync_holidays first Monday 06:00 IST")

    if DATA_QUALITY_ENABLED:
        dh, dm = (int(x) for x in DATA_QUALITY_TIME.split(":"))
        _scheduler.add_job(
            _guarded, CronTrigger(day_of_week="mon-fri", hour=dh, minute=dm, timezone=IST),
            args=["data_quality", _data_quality_job], id="data_quality",
            replace_existing=True, misfire_grace_time=900, coalesce=True, max_instances=1,
        )
        log.info("Scheduled data_quality at %s IST (Mon-Fri)", DATA_QUALITY_TIME)

    if FUNDAMENTALS_REFRESH_ENABLED:
        fh, fm = (int(x) for x in FUNDAMENTALS_REFRESH_TIME.split(":"))
        _scheduler.add_job(
            _guarded,
            CronTrigger(month=FUNDAMENTALS_REFRESH_MONTHS, day_of_week="fri",
                        hour=fh, minute=fm, timezone=IST),
            args=["refresh_fundamentals", _refresh_fundamentals_job],
            id="refresh_fundamentals", replace_existing=True,
            misfire_grace_time=21600, coalesce=True, max_instances=1,
        )
        log.info("Scheduled refresh_fundamentals Fridays %s IST, months %s",
                 FUNDAMENTALS_REFRESH_TIME, FUNDAMENTALS_REFRESH_MONTHS)

    import engine_mode
    log.info("ENGINE_MODE=%s (%s publishes signals; set ENGINE_MODE=legacy and redeploy to roll back)", engine_mode.current(),
             "Engine 2" if engine_mode.is_engine2() else "the original engine")
    try:                                              # Engine 2 jobs; must never be able to stop the live scheduler
        import e2_service
        e2_service.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("Engine 2 scheduling not registered (live scheduler unaffected)")

    try:                                              # daily unreviewed-signal count; never able to stop the scheduler
        import verification
        verification.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("Verification reconciliation not scheduled (live scheduler unaffected)")

    try:                                              # daily corporate-action adjustment check (DQ_ADJ_CHECK, default on); logs, quarantines, never changes a price
        import data_integrity
        data_integrity.schedule(_scheduler, _guarded, IST)
        data_integrity.schedule_extend(_scheduler, _guarded, IST)      # only with DQ_EXTEND_HISTORY=on
    except Exception:                                 # noqa: BLE001
        log.exception("adjustment_check not scheduled (live scheduler unaffected)")

    try:                                              # Phase 3 item 1 (17 Dec 2026): one-shot ISIN / instrument-key repair for a symbol whose key died at a face-value split (JSWDULUX); SYMBOL_REPAIR=off disables
        import symbol_repair
        symbol_repair.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("symbol_repair not scheduled (live scheduler unaffected)")

    try:                                              # Phase 3 item 2 (17 Dec 2026): events calendar (NSE board meetings = earnings dates); nothing in the live report reads it; EVENTS_SYNC=off disables
        import events_calendar
        events_calendar.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("events_calendar not scheduled (live scheduler unaffected)")

    try:                                              # Phase 3 item 3 (17 Dec 2026): the TARGETED 15-minute store (the sessions around the replayed signals); nothing in the live report path reads it
        import min15_store
        min15_store.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("min15_store not scheduled (live scheduler unaffected)")

    try:                                              # 26 Dec 2026 (R-196): one-off 1-hour / 4-hour timeframe study in a separate low-priority process; log only; off unless R196_TF_STUDY=on
        import r196_timeframes
        r196_timeframes.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("r196_timeframes not scheduled (live scheduler unaffected)")

    try:                                              # 26 Dec 2026 (R-192): one-off 15-minute validation of the base breakout volume-pace fill; log only; off unless R192_PACE_REPLAY=on
        import r192_pace_replay
        r192_pace_replay.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("r192_pace_replay not scheduled (live scheduler unaffected)")

    try:                                              # 17 Dec 2026 (R-100): quarterly results XBRL -> EPS facts for the seasonal random-walk SUE; nothing in the live report reads it; XBRL_FETCH=off disables
        import results_xbrl
        results_xbrl.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("results_xbrl not scheduled (live scheduler unaffected)")

    try:                                              # 22 Dec 2026 (R-119 item 2): full point-in-time financials from the same filings (results_fin); XBRL_FIN=off by default: nothing is scheduled until the owner sets it
        import results_fin
        results_fin.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("results_fin not scheduled (live scheduler unaffected)")

    try:                                              # 22 Dec 2026 (known issue 62, R-122): read-only probe of the Integrated Filing listing; XBRL_INTEGRATED=off by default: nothing is scheduled
        import results_integrated
        results_integrated.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("results_integrated not scheduled (live scheduler unaffected)")

    try:                                              # 22 Dec 2026 (R-119 item 9b): promoter pledge from the SHP XBRL filings (shp_pledge); SHP_PLEDGE=off by default: nothing is scheduled
        import shp_pledge
        shp_pledge.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("shp_pledge not scheduled (live scheduler unaffected)")

    try:                                              # 22 Dec 2026 (R-119 item 9c): daily bulk / block deal collector (history builds forward); BULK_BLOCK=off by default: nothing is scheduled
        import bulk_block
        bulk_block.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("bulk_block not scheduled (live scheduler unaffected)")

    try:                                              # 17 Dec 2026 (R-100 item 6): one-off intraday simulation of the Event desk from the 15-minute store (research only; writes one research_results row); INTRADAY_SIM=off disables
        import intraday_sim
        intraday_sim.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("intraday_sim not scheduled (live scheduler unaffected)")

    try:                                              # 17 Dec 2026 (R-96): PEAD shadow scanner on the reaction proxy (rows and forward marks only; every row tagged 'momentum proxy, not earnings surprise'); PEAD_SHADOW=off disables
        import pead_scan
        pead_scan.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("pead_scan not scheduled (live scheduler unaffected)")

    try:                                              # 23 Dec 2026 (R-149): SUE earnings-surprise desk, long only, SHADOW rows and marks (sue_desk_shadow); SUE_DESK=off by default: nothing is scheduled
        import sue_desk
        sue_desk.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("sue_desk not scheduled (live scheduler unaffected)")

    try:                                              # 23 Dec 2026 (R-161): POSTCLOSE_CATCHUP (on | off, default on): a restart that killed the 18:30 postclose re-runs it once
        _schedule_postclose_catchup()
    except Exception:                                 # noqa: BLE001
        log.exception("postclose catch-up not scheduled (live scheduler unaffected)")

    try:                                              # 23 Dec 2026 (R-163): NSE corporate announcements, shadow (CORP_ANN, default off)
        import corp_announcements
        corp_announcements.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("corp_announcements not scheduled (live scheduler unaffected)")

    try:                                              # 23 Dec 2026 (R-152): setup v2 forward monitoring (surge_setup_v2/); SURGE_SETUP_V2_ENGINE=off by default: nothing is scheduled
        from surge_setup_v2 import report_integration as SV2
        SV2.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("surge_setup_v2 not scheduled (live scheduler unaffected)")

    try:                                              # 17 Dec 2026 (R-97): survivor-free price history from the NSE bhavcopy archive (whole months, arrays per security); nothing in the live report reads it; BHAV_ARCHIVE=off disables
        import bhav_archive
        bhav_archive.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("bhav_archive not scheduled (live scheduler unaffected)")

    try:                                              # Phase 3 data reachability probe (17 Dec 2026): status codes and field names only, once after start; DATA_PROBE=off disables
        import data_probe
        data_probe.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("data_probe not scheduled (live scheduler unaffected)")

    try:                                              # Surge shadow rows (SURGE_P0_PERSIST=on only): flush + 90-day cleanup; isolated like the others
        import surge_shadow_store
        surge_shadow_store.schedule(_scheduler, _guarded, IST)
    except Exception:                                 # noqa: BLE001
        log.exception("surge_shadow_rows not scheduled (live scheduler unaffected)")

    try:                                              # Item 9b: the daily ladder over the open Surge trades (SURGE_V3_TRADES != off), after the 19:30 report; isolated like the others
        import surge_trades
        if surge_trades.mode() != "off":
            _scheduler.add_job(
                _guarded, CronTrigger(day_of_week="mon-fri", hour="19", minute="40", timezone=IST),
                args=["surge_trades", _surge_trades_job], id="surge_trades", replace_existing=True,
                misfire_grace_time=3600, coalesce=True, max_instances=1,
            )
            log.info("Scheduled surge_trades Mon-Fri 19:40 IST (SURGE_V3_TRADES=%s)", surge_trades.mode())
            _scheduler.add_job(                       # the cleanup once, 90 s after the start (idempotent)
                _guarded, DateTrigger(run_date=datetime.now(IST) + timedelta(seconds=90), timezone=IST),
                args=["surge_trades_cleanup", _surge_trades_cleanup_job], id="surge_trades_cleanup", replace_existing=True, misfire_grace_time=3600,
            )
        else:
            log.info("surge_trades not scheduled (SURGE_V3_TRADES=off)")
    except Exception:                                 # noqa: BLE001
        log.exception("surge_trades not scheduled (live scheduler unaffected)")

    try:                                              # Surge intraday trigger monitor; isolated: a failure here must never stop the live scheduler
        import surge_triggers
        if surge_triggers.MODE == "on":
            _scheduler.add_job(
                _guarded, CronTrigger(day_of_week="mon-fri", hour="9-15", minute="0,15,30,45", timezone=IST),
                args=["surge_trigger", _surge_trigger_job], id="surge_trigger", replace_existing=True,
                misfire_grace_time=300, coalesce=True, max_instances=1,
            )
            log.info("Scheduled surge_trigger every 15 min 09:15-15:30 IST (Mon-Fri)")
        else:
            log.info("surge_trigger not scheduled (SURGE_TRIGGER_MODE=off)")
    except Exception:                                 # noqa: BLE001
        log.exception("Surge trigger monitor not scheduled (live scheduler unaffected)")

    _scheduler.start()
    return _scheduler


def status() -> dict:
    jobs = []
    if _scheduler:
        for job in _scheduler.get_jobs():
            jobs.append({
                "slot": job.id,
                "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
            })
    import engine_mode
    return {
        "enabled": SCHEDULER_ENABLED,
        "engine_mode": engine_mode.current(),
        "now_ist": datetime.now(IST).isoformat(),
        "slots": {**{k: v[0] for k, v in SLOTS.items()},
                  "intraday": f"hourly {INTRADAY_HOURS}"},
        "jobs": jobs,
        "last_runs": _last_runs,
    }

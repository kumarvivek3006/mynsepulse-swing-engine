"""
Ingestion jobs for the swing engine.

Writes over a direct Postgres connection rather than PostgREST: the initial
backfill is roughly 375k rows and COPY is the only sane way to move that.
It also sidesteps having to expose the `swing` schema to the REST API.

Job order matters on a cold start:

    sync_universe            -> symbols
    sync_corporate_actions   -> corporate_actions
    backfill_prices          -> ohlcv_daily (raw, unadjusted)
    apply_adjustments        -> ohlcv_daily.adj_factor
    sync_surveillance        -> surveillance

Adjustments run after prices because a factor is only meaningful once the
bars it applies to exist. Re-running any job is safe; all writes upsert.
"""

from __future__ import annotations

import io
import logging
import os
from datetime import date, datetime, timedelta

import psycopg
from psycopg import sql

from nse_client import NSEClient, NSEUnavailable
from upstox_client import InstrumentMaster, UpstoxClient

log = logging.getLogger(__name__)

DATABASE_URL = os.environ.get("DATABASE_URL", "")
UNIVERSE = os.environ.get("UNIVERSE", "nifty500")
BACKFILL_YEARS = int(os.environ.get("BACKFILL_YEARS", "3"))


_DBPOOL = {"checkout_timeouts": 0, "connect_errors": 0}                    # process-lifetime counters for the DBPOOL log lines


def connect() -> psycopg.Connection:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set")
    # search_path is passed as a startup option, NOT as a SET statement.
    # Supabase's transaction pooler gives each statement a different backend
    # session, so a SET does not reliably persist — which surfaced as an
    # intermittent 'relation "gate_log" does not exist' on identical code.
    #
    # prepare_threshold=None disables psycopg's automatic prepared statements
    # for the same reason. psycopg promotes a query to a server-side prepared
    # statement after five executions, but the PREPARE lives in one backend
    # session while the pooler routes the next EXECUTE to another — giving
    # 'prepared statement "_pg3_N" does not exist'. It only appears under
    # loops that repeat one query, such as the 500-symbol price backfill.
    try:
        conn = psycopg.connect(
            DATABASE_URL,
            autocommit=False,
            options="-c search_path=swing,public",
            prepare_threshold=None,
        )
    except psycopg.OperationalError as exc:                                # R-115 item 2: the pooler's checkout timeout is counted and logged by name; the error still propagates unchanged
        msg = str(exc)
        if "ECHECKOUTTIMEOUT" in msg or "checkout" in msg.lower() or "max clients" in msg.lower() or "too many" in msg.lower():
            _DBPOOL["checkout_timeouts"] += 1
            log.error("DBPOOL|CHECKOUT_TIMEOUT #%d (%s)", _DBPOOL["checkout_timeouts"], msg.strip().replace("\n", " ")[:160])
        else:
            _DBPOOL["connect_errors"] += 1
            log.error("DBPOOL|CONNECT_ERROR #%d (%s)", _DBPOOL["connect_errors"], msg.strip().replace("\n", " ")[:160])
        raise
    return conn


def _run_log(conn, job: str, status: str, rows: int = 0, error: str | None = None):
    with conn.cursor() as cur:
        cur.execute(
            "insert into ingestion_runs (job, finished_at, status, rows_written, error) "
            "values (%s, now(), %s, %s, %s)",
            (job, status, rows, error),
        )
    conn.commit()


def kill_switch_active(conn) -> bool:
    """
    True if engine_settings.kill_switch is {"active": true}.

    ONE implementation, shared by scheduler.start() and run_scan(). Until now
    only start() read the flag, so the switch stopped scheduled jobs and
    nothing else: a scan already running finished and published, and a manual
    POST /jobs/scan still ran and published while "stopped".

    FAILS OPEN on a read error (returns False). A scan that cannot read the
    flag is a scan that is probably about to fail on its own queries; refusing
    to run on a transient hiccup would leave the engine dark with no visible
    reason, the failure mode start() already avoids for the same reason. The
    transaction is rolled back so a failed read cannot leave the connection
    in an aborted state that makes the NEXT, unrelated query fail confusingly.
    """
    try:
        with conn.cursor() as cur:
            cur.execute("select value from engine_settings "
                        "where key = 'kill_switch'")
            row = cur.fetchone()
        return bool(row and row[0] and row[0].get("active"))
    except Exception:
        log.exception("Kill-switch read failed — treating as NOT killed")
        try:
            conn.rollback()
        except Exception:
            pass
        return False


# ---------------------------------------------------------------------
# 1. Universe
# ---------------------------------------------------------------------
MAX_UNIVERSE_RETIREMENTS = int(os.environ.get("MAX_UNIVERSE_RETIREMENTS", "5"))


def _plan_universe_collisions(rows: list[tuple], owner: dict[str, str]):
    """
    Resolve unique-key collisions BEFORE writing the universe.

    symbols has symbol as its primary key and upstox_instrument_key as a
    second, separate unique column. The insert's ON CONFLICT (symbol) covers
    "same ticker, attributes changed". It does NOT cover an incoming
    (new_ticker, K) where K already belongs to a different row — which is
    exactly what an NSE ticker rename looks like, since the ISIN-based
    instrument key survives the rename (the reason keys are stored at all).
    That raised UniqueViolation on symbols_upstox_instrument_key_key and made
    cold_start fail at its first step, despite being documented as idempotent.

    rows:  (symbol, key, isin, name, type, industry, True) per constituent
    owner: {key: symbol currently holding it in the table}

    Returns (kept, retire, dropped):
      kept    rows safe to upsert (one per key)
      retire  {old_symbol: (key, new_symbol)} rows whose key must be freed
      dropped [(symbol, key, kept_symbol)] intra-batch duplicates

    Deliberately NOT done: changing a symbol's primary key. Every history
    table references symbols(symbol) with no ON UPDATE CASCADE, so a rename
    would either fail on any symbol with history or rewrite it wholesale.
    The old row is retired instead and its history stays put under it.
    """
    by_key: dict[str, list[tuple]] = {}
    for r in rows:
        by_key.setdefault(r[1], []).append(r)

    kept, dropped = [], []
    for r in rows:                            # constituent order preserved
        key, group = r[1], by_key[r[1]]
        if len(group) == 1:
            kept.append(r)
            continue
        # Two constituents resolved to one instrument. Keep the one that
        # already owns the key (stable identity); otherwise the first.
        winner = next((g for g in group if g[0] == owner.get(key)), group[0])
        if r is winner:
            kept.append(r)
        elif r[0] != winner[0]:
            dropped.append((r[0], key, winner[0]))

    retire: dict[str, tuple[str, str]] = {}
    for sym, key, *_ in kept:
        holder = owner.get(key)
        if holder is not None and holder != sym:
            retire[holder] = (key, sym)
    return kept, retire, dropped


def sync_universe(conn, nse: NSEClient, master: InstrumentMaster) -> int:
    """
    NSE index constituents joined to Upstox instrument keys.

    Resolution is attempted by ISIN first. NSE tickers and Upstox trading
    symbols do occasionally disagree, but ISINs do not, and the whole
    reason for storing instrument keys is that they survive renames.
    """
    constituents = nse.index_constituents(UNIVERSE)
    master.load()

    by_isin = {i.isin: i for i in master.equities() if i.isin}
    rows, unresolved = [], []

    for c in constituents:
        inst = by_isin.get(c.isin) if c.isin else None
        if inst is None:
            inst = master.resolve(c.symbol)
        if inst is None:
            unresolved.append(c.symbol)
            continue
        rows.append((c.symbol, inst.instrument_key, c.isin or inst.isin,
                     c.company_name, inst.instrument_type, c.industry, True))

    if unresolved:
        # Not fatal, but never silent: a constituent we cannot price is a
        # hole in the universe and needs to be seen.
        log.warning("Unresolved constituents (%d): %s",
                    len(unresolved), ", ".join(sorted(unresolved)[:25]))

    if len(rows) < len(constituents) * 0.9:
        raise NSEUnavailable(
            f"Only resolved {len(rows)}/{len(constituents)} constituents to "
            "instrument keys. Refusing to write a degraded universe."
        )

    with conn.cursor() as cur:
        cur.execute("select upstox_instrument_key, symbol from symbols "
                    "where upstox_instrument_key = any(%s)",
                    ([r[1] for r in rows],))
        owner = dict(cur.fetchall())

    rows, retire, dropped = _plan_universe_collisions(rows, owner)

    for sym, key, kept_sym in dropped:
        log.warning("Instrument %s resolved for both %s and %s; keeping %s, "
                    "skipping %s", key, kept_sym, sym, kept_sym, sym)

    # A rename is rare — a handful a year. Many in one sync means the
    # instrument master or the constituent feed is wrong, and retiring
    # that many rows would quietly gut the universe. Same philosophy as the
    # 90%-resolved guard above: refuse rather than write a degraded universe.
    if len(retire) > MAX_UNIVERSE_RETIREMENTS:
        raise NSEUnavailable(
            f"{len(retire)} instrument keys changed owner in one sync "
            f"(limit {MAX_UNIVERSE_RETIREMENTS}): "
            f"{sorted(retire)[:10]}. Refusing to write a degraded universe.")

    with conn.cursor() as cur:
        cur.execute("update symbols set in_nifty500 = false")
        for old_sym, (key, new_sym) in sorted(retire.items()):
            # Non-destructive. History stays under old_sym; the new symbol
            # is backfilled by instrument key straight afterwards.
            log.warning("Instrument %s moved %s -> %s: retiring %s "
                        "(history kept, key freed)", key, old_sym, new_sym, old_sym)
            cur.execute(
                "update symbols set upstox_instrument_key = null, "
                "is_active = false, in_nifty500 = false, updated_at = now() "
                "where symbol = %s", (old_sym,))
        cur.executemany(
            """
            insert into symbols
                (symbol, upstox_instrument_key, isin, company_name, series,
                 industry, in_nifty500, is_active, updated_at)
            values (%s, %s, %s, %s, %s, %s, %s, true, now())
            on conflict (symbol) do update set
                upstox_instrument_key = excluded.upstox_instrument_key,
                isin         = coalesce(excluded.isin, symbols.isin),
                company_name = excluded.company_name,
                industry     = coalesce(excluded.industry, symbols.industry),
                in_nifty500  = excluded.in_nifty500,
                is_active    = true,
                updated_at   = now()
            """,
            rows,
        )
    conn.commit()
    log.info("Universe synced: %d symbols (%d unresolved, %d retired, "
             "%d duplicate-skipped)", len(rows), len(unresolved),
             len(retire), len(dropped))
    return len(rows)


# ---------------------------------------------------------------------
# 2. Corporate actions
# ---------------------------------------------------------------------
def sync_corporate_actions(conn, nse: NSEClient, years: int = BACKFILL_YEARS) -> int:
    """Fetched in 90-day windows — NSE truncates wide date ranges."""
    end = date.today()
    start = end - timedelta(days=365 * years + 30)
    written, cursor = 0, start

    with conn.cursor() as cur:
        while cursor < end:
            window_end = min(cursor + timedelta(days=90), end)
            for ca in nse.corporate_actions(cursor, window_end):
                cur.execute(
                    """
                    insert into corporate_actions
                        (symbol, ex_date, action_type, ratio_from, ratio_to, raw_purpose)
                    select %s, %s, %s, %s, %s, %s
                    where exists (select 1 from symbols where symbol = %s)
                    on conflict (symbol, ex_date, action_type, raw_purpose) do nothing
                    """,
                    (ca.symbol, ca.ex_date, ca.action_type, ca.ratio_from,
                     ca.ratio_to, ca.purpose, ca.symbol),
                )
                written += cur.rowcount
            cursor = window_end + timedelta(days=1)
    conn.commit()
    log.info("Corporate actions written: %d", written)
    return written


# ---------------------------------------------------------------------
# 3. Prices
# ---------------------------------------------------------------------
def backfill_prices(conn, client: UpstoxClient, years: int = BACKFILL_YEARS,
                    only_missing: bool = True) -> int:
    """
    Resumable price backfill.

    Each symbol is fetched from the day after its latest stored bar, so an
    interrupted run picks up where it stopped instead of re-downloading
    three years. COPY is used per symbol via a staging table so a failure
    mid-symbol cannot leave partial bars committed.
    """
    end = date.today()
    default_start = end - timedelta(days=365 * years)

    with conn.cursor() as cur:
        cur.execute("""
            select s.symbol, s.upstox_instrument_key, max(o.trade_date)
            from symbols s
            left join ohlcv_daily o on o.symbol = s.symbol
            where s.is_active and s.upstox_instrument_key is not null
            group by s.symbol, s.upstox_instrument_key
            order by s.symbol
        """)
        targets = cur.fetchall()

    total = 0
    failed: list[dict] = []
    for symbol, instrument_key, latest in targets:
        start = (latest + timedelta(days=1)) if latest else default_start
        if only_missing and start > end:
            continue

        try:
            n_before = len(failed)
            candles = client.historical_daily(instrument_key, start, end, label=symbol, failures=failed)
            for f_ in failed[n_before:]:
                f_["last_stored_bar"] = str(latest) if latest else None
        except Exception as exc:
            log.error("Backfill failed for %s: %s", symbol, exc)
            continue

        if not candles:
            continue

        buf = io.StringIO()
        for c in candles:
            # [ts, open, high, low, close, volume, oi]
            ts = c[0][:10] if isinstance(c[0], str) else datetime.fromtimestamp(c[0] / 1000).date()
            buf.write(f"{symbol}\t{ts}\t{c[1]}\t{c[2]}\t{c[3]}\t{c[4]}\t{int(c[5])}\n")
        buf.seek(0)

        with conn.cursor() as cur:
            cur.execute("""
                create temp table if not exists _stage_ohlcv (
                    symbol text, trade_date date, open numeric, high numeric,
                    low numeric, close numeric, volume bigint
                ) on commit drop
            """)
            cur.execute("truncate _stage_ohlcv")
            with cur.copy("copy _stage_ohlcv from stdin") as copy:
                copy.write(buf.read())
            cur.execute("""
                insert into ohlcv_daily (symbol, trade_date, open, high, low, close, volume)
                select symbol, trade_date, open, high, low, close, volume from _stage_ohlcv
                on conflict (symbol, trade_date) do update set
                    open = excluded.open, high = excluded.high, low = excluded.low,
                    close = excluded.close, volume = excluded.volume
            """)
            total += cur.rowcount
        conn.commit()
        log.debug("%s: %d bars", symbol, len(candles))

    if failed:
        # One line naming every symbol whose history fetch was rejected, with the newest bar we still hold for it. Before this
        # the per-symbol error carried only the instrument key, and the symbol (and how stale it had become) had to be dug out
        # of the database.
        log.warning("Backfill: %d symbol(s) rejected by the history endpoint (their stored bars stop at 'last_stored_bar'): %s",
                    len({f_["label"] for f_ in failed}),
                    "; ".join(f"{f_['label']} {f_['key']} {f_['code']} last_stored_bar={f_['last_stored_bar']}"
                              for f_ in failed[:25]))
    log.info("Backfill complete: %d bars across %d symbols", total, len(targets))
    return total


# ---------------------------------------------------------------------
# 4. Adjustment factors
# ---------------------------------------------------------------------
def apply_adjustments(conn) -> int:
    """
    Verify that prices are corporate-action adjusted. Do not adjust them.

    Upstox returns history already adjusted for splits and bonuses. An
    earlier version of this job applied its own back-adjustment factors on
    top, which double-adjusted the series and inserted a 10x cliff into
    NESTLEIND across its 1:10 split — precisely the kind of artefact that
    base detection would read as a breakout.

    So this step now checks rather than mutates. For every split/bonus we
    know about, it measures the close-to-close move across the ex-date. On
    an already-adjusted series that move is ordinary. A move close to the
    action's ratio means the source stopped adjusting, and that must fail
    loudly rather than quietly feeding wrong levels into every stop loss.
    """
    with conn.cursor() as cur:
        # Any leftover factors from the old behaviour must go.
        cur.execute("update ohlcv_daily set adj_factor = 1.0 where adj_factor <> 1.0")
        reset = cur.rowcount
        if reset:
            log.warning("Reset %d bars carrying stale adjustment factors", reset)

        cur.execute("""
            select symbol, ex_date, action_type, ratio_from, ratio_to
            from corporate_actions
            where action_type in ('split','bonus')
              and ratio_from is not null and ratio_to is not null
            order by symbol, ex_date
        """)
        actions = cur.fetchall()

        suspect = []
        for symbol, ex_date, kind, a, b in actions:
            # ratio_from/ratio_to arrive as Decimal from a numeric column;
            # mixing Decimal with float literals raises TypeError.
            a, b = float(a), float(b)
            # Split "1:N": one share becomes N, so price scales by a/b.
            # Bonus "X:Y": X new shares per Y held, leaving X+Y shares for
            # every Y originally owned — the price factor is b/(a+b), not
            # a/(a+b). The two agree only when X == Y, which is why 1:1
            # bonuses hid this.
            expected = (a / b) if kind == "split" else (b / (a + b))
            if not expected or not (0 < expected < 0.95):
                continue

            cur.execute("""
                with bars as (
                    select trade_date, close,
                           lag(close) over (order by trade_date) as prev
                    from ohlcv_daily
                    where symbol = %s
                      and trade_date between %s::date - 10 and %s::date + 10
                )
                select trade_date, prev, close
                from bars
                where trade_date >= %s and prev is not null
                order by trade_date
                limit 1
            """, (symbol, ex_date, ex_date, ex_date))
            row = cur.fetchone()
            if not row or not row[1]:
                continue

            observed = float(row[2]) / float(row[1])
            # An unadjusted series moves by roughly the ratio across the
            # ex-date; an adjusted one barely moves at all. Flag only when
            # the observed move sits closer to the ratio than to 1.0.
            if observed < (1.0 + expected) / 2.0:
                suspect.append((symbol, ex_date, kind, expected, round(observed, 4)))

    conn.commit()

    if suspect:
        detail = "; ".join(f"{s} {d} {k} expected~{e:.3f} observed {o}"
                           for s, d, k, e, o in suspect[:10])
        raise RuntimeError(
            f"{len(suspect)} corporate action(s) appear UNADJUSTED in the price "
            f"series. Prices cannot be trusted for level derivation. {detail}"
        )

    log.info("Adjustment check passed: %d split/bonus events, none unadjusted", len(actions))
    return len(actions)


def aggregate_intraday(candles: list) -> dict | None:
    """
    Collapse intraday candles into one daily OHLCV bar.

    Upstox returns them newest-first, so the session OPEN is the last element
    and the latest price is the first. Getting that order wrong silently
    swaps open and close.
    """
    if not candles:
        return None
    try:
        highs = [float(c[2]) for c in candles]
        lows = [float(c[3]) for c in candles]
        return {
            "open": float(candles[-1][1]),
            "high": max(highs),
            "low": min(lows),
            "close": float(candles[0][4]),
            "volume": sum(int(c[5] or 0) for c in candles),
        }
    except (IndexError, TypeError, ValueError):
        return None


def sync_today_from_intraday(conn, client, only_missing: bool = True) -> int:
    """
    Write today's completed bar from the intraday endpoint.

    Upstox's historical-candle endpoint serves sessions up to the PREVIOUS
    trading day; today's data is only on the intraday endpoint until it rolls
    into history overnight. So a post-close backfill using history alone
    fetched nothing however late it ran — the bar was never there. Moving the
    slot later could not have fixed it.

    The row is upserted, so tomorrow's historical fetch overwrites it with the
    exchange-settled version. Any small discrepancy self-corrects within a day.
    """
    today = date.today()
    if today.weekday() >= 5:
        return 0

    with conn.cursor() as cur:
        cur.execute("""
            select s.symbol, s.upstox_instrument_key, max(o.trade_date)
            from symbols s
            left join ohlcv_daily o on o.symbol = s.symbol
            where s.is_active and s.upstox_instrument_key is not null
            group by s.symbol, s.upstox_instrument_key
            order by s.symbol
        """)
        targets = cur.fetchall()

    written = 0
    for symbol, key, latest in targets:
        if only_missing and latest is not None and latest >= today:
            continue
        try:
            bar = aggregate_intraday(client.intraday_today(key))
        except Exception as exc:
            log.debug("intraday fetch failed for %s: %s", symbol, exc)
            continue
        if not bar or bar["close"] <= 0:
            continue

        with conn.cursor() as cur:
            cur.execute("""
                insert into ohlcv_daily
                    (symbol, trade_date, open, high, low, close, volume)
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (symbol, trade_date) do update set
                    open = excluded.open, high = excluded.high,
                    low = excluded.low, close = excluded.close,
                    volume = excluded.volume
            """, (symbol, today, bar["open"], bar["high"], bar["low"],
                  bar["close"], bar["volume"]))
            written += cur.rowcount
        if written % 100 == 0:
            conn.commit()

    conn.commit()
    log.info("Today's bar from intraday: %d symbols written", written)
    return written


# ---------------------------------------------------------------------
# 4b. Indices
#
# Gate 1 (market regime) needs the index series themselves, which are not
# in the constituent universe. Upstox exposes them under the NSE_INDEX
# segment. Breadth is computed from our own 500 symbols, so only the
# headline index and VIX need fetching.
# ---------------------------------------------------------------------
INDEX_NAMES = {
    "NIFTY50": ["nifty 50", "nifty50"],
    "NIFTY500": ["nifty 500", "nifty500"],
    "INDIAVIX": ["india vix", "indiavix"],
}


def sync_indices(conn, client: UpstoxClient, master: InstrumentMaster,
                 years: int = BACKFILL_YEARS) -> int:
    master.load()
    index_instruments = [
        i for i in master._by_key.values() if i.segment == "NSE_INDEX"
    ]

    resolved: dict[str, str] = {}
    for code, aliases in INDEX_NAMES.items():
        for inst in index_instruments:
            label = (inst.name or inst.trading_symbol or "").strip().lower()
            if label in aliases:
                resolved[code] = inst.instrument_key
                break

    missing = set(INDEX_NAMES) - set(resolved)
    if "NIFTY50" in missing or "INDIAVIX" in missing:
        raise RuntimeError(
            f"Could not resolve required indices {sorted(missing)} in the Upstox "
            "instrument master. Market regime cannot be computed without them."
        )
    if missing:
        log.warning("Optional indices unresolved: %s", sorted(missing))

    end = date.today()
    default_start = end - timedelta(days=365 * years)
    total = 0

    with conn.cursor() as cur:
        for code, key in resolved.items():
            cur.execute("""
                insert into symbols (symbol, upstox_instrument_key, company_name,
                                     series, is_active, updated_at)
                values (%s, %s, %s, 'INDEX', true, now())
                on conflict (symbol) do update set
                    upstox_instrument_key = excluded.upstox_instrument_key,
                    series = 'INDEX', updated_at = now()
            """, (code, key, code))

            cur.execute("select max(trade_date) from ohlcv_daily where symbol = %s", (code,))
            latest = cur.fetchone()[0]
            start = (latest + timedelta(days=1)) if latest else default_start
            if start > end:
                continue

            try:
                candles = client.historical_daily(key, start, end)
            except Exception as exc:
                log.error("Index backfill failed for %s: %s", code, exc)
                continue

            for c in candles:
                ts = c[0][:10] if isinstance(c[0], str) else \
                    datetime.fromtimestamp(c[0] / 1000).date()
                cur.execute("""
                    insert into ohlcv_daily
                        (symbol, trade_date, open, high, low, close, volume)
                    values (%s, %s, %s, %s, %s, %s, %s)
                    on conflict (symbol, trade_date) do update set
                        open = excluded.open, high = excluded.high,
                        low = excluded.low, close = excluded.close
                """, (code, ts, c[1], c[2], c[3], c[4], int(c[5] or 0)))
                total += 1
            log.info("%s: %d bars", code, len(candles))

    conn.commit()
    log.info("Index backfill complete: %d bars", total)
    return total


# ---------------------------------------------------------------------
# 4c. Delivery percentage
#
# Additive only. No gate, score or signal reads this table — it is recorded
# so the backtest can later ask whether delivery expansion actually preceded
# the breakouts that worked. If it did, it earns a place in the engine then;
# until then it earns a chart and nothing more.
# ---------------------------------------------------------------------
def sync_delivery(conn, nse, days: int = 30,
                  start_date: date | None = None,
                  end_date: date | None = None) -> int:
    """
    Backfill delivery percentage.

    Default behaviour (start_date/end_date both None) fills FORWARD from
    whatever is already stored — this is what the daily post-close job
    calls, and it must stay cheap: one day's gap, one day's fetch.

    That default is also why a plain re-run with a bigger `days` value
    never reaches further back: `latest + 1 day` is already almost today,
    so `days` is silently ignored once any data exists. Passing explicit
    start_date/end_date bypasses the "since latest" logic entirely, for a
    genuine historical backfill — e.g. the 3 years the backtest's
    armed-delivery test needs, which the initial 30-day pull could not
    supply and therefore left every historical trade as 'unknown'.
    """
    with conn.cursor() as cur:
        cur.execute("select symbol from symbols where is_active "
                    "and coalesce(series,'') <> 'INDEX'")
        universe = {r[0] for r in cur.fetchall()}

        cur.execute("select max(trade_date) from delivery_daily")
        latest = cur.fetchone()[0]

    end = end_date or date.today()
    if start_date is not None:
        start = start_date
    else:
        start = (latest + timedelta(days=1)) if latest else end - timedelta(days=days)
    if start > end:
        log.info("Delivery already current to %s", latest)
        return 0

    written = 0
    cursor = start
    while cursor <= end:
        if cursor.weekday() >= 5:          # no bhavcopy at the weekend
            cursor += timedelta(days=1)
            continue

        rows = [r for r in nse.delivery(cursor) if r.symbol in universe]
        if rows:
            with conn.cursor() as cur:
                cur.executemany("""
                    insert into delivery_daily
                        (symbol, trade_date, traded_qty, delivery_qty,
                         delivery_pct, no_of_trades)
                    values (%s, %s, %s, %s, %s, %s)
                    on conflict (symbol, trade_date) do update set
                        traded_qty   = excluded.traded_qty,
                        delivery_qty = excluded.delivery_qty,
                        delivery_pct = excluded.delivery_pct,
                        no_of_trades = excluded.no_of_trades
                """, [(r.symbol, r.trade_date, r.traded_qty, r.delivery_qty,
                       r.delivery_pct, r.no_of_trades) for r in rows])
                written += cur.rowcount
            conn.commit()
        cursor += timedelta(days=1)

    log.info("Delivery rows written: %d", written)
    return written


# ---------------------------------------------------------------------
# 5. Surveillance
# ---------------------------------------------------------------------
def sync_surveillance(conn, nse: NSEClient) -> int:
    today = date.today()
    written = 0
    with conn.cursor() as cur:
        for list_type, rows in nse.surveillance().items():
            for r in rows:
                sym = (r.get("symbol") or r.get("Symbol") or "").strip().upper()
                if not sym:
                    continue
                cur.execute(
                    """
                    insert into surveillance (symbol, as_of, list_type, stage)
                    select %s, %s, %s, %s
                    where exists (select 1 from symbols where symbol = %s)
                    on conflict (symbol, as_of, list_type) do update
                        set stage = excluded.stage
                    """,
                    (sym, today, list_type.upper(),
                     str(r.get("longTermStage") or r.get("stage") or ""), sym),
                )
                written += cur.rowcount
    conn.commit()
    log.info("Surveillance rows written: %d", written)
    return written


# ---------------------------------------------------------------------
def cold_start() -> None:
    """Full first run. Safe to re-run; every step is idempotent."""
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    nse, master, client = NSEClient(), InstrumentMaster(), UpstoxClient()
    conn = connect()
    try:
        for name, fn in [
            ("sync_universe", lambda: sync_universe(conn, nse, master)),
            ("sync_corporate_actions", lambda: sync_corporate_actions(conn, nse)),
            ("backfill_prices", lambda: backfill_prices(conn, client)),
            ("sync_indices", lambda: sync_indices(conn, client, master)),
            ("verify_adjustments", lambda: apply_adjustments(conn)),
            ("sync_surveillance", lambda: sync_surveillance(conn, nse)),
            ("sync_delivery", lambda: sync_delivery(conn, nse)),
        ]:
            log.info("=== %s ===", name)
            try:
                _run_log(conn, name, "success", fn())
            except Exception as exc:
                conn.rollback()
                _run_log(conn, name, "failed", 0, str(exc))
                log.exception("%s failed", name)
                raise
    finally:
        conn.close()


if __name__ == "__main__":
    cold_start()

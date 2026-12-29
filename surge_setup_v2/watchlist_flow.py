"""
Live wiring for setup v2: the daily scan (state advance, new candidates, pivots), the 15-minute trigger poll on ARMED rows, and the three self-creating tables.
Display only: nothing here places an order. Never raises into the scheduler beyond its own slot; never touches the Surge report or any other desk's tables.
"""
from __future__ import annotations

import json
import os
import logging
from datetime import date, datetime, time as dtime, timedelta, timezone

import numpy as np

from . import SETUPS
from .definitions import SPEC, fin, stage, weekly_up
from .orchestrator import scan_symbol, SWITCH_KEY
from .pivot_detector import Pivots
from .state_machine import ARMED, FIRED, CLOSED, step_armed, step_fired
from . import card_row as CR

log = logging.getLogger("surge.setup_v2")
UNIVERSE_N, LIQ_CR = 250, 10.0
IST = timezone(timedelta(hours=5, minutes=30))

DDL = [
    """create table if not exists surge_setup_v2_signals (
         as_of date not null, symbol text not null, setup text not null, stage text not null, reasons text[], entry real, stop real, t1 real, t2 real, rr real,
         size_r real, soft_score real, waiting text, mode text, detail jsonb, created_at timestamptz not null default now(), primary key (as_of, symbol, setup))""",
    """create table if not exists surge_setup_v2_state (
         symbol text not null, setup text not null, setup_date date not null, state text not null, as_of date not null, mode text,
         entry real not null, stop0 real not null, stop_now real, t1 real, t2 real, inval real, rr real, size_r real, soft_score real, horizon int, valid int,
         sessions_waited int default 0, fired_at timestamptz, fired_price real, fire_source text, fill_price real, fill_kind text, fill_date date,
         t1_hit boolean default false, t2_hit boolean default false, banked_r real default 0, high_since_t2 real, sessions_held int default 0,
         exit_price real, exit_reason text, exit_date date, realized_r real, reason text, detail jsonb, updated_at timestamptz not null default now(),
         primary key (symbol, setup, setup_date))""",
    """create table if not exists surge_pivots_v2 (
         symbol text not null, bar_date date not null, kind text not null, level real not null, confirmed_date date not null, primary key (symbol, bar_date, kind))""",
    """create table if not exists surge_setup_v2_heartbeat (key text primary key, at timestamptz not null, body jsonb)""",
    "alter table surge_setup_v2_signals enable row level security",
    "alter table surge_setup_v2_state enable row level security",
    "alter table surge_pivots_v2 enable row level security",
    "alter table surge_setup_v2_heartbeat enable row level security",
    # R-163 (SURGE_UNIFIED): ladder exits, net R, the 15-minute confirmation flag; nullable, unused while the switch is off
    "alter table surge_setup_v2_state add column if not exists rung real",
    "alter table surge_setup_v2_state add column if not exists max_r real",
    "alter table surge_setup_v2_state add column if not exists net_r real",
    "alter table surge_setup_v2_state add column if not exists ltf_pending boolean",
]
LTF_SETUPS = ("BOS_RETEST", "ORDER_BLOCK", "FVG_FILL", "LIQUIDITY_SWEEP", "BO_FVG")           # R-163 (audit R4): the smart-money setups confirm on a 15-minute close above the buy-stop


_ENSURED = False


def ensure(conn) -> None:
    """Self-create the schema ONCE per process. R-165 fix: 'alter table' takes an ACCESS EXCLUSIVE lock even when there is nothing to change; run on every call it
    deadlocked the 23 Dec 18:47 UTC scan against a concurrent page read (psycopg DeadlockDetected on 'delete from surge_setup_v2_signals')."""
    global _ENSURED
    if _ENSURED:
        return
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()
    _ENSURED = True


def state_has_unified_cols(conn) -> bool:
    """Read path (no DDL, no lock): are the R-163 columns on surge_setup_v2_state?"""
    with conn.cursor() as cur:
        cur.execute("select count(*) from information_schema.columns where table_schema = current_schema() and table_name = 'surge_setup_v2_state' "
                    "and column_name in ('rung', 'max_r', 'net_r', 'ltf_pending')")
        return cur.fetchone()[0] == 4


def _d(x) -> date:
    return x if isinstance(x, date) else np.datetime64(x, "D").astype(object)


# ------------------------------------------------------------------ per-symbol context
def _bb_volume_rule() -> bool:
    from .unified import fix_on
    return fix_on("SW_BASE_BREAKOUT")


def _bb_vol() -> float:
    from .swing_family import VOL_CONFIRM
    return VOL_CONFIRM


def bb_pace_fill(ltp, entry: float, day_volume, avg50, now: datetime) -> tuple:
    """R-192 (owner, 26 Dec 2026: build a live volume check at the moment of the breakout): the base breakout fills at the 15-minute check when the price is at or
    above the buy-stop and within the 3 % chase limit, and today's volume so far is at least VOL_CONFIRM x the 50-day average scaled by the time-of-day curve
    (surge_l12.day_fraction, the Swing Desk's U-curve; not read before surge_l12.MIN_FRAC of a day has traded). Returns (fill price, "volume_pace") or (None, reason)."""
    import surge_l12 as L12
    from .definitions import CHASE_MAX
    if ltp is None or not fin(ltp) or ltp < entry:
        return None, "below_buy_stop"
    if ltp > entry * CHASE_MAX:
        return None, "above_chase_limit"
    if day_volume is None or not fin(day_volume) or avg50 is None or not fin(avg50) or float(avg50) <= 0:
        return None, "volume_unavailable"
    frac = L12.day_fraction(now.astimezone(IST))
    if frac < L12.MIN_FRAC:
        return None, "too_early_for_volume_read"
    pace = float(day_volume) / (float(avg50) * frac)
    if pace < _bb_vol():
        return None, f"volume_pace_{pace:.2f}x_below_{_bb_vol():g}x"
    return float(ltp), "volume_pace"


def _advance_unified(row: dict, b, ks: list, out: dict) -> dict:
    """R-163: one open row through the new daily bars. ARMED: a gap open more than 3 % above the buy-stop expires the row (not an entry, audit X1); the smart-money
    setups fill only on a daily CLOSE at or above the buy-stop when the intraday monitor missed it (the daily form of the 15-minute confirmation); the others fill on
    the high (the validated buy-stop). FIRED: exits.step (the Swing ladder, no partials, laggard-only time stop, net R); the fill bar closing below the stop exits."""
    from . import exits as X
    from .definitions import CHASE_MAX
    ch_all: dict = {}
    for k in ks:
        r = {**row, **ch_all}
        if r["state"] == ARMED:
            e = float(r["entry"]); o, h, l, c = float(b.o[k]), float(b.h[k]), float(b.l[k]), float(b.c[k])
            fill = None
            if o >= e:
                if o > e * CHASE_MAX:
                    ch_all.update({"state": "EXPIRED", "reason": f"gapped {100 * (o / e - 1):.1f} % above the buy-stop: not an entry (chase limit 3 %)"})
                    break
                fill = (o, "gap_open")
            elif h >= e and (r["setup"] not in LTF_SETUPS or c >= e):
                fill = (e, "buy_stop" if r["setup"] not in LTF_SETUPS else "daily_close_confirmation")
            if r["setup"] == "SW_BASE_BREAKOUT" and _bb_volume_rule():                     # R-190: only a daily close at or above the buy-stop on >= 1.4x volume fills, at the close
                fill = None
                va = float(b.vavg50[k]) if fin(b.vavg50[k]) else None
                if h >= e and c >= e and va and float(b.v[k]) >= _bb_vol() * va:
                    if c > e * CHASE_MAX:
                        ch_all.update({"state": "EXPIRED", "reason": f"closed {100 * (c / e - 1):.1f} % above the buy-stop on breakout volume: not an entry (chase limit 3 %)"})
                        break
                    fill = (c, "daily_close_volume")
            if fill is not None:
                ch_all.update({"state": FIRED, "fill_price": round(fill[0], 4), "fill_kind": fill[1], "fill_date": b.date[k].astype(object), "fire_source": "eod",
                               "stop_now": r["stop0"], "rung": 0.0, "max_r": 0.0})
                out["fired_eod"] += 1
                fd = X.fill_day({**r, **ch_all}, b, k)
                if fd is not None:
                    ch_all.update({**fd, "exit_date": b.date[k].astype(object)}); out["closed"] += 1
                    break
                continue
            if c < float(r["inval"]):
                ch_all.update({"state": "INVALIDATED", "reason": "close below the invalidation level"}); break
            waited = int(r.get("sessions_waited") or 0) + 1
            if waited >= int(r["valid"]):
                ch_all.update({"state": "EXPIRED", "sessions_waited": waited, "reason": f"no fill in {waited} sessions"}); break
            ch_all["sessions_waited"] = waited
        elif r["state"] == FIRED:
            ch = X.step({**r, "stop_now": r.get("stop_now") or r["stop0"]}, b, k)
            ch_all.update(ch)
            if ch.get("state") == CLOSED:
                ch_all["exit_date"] = b.date[k].astype(object); out["closed"] += 1
                break
        else:
            break
    return ch_all


def regime_ok(ctx) -> bool | None:
    """R-134 Gate 1 on the last day: India VIX percentile < 70, index above a rising 200-day average, breadth > 50 % above their 200-day average."""
    import pandas as pd
    P, d = ctx.panels, ctx.data
    c = P.close
    if d is None or d.index_close is None:
        return None
    ix = d.index_close.reindex(c.index).ffill()
    ma200 = c.rolling(200, min_periods=200).mean(); has = ma200.notna()
    breadth = 100.0 * ((c > ma200) & has).sum(axis=1) / has.sum(axis=1).replace(0, np.nan)
    i200 = ix.rolling(200, min_periods=200).mean()
    ok = (ix.iloc[-1] > i200.iloc[-1]) and (i200.iloc[-1] > i200.iloc[-21]) and (breadth.iloc[-1] > 50)
    if d.vix is not None:
        vix = d.vix.reindex(c.index).ffill()
        vp = vix.rolling(252, min_periods=200).rank(pct=True) * 100.0
        ok = ok and bool(vp.iloc[-1] < 70)
    return bool(ok)


def universe(ctx, i: int) -> list[str]:
    """Top 250 symbols by 20-day traded value on day i (Rs crore), at or above Rs 10 crore, with a bar on day i."""
    P = ctx.panels
    day = np.datetime64(P.cal[i].date(), "D")
    rows = []
    for s in P.close.columns:
        if s in ctx.quarantined:
            continue
        b, j = ctx.bars(s), ctx.bi(s, i)
        if b is None or j is None or b.date[j] != day or not fin(b.turnover20_cr[j]):
            continue
        rows.append((float(b.turnover20_cr[j]), s))
    rows.sort(reverse=True)
    if universe_unified():                                                              # R-177: one universe = every stock at or above the floor (no top-N cap)
        return [s for tv, s in rows if tv >= universe_floor_cr()]
    return [s for tv, s in rows[:UNIVERSE_N] if tv >= LIQ_CR]


def universe_unified(env=None) -> bool:
    """R-177 (owner, 24 Dec 18:21-18:36 IST: "every stock should go through the scanning, signal trigger process as defined on surge desk engine, should have no
    separation"): SURGE_UNIVERSE=unified -> one universe for all 8 setups (every stock at or above SURGE_UNIVERSE_FLOOR_CR of 20-day traded value), and the Swing
    base breakout is found from price on every one of them (the Swing report is only an input: horizon, layer scores). off = R-163 (top 250 by traded value for the
    setups, the Swing report's candidates for the base breakout)."""
    return ((os.environ if env is None else env).get("SURGE_UNIVERSE", "off") or "off").strip().lower() == "unified"


def universe_floor_cr(env=None) -> float:
    try:
        return float((os.environ if env is None else env).get("SURGE_UNIVERSE_FLOOR_CR", "50") or 50)
    except ValueError:
        return 50.0


def fundamentals_info(ctx, s: str, d: date, sector_median_roce: dict, up: dict | None = None, sector: str | None = None) -> tuple[bool | None, dict]:
    """(quality for the Wyckoff gate / promoter, red flags). Sources, first non-missing wins: swing.fundamentals_quarterly / swing.shareholding, then the Upstox
    Analytics bodies (`up` = fundamentals_parse.summarise of this symbol). Quality = ROE > 12 and D/E < 1.5 and operating cash flow positive in the last two
    periods and, when the pledge is known, no pledge. A missing input leaves quality None (the Wyckoff gate then rejects with fundamentals_no_data)."""
    up = up or {}
    flags = {}
    F = ctx.fund.get(s); S = ctx.share.get(s)
    rows = F.last_n(d, 3) if F else []
    sh = S.last_n(d, 3) if S else []
    last = rows[-1] if rows else {}
    roe = last.get("roce_pct") if last.get("roce_pct") is not None else up.get("roe")
    de = last.get("debt_equity") if last.get("debt_equity") is not None else up.get("de")
    fin_co = False
    if sector is not None:                                                              # R-163 (SURGE_UNIFIED, audit F2/F3): one ratio, and no D/E test for lenders
        roe = up.get("roe") if up.get("roe") is not None else last.get("roce_pct")      # Upstox ROE first; the quarterly ROCE only when ROE is missing
        fin_co = any(w in str(sector).lower() for w in ("financ", "bank", "nbfc", "insur"))
        if fin_co:
            de = 0.0                                                                     # leverage is the business of a lender: the D/E gate does not apply
    cfo_db = [r.get("operating_cashflow") for r in rows[-2:]]
    cfo = (all(x > 0 for x in cfo_db) if len(cfo_db) == 2 and all(x is not None for x in cfo_db) else up.get("cfo_pos2"))
    pledge = sh[-1].get("promoter_pledge_pct") if sh else None
    fq = None
    if roe is not None and de is not None and cfo is not None:
        fq = bool(roe > 12 and de < 1.5 and cfo and (pledge is None or pledge <= 0.0))
    eps = [r.get("eps") for r in rows]
    dec = (eps[2] < eps[1] < eps[0]) if (len(eps) == 3 and all(x is not None for x in eps)) else up.get("earnings_decline_2q")
    if dec is not None and de is not None:
        flags["earnings_decline_and_leverage"] = bool(dec and de > 1.5)
    med = up.get("roe_sector") if up.get("roe_sector") is not None else sector_median_roce.get(ctx.panels.sector_of.get(s))
    if roe is not None and de is not None and med is not None:
        flags["weak_roce_leverage"] = bool(roe < 10 and de > 1.5 and med > 12)
    if pledge is not None:
        flags["pledge_over_10"] = bool(pledge > 10)
    if len(sh) >= 3 and sh[-1].get("promoter_pct") is not None and sh[-3].get("promoter_pct") is not None:
        flags["promoter_cut_over_2"] = bool(sh[-3]["promoter_pct"] - sh[-1]["promoter_pct"] > 2.0)
        if flags["promoter_cut_over_2"] and promoter_cut_v2():
            flags["promoter_cut_over_2"] = not promoter_cut_excused(sh[-3], sh[-1], up.get("filing_shares") or {})
    elif up.get("promoter_cut_over_2") is not None:
        flags["promoter_cut_over_2"] = up["promoter_cut_over_2"]
    flags["corporate_action_30d"] = up.get("corporate_action_30d")
    flags["asm_gsm"] = None                                                             # no data source: never confirmed
    if health_on() and sector is not None:
        flags.update(health_flags(F.last_n(d, 4) if F else [], up, de, fin_co))
    return fq, flags


def promoter_cut_v2(env=None) -> bool:
    """R-181 (owner, 24 Dec 23:11 IST, approved: the promoter-cut rule should ignore dilution and government stake sales): SURGE_PROMOTER_CUT=v2. off = R-163."""
    return ((os.environ if env is None else env).get("SURGE_PROMOTER_CUT", "off") or "off").strip().lower() == "v2"


def promoter_cut_excused(then: dict, now: dict, shares: dict) -> bool:
    """A promoter-holding drop of more than 2 points that is not selling to worry about:
      - minimum public shareholding: the promoters held more than 75 % before the drop (SEBI requires them to come down to 75 %), e.g. LICI 96.5 -> 90.0;
      - dilution: the promoters' own share count did not fall (new shares were issued: QIP, ESOP, merger), total shares from the NSE filings (profit / EPS).
    Government stake sales below 75 % (COCHINSHIP, HINDCOPPER, NHPC) need the promoter names of the SHP filings: not excused yet."""
    p0, p1 = then.get("promoter_pct"), now.get("promoter_pct")
    if p0 is None or p1 is None:
        return False
    if p0 > 75.0:
        return True
    def at(d):
        ks = [k for k in shares if k <= d]
        return shares[max(ks)] if ks else None
    s0, s1 = at(then.get("period_end")), at(now.get("period_end"))
    if s0 is None or s1 is None or then.get("period_end") is None or now.get("period_end") is None:
        return False
    if not (1.0 < s1 / s0 <= 1.3):                                                      # no new shares, or an implausible jump in the profit / EPS share count
        return False                                                                    # (24 Dec: CPPLUS 11.8 -> 20.9 crore with no split): the old rule stands
    return bool(p1 * s1 >= 0.99 * p0 * s0)


def health_on(env=None) -> bool:
    """R-174 (owner, 24 Dec 18:28-18:36 IST: "We must not trade the stock which is financially, fundamentally unhealthy and has the potential of regulatory
    restriction, liquidation, bankruptcy"; "Distress-only"): SURGE_HEALTH on = the financial-health hard block. off = R-163 exactly."""
    return ((os.environ if env is None else env).get("SURGE_HEALTH", "off") or "off").strip().lower() in ("on", "v2")


def health_flags(rows4: list[dict], up: dict, de, fin_co: bool) -> dict:
    """Distress-only hard block (Tier 0: any True rejects). A loss alone does not block a non-lender (funded growth and turnarounds stay tradable):
      negative_net_worth            assets - liabilities < 0
      distress_loss_with_debt       last-four-quarter loss AND debt / equity > 1.0
      distress_loss_and_cash_burn   last-four-quarter loss AND operating cash flow negative in both of the last two years
      lender_loss                   a bank / NBFC / insurer with a last-four-quarter loss
      lender_net_npa_over_3         a lender with net NPA above 3 %
      health_no_data                no profit, no net worth and no leverage figure at all: health cannot be verified, so no trade
    Profit: the sum of the last four quarterly PAT in swing.fundamentals_quarterly, else the Upstox income statement."""
    pats = [r.get("pat") for r in rows4]
    ttm = sum(pats) if len(pats) == 4 and all(x is not None for x in pats) else up.get("ttm_profit")
    loss = None if ttm is None else bool(ttm < 0)
    nw, burn, npa = up.get("net_worth"), up.get("cfo_neg2"), up.get("net_npa")
    cf = [r.get("operating_cashflow") for r in rows4[-2:]]
    if burn is None and len(cf) == 2 and all(x is not None for x in cf):
        burn = bool(cf[0] < 0 and cf[1] < 0)
    out = {"negative_net_worth": None if nw is None else bool(nw < 0)}
    if fin_co:
        out["lender_loss"] = loss
        out["lender_net_npa_over_3"] = None if npa is None else bool(npa > 3.0)
    else:
        out["distress_loss_with_debt"] = None if loss is None or de is None else bool(loss and de > 1.0)
        out["distress_loss_and_cash_burn"] = None if loss is None or burn is None else bool(loss and burn)
    if health_v2():                                                                     # R-179: before "cannot be verified", read the filings and the key ratios
        if ttm is None and up.get("filing_ttm_pat") is not None:                        # NSE XBRL quarterly filings (swing.results_fin): the sum of the latest PAT
            ttm = up["filing_ttm_pat"]
        if ttm is None:                                                                 # Upstox key ratios: ROE, else P/E, gives the sign of the trailing profit
            for k in ("roe", "pe"):
                if up.get(k) is not None and up[k] != 0:
                    ttm = float(up[k]); break
        loss = None if ttm is None else bool(ttm < 0)
        if nw is None:
            nw = up.get("filing_equity")
        if nw is None and up.get("pb") is not None and up["pb"] != 0:                   # price / book below zero = book value below zero
            nw = float(up["pb"])
        if not fin_co and de is None:
            de = up.get("filing_de")
        out = {"negative_net_worth": None if nw is None else bool(nw < 0)}
        if fin_co:
            out["lender_loss"] = loss
            out["lender_net_npa_over_3"] = None if npa is None else bool(npa > 3.0)
        else:
            out["distress_loss_with_debt"] = None if loss is None or de is None else bool(loss and de > 1.0)
            out["distress_loss_and_cash_burn"] = None if loss is None or burn is None else bool(loss and burn)
    if two_loss_on():                                                                   # R-181: the last two quarters both losses inside a positive four-quarter total
        q2 = [r.get("pat") for r in rows4[-2:]] if len(rows4) >= 2 else up.get("filing_last2_pat")
        out["recent_two_loss_quarters"] = (None if ttm is None or not q2 or len(q2) < 2 or any(x is None for x in q2)
                                           else bool(ttm > 0 and q2[0] < 0 and q2[1] < 0))
    out["health_no_data"] = bool(ttm is None and nw is None and (de is None or fin_co))
    return out


def two_loss_on(env=None) -> bool:
    """R-181 (owner, 24 Dec 23:11 IST, approved: "Block a company whose last two quarters were both losses, even when its four-quarter total is positive"):
    SURGE_HEALTH_TWO_LOSS=on adds that Tier-0 health flag. A four-quarter loss-maker stays under the distress rules (a loss alone never blocks). off = as before."""
    return ((os.environ if env is None else env).get("SURGE_HEALTH_TWO_LOSS", "off") or "off").strip().lower() == "on"


def series_daily_on(env=None) -> bool:
    """R-181: SURGE_SERIES_DAILY=on -> the trade-for-trade check reads today's series from the NSE bhavcopy (stored by the 18:45 IST job in surge_symbol_series)
    instead of the monthly symbols list (24 Dec: MTARTECH traded in EQ again since October but the symbols list still said BE). off = as before."""
    return ((os.environ if env is None else env).get("SURGE_SERIES_DAILY", "off") or "off").strip().lower() == "on"


def sync_series(conn, get_csv, today: date, back: int = 5) -> dict:
    """Store each symbol's series from the latest NSE full bhavcopy (today, else up to `back` weekdays earlier). A symbol listed in EQ counts as EQ; otherwise the
    first other series seen (BE, BZ, ...)."""
    with conn.cursor() as cur:
        cur.execute("create table if not exists surge_symbol_series (symbol text primary key, series text not null, trade_date date not null, updated_at timestamptz not null default now())")
        cur.execute("alter table surge_symbol_series enable row level security")
    conn.commit()
    x, k = today, 0
    while k <= back:
        if x.weekday() < 5:
            try:
                rows = get_csv(f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{x.strftime('%d%m%Y')}.csv")
            except Exception:                                                           # noqa: BLE001
                rows = []
            if rows:
                ser: dict = {}
                for raw in rows:
                    r = {str(a).strip(): (v.strip() if isinstance(v, str) else v) for a, v in raw.items() if a}
                    sym, se = (r.get("SYMBOL") or "").upper(), (r.get("SERIES") or "").upper()
                    if sym and se and (se == "EQ" or sym not in ser):
                        ser[sym] = se
                if len(ser) < 500:                                                      # a truncated file must not mark the market trade-for-trade
                    raise ValueError(f"bhavcopy {x} has only {len(ser)} symbols")
                with conn.cursor() as cur:
                    for sym, se in ser.items():
                        cur.execute("insert into surge_symbol_series (symbol, series, trade_date) values (%s,%s,%s) on conflict (symbol) do update set series = excluded.series, "
                                    "trade_date = excluded.trade_date, updated_at = now()", (sym, se, x))
                conn.commit()
                out = {"date": str(x), "symbols": len(ser), "not_eq": sum(1 for v in ser.values() if v != "EQ")}
                log.info("SURGE|SETUPV2|SERIES %s", json.dumps(out))
                return out
            k += 1
        x -= timedelta(days=1)
    log.warning("SURGE|SETUPV2|SERIES no bhavcopy in the last %d weekdays: the monthly symbols list stays the source", back)
    return {"date": None}


def t2t_symbols(conn, symbols: list[str], d: date) -> set[str]:
    """R-174 / R-181: symbols in a trade-for-trade series (BE, BZ ...) or inactive. With SURGE_SERIES_DAILY=on the series is today's bhavcopy series where it is known
    (within 7 days), else the monthly symbols list; is_active always comes from the symbols list."""
    with conn.cursor() as cur:
        if series_daily_on():
            cur.execute("create table if not exists surge_symbol_series (symbol text primary key, series text not null, trade_date date not null, updated_at timestamptz not null default now())")
            cur.execute("""select s.symbol from symbols s left join surge_symbol_series x on x.symbol = s.symbol and x.trade_date > %s
                           where s.symbol = any(%s) and (coalesce(x.series, s.series, 'EQ') <> 'EQ' or s.is_active is false)""", (d - timedelta(days=7), symbols))
        else:
            cur.execute("select symbol from symbols where symbol = any(%s) and (coalesce(series, 'EQ') <> 'EQ' or is_active is false)", (symbols,))
        return {r[0] for r in cur.fetchall()}


def mcap_floor_cr(env=None) -> float:
    """R-181 (owner, 24 Dec 22:53 IST: a minimum market cap is "critical"): SURGE_MCAP_FLOOR_CR > 0 removes universe stocks whose market cap is known and below the
    floor. 0 / unset = off. A stock whose market cap cannot be computed stays in (it is a Nifty 500 member) and is counted in the summary."""
    try:
        return float((os.environ if env is None else env).get("SURGE_MCAP_FLOOR_CR", "0") or 0)
    except ValueError:
        return 0.0


def market_caps(conn, symbols: list[str], d: date) -> dict:
    """R-181: symbol -> market cap in Rs crore. Shares = profit / basic EPS of each of the latest four quarterly NSE filings (|EPS| >= 0.1, consolidated preferred, filed
    on or before d), median over those quarters; market cap = shares x the raw close on the quarter's last session x the adjusted return since then (adjusted closes,
    so a split or bonus after the filing does not distort it)."""
    if not symbols:
        return {}
    with conn.cursor() as cur:
        cur.execute("""with f as (select distinct on (symbol, period_to) symbol, period_to, coalesce(pat_owners, pat)::float8 / eps_basic::float8 as sh
                                  from results_fin where symbol = any(%s) and period_to > %s and period_to <= %s and (filing_date is null or filing_date <= %s)
                                    and eps_basic is not null and abs(eps_basic) >= 0.1 and coalesce(pat_owners, pat) is not null
                                  order by symbol, period_to, consolidated desc),
                            r as (select f.*, row_number() over (partition by symbol order by period_to desc) rn from f where sh > 0),
                            p as (select r.symbol, r.sh, (select o.close::float8 * (l.adj_close::float8 / nullif(o.adj_close::float8, 0)) from ohlcv_daily o
                                                          where o.symbol = r.symbol and o.trade_date <= r.period_to order by o.trade_date desc limit 1) as px
                                  from r join lateral (select adj_close from ohlcv_daily where symbol = r.symbol and trade_date <= %s order by trade_date desc limit 1) l on true
                                  where r.rn <= 4)
                       select symbol, percentile_cont(0.5) within group (order by sh * px) / 1e7 from p where px is not null group by symbol""",
                    (symbols, d - timedelta(days=400), d, d, d))
        return {s: float(v) for s, v in cur.fetchall() if v is not None}


def health_v2(env=None) -> bool:
    """R-179 (owner, 24 Dec 22:02 IST: "make sure such good companies are not excluded because of the rule ... implement a better rule which only excludes the ones
    which must be excluded not the healthy ones"): SURGE_HEALTH=v2 = R-174 plus two more sources before a stock counts as "cannot be verified": the NSE XBRL quarterly
    filings already stored (swing.results_fin: profit, equity, borrowings) and the Upstox key ratios (ROE / P/E for the sign of the profit, P/B for the sign of net worth).
    Only a stock with no figure from any source stays blocked as no data; the distress rules themselves are unchanged."""
    return ((os.environ if env is None else env).get("SURGE_HEALTH", "off") or "off").strip().lower() == "v2"


def filings_health(conn, symbols: list[str], d: date) -> dict:
    """R-179: symbol -> {filing_ttm_pat, filing_quarters, filing_equity, filing_de} from swing.results_fin, filings published on or before d for quarters ending in the
    last 15 months. Per quarter the consolidated filing is preferred. Profit = the sum of the PAT of the latest four such quarters (at least two needed); equity and
    borrowings / equity from the latest filing that carries equity (18 months). Values are in rupees: only signs and ratios are used. R-181: share counts per quarter
    (profit / EPS, |EPS| >= 1) on today's share basis (divided by adjusted / raw close at the quarter end), for the promoter-cut dilution test."""
    if not symbols:
        return {}
    with conn.cursor() as cur:
        cur.execute("""select f.symbol, f.period_to, f.consolidated, f.pat, f.equity, f.borrowings, coalesce(f.pat_owners, f.pat), f.eps_basic,
                              (select o.adj_close::float8 / nullif(o.close::float8, 0) from ohlcv_daily o where o.symbol = f.symbol and o.trade_date <= f.period_to
                               order by o.trade_date desc limit 1)
                       from results_fin f
                       where f.symbol = any(%s) and f.period_to > %s and f.period_to <= %s and (f.filing_date is null or f.filing_date <= %s)
                       order by f.symbol, f.period_to desc, f.consolidated desc""", (symbols, d - timedelta(days=548), d, d))
        rows = cur.fetchall()
    by: dict = {}
    for sym, pt, cons, pat, eq, bor, po, eps, k in rows:
        q = by.setdefault(sym, {"pats": {}, "eq": None, "de": None, "sh": {}})
        if po is not None and eps is not None and abs(float(eps)) >= 1 and pt not in q["sh"] and float(po) / float(eps) > 0 and k:
            q["sh"][pt] = float(po) / float(eps) / float(k)                            # on today's share basis: a later split / bonus scales the old count up
        if pat is not None and pt not in q["pats"] and pt > d - timedelta(days=457):
            q["pats"][pt] = float(pat)
        if q["eq"] is None and eq is not None:
            q["eq"] = float(eq)
            q["de"] = float(bor) / float(eq) if bor is not None and float(eq) > 0 else None
    out = {}
    for sym, q in by.items():
        last4 = [v for _, v in sorted(q["pats"].items(), reverse=True)[:4]]
        out[sym] = {"filing_ttm_pat": sum(last4) if len(last4) >= 2 else None, "filing_quarters": len(last4), "filing_equity": q["eq"], "filing_de": q["de"],
                    "filing_last2_pat": list(reversed(last4[:2])) if len(last4) >= 2 else None, "filing_shares": q["sh"]}
    return out


def event_blocks(conn, symbols: list[str], d: date) -> dict:
    """symbol -> reason when results fall within 5 sessions or a board meeting within 3 sessions after d (weekdays)."""
    def sessions_ahead(n):
        x, k = d, 0
        while k < n:
            x += timedelta(days=1)
            if x.weekday() < 5:
                k += 1
        return x
    r5, b3 = sessions_ahead(5), sessions_ahead(3)
    out = {}
    with conn.cursor() as cur:
        cur.execute("select symbol, event_type, event_date from events_calendar where symbol = any(%s) and event_date > %s and event_date <= %s", (symbols, d, r5))
        for s, et, ed in cur.fetchall():
            if et == "results":
                out[s] = "event_earnings_within_5_sessions"
            elif et == "board_meeting" and ed <= b3:
                out.setdefault(s, "event_board_meeting_within_3_sessions")
    return out


# ------------------------------------------------------------------ daily scan
def watch_convert(cand: dict, mode: str) -> dict:
    """R-191 (owner, 26 Dec 2026: "Take the breakout pull back off and show them watch only"): a setup in watch_only mode is detected and shown as a 0R
    watch-only card, never stored ARMED, so it can never fire. An ARMED candidate becomes FORMING with its would-be levels in the waiting text."""
    if mode == "watch_only":
        cand["watch_setup"] = True
        if cand.get("stage") == "ARMED":
            e_, s_ = cand.get("entry"), cand.get("stop")
            cand.update({"stage": "FORMING", "entry_probable": e_,
                         "waiting": "watch only (off the trade desk): the setup armed today" + (f", buy-stop {e_:.2f}, stop {s_:.2f}" if fin(e_) and fin(s_) else "") + "; not traded"})
    return cand


def organic_for_row(b, P, row: dict) -> dict | None:
    """R-203: T1 / T2 of an open row from its own setup, read again at its setup bar (only bars known then), measured from the stored buy-stop. None when the setup
    cannot be read back; the row then keeps what it has."""
    from . import unified as U
    from .definitions import SPEC
    from .orchestrator import MODULES
    t = next((k for k in range(b.n) if b.date[k] == np.datetime64(_d(row["setup_date"]), "D")), None)
    if t is None:
        return None
    if row["setup"] == "SW_BASE_BREAKOUT":
        from . import swing_family as SF
        c = SF.candidate(b, t, P, "near", {})
    elif row["setup"] in MODULES:
        c = MODULES[row["setup"]].evaluate(b, t, P, None)
    else:
        return None
    if not c or not c.get("leg"):
        return None
    e = float(row["entry"])
    own = [(c["t1_struct"], c.get("t1_name") or "setup structural target")] if c.get("t1_struct") is not None else []
    pool, proj = U.target_pools(b, P, t, e, own, leg=c["leg"])
    lv = U.levels(e, float(row["stop0"]), int(row.get("horizon") or SPEC[row["setup"]]["h"]), None, pool, c["leg"], proj, U.zone_gap(b, t))
    return None if lv.get("t1") is None else {**{k: lv.get(k) for k in ("t1", "t1_rule", "t2", "t2_rule")}, "levels": sorted(set([(p, l) for p, l in pool] + list(proj or [])))}


def roll_targets(row: dict, b, k: int, P, levels: list) -> dict | None:
    """R-203: when the current target has been reached, the next structural level above the trade's highest price becomes the target. Levels: the setup's own
    (`levels`) plus the chart as it stands at bar k. Forward only; the stop and the exit are not touched."""
    from . import unified as U
    hit = row.get("t2") if row.get("t2_hit") else (row.get("t1") if row.get("t1_hit") and not row.get("t2") else None)
    if hit is None or not fin(b.atr14[k]):
        return None
    fk = next((q for q in range(k + 1) if row.get("fill_date") is not None and b.date[q] >= np.datetime64(_d(row["fill_date"]), "D")), k)
    top = max(float(hit), float(np.max(b.h[fk:k + 1])))
    pool = U.structural_levels(b, P, k, top) + list(levels or []) + U.chart_levels(b, P, k)
    nxt = min(((float(p), l) for p, l in pool if p > top + U.MIN_GAP_ATR * float(b.atr14[k])), default=None)
    return None if nxt is None else {"t1": round(float(hit), 2), "t2": round(nxt[0], 2), "t2_rule": nxt[1], "t1_hit": True, "t2_hit": False}


def refresh_targets(conn, ctx, today_bar) -> dict:
    """R-203: after the daily advance, every ARMED / FIRED row with a blank target gets its structural one and a reached target rolls to the next. Display only."""
    from .pivot_detector import Pivots
    out = {"filled": [], "rolled": [], "blank": []}
    with conn.cursor() as cur:
        cur.execute("select symbol, setup, setup_date, state, entry, stop0, horizon, t1, t2, t1_hit, t2_hit, fill_date, detail->'surge_row' as detail_row from surge_setup_v2_state where state in ('ARMED','FIRED')")
        cols = [c.name for c in cur.description]; rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for row in rows:
        try:
            b = ctx.bars(row["symbol"])
            if b is None:
                continue
            P = Pivots(b); og = organic_for_row(b, P, row)
            up, what = {}, None
            if og and row["t1"] is None:
                up, what = {k: og[k] for k in ("t1", "t2", "t1_rule", "t2_rule")}, "filled"
            elif og and row["t2"] is None and not row["t1_hit"]:
                n = next(((p, l) for p, l in og["levels"] if p > float(row["t1"]) * 1.001 and (og["t2"] is None or p >= og["t2"])), None)
                if n:
                    up, what = {"t2": n[0], "t2_rule": n[1]}, "filled"
            elif row["state"] == FIRED:
                ks = [k for k in range(b.n) if b.date[k] <= today_bar]
                up = roll_targets(row, b, ks[-1], P, (og or {}).get("levels")) or {}
                what = "rolled" if up else None
            if not up:
                if row["t1"] is None:
                    out["blank"].append(row["symbol"])
                continue
            e, R = float(row["entry"]), float(row["entry"]) - float(row["stop0"])
            sr = {}
            for n in ("1", "2"):
                if up.get("t" + n) is not None:
                    v = float(up["t" + n]); sr.update({f"t{n}_price": round(v, 2), f"t{n}_pct": round(100 * (v / e - 1), 3), f"rr_to_t{n}": round((v - e) / R, 3) if R > 0 else None})
                if up.get(f"t{n}_rule"):
                    sr[f"t{n}_basis"] = up[f"t{n}_rule"]
            srow = row.get("detail_row") or {}
            if isinstance(srow.get("surge_unified"), dict) and srow["surge_unified"].get("open_air"):
                sr["surge_unified"] = {**srow["surge_unified"], "t1_projection": True}   # the card prints the level instead of "open air: trail"
            dt = {k: v for k, v in up.items() if k.endswith("_rule") and v}
            if what == "rolled":
                dt["target_reached"] = up["t1"]
            sets = {k: v for k, v in up.items() if k in ("t1", "t2", "t1_hit", "t2_hit")}
            with conn.transaction(), conn.cursor() as cur:
                cur.execute("update surge_setup_v2_state set " + ", ".join(f"{k} = %s" for k in sets) + ", detail = coalesce(detail, '{}'::jsonb) || %s::jsonb "
                            "|| case when jsonb_typeof(detail->'surge_row') = 'object' then jsonb_build_object('surge_row', (detail->'surge_row') || %s::jsonb) else '{}'::jsonb end, updated_at = now() "
                            "where symbol = %s and setup = %s and setup_date = %s", (*sets.values(), json.dumps(dt), json.dumps(sr), row["symbol"], row["setup"], row["setup_date"]))
            out[what].append(row["symbol"])
        except Exception:                                                              # noqa: BLE001 - a target never blocks the scan
            log.exception("SURGE|SETUPV2|TARGETS %s", row["symbol"])
    conn.commit()
    log.info("SURGE|SETUPV2|TARGETS %s", json.dumps(out))
    return out


def daily_scan(conn, ctx, setups_mode: dict, today: date | None = None) -> dict:
    """setups_mode: setup -> 'shadow' | 'live_ui' | 'retired' (enabled setups only). R-184: a retired setup finds no new candidates; its open rows are still advanced."""
    ensure(conn)
    detect = [n for n, m in setups_mode.items() if m != "retired"]
    P = ctx.panels
    i = len(P.cal) - 1
    d = P.cal[i].date()
    day = np.datetime64(d, "D")
    today = today or datetime.now(IST).date()
    now_ist = datetime.now(IST)
    stale = bool(today.weekday() < 5 and d < today and (today < now_ist.date() or now_ist.time() >= dtime(15, 30)))
    if stale:                                                                           # the session after bar d is already over: a row armed on d could only have filled in a session nobody saw it for
        log.warning("SURGE|SETUPV2|STALE the latest daily bar is %s on %s after the close: today's bar is not loaded yet; no new ARMED rows from this scan", d, today)
    out = {"as_of": str(d), "stale": stale, "advanced": 0, "fired_eod": 0, "closed": 0, "expired": 0, "invalidated": 0, "new_armed": 0, "forming": 0, "rejected": 0, "universe": 0}
    # 1. advance open rows through the bars after their last update
    with conn.cursor() as cur:
        from . import unified as _U
        extra = ", rung, max_r" if _U.on() else ""
        cur.execute("select symbol, setup, setup_date, state, as_of, entry, stop0, stop_now, t1, t2, inval, horizon, valid, sessions_waited, fill_price, fill_date, t1_hit, t2_hit, banked_r, high_since_t2, sessions_held"
                    + extra + " from surge_setup_v2_state where state in ('ARMED', 'FIRED')")
        cols = [c.name for c in cur.description]
        open_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for row in open_rows:
        b = ctx.bars(row["symbol"])
        if b is None:
            continue
        start = _d(row["fill_date"]) if (row["state"] == FIRED and row["fill_date"] is not None and _d(row["fill_date"]) > _d(row["as_of"])) else _d(row["as_of"])
        ks = [k for k in range(b.n) if b.date[k] > np.datetime64(start, "D") and b.date[k] <= day]
        ch_all = {}
        if _U.on():
            ch_all = {}
            if row["state"] == FIRED and not int(row.get("sessions_held") or 0) and row.get("fill_date") is not None:
                from . import exits as _X                                               # a monitor fill: its own bar was never checked (audit F4)
                fk = [k for k in range(b.n) if b.date[k] == np.datetime64(_d(row["fill_date"]), "D")]
                if fk:
                    fd = _X.fill_day(row, b, fk[0])
                    if fd is not None:
                        ch_all = {**fd, "exit_date": b.date[fk[0]].astype(object)}; out["closed"] += 1
                        ks = []
            if not ch_all:
                ch_all = _advance_unified(row, b, ks, out)
            ks = []
        for k in ks:
            r = {**row, **ch_all}
            if r["state"] == ARMED:
                ch = step_armed(r, b.o[k], b.h[k], b.l[k], b.c[k])
                if ch.get("state") == FIRED:
                    ch.update({"fill_date": b.date[k].astype(object), "fire_source": "eod", "stop_now": r["stop0"]}); out["fired_eod"] += 1
                    ch_all.update(ch)
                    continue                                                            # exits start the bar after the fill
            elif r["state"] == FIRED:
                ch = step_fired({**r, "stop_now": r.get("stop_now") or r["stop0"]}, b.o[k], b.h[k], b.l[k], b.c[k], float(b.atr14[k]) if fin(b.atr14[k]) else None)
                if ch.get("state") == CLOSED:
                    ch["exit_date"] = b.date[k].astype(object); out["closed"] += 1
            else:
                break
            ch_all.update(ch)
            if ch_all.get("state") in ("EXPIRED", "INVALIDATED", CLOSED):
                break
        if ch_all.get("state") == "EXPIRED":
            out["expired"] += 1
        elif ch_all.get("state") == "INVALIDATED":
            out["invalidated"] += 1
        ch_all["as_of"] = d
        sets = ", ".join(f"{k} = %s" for k in ch_all)
        with conn.cursor() as cur:
            cur.execute(f"update surge_setup_v2_state set {sets}, updated_at = now() where symbol = %s and setup = %s and setup_date = %s",
                        [*[(float(v) if isinstance(v, (np.floating,)) else v) for v in ch_all.values()], row["symbol"], row["setup"], row["setup_date"]])
        out["advanced"] += 1
    conn.commit()
    if _U.organic_on():                                                                  # R-203: off = nothing runs
        out["targets"] = refresh_targets(conn, ctx, day)
    # 2. new candidates on the universe
    names = universe(ctx, i)
    if universe_unified() and mcap_floor_cr() > 0:                                       # R-181: minimum market cap (known caps only; unknown stays in)
        try:
            with conn.transaction():
                caps = market_caps(conn, names, d)
            fl = mcap_floor_cr()
            below = sorted(s_ for s_ in names if s_ in caps and caps[s_] < fl)
            out["market_cap"] = {"floor_cr": fl, "known": sum(1 for s_ in names if s_ in caps), "unknown": sorted(s_ for s_ in names if s_ not in caps)[:30], "below_floor": below}
            names = [s_ for s_ in names if s_ not in below]
        except Exception:                                                               # noqa: BLE001
            log.exception("SURGE|SETUPV2|MCAP market caps not readable: no market-cap floor this scan")
    out["universe"] = len(names)
    rg = regime_ok(ctx)
    comp = P.sector_comp
    srank = (comp.iloc[-1] / comp.iloc[-64] - 1.0).rank(pct=True) if len(comp) > 64 else None
    from . import fundamentals_parse as FP, upstox_fundamentals as UF
    try:
        bodies = UF.load(conn)
    except Exception:                                                                   # noqa: BLE001
        conn.rollback(); bodies = {}
        log.exception("SURGE|SETUPV2|FUND load failed: fundamentals gates read no data")
    upf = {s: FP.summarise(bodies[s], d) for s in names if s in bodies}
    med = {}
    for s in names:
        F = ctx.fund.get(s)
        r = F.latest(d) if F else None
        v = r.get("roce_pct") if r and r.get("roce_pct") is not None else (upf.get(s) or {}).get("roe")
        if v is not None:
            med.setdefault(P.sector_of.get(s), []).append(float(v))
    med = {k: float(np.median(v)) for k, v in med.items() if v}
    out["fundamentals"] = {"symbols_with_upstox": len(upf), "with_quality_inputs": sum(1 for u in upf.values() if u.get("roe") is not None and u.get("de") is not None and u.get("cfo_pos2") is not None),
                           "ratio_names": sorted({n for u in upf.values() for n in u.get("ratio_names", [])})[:12]}
    ev = event_blocks(conn, names, d)
    ix = ctx.data.index_close if ctx.data is not None else None
    with conn.cursor() as cur:
        cur.execute("select symbol, setup, max(setup_date) from surge_setup_v2_state group by 1, 2")
        last_arm = {(a, bb): c for a, bb, c in cur.fetchall()}
        cur.execute("select symbol, setup from surge_setup_v2_state where state in ('ARMED', 'FIRED')")
        busy = {(a, bb) for a, bb in cur.fetchall()}
    sig_rows, new_state, piv_rows = [], [], []
    from . import unified as U
    uni = U.on()
    sw_rows, sue = {}, {}
    if uni:                                                                              # R-163: the Swing Desk's candidates (read only) and the earnings-surprise deciles
        from . import swing_family as SF
        try:
            sw_rows = SF.swing_rows(SF.load_report(conn))
        except Exception:                                                               # noqa: BLE001
            conn.rollback(); sw_rows = {}
            log.exception("SURGE|SETUPV2|SWING report not readable: no Swing-family rows this scan")
        try:
            sue = U.sue_deciles(conn, sorted(set(names) | set(sw_rows)), d)
        except Exception:                                                               # noqa: BLE001
            conn.rollback(); sue = {}
            log.exception("SURGE|SETUPV2|SUE deciles not readable: no earnings tilt / avoid this scan")
        out["swing_candidates"] = len(sw_rows)
        out["sue_scored"] = len(sue)
    surv = getattr(ctx.data, "surveillance", None) if ctx.data is not None else None
    t2t: set[str] = set()
    if uni and health_on():                                                              # R-174: trade-for-trade (BE / BZ ...) or inactive symbols never trade
        try:
            with conn.transaction():                                                    # a savepoint: a failure here undoes nothing else in the scan
                t2t = t2t_symbols(conn, sorted(set(names) | set(sw_rows)), d)
        except Exception:                                                               # noqa: BLE001
            log.exception("SURGE|SETUPV2|HEALTH series check failed: no trade-for-trade block this scan")
    if uni and (health_v2() or promoter_cut_v2()):                                      # R-179 / R-181: the stored NSE filings (health source; share counts)
        try:
            with conn.transaction():
                fh = filings_health(conn, sorted(set(names) | set(sw_rows)), d)
            for s_, v_ in fh.items():
                upf[s_] = {**upf.get(s_, {}), **v_}
            out["health_sources"] = {"filings": len(fh), "upstox": sum(1 for u in upf.values() if u.get("roe") is not None or u.get("pe") is not None)}
        except Exception:                                                               # noqa: BLE001
            log.exception("SURGE|SETUPV2|HEALTH filings not readable: health from Upstox and quarterly results only this scan")

    news: dict = {}
    if uni:                                                                              # R-175: announcements in the decision when CORP_ANN=live
        try:
            import corp_announcements as CA
            if CA.mode() == "live":
                news = CA.for_symbols(conn, sorted(set(names) | set(sw_rows)), d)
                out["announcements"] = {"symbols": len(news), "blocked": sorted(k for k, v in news.items() if v.get("block"))[:20]}
        except Exception:                                                               # noqa: BLE001
            conn.rollback(); news = {}
            log.exception("SURGE|SETUPV2|ANN announcements not readable: no announcement block / tilt this scan")

    def build_info(s, b, t, sec, fq, flags, ic):
        if s in t2t:
            flags = {**(flags or {}), "trade_for_trade_or_inactive": True}
        info = {"regime": rg, "stage": stage(b, t), "weekly_up": weekly_up(b, t, ic), "sector_strong": None if srank is None or sec not in srank.index else bool(srank[sec] >= 0.5),
                "rs_pct": float(P.rs_pct[s].iloc[i]) if s in P.rs_pct.columns and fin(P.rs_pct[s].iloc[i]) else None,
                "ma_slopes": bool(b.sma50_up[t] and b.sma200_up[t]), "chart_pattern": bool((fin(b.atr_contr20[t]) and b.atr_contr20[t] < 0.85) or np.any(b.bb_squeeze[max(0, t - 9):t + 1])),
                "fund_quality": fq, "red_flags": flags, "event_block": ev.get(s), "liquid": True}
        nw_ = news.get(s)
        if nw_:
            info.update({"news_block": nw_.get("block"), "news_block_text": nw_.get("block_text"), "news_tilt": nw_.get("tilt") or 0.0, "news_why": nw_.get("why") or []})
        if uni:
            sa = surv.get(s) if isinstance(surv, dict) else None
            on_list = False
            if sa is not None and len(sa):
                k = int(np.searchsorted(sa, day, side="right")) - 1
                on_list = bool(k >= 0 and int((day - sa[k]).astype(int)) <= 7)
            sw = sw_rows.get(s)
            ls = SF.layer_scores(sw[2]) if sw else {}
            info.update({"surveillance": on_list, "sue_decile": sue.get(s), "above_ema20": bool(fin(b.ema20[t]) and b.c[t] > b.ema20[t]),
                         "below_falling_200": bool(fin(b.sma200[t], b.sma200[max(0, t - 20)]) and b.c[t] < b.sma200[t] and b.sma200[t] < b.sma200[max(0, t - 20)]),
                         "layer_scores": ls, "smart_money": ls.get("smart_money"),
                         "liquid": bool(fin(b.turnover20_cr[t]) and b.turnover20_cr[t] >= LIQ_CR)})
        return info

    def handle(s, cand, b, t, info, sec, mode):
        cand["symbol"] = s
        watch_convert(cand, mode)
        st_ = cand["stage"]
        key = (s, cand["setup"])
        if st_ == "ARMED" and stale:
            cand.update({"stage": "REJECTED", "reasons": ["stale_bar_session_already_over"]})
            st_ = "REJECTED"
        if st_ == "ARMED":
            la = last_arm.get(key)
            if key in busy:
                return
            if la is not None and np.busday_count(np.datetime64(la, "D"), day) < SPEC[cand["setup"]]["cool"]:
                return
            new_state.append((s, cand, mode))
            out["new_armed"] += 1
        elif st_ == "FORMING":
            out["forming"] += 1
        else:
            out["rejected"] += 1
        sig_rows.append((s, cand, mode))
        cards.append((cand, b, t, info, sec))
    cards = []
    for s in names:
        b, t = ctx.bars(s), ctx.bi(s, i)
        try:
            Pv = Pivots(b)
            ic = ix.reindex([np.datetime64(x, "ns") for x in b.date]).ffill().to_numpy() if ix is not None else None
            sec = P.sector_of.get(s)
            fq, flags = fundamentals_info(ctx, s, d, med, upf.get(s), sector=sec if uni else None)
            info = build_info(s, b, t, sec, fq, flags, ic)
            if uni:
                for cand in scan_symbol(b, t, info, detect, Pv):
                    handle(s, cand, b, t, info, sec, setups_mode[cand["setup"]])
                for (lvl, kind), arr in Pv.p.items():
                    for B in arr[arr >= max(0, t - 250)]:
                        if B + Pv.n[lvl] <= t:
                            piv_rows.append((s, b.date[B].astype(object), f"{lvl}_{kind}", float(b.h[B] if kind == "high" else b.l[B]), b.date[B + Pv.n[lvl]].astype(object)))
                continue
            for cand in scan_symbol(b, t, info, detect, Pv):
                cand["symbol"] = s
                try:
                    cand["surge_row"] = CR.surge_row(cand, b, t, info, sec)                  # the Swing Desk card shape (owner, 23 Dec 18:42 IST)
                except Exception:                                                     # noqa: BLE001
                    log.exception("SURGE|SETUPV2|card row %s %s", s, cand.get("setup"))
                st_ = cand["stage"]
                key = (s, cand["setup"])
                if st_ == "ARMED" and stale:
                    cand = {**cand, "stage": "REJECTED", "reasons": ["stale_bar_session_already_over"]}
                    st_ = "REJECTED"
                    try:
                        cand["surge_row"] = CR.surge_row(cand, b, t, info, sec)
                    except Exception:                                                 # noqa: BLE001
                        pass
                if st_ == "ARMED":
                    la = last_arm.get(key)
                    if key in busy:
                        continue
                    if la is not None and np.busday_count(np.datetime64(la, "D"), day) < SPEC[cand["setup"]]["cool"]:
                        continue
                    new_state.append((s, cand, setups_mode[cand["setup"]]))
                    out["new_armed"] += 1
                elif st_ == "FORMING":
                    out["forming"] += 1
                else:
                    out["rejected"] += 1
                sig_rows.append((s, cand, setups_mode[cand["setup"]]))
            for (lvl, kind), arr in Pv.p.items():
                for B in arr[arr >= max(0, t - 250)]:
                    if B + Pv.n[lvl] <= t:
                        piv_rows.append((s, b.date[B].astype(object), f"{lvl}_{kind}", float(b.h[B] if kind == "high" else b.l[B]), b.date[B + Pv.n[lvl]].astype(object)))
        except Exception:                                                               # noqa: BLE001
            log.exception("SURGE|SETUPV2|ERROR|%s", s)
    if uni and "SW_BASE_BREAKOUT" in detect:
        mode_sw = setups_mode["SW_BASE_BREAKOUT"]
        if universe_unified():                                                         # R-177: every universe stock, with its Swing metadata when the report has it
            sw_iter = [(s_, sw_rows.get(s_, ("near", None, {}))) for s_ in names]
        else:
            sw_iter = list(sw_rows.items())
        for s, (hn, sec_name, row) in sw_iter:
            try:
                b = ctx.bars(s); t = ctx.bi(s, i)
                if b is None or t is None or b.date[t] != day:
                    continue
                Pv = Pivots(b)
                ic = ix.reindex([np.datetime64(x, "ns") for x in b.date]).ffill().to_numpy() if ix is not None else None
                sec = P.sector_of.get(s)
                fq, flags = fundamentals_info(ctx, s, d, med, upf.get(s), sector=sec)
                info = build_info(s, b, t, sec, fq, flags, ic)
                cand = SF.finish(SF.candidate(b, t, Pv, hn, row), b, t, Pv, info)
                if cand["stage"] == "REJECTED" and info.get("liquid") is False:
                    cand.setdefault("reasons", []).append("t0_illiquid")
                handle(s, cand, b, t, info, sec, mode_sw)
            except Exception:                                                           # noqa: BLE001
                log.exception("SURGE|SETUPV2|SWING|ERROR|%s", s)
    if uni:
        U.weak_third([c for _s, c, _m in sig_rows if c["stage"] in ("ARMED", "FORMING")])
        for cand, b, t, info, sec in cards:
            try:
                cand["surge_row"] = CR.surge_row(cand, b, t, info, sec)
            except Exception:                                                           # noqa: BLE001
                log.exception("SURGE|SETUPV2|card row %s %s", cand.get("symbol"), cand.get("setup"))
    keep = ("watch_setup", "vol_avg50", "fill_rule", "level", "zone", "break_bar", "sweep_bar", "fvg_bar", "fill_bar", "ob_bar", "pivot", "breakout_bar", "swing_high", "sc", "ar", "spring", "st", "t1_name", "t1_rule", "candle", "fib",
            "checks", "gates", "promoters", "reasons", "horizon", "valid", "risk_pct", "leg", "surge_row", "proj",
            "family", "decision", "conviction", "weak", "t2_rule", "open_air", "stop_basis", "base", "swing_horizon", "swing_tier", "swing_score", "swing_thesis", "late",
            "variant", "zone_support", "zone_name", "reversal", "confluence", "t1_projection")                     # R-165 keys (present only when their switch is on)

    def jd(c):
        return json.dumps({k: c.get(k) for k in keep if k in c}, default=lambda v: v.item() if hasattr(v, "item") else str(v))
    with conn.cursor() as cur:
        cur.execute("delete from surge_setup_v2_signals where as_of = %s", (d,))
        for s, c, m in sig_rows:
            cur.execute("insert into surge_setup_v2_signals (as_of, symbol, setup, stage, reasons, entry, stop, t1, t2, rr, size_r, soft_score, waiting, mode, detail) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) on conflict do nothing",
                        (d, s, c["setup"], c["stage"], c.get("reasons"), c.get("entry"), c.get("stop"), c.get("t1"), c.get("t2"), c.get("rr"), c.get("size_r"), c.get("soft_score"),
                         c.get("waiting"), m, jd(c)))
        for s, c, m in new_state:
            cur.execute("insert into surge_setup_v2_state (symbol, setup, setup_date, state, as_of, mode, entry, stop0, stop_now, t1, t2, inval, rr, size_r, soft_score, horizon, valid, detail) "
                        "values (%s,%s,%s,'ARMED',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) on conflict do nothing",
                        (s, c["setup"], d, d, m, c["entry"], c["stop"], c["stop"], c.get("t1"), c.get("t2"), c["inval"], c.get("rr"), c.get("size_r"), c.get("soft_score"), c["horizon"], c["valid"], jd(c)))
        if names:
            cur.execute("delete from surge_pivots_v2 where symbol = any(%s)", (names,))
            cur.executemany("insert into surge_pivots_v2 (symbol, bar_date, kind, level, confirmed_date) values (%s,%s,%s,%s,%s) on conflict do nothing", piv_rows)
    conn.commit()
    out["by_setup"] = {n: {"armed": sum(1 for _, c, _m in new_state if c["setup"] == n), "forming": sum(1 for _, c, _m in sig_rows if c["setup"] == n and c["stage"] == "FORMING"),
                           "rejected": sum(1 for _, c, _m in sig_rows if c["setup"] == n and c["stage"] == "REJECTED")} for n in setups_mode}
    out["regime_ok"] = rg
    if uni:
        try:
            from . import edge_meter as EM
            out["edge_meter"] = EM.update(conn, ctx, i)
        except Exception:                                                               # noqa: BLE001
            conn.rollback()
            log.exception("SURGE|SETUPV2|EDGE meter failed (signals unaffected)")
        out["armed_by_family"] = {f: sum(1 for _s, c, _m in new_state if (c.get("family") or "setup") == f) for f in ("swing", "setup")}
    _beat(conn, "scan", out)
    log.info("SURGE|SETUPV2|SUMMARY %s", json.dumps(out, default=str))
    return out


def _beat(conn, key: str, body: dict) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute("insert into surge_setup_v2_heartbeat (key, at, body) values (%s, now(), %s::jsonb) on conflict (key) do update set at = now(), body = excluded.body",
                        (key, json.dumps(body, default=str)))
        conn.commit()
    except Exception:                                                                   # noqa: BLE001
        conn.rollback()
        log.exception("SURGE|SETUPV2|heartbeat")


# ------------------------------------------------------------------ 15-minute trigger poll (live_ui only)
def in_window(now: datetime) -> bool:
    n = now.astimezone(IST)
    return n.weekday() < 5 and dtime(9, 15) <= n.time() <= dtime(15, 30)


def in_late_window(now: datetime) -> bool:
    """R-202: 15:30-16:00 on a weekday. The poll then only looks for the 15-minute confirmations of today's bars (the 15:15-15:30 bar completes at the bell, and a
    close missed earlier in the day is still today's fill); nothing else is checked."""
    n = now.astimezone(IST)
    return n.weekday() < 5 and dtime(15, 30) < n.time() < dtime(16, 0)


def best_15m_close(candles: list, now: datetime) -> tuple[int, float | None]:
    """R-202: (number of completed 15-minute bars today, the highest close among them), so a waiting row can say why it waits: 0 bars = no data, not 'no close yet'."""
    n = now.astimezone(IST)
    start = n.replace(hour=9, minute=15, second=0, microsecond=0)
    done = int((n - start).total_seconds() // 900)
    last: dict[int, tuple] = {}
    for cd in candles or []:
        try:
            ts = datetime.fromisoformat(str(cd[0])).astimezone(IST); cl = float(cd[4])
        except Exception:                                                              # noqa: BLE001
            continue
        bk = int((ts - start).total_seconds() // 900)
        if 0 <= bk < done and (bk not in last or ts > last[bk][0]):
            last[bk] = (ts, cl)
    return len(last), (max(v[1] for v in last.values()) if last else None)


def last_closed_15m(candles: list, now: datetime) -> float | None:
    """Close of the latest COMPLETED 15-minute bar of today's session from Upstox intraday candles ([ts, o, h, l, c, v, oi], any order, any minute size). None when no bar has completed."""
    n = now.astimezone(IST)
    start = n.replace(hour=9, minute=15, second=0, microsecond=0)
    done = int((n - start).total_seconds() // 900)                                     # buckets 0..done-1 are complete
    if done <= 0:
        return None
    best = None
    for cd in candles or []:
        try:
            ts = datetime.fromisoformat(str(cd[0])).astimezone(IST)
        except Exception:                                                              # noqa: BLE001
            continue
        bk = int((ts - start).total_seconds() // 900)
        if 0 <= bk < done and (best is None or ts > best[0]):
            best = (ts, float(cd[4]))
    return None if best is None else best[1]


def first_15m_close_at_or_above(candles: list, now: datetime, level: float) -> float | None:
    """R-173: the close of the FIRST completed 15-minute bar of today's session that closed at or above `level` (any candle size: a bar's close is the close of its
    latest candle). None when no completed bar has closed there yet."""
    n = now.astimezone(IST)
    start = n.replace(hour=9, minute=15, second=0, microsecond=0)
    done = int((n - start).total_seconds() // 900)
    if done <= 0:
        return None
    last: dict[int, tuple] = {}
    for cd in candles or []:
        try:
            ts = datetime.fromisoformat(str(cd[0])).astimezone(IST)
        except Exception:                                                              # noqa: BLE001
            continue
        bk = int((ts - start).total_seconds() // 900)
        if 0 <= bk < done and (bk not in last or ts > last[bk][0]):
            last[bk] = (ts, float(cd[4]))
    for bk in sorted(last):
        if last[bk][1] >= level:
            return last[bk][1]
    return None


def day_high_on(env=None) -> bool:
    """R-173 (owner, 24 Dec 18:13-18:36 IST): SURGE_POLL_DAY_HIGH on = a buy-stop counts as filled when TODAY'S HIGH reached it, not only when the price at the
    15-minute check is above it (a cross at 10:05 that fell back by 10:15 was missed). off = R-163 exactly."""
    return ((os.environ if env is None else env).get("SURGE_POLL_DAY_HIGH", "off") or "off").strip().lower() == "on"


AVG50_SQL = ("select avg(v)::float8, count(*) from (select volume::float8 v from ohlcv_daily where symbol = %s and trade_date <= %s "
             "and volume is not null order by trade_date desc limit 50) x")


def backfill_avg50(conn, rows: list, avg50s: dict) -> list[str]:
    """R-200 (owner, 29 Dec 2026: DIVISLAB stayed ARMED all morning above its buy-stop with pace_wait volume_unavailable): a base breakout armed before R-192
    has no vol_avg50 on its row, so bb_pace_fill could never fill it. Work it out the way swing_family does at arming (mean daily volume of the 50 sessions up to
    and including the setup day, from ohlcv_daily), store it on the row and use it. Fewer than 50 sessions, or a failed read, leaves it missing (never guessed)."""
    done = []
    for r in rows:
        sym, setup, sd, av = r[0], r[1], r[2], r[5]
        if setup != "SW_BASE_BREAKOUT" or av not in (None, ""):
            continue
        try:
            with conn.cursor() as cur:
                cur.execute(AVG50_SQL, (sym, sd))
                va, n = cur.fetchone() or (None, 0)
                if va is None or n < 50 or not fin(va) or va <= 0:
                    continue
                va = round(float(va), 1)
                cur.execute("update surge_setup_v2_state set detail = coalesce(detail, '{}'::jsonb) || jsonb_build_object('vol_avg50', %s::float8, 'vol_avg50_backfill', %s::text) "
                            "where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'", (va, "poll: 50 sessions to the setup day (R-200)", sym, setup, sd))
            conn.commit()
            avg50s[(sym, setup, sd)] = va
            done.append(sym)
            log.info("SURGE|SETUPV2|AVG50_BACKFILL %s %s %s vol_avg50 %s", sym, setup, sd, va)
        except Exception:                                                              # noqa: BLE001
            conn.rollback()
            log.exception("SURGE|SETUPV2|AVG50_BACKFILL %s", sym)
    return done


def poll(conn, fetch_quotes, now: datetime, live_setups: list[str], fetch_candles=None, late: bool = False) -> dict:
    """ARMED rows of live_ui setups: LTP at or above entry -> FIRED (fill at the open when the day opened at or above entry, else at entry). Display only."""
    import surge_live as SL
    ensure(conn)
    if late:                                                                           # R-202: after the bell only the 15-minute confirmations are read
        live_setups = [x for x in live_setups if x in LTF_SETUPS]
    with conn.cursor() as cur:
        cur.execute("select s.symbol, s.setup, s.setup_date, s.entry, y.upstox_instrument_key, s.detail->>'vol_avg50' from surge_setup_v2_state s left join symbols y on y.symbol = s.symbol "
                    "where s.state = 'ARMED' and s.setup = any(%s) and s.setup_date < %s", (live_setups, now.astimezone(IST).date()))
        rows = cur.fetchall()
    avg50s = {(r[0], r[1], r[2]): r[5] for r in rows}
    if _bb_volume_rule():
        backfill_avg50(conn, rows, avg50s)
    rows = [r[:5] for r in rows]
    out = {"at": now.isoformat(), "armed": len(rows), "quotes": 0, "fired": []}
    keyed = [(r[0], r[4]) for r in rows if r[4]]
    if not keyed:
        _beat(conn, "poll", out)
        return out
    quotes = fetch_quotes([k for _, k in keyed])
    parsed, unmatched = SL.parse_quotes(keyed, quotes)
    ltp = {q["symbol"]: q["ltp"] for q in parsed}
    by_tok, by_sym = {}, {}
    for rk, v in (quotes or {}).items():                                               # matched the way surge_live.parse_quotes matches prices: by instrument token, else by symbol
        if isinstance(v, dict):
            tok = v.get("instrument_token") or v.get("instrument_key")
            if tok:
                by_tok[tok] = v
            by_sym[str(v.get("symbol") or str(rk).split(":")[-1]).upper()] = v
    opens, highs = {}, {}
    for sym, key in keyed:
        q = by_tok.get(key) or by_sym.get(sym.upper()) or {}
        op = (q.get("ohlc") or {}).get("open")
        if op:
            opens[sym.upper()] = float(op)
        hi = (q.get("ohlc") or {}).get("high")
        if hi:
            highs[sym.upper()] = float(hi)
    dh = day_high_on()
    out["quotes"], out["missing"] = len(ltp), unmatched
    if rows and not ltp:
        _beat(conn, "poll", {**out, "error": "no quotes"})
        raise RuntimeError("setup v2 poll: ARMED rows but no quote came back")
    from . import unified as _U
    from .definitions import CHASE_MAX
    uni = _U.on()
    if uni:
        out["expired_gap"], out["ltf_pending"] = [], []
    with conn.cursor() as cur:
        for sym, setup, sd, entry, _k in rows:
            p = ltp.get(sym)
            hi = highs.get(sym.upper())
            crossed = (p is not None and p >= entry) or (dh and hi is not None and hi >= entry)   # R-173: today's high reaching the buy-stop is a fill
            if p is None or not crossed:
                continue
            op = opens.get(sym.upper())
            fill, kind = (op, "gap_open") if (op is not None and op >= entry) else (entry, "buy_stop")
            if uni:
                if kind == "gap_open" and op > entry * CHASE_MAX:                       # R-163 (audit X1): a gap past the chase limit is not an entry
                    cur.execute("update surge_setup_v2_state set state = 'EXPIRED', reason = %s, updated_at = now() where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'",
                                (f"gapped {100 * (op / entry - 1):.1f} % above the buy-stop: not an entry (chase limit 3 %)", sym, setup, sd))
                    out["expired_gap"].append(sym)
                    continue
                if setup == "SW_BASE_BREAKOUT" and _bb_volume_rule():                  # R-192: the volume-pace check at the 15-minute poll (the daily close rule stays the fallback)
                    q = by_tok.get(_k) or by_sym.get(sym.upper()) or {}
                    av = avg50s.get((sym, setup, sd))
                    pf, why = bb_pace_fill(p, float(entry), q.get("volume"), float(av) if av not in (None, "") else None, now)
                    if pf is None:
                        cur.execute("update surge_setup_v2_state set ltf_pending = true, updated_at = now() where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'", (sym, setup, sd))
                        out["ltf_pending"].append(sym)
                        out.setdefault("pace_wait", {})[sym] = why
                        continue
                    fill, kind = pf, why
                if setup in LTF_SETUPS and kind != "gap_open":                           # R-163 (audit R4): a completed 15-minute bar must close at or above the buy-stop
                    c15, bars, best, cds = None, 0, None, None
                    if fetch_candles is not None and _k:
                        try:
                            cds = fetch_candles(_k)
                            bars, best = best_15m_close(cds, now)
                            c15 = (first_15m_close_at_or_above(cds, now, entry) if dh else None) or last_closed_15m(cds, now)   # R-173: the FIRST completed close at or above it today
                        except Exception:                                              # noqa: BLE001
                            log.exception("SURGE|SETUPV2|LTF candles %s", sym)
                    if c15 is None or c15 < entry:
                        n_ = now.astimezone(IST)
                        if bars == 0 and n_.time() >= dtime(9, 35):                    # R-202: missing bars are a fault, never "no close yet" (the 23-29 Dec bug was silent)
                            why = "no_15m_bars"
                            log.error("SURGE|SETUPV2|LTF_NO_BARS %s %s: %d candles returned, none is a completed 15-minute bar of today", sym, setup, len(cds or []))
                        else:
                            why = "no_bar_completed" if best is None else f"best_15m_close_{best:.2f}_below_{entry:.2f}"
                        cur.execute("update surge_setup_v2_state set ltf_pending = true, updated_at = now() where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'", (sym, setup, sd))
                        out["ltf_pending"].append(sym)
                        out.setdefault("ltf_wait", {})[sym] = why
                        continue
                    if c15 > entry * CHASE_MAX:
                        cur.execute("update surge_setup_v2_state set state = 'EXPIRED', reason = %s, updated_at = now() where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'",
                                    (f"15-minute close {100 * (c15 / entry - 1):.1f} % above the buy-stop: not an entry (chase limit 3 %)", sym, setup, sd))
                        out["expired_gap"].append(sym)
                        continue
                    fill, kind = (c15, "ltf_15m_close")
            cur.execute("update surge_setup_v2_state set state = 'FIRED', fired_at = %s, fired_price = %s, fire_source = 'monitor', fill_price = %s, fill_kind = %s, fill_date = %s, "
                        "stop_now = stop0, updated_at = now()" + (", rung = 0, max_r = 0, ltf_pending = false" if uni else "") + " where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'",
                        (now, p, fill, kind, now.astimezone(IST).date(), sym, setup, sd))
            out["fired"].append({"symbol": sym, "setup": setup, "ltp": p, "entry": entry, "fill": fill})
            log.warning("SURGE|SETUPV2|FIRED %s %s ltp %s entry %s (display only: place the order yourself)", sym, setup, p, entry)
    conn.commit()
    _beat(conn, "poll", out)
    log.info("SURGE|SETUPV2|POLL %s", json.dumps({k: v for k, v in out.items() if k != "fired"} | {"fired": len(out["fired"])}, default=str))
    return out

"""
Live wiring for setup v2: the daily scan (state advance, new candidates, pivots), the 15-minute trigger poll on ARMED rows, and the three self-creating tables.
Display only: nothing here places an order. Never raises into the scheduler beyond its own slot; never touches the Surge report or any other desk's tables.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time as dtime, timedelta, timezone

import numpy as np

from . import SETUPS
from .definitions import SPEC, fin, stage, weekly_up
from .orchestrator import scan_symbol, SWITCH_KEY
from .pivot_detector import Pivots
from .state_machine import ARMED, FIRED, CLOSED, step_armed, step_fired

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
]


def ensure(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
    conn.commit()


def _d(x) -> date:
    return x if isinstance(x, date) else np.datetime64(x, "D").astype(object)


# ------------------------------------------------------------------ per-symbol context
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
    return [s for tv, s in rows[:UNIVERSE_N] if tv >= LIQ_CR]


def fundamentals_info(ctx, s: str, d: date, sector_median_roce: dict) -> tuple[bool | None, dict]:
    """(quality for the Wyckoff gate / promoter, red flags). ROE is not stored: ROCE stands in for it (stated in the architecture doc)."""
    fq, flags = None, {}
    F = ctx.fund.get(s); S = ctx.share.get(s)
    rows = F.last_n(d, 3) if F else []
    sh = S.last_n(d, 3) if S else []
    if rows:
        last = rows[-1]
        roce, de = last.get("roce_pct"), last.get("debt_equity")
        cfo = [r.get("operating_cashflow") for r in rows[-2:]]
        pledge = sh[-1].get("promoter_pledge_pct") if sh else None
        if roce is not None and de is not None and all(x is not None for x in cfo) and pledge is not None:
            fq = bool(roce > 12 and de < 1.5 and all(x > 0 for x in cfo) and pledge <= 0.0)
        eps = [r.get("eps") for r in rows]
        if len(eps) == 3 and all(x is not None for x in eps) and de is not None:
            flags["earnings_decline_and_leverage"] = bool(eps[2] < eps[1] < eps[0] and de > 1.5)
        med = sector_median_roce.get(ctx.panels.sector_of.get(s))
        if roce is not None and de is not None and med is not None:
            flags["weak_roce_leverage"] = bool(roce < 10 and de > 1.5 and med > 12)
    if sh:
        p = sh[-1].get("promoter_pledge_pct")
        if p is not None:
            flags["pledge_over_10"] = bool(p > 10)
        if len(sh) >= 3 and sh[-1].get("promoter_pct") is not None and sh[-3].get("promoter_pct") is not None:
            flags["promoter_cut_over_2"] = bool(sh[-3]["promoter_pct"] - sh[-1]["promoter_pct"] > 2.0)
    flags["corporate_action_30d"] = None                                                # no data source yet: never confirmed
    flags["asm_gsm"] = None
    return fq, flags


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
def daily_scan(conn, ctx, setups_mode: dict, today: date | None = None) -> dict:
    """setups_mode: setup -> 'shadow' | 'live_ui' (enabled setups only)."""
    ensure(conn)
    P = ctx.panels
    i = len(P.cal) - 1
    d = P.cal[i].date()
    day = np.datetime64(d, "D")
    out = {"as_of": str(d), "advanced": 0, "fired_eod": 0, "closed": 0, "expired": 0, "invalidated": 0, "new_armed": 0, "forming": 0, "rejected": 0, "universe": 0}
    # 1. advance open rows through the bars after their last update
    with conn.cursor() as cur:
        cur.execute("select symbol, setup, setup_date, state, as_of, entry, stop0, stop_now, t1, t2, inval, horizon, valid, sessions_waited, fill_price, fill_date, t1_hit, t2_hit, banked_r, high_since_t2, sessions_held "
                    "from surge_setup_v2_state where state in ('ARMED', 'FIRED')")
        cols = [c.name for c in cur.description]
        open_rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for row in open_rows:
        b = ctx.bars(row["symbol"])
        if b is None:
            continue
        start = _d(row["fill_date"]) if (row["state"] == FIRED and row["fill_date"] is not None and _d(row["fill_date"]) > _d(row["as_of"])) else _d(row["as_of"])
        ks = [k for k in range(b.n) if b.date[k] > np.datetime64(start, "D") and b.date[k] <= day]
        ch_all = {}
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
    # 2. new candidates on the universe
    names = universe(ctx, i)
    out["universe"] = len(names)
    rg = regime_ok(ctx)
    comp = P.sector_comp
    srank = (comp.iloc[-1] / comp.iloc[-64] - 1.0).rank(pct=True) if len(comp) > 64 else None
    med = {}
    for s in names:
        F = ctx.fund.get(s)
        r = F.latest(d) if F else None
        if r and r.get("roce_pct") is not None:
            med.setdefault(P.sector_of.get(s), []).append(float(r["roce_pct"]))
    med = {k: float(np.median(v)) for k, v in med.items() if v}
    ev = event_blocks(conn, names, d)
    ix = ctx.data.index_close if ctx.data is not None else None
    with conn.cursor() as cur:
        cur.execute("select symbol, setup, max(setup_date) from surge_setup_v2_state group by 1, 2")
        last_arm = {(a, bb): c for a, bb, c in cur.fetchall()}
        cur.execute("select symbol, setup from surge_setup_v2_state where state in ('ARMED', 'FIRED')")
        busy = {(a, bb) for a, bb in cur.fetchall()}
    sig_rows, new_state, piv_rows = [], [], []
    for s in names:
        b, t = ctx.bars(s), ctx.bi(s, i)
        try:
            Pv = Pivots(b)
            ic = ix.reindex([np.datetime64(x, "ns") for x in b.date]).ffill().to_numpy() if ix is not None else None
            sec = P.sector_of.get(s)
            fq, flags = fundamentals_info(ctx, s, d, med)
            info = {"regime": rg, "stage": stage(b, t), "weekly_up": weekly_up(b, t, ic), "sector_strong": None if srank is None or sec not in srank.index else bool(srank[sec] >= 0.5),
                    "rs_pct": float(P.rs_pct[s].iloc[i]) if s in P.rs_pct.columns and fin(P.rs_pct[s].iloc[i]) else None,
                    "ma_slopes": bool(b.sma50_up[t] and b.sma200_up[t]), "chart_pattern": bool((fin(b.atr_contr20[t]) and b.atr_contr20[t] < 0.85) or np.any(b.bb_squeeze[max(0, t - 9):t + 1])),
                    "fund_quality": fq, "red_flags": flags, "event_block": ev.get(s), "liquid": True}
            for cand in scan_symbol(b, t, info, list(setups_mode), Pv):
                st_ = cand["stage"]
                key = (s, cand["setup"])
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
    keep = ("level", "zone", "break_bar", "sweep_bar", "fvg_bar", "fill_bar", "ob_bar", "pivot", "breakout_bar", "swing_high", "sc", "ar", "spring", "st", "t1_name", "t1_rule", "candle", "fib",
            "checks", "gates", "promoters", "reasons", "horizon", "valid", "risk_pct", "leg")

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
                        (s, c["setup"], d, d, m, c["entry"], c["stop"], c["stop"], c["t1"], c.get("t2"), c["inval"], c["rr"], c["size_r"], c["soft_score"], c["horizon"], c["valid"], jd(c)))
        if names:
            cur.execute("delete from surge_pivots_v2 where symbol = any(%s)", (names,))
            cur.executemany("insert into surge_pivots_v2 (symbol, bar_date, kind, level, confirmed_date) values (%s,%s,%s,%s,%s) on conflict do nothing", piv_rows)
    conn.commit()
    out["by_setup"] = {n: {"armed": sum(1 for _, c, _m in new_state if c["setup"] == n), "forming": sum(1 for _, c, _m in sig_rows if c["setup"] == n and c["stage"] == "FORMING"),
                           "rejected": sum(1 for _, c, _m in sig_rows if c["setup"] == n and c["stage"] == "REJECTED")} for n in setups_mode}
    out["regime_ok"] = rg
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


def poll(conn, fetch_quotes, now: datetime, live_setups: list[str]) -> dict:
    """ARMED rows of live_ui setups: LTP at or above entry -> FIRED (fill at the open when the day opened at or above entry, else at entry). Display only."""
    import surge_live as SL
    ensure(conn)
    with conn.cursor() as cur:
        cur.execute("select s.symbol, s.setup, s.setup_date, s.entry, y.upstox_instrument_key from surge_setup_v2_state s left join symbols y on y.symbol = s.symbol "
                    "where s.state = 'ARMED' and s.setup = any(%s) and s.setup_date < %s", (live_setups, now.astimezone(IST).date()))
        rows = cur.fetchall()
    out = {"at": now.isoformat(), "armed": len(rows), "quotes": 0, "fired": []}
    keyed = [(r[0], r[4]) for r in rows if r[4]]
    if not keyed:
        _beat(conn, "poll", out)
        return out
    quotes = fetch_quotes([k for _, k in keyed])
    parsed, unmatched = SL.parse_quotes(keyed, quotes)
    ltp = {q["symbol"]: q["ltp"] for q in parsed}
    opens = {}
    for v in (quotes or {}).values():
        if isinstance(v, dict):
            sym = str(v.get("symbol") or "").upper()
            op = (v.get("ohlc") or {}).get("open")
            if sym and op:
                opens[sym] = float(op)
    out["quotes"], out["missing"] = len(ltp), unmatched
    if rows and not ltp:
        _beat(conn, "poll", {**out, "error": "no quotes"})
        raise RuntimeError("setup v2 poll: ARMED rows but no quote came back")
    with conn.cursor() as cur:
        for sym, setup, sd, entry, _k in rows:
            p = ltp.get(sym)
            if p is None or p < entry:
                continue
            op = opens.get(sym.upper())
            fill, kind = (op, "gap_open") if (op is not None and op >= entry) else (entry, "buy_stop")
            cur.execute("update surge_setup_v2_state set state = 'FIRED', fired_at = %s, fired_price = %s, fire_source = 'monitor', fill_price = %s, fill_kind = %s, fill_date = %s, "
                        "stop_now = stop0, updated_at = now() where symbol = %s and setup = %s and setup_date = %s and state = 'ARMED'",
                        (now, p, fill, kind, now.astimezone(IST).date(), sym, setup, sd))
            out["fired"].append({"symbol": sym, "setup": setup, "ltp": p, "entry": entry, "fill": fill})
            log.warning("SURGE|SETUPV2|FIRED %s %s ltp %s entry %s (display only: place the order yourself)", sym, setup, p, entry)
    conn.commit()
    _beat(conn, "poll", out)
    log.info("SURGE|SETUPV2|POLL %s", json.dumps({k: v for k, v in out.items() if k != "fired"} | {"fired": len(out["fired"])}, default=str))
    return out

"""R-163 (SURGE_UNIFIED=on): the EDGE METER (edge review F) - every fired Surge trade against three matched random stocks, net of cost, marked every scan.

Controls: chosen once, at the fill date, from the scan universe: same sector, a bar on the fill date, 20-day traded value >= Rs 10 crore, the three nearest in ATR %
(volatility match), ties broken by symbol (deterministic). A control "buys" at its close on the fill date and "sells" at its close on the trade's exit date (or today
while the trade is open). Its return is expressed in the trade's R (return x fill / R) and costed like the trade (0.5 % round trip). The trade's own R is net of the same
cost. diff = trade net R - mean control net R: positive means the pick beat comparable stocks bought the same day. n is always shown; under 30 closed trades no verdict.
Table swing.surge_edge_meter (self-creating, RLS on). Nothing here changes a signal.
"""
from __future__ import annotations

import json
import logging

import numpy as np

from .exits import COST_FRAC

log = logging.getLogger("surge.setup_v2.edge")
N_CONTROLS = 3
DDL = ["""create table if not exists surge_edge_meter (
           symbol text not null, setup text not null, setup_date date not null, family text, fill_date date not null, fill_price real not null, stop0 real not null,
           controls jsonb, state text, exit_date date, trade_gross_r real, trade_net_r real, ctrl_net_r real, diff_r real, marked_on date, updated_at timestamptz not null default now(),
           primary key (symbol, setup, setup_date))""",
       "alter table surge_edge_meter enable row level security",
       "alter table surge_edge_meter add column if not exists open_air boolean",          # R-165: open-air trades measured on their own (owner 24 Dec 00:53 IST)
       "alter table surge_edge_meter add column if not exists variant text"]             # R-165: e.g. the pullback's support-zone variant


_ENSURED = False


def ensure(conn) -> None:
    """Once per process (R-165: repeated 'alter table' takes an ACCESS EXCLUSIVE lock each time)."""
    global _ENSURED
    if _ENSURED:
        return
    with conn.cursor() as cur:
        for q in DDL:
            cur.execute(q)
    conn.commit()
    _ENSURED = True


def _idx(b, day) -> int | None:
    k = int(np.searchsorted(b.date, day, side="right")) - 1
    return k if k >= 0 and b.date[k] == day else None


def pick_controls(ctx, i: int, symbol: str, day) -> list[dict]:
    P = ctx.panels
    sec = P.sector_of.get(symbol)
    b0 = ctx.bars(symbol)
    k0 = _idx(b0, day) if b0 is not None else None
    if k0 is None or not np.isfinite(b0.atr_pct[k0]):
        return []
    target = float(b0.atr_pct[k0])
    cands = []
    for s in P.close.columns:
        if s == symbol or P.sector_of.get(s) != sec or s in ctx.quarantined:
            continue
        b = ctx.bars(s)
        if b is None:
            continue
        k = _idx(b, day)
        if k is None or not (np.isfinite(b.turnover20_cr[k]) and b.turnover20_cr[k] >= 10.0 and np.isfinite(b.atr_pct[k]) and np.isfinite(b.c[k])):
            continue
        cands.append((abs(float(b.atr_pct[k]) - target), s, float(b.c[k])))
    cands.sort()
    return [{"symbol": s, "entry_close": round(c, 4)} for _d, s, c in cands[:N_CONTROLS]]


def update(conn, ctx, i: int) -> dict:
    """Add controls for new fills and mark every row. Returns counts."""
    ensure(conn)
    day = np.datetime64(ctx.panels.cal[i].date(), "D")
    with conn.cursor() as cur:
        cur.execute("select s.symbol, s.setup, s.setup_date, s.state, s.fill_date, s.fill_price, s.stop0, s.exit_date, s.exit_price, s.realized_r, s.detail, m.controls "
                    "from surge_setup_v2_state s left join surge_edge_meter m on m.symbol = s.symbol and m.setup = s.setup and m.setup_date = s.setup_date "
                    "where s.state in ('FIRED', 'CLOSED') and s.fill_date is not null and s.fill_price is not null")
        rows = cur.fetchall()
    added = marked = 0
    for sym, setup, sd, state, fd, fill, stop0, xd, xp, rr, det, ctrls in rows:
        R = float(fill) - float(stop0)
        if R <= 0:
            continue
        fday = np.datetime64(fd, "D")
        if ctrls is None:
            ctrls = pick_controls(ctx, i, sym, fday)
            added += 1
        ctrls = ctrls if isinstance(ctrls, list) else json.loads(ctrls)
        b = ctx.bars(sym)
        if b is None:
            continue
        mday = np.datetime64(xd, "D") if (state == "CLOSED" and xd is not None) else day
        if state == "CLOSED" and rr is not None:
            g = float(rr)
        else:
            k = _idx(b, mday) if mday <= day else None
            k = k if k is not None else (int(np.searchsorted(b.date, mday, side="right")) - 1)
            g = (float(b.c[k]) - float(fill)) / R
        net = g - COST_FRAC * float(fill) / R
        cn = []
        for cc in ctrls:
            bc = ctx.bars(cc["symbol"])
            if bc is None:
                continue
            k = int(np.searchsorted(bc.date, mday, side="right")) - 1
            if k < 0 or not cc.get("entry_close"):
                continue
            ret = float(bc.c[k]) / float(cc["entry_close"]) - 1.0
            cn.append(ret * float(fill) / R - COST_FRAC * float(fill) / R)
        cnet = float(np.mean(cn)) if cn else None
        fam = oa = var = None
        try:
            dd = det if isinstance(det, dict) else (json.loads(det) if isinstance(det, str) else {})
            fam = dd.get("family")
            oa = None if dd.get("open_air") is None else bool(dd.get("open_air"))
            var = dd.get("variant")
            if any("announcements:" in str(x) for x in ((dd.get("decision") or {}).get("tilts") or [])):   # R-175: trades with announcements in their conviction
                var = (var + "+news") if var else "news"
        except Exception:                                                              # noqa: BLE001
            fam = None
        with conn.cursor() as cur:
            cur.execute("insert into surge_edge_meter (symbol, setup, setup_date, family, fill_date, fill_price, stop0, controls, state, exit_date, trade_gross_r, trade_net_r, ctrl_net_r, diff_r, marked_on, open_air, variant) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (symbol, setup, setup_date) do update set state = excluded.state, exit_date = excluded.exit_date, "
                        "trade_gross_r = excluded.trade_gross_r, trade_net_r = excluded.trade_net_r, ctrl_net_r = excluded.ctrl_net_r, diff_r = excluded.diff_r, marked_on = excluded.marked_on, "
                        "open_air = coalesce(surge_edge_meter.open_air, excluded.open_air), variant = coalesce(surge_edge_meter.variant, excluded.variant), updated_at = now()",
                        (sym, setup, sd, fam, fd, fill, stop0, json.dumps(ctrls), state, xd, round(g, 4), round(net, 4), None if cnet is None else round(cnet, 4),
                         None if cnet is None else round(net - cnet, 4), ctx.panels.cal[i].date(), oa, var))
        marked += 1
    conn.commit()
    out = {"rows": len(rows), "controls_added": added, "marked": marked}
    log.info("SURGE|SETUPV2|EDGE %s", json.dumps(out))
    return out


def summary(conn) -> dict:
    """Per family and setup: open / closed counts, mean net R of the trades and of their controls, the difference, the closed win rate. n is always shown."""
    with conn.cursor() as cur:
        cur.execute("select to_regclass('surge_edge_meter')")
        if cur.fetchone()[0] is None:
            return {"groups": [], "rows": [], "note": "no fired trade yet"}
        cur.execute("select count(*) from information_schema.columns where table_name = 'surge_edge_meter' and column_name in ('open_air', 'variant') and table_schema = current_schema()")
        extra = ", open_air, variant" if cur.fetchone()[0] == 2 else ", null::boolean as open_air, null::text as variant"   # R-165 columns arrive with the next scan
        cur.execute("select symbol, setup, setup_date, family, fill_date, fill_price, stop0, state, exit_date, trade_gross_r, trade_net_r, ctrl_net_r, diff_r, marked_on, controls" + extra +
                    " from surge_edge_meter order by fill_date desc, symbol")
        cols = [c.name for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for r in rows:
        for k in ("setup_date", "fill_date", "exit_date", "marked_on"):
            r[k] = None if r[k] is None else str(r[k])
        r["controls"] = [c.get("symbol") for c in (r["controls"] if isinstance(r["controls"], list) else json.loads(r["controls"] or "[]"))]
    groups = {}
    for r in rows:
        keys = [("all", "all"), (r["family"] or "setup", "all"), (r["family"] or "setup", r["setup"])]
        if r.get("open_air") is not None:                                                 # R-165: do open-air trades pay?
            keys.append(("targets", "open air" if r["open_air"] else "supply above"))
        if r.get("variant"):
            keys.append(("variant", f"{r['setup']} {r['variant']}"))
            if "news" in str(r["variant"]):
                keys.append(("announcements", "with announcements"))
        for key in keys:
            g = groups.setdefault(key, {"family": key[0], "setup": key[1], "open": 0, "closed": 0, "trade_net": [], "ctrl_net": [], "diff": [], "wins": 0})
            g["open" if r["state"] == "FIRED" else "closed"] += 1
            if r["trade_net_r"] is not None:
                g["trade_net"].append(r["trade_net_r"])
            if r["ctrl_net_r"] is not None:
                g["ctrl_net"].append(r["ctrl_net_r"]); g["diff"].append(r["diff_r"])
            if r["state"] == "CLOSED" and (r["trade_net_r"] or 0) > 0:
                g["wins"] += 1
    out = []
    for g in groups.values():
        m = lambda xs: None if not xs else round(float(np.mean(xs)), 3)
        out.append({"family": g["family"], "setup": g["setup"], "open": g["open"], "closed": g["closed"], "n": g["open"] + g["closed"], "trade_net_r": m(g["trade_net"]),
                    "control_net_r": m(g["ctrl_net"]), "diff_r": m(g["diff"]), "win_pct_closed": None if not g["closed"] else round(100.0 * g["wins"] / g["closed"], 1),
                    "verdict": "no verdict: under 30 closed trades" if g["closed"] < 30 else ("ahead of matched stocks" if (m(g["diff"]) or 0) > 0 else "not ahead of matched stocks")})
    out.sort(key=lambda x: (x["family"] != "all", x["family"], x["setup"] != "all", x["setup"]))
    return {"groups": out, "rows": rows[:300], "note": "Forward record from 24 Dec 2026. Each trade vs 3 matched stocks (same sector, nearest volatility) bought the same day; net of 0.5 % cost; marked every scan."}

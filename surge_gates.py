"""
surge_gates.py — R-134 SEQUENTIAL GATES (owner's file of 23 Dec 2026, 00:53 IST). The signal is not a weighted average: regime -> sector -> structure -> setup -> weekly -> timing -> reward-to-risk, each binary, any fail = no trade.
SURGE_GATES = off (default) | shadow. There is no `on`: no combination has passed the validation bar (R-134, R-135). `shadow` runs after the report is computed and only writes its own tables and log lines; no report row, size,
trade or alert changes. Tables (self-creating): surge_gate_setups (every setup of the day with each gate's verdict; `full` = all gates pass = a pick), surge_gate_cohorts (the control stocks of each setup: matched, trend, sector) and
surge_gate_pool (the stocks passing gates 1, 2, 3 and 5, ranked, with quartiles). Rules and thresholds: research_21dec/r134_prereg_23dec.md (fixed before the first run). Everything at bar j uses bars <= j only.
"""
from __future__ import annotations

import json
import logging
import os
import zlib

import numpy as np
import pandas as pd

import surge_detectors as D
import surge_taxonomy as TX

log = logging.getLogger("surge.gates")
PRECEDENCE = ("spring", "event", "breakout", "cup_handle", "high_tight_flag", "flag_pennant", "pullback", "pocket_pivot")
SPEC = {**D.SPEC, "cup_handle": {"natural_horizon": 120, "order_valid": 0, "time_stop": 40}, "high_tight_flag": {"natural_horizon": 60, "order_valid": 0, "time_stop": 30}, "flag_pennant": {"natural_horizon": 60, "order_valid": 0, "time_stop": 30}}
CLOSE_ENTRY = ("breakout", "cup_handle", "high_tight_flag", "flag_pennant")                       # confirmed by the close over the pivot, bought at the next open
VOL_X, RR_MIN = 1.5, 2.0


def _rising(x, n=20):
    return x > x.shift(n)


class Gates:
    """Gates 1, 2 and 5 and the RS line for every (day, symbol) of the panels, computed once; 3, 4, 6 and 7 per symbol and bar."""

    def __init__(self, ctx, sector_gate: bool = True):
        P, d = ctx.panels, ctx.data
        self.ctx, self.sector_gate = ctx, sector_gate
        c = P.close
        ix = d.index_close.reindex(c.index).ffill()
        ma200 = c.rolling(200, min_periods=200).mean()
        has = ma200.notna()
        breadth = 100.0 * ((c > ma200) & has).sum(axis=1) / has.sum(axis=1).replace(0, np.nan)
        vix = d.vix.reindex(c.index).ffill()
        vp = vix.rolling(252, min_periods=200).rank(pct=True) * 100.0
        i200 = ix.rolling(200, min_periods=200).mean()
        self.regime_parts = pd.DataFrame({"vix_pct_lt70": vp < 70, "index_over_rising_200": (ix > i200) & _rising(i200), "breadth_gt50": breadth > 50})
        self.g1 = self.regime_parts.all(axis=1).to_numpy()
        comp = P.sector_comp
        s200, ma50 = comp.rolling(200, min_periods=200).mean(), c.rolling(50, min_periods=50).mean()
        srank = (comp / comp.shift(63) - 1.0).rank(axis=1, pct=True) * 100.0
        sb = pd.DataFrame({s: (c[m] > ma50[m]).sum(axis=1) / ma50[m].notna().sum(axis=1).replace(0, np.nan) for s in comp.columns for m in [[x for x in c.columns if P.sector_of.get(x) == s]]})
        ok = (srank >= 60) & (sb > 0.5) & (comp > s200) & _rising(s200)
        self.g2 = {s: ok[s].to_numpy() for s in comp.columns}
        w = c.resample("W-FRI").last()
        wi = ix.resample("W-FRI").last()
        w20 = w.rolling(20, min_periods=20).mean()
        wk = (w > w20) & _rising(w20, 4) & (w / w.shift(13) - 1.0).gt(wi / wi.shift(13) - 1.0, axis=0)
        wk = wk[wk.index <= c.index[-1]]                                                                 # a week's label is its Friday: usable from that day's close on, never before
        self.g5 = {s: a for s, a in zip(wk.columns, wk.reindex(c.index, method="ffill").fillna(False).to_numpy(bool).T)}
        rl = c.div(ix, axis=0)
        near = (rl >= 0.95 * rl.rolling(252, min_periods=200).max()).to_numpy()
        up = _rising(rl).to_numpy()
        self.rs_near = {s: near[:, k] for k, s in enumerate(c.columns)}
        self.rs_up = {s: up[:, k] for k, s in enumerate(c.columns)}
        self.row = {np.datetime64(x.date(), "D"): k for k, x in enumerate(c.index)}

    def regime(self, i): return bool(self.g1[i])

    def sector(self, s, i, setup=None):
        if not self.sector_gate or setup == "spring":
            return True
        g = self.g2.get(self.ctx.panels.sector_of.get(s))
        return bool(g is not None and g[i])

    def weekly(self, s, i): return bool(self.g5[s][i])

    def structure(self, s, b, j, i, setup=None):
        if setup == "spring":
            st, early = TX.stage(b, j)
            return bool((st == 1 or (st == 2 and early)) and self.rs_up[s][i])
        if not (np.isfinite(b.sma200[j]) and b.c[j] > b.sma200[j] and b.sma200_up[j] and self.rs_near[s][i]) or TX.stage(b, j)[0] != 2:
            return False
        lows = b.l[b.pivots_before("low", 5, j, lo=max(0, j - 120))][-3:]
        return bool(len(lows) == 3 and lows[0] < lows[1] < lows[2])


def _struct(fn, b, j):
    """A detector's candidate with its STRUCTURAL first target (no 1.5R floor)."""
    keep, D.RR_FLOOR = D.RR_FLOOR, 0.0
    try:
        return fn(b, j)
    finally:
        D.RR_FLOOR = keep


def patterns(b, lo: int = 252) -> dict:
    """{bar: (setup, pivot, stop, structural target)} of the close-confirmed base patterns the detectors module does not hold."""
    import e2_det_bases as BA
    out = {}
    for name in ("flag_pennant", "high_tight_flag", "cup_handle"):                                      # later names win on the same bar: the precedence order
        for c in getattr(BA, name)(b, {}, max(lo, 252), b.n):
            j, m = c.idx, c.meta
            height = c.pivot * m["cup_depth"] / 100.0 if name == "cup_handle" else float(np.max(b.h[j - m["flag_len"] - 1:j])) * (1.0 - 1.0 / (1.0 + m["pole_gain"]))
            out[j] = (name, c.pivot, c.stop - 0.5 * float(b.atr14[j]), c.pivot + height)
    return out


def setups_at(b, j, pats: dict, armed: dict) -> list[dict]:
    """Gates 4 and 6: every setup whose signal bar is j, on volume. `armed` caches the breakout order known at the close of a bar."""
    v20 = b.vavg20[j]
    if not (np.isfinite(v20) and v20 > 0 and b.v[j] >= VOL_X * v20 and np.isfinite(b.atr14[j])):
        return []
    out, c = [], float(b.c[j])
    for name in ("spring", "event", "pullback", "pocket_pivot"):
        x = _struct(D.FN[name], b, j)
        if x is not None:
            out.append({"setup": name, "entry": x["entry"], "stop": x["stop"], "target": x["t1"], "max_fill": x.get("max_fill"), "info": x})
    for k in range(j - 1, j - 4, -1):                                                                   # the breakout order armed in the last 3 sessions
        if k not in armed:
            armed[k] = _struct(D.breakout, b, k)
        a = armed[k]
        if a is not None:
            if c > a["pivot"] and all(b.c[m] <= a["pivot"] for m in range(k, j)):
                out.append({"setup": "breakout", "entry": c, "stop": a["stop"], "target": a["pivot"] + (a["pivot"] - a["base_low"]), "max_fill": None, "info": a})
            break
    if j in pats:
        n, _pv, st, tg = pats[j]
        out.append({"setup": n, "entry": c, "stop": st, "target": tg, "max_fill": None, "info": {}})
    out = [x for x in out if 0 < x["stop"] < x["entry"]]
    for x in out:
        x["rr"] = (x["target"] - x["entry"]) / (x["entry"] - x["stop"])
    return sorted(out, key=lambda x: PRECEDENCE.index(x["setup"]))


# ------------------------------------------------------------------------------------------------ the shadow engine
DDL = """
create table if not exists surge_gate_setups (as_of date not null, symbol text not null, setup text not null, sector text, full_pass boolean, g_regime boolean, g_sector boolean, g_structure boolean, g_weekly boolean,
  rr_structural real, strict_rr boolean, entry real, entry_at text, order_valid int, stop real, t1 real, t2 real, time_stop int, stop_atr real, atr real, rs real, vol_x real, clv real, price_action real, detail jsonb,
  created_at timestamptz default now(), primary key (as_of, symbol, setup));
create table if not exists surge_gate_cohorts (as_of date not null, symbol text not null, setup text not null, kind text not null, controls jsonb, n_pool int, created_at timestamptz default now(), primary key (as_of, symbol, setup, kind));
create table if not exists surge_gate_pool (as_of date not null, symbol text not null, sector text, confidence real, rs real, vol_x real, clv real, price_action real, rank int, n int, quartile int, created_at timestamptz default now(), primary key (as_of, symbol));
alter table surge_gate_setups enable row level security;
alter table surge_gate_cohorts enable row level security;
alter table surge_gate_pool enable row level security;
"""


def mode(env=None) -> str:
    v = str((os.environ if env is None else env).get("SURGE_GATES", "off") or "off").strip().lower()
    if v not in ("off", "shadow"):
        log.error("SURGE_GATES=%r is not off|shadow; using off", v)
        return "off"
    return v


def scan(ctx, i: int) -> dict:
    """The day's setups with every gate's verdict, their control cohorts and the ranked eligible pool. Bars up to day i only."""
    P, g = ctx.panels, Gates(ctx)
    day, as_of, stocks, setups = np.datetime64(P.cal[i].date(), "D"), str(P.cal[i].date()), [], []
    f = lambda x: None if x is None or not np.isfinite(x) else round(float(x), 4)          # noqa: E731
    for s in P.close.columns:
        if s in ctx.quarantined:
            continue
        try:
            b, j = ctx.bars(s), ctx.bi(s, i)
            if b is None or j is None or j < 252 or b.date[j] != day or not (b.turnover20_cr[j] >= D.MIN_TURNOVER_CR) or not np.isfinite(b.atr14[j]):
                continue
            q = {"symbol": s, "sector": P.sector_of.get(s), "atr_pct": float(b.atr_pct[j]), "liq": float(b.turnover20_cr[j]), "trend": bool(b.c[j] > b.sma50[j] > b.sma200[j]), "rs": f(P.rs_pct[s].iloc[i]) if s in P.rs_pct.columns else None,
                 "vol_x": f(b.v[j] / b.vavg20[j]) if b.vavg20[j] > 0 else None, "clv": f(2 * b.close_pos[j] - 1), "price_action": f(b.c[j] / np.max(b.h[j - 19:j + 1])), "close": float(b.c[j])}
            v = {"g_regime": g.regime(i), "g_sector": g.sector(s, i), "g_structure": g.structure(s, b, j, i), "g_weekly": g.weekly(s, i)}
            q["eligible"] = all(v.values())
            q["v"] = v
            stocks.append(q)
            for x in setups_at(b, j, patterns(b, j), {}):
                n, r = x["setup"], x["entry"] - x["stop"]
                w = {**v, "g_sector": g.sector(s, i, n), "g_structure": g.structure(s, b, j, i, n)} if n == "spring" else v
                m1 = max(x["rr"], RR_MIN)
                setups.append({"as_of": as_of, "symbol": s, "setup": n, "sector": q["sector"], "full_pass": all(w.values()), **w, "rr_structural": f(x["rr"]), "strict_rr": bool(x["rr"] >= RR_MIN), "entry": f(x["entry"]),
                               "entry_at": "next_open" if n in CLOSE_ENTRY else "buy_stop", "order_valid": SPEC[n]["order_valid"], "stop": f(x["stop"]), "t1": f(x["entry"] + m1 * r), "t2": f(x["entry"] + 3 * r) if m1 < 3 else None,
                               "time_stop": SPEC[n]["time_stop"], "stop_atr": f(r / float(b.atr14[j])), "atr": f(b.atr14[j]), **{k: q[k] for k in ("rs", "vol_x", "clv", "price_action")},
                               "detail": {"max_fill": x["max_fill"], **{k: y for k, y in x["info"].items() if isinstance(y, (int, float, str)) and k not in ("t1", "t2", "entry", "stop")}}})
        except Exception:                                                                 # noqa: BLE001
            log.exception("SURGE|GATES|ERROR|%s", s)
    cohorts = []
    if len(stocks) >= 30:
        qa = np.digitize([q["atr_pct"] for q in stocks], np.quantile([q["atr_pct"] for q in stocks], (1 / 3, 2 / 3)))
        ql = np.digitize([q["liq"] for q in stocks], np.quantile([q["liq"] for q in stocks], (1 / 3, 2 / 3)))
        at = {q["symbol"]: n for n, q in enumerate(stocks)}
        picks = {x["symbol"] for x in setups if x["full_pass"]}
        for x in setups:
            n0 = at[x["symbol"]]
            same = [n for n, q in enumerate(stocks) if q["sector"] == x["sector"] and x["sector"] is not None and n != n0]
            pools = {"matched": [n for n in same if qa[n] == qa[n0] and ql[n] == ql[n0]], "trend": [n for n, q in enumerate(stocks) if q["trend"] and n != n0 and q["symbol"] not in picks], "sector": same}
            for kind, c in pools.items():
                rng = np.random.default_rng(zlib.crc32(f"{as_of}|{x['symbol']}|{x['setup']}|{kind}".encode()))          # the same controls on a re-run
                cohorts.append({"as_of": as_of, "symbol": x["symbol"], "setup": x["setup"], "kind": kind, "n_pool": len(c), "controls": [stocks[n]["symbol"] for n in rng.permutation(c)[:5].astype(int)] if c else []})
    pool = [q for q in stocks if q["eligible"]]
    if pool:
        a = pd.DataFrame(pool)
        a["confidence"] = 100.0 * a[["rs", "vol_x", "clv", "price_action"]].astype(float).rank(pct=True).mean(axis=1)
        a["rank"] = a["confidence"].rank(ascending=False, method="first").astype(int)
        n = len(a)
        pool = [{"as_of": as_of, "symbol": r.symbol, "sector": r.sector, "confidence": f(r.confidence), "rs": r.rs, "vol_x": r.vol_x, "clv": r.clv, "price_action": r.price_action, "rank": int(r.rank), "n": n,
                 "quartile": int(min(4, 1 + 4 * (int(r.rank) - 1) // n))} for r in a.itertuples()]                          # quartile 1 = the best
    by = lambda k: sum(1 for q in stocks if q["v"][k])                                       # noqa: E731
    return {"as_of": as_of, "setups": setups, "cohorts": cohorts, "pool": pool,
            "counts": {"stocks": len(stocks), "regime": g.regime(i), **{k: by(k) for k in ("g_sector", "g_structure", "g_weekly")}, "eligible": len(pool), "setups": len(setups), "picks": sum(1 for x in setups if x["full_pass"]),
                       "regime_parts": {k: bool(v) for k, v in g.regime_parts.iloc[i].items()}}}


def _insert(cur, table, recs, js=()):
    if recs:
        cols = list(recs[0])
        cur.executemany(f"insert into {table} ({', '.join(cols)}) values ({', '.join('%(' + c + ')s' + ('::jsonb' if c in js else '') for c in cols)})", [{**r, **{k: json.dumps(r[k], default=str) for k in js}} for r in recs])


def run_shadow(ctx, conn) -> int:
    """Scan the last day and store it (a re-run replaces the day). Never raises into the report."""
    if mode() != "shadow":
        return 0
    try:
        r = scan(ctx, len(ctx.panels.cal) - 1)
        with conn.cursor() as cur:
            cur.execute(DDL)
            for t in ("surge_gate_setups", "surge_gate_cohorts", "surge_gate_pool"):
                cur.execute(f"delete from {t} where as_of = %s", (r["as_of"],))
            _insert(cur, "surge_gate_setups", r["setups"], ("detail",))
            _insert(cur, "surge_gate_cohorts", r["cohorts"], ("controls",))
            _insert(cur, "surge_gate_pool", r["pool"])
        conn.commit()
        log.info("SURGE|GATES|SUMMARY|%s", json.dumps({"as_of": r["as_of"], **r["counts"], "pick_list": [f"{x['symbol']}:{x['setup']}" for x in r["setups"] if x["full_pass"]]}, sort_keys=True))
        return len(r["setups"])
    except Exception:                                                                     # noqa: BLE001
        log.exception("SURGE|GATES|ERROR (the report is unaffected)")
        try:
            conn.rollback()
        except Exception:                                                                 # noqa: BLE001
            pass
        return 0

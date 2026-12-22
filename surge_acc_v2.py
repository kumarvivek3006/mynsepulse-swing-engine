"""
surge_acc_v2.py — R-128 accumulation / smart-money scoring fixes (owner's file of 22 Dec 22:17 IST, second-agent review), behind SURGE_ACC_V2 = off | shadow | on (default off).

The review found, and the code confirms (surge_layers_a.py):
  1. NO SIGNAL SCORED AS BEARISH. A stock with no spring scored 0 on the spring part (20 % of the accumulation layer); a stock with no delivery spikes scored 33 on the smart-money delivery part
     (_ramp(net, -2, 4) at net = 0). Absence of a signal is neutral, 50, not evidence against.
  2. SPRINGS WITHOUT CONTEXT. Any low below the prior 60-session low that closed back above it counted, so a bounce inside a downtrend scored as a Wyckoff spring.
  3. OBV / DELIVERY HALVED ON TRENDING STOCKS. The OBV part and the delivery part were halved unless price moved less than 10 % over the 60-session window: a trending stock (what the RS research
     rewards) was taxed by construction.

v2 (every threshold is a stated design choice, not fitted):
  - spring: counts only with CONTEXT at the spring bar k: (a) a base: the prior 60 sessions' range within 30 % of their mean close; (b) volume: the undercut bar on volume at or under its prior-20-session
    average (a shakeout that dried up) OR the recovery bar on at least 1.5x it (demand); (c) not a downtrend: close at least 90 % of the 200-session average. No qualifying spring = 50, a fresh qualifying
    spring = 100, decaying to 50 over 30 bars.
  - delivery spikes: _ramp(net up-minus-down spikes, -4, +4): no net spikes = 50.
  - OBV and delivery (accumulation): no halving; the part's own score already reads low when the OBV drift or the delivery change is weak.
  Not changed (named, owner to decide): the promoter and DII parts of smart money also score "no change" below 50 (33 and 25); the dry-up part is still halved outside a base (it is only meaningful in a base).

`on` replaces the live part scores; `shadow` computes v2 beside live, buffers (as_of, symbol, layer, live score, v2 score) for swing.surge_accv2_shadow (near horizon only, quality-passed symbols,
about 400 rows a day) and changes nothing in the report; research code can force a mode with `force()`.
"""
from __future__ import annotations

import logging
import os

import numpy as np

log = logging.getLogger("surge.accv2")

_forced: str | None = None


def force(m: str | None) -> None:
    """Research / tests: override the environment switch (None restores it)."""
    global _forced
    _forced = m


def mode(env=None) -> str:
    if _forced is not None:
        return _forced
    v = ((os.environ if env is None else env).get("SURGE_ACC_V2", "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("SURGE_ACC_V2=%r is not off|shadow|on; using off", v)
        return "off"
    return v


BASE_RANGE = 0.30
VOL_UNDERCUT = 1.0
VOL_RECOVERY = 1.5
TREND_FLOOR = 0.90


def _ramp(x, lo, hi):
    if x is None or x != x:
        return None
    return float(100.0 * min(1.0, max(0.0, (x - lo) / (hi - lo))))


def spring_context(b, j, look=30, support_win=60, recover=3):
    """Age (bars) of the most recent spring that has base, volume and trend context, or None."""
    best = None
    for k in range(j - look, j + 1):
        if k - support_win < 0:
            continue
        sup = float(b.l[k - support_win:k].min())
        if not (b.l[k] < sup):
            continue
        back = next((m for m in range(k, min(k + recover, j) + 1) if b.c[m] > sup), None)
        if back is None or not (b.c[j] > sup):
            continue
        h, l, c = b.h[k - support_win:k], b.l[k - support_win:k], b.c[k - support_win:k]
        mean = float(c.mean())
        if not (mean > 0 and (float(h.max()) - float(l.min())) / mean <= BASE_RANGE):
            continue                                                                  # (a) not a base
        avg = float(b.v[max(0, k - 20):k].mean())
        if not (avg > 0 and (float(b.v[k]) <= VOL_UNDERCUT * avg or float(b.v[back]) >= VOL_RECOVERY * avg)):
            continue                                                                  # (b) no volume context
        s200 = float(b.sma200[k]) if np.isfinite(b.sma200[k]) else None
        if s200 is None or not (float(b.c[k]) >= TREND_FLOOR * s200):
            continue                                                                  # (c) a bounce inside a downtrend
        best = j - k
    return best


def spring_score(age) -> float:
    return 50.0 if age is None else float(50.0 + 50.0 * max(0.0, 1.0 - age / 30.0))


def delivery_spike_score(net) -> float:
    return _ramp(net, -4.0, 4.0)


_buf: list[dict] = []

DDL = """
create table if not exists surge_accv2_shadow (
  as_of date not null, symbol text not null, layer text not null,
  live_score real, v2_score real, created_at timestamptz default now(),
  primary key (as_of, symbol, layer)
);
"""


def buffer(as_of, symbol: str, layer: str, live, v2) -> None:
    _buf.append({"as_of": str(as_of), "symbol": symbol, "layer": layer, "live_score": None if live is None else round(float(live), 2), "v2_score": None if v2 is None else round(float(v2), 2)})


def flush(conn) -> int:
    recs = list(_buf)
    _buf.clear()
    if not recs:
        return 0
    try:
        a = [r["live_score"] for r in recs if r["layer"] == "accumulation" and r["live_score"] is not None]
        a2 = [r["v2_score"] for r in recs if r["layer"] == "accumulation" and r["v2_score"] is not None]
        s = [r["live_score"] for r in recs if r["layer"] == "smart_money" and r["live_score"] is not None]
        s2 = [r["v2_score"] for r in recs if r["layer"] == "smart_money" and r["v2_score"] is not None]
        log.info("SURGE|ACCV2|SHADOW|acc live mean %.1f v2 mean %.1f | smart_money live mean %.1f v2 mean %.1f | n=%d",
                 np.mean(a) if a else float("nan"), np.mean(a2) if a2 else float("nan"), np.mean(s) if s else float("nan"), np.mean(s2) if s2 else float("nan"), len(recs))
        with conn.cursor() as cur:
            cur.execute(DDL)
            cur.executemany("insert into surge_accv2_shadow (as_of, symbol, layer, live_score, v2_score) values (%(as_of)s, %(symbol)s, %(layer)s, %(live_score)s, %(v2_score)s) "
                            "on conflict (as_of, symbol, layer) do update set live_score=excluded.live_score, v2_score=excluded.v2_score", recs)
        conn.commit()
        return len(recs)
    except Exception:                                                                 # noqa: BLE001
        log.exception("SURGE|ACCV2|flush failed (report unaffected)")
        try:
            conn.rollback()
        except Exception:                                                             # noqa: BLE001
            pass
        return 0

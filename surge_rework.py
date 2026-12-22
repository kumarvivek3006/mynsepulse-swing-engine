"""
surge_rework.py — CONVICTION REWORK, SHADOW (owner's orders of 22 Dec 2026, R-124 / R-125). SURGE_REWORK = off | shadow | on, default off.

What it is: a second conviction, computed beside the live one for every candidate, from the evidence of R-123 / R-124 / R-125:
  * technical_v2 — the monotone curve (RSI flat 100 from 55; distance from the 200-day average monotone to +60 %; slope ramps -2..+8 % and -1..+5 %; NO stack or divergence bonus). The
    R-124 measurement: IC +0.033 / +0.065 / +0.101 on near / medium / long, positive in both halves, against +0.014 / +0.011 / +0.032 for the live curve.
  * regime and stage carry ZERO conviction points (regime is a day constant: it cannot rank within a day; stage is a gate, which stays a gate).
  * sector, entry_refinement, smart_money, patterns, volume features, confluence: weight 0 (kept in code, still computed and logged).
  * accumulation: weight 0 on near and long, the derived weight on medium.
  * fundamentals: held at 0 until the filings coverage passes 50 % and the weights are re-derived (fundamentals are reported empty on this data).
  * the remaining weights are DERIVED (daily rank IC on the purged selection half, R-123 method, re-run with technical_v2): table WEIGHTS below, source project doc r125_rework_weights.

Shadow: nothing live changes. One database row per candidate per horizon in swing.surge_rework_shadow (self-creating, add-only; live score and tier beside the rework score and tier), plus one
log line per horizon with the top-third overlap and the tier migration. `on` (not wired until the owner's flip rule is met: 3 clean shadow sessions) would replace the live conviction.
With the switch off, nothing here is read and the report is byte-identical.
"""
from __future__ import annotations

import json
import logging
import os

import numpy as np

log = logging.getLogger("surge.rework")
ENV = "SURGE_REWORK"

# R-125 re-derivation with technical_v2 (R-123 method, purged selection half, variant A = proportional to the selection-half mean daily rank IC; project doc r125_rework_weights_22dec).
# WEIGHTS (primary, relaxed; NOT the flip table, see FLIP_TABLE): every layer with a positive selection IC and a positive confirmation IC among rs / price_action / technical (and accumulation on medium):
#   near   rs 0.0306, price_action 0.0277, technical_v2 0.0260 (t_NW 1.9: just under the strict t > 2 rule, confirmation IC +0.0346)
#   medium rs 0.0793, technical_v2 0.0835, price_action 0.0464, accumulation 0.0170 (selection year-stability 5/8 for technical_v2, confirmation IC +0.0239)
#   long   the strict set (rs, technical_v2, price_action), all three pass the strict rule
# WEIGHTS_STRICT: the layers that pass the strict rule (selection IC > 0, NW t > 2, at least 2/3 of selection years positive) and were validated walk-forward in the R-123 method.
# Both are scored in the shadow and stored side by side. OWNER'S RULING (22 Dec 19:42 IST, section E): the auto-flip after 3 clean sessions uses the STRICT (walk-forward validated) table; the primary
# table is logged alongside for reference and is revisited only if it clearly outperforms over 2-4 forward weeks (never on 3-session noise). SURGE_REWORK_TABLE = strict | primary (default strict) names the flip table.
WEIGHTS: dict[str, dict[str, float]] = {
    "near": {"rs": 36.3, "price_action": 32.9, "technical": 30.8},
    "medium": {"rs": 35.1, "price_action": 20.5, "technical": 36.9, "accumulation": 7.5},
    "long": {"rs": 27.2, "price_action": 32.8, "technical": 40.1},
}
WEIGHTS_STRICT: dict[str, dict[str, float]] = {
    "near": {"rs": 52.5, "price_action": 47.5},
    "medium": {"rs": 55.6, "price_action": 32.5, "accumulation": 11.9},
    "long": {"rs": 27.2, "price_action": 32.8, "technical": 40.1},
}
WEIGHTS_SOURCE = "r125_rework_weights_22dec"


def flip_table_name(env=None) -> str:
    v = ((os.environ if env is None else env).get("SURGE_REWORK_TABLE", "strict") or "strict").strip().lower()
    if v not in ("strict", "primary"):
        log.error("SURGE_REWORK_TABLE=%r is not strict|primary; using strict", v)
        return "strict"
    return v


def flip_table() -> dict:
    return WEIGHTS if flip_table_name() == "primary" else WEIGHTS_STRICT
_buffer: list[dict] = []


def mode(env=None) -> str:
    v = ((os.environ if env is None else env).get(ENV, "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("%s=%r is not off|shadow|on; using off", ENV, v)
        return "off"
    return v


# ---------------------------------------------------------------------------------------------- technical_v2
def _ramp(x: float, lo: float, hi: float) -> float:
    return float(np.clip((x - lo) / (hi - lo), 0.0, 1.0) * 100.0)


def technical_v2_base(rsi: float, dist200: float, slope50: float, slope200: float) -> float:
    """0-100. Inputs as the live technical layer computes them: RSI14, close / SMA200 - 1, SMA50 10-session change, SMA200 20-session change."""
    if rsi < 30:
        rsi_pts = 20.0
    elif rsi < 45:
        rsi_pts = 20.0 + (rsi - 30) / 15 * 30
    elif rsi < 55:
        rsi_pts = 50.0 + (rsi - 45) / 10 * 30
    else:
        rsi_pts = 100.0                                                       # unchanged to 55, no penalty above 70 (the live curve penalises extension)
    slope_pts = 0.5 * _ramp(slope50, -0.02, 0.08) + 0.5 * _ramp(slope200, -0.01, 0.05)
    if dist200 < -0.10:
        dist_pts = 0.0
    elif dist200 < 0.0:
        dist_pts = (dist200 + 0.10) / 0.10 * 40
    else:
        dist_pts = 40 + min(dist200, 0.60) / 0.60 * 60                          # monotone to +60 %, no fall-off
    return float(np.clip(0.40 * rsi_pts + 0.20 * slope_pts + 0.40 * dist_pts, 0.0, 100.0))


def layer_technical_v2(ctx, sym, i, horizon):
    """The monotone technical layer: same inputs and minimum history as the live one, the curve above, no bonuses (the stack flag is recorded in detail, not scored)."""
    import surge_core as S
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    if b is None or j is None or j < 220 or any(np.isnan(x) for x in (b.rsi14[j], b.sma200[j], b.sma50[j], b.sma20[j])):
        return S.LayerResult("technical", reason="needs 220 bars (200-day average, its slope)", missing=["history"])
    rsi, c = float(b.rsi14[j]), float(b.c[j])
    s50 = float(b.sma50[j] / b.sma50[j - 10] - 1.0) if b.sma50[j - 10] > 0 else 0.0
    s200 = float(b.sma200[j] / b.sma200[j - 20] - 1.0) if b.sma200[j - 20] > 0 else 0.0
    dist = c / float(b.sma200[j]) - 1.0
    score = technical_v2_base(rsi, dist, s50, s200)
    stack = bool(b.sma20[j] > b.sma50[j] > b.sma200[j])
    return S.LayerResult("technical", score=score, reason=f"v2: RSI {rsi:.0f}, {dist:+.0%} vs 200d", detail={"rsi": round(rsi, 1), "slope50": round(s50, 4), "slope200": round(s200, 4),
                                                                                                    "dist200": round(dist, 4), "stack": stack})


# ---------------------------------------------------------------------------------------------- conviction
def conviction(parts: dict[str, float | None], horizon: str, table: dict | None = None) -> tuple[float | None, float]:
    """(score 0-100 or None, coverage 0-1): the weighted mean over the layers with a weight and a score; coverage = scored weight / total weight of the horizon."""
    w = (flip_table() if table is None else table)[horizon]
    tot = sum(w.values())
    have = [(w[k], float(np.clip(v, 0.0, 100.0))) for k, v in parts.items() if k in w and w[k] > 0 and v is not None]
    if not have or tot <= 0:
        return None, 0.0
    wh = sum(x for x, _ in have)
    return sum(x * s for x, s in have) / wh, wh / tot


def shadow_horizon(ctx, hn: str, i: int, as_of, cand: dict, tiers: dict, live_rows: dict, tier_fn) -> dict | None:
    """Per candidate: the rework score from the funnel's own layer results (rs, price_action, accumulation) and technical_v2; tiers by the same percentile cuts over the same pool.
    `cand` = {symbol: (res, score, cov, stage, bars, j)}; `tiers` = live tiers; `live_rows` = {symbol: row} of the surfaced rows. Appends records to the buffer; returns the log summary."""
    scores, parts_by = {}, {}
    for s, (res, live_score, cov, st, b, j) in cand.items():
        parts = {"rs": getattr(res.get("rs"), "score", None), "price_action": getattr(res.get("price_action"), "score", None), "accumulation": getattr(res.get("accumulation"), "score", None)}
        tv2 = layer_technical_v2(ctx, s, i, hn)
        parts["technical"] = tv2.score
        sc, cv = conviction(parts, hn)                                           # the FLIP table (strict by default)
        if sc is None:
            continue
        scores[s] = sc
        parts_by[s] = (parts, cv, conviction(parts, hn, WEIGHTS_STRICT)[0], conviction(parts, hn, WEIGHTS)[0])
    if not scores:
        return None
    new_tiers = tier_fn(scores)
    live_sorted = sorted(cand, key=lambda s: -cand[s][1])
    third = max(1, len(live_sorted) // 3)
    live_top = set(live_sorted[:third])
    new_sorted = sorted(scores, key=lambda s: -scores[s])
    new_top = set(new_sorted[:max(1, len(new_sorted) // 3)])
    for s, sc in scores.items():
        r = live_rows.get(s)
        _buffer.append({"as_of": str(as_of), "symbol": s, "horizon": hn, "live_score": round(float(cand[s][1]), 2), "live_tier": tiers.get(s, (None, 0))[0], "rework_score": round(float(sc), 2),
                        "rework_tier": new_tiers.get(s, (None, 0))[0], "technical_v2": None if parts_by[s][0].get("technical") is None else round(float(parts_by[s][0]["technical"]), 1),
                        "coverage": round(parts_by[s][1], 3), "strict_score": None if parts_by[s][2] is None else round(float(parts_by[s][2]), 2),
                        "primary_score": None if parts_by[s][3] is None else round(float(parts_by[s][3]), 2), "surfaced": r is not None, "status": (r or {}).get("status"), "size_live": (r or {}).get("size_multiple")})
    mig: dict[str, int] = {}
    for s in scores:
        k = f"{tiers.get(s, (None, 0))[0]}>{new_tiers.get(s, (None, 0))[0]}"
        mig[k] = mig.get(k, 0) + 1
    out = {"h": hn, "n": len(scores), "top_third_overlap": round(len(live_top & new_top) / max(1, len(live_top)), 3), "tier_migration": mig, "weights_source": WEIGHTS_SOURCE, "flip_table": flip_table_name()}
    log.info("SURGE|R125|REWORK|SHADOW|%s", json.dumps(out, sort_keys=True, separators=(",", ":")))
    return out


# ---------------------------------------------------------------------------------------------- store
DDL = """
create table if not exists surge_rework_shadow (
  as_of date not null, symbol text not null, horizon text not null,
  live_score real, live_tier text, rework_score real, rework_tier text, technical_v2 real, coverage real, strict_score real, primary_score real,
  surfaced boolean, status text, size_live real, created_at timestamptz default now(),
  primary key (as_of, symbol, horizon)
);
"""


def flush(conn) -> int:
    """Write the buffered records (idempotent upsert on the day's key) and clear the buffer. Returns the number written. Never raises into the report."""
    global _buffer
    recs, _buffer = _buffer, []
    if not recs:
        return 0
    try:
        with conn.cursor() as cur:
            cur.execute(DDL)
            cur.execute("alter table surge_rework_shadow add column if not exists strict_score real")
            cur.execute("alter table surge_rework_shadow add column if not exists primary_score real")
            cur.executemany(
                "insert into surge_rework_shadow (as_of, symbol, horizon, live_score, live_tier, rework_score, rework_tier, technical_v2, coverage, strict_score, primary_score, surfaced, status, size_live) "
                "values (%(as_of)s, %(symbol)s, %(horizon)s, %(live_score)s, %(live_tier)s, %(rework_score)s, %(rework_tier)s, %(technical_v2)s, %(coverage)s, %(strict_score)s, %(primary_score)s, %(surfaced)s, %(status)s, %(size_live)s) "
                "on conflict (as_of, symbol, horizon) do update set live_score=excluded.live_score, live_tier=excluded.live_tier, rework_score=excluded.rework_score, rework_tier=excluded.rework_tier, "
                "technical_v2=excluded.technical_v2, coverage=excluded.coverage, strict_score=excluded.strict_score, primary_score=excluded.primary_score, surfaced=excluded.surfaced, status=excluded.status, size_live=excluded.size_live", recs)
        conn.commit()
        return len(recs)
    except Exception:                                                           # noqa: BLE001
        log.exception("SURGE|R125|REWORK|flush failed (report unaffected)")
        try:
            conn.rollback()
        except Exception:                                                       # noqa: BLE001
            pass
        return 0

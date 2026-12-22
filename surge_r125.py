"""
surge_r125.py — SEQUENCE-GAP FIXES (owner's order of 22 Dec 2026, R-125). Three wiring defects found by the code review of the live sequence (project doc r125_sequence_and_targets_22dec):

  SURGE_REGIME_SIZING   off | shadow | on   (default off)
      Gap: the regime layer's size multiplier (`regime_size_mult`: risk_on 1.0, neutral 0.75, ...) is logged on every row but never multiplied into `size_multiple`.
      on: a plain (non D1-converted) row's size becomes tier size x regime multiplier, never below the D1 floor when the tier size was at or above it; the row carries `size_decomposition`
          {tier_size, regime_size_mult, size_after}. A D1-converted pre-trigger row is untouched (its natural size on trigger already is tier x range x regime, surge_d1_live.cap_pre_trigger).
      shadow: one log line per horizon, SURGE|R125|REGSIZE|SHADOW|..., no row byte changes.

  SURGE_EXH_DEFER       off | shadow | on   (default off)
      Gap: an exhausted row is moved to EXCLUDED ("do not trade") on every scan, with no deferral state.
      on: the row STAYS on the report as a WATCHING row (status watchlist, setup_state watching) with `exhaustion_deferred` true, the reasons, `deferred_until` text (exhaustion flags clear: re-checked every scan,
          so the stored state is the daily report row itself), size 0 and `trigger_monitor` False (the intraday monitor never fires it while it is deferred). Nothing is eliminated.
      shadow: one log line per horizon with the rows that would be deferred.

  SURGE_ACTIONABLE_TIER off | shadow | on   (default off)
      Gap: the conviction tiers are percentiles of the pool BEFORE the trigger, risk-cap and exhaustion filters, so "top 10 %" is a share of a pool larger than the actionable set.
      on: every surfaced ready / watching (not deferred, not invalidated) row gets `actionable_tier` (A top 10 %, B next 20 %, C next 20 % of THAT set, by conviction score) and `actionable_n`; the conviction `tier`
          is untouched and still ranks.
      shadow: a log line per horizon with the conviction-tier vs actionable-tier cross-count.

  SURGE_RANGE_SIZING    off | shadow | on   (default off)   (owner's order 22 Dec 19:42 IST, part C: the fourth wiring defect)
      Gap: the 52-week range band's size multiplier (0-30 1.0R, 30-70 1.0R, 70-90 0.75R, 90-98 0.5R, 98-100 0.25R; ARMED exempt at 1.0R) is shown on every card ("range scales the size") but is multiplied into the
          size ONLY for a D1-converted pre-trigger row's natural `on_trigger_size` (surge_d1_live.cap_pre_trigger). A READY / LATE / WATCHING row's `size_multiple` is tier x cap size-down, so a Tier A row at 98-100 % of
          its range carries 1.0R beside a note that says 0.25R (live evidence: swing.surge_trades, 14-21 Dec).
      on: a plain (non D1-converted, non ARMED) row's size becomes size x range multiplier, never below the D1 floor when the size was at or above it, never raised; the row's `size_decomposition` shows
          tier x size-down x range x regime = effective size. shadow: one log line per horizon (SURGE|R125|RANGESIZE|SHADOW), no row byte changes.

With all four off nothing here is read and the report is byte-identical.
"""
from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("surge.r125")

_NAMES = {"regime_sizing": "SURGE_REGIME_SIZING", "range_sizing": "SURGE_RANGE_SIZING", "exh_defer": "SURGE_EXH_DEFER", "actionable_tier": "SURGE_ACTIONABLE_TIER"}
TIER_CUTS = (("A", 0.10), ("B", 0.30), ("C", 0.50))                          # same percentile cuts as surge_core.TIER_CUTS


def mode(name: str, env=None) -> str:
    v = ((os.environ if env is None else env).get(_NAMES[name], "off") or "off").strip().lower()
    if v not in ("off", "shadow", "on"):
        log.error("%s=%r is not off|shadow|on; using off", _NAMES[name], v)
        return "off"
    return v


def any_active() -> bool:
    return any(mode(n) != "off" for n in _NAMES)


# ---------------------------------------------------------------------------------------------- regime sizing
def regime_apply(size: float, regime_mult, converted: bool, floor: float) -> tuple[float, dict | None]:
    """(size after the regime multiplier, decomposition). A converted pre-trigger row, a zero size or a missing multiplier is returned as it is (decomposition None)."""
    if converted or not size or regime_mult is None:
        return size, None
    rm = float(regime_mult)
    after = round(float(size) * rm, 4)
    if size >= floor:                                                          # never below the floor when the tier size was at or above it (D1 floor rule)
        after = max(after, floor)
    after = min(after, float(size))                                            # the regime multiplier only ever scales down or keeps (its values are <= 1)
    return after, {"tier_size": size, "regime_size_mult": round(rm, 2), "size_after": after}


def range_apply(size: float, range_mult, converted: bool, armed: bool, floor: float) -> tuple[float, dict | None]:
    """(size after the 52-week range band's multiplier, decomposition). A converted pre-trigger row (its natural size already has the range), an ARMED row (exempt, 1.0R), a zero size or an unknown range
    is returned as it is (decomposition None). Never raised, never below the floor when the size was at or above it."""
    if converted or armed or not size or range_mult is None:
        return size, None
    rm = float(range_mult)
    after = round(float(size) * rm, 4)
    if size >= floor:
        after = max(after, floor)
    after = min(after, float(size))
    return after, {"size_before_range": size, "range_size_multiplier": round(rm, 2), "size_after_range": after}


def decomposition(tier_mult, size_down, range_mult, range_band, regime_mult, size_after, applied: dict, converted: bool = False) -> dict:
    """The card's size breakdown: tier multiple x cap size-down x range x regime = effective size (what the trader sees as 'why 0.34R'). `applied` says which of range / regime are in the size now."""
    parts = [f"{tier_mult:g}R tier"]
    if size_down is not None and size_down < 1.0:
        parts.append(f"x {size_down:g} cap size-down")
    if range_mult is not None and range_mult != 1.0:
        parts.append(f"x {range_mult:g} range ({range_band} band{'' if applied.get('range') else ', not applied'})")
    if regime_mult is not None and regime_mult != 1.0:
        parts.append(f"x {regime_mult:g} regime{'' if applied.get('regime') else ' (not applied)'}")
    return {"tier_multiple": tier_mult, "size_down_factor": size_down, "range_band": range_band, "range_size_multiplier": range_mult, "regime_size_mult": regime_mult,
            "range_applied": bool(applied.get("range")), "regime_applied": bool(applied.get("regime")), "size_after": size_after, "converted_on_trigger": bool(converted),
            "formula": " ".join(parts) + f" = {size_after:g}R" + (" on trigger" if converted else "")}


# ---------------------------------------------------------------------------------------------- exhaustion deferral
def defer_row(row: dict, ex: dict) -> dict:
    """The exhausted row as a WATCHING row: kept, labelled, not tradeable while deferred (size 0, no intraday trigger), re-evaluated by the next scan."""
    why = ex.get("exclusion_reason") or "exhaustion gate"
    reasons = list(row.get("exhaustion_reasons") or [why])
    note = f"Deferred - exhausted ({why}). Not an entry now: it stays on the watchlist and is re-checked every scan until the exhaustion flags clear or price pulls back to the 20EMA."
    return {**row, "status": "watchlist", "setup_state": "watching", "exhaustion_deferred": True, "deferred_reason": why, "deferred_until": "exhaustion flags clear (re-checked every scan)",
            "deferred_as_of": row.get("as_of"), "trigger_monitor": False, "trigger_status": "deferred", "size_multiple": 0.0, "size_effective_r": 0.0, "range_size_multiplier": 0.0,
            "size_note": "size 0: deferred (exhausted)", "fill_label": "No entry: deferred (exhausted)", "trigger_condition": note, "deferred_reasons": reasons}


# ---------------------------------------------------------------------------------------------- actionable tier
def actionable_tiers(rows: list[dict]) -> tuple[dict[int, str | None], int]:
    """id(row) -> actionable tier, over the rows that can still become a trade (ready, or watching and not deferred / invalidated / excluded). Percentile of conviction `score` in that set. Returns (map, n)."""
    pool = [r for r in rows if r.get("status") in ("ready", "watchlist") and not r.get("exhaustion_deferred") and not r.get("invalidated") and not r.get("excluded")]
    order = sorted(pool, key=lambda r: -float(r.get("score") or 0.0))
    n = len(order)
    out: dict[int, str | None] = {}
    for rank, r in enumerate(order):
        frac = (rank + 1) / n
        out[id(r)] = next((t for t, cut in TIER_CUTS if frac <= cut + 1e-12), None)
    return out, n


_range_buf: list[dict] = []

RANGE_DDL = """
create table if not exists surge_range_shadow (
  as_of date not null, symbol text not null, horizon text not null,
  tier text, converted boolean, armed boolean, range_band text, range_mult real,
  size_without_range real, size_with_range real, regime_mult real,
  created_at timestamptz default now(),
  primary key (as_of, symbol, horizon)
);
"""


def buffer_range(rec: dict) -> None:
    """R-125 (owner 22 Dec 22:17 IST): the range band is held OFF live; its size is logged beside the live size, per row, for the forward comparison (does range-band sizing improve top-third E[R] of closed trades?)."""
    _range_buf.append(rec)


def flush_range(conn) -> int:
    """Write the buffered range-size records (idempotent upsert on the day's key). Never raises into the report."""
    recs = list(_range_buf)
    _range_buf.clear()
    if not recs:
        return 0
    try:
        with conn.cursor() as cur:
            cur.execute(RANGE_DDL)
            cur.executemany(
                "insert into surge_range_shadow (as_of, symbol, horizon, tier, converted, armed, range_band, range_mult, size_without_range, size_with_range, regime_mult) "
                "values (%(as_of)s, %(symbol)s, %(horizon)s, %(tier)s, %(converted)s, %(armed)s, %(range_band)s, %(range_mult)s, %(size_without_range)s, %(size_with_range)s, %(regime_mult)s) "
                "on conflict (as_of, symbol, horizon) do update set tier=excluded.tier, converted=excluded.converted, armed=excluded.armed, range_band=excluded.range_band, range_mult=excluded.range_mult, "
                "size_without_range=excluded.size_without_range, size_with_range=excluded.size_with_range, regime_mult=excluded.regime_mult", recs)
        conn.commit()
        return len(recs)
    except Exception:                                                           # noqa: BLE001
        log.exception("SURGE|R125|RANGESIZE|flush failed (report unaffected)")
        try:
            conn.rollback()
        except Exception:                                                       # noqa: BLE001
            pass
        return 0


def log_shadow(kind: str, hn: str, payload: dict) -> None:
    log.info("SURGE|R125|%s|SHADOW|%s", kind, json.dumps({"h": hn, **payload}, sort_keys=True, separators=(",", ":"), default=str))

"""
surge_triage.py — the three-tier state machine (owner's design ruling of 15 Dec 2026 04:12 IST: R-75 state machine, R-76 trader view = CORE WATCHLIST only, R-77 SURGE_INVALID_CAP=off, R-78 intraday promotion).

WHY. After D1 the funnel surfaces 139 of 497 symbols (366 rows over three horizons), 273 of them WATCHLIST rows. A trader cannot scan that. The engine does the scan, the promotion and the demotion; the trader sees the
promoted priority list. This is TRIAGE, NOT ELIMINATION: every symbol is still scanned, scored, logged and viewable by an admin; only the default view is filtered.

THE THREE TIERS (per symbol AND horizon: a symbol can be Core at near and Background at long)
  CORE        the report's `watchlist` list (and every READY / LATE row, which is always shown). The trader's default view. Each row carries `triage` {state, reason, reasons, promoted_on, sessions_in_core, ...}.
  BACKGROUND  the report's `background` list (additive; admin view, "Show background pool"). Scanned, scored, re-evaluated every scan, promotable any time. Each row carries `triage.missing`, what it lacks.
  SKIPPED     the report's `excluded` / `skipped_exhausted` lists, unchanged: INVALIDATED (structural), exhausted, hard-zero, surveillance. Never hidden.

PROMOTION (any one; deterministic; promote on ONE session of the criteria passing)
  READY / LATE (status ready) · ARMED · WATCHING (current technical states, by definition) · Natural Tier A/B (not converted by D1, Stage 2) while the trigger is within 8% (beyond 8%: Background only) ·
  Converted Tier A/B within 3% of the trigger (3-5%: Background with the CLOSE_TO_TRIGGER badge) · intraday trigger fire (surge_triggers.merge). The COILING 6-of-8 criterion was REMOVED on 15 Dec (R-80: the
  calibration study found no edge). A row flagged `far_from_trigger` (SURGE_INVALID_CAP=off: its cap-derived stop is above the close) is BACKGROUND whatever
  else is true; it is promotable when a later scan no longer flags it.
DEMOTION (hysteresis: structural = immediate, everything else needs consecutive sessions)
  structural invalidation → immediately, the row leaves for SKIPPED: INVALIDATED (surge_legs; logged here as a demotion to INVALIDATED)
  promotion criteria fail for 3 CONSECUTIVE sessions → Background (not invalidated)
  in Core 10+ sessions without firing AND the distance to the trigger is larger than at promotion → Background (re-promotion needs the distance to be smaller than when it was demoted)
  conviction below Tier B for 3 consecutive sessions → Background (re-promotion needs Tier A/B again)
  READY / LATE and ARMED rows are action states: they are exempt from the conviction and staleness rules (stated here because the order does not say; changeable).

STATE. `surge_triage` (self-creating) keeps one row per (as_of, symbol, horizon); the prior state is the latest row of an EARLIER day within 10 days, so a re-run of the same day (every boot recomputes the report) never double-counts a session.
LOGS. SURGE|TRIAGE|PROMOTE|{...}, SURGE|TRIAGE|DEMOTE|{...} per event; SURGE|TRIAGE|SUMMARY|{...} per horizon.
SWITCH. SURGE_TRIAGE = off (default, report byte-identical) | shadow (state kept, events and summary logged, report unchanged) | on.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from datetime import date, datetime, timedelta

log = logging.getLogger("surge.triage")

TABLE = "surge_triage"
DDL = f"""
create table if not exists {TABLE} (
    as_of            date not null,
    symbol           text not null,
    horizon          text not null,
    state            text not null check (state in ('core', 'background')),
    reason           text,
    criteria         jsonb,
    tier             text,
    dist_pct         numeric,
    fail_streak      integer not null default 0,
    below_b_streak   integer not null default 0,
    sessions_in_core integer not null default 0,
    promoted_on      date,
    dist_at_promo    numeric,
    block            jsonb,
    created_at       timestamptz not null default now(),
    primary key (as_of, symbol, horizon)
);
create index if not exists {TABLE}_lookup on {TABLE} (symbol, horizon, as_of desc);
alter table {TABLE} enable row level security;
"""
# R-80 (owner, 15 Dec, after the COILING study): PROXIMITY is the signal. A converted Tier A/B is Core within CONV_NEAR_PCT (3%: 76% of Stage 2 setups within 3% of the pivot broke out inside 20 sessions vs 45% for the rest);
# 3-5% is Background with the CLOSE_TO_TRIGGER badge (promotable the session the trigger is within 3%); beyond FAR_PCT (8%: the study says it hurts) a Tier A/B row is Background only. The COILING 6-of-8 criterion is REMOVED (no edge).
CONV_NEAR_PCT = float(os.environ.get("SURGE_TRIAGE_CONV_NEAR_PCT", "3"))
CLOSE_PCT = float(os.environ.get("SURGE_TRIAGE_CLOSE_PCT", "5"))
FAR_PCT = float(os.environ.get("SURGE_TRIAGE_FAR_PCT", "8"))
FAIL_SESSIONS = int(os.environ.get("SURGE_TRIAGE_FAIL_SESSIONS", "3"))
STALE_SESSIONS = int(os.environ.get("SURGE_TRIAGE_STALE_SESSIONS", "10"))
PRIOR_DAYS = 10
KEEP_DAYS = 120
ACTION_STATES = ("armed",)


def mode(env=None) -> str:
    v = str((env if env is not None else os.environ).get("SURGE_TRIAGE", "off")).strip().lower()
    return v if v in ("shadow", "on") else "off"


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def trigger_distance_pct(row: dict) -> float | None:
    """How far the close is under the trigger, in % of the close (0 when the price is already at or above it; None when the row has no trigger or close)."""
    tp = _f(row.get("trigger_price")) or _f(row.get("entry_price"))
    close = _f(row.get("last_close"))
    if tp is None or close is None or close <= 0:
        return None
    return round(max(0.0, 100.0 * (tp / close - 1.0)), 2)


def close_to_trigger(row: dict, dist: float | None, conv_pct: float | None = None, close_pct: float | None = None) -> bool:
    """R-80: a converted Tier A/B 3-5% from its trigger: Background with the CLOSE_TO_TRIGGER badge."""
    conv_pct = CONV_NEAR_PCT if conv_pct is None else conv_pct
    close_pct = CLOSE_PCT if close_pct is None else close_pct
    return bool(row.get("d1_converted") and row.get("tier") in ("A", "B") and dist is not None and conv_pct < dist <= close_pct and not row.get("far_from_trigger"))


def criteria(row: dict, status: str, conv_pct: float | None = None, far_pct: float | None = None) -> tuple[list[tuple[str, str]], list[str], float | None]:
    """(met [(key, label)] in priority order, missing [text], distance %). `missing` is what a Background row lacks, in the owner's words."""
    conv_pct = CONV_NEAR_PCT if conv_pct is None else conv_pct
    far_pct = FAR_PCT if far_pct is None else far_pct
    dist = 0.0 if status == "ready" else trigger_distance_pct(row)
    tier, ss = row.get("tier"), row.get("setup_state")
    conv = bool(row.get("d1_converted"))
    met: list[tuple[str, str]] = []
    missing: list[str] = []
    if status == "ready":
        met.append(("ready", "LATE" if ss == "late" else "READY"))
    if row.get("far_from_trigger"):                                                  # R-77: a cap-derived stop above the close = far from the trigger = Background, whatever else is true
        return [], ["far from trigger: the entry is more than the stop distance above the close"], dist
    if ss == "armed":
        met.append(("armed", "ARMED"))
    if ss == "watching":
        met.append(("watching", "WATCHING"))
    if not conv and tier in ("A", "B") and row.get("stage") in (2, None):
        if dist is not None and dist > far_pct:
            missing.append(f"natural Tier {tier} but {dist}% from its trigger (more than {far_pct:g}%: Background only; Core when the trigger is within {far_pct:g}%)")
        else:
            met.append(("natural_ab", f"Natural Tier {tier}"))
    if conv and tier in ("A", "B") and dist is not None and dist <= conv_pct:
        met.append(("converted_near", f"Tier {tier} within {conv_pct:g}% of the trigger"))
    if not met:
        if tier not in ("A", "B"):
            missing.append(f"conviction Tier {tier or '?'} (Core needs Tier A/B, or an ARMED / WATCHING / READY state)")
        elif conv and close_to_trigger(row, dist):
            missing.append(f"CLOSE_TO_TRIGGER: converted Tier {tier}, {dist}% from its trigger (Core at {conv_pct:g}% or less)")
        elif conv:
            missing.append(f"converted row {dist if dist is not None else '?'}% from its trigger (needs {conv_pct:g}% or less)")
        if ss not in ("armed", "watching", "fresh", "late"):
            missing.append(f"setup state {ss or 'none'} (not ARMED or WATCHING)")
    return met, missing, dist


def decide(row: dict, status: str, prior: dict | None, today: date) -> dict:
    """One row's tier for `today` and the event, from its criteria and its prior state. Pure. Returns {state, reason, reasons, missing, fail_streak, below_b_streak, sessions_in_core, promoted_on, dist_at_promo, block,
    dist_pct, held, event}; `event` is None, or {kind: promote | demote, why, previous}."""
    met, missing, dist = criteria(row, status)
    close = close_to_trigger(row, dist) and not met
    p = prior or {}
    was_core = p.get("state") == "core"
    tier = row.get("tier")
    below_b = tier not in ("A", "B")
    exempt = status == "ready" or row.get("setup_state") in ACTION_STATES
    block = p.get("block") if p.get("state") == "background" else None
    out = {"dist_pct": dist, "missing": missing, "event": None, "held": False, "block": block, "badge": None}
    # the cooldown a conviction / staleness demotion left behind: promotion waits for the thing that went wrong to be fixed
    if met and block and not exempt:
        if block.get("kind") == "tier" and below_b:
            missing = missing + ["demoted for conviction below Tier B: promotable again at Tier A/B"]
            met = []
        elif block.get("kind") == "proximity" and dist is not None and block.get("dist") is not None and dist >= float(block["dist"]):
            missing = missing + [f"demoted for going stale: promotable again when the trigger is closer than {block['dist']}%"]
            met = []
        else:
            out["block"] = None
    out["missing"] = missing
    sessions = (int(p.get("sessions_in_core") or 0) + 1) if was_core else 1
    bb = (int(p.get("below_b_streak") or 0) + 1 if was_core else 1) if below_b else 0
    promo_dist = _f(p.get("dist_at_promo")) if was_core else dist
    promoted_on = p.get("promoted_on") if was_core else today

    def core(reason, reasons, fail=0, held=False):
        out.update(state="core", reason=reason, reasons=reasons, fail_streak=fail, below_b_streak=bb, sessions_in_core=sessions, promoted_on=promoted_on, dist_at_promo=promo_dist, held=held, block=None)
        if not was_core:
            out["event"] = {"kind": "promote", "why": reasons, "previous": p.get("state") or "none"}
        return out

    def background(why, kind=None, new_block=None):
        out.update(state="background", reason=None, reasons=[], fail_streak=0, below_b_streak=0, sessions_in_core=0, promoted_on=None, dist_at_promo=None, block=new_block if new_block is not None else out["block"], badge="CLOSE_TO_TRIGGER" if close else None)
        if was_core:
            out["event"] = {"kind": "demote", "why": [why], "previous": "core", "sessions_in_core": int(p.get("sessions_in_core") or 0), "to": "background"}
        return out

    if status != "ready" and row.get("weak_conviction"):                               # 17 Dec (owner): the bottom third of conviction is never Core, even ARMED / WATCHING / near the trigger; at once, no hysteresis
        out["missing"] = ["WEAK_CONVICTION: bottom third of today's conviction ranking (the bottom third earned 0.114R less than random stocks): Background only, not sized"] + list(missing)
        out["would_be_core"] = bool(met)
        r_ = background("weak conviction (bottom third of the conviction ranking)")
        r_["badge"] = "WEAK_CONVICTION"
        return r_
    if status == "ready":
        return core(met[0][1], [m[1] for m in met])
    if was_core and not exempt and bb >= FAIL_SESSIONS:
        return background(f"conviction below Tier B for {FAIL_SESSIONS} consecutive sessions", new_block={"kind": "tier"})
    if was_core and not exempt and int(p.get("sessions_in_core") or 0) >= STALE_SESSIONS and dist is not None and promo_dist is not None and dist > promo_dist:
        return background(f"in Core {p.get('sessions_in_core')} sessions without firing and the trigger is further away ({dist}% vs {promo_dist}% at promotion)", new_block={"kind": "proximity", "dist": dist})
    if met:
        return core(met[0][1], [m[1] for m in met])
    if was_core:
        fs = int(p.get("fail_streak") or 0) + 1
        if fs >= FAIL_SESSIONS:
            return background(f"promotion criteria failed {FAIL_SESSIONS} consecutive sessions")
        return core(p.get("reason") or "held", [], fail=fs, held=True)
    return background("")


# ---------------------------------------------------------------------------------------------- the state table
_ensured: set = set()


def ensure_schema(conn) -> None:
    if TABLE in _ensured:
        return
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()
    _ensured.add(TABLE)


def read_prior(conn, today: date) -> dict:
    """(symbol, horizon) -> the latest stored state of an EARLIER day within PRIOR_DAYS."""
    out: dict = {}
    with conn.cursor() as cur:
        cur.execute(f"select distinct on (symbol, horizon) symbol, horizon, as_of, state, reason, fail_streak, below_b_streak, sessions_in_core, promoted_on, dist_at_promo, block "
                    f"from {TABLE} where as_of < %s and as_of >= %s order by symbol, horizon, as_of desc", (today, today - timedelta(days=PRIOR_DAYS)))
        for sym, hn, as_of, state, reason, fs, bb, sic, po, dap, blk in cur.fetchall():
            out[(sym, hn)] = {"as_of": as_of, "state": state, "reason": reason, "fail_streak": fs, "below_b_streak": bb, "sessions_in_core": sic, "promoted_on": po,
                              "dist_at_promo": _f(dap), "block": blk if isinstance(blk, dict) else (json.loads(blk) if isinstance(blk, str) else None)}
    return out


def write_today(conn, today: date, recs: list[dict]) -> int:
    with conn.cursor() as cur:
        cur.execute(f"delete from {TABLE} where as_of = %s", (today,))
        for r in recs:
            cur.execute(f"insert into {TABLE} (as_of, symbol, horizon, state, reason, criteria, tier, dist_pct, fail_streak, below_b_streak, sessions_in_core, promoted_on, dist_at_promo, block) "
                        "values (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
                        (today, r["symbol"], r["horizon"], r["state"], r.get("reason"), json.dumps(r.get("reasons") or []), r.get("tier"), r.get("dist_pct"), r.get("fail_streak", 0), r.get("below_b_streak", 0),
                         r.get("sessions_in_core", 0), r.get("promoted_on"), r.get("dist_at_promo"), json.dumps(r["block"]) if r.get("block") else None))
        cur.execute(f"delete from {TABLE} where as_of < %s", (today - timedelta(days=KEEP_DAYS),))
    conn.commit()
    return len(recs)


# ---------------------------------------------------------------------------------------------- the report
def _day(x) -> date | None:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def badge(d: dict, row: dict) -> dict:
    """The `triage` field a row carries."""
    b = {"state": d["state"], "reason": d.get("reason"), "reasons": d.get("reasons") or [], "distance_to_trigger_pct": d.get("dist_pct")}
    if d["state"] == "core":
        b.update({"promoted_on": str(d["promoted_on"]) if d.get("promoted_on") else None, "sessions_in_core": d.get("sessions_in_core"), "criteria_failing_sessions": d.get("fail_streak", 0), "held": bool(d.get("held"))})
    else:
        b.update({"missing": d.get("missing") or [], "blocked": d.get("block"), "badge": d.get("badge")})
    return b


def apply(conn, out: dict, m: str | None = None, prior: dict | None = None, persist: bool = True) -> dict:
    """Splits every horizon's WATCHLIST into Core (`watchlist`) and Background (`background`), adds `triage` to READY / Core / Background rows, `triage_events`, counts. `prior` and `persist=False` serve the tests.
    Never raises into the caller's report (the caller wraps it)."""
    m = m or mode()
    today = _day(out.get("as_of"))
    summ = {"mode": m, "horizons": {}}
    if m == "off" or today is None:
        return summ
    if prior is None:
        ensure_schema(conn)
        prior = read_prior(conn, today)
    recs: list[dict] = []
    for hn, h in (out.get("horizons") or {}).items():
        events: list[dict] = []
        core_rows, bg_rows = [], []
        weak_n = weak_would = weak_demoted = 0
        seen = set()
        for status, rows in (("ready", h.get("ready") or []), ("watchlist", h.get("watchlist") or [])):
            for r in rows:
                sym = r.get("symbol")
                seen.add(sym)
                d = decide(r, status, prior.get((sym, hn)), today)
                r["triage"] = badge(d, r)
                recs.append({"symbol": sym, "horizon": hn, "tier": r.get("tier"), **d})
                if status != "ready" and r.get("weak_conviction"):
                    weak_n += 1
                    weak_would += bool(d.get("would_be_core"))
                    weak_demoted += bool(d.get("event"))
                if d["event"]:
                    ev = {"symbol": sym, "horizon": hn, "as_of": str(today), **d["event"], "tier": r.get("tier"), "distance_to_trigger_pct": d["dist_pct"]}
                    events.append(ev)
                    log.info("SURGE|TRIAGE|%s|%s", "PROMOTE" if ev["kind"] == "promote" else "DEMOTE", json.dumps(ev, sort_keys=True, separators=(",", ":"), default=str))
                if status == "watchlist":
                    (core_rows if d["state"] == "core" else bg_rows).append(r)
        for r in (h.get("excluded") or []) + (h.get("skipped_exhausted") or []):      # a Core row that left for SKIPPED: the structural / exhaustion demotion is immediate
            sym = r.get("symbol")
            pr = prior.get((sym, hn))
            if sym in seen or not pr or pr.get("state") != "core":
                continue
            seen.add(sym)
            kind = r.get("exclusion_kind") or "exhausted"
            ev = {"symbol": sym, "horizon": hn, "as_of": str(today), "kind": "demote", "why": [r.get("exhaustion_excluded_reason") or kind], "previous": "core", "sessions_in_core": int(pr.get("sessions_in_core") or 0),
                  "to": "INVALIDATED" if kind == "invalidated" else f"SKIPPED: {kind.upper()}"}
            events.append(ev)
            log.info("SURGE|TRIAGE|DEMOTE|%s", json.dumps(ev, sort_keys=True, separators=(",", ":"), default=str))
        c = h.setdefault("counts", {})
        summ["horizons"][hn] = {"ready": len(h.get("ready") or []), "core": len(core_rows), "background": len(bg_rows), "promoted": sum(e["kind"] == "promote" for e in events), "demoted": sum(e["kind"] == "demote" for e in events),
                                "weak_background": weak_n, "weak_would_have_been_core": weak_would, "weak_demoted_from_core": weak_demoted,
                                "held": sum(1 for r in core_rows if r["triage"].get("held")), "by_reason": dict(Counter(r["triage"]["reason"] for r in core_rows)), "invalidated": (c.get("invalidated") or {}).get("rows", 0)}
        log.info("SURGE|TRIAGE|SUMMARY|%s", json.dumps({"h": hn, **summ["horizons"][hn]}, sort_keys=True, separators=(",", ":"), default=str))
        if m != "on":
            for r in core_rows + bg_rows:                                                  # shadow: the report is unchanged (the badge is dropped again)
                r.pop("triage", None)
            for r in h.get("ready") or []:
                r.pop("triage", None)
            continue
        cap = int(os.environ.get("SURGE_REPORT_MAX_ROWS", "100"))
        bg_rows.sort(key=lambda r: -(r.get("score") or 0))
        h["watchlist"], h["background"] = core_rows, bg_rows[:cap]
        c["watchlist"], c["background"] = len(core_rows), len(bg_rows)
        c["triage"] = summ["horizons"][hn]
        h["triage_events"] = events[:300]
        if isinstance(h.get("watch_groups"), dict):
            keep = {r["symbol"] for r in core_rows}
            h["watch_groups"] = {g: [s for s in syms if s in keep] for g, syms in h["watch_groups"].items()}
    if persist and conn is not None:
        write_today(conn, today, recs)
    if m == "on":
        out["triage"] = {"mode": m, "as_of": str(today), "tiers": {hn: {k: v for k, v in s.items() if k in ("ready", "core", "background", "promoted", "demoted", "held", "invalidated")} for hn, s in summ["horizons"].items()}}
    return summ

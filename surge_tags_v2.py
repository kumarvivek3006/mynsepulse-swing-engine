"""
surge_tags_v2.py — R-127 SETUP TAGS v2 (owner's file of 22 Dec 22:17 IST, second-agent review): SURGE_TAGS_V2 = off | shadow, DEFAULT OFF. SHADOW ONLY: nothing on a row moves.

The review's findings, confirmed in surge_taxonomy.py:
  - 89 % of live rows carried no setup tag. The breakout detector fires only on the breakout bar itself (DESKS_ON: `range(j, j + 1)`), so a stock that broke out yesterday, or is still coiling under its pivot, is untagged.
  - The pullback detector needs a touch of the 50-day EMA AND a 38.2-61.8 % Fibonacci retracement AND a reversal candle, while the live trigger works off the 20-day average: two definitions of one setup.
  - The pocket pivot fires on any up-day whose volume tops the biggest down-day of the last 10 sessions, wherever the stock is: about one bar in ten is noise.
  - The Spring counts any undercut-and-recover low, so a bounce inside a downtrend is a "spring".

v2 gives every setup a LIFECYCLE STATE (forming -> triggered -> active), one shared pullback definition, and location rules:
  breakout   forming   not broken out; close within 5 % under the 52-week high and the 20-session range within 12 % of its mean (a coil under the pivot): the pre-breakout WATCHLIST row.
             triggered the breakout bar is today: close over the prior 52-week high on more than 1.5x the 50-day volume.
             active    a breakout bar in the last 10 sessions on that volume and the close still within 3 % of (or above) its pivot.
  pullback   one definition, the 20-day EMA, in an uptrend (close over the 50-day average and the 50-day over the 200-day or the close over the 200-day): the 20-session high at least 4 % above the pullback low.
             forming   the last-3-session low touched the 20-day EMA (within 0.5 ATR) and the close is still under it.
             triggered the close is back over the 20-day EMA after such a touch, today an up-day.
             active    triggered within the last 5 sessions and still over the EMA.
             (no Fibonacci band, no reversal candle: those stay as the live taxonomy's extra confirmation, not the tag.)
  pocket pivot  the live detector AND location: close over the 200-day average AND (a base: the 40-session range within 25 % of its mean, or the last-3-session low within 1 ATR of the 20-day EMA or the 50-day average).
  spring     the context-qualified spring (surge_acc_v2.spring_context: base + volume + not-a-downtrend); triggered at age <= 3, active at age <= 10.
  event_gap, reversal (the 200-day reclaim) keep their live definitions (state triggered).
Every threshold is a stated design choice from the review, not fitted. Validation against the owner's hand-marked charts is PENDING (the list has not been supplied): the report says so.

shadow: per surfaced row, the live primary tag (surge_taxonomy, unchanged), the v2 tag and state go to swing.surge_tags_v2_shadow (as_of, symbol, horizon, status, tier, live_tag, v2_tag, v2_state, tags_all), and
`flush` logs the coverage % tagged live versus v2. Never raises into the report.
"""
from __future__ import annotations

import logging
import os

import numpy as np

import surge_taxonomy as TX
import surge_acc_v2 as AV2

log = logging.getLogger("surge.tagsv2")
_forced: str | None = None


def force(m: str | None) -> None:
    global _forced
    _forced = m


def mode(env=None) -> str:
    if _forced is not None:
        return _forced
    v = ((os.environ if env is None else env).get("SURGE_TAGS_V2", "off") or "off").strip().lower()
    if v not in ("off", "shadow"):
        log.error("SURGE_TAGS_V2=%r is not off|shadow; using off", v)
        return "off"
    return v


COIL_NEAR_PCT, COIL_RANGE = 0.05, 0.12
ACTIVE_BO_BARS, ACTIVE_BO_BAND = 10, 0.03
PULL_MIN_DEPTH, TOUCH_ATR, PULL_ACTIVE_BARS = 0.04, 0.25, 5
POCKET_BASE_RANGE, SPRING_TRIG, SPRING_ACTIVE = 0.25, 3, 10
ORDER = ("event_gap", "wyckoff_spring", "breakout", "pullback", "pocket_pivot", "reversal_stage1_to_2")
_STATE_RANK = {"triggered": 0, "active": 1, "forming": 2}


def _ok(*xs):
    return all(x is not None and np.isfinite(x) for x in xs)


def breakout_v2(b, j):
    ph_now = b.high52[j]
    for k in range(j, max(j - ACTIVE_BO_BARS, 1) - 1, -1):
        ph, rv = b.high52[k - 1], b.relvol[k]
        if _ok(ph, rv) and b.c[k] > ph and rv > TX.READY_VOL:
            if k == j:
                return "triggered", {"pivot": float(ph), "relvol": float(rv)}
            if b.c[j] >= ph * (1.0 - ACTIVE_BO_BAND):
                return "active", {"pivot": float(ph), "sessions_ago": j - k}
            return None
    if _ok(ph_now) and ph_now > 0 and b.c[j] <= ph_now and b.c[j] >= (1.0 - COIL_NEAR_PCT) * ph_now and j >= 20:
        seg_h, seg_l, seg_c = b.h[j - 19:j + 1], b.l[j - 19:j + 1], b.c[j - 19:j + 1]
        mean = float(np.mean(seg_c))
        if mean > 0 and (float(seg_h.max()) - float(seg_l.min())) / mean <= COIL_RANGE:
            return "forming", {"pivot": float(ph_now), "below_pct": round(100.0 * (1.0 - float(b.c[j]) / float(ph_now)), 2)}
    return None


def _reclaim(b, e20, k, atr):
    """A real dip and a reclaim on bar k: a close at or under the 20-day EMA in the 3 sessions before, a low within TOUCH_ATR x ATR of the EMA over the last 3 sessions, and today a close back over it on an up-day."""
    if not (_ok(e20[k]) and k >= 4):
        return False
    dipped = bool(np.any(b.c[k - 3:k] <= e20[k - 3:k]))
    touched = float(np.min(b.l[k - 2:k + 1])) <= float(e20[k]) + TOUCH_ATR * atr
    return bool(dipped and touched and b.c[k] >= e20[k] and b.c[k] > b.c[k - 1])


def pullback_v2(b, j):
    """One pullback definition on the 20-day EMA (the trigger's own average). A first version (touch within 0.5 ATR, no dip required) tagged 13 % of all stock-days TRIGGERED in the 22 Dec scan: any ordinary
    wobble over the EMA counted. This version needs a real dip (a close at or under the EMA in the last 3 sessions), a touch within 0.25 ATR and a depth of 4 % from the 20-session high."""
    if j < 210 or not _ok(b.atr14[j]):
        return None
    e20 = TX.ma(b, "ema20")
    s50, s200 = b.sma50, b.sma200
    if not (_ok(s50[j], s200[j], e20[j]) and b.c[j] > s50[j] and (s50[j] > s200[j] or b.c[j] > s200[j])):
        return None                                                                    # not an uptrend
    atr = float(b.atr14[j])
    hi20 = float(np.max(b.h[j - 19:j + 1]))
    lo3 = float(np.min(b.l[j - 2:j + 1]))
    if not (hi20 > 0 and (hi20 - lo3) / hi20 >= PULL_MIN_DEPTH):
        return None
    if b.c[j] < e20[j] and lo3 <= float(e20[j]) + TOUCH_ATR * atr:
        return "forming", {"ema20": round(float(e20[j]), 2)}
    if _reclaim(b, e20, j, atr):
        return "triggered", {"ema20": round(float(e20[j]), 2)}
    if b.c[j] >= e20[j]:
        for k in range(j - 1, j - PULL_ACTIVE_BARS - 1, -1):
            if _reclaim(b, e20, k, atr):
                return "active", {"ema20": round(float(e20[j]), 2), "sessions_ago": j - k}
    return None


def pocket_v2(b, j):
    p = TX.pocket_pivot(b, j)
    if p is None or j < 200 or not _ok(b.sma200[j], b.atr14[j]) or not b.c[j] >= b.sma200[j]:
        return None
    seg_h, seg_l, seg_c = b.h[j - 39:j + 1], b.l[j - 39:j + 1], b.c[j - 39:j + 1]
    mean = float(np.mean(seg_c))
    in_base = mean > 0 and (float(seg_h.max()) - float(seg_l.min())) / mean <= POCKET_BASE_RANGE
    lo3, atr = float(np.min(b.l[j - 2:j + 1])), float(b.atr14[j])
    e20, s50 = float(TX.ma(b, "ema20")[j]), float(b.sma50[j]) if _ok(b.sma50[j]) else float("nan")
    near_support = lo3 <= e20 + atr or (np.isfinite(s50) and lo3 <= s50 + atr)
    if in_base or near_support:
        return "triggered", {"in_base": bool(in_base), "near_support": bool(near_support), **p}
    return None


def spring_v2(b, j):
    if j < 260:
        return None
    age = AV2.spring_context(b, j)
    if age is None:
        return None
    return ("triggered" if age <= SPRING_TRIG else "active", {"spring_age": age}) if age <= SPRING_ACTIVE else None


def assess(b, j, stg=None, early=False, rs_pct=None) -> dict:
    """{live_tag, v2_tag, v2_state, tags_all{tag: state}} for bar j. The live tag is the taxonomy's primary under its own (unchanged) detectors."""
    if b is None or j is None or j < 60:
        return {"live_tag": None, "v2_tag": None, "v2_state": None, "tags_all": {}}
    if stg is None:
        stg, early = TX.stage(b, j)
    det = TX._detections(b, j, stg, early, rs_pct)
    live = next((t for t in TX.TAGS if t in det), None)
    found = {}
    for t in ("event_gap", "reversal_stage1_to_2"):
        if t in det:
            found[t] = "triggered"
    for t, fn in (("breakout", breakout_v2), ("pullback", pullback_v2), ("pocket_pivot", pocket_v2), ("wyckoff_spring", spring_v2)):
        try:
            r = fn(b, j)
        except Exception:                                                              # noqa: BLE001
            log.exception("SURGE|TAGSV2|%s detector failed", t)
            r = None
        if r is not None:
            found[t] = r[0]
    ranked = sorted(found, key=lambda t: (_STATE_RANK[found[t]], ORDER.index(t)))      # a triggered setup outranks an active one, an active one a forming one; ties by the live precedence
    top = ranked[0] if ranked else None
    return {"live_tag": live, "v2_tag": top, "v2_state": None if top is None else found[top], "tags_all": found}


_buf: list[dict] = []
DDL = """
create table if not exists surge_tags_v2_shadow (
  as_of date not null, symbol text not null, horizon text not null,
  status text, tier text, live_tag text, v2_tag text, v2_state text, tags_all text,
  created_at timestamptz default now(), primary key (as_of, symbol, horizon)
);
"""


def buffer(as_of, symbol, horizon, status, tier, res: dict) -> None:
    _buf.append({"as_of": str(as_of), "symbol": symbol, "horizon": horizon, "status": status, "tier": tier, "live_tag": res["live_tag"], "v2_tag": res["v2_tag"],
                 "v2_state": res["v2_state"], "tags_all": ",".join(f"{k}:{v}" for k, v in sorted(res["tags_all"].items()))})


def coverage(recs: list[dict]) -> dict:
    n = len(recs)
    if not n:
        return {"n": 0}
    out = {"n": n, "live_tagged_pct": round(100.0 * sum(1 for r in recs if r["live_tag"]) / n, 1), "v2_tagged_pct": round(100.0 * sum(1 for r in recs if r["v2_tag"]) / n, 1)}
    for st in ("forming", "triggered", "active"):
        out[f"v2_{st}_pct"] = round(100.0 * sum(1 for r in recs if r["v2_state"] == st) / n, 1)
    by = {}
    for r in recs:
        if r["v2_tag"]:
            by[r["v2_tag"]] = by.get(r["v2_tag"], 0) + 1
    out["v2_by_tag"] = by
    return out


def flush(conn) -> int:
    recs = list(_buf)
    _buf.clear()
    if not recs:
        return 0
    try:
        log.info("SURGE|TAGSV2|SHADOW|coverage %s", coverage(recs))
        with conn.cursor() as cur:
            cur.execute(DDL)
            cur.executemany("insert into surge_tags_v2_shadow (as_of, symbol, horizon, status, tier, live_tag, v2_tag, v2_state, tags_all) values "
                            "(%(as_of)s, %(symbol)s, %(horizon)s, %(status)s, %(tier)s, %(live_tag)s, %(v2_tag)s, %(v2_state)s, %(tags_all)s) "
                            "on conflict (as_of, symbol, horizon) do update set status=excluded.status, tier=excluded.tier, live_tag=excluded.live_tag, v2_tag=excluded.v2_tag, v2_state=excluded.v2_state, tags_all=excluded.tags_all", recs)
        conn.commit()
        return len(recs)
    except Exception:                                                                 # noqa: BLE001
        log.exception("SURGE|TAGSV2|flush failed (report unaffected)")
        try:
            conn.rollback()
        except Exception:                                                             # noqa: BLE001
            pass
        return 0

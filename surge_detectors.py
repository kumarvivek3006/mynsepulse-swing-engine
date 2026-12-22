"""
surge_detectors.py — R-131 PARALLEL SETUP DETECTORS (owner's file of 23 Dec 2026, 00:13 IST). A second path beside the 14-layer funnel, SHADOW ONLY: nothing here reaches a report row, a trade or an alert.

Each detector looks at one symbol on one closed bar and returns a CANDIDATE with its own entry order, stop, targets, holding period and exit rules, or None. No conviction score, no tier.
  SURGE_DET_BREAKOUT   off | shadow   medium, 120 sessions. ARMED FIRST: a base of 15+ sessions under a pivot, contracting; a buy-stop at pivot + 0.25 % placed BEFORE the break, valid 3 sessions.
  SURGE_DET_PULLBACK   off | shadow   short-medium, 60 sessions. Stage 2, a dip under the 20-day EMA reclaimed within 3 sessions; buy-stop at the reclaim day's high + 0.25 %, valid 2 sessions.
  SURGE_DET_SPRING     off | shadow   long, 250 sessions. Stage 1 or early Stage 2: an undercut of the 60-session low by at most 5 % and 1.5 ATR, reclaimed within 3 sessions on 1.5x volume. Order valid 5 sessions.
  SURGE_DET_POCKET_PIVOT off | shadow short, 60 sessions. Stage 2, within 3 % of the 52-week high or of the top of a base, volume over the biggest down-day of 10 sessions, close in the top quarter of the day. Valid 2 sessions.
  SURGE_DET_EVENT      off | shadow   short, 20 sessions. Gap over 4 % AND volume over 5x the 20-day average, close in the top half of the day. Valid 3 sessions; no fill more than 5 % over the gap-day close.
  `on` does not exist: a detector goes live only after it validates AND the owner orders it.
REPLAY RESULT (23 Dec, `research_21dec/r131_*`, handover R-131): read it before proposing any of these for live.

DECISIONS TAKEN WHERE THE ORDER LEAVES ROOM (each is a constant below or named here):
  * R:R floor: the order allows "raise T1 to entry + 1.5R or reject". T1 is RAISED, never rejected; `t1_basis` says so. With a base-low stop the measured move pays under 1R by construction (risk = base height + 1.5 ATR), so a
    breakout's T1 is nearly always the 1.5R floor.
  * T2 "entry + 3R or the 1.272 extension, whichever is lower": an extension at or under T1 is not a target, so 3R is used then.
  * Volume confirmation of a buy-stop cannot be known when the order fills. The candidate carries `volume_confirm_x`; the fill is recorded either way. The replay reports the fill-on-touch and close-confirmed versions apart.
  * Thresholds the order does not number (base depth, tightness, dry-up) are design values, not fitted: BASE_* below.
  * CONFIDENCE is an equal-weight mean of 0-100 features, `confidence_status: "provisional"`. IC-derived weights need the detector's own signal set (selection half, frozen, confirmed); it ranks within a detector only.
STORE  swing.surge_detector_signals (self-creating): one row per as_of, symbol, detector.   LOG  SURGE|DET|SUMMARY per run.
"""
from __future__ import annotations

import json
import logging
import os

import numpy as np

import surge_taxonomy as TX

log = logging.getLogger("surge.det")
DETECTORS = {"breakout": "SURGE_DET_BREAKOUT", "pullback": "SURGE_DET_PULLBACK", "spring": "SURGE_DET_SPRING", "pocket_pivot": "SURGE_DET_POCKET_PIVOT", "event": "SURGE_DET_EVENT"}
ENTRY_BUF = 0.0025
RR_FLOOR = 1.5
T2_R = 3.0
MIN_TURNOVER_CR = float(os.environ.get("SURGE_DET_MIN_TURNOVER_CR", "5"))
SPEC = {"breakout": {"natural_horizon": 120, "horizon": "medium", "order_valid": 3, "time_stop": 40, "stop_atr": 1.5}, "pullback": {"natural_horizon": 60, "horizon": "medium", "order_valid": 2, "time_stop": 30, "stop_atr": 0.75},
        "spring": {"natural_horizon": 250, "horizon": "long", "order_valid": 5, "time_stop": 60, "stop_atr": 1.0}, "pocket_pivot": {"natural_horizon": 60, "horizon": "near", "order_valid": 2, "time_stop": 30, "stop_atr": 0.5},
        "event": {"natural_horizon": 20, "horizon": "near", "order_valid": 3, "time_stop": 20, "stop_atr": 0.5}}
BASE_MIN, BASE_MAX, BASE_DEPTH, PIVOT_NEAR = 15, 120, 0.25, 0.03
ATR_CONTR_MAX, TIGHT_CLOSES, DRYUP_MAX = 1.0, 0.07, 1.0
SP_WIN, SP_RANGE, SP_UNDER, SP_ATR, SP_RECLAIM, SP_VOL, SP_SLOPE = 60, 0.30, 0.05, 1.5, 3, 1.5, -0.005       # base window and range as in SURGE_ACC_V2's spring context
PP_NEAR, PP_BASE_RANGE, PP_LOOK, PP_CLOSE_POS = 0.03, 0.20, 10, 0.75
EV_GAP, EV_VOL, EV_CLOSE_POS, EV_NOCHASE = 4.0, 5.0, 0.5, 0.05
PB_LEG, PB_RECLAIM, PB_FIB, PB_ATR = 20, 3, (0.38, 0.62), (1.5, 3.0)


def mode(name: str, env=None) -> str:
    key = DETECTORS[name]
    v = str((os.environ if env is None else env).get(key, "off") or "off").strip().lower()
    if v not in ("off", "shadow"):
        log.error("%s=%r is not off|shadow; using off", key, v)
        return "off"
    return v


def active(env=None) -> list[str]:
    return [n for n in DETECTORS if mode(n, env) == "shadow"]


def _fin(*xs) -> bool:
    return all(x is not None and np.isfinite(x) for x in xs)


def _score(x, lo, hi) -> float:
    return round(float(100.0 * min(1.0, max(0.0, (x - lo) / (hi - lo)))), 1)


def targets(entry: float, stop: float, structural: float | None, structural_name: str, ext: float | None, ext_name: str = "1.272 extension", t2_r: float = T2_R) -> dict:
    """T1 = the structural target when it pays at least 1.5R, else the 1.5R floor. T2 = the lower of 3R and the extension, when the extension is above T1."""
    r = entry - stop
    floor = entry + RR_FLOOR * r
    if structural is not None and structural >= floor:
        t1, basis = structural, structural_name
    else:
        t1, basis = floor, f"{RR_FLOOR:g}R floor ({structural_name} pays {(structural - entry) / r:.2f}R)" if structural is not None else f"{RR_FLOOR:g}R floor"
    t3 = entry + t2_r * r
    cands = [(t3, f"{t2_r:g}R")] + ([(ext, ext_name)] if ext is not None else [])
    above = [c for c in cands if c[0] > t1 * 1.001]
    t2, b2 = min(above) if above else (None, "none above T1: the trail carries")
    return {"t1": t1, "t1_basis": basis, "rr_t1": (t1 - entry) / r, "t2": t2, "t2_basis": b2}


def _candidate(name, b, j, entry, stop, tg, feats, fail_level, fail_rule, extra) -> dict | None:
    if not (0 < stop < entry):
        return None
    sp = SPEC[name]
    conf = round(float(np.mean(list(feats.values()))), 1)
    rd = lambda x: None if x is None else round(float(x), 2)                         # noqa: E731
    return {"detector_type": name, "natural_horizon": sp["natural_horizon"], "horizon": sp["horizon"], "arm_state": "ARMED", "arm_expiry": sp["order_valid"], "entry": rd(entry), "stop": rd(stop),
            "t1": rd(tg["t1"]), "t2": rd(tg["t2"]), "t1_basis": tg["t1_basis"], "t2_basis": tg["t2_basis"], "rr_t1": rd(tg["rr_t1"]), "risk_pct": rd(100.0 * (entry - stop) / entry), "confidence": conf,
            "confidence_status": "provisional", "confidence_breakdown": {k: {"score": v, "weight": round(1.0 / len(feats), 3)} for k, v in feats.items()},
            "exit_rules": {"stop": rd(stop), "t1": "sell half, stop to entry", "t2": "trail the rest", "time_stop_sessions": sp["time_stop"], "time_stop_if_below_r": 1.0, "failed_setup": fail_rule, "fail_level": rd(fail_level)},
            "volume_confirm_x": 1.5, "last_close": rd(b.c[j]), **extra}


def breakout(b, j: int, rs: float | None = None) -> dict | None:
    """ARMED under the pivot of a contracting base. Known at the close of bar j; the order is for the next 3 sessions."""
    if j < 252 or not _fin(b.atr14[j], b.vavg50[j], b.atr_contr20[j]) or not b.atr_contr20[j] < ATR_CONTR_MAX:
        return None
    c = float(b.c[j])
    a = j - BASE_MAX
    p = a + int(np.argmax(b.h[a:j + 1]))
    pivot, length = float(b.h[p]), j - p
    if length < BASE_MIN or not 0.0 <= 1.0 - c / pivot <= PIVOT_NEAR:
        return None
    base_low = float(np.min(b.l[p:j + 1]))
    depth = 1.0 - base_low / pivot
    last = b.c[j - 9:j + 1]
    tight = float((last.max() - last.min()) / last.mean())
    dry = float(np.mean(b.v[j - 9:j + 1]) / b.vavg50[j]) if b.vavg50[j] > 0 else np.inf
    if depth > BASE_DEPTH or tight > TIGHT_CLOSES or dry > DRYUP_MAX:
        return None
    st, _e = TX.stage(b, j)
    if st != 2:
        return None
    atr = float(b.atr14[j])
    entry, stop = pivot * (1.0 + ENTRY_BUF), base_low - SPEC["breakout"]["stop_atr"] * atr
    swing_lo = float(np.min(b.l[max(0, p - 120):p + 1]))
    ext = swing_lo + 1.272 * (pivot - swing_lo) if pivot > swing_lo else None
    if stop <= 0:
        return None
    tg = targets(entry, stop, pivot + (pivot - base_low), "measured move", ext)
    feats = {"base_length": _score(length, 15, 60), "base_depth": _score(-depth, -0.25, -0.05), "dry_up": _score(-dry, -1.0, -0.5), "tight_closes": _score(-tight, -0.07, -0.02), "pivot_proximity": _score(c / pivot, 0.97, 1.0)}
    if rs is not None and np.isfinite(rs):
        feats["rs_percentile"] = round(float(rs), 1)
    return _candidate("breakout", b, j, entry, stop, tg, feats, pivot, "close back inside the base (under the pivot)",
                      {"pivot": round(pivot, 2), "base_low": round(base_low, 2), "base_len": int(length), "base_depth_pct": round(100 * depth, 1), "dry_up_x": round(dry, 2)})


def pullback(b, j: int, rs: float | None = None) -> dict | None:
    """Reclaim of the 20-day EMA after a dip under it, in Stage 2 with aligned averages. Known at the close of the reclaim bar j."""
    if j < 252 or not _fin(b.atr14[j], b.sma50[j], b.sma200[j], b.vavg20[j]):
        return None
    e = b.ema20
    if not (b.c[j] > e[j] and b.c[j - 1] <= e[j - 1]):                               # the reclaim is today
        return None
    under = 0
    while under <= PB_RECLAIM and b.c[j - 1 - under] <= e[j - 1 - under]:
        under += 1
    if under > PB_RECLAIM or not (b.sma50[j] > b.sma200[j] and b.c[j] > b.sma50[j]):
        return None
    pk = j - PB_LEG + int(np.argmax(b.h[j - PB_LEG:j]))
    hi = float(b.h[pk])
    lo = float(np.min(b.l[pk:j + 1]))
    sw = float(np.min(b.l[max(0, pk - 60):pk + 1]))
    atr = float(b.atr14[j])
    retr = (hi - lo) / (hi - sw) if hi > sw else np.nan
    datr = (hi - lo) / atr
    if not (np.isfinite(retr) and (PB_FIB[0] <= retr <= PB_FIB[1] or PB_ATR[0] <= datr <= PB_ATR[1])):
        return None
    st, _e = TX.stage(b, j)
    if st != 2:
        return None
    entry, stop = float(b.h[j]) * (1.0 + ENTRY_BUF), lo - SPEC["pullback"]["stop_atr"] * atr
    if stop <= 0:
        return None
    tg = targets(entry, stop, hi, "prior swing high", sw + 1.272 * (hi - sw))
    vr = float(b.v[j] / b.vavg20[j]) if b.vavg20[j] > 0 else 0.0
    rsi_lo = float(np.nanmin(b.rsi14[j - 3:j + 1]))
    feats = {"depth": _score(-abs(retr - 0.5), -0.3, 0.0), "reclaim_volume": _score(vr, 0.7, 2.0), "rsi_reset": 100.0 if 40 <= rsi_lo <= 55 else _score(-min(abs(rsi_lo - 40), abs(rsi_lo - 55)), -15, 0),
             "ma_stack": 100.0 if b.ema20[j] > b.sma50[j] > b.sma150[j] > b.sma200[j] else 50.0}
    if rs is not None and np.isfinite(rs):
        feats["rs_percentile"] = round(float(rs), 1)
    return _candidate("pullback", b, j, entry, stop, tg, feats, None, "close under the 20-day EMA",
                      {"swing_high": round(hi, 2), "pullback_low": round(lo, 2), "retracement_pct": round(100 * retr, 1), "depth_atr": round(datr, 2), "reclaim_volume_x": round(vr, 2), "sessions_under_ema": int(under)})


def spring(b, j: int, rs: float | None = None) -> dict | None:
    """The reclaim bar of a shallow undercut of the 60-session low, in Stage 1 or early Stage 2. The one detector that accepts Stage 1: the spring is the Stage 1 to 2 transition."""
    if j < 252 or not _fin(b.atr14[j], b.sma200[j], b.sma200[j - 20], b.vavg20[j]) or not (b.vavg20[j] > 0 and b.v[j] > SP_VOL * b.vavg20[j]):
        return None
    if not b.sma200[j] / b.sma200[j - 20] - 1.0 >= SP_SLOPE:
        return None
    for k in range(j, j - SP_RECLAIM - 1, -1):                                       # k = the first bar under the old low; the reclaim is j, at most 3 sessions later
        h, l, cl = b.h[k - SP_WIN:k], b.l[k - SP_WIN:k], b.c[k - SP_WIN:k]
        sup = float(l.min())
        if not (b.l[k] < sup and b.c[j] > sup and all(b.c[m] <= sup for m in range(k, j))):
            continue
        low, top, atr = float(np.min(b.l[k:j + 1])), float(h.max()), float(b.atr14[k])
        depth = 1.0 - low / sup
        if (top - sup) / float(cl.mean()) > SP_RANGE or depth > SP_UNDER or sup - low > SP_ATR * atr:
            continue
        st, early = TX.stage(b, j)
        if not (st == 1 or (st == 2 and early)):
            return None
        entry, stop = float(b.h[j]) * (1.0 + ENTRY_BUF), low - SPEC["spring"]["stop_atr"] * float(b.atr14[j])
        if stop <= 0:
            return None
        vr = float(b.v[j] / b.vavg20[j])
        feats = {"undercut_depth": _score(-depth, -0.05, 0.0), "reclaim_volume": _score(vr, 1.5, 3.0), "time_to_reclaim": _score(-(j - k), -3, 0), "base_tightness": _score(-(top - sup) / float(cl.mean()), -0.30, -0.10)}
        if rs is not None and np.isfinite(rs):
            feats["rs_percentile"] = round(float(rs), 1)
        return _candidate("spring", b, j, entry, stop, targets(entry, stop, top, "base top", top + (top - sup), "measured move", 2.0), feats, low, "close under the spring low",
                          {"spring_low": round(low, 2), "support": round(sup, 2), "base_top": round(top, 2), "undercut_pct": round(100 * depth, 2), "undercut_atr": round((sup - low) / atr, 2), "reclaim_volume_x": round(vr, 2), "stage": st})
    return None


def pocket_pivot(b, j: int, rs: float | None = None) -> dict | None:
    """Volume over the biggest down-day of 10 sessions on an up-day, closing in the top quarter of the range (CLV over +0.50), at the 52-week high or the top of a base, in Stage 2."""
    if j < 252 or not _fin(b.atr14[j], b.high52[j], b.sma50[j]) or not (b.c[j] > b.c[j - 1] and b.close_pos[j] > PP_CLOSE_POS):
        return None
    c = float(b.c[j])
    top40, lo40 = float(np.max(b.h[j - 39:j + 1])), float(np.min(b.l[j - 39:j + 1]))
    d52, dtop = 1.0 - c / float(b.high52[j]), 1.0 - c / top40
    in_base = (top40 - lo40) / float(np.mean(b.c[j - 39:j + 1])) <= PP_BASE_RANGE
    if not (d52 <= PP_NEAR or (in_base and dtop <= PP_NEAR)):
        return None
    ks = np.arange(j - PP_LOOK, j)
    down = ks[b.c[ks] < b.c[ks - 1]]
    if not len(down) or not b.v[j] > float(np.max(b.v[down])) or not (c > float(np.mean(b.c[j - 9:j + 1])) or c > b.sma50[j]):
        return None
    st, _e = TX.stage(b, j)
    if st != 2:
        return None
    entry, stop = float(b.h[j]) * (1.0 + ENTRY_BUF), float(b.l[j]) - SPEC["pocket_pivot"]["stop_atr"] * float(b.atr14[j])
    vx = float(b.v[j] / np.max(b.v[down]))
    feats = {"location": _score(-min(d52, dtop), -0.03, 0.0), "volume_ratio": _score(vx, 1.0, 2.5), "close_position": _score(b.close_pos[j], 0.75, 1.0), "trend": 100.0 if b.ema20[j] > b.sma50[j] > b.sma200[j] else 50.0}
    if rs is not None and np.isfinite(rs):
        feats["rs_percentile"] = round(float(rs), 1)
    return _candidate("pocket_pivot", b, j, entry, stop, targets(entry, stop, top40 + (top40 - lo40), "base top plus base height", lo40 + 1.618 * (top40 - lo40), "1.618 extension"), feats, float(b.l[j]), "close under the pocket-pivot day's low",
                      {"location": "52-week high" if d52 <= PP_NEAR else "base top", "volume_over_down_day_x": round(vx, 2), "clv": round(2 * float(b.close_pos[j]) - 1, 2)})


def event(b, j: int, rs: float | None = None) -> dict | None:
    """The gap day itself: gap AND volume, both required. An earnings tag is a bonus the caller may add; it never qualifies a day on its own."""
    if j < 60 or not _fin(b.atr14[j], b.gap_pct[j], b.vavg20[j]) or not (b.gap_pct[j] > EV_GAP and b.vavg20[j] > 0 and b.v[j] > EV_VOL * b.vavg20[j] and b.close_pos[j] >= EV_CLOSE_POS):
        return None
    entry, stop, atr = float(b.h[j]) * (1.0 + ENTRY_BUF), float(b.l[j]) - SPEC["event"]["stop_atr"] * float(b.atr14[j]), float(b.atr14[j])
    from surge_l11 import resistances
    res = resistances(b, j, entry, atr)
    vr = float(b.v[j] / b.vavg20[j])
    feats = {"gap_size": _score(b.gap_pct[j], 4, 12), "volume_ratio": _score(vr, 5, 15), "close_position": _score(b.close_pos[j], 0.5, 1.0)}
    tg = targets(entry, stop, res[0][0] if res else None, res[0][1] if res else "no resistance above", None)
    tg.update(t2=None, t2_basis="none: half trails the 10-day EMA")
    c = _candidate("event", b, j, entry, stop, tg, feats, float(b.l[j]), "close under the gap day's low",
                   {"gap_pct": round(float(b.gap_pct[j]), 2), "volume_x": round(vr, 1), "max_fill": round(float(b.c[j]) * (1.0 + EV_NOCHASE), 2)})
    if c is not None:
        c["exit_rules"]["t2"] = "trail half on closes under the 10-day EMA"
    return c


FN = {"breakout": breakout, "pullback": pullback, "spring": spring, "pocket_pivot": pocket_pivot, "event": event}
DDL = """
create table if not exists surge_detector_signals (
  as_of date not null, symbol text not null, detector_type text not null, natural_horizon int, arm_state text, arm_expiry int,
  entry real, stop real, t1 real, t2 real, risk_pct real, rr_t1 real, confidence real, sector text, regime text, detail jsonb,
  created_at timestamptz default now(), primary key (as_of, symbol, detector_type)
);
alter table surge_detector_signals enable row level security;
"""


def scan(ctx, i: int, names: list[str]) -> list[dict]:
    """Every candidate of the named detectors on panel day i. A symbol whose own last bar is not day i is skipped (stale), as is one under the liquidity floor."""
    P, out = ctx.panels, []
    day = np.datetime64(P.cal[i].date(), "D")
    for s in P.close.columns:
        if s in ctx.quarantined:
            continue
        try:
            b, j = ctx.bars(s), ctx.bi(s, i)
            if b is None or j is None or b.date[j] != day or not (b.turnover20_cr[j] >= MIN_TURNOVER_CR):
                continue
            rs = float(P.rs_pct[s].iloc[i]) if s in P.rs_pct.columns else None
            for n in names:
                c = FN[n](b, j, rs)
                if c is not None:
                    out.append({"as_of": str(P.cal[i].date()), "symbol": s, "sector": P.sector_of.get(s), **c})
        except Exception:                                                                 # noqa: BLE001
            log.exception("SURGE|DET|ERROR|%s", s)
    return out


def run_shadow(ctx, conn, regime: str | None = None) -> int:
    """Scan the last day and store the candidates. Never raises into the report."""
    names = active()
    if not names:
        return 0
    try:
        recs = scan(ctx, len(ctx.panels.cal) - 1, names)
        cols = ("as_of", "symbol", "detector_type", "natural_horizon", "arm_state", "arm_expiry", "entry", "stop", "t1", "t2", "risk_pct", "rr_t1", "confidence", "sector", "regime")
        with conn.cursor() as cur:
            cur.execute(DDL)
            if recs:
                cur.execute("delete from surge_detector_signals where as_of = %s and detector_type = any(%s)", (recs[0]["as_of"], names))      # a re-run of the day replaces the day
                cur.executemany(f"insert into surge_detector_signals ({', '.join(cols)}, detail) values ({', '.join('%(' + c + ')s' for c in cols)}, %(detail)s::jsonb)",
                                [{**{c: r.get(c) for c in cols}, "regime": regime, "detail": json.dumps({k: v for k, v in r.items() if k not in cols}, default=str)} for r in recs])
        conn.commit()
        log.info("SURGE|DET|SUMMARY|%s", json.dumps({"as_of": recs[0]["as_of"] if recs else None, "detectors": names, "n": {n: sum(1 for r in recs if r["detector_type"] == n) for n in names}}, sort_keys=True))
        return len(recs)
    except Exception:                                                                     # noqa: BLE001
        log.exception("SURGE|DET|ERROR (the report is unaffected)")
        try:
            conn.rollback()
        except Exception:                                                                 # noqa: BLE001
            pass
        return 0


def read_signals(conn, days: int = 1) -> dict:
    """The stored candidates of the latest `days` report days, best confidence first within each detector. A missing table (never switched on) is an empty answer, not an error."""
    out = {"detectors": {n: mode(n) for n in DETECTORS}, "validated": [], "as_of": None, "signals": []}
    with conn.cursor() as cur:
        cur.execute("select to_regclass('surge_detector_signals')")
        if cur.fetchone()[0] is None:
            return out
        cols = ("as_of", "symbol", "detector_type", "natural_horizon", "arm_state", "arm_expiry", "entry", "stop", "t1", "t2", "risk_pct", "rr_t1", "confidence", "sector", "detail")
        cur.execute(f"select {', '.join(cols)} from surge_detector_signals where as_of in (select distinct as_of from surge_detector_signals order by as_of desc limit %s) "
                    "order by as_of desc, detector_type, confidence desc nulls last, symbol", (max(1, min(int(days), 10)),))
        for r in cur.fetchall():
            d = dict(zip(cols, r))
            det = d.pop("detail")
            out["signals"].append({**(json.loads(det) if isinstance(det, str) else det or {}), **d, "as_of": str(d["as_of"])})
    out["as_of"] = out["signals"][0]["as_of"] if out["signals"] else None
    return out

"""R-163 (owner, 23 Dec 2026 23:00 IST): the UNIFIED Surge engine. "Combine everything from SWING desk to surge and follow the remediation on surge desk only.
SWING desk continues operating as is." Switch SURGE_UNIFIED = off | on (default off: the setup v2 engine exactly as before, byte for byte).

What `on` changes, on the Surge Desk only (surge_report.py, the Swing Desk, is not imported for writing and not changed):
  1. Pivots count equal highs / lows (flat tops, double tops) - pivot_detector.pivots(plateau=True).                                       audit R3
  2. Targets come ONLY from real structure: confirmed swing highs, the 52-week high, the setup's own structural target (measured move of a real
     base or leg, a prior swing high) and, for T2 only, the 1.272 extension of the setup's own swing leg. No R-multiple floor, no fixed-window Fib.
     With nothing above the entry the row is "open air: no fixed target, trail" and R:R is not applicable (never manufactured).            audit T1-T5
  3. The R:R minimum is a real filter: applied to a structural T1 only.                                                                      audit T4
  4. Three-tier decision tree (tiers()): Tier 0 hard gates never compensated; Tier 1 core, 3 of 4 must pass; Tier 2 tilts move conviction
     and never reject. Regime is a tilt and RSI a warning (owner's answer, 23 Dec 23:0x IST).                                               audit Section 4
  5. Conviction = the IC-derived composite (R-123 STRICT: near rs 52.5 / price action 47.5; medium rs 55.6 / price action 32.5 /
     accumulation 11.9) plus capped tilts; the bottom third of the day's rows is flagged WEAK (shown, never removed: sizing is the user's).  edge review B
  6. Earnings information: SUE decile point-in-time (sue_desk.pit_deciles rule) - D10 within 60 sessions is a tilt and a tag, D1 a Tier-0 avoid. edge review A
Every constant below is a design value, documented in the handover (R-163); none is fitted.
"""
from __future__ import annotations

import os

import numpy as np

from .definitions import fin, extension

SWITCH = "SURGE_UNIFIED"
STRUCT_BUFFER_ATR = 0.25            # under the structural low (the Swing Desk's Layer 13 buffer)
VALIDATED_EXTRA_ATR = 1.0           # the validated wider stop (R-94, +0.112R), applied to Swing-family rows, whose evidence it is
MAX_RISK_PCT = {"near": float(os.environ.get("SURGE_U_MAX_RISK_NEAR", "10")), "medium": float(os.environ.get("SURGE_U_MAX_RISK_MEDIUM", "12")),
                "long": float(os.environ.get("SURGE_U_MAX_RISK_LONG", "15"))}
MIN_GAP_ATR = 0.25                  # a level closer than this above the entry is not a target
T2_MIN_GAP_R = 0.5                  # T2 at least this many R above T1
CORE_NEED = 3                       # Tier 1: 3 of 4
RS_CORE = 70.0                      # Tier 1 relative-strength percentile
TILT_CAP = 15.0
WEIGHTS = {"near": {"rs": 52.5, "price_action": 47.5}, "medium": {"rs": 55.6, "price_action": 32.5, "accumulation": 11.9},
           "long": {"rs": 27.2, "technical": 40.1, "price_action": 32.8}}
SUE_WINDOW_SESSIONS = 60
TARGETS_SWITCH = "SURGE_U_TARGETS"   # R-165 (owner, 24 Dec 00:37-00:53 IST): off | v2. v2: a projection (measured move) is a reference target, never an R:R gate
PROJECTION_WORDS = ("measured move", "extension")


def on(env=None) -> bool:
    return ((os.environ if env is None else env).get(SWITCH, "off") or "off").strip().lower() == "on"


def bucket(sessions: int | None) -> str:
    h = int(sessions or 60)
    return "near" if h <= 60 else ("medium" if h <= 130 else "long")


# ---------------------------------------------------------------------------------------------- structure
def high52(b, t: int) -> float | None:
    lo = max(0, t - 251)
    v = float(np.max(b.h[lo:t + 1])) if t >= 0 else None
    return v if v is not None and np.isfinite(v) else None


def structural_levels(b, P, t: int, entry: float, own: list[tuple[float, str]] | None = None) -> list[tuple[float, str]]:
    """Every real level above entry + 0.25 ATR, ascending, one per price: confirmed swing highs (plateau-aware), the 52-week high, and the setup's own structural targets."""
    atr = float(b.atr14[t]) if fin(b.atr14[t]) else 0.0
    floor = entry + MIN_GAP_ATR * atr
    pool = [(float(b.h[k]), f"swing high {np.datetime_as_string(b.date[k], unit='D')}") for k in P.usable("swing", "high", t) if b.h[k] > floor]
    h = high52(b, t)
    if h is not None and h > floor:
        pool.append((h, "52-week high"))
    for p, lbl in (own or []):
        if p is not None and fin(p) and p > floor:
            pool.append((float(p), lbl))
    pool.sort(key=lambda x: x[0])
    out: list[tuple[float, str]] = []
    for p, lbl in pool:
        if not out or p > out[-1][0] * 1.001:
            out.append((round(p, 2), lbl))
    return out



# ---------------------------------------------------------------------------------------------- R-165 targets: supply vs projection
def targets_v2(env=None) -> bool:
    """R-165 (owner, 24 Dec 2026 00:37 IST: "if stock is trending upward like URBANCO, T1 is < 1.0R and has potential to go beyond the all-time high. How are
    we going to catch those moves if we reject such setups on R:R?"). v2: only real SUPPLY (confirmed swing highs, the 52-week high) can reject a row on R:R.
    A PROJECTION (the measured move of a real base, an extension) is a reference target: shown, never a reason to reject. Off = R-163 exactly."""
    return ((os.environ if env is None else env).get(TARGETS_SWITCH, "off") or "off").strip().lower() == "v2"


BO_PULLBACK_SWITCH = "SURGE_BO_PULLBACK"     # R-187 (audit F2, owner approved 25 Dec 2026 04:10 IST): off | v2 - breakouts read oldest first
WYCKOFF_STOP_SWITCH = "SURGE_WYCKOFF_STOP"   # R-187 (audit F4, owner approved 25 Dec 2026 04:10 IST): off | lps - the stop under the last point of support


def bo_pullback_oldest_first(env=None) -> bool:
    """SURGE_BO_PULLBACK=v2: bo_pullback reads breakouts oldest first. After a real breakout the base rule can also accept a window that contains the breakout bar
    itself; reading newest first can stop on that false breakout. off = the newest-first loop exactly."""
    return ((os.environ if env is None else env).get(BO_PULLBACK_SWITCH, "off") or "off").strip().lower() == "v2"


def wyckoff_lps_stop(env=None) -> bool:
    """SURGE_WYCKOFF_STOP=lps: the Wyckoff stop goes under the last point of support (the setup bar's low) - 1 ATR instead of the spring - 1 ATR (median risk 17 %,
    60 % of armed setups rejected as stop too far). The LPS low is always above the spring (a break of the spring voids the setup), so it is always the tighter stop.
    off = spring - 1 ATR exactly."""
    return ((os.environ if env is None else env).get(WYCKOFF_STOP_SWITCH, "off") or "off").strip().lower() == "lps"


SETUP_FIX_SWITCH = "SURGE_SETUP_FIX"         # R-190 (owner approved 25 Dec 2026 16:56 IST): a comma list of setup names (or ALL) that run their R-188 / R-189 fix
SETUP_FIX_NAMES = ("BO_PULLBACK", "BO_FVG", "BOS_RETEST", "ORDER_BLOCK", "WYCKOFF_ACC", "LIQUIDITY_SWEEP", "PULLBACK", "SW_BASE_BREAKOUT")


def fix_on(name: str, env=None) -> bool:
    """SURGE_SETUP_FIX: unset / empty = every setup exactly as before R-190. Names from SETUP_FIX_NAMES, comma separated, or ALL."""
    raw = (os.environ if env is None else env).get(SETUP_FIX_SWITCH, "") or ""
    items = {x.strip().upper() for x in raw.split(",") if x.strip()}
    return "ALL" in items or name.upper() in items


PULLBACK_ZONE_SWITCH = "SURGE_PULLBACK_ZONE"   # R-165 (owner, 24 Dec 2026 00:47-00:53 IST): off | on - the support-zone pullback (pullback.evaluate_zone)


def pullback_zone_mode(env=None) -> str:
    """off | on (R-165 as shipped) | v2 (R-166: pivot R1-R3 / S3 as supports, touched-and-held test, rejection candle with a confirming next candle)."""
    v = ((os.environ if env is None else env).get(PULLBACK_ZONE_SWITCH, "off") or "off").strip().lower()
    return v if v in ("on", "v2") else "off"


def pullback_zone_on(env=None) -> bool:
    return pullback_zone_mode(env) != "off"


def is_projection(label: str | None) -> bool:
    return any(w in (label or "").lower() for w in PROJECTION_WORDS)


ORGANIC_SWITCH = "SURGE_U_ORGANIC"             # R-203 (owner, 29 Dec 2026 10:41 IST): off | on - open-air targets from the setup's own structure, never from R
ZONE_ATR = 0.5                                 # two levels closer than this are one zone (the engine's own touch tolerance)
LEG_FRACTIONS = ((0.6, "60 % measured move"), (1.0, "measured move"), (1.618, "1.618 measured move"))      # 60 %: Bulkowski's measure rule for a second leg up


def organic_on(env=None) -> bool:
    return targets_v2(env) and ((os.environ if env is None else env).get(ORGANIC_SWITCH, "off") or "off").strip().lower() == "on"


def zone_gap(b, t: int) -> float | None:
    """The T1 -> T2 spacing under R-203: half an ATR (one zone), replacing 0.5R. None = the R-165 rule."""
    return ZONE_ATR * float(b.atr14[t]) if organic_on() and fin(b.atr14[t]) else None


def leg_moves(b, t: int, leg: tuple | None) -> list[tuple[float, str]]:
    """The setup's first leg L -> H projected from the pullback low C (the lowest low after H). Nothing when there is no real leg or pullback: never invented."""
    if not leg or leg[0] is None or leg[1] is None or not fin(leg[0], leg[1]) or leg[1] <= leg[0]:
        return []
    L, H = float(leg[0]), float(leg[1])
    ks = [k for k in range(max(0, t - 120), t + 1) if abs(float(b.h[k]) - H) <= 1e-4 * H]
    if not ks or ks[-1] >= t:
        return []
    C = float(np.min(b.l[ks[-1] + 1:t + 1]))
    if not L < C < H:
        return []
    return [(C + f * (H - L), f"{n} of the {L:.2f}-{H:.2f} leg from the pullback low {C:.2f}") for f, n in LEG_FRACTIONS]


def chart_levels(b, P, t: int) -> list[tuple[float, str]]:
    """What a chart shows above a stock with no supply: the top of its rising channel (the line through the last two rising swing lows, drawn parallel through the
    highest high since) and the monthly Fibonacci pivots R1-R3 of the previous completed month."""
    out = []
    lows = [int(k) for k in P.usable("swing", "low", t) if k > t - 150]
    if len(lows) >= 2 and b.l[lows[-1]] > b.l[lows[-2]]:
        a, z = lows[-2], lows[-1]
        m = float(b.l[z] - b.l[a]) / (z - a)
        off = max(float(b.h[k]) - (float(b.l[a]) + m * (k - a)) for k in range(a, t + 1))
        out.append((float(b.l[a]) + m * (t - a) + off, "top of the rising channel"))
    from .pullback import fib_pivots
    fp = fib_pivots(b, t, "month", True)
    if fp:
        out += [(float(fp[r]), f"monthly pivot {r}") for r in ("R1", "R2", "R3")]
    return [(p, l) for p, l in out if fin(p)]


def target_pools(b, P, t: int, entry: float, own: list[tuple[float, str]] | None = None, base_mm: bool = True, leg: tuple | None = None):
    """(supply pool, projection pool or None). Off: (structural_levels(... own), None), byte for byte the R-163 call. v2: the setup's own projection targets
    leave the supply pool; the measured move of the stock's real base (find_base, audit R1/R2) is added to the projections for every setup."""
    own = list(own or [])
    if not targets_v2():
        return structural_levels(b, P, t, entry, own), None
    sup = [(p, l) for p, l in own if not is_projection(l)]
    prj = [(p, f"{l} (projection)") for p, l in own if is_projection(l) and p is not None and fin(p)]
    if base_mm:
        try:
            fb = find_base(b, P, t)
        except Exception:                                                                # a base that cannot be read adds nothing; never invented
            fb = None
        if fb and fin(fb.get("measured_move")):
            prj.append((float(fb["measured_move"]), f"measured move of the base {fb['pivot']:.2f} + {fb['pivot'] - fb['base_low']:.2f} (projection)"))
    atr = float(b.atr14[t]) if fin(b.atr14[t]) else 0.0
    floor = entry + MIN_GAP_ATR * atr
    if organic_on():
        seen: dict = {}
        for p, l in prj:                                                                 # the same base read twice (the setup's own and find_base) is one reason: keep the detailed one
            k = round(float(p), 2)
            if k not in seen or len(l) > len(seen[k]):
                seen[k] = l
        prj = [(k, l.replace(" (projection)", "")) for k, l in seen.items()]
                                                                                         # R-203: the setup's own leg, then the chart levels beyond (or alone when there is nothing else)
        prj += leg_moves(b, t, leg)
        top = max((p for p, _l in prj if p > floor), default=floor)
        prj += [(p, l) for p, l in chart_levels(b, P, t) if p > top]
        z: list[tuple[float, str]] = []
        for p, l in sorted((float(p), l) for p, l in prj if p > floor):
            if z and p < z[-1][0] + ZONE_ATR * atr:
                z[-1] = (z[-1][0], f"{z[-1][1]} + {l}")                                  # one zone: the nearer price stands, both reasons are named
            else:
                z.append((round(p, 2), l))
        return structural_levels(b, P, t, entry, sup), z
    prj = sorted({round(float(p), 2): l for p, l in sorted(prj, key=lambda x: -x[0]) if p > floor}.items())
    out: list[tuple[float, str]] = []
    for p, l in prj:
        if not out or p > out[-1][0] * 1.001:
            out.append((p, l))
    return structural_levels(b, P, t, entry, sup), out

def levels(entry: float, stop: float, horizon_sessions: int, min_rr: float | None, pool: list[tuple[float, str]], leg: tuple | None = None,
           proj: list[tuple[float, str]] | None = None, gap: float | None = None) -> dict:
    """Entry / stop / targets from structure only. Returns reject (bad_levels | risk_over_limit_structure_too_far | rr_below_min_structural) or the levels.
    T1 = the first real level above the entry; T2 = the next one at least 0.5R above T1, else the 1.272 extension of the setup's own swing leg (L, H) when it lies above T1."""
    R = entry - stop
    if not (fin(entry, stop) and R > 0):
        return {"reject": "bad_levels"}
    risk = 100.0 * R / entry
    hb = bucket(horizon_sessions)
    base = {"risk_pct": round(risk, 3), "max_risk_pct": MAX_RISK_PCT[hb]}
    if risk > MAX_RISK_PCT[hb]:
        return {**base, "reject": "risk_over_limit_structure_too_far"}
    if proj is not None:                                                                 # R-165 (SURGE_U_TARGETS=v2)
        return _levels_v2(entry, R, base, min_rr, pool, proj, leg, gap)
    if not pool:
        return {**base, "t1": None, "t1_rule": "open air: no structural level above, trail only", "t2": None, "t2_rule": None, "rr": None, "open_air": True}
    t1, t1_rule = pool[0]
    rr = (t1 - entry) / R
    if min_rr is not None and rr < min_rr:
        return {**base, "reject": "rr_below_min_structural", "rr": round(rr, 3), "t1": round(t1, 4), "t1_rule": t1_rule}
    t2, t2_rule = None, None
    for p, lbl in pool[1:]:
        if p >= t1 + T2_MIN_GAP_R * R:
            t2, t2_rule = p, lbl
            break
    if t2 is None and leg is not None and leg[0] is not None and leg[1] is not None and leg[1] > leg[0]:
        x = extension(float(leg[0]), float(leg[1]), 1.272)
        if x >= t1 + T2_MIN_GAP_R * R:
            t2, t2_rule = x, "1.272 extension of the setup's swing leg"
    return {**base, "t1": round(t1, 4), "t1_rule": t1_rule, "t2": None if t2 is None else round(t2, 4), "t2_rule": t2_rule, "rr": round(rr, 3), "open_air": False}



def _levels_v2(entry: float, R: float, base: dict, min_rr: float | None, pool: list, proj: list, leg: tuple | None, gap: float | None = None) -> dict:
    """R-165. Supply decides the R:R gate; projections never reject.
    Supply above: T1 = the first supply level, min_rr applies to it; T2 = the next supply or projection at least 0.5R above T1, else the 1.272 extension.
    No supply above (open air): T1 = the nearest projection, labelled a reference (no gate, R:R shown for information); T2 = the next projection 0.5R above it,
    else the 1.272 extension; with no projection either, open air: trail only. The exit is the ladder in every case (no partials), so a run is never capped."""
    def t2_after(t1: float, cands: list) -> tuple:
        for p, lbl in sorted(cands):
            if p >= t1 + (T2_MIN_GAP_R * R if gap is None else gap):
                return p, lbl
        if leg is not None and leg[0] is not None and leg[1] is not None and leg[1] > leg[0]:
            x = extension(float(leg[0]), float(leg[1]), 1.272)
            if x >= t1 + (T2_MIN_GAP_R * R if gap is None else gap):
                return x, "1.272 extension of the setup's swing leg (projection)"
        return None, None
    if pool:
        t1, t1_rule = pool[0]
        rr = (t1 - entry) / R
        if min_rr is not None and rr < min_rr:
            return {**base, "reject": "rr_below_min_structural", "rr": round(rr, 3), "t1": round(t1, 4), "t1_rule": t1_rule}
        t2, t2_rule = t2_after(t1, list(pool[1:]) + list(proj))
        return {**base, "t1": round(t1, 4), "t1_rule": t1_rule, "t2": None if t2 is None else round(t2, 4), "t2_rule": t2_rule, "rr": round(rr, 3), "open_air": False,
                "targets": "v2"}
    if proj:
        t1, lbl = proj[0]
        t2, t2_rule = t2_after(t1, list(proj[1:]))
        return {**base, "t1": round(t1, 4), "t1_rule": f"open air: {lbl}, a reference target, not a gate; trail with the ladder", "t2": None if t2 is None else round(t2, 4),
                "t2_rule": t2_rule, "rr": round((t1 - entry) / R, 3), "open_air": True, "t1_projection": True, "targets": "v2"}
    return {**base, "t1": None, "t1_rule": "open air: no structural level or projection above, trail only", "t2": None, "t2_rule": None, "rr": None, "open_air": True,
            "targets": "v2"}

def find_base(b, P, t: int, max_depth: float = 0.35, min_len: int = 10, max_len: int = 120, broken_within: int = 5) -> dict | None:
    """A base from real swing points (audit R1): the pivot is a confirmed swing high; the base is the range from it to today (intact) or to the breakout bar.
    Intact: no close above the pivot since it formed, at least `min_len` sessions, depth <= `max_depth`. Broken: the first close above the pivot came within the
    last `broken_within` sessions after such a base. Returns pivot, base_low, depth, length, status, breakout bar, last contraction low, tightening."""
    highs = [int(k) for k in P.usable("swing", "high", t) if k >= t - max_len]
    for k in reversed(highs):
        piv = float(b.h[k])
        closes_above = [j for j in range(k + 1, t + 1) if b.c[j] > piv]
        bo = closes_above[0] if closes_above else None
        end = (bo - 1) if bo is not None else t
        length = end - k
        if length < min_len:
            if bo is None:
                continue                                                                 # too young: an older pivot may still frame the base
            return None
        lo = float(np.min(b.l[k:end + 1]))
        depth = (piv - lo) / piv if piv > 0 else 1.0
        if depth > max_depth:
            if bo is None:
                continue
            return None
        if bo is not None and t - bo > broken_within:
            return None                                                                  # the latest base broke too long ago: no fresh structure
        lows = [int(j) for j in P.usable("internal", "low", end) if k < j <= end and b.l[j] < piv]
        last_low = float(b.l[lows[-1]]) if lows else lo
        half = max(2, length // 2)
        r1 = float(np.max(b.h[k:k + half]) - np.min(b.l[k:k + half]))
        r2 = float(np.max(b.h[end - half + 1:end + 1]) - np.min(b.l[end - half + 1:end + 1]))
        dry = None
        if fin(b.vavg50[end]) and b.vavg50[end] > 0:
            dry = float(np.mean(b.v[max(k, end - 9):end + 1]) / b.vavg50[end])
        return {"pivot": piv, "pivot_bar": k, "base_low": lo, "depth": round(depth, 4), "length": length, "status": "broken" if bo is not None else "intact",
                "breakout_bar": bo, "last_low": last_low, "tightening": bool(r2 < r1), "dry_up": None if dry is None else round(dry, 3),
                "measured_move": piv + (piv - lo)}
    return None


# ---------------------------------------------------------------------------------------------- decision tree
def tier0(c: dict, info: dict) -> list[str]:
    """Hard gates: any one fails the row, nothing compensates."""
    out = []
    if info.get("liquid") is False:
        out.append("t0_illiquid")
    if info.get("surveillance"):
        out.append("t0_asm_gsm_surveillance")
    if info.get("event_block"):
        out.append(f"t0_{info['event_block']}")
    st = info.get("stage")
    if st == 4 or info.get("below_falling_200"):
        out.append("t0_downtrend_stage4_or_falling_200")
    if c.get("setup") != "WYCKOFF_ACC" and st == 1 and c.get("setup") not in ("LIQUIDITY_SWEEP",):
        pass                                                                             # Stage 1 is a core (trend) miss, not a hard gate
    for k, v in (info.get("red_flags") or {}).items():
        if v is True:
            out.append(f"t0_red_flag_{k}")
    if info.get("sue_decile") == 1:
        out.append("t0_earnings_surprise_bottom_tenth")
    if info.get("news_block"):                                                           # R-175: insolvency, default, SEBI restriction, fraud, auditor exit, rating D
        out.append(f"t0_announcement_{info['news_block']}")
    return out


def core(c: dict, info: dict) -> dict:
    """Tier 1: trend, relative strength, setup quality, volume. 3 of 4 must pass; a missing input counts as not passed."""
    st, setup, ch = info.get("stage"), c.get("setup"), c.get("checks") or {}
    trend = (st in (1, 2)) if setup in ("WYCKOFF_ACC", "LIQUIDITY_SWEEP") else (st == 2 or bool(info.get("weekly_up")))
    rs = info.get("rs_pct")
    quality = bool((ch.get("candle") or ch.get("close_quality")) and ch.get("hold", True) is not False) if "base_quality" not in ch else bool(ch["base_quality"])
    volume = bool(ch.get("volume"))
    items = {"trend": bool(trend), "relative_strength": bool(rs is not None and rs >= RS_CORE), "setup_quality": quality, "volume": volume}
    n = sum(items.values())
    return {"items": items, "passed": n, "need": CORE_NEED, "ok": n >= CORE_NEED}


def tilts(c: dict, info: dict, rsi: float | None) -> tuple[float, list[str], list[str]]:
    """Tier 2: (points, reasons, warnings). Never rejects."""
    pts, why, warn = 0.0, [], []
    def add(p, w):
        nonlocal pts
        pts += p; why.append(f"{'+' if p >= 0 else ''}{p:g} {w}")
    if info.get("regime") is True:
        add(3, "market regime open")
    elif info.get("regime") is False:
        add(-3, "market regime closed (tilt, not a block)")
    if info.get("sector_strong") is True:
        add(3, "sector in the top half")
    if info.get("sue_decile") == 10:
        add(5, "earnings surprise top tenth (last 60 sessions)")
    fq = info.get("fund_quality")
    if fq is True:
        add(3, "fundamentals quality")
    elif fq is False:
        add(-2, "fundamentals weak")
    if (info.get("smart_money") or 0) >= 60:
        add(2, "delivery / smart money strong")
    if c.get("candle") or (c.get("checks") or {}).get("candle"):
        add(2, "confirming candle")
    if c.get("no_overhead") is True:
        add(2, "no resistance within 1R")
    if info.get("news_tilt"):                                                            # R-175: announcements of the last ~10 sessions, capped +/- 5 inside the +/- 15
        add(float(info["news_tilt"]), "announcements: " + "; ".join(info.get("news_why") or []))
    if (c.get("confluence") or 0) >= 2:                                                  # R-165: support-zone pullback, two or more supports in the zone
        add(2, f"support confluence ({c['confluence']} levels)")
    if rsi is not None and not (50.0 <= rsi <= 75.0):
        add(-2, f"RSI {rsi:.0f} outside 50-75")
        warn.append(f"RSI {rsi:.0f} outside 50-75 (warning, not a block)")
    pts = max(-TILT_CAP, min(TILT_CAP, pts))
    return pts, why, warn


def composite(info: dict, horizon_sessions: int) -> tuple[float | None, dict]:
    """The R-123 STRICT composite on 0-100 layer scores (Swing Desk scores when the symbol is in the Swing report, else the stated proxies)."""
    w = WEIGHTS[bucket(horizon_sessions)]
    sc = info.get("layer_scores") or {}
    vals = {}
    for k in w:
        v = sc.get(k)
        if v is None and k == "rs":
            v = info.get("rs_pct")
        if v is None and k == "price_action":
            parts = [x for x in (info.get("weekly_up"), info.get("ma_slopes"), info.get("above_ema20")) if x is not None]
            v = 100.0 * sum(bool(x) for x in parts) / len(parts) if parts else None
        if v is not None:
            vals[k] = float(v)
    if not vals:
        return None, {}
    tot = sum(w[k] for k in vals)
    return round(sum(w[k] * vals[k] for k in vals) / tot, 2), vals


def decide(c: dict, info: dict, rsi: float | None, horizon_sessions: int) -> dict:
    """The full tree for one candidate: tier 0 fails, core, tilts, conviction."""
    f0 = tier0(c, info)
    co = core(c, info)
    tp, tw, warn = tilts(c, info, rsi)
    comp, used = composite(info, horizon_sessions)
    conv = None if comp is None else round(max(0.0, min(100.0, comp + tp)), 2)
    return {"tier0_fails": f0, "core": co, "tilts": tw, "tilt_points": tp, "warnings": warn, "composite": comp, "composite_inputs": used, "conviction": conv,
            "decision_reasons": f0 + ([] if co["ok"] else [f"t1_core_{co['passed']}_of_4"])}


def weak_third(rows: list[dict]) -> None:
    """Flag the bottom third of the day's rows by conviction (display only)."""
    xs = sorted(r["conviction"] for r in rows if r.get("conviction") is not None)
    if len(xs) < 3:
        return
    cut = xs[len(xs) // 3 - 1] if len(xs) >= 3 else None
    for r in rows:
        r["weak"] = bool(cut is not None and r.get("conviction") is not None and r["conviction"] <= cut)


# ---------------------------------------------------------------------------------------------- earnings
def sue_deciles(conn, symbols: list[str], d, sessions: int = SUE_WINDOW_SESSIONS) -> dict:
    """symbol -> SUE decile (1..10) of its latest 'ok' filing within `sessions` sessions (calendar x 1.45) before d, point-in-time against the 'ok' SUEs filed in the
    120 calendar days before that filing (sue_desk rule, >= 400 references). Missing = no entry."""
    from datetime import timedelta
    import sue_desk as SD
    since = d - timedelta(days=int(sessions * 1.45) + 125)
    with conn.cursor() as cur:
        cur.execute("select symbol, filing_date, sue from sue_quarterly where sue_flag = 'ok' and filing_date >= %s and filing_date <= %s order by filing_date", (since, d))
        rows = cur.fetchall()
    dec = SD.pit_deciles([((s, fd), fd, float(v)) for s, fd, v in rows if v is not None])
    lim = d - timedelta(days=int(sessions * 1.45))
    want, out = set(symbols), {}
    for (s, fd, _v) in rows:
        if s in want and fd >= lim and (s, fd) in dec:
            out[s] = int(dec[(s, fd)][1])                                                # rows are date-ordered: the latest filing wins
    return out

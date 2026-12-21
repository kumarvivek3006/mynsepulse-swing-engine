"""
surge_l11.py — LAYER 11, ENTRY REFINEMENT (Phase 1 item 3; owner's order of 12 Dec 2026). Registered as the funnel layer "entry_refinement" (weight 2 / 2 / 3 in surge_core.WEIGHTS, unscored at 79e24f4).
Pure functions of one symbol's daily bars (e2_features.Bars). SURGE_V3_L11 off | shadow | on (default: follows SURGE_V3_PHASE1). Shadow logs only; `on` registers `layer_entry_refinement`
in surge_report.LAYER_FNS so the layer is scored and weighted into conviction.

WHAT IT ASKS: is this a good PLACE to enter? Four parts, each 0-100, the score the weighted mean of the parts present (a missing part is left out and the rest renormalised, coverage reported):
  room       how much clear air lies between the entry reference and the nearest overhead structural resistance (confirmed swing highs, the 52-week high, the volume point of control), in ATR.
             No resistance above (a stock at its highs) is open air and scores 100. 0 ATR scores 0, >= ROOM_FULL_ATR (4) scores 100.  weight 35
  support    how close the entry sits above the nearest confirmed swing low / the 20EMA, in ATR: a tight, structural stop. <= SUPPORT_NEAR_ATR (1) scores 100, >= SUPPORT_FAR_ATR (4) scores 0.  weight 25
  candle     a bullish engulfing (100) or a hammer (80) on the latest bar; none = 0. A bonus part: absent most days.  weight 20
  poc        volume point of control of the last POC_LOOK (120) sessions, a daily-bar approximation (volume placed at each bar's typical price): the close above it and not stretched
             (<= POC_STRETCH_ATR (3) above) = accepted value (100); the close below it = overhead supply (>= 2 ATR under 0; linear to 100 at the POC).  weight 20
  vwap       R-119 item 4 (owner's order of 22 Dec 2026), SURGE_L11_VWAP = off | on, DEFAULT OFF (adding a part moves every row's refinement score, so it is not on until ordered; with it off this module is byte-identical).
             Where the price sits against VWAP: SESSION VWAP (volume-weighted typical price of the day's 15-minute bars) when the caller supplies the day's bars (ctx.min15[symbol] = (o, h, l, c, v) arrays), else ANCHORED
             VWAP on daily bars (from the lowest low of the last VWAP_ANCHOR_LOOK sessions; the volume-weighted average cost of everyone who bought since that low: a close above it = the base's buyers are in profit). The
             detail names the source. Close above VWAP and within VWAP_STRETCH_ATR above = accepted value (100); below it falls to 0 at VWAP_BELOW_ATR under; stretched further above tapers to 40.  weight 20
Every number is a hand-set design value (env-overridable), NOT fitted. The mini-backtest at item 8 decides whether a part is kept, re-weighted or carried at zero (never deleted).
The candlestick, POC and resistance definitions are ported from the archived `surge_horizons.py` (tag archive/11dec-measurement-2f9e48f), whose own tests passed (137 + 42); they are re-tested here.
"""
from __future__ import annotations

import os

import numpy as np

from e2_core import ema
from surge_core import LayerResult


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


W = {"room": _f("SURGE_L11_W_ROOM", "35"), "support": _f("SURGE_L11_W_SUPPORT", "25"), "candle": _f("SURGE_L11_W_CANDLE", "20"), "poc": _f("SURGE_L11_W_POC", "20")}
ROOM_FULL_ATR = _f("SURGE_L11_ROOM_FULL_ATR", "4")
SUPPORT_NEAR_ATR, SUPPORT_FAR_ATR = _f("SURGE_L11_SUPPORT_NEAR_ATR", "1"), _f("SURGE_L11_SUPPORT_FAR_ATR", "4")
MIN_GAP_ATR = _f("SURGE_L11_MIN_GAP_ATR", "0.25")       # a level closer than this to the entry is the entry's own level, not overhead
POC_LOOK, POC_BINS = int(_f("SURGE_L11_POC_LOOK", "120")), int(_f("SURGE_L11_POC_BINS", "30"))
POC_STRETCH_ATR = _f("SURGE_L11_POC_STRETCH_ATR", "3")
MIN_BARS = int(_f("SURGE_L11_MIN_BARS", "60"))
VWAP_W = _f("SURGE_L11_W_VWAP", "20")
VWAP_ANCHOR_LOOK = int(_f("SURGE_L11_VWAP_ANCHOR_LOOK", "60"))
VWAP_STRETCH_ATR, VWAP_BELOW_ATR = _f("SURGE_L11_VWAP_STRETCH_ATR", "2"), _f("SURGE_L11_VWAP_BELOW_ATR", "1")


def vwap_on() -> bool:
    return (os.environ.get("SURGE_L11_VWAP", "off") or "off").strip().lower() == "on"



def _ok(*xs) -> bool:
    return all(x is not None and np.isfinite(x) for x in xs)


def _ramp(x: float, lo: float, hi: float) -> float:
    """0 at lo, 100 at hi, linear, clipped (lo > hi gives a falling ramp)."""
    if hi == lo:
        return 100.0 if x >= hi else 0.0
    return float(np.clip(100.0 * (x - lo) / (hi - lo), 0.0, 100.0))


# ---------------------------------------------------------------------------------------------- the parts (ported from the archived surge_horizons.py)
def bullish_engulfing(b, j: int) -> bool:
    return bool(j >= 1 and b.c[j] > b.o[j] and b.c[j - 1] < b.o[j - 1] and b.o[j] <= b.c[j - 1] and b.c[j] >= b.o[j - 1])


def hammer(b, j: int) -> bool:
    rng = float(b.h[j] - b.l[j])
    if rng <= 0:
        return False
    body = abs(float(b.c[j] - b.o[j]))
    lower = float(min(b.o[j], b.c[j]) - b.l[j])
    return bool(lower >= max(2.0 * body, 0.5 * rng) and (b.c[j] - b.l[j]) / rng >= 0.6)


def poc(b, j: int) -> float | None:
    """Volume point of control: the centre of the price bin (POC_BINS bins over the last POC_LOOK sessions' range) holding the most volume, volume placed at each bar's typical price."""
    a = max(0, j - POC_LOOK + 1)
    lo, hi = float(np.min(b.l[a:j + 1])), float(np.max(b.h[a:j + 1]))
    if hi <= lo:
        return None
    tp = (b.h[a:j + 1] + b.l[a:j + 1] + b.c[a:j + 1]) / 3.0
    idx = np.minimum(((tp - lo) / (hi - lo) * POC_BINS).astype(int), POC_BINS - 1)
    vol = np.bincount(idx, weights=np.nan_to_num(b.v[a:j + 1]), minlength=POC_BINS)
    return float(lo + (int(np.argmax(vol)) + 0.5) * (hi - lo) / POC_BINS) if vol.max() > 0 else None


def resistances(b, j: int, ref: float, atr: float) -> list[tuple[float, str]]:
    """Structural levels above ref + MIN_GAP_ATR x ATR, ascending: confirmed swing highs (5 each side, 252 sessions), the 52-week high, the volume point of control."""
    gap, out = MIN_GAP_ATR * atr, []
    for i in b.pivots_before("high", 5, j, lo=max(0, j - 252)):
        p = float(b.h[int(i)])
        if p > ref + gap:
            out.append((p, "prior swing high"))
    h52 = b.high52[j]
    if _ok(h52) and h52 > ref + gap:
        out.append((float(h52), "52-week high"))
    pc = poc(b, j)
    if pc is not None and pc > ref + gap:
        out.append((pc, "volume point of control"))
    return sorted(out)


def supports(b, j: int, ref: float, atr: float) -> list[tuple[float, str]]:
    """Structural levels below ref - MIN_GAP_ATR x ATR, descending: confirmed swing lows (5 each side, 252 sessions) and the 20EMA."""
    gap, out = MIN_GAP_ATR * atr, []
    for i in b.pivots_before("low", 5, j, lo=max(0, j - 252)):
        p = float(b.l[int(i)])
        if p < ref - gap:
            out.append((p, "prior swing low"))
    e20 = float(ema(b.c[:j + 1], 20)[-1])
    if e20 < ref - gap:
        out.append((e20, "20EMA"))
    return sorted(out, reverse=True)


# ---------------------------------------------------------------------------------------------- the layer
def session_vwap(session) -> float | None:
    """Volume-weighted typical price of one session's 15-minute bars: session = (o, h, l, c, v) arrays; None without volume."""
    try:
        o, h, l, c, v = (np.asarray(x, float) for x in session)
    except Exception:                                                               # noqa: BLE001
        return None
    tp = (h + l + c) / 3.0
    vs = float(np.nansum(v))
    return float(np.nansum(tp * v) / vs) if vs > 0 else None


def anchored_vwap(b, j: int) -> float | None:
    """VWAP of the daily typical price from the lowest low of the last VWAP_ANCHOR_LOOK sessions to bar j."""
    lo = max(0, j - VWAP_ANCHOR_LOOK)
    k = lo + int(np.nanargmin(b.l[lo:j + 1]))
    tp = (b.h[k:j + 1] + b.l[k:j + 1] + b.c[k:j + 1]) / 3.0
    vs = float(np.nansum(b.v[k:j + 1]))
    return float(np.nansum(tp * b.v[k:j + 1]) / vs) if vs > 0 else None


def vwap_score(dv: float) -> float:
    """dv = (close - VWAP) / ATR. Below VWAP: 0 at VWAP_BELOW_ATR under, linear to 100 at VWAP. Above: 100 up to VWAP_STRETCH_ATR, then down to 40 at twice that."""
    return float(_ramp(dv, -VWAP_BELOW_ATR, 0.0) if dv < 0 else (100.0 if dv <= VWAP_STRETCH_ATR else 100.0 - 60.0 * min(1.0, (dv - VWAP_STRETCH_ATR) / VWAP_STRETCH_ATR)))


def vwap_part(b, j: int, atr: float, session=None):
    """(score 0-100, detail) for the price against VWAP; (None, {}) when no VWAP can be formed."""
    sv = session_vwap(session) if session is not None else None
    src = "session" if sv is not None else "anchored"
    vw = sv if sv is not None else anchored_vwap(b, j)
    if vw is None or not _ok(vw) or vw <= 0:
        return None, {}
    dv = (float(b.c[j]) - vw) / atr
    return vwap_score(dv), {"vwap": round(vw, 2), "vwap_source": src, "close_vs_vwap_atr": round(dv, 2)}


def assess(b, j: int, entry: float | None = None, session=None) -> dict:
    """{score, parts{name: 0-100}, weights, coverage, missing[], detail{}} for bar j. `entry` = the intended entry price (the trigger); None = the proxy max(close, 52-week high), the
    place a breakout would be bought, which is all the funnel knows before a trigger type has been chosen."""
    out = {"score": None, "parts": {}, "coverage": 0.0, "missing": [], "detail": {}}
    if b is None or j is None or j < MIN_BARS or not _ok(b.atr14[j]) or b.atr14[j] <= 0:
        out["missing"] = ["history"]
        return out
    atr = float(b.atr14[j])
    close = float(b.c[j])
    h52 = float(b.high52[j]) if _ok(b.high52[j]) else close
    ref = float(entry) if _ok(entry) and entry > 0 else max(close, h52)
    d = {"entry_ref": round(ref, 2), "atr": round(atr, 3), "entry_is_proxy": entry is None}
    res = resistances(b, j, ref, atr)
    if res:
        room = (res[0][0] - ref) / atr
        out["parts"]["room"] = _ramp(room, 0.0, ROOM_FULL_ATR)
        d.update(room_atr=round(room, 2), next_resistance=round(res[0][0], 2), next_resistance_basis=res[0][1])
    else:
        out["parts"]["room"] = 100.0
        d.update(room_atr=None, next_resistance=None, next_resistance_basis="open air: no structural resistance above")
    sup = supports(b, j, ref, atr)
    if sup:
        dist = (ref - sup[0][0]) / atr
        out["parts"]["support"] = _ramp(dist, SUPPORT_FAR_ATR, SUPPORT_NEAR_ATR)
        d.update(support_atr=round(dist, 2), support=round(sup[0][0], 2), support_basis=sup[0][1])
    else:
        out["missing"].append("support")
    eng, ham = bullish_engulfing(b, j), hammer(b, j)
    out["parts"]["candle"] = 100.0 if eng else 80.0 if ham else 0.0
    d["candle"] = "bullish_engulfing" if eng else "hammer" if ham else None
    pc = poc(b, j)
    if pc is None:
        out["missing"].append("poc")
    else:
        dpoc = (close - pc) / atr
        out["parts"]["poc"] = _ramp(dpoc, -2.0, 0.0) if dpoc < 0 else _ramp(dpoc, POC_STRETCH_ATR + 1.0, POC_STRETCH_ATR) if dpoc > POC_STRETCH_ATR else 100.0
        d.update(poc=round(pc, 2), close_vs_poc_atr=round(dpoc, 2))
    Wx = {**W, "vwap": VWAP_W} if vwap_on() else W
    if vwap_on():
        vs, vd = vwap_part(b, j, atr, session)
        if vs is None:
            out["missing"].append("vwap")
        else:
            out["parts"]["vwap"] = vs
            d.update(vd)
    w = sum(Wx[k] for k in out["parts"])
    out["weights"] = {k: Wx[k] for k in out["parts"]}
    out["coverage"] = round(w / sum(Wx.values()), 3)
    out["score"] = float(sum(Wx[k] * v for k, v in out["parts"].items()) / w) if w > 0 else None
    out["detail"] = d
    return out


def layer_entry_refinement(ctx, sym, i, horizon) -> LayerResult:
    """The funnel layer: registered in surge_report.LAYER_FNS only when SURGE_V3_L11 resolves to `on`."""
    b, j = ctx.bars(sym), ctx.bi(sym, i)
    m15 = getattr(ctx, "min15", None)
    a = assess(b, j, session=(m15 or {}).get(sym) if isinstance(m15, dict) else None)
    if a["score"] is None:
        return LayerResult("entry_refinement", reason="no entry-refinement input for the symbol on this day", missing=["entry_refinement"] + a["missing"])
    return LayerResult("entry_refinement", score=a["score"], reason=f"room {a['detail'].get('room_atr')} ATR, candle {a['detail'].get('candle')}", missing=a["missing"],
                       detail={"parts": {k: round(v, 1) for k, v in a["parts"].items()}, "coverage": a["coverage"], **a["detail"]})

"""
surge_confluence.py — THE NAMED CONFLUENCE SCORE (Phase 1 item 6; owner's order of 12 Dec 2026). SURGE_V3_CONFLUENCE off | shadow | on (default: follows SURGE_V3_PHASE1).

Not a weighted blend. A COUNT of independent kinds of evidence that agree on the setup, and the NAMES of the ones that do and do not, so a row says "6 of 8 agree: structure, regime, sector, RS,
volume, multi-timeframe; against: exhaustion; unknown: candle" and a reader can see why. The eight components, each read from a different place (so they are not one signal counted eight times):
  structure       the taxonomy found a setup with its own levels inside the horizon's risk cap                  agree / neutral (no tagged setup)
  regime          Layer 1 score                                                                                   >= AGREE agree, < AGAINST against, between neutral
  sector          Layer 2 score                                                                                   same
  rs              Layer 5 score                                                                                   same
  volume          the signal bar's volume against its 20-day average (>= 1.5x)                                   agree / neutral; unknown without 20 sessions
  candle          Layer 11's candle part (a bullish engulfing or hammer on the signal bar)                         agree / neutral
  multiframe      Layer 10's daily-weekly agreement part                                                          >= 70 agree, < 40 against, between neutral
  exhaustion      the exhaustion gate's verdict (surge_exhaustion)                                                pass agree, fail against
Regime, sector and RS are related through the market (a strong tape lifts all three), which is why they are three of eight and not the whole score; the item 8 mini-backtest reports whether
the count separates outcomes (R by number of agreeing components) and whether a plain count adds anything over RS alone. The score is `n_agree / n_known`; it does NOT change conviction, the tier
or any level: it is an additive field beside Layer 14 until a later determination weights it (owner: "conviction weighting is a later determination").
Thresholds are hand-set (env SURGE_CONF_*), not fitted.
"""
from __future__ import annotations

import os


def _f(k: str, d: str) -> float:
    return float(os.environ.get(k, d))


AGREE = _f("SURGE_CONF_AGREE", "60")            # a 0-100 layer score at or over this agrees
AGAINST = _f("SURGE_CONF_AGAINST", "40")        # under this it is evidence against; between the two is neutral
MTF_AGREE, MTF_AGAINST = _f("SURGE_CONF_MTF_AGREE", "70"), _f("SURGE_CONF_MTF_AGAINST", "40")
VOL_X = _f("SURGE_CONF_VOL_X", "1.5")
NAMES = ("structure", "regime", "sector", "rs", "volume", "candle", "multiframe", "exhaustion")


def _score_state(x, agree: float, against: float) -> str:
    if x is None:
        return "unknown"
    return "agree" if x >= agree else "against" if x < against else "neutral"


def readings(res: dict, row: dict | None = None, l10: dict | None = None, l11: dict | None = None, tax: dict | None = None, vol_ratio20: float | None = None, exhaustion_pass=None) -> dict:
    """name -> 'agree' | 'against' | 'neutral' | 'unknown', from the funnel's layer results `res` ({name: LayerResult}) and the Phase 1 components' outputs (each may be None = unknown)."""
    sc = lambda n: (None if res is None or res.get(n) is None or res[n].score is None else float(res[n].score))   # noqa: E731
    out = {"regime": _score_state(sc("regime"), AGREE, AGAINST), "sector": _score_state(sc("sector"), AGREE, AGAINST), "rs": _score_state(sc("rs"), AGREE, AGAINST)}
    if tax is None:
        out["structure"] = "unknown"
    else:
        ok = [t for t in tax.get("tags", []) if t.get("levels") is not None and t.get("actionable") is not False and t.get("risk_ok") is not False]
        out["structure"] = "agree" if ok else "neutral"
    out["volume"] = "unknown" if vol_ratio20 is None else ("agree" if vol_ratio20 >= VOL_X else "neutral")
    cp = None if l11 is None else (l11.get("parts") or {}).get("candle")
    out["candle"] = "unknown" if cp is None else ("agree" if cp > 0 else "neutral")
    mt = None if l10 is None else (l10.get("parts") or {}).get("mtf")
    out["multiframe"] = _score_state(mt, MTF_AGREE, MTF_AGAINST)
    pass_ = exhaustion_pass if exhaustion_pass is not None else (None if row is None else row.get("exhaustion_pass"))
    out["exhaustion"] = "unknown" if pass_ is None else ("agree" if pass_ else "against")
    return out


def assess(read: dict) -> dict:
    """{n_agree, n_against, n_neutral, n_unknown, n_known, score (n_agree / n_known, 0-1), agree[], against[], neutral[], unknown[], text}."""
    g = {k: [n for n in NAMES if read.get(n, "unknown") == k] for k in ("agree", "against", "neutral", "unknown")}
    known = len(NAMES) - len(g["unknown"])
    out = {"n_agree": len(g["agree"]), "n_against": len(g["against"]), "n_neutral": len(g["neutral"]), "n_unknown": len(g["unknown"]), "n_known": known,
           "score": round(len(g["agree"]) / known, 3) if known else None, **g}
    out["text"] = f"{out['n_agree']} of {known} agree" + (f": {', '.join(g['agree'])}" if g["agree"] else "") + (f"; against: {', '.join(g['against'])}" if g["against"] else "") + \
                  (f"; unknown: {', '.join(g['unknown'])}" if g["unknown"] else "")
    return out


# --- Wiring (owner's order of 12 Dec 2026, 19:11 IST): confluence_adjusted = conviction + CONFLUENCE_WEIGHT x (confluence_score - 0.5) x 2 -------------------------------------------------
# CONFLUENCE_WEIGHT is in conviction points (0-100 scale): the adjustment ranges over +/- weight. Default 0.0: confluence_adjusted equals conviction, so nothing changes. The adjusted number
# is a FIELD only: tiers, sizes and levels still come from the unadjusted conviction until a Phase 2 determination feeds it into the tiering (handover R-48).
WEIGHT_MAX = 50.0


def weight() -> float:
    """CONFLUENCE_WEIGHT, default 0.0. Not a number, negative, NaN or above WEIGHT_MAX: ERROR in the log and 0.0 (fail loudly, never silently weight)."""
    raw = os.environ.get("CONFLUENCE_WEIGHT", "").strip()
    if not raw:
        return 0.0
    try:
        w = float(raw)
        if w != w or w < 0 or w > WEIGHT_MAX:
            raise ValueError(raw)
        return w
    except ValueError:
        import logging
        logging.getLogger(__name__).error("CONFLUENCE_WEIGHT=%r is not a number from 0 to %s; using 0.0", raw, WEIGHT_MAX)
        return 0.0


def adjusted(conviction, score, w: float | None = None):
    """conviction + w x (score - 0.5) x 2, kept within 0-100. Unknown score (no known components) or unknown conviction: conviction unchanged."""
    if conviction is None:
        return None
    w = weight() if w is None else w
    if score is None or not w:
        return conviction
    return round(min(100.0, max(0.0, conviction + w * (score - 0.5) * 2.0)), 1)



def shadow_weights() -> list:
    """CONFLUENCE_SHADOW_WEIGHTS (R-119 item 6), default empty = off: a comma list of weights (for example 5,10,15) whose adjusted conviction is written beside the row as `confluence_shadow`. Never feeds the tier, size or levels,
    and never changes CONFLUENCE_WEIGHT. A bad entry is logged at ERROR and skipped (fail loudly)."""
    out = []
    for x in (os.environ.get("CONFLUENCE_SHADOW_WEIGHTS", "") or "").split(","):
        x = x.strip()
        if not x:
            continue
        try:
            w = float(x)
            if w != w or w < 0 or w > WEIGHT_MAX:
                raise ValueError(x)
            out.append(w)
        except ValueError:
            import logging
            logging.getLogger(__name__).error("CONFLUENCE_SHADOW_WEIGHTS entry %r is not a number from 0 to %s; skipped", x, WEIGHT_MAX)
    return out


def shadow(conviction, score) -> dict | None:
    """{"5": adjusted at weight 5, ...} or None when off / nothing to report."""
    ws = shadow_weights()
    if not ws or conviction is None:
        return None
    return {f"{w:g}": adjusted(conviction, score, w) for w in ws}

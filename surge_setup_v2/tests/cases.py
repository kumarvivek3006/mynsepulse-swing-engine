"""Textbook bar sequences, one per setup: the last bar is the setup bar and each module must return ARMED with the stated entry and stop."""
from __future__ import annotations
from . import synth as S


def bos_retest():
    return S.background() + S.flat(12, 100) + [(101, 103, 100.5, 101.5, 1e6)] + S.flat(5, 100.5) + [(101, 104.7, 100.8, 104.5, 2.5e6), (104.8, 105.0, 104.1, 104.2, 1e6), (103.2, 105.1, 102.9, 104.9, 1e6)]


def order_block():
    return S.background() + S.flat(15, 100) + [(101, 101.2, 99.8, 100, 1.5e6), (100.2, 102.4, 100.1, 102.3, 1.6e6), (102.3, 103.0, 102.2, 102.9, 1.4e6),
                                               (102.8, 103.0, 102.0, 102.5, 1e6), (102.5, 102.7, 101.8, 102.3, 1e6), (102.3, 102.5, 101.6, 102.2, 1e6), (102.2, 102.4, 101.5, 101.8, 1e6),
                                               (101.6, 102.5, 101.0, 102.4, 1e6)]


def liquidity_sweep():
    return S.background() + S.flat(12, 100) + [(99.6, 100, 98, 99.8, 1e6)] + S.flat(7, 100) + [(99.6, 99.8, 97.4, 97.8, 1.8e6), (97.9, 99.7, 97.7, 99.6, 1.3e6)]


def fvg_fill():
    return S.background() + S.flat(15, 100) + [(99.9, 100.5, 99.5, 100.1, 1e6), (100.2, 102.6, 100.1, 102.5, 2e6), (102.5, 103.2, 101.0, 102.9, 1.2e6), (102.9, 103.3, 102.2, 102.6, 1e6),
                                               (102.6, 102.8, 101.6, 101.9, 1e6), (101.4, 102.1, 100.7, 102.0, 1e6)]


def pullback():
    rally = [(100 + k, 101.3 + k, 99.8 + k, 101 + k, 1.2e6) for k in range(10)]
    pb = [(110.2, 110.4, 108.8, 109.0, 0.6e6), (109.0, 109.2, 107.6, 107.8, 0.6e6), (107.8, 108.0, 106.4, 106.6, 0.6e6), (106.6, 106.8, 105.4, 105.6, 0.6e6), (105.6, 105.8, 104.7, 104.8, 0.6e6),
          (104.8, 105.0, 103.9, 104.0, 0.6e6), (104.4, 104.8, 103.4, 104.7, 0.9e6)]
    return S.background() + rally + pb


def bo_pullback():
    return S.background() + S.flat(30, 100) + S.flat(10, 100, vol=0.5e6) + [(100.6, 101.9, 100.5, 101.85, 2e6), (101.9, 102.4, 101.6, 102.2, 0.9e6), (102.2, 102.3, 101.6, 101.8, 0.6e6),
                                                                           (101.4, 101.75, 100.8, 101.7, 0.4e6)]


def wyckoff_acc():
    return (S.background() + S.flat(10, 98) + [(97.5, 98, 95, 95.5, 2e6), (95.6, 97.2, 95.4, 97.0, 1e6), (97.0, 98.8, 96.8, 98.6, 1e6), (98.6, 99.0, 98.0, 98.2, 1e6)] + S.flat(8, 97)
            + [(96.5, 96.8, 95.8, 96.2, 1e6), (96.0, 96.2, 94.4, 94.8, 2e6), (94.9, 96.5, 94.8, 96.3, 1.2e6), (96.3, 97.5, 96.0, 97.2, 1e6), (97.2, 98.0, 96.9, 97.8, 1e6),
               (97.9, 100.2, 97.8, 100.0, 2.2e6)] + S.flat(11, 100.3, vol=0.8e6) + [(100.0, 100.35, 99.4, 100.3, 0.4e6)])


def bo_fvg():
    """R-184: tight base (high 100.5), breakout bar on 2x volume that is also the FVG's strong middle bar (bar 1 high 100.5 < bar 3 low 101.0), a pullback that fills half the
    gap (100.75) on the last bar, which closes strong: ARMED, stop = min(gap bottom 100.5, pivot 100.5) - 0.5 ATR."""
    return S.background() + S.flat(30, 100) + S.flat(10, 100, vol=0.5e6) + [(100.6, 102.4, 100.5, 102.3, 2e6), (102.3, 103.0, 101.0, 102.8, 1.2e6), (102.8, 103.0, 102.0, 102.2, 0.8e6),
                                                                           (102.1, 102.3, 101.3, 101.5, 0.7e6), (101.2, 102.0, 100.7, 101.95, 0.8e6)]


CASES = {"BOS_RETEST": (bos_retest, lambda b, t: (b.h[t] * 1.0025, b.l[t] - 0.5 * b.atr14[t])),
         "ORDER_BLOCK": (order_block, lambda b, t: (b.h[t] * 1.0025, 99.8 - 0.5 * b.atr14[t])),
         "LIQUIDITY_SWEEP": (liquidity_sweep, lambda b, t: (b.h[t] * 1.0025, 97.4 - 0.5 * b.atr14[t])),
         "FVG_FILL": (fvg_fill, lambda b, t: (b.h[t] * 1.0025, 100.5 - 0.5 * b.atr14[t])),
         "PULLBACK": (pullback, lambda b, t: (b.h[t] * 1.0025, b.l[t] - 0.5 * b.atr14[t])),
         "BO_PULLBACK": (bo_pullback, lambda b, t: (b.h[t] * 1.0025, 100.5 - 0.5 * b.atr14[t])),
         "WYCKOFF_ACC": (wyckoff_acc, lambda b, t: (b.h[t] * 1.0025, 94.4 - 1.0 * b.atr14[t])),
         "BO_FVG": (bo_fvg, lambda b, t: (b.h[t] * 1.0025, 100.5 - 0.5 * b.atr14[t]))}

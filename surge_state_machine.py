# DIAGNOSTIC / REDUNDANT (owner's directive of 23 Dec 2026, R-157): the R-138 state machine is kept as a shadow diagnostic only; setup v2 uses surge_setup_v2/state_machine.py. Not imported by setup v2.
"""
surge_state_machine.py — R-138 STATE CLASSIFIER (owner's file of 23 Dec 2026, 02:46 IST). Every stock, every day, is in exactly one state. Rules: research_21dec/r138_prereg_23dec.md.
  S1 Stage 1 base   S2 early Stage 2   S3 late Stage 2   S4 Stage 3 distribution   S5 Stage 4 downtrend   S6 base forming (0 = not enough history)
Research module: not imported by the live report. Uses bars up to each bar only.
"""
from __future__ import annotations

import numpy as np

import surge_layers_a as LA

NAMES = {0: "none", 1: "S1 Stage 1 base", 2: "S2 early Stage 2", 3: "S3 late Stage 2", 4: "S4 Stage 3 distribution", 5: "S5 Stage 4 downtrend", 6: "S6 base forming"}
TRIGGERS = {1: ("spring", "reclaim200"), 2: ("breakout", "pocket_pivot", "pullback", "episodic_pivot", "flag", "cup_handle"), 3: ("pullback",), 4: (), 5: (), 6: ()}
RUN_GAP, EARLY_DAYS, EARLY_EXT, BASE_LOOK = 5, 100, 0.50, 60


def states(b) -> np.ndarray:
    """State code per bar (cached on the bars object)."""
    if hasattr(b, "_r138_state"):
        return b._r138_state
    n = b.n
    out = np.zeros(n, dtype=np.int8)
    start, gap = None, 0
    for j in range(n):
        st, _ = LA.stage_of(b, j)
        if st is None:
            start, gap = None, 0
            continue
        if st == 2:
            if start is None:
                start = j
            gap = 0
            days = j - start + 1
            lo = float(np.min(b.l[max(0, start - BASE_LOOK):start])) if start > 0 else float(b.l[0])
            out[j] = 2 if (days <= EARLY_DAYS and b.c[j] <= (1.0 + EARLY_EXT) * lo) else 3
            continue
        if start is not None:
            gap += 1
            if gap > RUN_GAP:
                start, gap = None, 0
        if st == 4:
            out[j] = 5
        elif st == 3:
            out[j] = 4
        else:
            up = np.isfinite(b.sma200[j]) and b.c[j] > b.sma200[j] and j >= 20 and b.sma150[j] >= b.sma150[j - 20]
            out[j] = 6 if up else 1
    b._r138_state = out
    return out


def state_before(b, j: int) -> int:
    """The state a trigger whose first event bar is j finds: the state at the close of bar j - 1."""
    return int(states(b)[j - 1]) if j >= 1 else 0

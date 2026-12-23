# R-149a amendment to the SUE desk pre-registration (23 Dec 2026, before any shadow row exists)

Source: the owner's typed answer of 23 Dec 2026, about 12:45 IST, following R-150. The amendment is made before `SUE_DESK=shadow` is set, so no forward row has been seen.

## What changes

**Primary:** buy the SUE top tenth at the open after filing, hold 60 sessions, exit at the open of session entry + 60. **No stop.** This matches the validated R-137 spec.

**Variants, recorded beside the primary:**

| Variant | Rule |
|---|---|
| V_8pct | −8 % close stop, exit at the next open |
| V_1_5atr | −1.5 × ATR(14) close stop |
| V_120s | 120-session hold, no stop |

**Per-trade fields:**

- entry and exit date and price;
- net return;
- R multiple. With no stop there is no natural R, so `r60` uses a notional 8 % unit;
- MFE and MAE over the 60 sessions, on closes;
- the MAE path every 5 sessions;
- the variants' exit reasons (stop or time).

**Portfolio:** at most 20 open and at most 4 per sector. A position holds its slot until its 60-session time exit.

## Reasons (the owner's)

1. R-137 measured the drift with time-only holds.
2. R-150: the −8 % close stop cuts 3–8 points and stops about half of the signals.
3. The PEAD literature uses fixed holds.

## Unchanged

- Universe: `swing.symbols` at Rs 10 crore and above. The extended-universe test is a separate study.
- The signal, the entry and the costs.
- The controls: matched random, same sector, reaction proxy, momentum-matched.
- The validation bar: n ≥ 100 forward closed trades, FDR p < 0.10 against matched random, CI against all four controls, both halves positive, year stability of at least 5 of 7, and 3 clean shadow sessions before any live flip.

## Deferred

Live tail-risk handling for the no-stop primary (sizing, a −20 % wide stop, or a portfolio heat cap) is decided only after forward data confirms the edge.

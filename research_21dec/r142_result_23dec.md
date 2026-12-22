# R-142 seven-setup test: Test 1 and Test 2 result (23 Dec 2026)

Pre-registration: `r142_prereg_23dec.md` (commit 59221df). Code: commit 18ac8bf (`surge_pivot_detector.py`, `surge_setup_detectors.py`, `research_21dec/r142_setup_test.py`). No-lookahead test passes: every setup gives the same answer with the future cut off. While writing that test I found and fixed one look-ahead bug: the breakout-pullback detector was scanning bars after the evaluation bar.

Data: csv_clean, 512 symbols, Dec 2018 to Dec 2026. The sample is survivor-only. Costs are 0.5 % of entry.

## Verdict

**The test cannot be judged: n = 28 fired trades in 8 years, against the bar of n ≥ 100.** No setup reaches the bar on its own. BO_PULLBACK and WYCKOFF_ACC fired zero times. This is a result, not a fault: the pre-registered gates are this strict. No gate was loosened.

## Funnel (sampled every 5th symbol-day)

Phases 1 and 2 pass on 5,924 symbol-days. The rejections break down as follows:

| Gate | Rejections |
|---|---|
| regime risk-off | 72,842 |
| moving averages misaligned | 22,659 |
| sector weak | 17,318 |
| no higher lows | 11,286 |
| illiquid | 8,284 |
| everything else | under 800 each |

The regime gate alone removes about half of all symbol-days.

Of the setups that appear on days passing Phases 1 and 2, most fail a critical check. The top failures:

| Critical check | Failures |
|---|---|
| bar-2 quality | 1,271 |
| strong uptrend | 757 |
| impulse exists | 582 |
| BOS volume | 521 |
| OB volume | 518 |
| retest holds | 403 |

Candle pattern (181) and Fib confluence (30) take out few.

After the critical checks, the remaining filters remove very little: R:R below 1.5 (12), entry too far (3), earnings blackout (1), cooldown (0). **35 fired; 28 filled.**

## Test 1: technical only (fired, filled, net of costs)

| | n | E[R] | vs matched |
|---|---|---|---|
| All | 28 | +0.85 | +0.51, 95 % CI −0.22 to +1.24 |
| PULLBACK | 12 | +0.18 | −0.02 |
| FVG_FILL | 9 | +1.51 | +0.93 |
| BOS_RETEST | 4 | +1.71 | +0.69 |
| LIQUIDITY_SWEEP | 2 | +1.17 | +2.08 |
| ORDER_BLOCK | 1 | −1.08 | −1.34 |

The other controls for all 28 trades:

- same trend: +0.67, CI −0.02 to +1.37
- same sector: +0.62
- state only: +0.58, CI −0.04 to +1.21

None of the CIs excludes zero.

- **Halves:** 18 trades at +0.79 before 1 Aug 2023, and 10 trades at +0.96 after.
- **Exits:** 11 trail, 8 stop, 8 max hold, 1 breakeven.
- **Portfolio (15 open / 4 per sector / 6R heat / 0.7 correlation):** takes all 28; the caps never bind at this frequency.

Setups that passed Phases 1 and 2 but failed a critical check (3,357 filled):

| Setup | n | E[R] |
|---|---|---|
| ORDER_BLOCK | 641 | +0.33 |
| LIQUIDITY_SWEEP | 194 | +0.28 |
| PULLBACK | 769 | +0.19 |
| BO_PULLBACK | 107 | +0.19 |
| FVG_FILL | 942 | +0.09 |
| BOS_RETEST | 657 | +0.01 |
| WYCKOFF_ACC | 47 | +0.80 |

## Test 2: fundamentals overlay

- The promoter red flag removes 1 trade, leaving 27.
- The SUE top-decile boost applies to 0 trades.
- Size-weighted E[R] is +0.53R.
- The overlay changes nothing measurable at this n.

## Reading

The point estimate is positive and the same sign in both halves. With 28 trades it is indistinguishable from luck: CIs that wide cannot separate this from the earlier R-131, R-134 and R-138 findings of no edge. BH FDR across the seven setups cannot be run meaningfully: five setups have n ≤ 12.

## Options for the owner (none taken)

1. Forward shadow the seven setups exactly as specified. At about 3–4 trades a year this produces no verdict for years.
2. Run a pre-registered diagnostic without the regime gate, to get n into the hundreds. Report it as a diagnostic only, not as a pass.
3. Stop the setup track. Put the effort on the SUE earnings-drift desk, the one lead that has survived every re-check.

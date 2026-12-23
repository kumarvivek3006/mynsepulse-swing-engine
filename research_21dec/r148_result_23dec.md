# R-148 seven-setup gate diagnostic: result (23 Dec 2026)

Pre-registration: `r148_prereg_23dec.md` (commit 729d579). Script: `research_21dec/r148_diag.py`. **Diagnostic only**: nothing here flips anything live.

Data: csv_clean, 512 current symbols, 2020–2026. The sample is **survivor-only**: the survivor-free archive has no highs or lows for these years. Costs are 0.5 % of entry. BH FDR runs across 77 cells.

## Verdict, by the owner's interpretation matrix

**V1 fails, V3 fails, V4 fails.** The setup mechanics alone show no edge over comparable stocks bought the same day. The gates and confirmations raise the average R but leave too few trades to tell it from luck. No cell meets the diagnostic edge flag, and no BH q is below 0.26. On this data, the seven setups produce no cost-surviving edge, even with the gates relaxed.

## Main variants (all setups, net R)

| Variant | Filled n | E[R] | vs matched [95 % CI] | vs same trend | vs same setup not picked | Halves (n: E[R]) | Years + | BH q |
|---|---|---|---|---|---|---|---|---|
| V1 setup only | 1,810 | +0.15 | −0.04 [−0.13, +0.04] | **−0.11 [−0.18, −0.02]** | +0.09 [−0.00, +0.18] | 755: +0.31 / 1,055: +0.04 | 5/7 | 0.89 |
| V2 + outer gates | 168 | +0.35 | +0.01 [−0.32, +0.31] | +0.10 [−0.23, +0.40] | +0.22 [−0.22, +0.58] | 87: +0.54 / 81: +0.15 | 5/7 | 0.57 |
| V3 + RSI / candle / Fib | 37 | +0.79 | +0.40 [−0.25, +1.12] | +0.44 [−0.28, +1.16] | +0.66 [+0.11, +1.28] | 23: +0.93 / 14: +0.56 | 5/7 | 0.26 |
| V4 + R:R 1.5 (R-142) | 28 | +0.85 | +0.50 [−0.33, +1.33] | +0.46 [−0.24, +1.15] | +0.75 [+0.03, +1.46] | 18: +0.79 / 10: +0.96 | 5/7 | 0.26 |

V1 by year: 2020 +0.51, 2021 +0.15, 2022 −0.08, 2023 +0.74, 2024 +0.01, 2025 +0.16, 2026 −0.51.

The setup mechanics did worse than simply buying a stock in an uptrend the same day: −0.11R, with a 95 % range that stays below zero. In V3 and V4, only the same-setup-not-picked control is beaten. That control is the same pattern failing a confirmation, so it shows the confirmations pick the better instances of a pattern. It does not show an edge over the market.

## Outer gates, added one at a time to V1

| Gate | n | E[R] | vs matched |
|---|---|---|---|
| none (V1) | 1,810 | +0.15 | −0.04 |
| + regime | 935 | +0.11 | −0.09 |
| + sector | 1,193 | +0.09 | −0.08 |
| + structure | 362 | +0.20 | −0.08 |
| + weekly MTF | 990 | +0.15 | −0.04 |

No outer gate adds value on its own; each one only cuts the sample. Combined (V2), they lift raw E[R] to +0.35. That is no better than matched stocks, because the gated days are simply good days for everything.

## Ablation from V3, removing one item at a time

| Removed | n | E[R] | vs matched |
|---|---|---|---|
| regime | 55 | +0.41 | +0.22 [−0.23, +0.72] |
| sector | 44 | +0.74 | +0.26 |
| structure | 80 | +0.37 | +0.07 [−0.26, +0.37] |
| weekly MTF | 40 | +0.77 | +0.32 |
| RSI | 39 | +0.83 | +0.41 |
| candle | 72 | +0.62 | +0.16 |
| Fib | 54 | +0.77 | +0.23 |
| each setup-specific critical | 37–70 | +0.53 to +0.80 | about +0.3 to +0.5, all CIs cross zero |

Structure and regime are the most load-bearing: removing either about halves E[R]. Sector, weekly MTF, RSI and Fib behave like noise; removing them changes E[R] little. Removing the candle check doubles n (37 → 72) at a modest cost in E[R]. Every one of the 41 setup-specific criticals is nearly irrelevant once the outer gates are in place; few of them bind on gated days. No ablation cell excludes zero against matched.

## Funnel (liquid symbol-days, every bar, cumulative)

| Setup | Detected | Criticals | Regime | Sector | Structure | MTF | RSI | Candle | Fib | R:R | After blackout / far entry |
|---|---|---|---|---|---|---|---|---|---|---|---|
| FVG_FILL | 26,359 | 709 | 355 | 272 | 66 | 64 | 53 | 35 | 23 | 17 | 14 |
| ORDER_BLOCK | 32,492 | 180 | 81 | 63 | 15 | 13 | 9 | 2 | 2 | 2 | 2 |
| BOS_RETEST | 16,340 | 1,515 | 776 | 592 | 149 | 141 | 137 | 15 | 7 | 6 | 6 |
| PULLBACK | 25,024 | 174 | 109 | 89 | 38 | 35 | 35 | 24 | 17 | 12 | 12 |
| LIQUIDITY_SWEEP | 11,610 | 649 | 253 | 187 | 34 | 31 | 25 | 6 | 3 | 2 | 2 |
| WYCKOFF_ACC | 5,354 | 93 | 37 | 26 | 4 | 4 | 4 | 0 | 0 | 0 | 0 |
| BO_PULLBACK | 1,387 | **0** | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

The sample dies in three places:

1. **The setup criticals** remove 94–99 % of detections.
2. **The structure gate** removes about 75 % of what is left.
3. **The candle check** removes most of BOS_RETEST and LIQUIDITY_SWEEP.

The two setups that never fired:

- **BO_PULLBACK** fails its criticals at every stage, even with no gates: base_exists fails in 86 % of detections (the base must be within 20 % and within 3 ATR deep), and pullback_volume and pullback_quality fail in most of the rest. The joint spec is too tight to occur on daily NSE data. It was not loosened.
- **WYCKOFF_ACC** fires 40 times at V1 (+0.27R, −0.20R vs matched). It fails at the candle check once gated.

## Per setup at V1 (setup mechanics only)

| Setup | n | E[R] | vs matched | Halves |
|---|---|---|---|---|
| BOS_RETEST | 728 | +0.09 | −0.05 [−0.18, +0.09] | +0.17 / +0.03 |
| LIQUIDITY_SWEEP | 416 | +0.15 | −0.06 [−0.17, +0.05] | +0.35 / +0.03 |
| FVG_FILL | 401 | +0.17 | +0.02 [−0.18, +0.21] | +0.28 / +0.07 |
| PULLBACK | 125 | +0.16 | −0.11 [−0.36, +0.14] | +0.41 / −0.03 |
| ORDER_BLOCK | 100 | +0.45 | −0.07 [−0.44, +0.35] | +1.09 / +0.12 |
| WYCKOFF_ACC | 40 | +0.27 | −0.20 | +0.96 / −0.19 |
| BO_PULLBACK | 0 | — | — | — |

The strongest setup × gate cell is FVG_FILL at V3: 13 trades, +1.13R, +0.79R vs matched with a 95 % range of 0.00 to +1.82, and BH q 0.26. That is far too few trades to mean anything. The pattern repeats across every setup: each one is positive in the first half and near zero in the second half (from Aug 2023).

## What this means

This is the sixth framing of the daily technical class (R-116, R-117/123, R-131, R-134/135, R-138, R-142/148), and it gives the same answer. Selected trades earn about what comparable stocks bought the same day earn. Gates make the average trade look better by selecting good market days, not good stocks.

# R-151 final seven-setup test, load-bearing gates only: result and FINAL VERDICT (23 Dec 2026)

Pre-registration: `r151_prereg_23dec.md` (commit 4251e88). Script: `research_21dec/r151_final.py`. Events: the R-148 cache, detectors unchanged.

Data: csv_clean, 512 current symbols, 2020–2026, survivor-only. Costs are 0.5 % of entry. BH FDR runs across 12 cells.

## Verdict

**FAIL: the seven setups are definitively closed.** No variant meets the decision rule, and no cell has BH q below 0.99.

The pattern the owner named as a fail condition shows clearly. As the sample grows, E[R] against matched stocks falls to zero and then below it:

| n | Variant | vs matched |
|---|---|---|
| 28 | R-142 | +0.50 |
| 159 | T3 | +0.03 |
| 213 | T2 | −0.04 |
| 3,582 | T1 | **−0.10, significantly negative** |

## Results (net R; controls as R-148, 95 % month-block CI)

| Variant | n | E[R] | vs matched | vs same trend | vs same sector | vs not picked | Halves (n: E[R]) | Years + | BH q |
|---|---|---|---|---|---|---|---|---|---|
| T1: structure + regime | 3,582 | +0.12 | **−0.10 [−0.17, −0.05]** | **−0.11 [−0.17, −0.05]** | **−0.09 [−0.15, −0.02]** | +0.00 [−0.10, +0.12] | 1,960: +0.23 / 1,622: −0.01 | 3/7 | 1.00 |
| T2: + setup criticals | 213 | +0.34 | −0.04 [−0.34, +0.25] | −0.01 [−0.34, +0.27] | +0.06 [−0.22, +0.34] | +0.21 [−0.14, +0.51] | 119: +0.50 / 94: +0.13 | 4/7 | 1.00 |
| T3: + R:R ≥ 1.5 | 159 | +0.37 | +0.03 [−0.36, +0.35] | +0.11 [−0.16, +0.38] | +0.13 [−0.19, +0.42] | +0.24 [−0.23, +0.62] | 90: +0.52 / 69: +0.18 | 4/7 | 1.00 |

### By size tier (T4)

| Cell | n | E[R] | vs matched |
|---|---|---|---|
| T1 large | 1,194 | +0.07 | −0.08 |
| T1 mid | 1,535 | +0.15 | −0.12 (CI excludes zero, negative) |
| T1 small | 853 | +0.15 | −0.10 |
| T2 large | 69 | +0.55 | +0.04 |
| T2 mid | 100 | +0.28 | +0.06 [−0.26, +0.40] |
| T2 small | 44 | +0.12 | −0.35 |
| T3 large | 52 | +0.64 | +0.05 |
| T3 mid | 74 | +0.44 | +0.30 [−0.11, +0.75] |
| T3 small | 33 | −0.18 | −0.58 |

No tier passes. Mid caps look best at T3, but that is 74 trades and the range crosses zero.

### By year (T1 E[R])

| 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| +0.50 | +0.24 | −0.43 | +0.56 | −0.22 | −0.30 | −0.57 |

The raw edge sits in 2020–2023 and has turned negative since.

### By setup (T1, vs matched)

All seven are negative:

| Setup | vs matched |
|---|---|
| BOS_RETEST | −0.08 |
| ORDER_BLOCK | −0.04 |
| LIQUIDITY_SWEEP | −0.11 |
| FVG_FILL | −0.22 |
| PULLBACK | −0.04 |
| BO_PULLBACK | −0.08 |
| WYCKOFF_ACC | −0.07 |

BO_PULLBACK fires here (114 trades) because T1 drops its own criticals.

## Record

This is the last test of the seven setups, per the owner's rule: one test, one verdict. The class is closed with no further iterations. The code stays in the repo as research only; there are no switches and nothing runs live.

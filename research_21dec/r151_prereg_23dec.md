# R-151 pre-registration: final seven-setup test, load-bearing gates only (23 Dec 2026, written before any run)

Source: the owner's file of 23 Dec 2026, section C. **The LAST test of the seven setups: one test, one verdict.** If it fails, the class is closed, with no further iterations.

## Fixed inputs

- **Detectors:** the R-142 detectors, unchanged (commit `18ac8bf`).
- **Events:** the cached R-148 event file (`/home/claude/r148/events.pkl`). It holds every core detection with its gate flags, computed from data up to the evaluation bar. Nothing is re-detected.
- **Data:** csv_clean, 512 current symbols, 2020–2026. **Survivor-only:** the survivor-free archive has no highs or lows before Oct 2026.
- **Costs:** 0.5 % of entry, the midpoint of the owner's 0.43–0.63 % range. The same number has been used in every R-test since R-131.
- **Kept in every variant:** the Rs 10 crore liquidity floor, the earnings blackout, the 3 % far-entry rule, the cooldown, one setup per symbol-day, the Section 5 fills and the R-142 exits.

## Variants

| Variant | Required |
|---|---|
| T1 | core pattern detected (the detector returned a setup) + STRUCTURE + REGIME. No sector, weekly, RSI, candle, Fib, R:R or setup-specific criticals. |
| T2 | T1 + every setup-specific critical (the pattern's own confirmations, for example retest holds and BOS volume) |
| T3 | T2 + R:R ≥ 1.5 (the R-142 Phase 7 rule) |
| T4 | T1–T3 per size tier, by 20-day traded-value rank on the evaluation bar within the 512-name list: large 1–100, mid 101–250, small 251–512 |

Definitions are as in R-148. In T1 and T2, T1 is the setup's target if it is at least 1.5R away, else entry + 1.5R. T2 equals R-148 "V2 without sector and weekly".

## Controls (as R-148)

- **Matched random:** same sector, same ATR tercile and same turnover tercile.
- **Same trend.**
- **Same sector.**
- **Same setup not picked:** the same setup detected, failing the variant's required set.

## Statistics

- Month-block bootstrap 95 % CI.
- One-sided p against matched random.
- **BH FDR at q = 0.10** across all 12 cells (T1–T3 all tiers, plus T1–T3 × 3 tiers).
- Halves split at 1 Aug 2023.
- Years 2020–2026, needing at least 5 of 7 positive.

## Decision rule (the owner's)

**Candidate for shadow:** any variant with n ≥ 100, a CI that excludes zero against all four controls, both halves positive, years positive in at least 5 of 7, and BH q ≤ 0.10. A shadow spec would then be pre-registered and proposed.

**Otherwise:** the seven setups are definitively closed, with no further iterations. This also applies if E[R] falls toward zero as n grows, or stays negative.

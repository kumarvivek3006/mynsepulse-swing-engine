# R-148 pre-registration: seven-setup gate diagnostic (23 Dec 2026, written before any run)

Source: the owner's file of 23 Dec 11:24 IST, Decision 2. **DIAGNOSTIC ONLY**: no result here flips anything live or counts as a "pass". It informs the next decision.

Code base: the R-142 detectors as committed in `18ac8bf` (`surge_pivot_detector.py`, `surge_setup_detectors.py`). The detectors are unchanged. The script is `research_21dec/r148_diag.py`, which reuses `sim`, `fill` and `levels` from `r142_setup_test.py`.

## Data

`/home/claude/csv_clean`: 512 symbols of today's list, adjusted OHLC, Dec 2018 to Dec 2026.

The owner's file calls this sample survivor-free. **It is not.** It is survivor-only. The survivor-free bhavcopy archive has no highs or lows before Oct 2026, so it cannot drive the pivot-based setups. This limitation is stated in every table.

Evaluation starts at bar 262 (about Jan 2020), so the years are 2020 to 2026, seven in all.

## Gate flags (computed on the evaluation bar t, from data up to t)

| Flag | Definition |
|---|---|
| REGIME | R-134 Gate 1 (`surge_gates.Gates.g1`) |
| SECTOR | sector composite not weak: composite ≥ its 200-day average AND not in the bottom 3 of 11 by 63-day return |
| STRUCTURE | close > 50d > 200d, 50d rising over 20 sessions, 200d rising, 20 EMA > 50d, the last three 5-5 pivot lows rising with the newest within 20 sessions, Weinstein stage not 3 or 4 |
| MTF | weekly close > 20w SMA, 10w EMA > 20w SMA, and 13-week return > NIFTY 500 |
| RSI | RSI(14) between 50 and 75 |
| CANDLE / FIB | the R-142 critical flags `candle_pattern` and `fib_confluence` |
| SETUP | every setup-specific critical in the detector's `crit` dict (all except `rsi_zone`, `candle_pattern`, `fib_confluence`) |
| RR | the R-142 Phase 7 rule (a next pivot high below 1.5R rejects) |

LIQUIDITY (20-day turnover ≥ Rs 10 Cr) is a **tradeability floor in every variant**, not a gate under test. Also kept in every variant: the earnings blackout (results in T+1..T+5, board meeting in T+1..T+3), entry not more than 3 % above the close, the per-setup cooldown, one setup per symbol-day (best R:R, then the Section 4 order), the Section 5 fills, and the R-142 exits.

## Variants

| Variant | Required flags |
|---|---|
| V1 | SETUP |
| V2 | SETUP + REGIME + SECTOR + STRUCTURE + MTF |
| V3 | V2 + RSI + CANDLE + FIB |
| V4 | V3 + RR (the R-142 baseline) |

V5 is an ablation from V3: drop one item at a time, for REGIME, SECTOR, STRUCTURE, MTF, RSI, CANDLE and FIB, and for each setup-specific critical name.

In V1 to V3, T1 is the setup's target if it lies above entry by at least 1.5R. Otherwise T1 is entry + 1.5R, with no rejection. T2 follows R-142.

Additive steps are also reported from V1, adding one outer gate at a time (V1 + REGIME, V1 + SECTOR, V1 + STRUCTURE, V1 + MTF), to show what each outer gate does to n and E[R].

## Controls (per fired trade)

- **Matched random:** same sector, same ATR tercile and same turnover tercile on the day.
- **Same trend:** close > 50d > 200d, 50d rising, 200d rising.
- **Same sector.**
- **Same setup, not picked:** the same setup detected on the same kind of day but failing the variant's required flags.

The not-picked control is simulated with the same exits and its own levels, T1 at a minimum of 1.5R.

The first three controls take up to 5 draws per trade: entry at the next open, with the same risk in ATR multiples, the same R multiples and the same hold.

## Statistics

- E[R] net of 0.5 % costs.
- Month-block bootstrap 95 % CI of the trade-minus-control difference (5,000 draws).
- One-sided p (share of draws ≤ 0) against matched random, used for BH.
- Halves split at 1 Aug 2023.
- Year stability: at least 5 of 7 years positive.
- BH FDR at q = 0.10 across ALL diagnostic cells: V1 to V4 × (all setups + 7 setups), plus V5 and the additive steps on all setups.

**Diagnostic "edge" flag:** n ≥ 100, the CI excludes zero against all four controls, both halves positive, at least 5 of 7 years positive, and BH q ≤ 0.10. It is reported, never acted on.

## Funnel

For each setup, the number of detected setups (core found) passing each flag cumulatively, in the order SETUP, REGIME, SECTOR, STRUCTURE, MTF, RSI, CANDLE, FIB, RR, blackout and far-entry, then fired and filled. The funnel counts every bar, not a 1-in-5 sample.

It also answers the owner's question on BO_PULLBACK and WYCKOFF_ACC: do they fire at V1?

## Interpretation matrix (copied from the owner's file)

| Result | Meaning |
|---|---|
| V1 edge | Setup mechanics work; next, find the minimal gate set that keeps the edge. |
| V1 fails, V3 passes | Confirmations are load-bearing. |
| V1, V3 fail, V4 passes | Full sequence validated. |
| All fail | No cost-surviving edge in these setups, even with relaxed gates. |
| V1 edge, V2 fails | The outer gates kill the alpha. |

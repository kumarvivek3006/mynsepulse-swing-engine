# SUE earnings test re-checked on corrected prices (R-137, 23 Dec 2026)

**Result: the earnings-drift finding survives, and its weak point improves.** The archive's previous close is not adjusted for many bonus issues and splits. Correcting that changed 370 days in 316 stocks. The long side still beats matched stocks at 60 and 120 sessions, and the recent half is now stronger at 120 sessions.

Top-tenth earnings surprise, bought the session after filing; net excess over matched random stocks, survivor-free, 675 trades:

| Hold | R-115 (uncorrected) | Corrected | Corrected, seeds 7 and 21 |
|---|---|---|---|
| 60 sessions | +2.51 % [+0.96, +4.04] | +2.59 % [+0.89, +4.59] | +2.05 % / +2.85 % |
| 120 sessions | +3.78 % [+1.69, +6.03] | +3.02 % [+0.86, +5.60] | +3.01 % / +2.85 % |
| 250 sessions | -0.14 % [-4.26, +4.42] | +1.03 % [-3.17, +4.90] | +2.01 % / +2.15 % |

At 60 and 120 sessions the interval excludes zero with all three seeds. At 250 it never does.

| 120-session hold | First half | Second half (from Aug 2023) |
|---|---|---|
| Long top tenth, R-115 | +5.43 % [+2.80, +8.01] | +2.68 % [+0.12, +6.10] |
| Long top tenth, corrected | +2.45 % [-0.94, +5.65] | **+3.76 % [+0.72, +7.42]** |
| Long minus short, R-115 | +8.99 % | +3.04 % [-0.93, +8.17] |
| Long minus short, corrected | +5.98 % [+1.10, +10.01] | **+6.27 % [+1.15, +11.92]** |

- **Avoid list:** the bottom tenth now trails matched stocks by 2.84 % at 120 sessions [-5.44, -0.35] (seeds: -1.84 %, -3.00 %; two of the three exclude zero).
- **Price reaction to results** (the four days around the results date, top minus bottom tenth) moved most: at 120 sessions +4.15 % became +6.48 % [+1.92, +11.09], and at 250 sessions +6.22 % became +15.87 % [+8.43, +24.89]. All three seeds exclude zero at both holds. More of it comes from the losing side, which can be avoided but not easily shorted for months. Long only, it is weaker: +2.92 % at 120 sessions, and only one of three seeds excludes zero.

## What this does and does not mean

This is the only finding in the project that beats matched stocks on survivor-free data in the recent half. It is an average edge of about 3 % per trade over six months, long only, before position limits. It was concentrated in less liquid names in R-115, and that split needs a fresh read. SUE events exist only for filings from 2020 to April 2025, because the NSE listing stops there; the integrated-filing backfill now running is what extends it.

## The fault

`PREVCLOSE` was assumed to be exchange-adjusted (handover Section 6.7). On listed bonus and split dates it was unadjusted in 79 of 80 cases. The fix treats a listed ex-date with an open more than 12 % away from the previous close, or any overnight gap past -30 % / +43 %, as a corporate action and removes the gap. Demergers are removed too. Bonus issues smaller than about 2:5 in names outside our corporate-actions list are still missed.

The factor study of 21 Dec (R-116) used the same prices and has NOT been re-run. Scripts and full tables: `research_21dec/r137_sue/`.

# Stage 1 alone, D1-on replay validation (R-115 item 3)

Stage 1 = the D1 conversion `stage_graduate_to_core` (a below-tier row graduated into the core desk), taken exactly as the live D1 does. Spread = trade R minus the mean R of its own matched placebo controls (same day, industry, ATR and turnover quintile, same stop and targets, next-open entry, same exit and costs), as in every earlier replay. Duplicates (symbol, entry bar, horizon) are counted once. CI = month-block bootstrap. Halves: selection to 2023-06-30, confirmation from 2023-08-01.

## g0+g2 (the earlier grids): 290431 surfaced rows, 1134 report days (2019-12-27 .. 2026-12-14)

| cohort | filled n | E[R] raw | spread vs matched random, CI | selection half | confirmation half |
|---|---|---|---|---|---|
| **Stage 1 alone** (only stage_graduate_to_core) | 170 | +0.652 | +0.562 [+0.143, +1.045] n=170 | +0.534 [-0.538, +1.048] n=36 (n<100: inconclusive) | +0.509 [-0.062, +1.074] n=131 |
| Stage 1 in any combination | 5157 | -0.073 | -0.128 [-0.232, -0.015] n=5157 | -0.164 [-0.350, +0.019] n=2006 | -0.083 [-0.214, +0.050] n=2979 |
| conversion: below_tier_cut | 9478 | +0.078 | -0.092 [-0.189, +0.004] n=9478 | -0.267 [-0.393, -0.140] n=3583 | +0.052 [-0.059, +0.161] n=5556 |
| conversion: below_tier_cut+not_actionable | 12419 | +0.112 | -0.090 [-0.153, -0.024] n=12419 | -0.161 [-0.261, -0.078] n=5541 | -0.026 [-0.115, +0.057] n=6702 |
| conversion: below_tier_cut+not_actionable+stage_graduate_to_core | 3689 | -0.065 | -0.142 [-0.258, -0.016] n=3689 | -0.081 [-0.292, +0.137] n=1578 | -0.170 [-0.306, -0.013] n=2025 |
| conversion: below_tier_cut+stage_graduate_to_core | 1042 | -0.247 | -0.202 [-0.351, -0.012] n=1042 | -0.564 [-0.823, -0.281] n=333 | +0.026 [-0.167, +0.216] n=626 |
| conversion: not_actionable | 16629 | +0.074 | -0.109 [-0.180, -0.043] n=16629 | -0.184 [-0.292, -0.074] n=7343 | -0.040 [-0.122, +0.037] n=8943 |
| conversion: not_actionable+stage_graduate_to_core | 256 | +0.023 | -0.082 [-0.361, +0.231] n=256 | -0.569 [-1.173, +0.184] n=59 (n<100: inconclusive) | +0.064 [-0.215, +0.382] n=197 |
| all converted rows | 43683 | +0.068 | -0.102 [-0.163, -0.051] n=43683 | -0.191 [-0.280, -0.103] n=18473 | -0.020 [-0.081, +0.036] n=24180 |
| natural rows | 18363 | +0.105 | -0.049 [-0.114, +0.015] n=18363 | -0.130 [-0.252, -0.013] n=6712 | +0.008 [-0.057, +0.082] n=11076 |

Stage 1 alone by horizon and by year:

| slice | filled n | E[R] raw | spread vs random, CI |
|---|---|---|---|
| horizon medium | 69 | +0.956 | +0.852 [+0.364, +1.410] n=69 (n<100: inconclusive) |
| horizon near | 101 | +0.445 | +0.364 [-0.124, +0.873] n=101 |
| 2020 | 19 | +1.609 | +0.830 [-1.389, +1.422] n=19 (n<100: inconclusive) |
| 2021 | 3 | +1.737 | -1.282 n=3 (n<100: inconclusive) |
| 2022 | 3 | -1.068 | +0.046 n=3 (n<100: inconclusive) |
| 2023 | 26 | +1.746 | +1.065 [-0.455, +1.912] n=26 (n<100: inconclusive) |
| 2024 | 17 | +1.656 | +0.988 [-0.667, +2.139] n=17 (n<100: inconclusive) |
| 2025 | 49 | -0.030 | +0.659 [+0.044, +1.267] n=49 (n<100: inconclusive) |
| 2026 | 53 | +0.118 | +0.126 [-0.613, +1.354] n=53 (n<100: inconclusive) |

Distinct symbols 112, distinct report days 195 among the surfaced Stage 1 rows.

## g1 (new, independent dates): 145520 surfaced rows, 568 report days (2019-12-24 .. 2026-12-10)

| cohort | filled n | E[R] raw | spread vs matched random, CI | selection half | confirmation half |
|---|---|---|---|---|---|
| **Stage 1 alone** (only stage_graduate_to_core) | 96 | +0.691 | +0.461 [-0.001, +0.942] n=96 (n<100: inconclusive) | +0.897 [-0.689, +1.848] n=17 (n<100: inconclusive) | +0.256 [-0.170, +0.781] n=76 (n<100: inconclusive) |
| Stage 1 in any combination | 2565 | -0.062 | -0.156 [-0.283, -0.030] n=2565 | -0.148 [-0.391, +0.054] n=987 | -0.151 [-0.314, +0.013] n=1494 |
| conversion: below_tier_cut | 4800 | +0.089 | -0.095 [-0.196, +0.019] n=4800 | -0.318 [-0.452, -0.179] n=1832 | +0.076 [-0.048, +0.205] n=2804 |
| conversion: below_tier_cut+not_actionable | 6167 | +0.131 | -0.081 [-0.158, +0.002] n=6167 | -0.147 [-0.245, -0.041] n=2743 | -0.021 [-0.155, +0.101] n=3327 |
| conversion: below_tier_cut+not_actionable+stage_graduate_to_core | 1830 | -0.070 | -0.175 [-0.325, -0.022] n=1830 | -0.076 [-0.333, +0.157] n=766 | -0.234 [-0.408, -0.020] n=1022 |
| conversion: below_tier_cut+stage_graduate_to_core | 501 | -0.229 | -0.250 [-0.476, -0.023] n=501 | -0.527 [-0.916, -0.077] n=170 | -0.067 [-0.345, +0.194] n=292 |
| conversion: not_actionable | 8231 | +0.086 | -0.073 [-0.148, +0.011] n=8231 | -0.140 [-0.281, -0.016] n=3666 | +0.001 [-0.095, +0.094] n=4381 |
| conversion: not_actionable+stage_graduate_to_core | 138 | +0.128 | +0.010 [-0.320, +0.347] n=138 | -0.381 [-1.357, +0.441] n=34 (n<100: inconclusive) | +0.137 [-0.180, +0.439] n=104 |
| all converted rows | 21763 | +0.082 | -0.090 [-0.154, -0.032] n=21763 | -0.178 [-0.272, -0.086] n=9228 | -0.007 [-0.075, +0.060] n=12006 |
| natural rows | 9244 | +0.109 | -0.020 [-0.096, +0.047] n=9244 | -0.127 [-0.248, -0.024] n=3390 | +0.061 [-0.026, +0.153] n=5547 |

Stage 1 alone by horizon and by year:

| slice | filled n | E[R] raw | spread vs random, CI |
|---|---|---|---|
| horizon medium | 39 | +0.979 | +0.674 [+0.156, +1.207] n=39 (n<100: inconclusive) |
| horizon near | 57 | +0.494 | +0.315 [-0.165, +0.832] n=57 (n<100: inconclusive) |
| 2020 | 9 | +2.784 | +1.693 [-2.304, +2.322] n=9 (n<100: inconclusive) |
| 2021 | 2 | +1.201 | -1.801 n=2 (n<100: inconclusive) |
| 2022 | 1 | -1.073 | +0.004 n=1 (n<100: inconclusive) |
| 2023 | 13 | +1.901 | +1.027 [-0.362, +2.307] n=13 (n<100: inconclusive) |
| 2024 | 11 | +1.364 | +0.737 [-0.889, +2.058] n=11 (n<100: inconclusive) |
| 2025 | 26 | -0.193 | +0.325 [-0.110, +0.790] n=26 (n<100: inconclusive) |
| 2026 | 34 | +0.154 | +0.079 [-0.667, +1.025] n=34 (n<100: inconclusive) |

Distinct symbols 83, distinct report days 98 among the surfaced Stage 1 rows.

## all three pooled: 435951 surfaced rows, 1135 report days (2019-12-24 .. 2026-12-14)

| cohort | filled n | E[R] raw | spread vs matched random, CI | selection half | confirmation half |
|---|---|---|---|---|---|
| **Stage 1 alone** (only stage_graduate_to_core) | 170 | +0.652 | +0.562 [+0.094, +1.046] n=170 | +0.534 [-0.414, +1.080] n=36 (n<100: inconclusive) | +0.509 [-0.059, +1.077] n=131 |
| Stage 1 in any combination | 5157 | -0.073 | -0.128 [-0.233, -0.013] n=5157 | -0.164 [-0.361, +0.019] n=2006 | -0.083 [-0.211, +0.055] n=2979 |
| conversion: below_tier_cut | 9478 | +0.078 | -0.092 [-0.188, +0.005] n=9478 | -0.267 [-0.397, -0.114] n=3583 | +0.052 [-0.062, +0.170] n=5556 |
| conversion: below_tier_cut+not_actionable | 12419 | +0.112 | -0.090 [-0.152, -0.031] n=12419 | -0.161 [-0.262, -0.070] n=5541 | -0.026 [-0.110, +0.058] n=6702 |
| conversion: below_tier_cut+not_actionable+stage_graduate_to_core | 3689 | -0.065 | -0.142 [-0.266, -0.024] n=3689 | -0.081 [-0.313, +0.113] n=1578 | -0.170 [-0.313, -0.029] n=2025 |
| conversion: below_tier_cut+stage_graduate_to_core | 1042 | -0.247 | -0.202 [-0.373, -0.034] n=1042 | -0.564 [-0.830, -0.270] n=333 | +0.026 [-0.177, +0.232] n=626 |
| conversion: not_actionable | 16629 | +0.074 | -0.109 [-0.173, -0.038] n=16629 | -0.184 [-0.299, -0.069] n=7343 | -0.040 [-0.122, +0.032] n=8943 |
| conversion: not_actionable+stage_graduate_to_core | 256 | +0.023 | -0.082 [-0.376, +0.220] n=256 | -0.569 [-1.207, +0.166] n=59 (n<100: inconclusive) | +0.064 [-0.213, +0.390] n=197 |
| all converted rows | 43683 | +0.068 | -0.102 [-0.156, -0.051] n=43683 | -0.191 [-0.283, -0.107] n=18473 | -0.020 [-0.081, +0.036] n=24180 |
| natural rows | 18363 | +0.105 | -0.049 [-0.116, +0.016] n=18363 | -0.130 [-0.249, -0.016] n=6712 | +0.008 [-0.065, +0.081] n=11076 |

Stage 1 alone by horizon and by year:

| slice | filled n | E[R] raw | spread vs random, CI |
|---|---|---|---|
| horizon medium | 69 | +0.956 | +0.852 [+0.327, +1.474] n=69 (n<100: inconclusive) |
| horizon near | 101 | +0.445 | +0.364 [-0.125, +0.872] n=101 |
| 2020 | 19 | +1.609 | +0.830 [-1.389, +1.422] n=19 (n<100: inconclusive) |
| 2021 | 3 | +1.737 | -1.282 n=3 (n<100: inconclusive) |
| 2022 | 3 | -1.068 | +0.046 n=3 (n<100: inconclusive) |
| 2023 | 26 | +1.746 | +1.065 [-0.277, +1.878] n=26 (n<100: inconclusive) |
| 2024 | 17 | +1.656 | +0.988 [-1.117, +2.139] n=17 (n<100: inconclusive) |
| 2025 | 49 | -0.030 | +0.659 [+0.092, +1.312] n=49 (n<100: inconclusive) |
| 2026 | 53 | +0.118 | +0.126 [-0.585, +1.276] n=53 (n<100: inconclusive) |

Distinct symbols 112, distinct report days 195 among the surfaced Stage 1 rows.

## Findings (21 Dec 2026, R-115 item 3; research only, no live change)

1. **Stage 1 alone reproduces: +0.562R spread vs matched random [+0.143, +1.045], n = 170** (112 symbols, 195 report days; E[R] raw +0.652). It is the only D1 conversion with a positive spread. Every other conversion, alone or combined with Stage 1, is negative: below_tier_cut -0.09, not_actionable -0.11, below_tier_cut+not_actionable -0.09, the combinations containing Stage 1 -0.08 to -0.20, all converted rows -0.10, natural rows -0.05. Stage 1 added to another conversion is NOT positive (-0.128 over 5,157 trades): the effect exists only when Stage 1 is the sole reason a row is surfaced.
2. **Both halves point the same way but neither is significant on its own:** selection half +0.534 [-0.538, +1.048] (n = 36), confirmation half +0.509 [-0.062, +1.074] (n = 131). By horizon: medium +0.852 [+0.327, +1.474] (n = 69), near +0.364 [-0.125, +0.872] (n = 101).
3. **Per year it is thin and lumpy:** 2020 +0.83 (n = 19), 2021 -1.28 (n = 3), 2022 +0.05 (n = 3), 2023 +1.07 (n = 26), 2024 +0.99 (n = 17), 2025 +0.66 (n = 49, the only year whose CI excludes 0), 2026 +0.13 (n = 53). 60% of the trades are from 2025-2026; there are almost none in the 2021-2022 downturn, so the bear-market behaviour is untested. Every yearly cell is under n = 100.
4. **The third grid (g1) is not independent evidence.** It replays the same report days (the pooled set has 1,135 report days against 1,134 for g0+g2) and finds 96 Stage 1 trades, every one already among the 170 (the pooled count is still 170). Alone it gives +0.461 [-0.001, +0.942]. It confirms the result does not depend on which days the grid samples, nothing more.
5. **Verdict: promising but under-sampled.** The sign is consistent (both halves, both horizons, 6 of 7 years), it beats every other conversion, and the live D1 already carries Stage 1 at the 0.25R floor. A claim of an edge needs more than 170 trades from 195 days with a lumpy year profile; the confirmation half's interval touches zero. Recommendation: no change to the live D1; let Stage 1 accrue in the live ledger (the forward sample is the only fully independent test), and re-read at about 100 forward closed Stage 1 trades. Known issue 51 stays open.

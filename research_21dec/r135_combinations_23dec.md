# Combination cells (R-135, 23 Dec 2026)

**Result: none of the 12 combinations passes the bar, so nothing goes live.** Three cannot be measured (under 100 trades). Taking profit at 1.5R makes the sequence worse, not better. Rules were committed before the first run (`research_21dec/r135_prereg_23dec.md`, commit `52965da`).

## In short

| Cell | Verdict | Why |
|---|---|---|
| a pocket pivot + top-3 sector + risk-on | fail | 1,015 trades; no better than its own sector (-0.004R) |
| b tight-base breakout + strong RS | unmeasurable | 23 trades |
| c Stage 1 spring, strong reclaim | unmeasurable | 11 trades |
| d pullback + weekly + 38-50 % + RS > 80 | fail | 128 trades; about zero against every control |
| e event + results date + gap > 6 % + 8x volume | unmeasurable | 44 trades |
| f top against bottom confidence quarter | fail | 12,614 against 10,905 trades; the top quarter is not better (-0.011R [-0.068, +0.045]) |
| g top against bottom RS quarter of the eligible pool | fail | -0.043R [-0.295, +0.232] against matched stocks |
| h pocket pivots, top volume-ratio quarter | fail, the nearest miss | 1,245 trades; positive in both halves against all three controls and in 6 of 7 years, but only the same-sector interval excludes zero |
| i portfolio (1 per sector, 5 open) | fail | 121 trades; 6.6 % a year against 5.7 % for matched-random portfolios (72nd percentile) |
| j no weekly gate | fail | 555 trades; same as the full sequence, already seen in R-134 |
| 11 T1 at 1.5R, rest trails | fail | gives up 0.165R a trade [-0.253, -0.080] |
| 11b 1.5R, rest to 2R / 3R / 5R | fail | gives up 0.279R / 0.236R / 0.200R a trade, all clear of zero |

**On 11 and 11b:** T1 is hit more often (37 % against 24 %), but wins only rise from 47 % to 50 % of trades, and the large winners that pay for the losses are cut. The more the runner is capped, the worse it gets.

**On h:** sixteen cells and versions were read, so one near-miss is expected by chance. It is worth watching in the forward shadow, not trading.

| cell | n | E[R] net | vs matched | vs same trend | vs same sector | halves (matched) | halves (trend) | halves (sector) | years up | win % | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a pocket pivot, top-3 sector, risk-on | 1,015 | +0.414 [+0.171, +0.654] | +0.072 [-0.047, +0.200] | +0.089 [-0.024, +0.199] | -0.004 [-0.118, +0.118] | +0.08 / +0.06 | +0.12 / +0.05 | -0.03 / +0.03 | 3/7 | 44 | fail: interval, halves, years |
| b breakout, tight base, RS top quarter | 23 | +0.475 [+0.011, +0.963] | +0.279 [-0.168, +0.802] | +0.010 [-0.457, +0.528] | +0.227 [-0.195, +0.694] | +0.03 / +0.53 | +0.02 / +0.00 | +0.05 / +0.46 | 0/0 | 61 | unmeasurable |
| c spring, Stage 1, strong reclaim | 11 | +0.684 [-0.376, +1.928] | +1.082 [-0.018, +2.106] | +0.509 [-0.683, +1.720] | +0.468 [-0.623, +1.499] | +1.72 / +0.81 | +1.77 / +0.04 | +1.04 / +0.25 | 0/0 | 55 | unmeasurable |
| d pullback, weekly, 38-50 %, RS > 80 | 128 | +0.150 [-0.072, +0.372] | +0.007 [-0.213, +0.220] | -0.032 [-0.254, +0.188] | +0.045 [-0.174, +0.252] | -0.06 / +0.07 | -0.09 / +0.02 | -0.06 / +0.13 | 3/7 | 52 | fail: interval, halves, years |
| e event, results date, gap > 6 %, 8x volume | 44 | +0.210 [-0.165, +0.580] | +0.051 [-0.279, +0.356] | +0.090 [-0.228, +0.386] | +0.177 [-0.167, +0.483] | +0.20 / +0.02 | +0.49 / +0.00 | +0.22 / +0.17 | 1/2 | 52 | unmeasurable |
| f confidence, top quarter of cohort | 12,614 | +0.164 [+0.030, +0.299] | +0.028 [-0.016, +0.071] | -0.019 [-0.055, +0.015] | +0.004 [-0.043, +0.048] | -0.01 / +0.07 | -0.04 / +0.00 | -0.06 / +0.06 | 4/8 | 41 | fail: interval, halves, years |
| f bottom quarter | 10,905 | +0.213 [+0.054, +0.374] | +0.040 [+0.009, +0.072] | +0.036 [-0.007, +0.079] | +0.072 [+0.033, +0.112] | +0.04 / +0.04 | +0.08 / -0.00 | +0.09 / +0.05 | 5/8 | 44 |  |
| g RS top quarter of eligible pool | 849 | +0.376 [+0.089, +0.684] | -0.033 [-0.206, +0.147] | +0.123 [-0.027, +0.286] | +0.078 [-0.073, +0.240] | -0.12 / +0.07 | +0.14 / +0.10 | -0.02 / +0.19 | 5/7 | 45 | fail: interval, halves |
| g bottom quarter | 754 | +0.212 [-0.008, +0.419] | +0.010 [-0.203, +0.241] | -0.041 [-0.225, +0.162] | -0.046 [-0.217, +0.135] | -0.04 / +0.07 | -0.05 / -0.03 | -0.09 / +0.00 | 5/7 | 42 |  |
| h pocket pivot, volume ratio top quarter | 1,245 | +0.402 [+0.242, +0.570] | +0.089 [-0.031, +0.205] | +0.095 [-0.005, +0.203] | +0.113 [+0.017, +0.216] | +0.10 / +0.08 | +0.08 / +0.11 | +0.08 / +0.14 | 6/7 | 49 | fail: interval |
| h bottom quarter | 1,261 | +0.323 [+0.127, +0.521] | +0.035 [-0.080, +0.149] | -0.039 [-0.138, +0.057] | +0.008 [-0.085, +0.104] | +0.02 / +0.05 | -0.09 / +0.00 | -0.06 / +0.06 | 4/7 | 40 |  |
| j no weekly gate (seen before) | 555 | +0.435 [+0.208, +0.639] | +0.012 [-0.136, +0.187] | +0.144 [+0.015, +0.300] | +0.042 [-0.073, +0.191] | +0.07 / -0.07 | +0.21 / +0.05 | +0.01 / +0.09 | 5/7 | 47 | fail: interval, halves |
| reference: R-134 full sequence | 534 | +0.425 [+0.211, +0.635] | +0.003 [-0.156, +0.194] | +0.120 [-0.031, +0.291] | +0.038 [-0.093, +0.192] | +0.05 / -0.07 | +0.17 / +0.05 | -0.01 / +0.10 | 5/7 | 47 | reference |
| 11 T1 at 1.5R, rest trails | 534 | +0.259 [+0.095, +0.405] | -0.010 [-0.135, +0.139] | +0.062 [-0.036, +0.186] | -0.001 [-0.118, +0.133] | +0.03 / -0.06 | +0.10 / +0.01 | -0.04 / +0.06 | 5/7 | 50 | fail: interval, halves |
| 11b 1.5R, rest to 2R | 534 | +0.146 [+0.001, +0.277] | -0.048 [-0.126, +0.045] | +0.025 [-0.046, +0.105] | -0.026 [-0.111, +0.064] | -0.08 / +0.00 | +0.02 / +0.03 | -0.10 / +0.08 | 4/7 | 50 | fail: interval, halves, years |
| 11b 1.5R, rest to 3R | 534 | +0.189 [+0.041, +0.324] | -0.030 [-0.114, +0.068] | +0.044 [-0.032, +0.134] | -0.016 [-0.106, +0.080] | -0.07 / +0.03 | +0.03 / +0.07 | -0.11 / +0.11 | 3/7 | 50 | fail: interval, halves, years |
| 11b 1.5R, rest to 5R | 534 | +0.225 [+0.064, +0.365] | -0.028 [-0.118, +0.081] | +0.042 [-0.035, +0.130] | -0.013 [-0.102, +0.087] | -0.03 / -0.02 | +0.05 / +0.03 | -0.08 / +0.08 | 4/7 | 50 | fail: interval, halves, years |

## Top minus bottom quarter (spread over matched stocks; months resampled together)

| cell | raw E[R] difference | difference in spread vs matched | vs same trend |
|---|---|---|---|
| f | -0.049 [-0.110, +0.013] | -0.011 [-0.068, +0.045] | -0.055 [-0.124, +0.015] |
| g | +0.164 [-0.085, +0.418] | -0.043 [-0.295, +0.232] | +0.163 [-0.131, +0.428] |
| h | +0.078 [-0.086, +0.235] | +0.054 [-0.119, +0.219] | +0.135 [-0.013, +0.290] |

## Exit variants against the R-134 exit, the same trades (paired)

| variant | trades | E[R] net | T1 hit % | win % | median R | minus the R-134 exit |
|---|---|---|---|---|---|---|
| reference: R-134 full sequence | 534 | +0.425 | 24 | 47 | -0.20 |  |
| 11 T1 at 1.5R, rest trails | 534 | +0.259 | 37 | 50 | -0.08 | -0.165 [-0.253, -0.080] |
| 11b 1.5R, rest to 2R | 534 | +0.146 | 37 | 50 | -0.08 | -0.279 [-0.411, -0.151] |
| 11b 1.5R, rest to 3R | 534 | +0.189 | 37 | 50 | -0.08 | -0.236 [-0.362, -0.118] |
| 11b 1.5R, rest to 5R | 534 | +0.225 | 37 | 50 | -0.08 | -0.200 [-0.312, -0.101] |

## Cell i, portfolio (max 5 open, 1 per sector, 1 % risk each)

121 of 534 trades taken. Per trade +0.386 [-0.028, +0.904]; vs matched +0.048 [-0.379, +0.616], same trend +0.161 [-0.253, +0.735], same sector +0.084 [-0.300, +0.618]; years up 4/6; verdict: fail: ci, halves.

Growth 6.6 % a year, worst drawdown on closed trades 8.2 %. 200 matched-random portfolios in the same slots: median 5.7 % a year (5th to 95th percentile 3.0 to 8.7), median drawdown 12.8 %. The sequence ranks at the 72th percentile.

## Limits

Same 2018 to 2026 sample as R-134, today's stock list, a mostly rising market. A pass here would only have made a candidate. Cell f's confidence is a rank average of RS, volume ratio, close position and price action over every same-trend stock, because too few setups fire together to form quarters. The bar's last leg (3 forward sessions) checks that logging works: no trade closes in 3 sessions.

The portfolio curve books each trade at its exit and caps a position at 20 % of equity, so the drawdown is on closed trades only.

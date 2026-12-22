# State machine test (R-138 to R-141, 23 Dec 2026)

**Result: no state x trigger cell passes. The full confirmation lists do not pick better trades than the same setups that fail them, and no cell beats comparable stocks bought the same day.** Rules were committed before any code was written (`research_21dec/r138_prereg_23dec.md`, commit `c38e8e6`). Nothing live changed.

| Cell | Fired (7 years) | vs matched random | vs same setup not picked | Verdict |
|---|---|---|---|---|
| S1 spring | 132 | +0.140R [-0.124, +0.480] | -0.207R [-0.562, +0.141] | fail |
| S1 200-day reclaim | 330 | +0.023R | +0.108R | fail |
| S2 breakout | 43 | -0.015R | +0.109R | unmeasurable |
| S2 pocket pivot | 1,100 | -0.066R | -0.087R | fail |
| S2 pullback | 293 | **-0.184R [-0.301, -0.063]** | -0.132R | fail |
| S2 episodic pivot | 24 | -0.238R | +0.113R | unmeasurable |
| S2 flag | 122 | -0.052R | +0.009R | fail |
| S2 cup with handle | 12 | -0.120R | -0.181R | unmeasurable |
| S3 pullback | 600 | +0.085R [-0.051, +0.227] | +0.133R [-0.017, +0.295] | fail, the nearest |

After correcting for nine cells (Benjamini-Hochberg), no cell comes close (q = 1.00 for all).

## What it shows

1. **The critical confirmations do not add value.** The control the file calls key, the same setup in the same state failing at least one critical, does as well as the fired trades in every cell (eight of the nine intervals include zero). Of about 50 single-critical checks, two clear zero (S3 pullback's regime check, +0.291R [+0.014, +0.571]; S1 reclaim's base check on 13 trades), which is about what chance gives.
2. **The state premise does not hold in this sample.** Late Stage 2 stocks beat the NIFTY 500 by 4.9 % over the next 60 sessions; early Stage 2 by 2.5 %; Stage 4 downtrends by 2.1 % (all on today's list, which flatters the weak states most). Mature trends did better than fresh ones, and the classifier does not separate good stocks from bad.
3. **Ten criticals strangle the best-known setups.** The base breakout fired 43 times in seven years across 512 stocks (798 breakouts failed a critical); cup with handle 12, episodic pivot 24.
4. **The breakout exit question:** removing the "close back inside the base" exit (the R-133 rule) changes little either way; neither version passes.

## Where this leaves the technical class

This is the fifth framing tested on this data: isolated factors (R-116), the linear score (R-117, R-123), single detectors (R-131), sequential gates (R-134, R-135) and now state x trigger x confirmation (R-138). Each finds that the selected trades earn about what comparable stocks bought the same day earn. That is strong evidence that, on daily Indian price data from 2019 to 2026, these rules carry no selection edge. It is not a proof: one rising market, today's stock list, daily bars, and rules I wrote where the file left room.

## State table (liquid stock-days, every 5th session)

| state | share of stock-days | next 60 sessions, mean / median return |
|---|---|---|
| S2 early Stage 2 | 19.1 % | +4.7 % / +2.5 % |
| S3 late Stage 2 | 32.3 % | +9.1 % / +5.1 % |
| S1 Stage 1 base | 5.0 % | +1.9 % / -0.0 % |
| S6 base forming | 2.1 % | +3.5 % / +1.4 % |
| S4 Stage 3 distribution | 11.9 % | +4.8 % / +1.8 % |
| S5 Stage 4 downtrend | 29.6 % | +5.9 % / +3.4 % |

## Primary exits (invalidations as ordered)

| cell | fired | not picked | E[R] net | vs matched | vs same trend | vs same sector | vs same setup not picked | halves (m / t / s / np) | years up of 7 | BH q | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| S1 spring | 132 | 285 | -0.053 [-0.349, +0.308] | +0.140 [-0.124, +0.480] | -0.180 [-0.500, +0.138] | -0.049 [-0.380, +0.305] | -0.207 [-0.562, +0.141] | +0.33/+0.01 ; +0.01/-0.32 ; +0.10/-0.16 ; -0.02/-0.32 | 3 | 1.00 | fail |
| S1 reclaim200 | 330 | 578 | +0.298 [-0.041, +0.688] | +0.023 [-0.152, +0.228] | +0.006 [-0.188, +0.237] | +0.031 [-0.123, +0.216] | +0.108 [-0.112, +0.342] | +0.05/-0.00 ; -0.02/+0.03 ; +0.02/+0.04 ; +0.19/+0.05 | 5 | 1.00 | fail |
| S2 breakout | 43 | 798 | +0.155 [-0.052, +0.418] | -0.015 [-0.221, +0.215] | +0.106 [-0.092, +0.358] | +0.057 [-0.128, +0.274] | +0.109 [-0.103, +0.383] | -0.16/+0.11 ; -0.13/+0.33 ; -0.12/+0.22 ; -0.10/+0.31 | 4 | 1.00 | unmeasurable |
| S2 pocket_pivot | 1,100 | 5,305 | +0.123 [-0.103, +0.347] | -0.066 [-0.193, +0.068] | -0.070 [-0.199, +0.062] | -0.086 [-0.206, +0.028] | -0.087 [-0.270, +0.086] | -0.11/-0.02 ; -0.12/-0.01 ; -0.15/-0.02 ; -0.16/-0.02 | 3 | 1.00 | fail |
| S2 pullback | 293 | 3,474 | +0.048 [-0.148, +0.244] | -0.184 [-0.301, -0.063] | -0.119 [-0.250, +0.006] | -0.045 [-0.166, +0.075] | -0.132 [-0.312, +0.026] | -0.20/-0.17 ; -0.19/-0.05 ; -0.05/-0.04 ; -0.23/-0.05 | 2 | 1.00 | fail |
| S2 episodic_pivot | 24 | 102 | -0.056 [-0.432, +0.313] | -0.238 [-0.806, +0.284] | -0.093 [-0.540, +0.294] | -0.138 [-0.661, +0.314] | +0.113 [-0.358, +0.565] | -0.43/-0.01 ; -0.14/-0.05 ; -0.40/+0.13 ; -0.10/+0.34 | 3 | 1.00 | unmeasurable |
| S2 flag | 122 | 994 | +0.192 [-0.041, +0.420] | -0.052 [-0.342, +0.263] | +0.016 [-0.221, +0.288] | -0.093 [-0.433, +0.253] | +0.009 [-0.261, +0.275] | -0.22/+0.16 ; -0.13/+0.21 ; -0.23/+0.08 ; -0.17/+0.20 | 4 | 1.00 | fail |
| S2 cup_handle | 12 | 775 | +0.167 [-0.602, +1.280] | -0.120 [-1.249, +0.900] | -0.043 [-1.150, +1.205] | -0.041 [-0.954, +1.083] | -0.181 [-0.977, +0.980] | +0.06/-0.30 ; +0.29/-0.51 ; +0.09/-0.22 ; +0.17/-0.73 | 1 | 1.00 | unmeasurable |
| S3 pullback | 600 | 7,061 | +0.247 [+0.058, +0.459] | +0.085 [-0.051, +0.227] | +0.051 [-0.081, +0.193] | +0.135 [+0.009, +0.277] | +0.133 [-0.017, +0.295] | +0.12/+0.04 ; +0.09/+0.00 ; +0.16/+0.10 ; +0.17/+0.08 | 4 | 1.00 | fail |

## Alternate: structural stop only (R-133)

| cell | fired | not picked | E[R] net | vs matched | vs same trend | vs same sector | vs same setup not picked | halves (m / t / s / np) | years up of 7 | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| S1 spring | 132 | 285 | -0.089 [-0.383, +0.279] | +0.108 [-0.174, +0.440] | -0.227 [-0.596, +0.120] | -0.083 [-0.412, +0.261] | -0.292 [-0.642, +0.062] | +0.33/-0.04 ; -0.04/-0.36 ; +0.11/-0.22 ; -0.08/-0.45 | 3 | fail |
| S1 reclaim200 | 330 | 578 | +0.298 [-0.045, +0.693] | +0.021 [-0.153, +0.221] | -0.007 [-0.185, +0.197] | +0.014 [-0.142, +0.205] | +0.108 [-0.113, +0.360] | +0.04/+0.00 ; -0.02/+0.01 ; -0.01/+0.04 ; +0.19/+0.05 | 5 | fail |
| S2 breakout | 43 | 798 | +0.138 [-0.172, +0.490] | -0.112 [-0.415, +0.206] | -0.083 [-0.333, +0.221] | -0.106 [-0.344, +0.181] | -0.002 [-0.279, +0.320] | -0.30/+0.05 ; -0.44/+0.26 ; -0.29/+0.07 ; -0.31/+0.29 | 3 | unmeasurable |
| S2 pocket_pivot | 1,100 | 5,305 | +0.135 [-0.118, +0.372] | -0.068 [-0.217, +0.061] | -0.093 [-0.247, +0.054] | -0.084 [-0.222, +0.040] | -0.109 [-0.316, +0.071] | -0.13/-0.00 ; -0.16/-0.03 ; -0.14/-0.02 ; -0.23/-0.00 | 3 | fail |
| S2 pullback | 293 | 3,474 | +0.126 [-0.108, +0.350] | -0.101 [-0.224, +0.019] | -0.058 [-0.216, +0.095] | +0.006 [-0.119, +0.129] | -0.068 [-0.262, +0.136] | -0.13/-0.08 ; -0.13/+0.02 ; -0.02/+0.03 ; -0.21/+0.05 | 2 | fail |
| S2 episodic_pivot | 24 | 102 | -0.106 [-0.508, +0.273] | -0.235 [-0.778, +0.287] | -0.251 [-0.796, +0.188] | -0.186 [-0.715, +0.255] | +0.027 [-0.469, +0.534] | -0.43/+0.00 ; -0.34/-0.16 ; -0.39/+0.02 ; -0.21/+0.27 | 2 | unmeasurable |
| S2 flag | 122 | 994 | +0.205 [-0.032, +0.430] | -0.052 [-0.350, +0.254] | -0.009 [-0.272, +0.274] | -0.069 [-0.402, +0.285] | +0.012 [-0.262, +0.289] | -0.25/+0.19 ; -0.17/+0.19 ; -0.22/+0.12 ; -0.18/+0.23 | 4 | fail |
| S2 cup_handle | 12 | 775 | +0.148 [-0.640, +1.228] | -0.151 [-1.314, +0.865] | -0.080 [-1.188, +1.172] | -0.048 [-1.071, +1.016] | -0.226 [-1.073, +0.901] | +0.03/-0.33 ; +0.21/-0.48 ; +0.05/-0.18 ; +0.11/-0.75 | 1 | unmeasurable |
| S3 pullback | 600 | 7,061 | +0.305 [+0.084, +0.522] | +0.057 [-0.060, +0.166] | +0.056 [-0.083, +0.185] | +0.098 [-0.014, +0.206] | +0.082 [-0.058, +0.228] | +0.07/+0.04 ; +0.11/-0.01 ; +0.10/+0.09 ; +0.05/+0.08 | 4 | fail |

## Same setup, picked vs not picked, and what each critical adds (primary exits, raw net R)

Load-bearing = events failing ONLY this critical do worse than the picked ones.

| cell | critical | fail only this one: n, E[R] | picked minus fail-only-this [95 %] | pass vs fail overall |
|---|---|---|---|---|
| S1 spring | prior_base_30pct | 14, +0.60 | -0.652 [-1.854, +0.683] | +0.04 (n 388) vs +0.75 (n 29) |
| S1 spring | undercut_le_1.5atr | 5, +0.47 | too few | +0.09 (n 401) vs +0.16 (n 16) |
| S1 spring | volume_signature | 196, +0.10 | -0.150 [-0.479, +0.233] | +0.08 (n 179) vs +0.09 (n 238) |
| S1 spring | reclaim_within_3 | 1, +4.99 | too few | +0.06 (n 407) vs +1.27 (n 10) |
| S1 spring | ma200_not_steep_down | 14, -0.23 | +0.173 [-1.249, +1.059] | +0.08 (n 361) vs +0.13 (n 56) |
| S1 reclaim200 | prior_base_30pct | 13, -0.27 | +0.564 [+0.006, +1.188] | +0.24 (n 854) vs +0.01 (n 54) |
| S1 reclaim200 | volume_1.5x | 524, +0.21 | +0.089 [-0.138, +0.333] | +0.28 (n 343) vs +0.20 (n 565) |
| S2 breakout | depth_le_20 | 2, -0.10 | too few | +0.03 (n 636) vs +0.10 (n 205) |
| S2 breakout | dryup_le_0.8 | 39, -0.05 | +0.210 [-0.001, +0.475] | +0.10 (n 314) vs +0.02 (n 527) |
| S2 breakout | close_top_quarter | 23, +0.07 | +0.081 [-0.159, +0.351] | +0.06 (n 592) vs +0.03 (n 249) |
| S2 breakout | volume_1.5x | 10, -0.01 | +0.169 [-0.405, +0.528] | +0.07 (n 698) vs -0.06 (n 143) |
| S2 breakout | within_3pct_of_pivot | 9, +0.23 | too few | +0.01 (n 685) vs +0.21 (n 156) |
| S2 breakout | no_resistance_3pct | 30, +0.30 | -0.145 [-0.694, +0.309] | +0.04 (n 528) vs +0.07 (n 313) |
| S2 breakout | sector | 2, -0.25 | too few | +0.06 (n 764) vs -0.06 (n 77) |
| S2 breakout | weekly | 17, -0.10 | +0.251 [-0.031, +0.504] | +0.09 (n 539) vs -0.01 (n 302) |
| S2 breakout | regime | 13, +0.09 | +0.064 [-0.285, +0.420] | +0.05 (n 559) vs +0.05 (n 282) |
| S2 pocket_pivot | location | 413, +0.22 | -0.095 [-0.384, +0.184] | +0.14 (n 2,516) vs +0.23 (n 3,889) |
| S2 pocket_pivot | close_top_quarter | 402, +0.13 | -0.011 [-0.259, +0.196] | +0.21 (n 3,155) vs +0.18 (n 3,250) |
| S2 pocket_pivot | above_10ema_or_50ema | 0 | — | +0.20 (n 5,952) vs +0.12 (n 453) |
| S2 pocket_pivot | weekly | 266, +0.21 | -0.091 [-0.334, +0.178] | +0.16 (n 3,718) vs +0.24 (n 2,687) |
| S2 pocket_pivot | regime | 208, +0.09 | +0.036 [-0.357, +0.398] | +0.17 (n 4,431) vs +0.25 (n 1,974) |
| S2 pullback | uptrend_20_sessions | 55, -0.02 | +0.072 [-0.297, +0.478] | +0.16 (n 2,025) vs +0.18 (n 1,742) |
| S2 pullback | prior_advance | 0 | — | +0.17 (n 3,740) vs +0.38 (n 27) |
| S2 pullback | depth | 52, +0.37 | -0.317 [-0.775, +0.154] | +0.18 (n 2,455) vs +0.15 (n 1,312) |
| S2 pullback | reclaim_volume_1.2x | 340, +0.15 | -0.099 [-0.276, +0.074] | +0.13 (n 1,368) vs +0.19 (n 2,399) |
| S2 pullback | low_above_prior_swing_low | 58, +0.34 | -0.290 [-0.737, +0.148] | +0.18 (n 2,631) vs +0.14 (n 1,136) |
| S2 pullback | weekly | 55, -0.06 | +0.107 [-0.285, +0.467] | +0.17 (n 2,294) vs +0.17 (n 1,473) |
| S2 pullback | regime | 105, +0.05 | -0.004 [-0.357, +0.341] | +0.17 (n 2,440) vs +0.17 (n 1,327) |
| S2 episodic_pivot | gap_day_close_top_half | 16, +0.07 | -0.130 [-0.949, +0.535] | +0.01 (n 55) vs -0.27 (n 71) |
| S2 episodic_pivot | gap_not_filled | 0 | — | -0.08 (n 103) vs -0.43 (n 23) |
| S2 episodic_pivot | weekly | 10, -0.06 | +0.007 [-0.866, +0.820] | -0.01 (n 73) vs -0.33 (n 53) |
| S2 episodic_pivot | regime | 10, +0.27 | -0.322 [-1.182, +0.499] | -0.22 (n 73) vs -0.05 (n 53) |
| S2 flag | pole_2atr | 0 | — | — |
| S2 flag | flag_depth_25_50 | 85, +0.11 | +0.082 [-0.310, +0.468] | +0.21 (n 589) vs +0.16 (n 527) |
| S2 flag | flag_dryup | 74, +0.32 | -0.127 [-0.496, +0.262] | +0.21 (n 587) vs +0.15 (n 529) |
| S2 flag | volume_1.5x | 42, +0.24 | -0.052 [-0.496, +0.414] | +0.21 (n 814) vs +0.12 (n 302) |
| S2 flag | weekly | 43, +0.25 | -0.053 [-0.590, +0.421] | +0.14 (n 715) vs +0.26 (n 401) |
| S2 flag | regime | 47, +0.07 | +0.122 [-0.355, +0.585] | +0.17 (n 768) vs +0.21 (n 348) |
| S2 cup_handle | cup_depth_38_50 | 47, +0.46 | -0.295 [-1.228, +1.110] | +0.34 (n 86) vs +0.35 (n 701) |
| S2 cup_handle | handle_lt_half_cup | 0 | — | +0.34 (n 760) vs +0.45 (n 27) |
| S2 cup_handle | handle_dryup | 10, +0.85 | -0.685 [-1.949, +0.910] | +0.28 (n 389) vs +0.41 (n 398) |
| S2 cup_handle | volume_2x | 13, +0.63 | -0.466 [-2.306, +1.083] | +0.39 (n 371) vs +0.31 (n 416) |
| S2 cup_handle | weekly | 5, -0.61 | too few | +0.35 (n 448) vs +0.34 (n 339) |
| S2 cup_handle | regime | 5, +0.24 | too few | +0.35 (n 502) vs +0.34 (n 285) |
| S3 pullback | uptrend_20_sessions | 47, +0.21 | +0.033 [-0.415, +0.427] | +0.17 (n 4,568) vs +0.06 (n 3,093) |
| S3 pullback | prior_advance | 0 | — | +0.13 (n 7,564) vs -0.03 (n 97) |
| S3 pullback | depth | 136, +0.23 | +0.018 [-0.195, +0.243] | +0.14 (n 4,442) vs +0.10 (n 3,219) |
| S3 pullback | reclaim_volume_1.2x | 750, +0.20 | +0.051 [-0.123, +0.225] | +0.15 (n 2,928) vs +0.11 (n 4,733) |
| S3 pullback | low_above_prior_swing_low | 139, +0.15 | +0.097 [-0.120, +0.328] | +0.15 (n 4,686) vs +0.08 (n 2,975) |
| S3 pullback | weekly | 115, +0.03 | +0.213 [-0.168, +0.580] | +0.16 (n 4,357) vs +0.08 (n 3,304) |
| S3 pullback | regime | 188, -0.04 | +0.291 [+0.014, +0.571] | +0.14 (n 4,971) vs +0.10 (n 2,690) |

## Size-weighted result of the fired trades (soft confirmations; primary exits)

| cell | fired | E[R] per trade | size-weighted E[R] | mean size |
|---|---|---|---|---|
| S1 spring | 132 | -0.053 | -0.024 | 0.27 |
| S1 reclaim200 | 330 | +0.298 | +0.281 | 0.31 |
| S2 breakout | 43 | +0.155 | +0.146 | 0.71 |
| S2 pocket_pivot | 1100 | +0.123 | +0.137 | 0.70 |
| S2 pullback | 293 | +0.048 | +0.049 | 0.67 |
| S2 episodic_pivot | 24 | -0.056 | +0.012 | 0.76 |
| S2 flag | 122 | +0.192 | +0.219 | 0.74 |
| S2 cup_handle | 12 | +0.167 | +0.151 | 0.80 |
| S3 pullback | 600 | +0.247 | +0.242 | 0.35 |

## State-only control (stocks in the cell's state that day, no trigger; primary exits)

| cell | fired minus state-only [95 %] |
|---|---|
| S1 spring | +0.065 [-0.237, +0.368] (n 132) |
| S1 reclaim200 | +0.090 [-0.086, +0.296] (n 329) |
| S2 breakout | +0.113 [-0.064, +0.361] (n 43) |
| S2 pocket_pivot | +0.008 [-0.101, +0.127] (n 1093) |
| S2 pullback | -0.112 [-0.221, +0.011] (n 293) |
| S2 episodic_pivot | -0.236 [-0.673, +0.194] (n 24) |
| S2 flag | +0.003 [-0.268, +0.330] (n 122) |
| S2 cup_handle | +0.196 [-0.689, +1.354] (n 12) |
| S3 pullback | +0.058 [-0.062, +0.190] (n 600) |

## Limits

- **Data:** the 512 current symbols with adjusted OHLC. The survivor-free archive lacks highs and lows; its close-only cross-check was to run only for a passing cell, so it was not run.
- **Not out of sample:** none of 2019-2026 is out of sample for this project. Only the forward shadow is.
- **My rules:** some file definitions needed thresholds I chose (state boundaries at 100 sessions and +50 %, base windows, the round-number grid). They are in the pre-registration, fixed before the run.
- **State-only control:** stocks in the cell's state that day without the trigger. It is reported but not in the bar.

# Sequential gate test (R-134, 23 Dec 2026)

**Result: the full sequence does not pass. It is clearly better than the current linear-score engine, but no better than buying comparable stocks on the same day.** Rules were written and committed before the first run (`research_21dec/r134_prereg_23dec.md`, commit `28b7601`). No live change.

| | Trades | Net result per trade | vs matched random stock | vs same-trend stock |
|---|---|---|---|---|
| Current linear-score engine | 2,037 | +0.151R | -0.074R [-0.173, +0.031] | **-0.126R [-0.217, -0.030]** |
| Setups with no gates | 4,416 | +0.276R | +0.026R [-0.032, +0.085] | +0.008R [-0.049, +0.063] |
| **Full sequence** | **534** | **+0.425R** | **-0.013R [-0.176, +0.166]** | **+0.139R [-0.021, +0.315]** |

Pass mark: both spreads above zero with the interval excluding zero, and positive in both halves. Neither interval excludes zero, and against matched stocks the second half is -0.069R.

## What it shows

1. **The architecture point is partly right.** Full sequence minus linear engine: +0.274R per trade [+0.085, +0.457], and +0.266R [+0.079, +0.472] after subtracting same-trend stocks. The linear engine's picks trail ordinary same-trend stocks by an amount that excludes zero. (Compared through the same exits; the live engine's own ladder differs.)
2. **The gates choose better market conditions and stronger stocks, not better moments.** Net result climbs with each gate (+0.276, +0.294, +0.350, +0.435R), but stocks of the same sector, volatility and liquidity bought the same day climb with it.
3. **Structure does the work; the weekly gate does nothing.** 98 % of stock-days that pass regime, sector and structure already pass weekly. Dropping it moves the result by 0.01R.
4. **Regime gate:** matched random stocks made +0.287R on pass days and +0.179R on fail days; same-trend stocks +0.274R and +0.259R. The difference is within noise, and fail days still paid.
5. **It is rare:** 534 trades in about 6.5 years across 512 stocks, about 80 a year. Pocket pivots are two thirds (353 trades: +0.227R [+0.024, +0.452] vs same trend, +0.051R vs matched). One subgroup of eight looking good is expected by chance.
6. **Strict 2R rule** (reject instead of extending T1): 449 trades, +0.490R, +0.011R vs matched, +0.194R [-0.006, +0.414] vs same trend. Same verdict.

## Pass rates

| gate | stock-days passing | % of liquid stock-days |
|---|---|---|
| 1 regime | 316,998 | 48.85 |
| 2 sector | 188,191 | 29.00 |
| 3 structure | 49,747 | 7.67 |
| 5 weekly | 261,065 | 40.23 |
| 4 + 6 setup on volume | 10,760 | 1.66 |
| 1 and 2 | 115,778 | 17.84 |
| 1, 2 and 3 | 16,488 | 2.54 |
| 1, 2, 3 and 5 | 16,116 | 2.48 |
| all (1 to 6) | 1,106 | 0.17 |

Regime parts, share of sessions: vix_pct_lt70 71 %, index_over_rising_200 62 %, breadth_gt50 73 %, all 49 %

## Primary rule (T1 extended to at least 2R)

| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |
|---|---|---|---|---|---|---|---|---|---|---|
| linear-score engine (live READY, sized) | 2,037 | +0.151 [-0.045, +0.359] | -0.074 [-0.173, +0.031] | -0.126 [-0.217, -0.030] | -0.106 [-0.188, -0.024] | -0.038 [-0.199, +0.148] / -0.153 [-0.289, +0.006] | -0.103 [-0.221, +0.011] / -0.105 [-0.228, +0.012] | 35 | 31 | 4.9 |
| setups, gates 4 + 6 only | 4,416 | +0.276 [+0.136, +0.414] | +0.026 [-0.032, +0.085] | +0.008 [-0.049, +0.063] | +0.020 [-0.040, +0.081] | +0.009 [-0.080, +0.102] / -0.020 [-0.107, +0.067] | +0.042 [-0.035, +0.123] / +0.033 [-0.038, +0.106] | 47 | 23 | 8.7 |
| + regime | 3,034 | +0.294 [+0.110, +0.471] | +0.015 [-0.056, +0.088] | +0.018 [-0.056, +0.092] | +0.011 [-0.061, +0.084] | +0.028 [-0.074, +0.146] / +0.011 [-0.094, +0.110] | -0.001 [-0.085, +0.072] / +0.027 [-0.079, +0.136] | 46 | 24 | 8.3 |
| + sector | 1,685 | +0.350 [+0.145, +0.563] | +0.034 [-0.038, +0.115] | +0.068 [-0.008, +0.154] | +0.016 [-0.059, +0.098] | +0.046 [-0.063, +0.168] / +0.095 [-0.003, +0.222] | +0.021 [-0.074, +0.129] / +0.035 [-0.073, +0.156] | 47 | 25 | 8.5 |
| + structure | 555 | +0.435 [+0.205, +0.658] | +0.003 [-0.148, +0.178] | +0.157 [+0.007, +0.332] | +0.061 [-0.067, +0.209] | +0.047 [-0.130, +0.283] / +0.233 [+0.045, +0.462] | -0.061 [-0.303, +0.196] / +0.045 [-0.156, +0.293] | 47 | 25 | 9.5 |
| FULL SEQUENCE (+ weekly) | 534 | +0.425 [+0.215, +0.633] | -0.013 [-0.176, +0.166] | +0.139 [-0.021, +0.315] | +0.065 [-0.072, +0.212] | +0.026 [-0.169, +0.269] / +0.221 [+0.040, +0.450] | -0.069 [-0.326, +0.207] / +0.023 [-0.193, +0.300] | 47 | 24 | 9.6 |

## Strict rule (structural target must pay 2R, else rejected)

| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |
|---|---|---|---|---|---|---|---|---|---|---|
| setups, gates 4 + 6 only | 3,314 | +0.296 [+0.129, +0.456] | +0.028 [-0.059, +0.116] | +0.008 [-0.064, +0.079] | +0.028 [-0.049, +0.109] | +0.007 [-0.098, +0.123] / -0.019 [-0.118, +0.074] | +0.046 [-0.088, +0.174] / +0.034 [-0.071, +0.141] | 44 | 24 | 7.2 |
| FULL SEQUENCE | 449 | +0.490 [+0.231, +0.737] | +0.011 [-0.213, +0.247] | +0.194 [-0.006, +0.414] | +0.102 [-0.100, +0.303] | +0.045 [-0.236, +0.347] / +0.302 [+0.065, +0.596] | -0.037 [-0.414, +0.337] / +0.043 [-0.260, +0.360] | 45 | 25 | 8.3 |

## Leave one gate out (primary rule)

| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |
|---|---|---|---|---|---|---|---|---|---|---|
| no regime | 789 | +0.360 [+0.190, +0.536] | -0.010 [-0.158, +0.142] | +0.099 [-0.038, +0.240] | +0.038 [-0.095, +0.173] | -0.036 [-0.260, +0.205] / +0.176 [-0.007, +0.378] | +0.014 [-0.172, +0.200] / +0.024 [-0.170, +0.218] | 47 | 23 | 9.5 |
| no sector | 860 | +0.381 [+0.177, +0.578] | +0.004 [-0.108, +0.124] | +0.062 [-0.060, +0.188] | +0.036 [-0.069, +0.145] | +0.076 [-0.044, +0.223] / +0.105 [-0.055, +0.262] | -0.089 [-0.276, +0.123] / +0.006 [-0.160, +0.217] | 46 | 24 | 9.2 |
| no structure | 1,325 | +0.366 [+0.152, +0.582] | +0.015 [-0.076, +0.111] | +0.042 [-0.043, +0.145] | +0.035 [-0.055, +0.136] | +0.039 [-0.086, +0.187] / +0.059 [-0.073, +0.223] | -0.014 [-0.136, +0.107] / +0.021 [-0.093, +0.144] | 47 | 24 | 9.1 |
| no weekly | 555 | +0.435 [+0.217, +0.653] | +0.003 [-0.153, +0.177] | +0.157 [+0.006, +0.317] | +0.061 [-0.068, +0.210] | +0.047 [-0.126, +0.271] / +0.233 [+0.049, +0.470] | -0.061 [-0.301, +0.198] / +0.045 [-0.150, +0.291] | 47 | 25 | 9.5 |

## Full sequence by setup and by year

| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |
|---|---|---|---|---|---|---|---|---|---|---|
| pocket_pivot | 353 | +0.502 [+0.235, +0.760] | +0.051 [-0.164, +0.283] | +0.227 [+0.024, +0.452] | +0.146 [-0.050, +0.339] | +0.126 [-0.132, +0.423] / +0.340 [+0.069, +0.635] | -0.061 [-0.393, +0.315] / +0.060 [-0.190, +0.328] | 44 | 26 | 7.9 |
| flag_pennant | 72 | +0.197 [-0.064, +0.474] (n<100) | -0.111 [-0.450, +0.233] (n<100) | -0.012 [-0.309, +0.322] (n<100) | -0.129 [-0.424, +0.169] (n<100) | -0.262 [-0.683, +0.197] (n<100) / -0.245 [-0.576, +0.132] (n<100) | +0.117 [-0.403, +0.599] (n<100) / +0.354 [-0.106, +0.855] (n<100) | 53 | 12 | 14.5 |
| cup_handle | 49 | +0.461 [+0.018, +0.905] (n<100) | -0.428 [-0.894, +0.018] (n<100) | -0.095 [-0.476, +0.309] (n<100) | -0.150 [-0.595, +0.272] (n<100) | -0.316 [-1.075, +0.445] (n<100) / +0.196 [-0.327, +0.752] (n<100) | -0.579 [-1.008, -0.180] (n<100) / -0.482 [-0.899, +0.003] (n<100) | 51 | 37 | 12.7 |
| pullback | 28 | -0.012 [-0.406, +0.565] (n<100) | +0.149 [-0.271, +0.638] (n<100) | -0.142 [-0.556, +0.334] (n<100) | -0.153 [-0.606, +0.384] (n<100) | +0.103 [-0.593, +0.790] (n<100) / -0.047 [-0.756, +0.685] (n<100) | +0.199 [-0.339, +0.955] (n<100) / -0.251 [-0.661, +0.368] (n<100) | 39 | 18 | 11.6 |
| breakout | 17 | +0.500 [-0.039, +1.173] (n<100) | +0.014 [-0.450, +0.672] (n<100) | +0.043 [-0.564, +0.843] (n<100) | +0.019 [-0.434, +0.563] (n<100) | n=7 / n=8 | n=9 / n=9 | 65 | 24 | 15.7 |
| event | 14 | +0.350 [-0.195, +0.908] (n<100) | +0.037 [-0.495, +0.838] (n<100) | +0.242 [-0.248, +0.903] (n<100) | +0.371 [-0.260, +1.219] (n<100) | n=7 / n=7 | n=7 / n=7 | 64 | 14 | 9.8 |
| high_tight_flag | 1 | n=1 | n=1 | n=1 | n=1 | n=1 / n=1 | n=0 / n=0 | 0 | 0 | 24.1 |
| 2020 | 26 | +0.335 [-0.194, +1.088] (n<100) | +0.044 [-0.402, +0.923] (n<100) | +0.061 [-0.326, +0.709] (n<100) | +0.057 [-0.291, +0.608] (n<100) | +0.044 [-0.402, +0.923] (n<100) / +0.061 [-0.326, +0.709] (n<100) | n=0 / n=0 | 38 | 35 | 10.0 |
| 2021 | 122 | +0.569 [+0.251, +0.890] | +0.125 [-0.238, +0.623] | +0.370 [-0.007, +0.896] | +0.174 [-0.195, +0.660] | +0.125 [-0.247, +0.638] / +0.370 [-0.022, +0.867] | n=0 / n=0 | 47 | 25 | 11.2 |
| 2022 | 74 | -0.093 [-0.514, +0.356] (n<100) | +0.158 [-0.030, +0.360] (n<100) | +0.301 [-0.029, +0.635] (n<100) | +0.121 [-0.131, +0.381] (n<100) | +0.158 [-0.045, +0.364] (n<100) / +0.301 [-0.038, +0.637] (n<100) | n=0 / n=0 | 31 | 12 | 9.2 |
| 2023 | 204 | +0.749 [+0.392, +1.154] | -0.211 [-0.463, +0.069] | -0.071 [-0.294, +0.134] | -0.004 [-0.227, +0.222] | -0.218 [-0.474, +0.028] (n<100) / +0.005 [-0.170, +0.155] (n<100) | -0.206 [-0.593, +0.238] / -0.134 [-0.484, +0.246] | 57 | 29 | 8.6 |
| 2024 | 59 | -0.068 [-0.420, +0.377] (n<100) | -0.201 [-0.483, +0.066] (n<100) | +0.050 [-0.328, +0.519] (n<100) | -0.145 [-0.316, +0.030] (n<100) | n=0 / n=0 | -0.201 [-0.476, +0.056] (n<100) / +0.050 [-0.313, +0.511] (n<100) | 39 | 22 | 10.3 |
| 2025 | 23 | +0.065 [-0.464, +0.922] (n<100) | +0.102 [-0.164, +0.649] (n<100) | +0.309 [-0.137, +1.349] (n<100) | +0.150 [-0.256, +0.642] (n<100) | n=0 / n=0 | +0.102 [-0.163, +0.649] (n<100) / +0.309 [-0.137, +1.349] (n<100) | 39 | 17 | 6.6 |
| 2026 | 26 | +0.203 [+0.025, +0.518] (n<100) | +0.713 [+0.596, +0.883] (n<100) | +0.385 [-0.001, +1.039] (n<100) | +0.332 [-0.026, +1.352] (n<100) | n=0 / n=0 | +0.713 [+0.596, +0.883] (n<100) / +0.385 [-0.001, +1.039] (n<100) | 42 | 19 | 7.4 |

## Does standing aside in bad regimes help? Raw E[R], setups on pass days vs fail days

| | regime pass | regime fail |
|---|---|---|
| setups (gates 4 + 6) | +0.304 [+0.115, +0.498] n=2,825 | +0.227 [+0.051, +0.403] n=1,591 |
| their matched random stocks | +0.287 [+0.100, +0.472] | +0.179 [+0.030, +0.345] |
| their same-trend stocks | +0.274 [+0.094, +0.453] | +0.259 [+0.103, +0.429] |


## Survivor-free cross-check (rough, close-only, 1,034 securities, 581 not in today's list)

The archive has no highs or lows, so stops and targets act on opens and closes, every setup is bought at the next open, and there is no sector gate or sector match.

| population | trades | E[R] net | vs matched random | vs same trend | vs same sector | 1st half (matched / trend) | 2nd half (matched / trend) | win % | T1 % | risk % |
|---|---|---|---|---|---|---|---|---|---|---|
| setups, gates 4 + 6 only | 7,814 | +0.491 [+0.210, +0.869] | +0.180 [-0.010, +0.525] | +0.113 [-0.038, +0.376] | n=0 | +0.040 [-0.050, +0.126] / +0.014 [-0.088, +0.119] | +0.288 [-0.028, +0.877] / +0.190 [-0.045, +0.646] | 42 | 25 | 6.2 |
| + regime | 5,291 | +0.394 [+0.147, +0.650] | +0.056 [-0.006, +0.122] | +0.038 [-0.028, +0.112] | n=0 | +0.070 [-0.026, +0.169] / +0.092 [-0.018, +0.204] | +0.041 [-0.038, +0.135] / -0.016 [-0.090, +0.057] | 42 | 25 | 5.9 |
| + structure | 1,532 | +0.498 [+0.224, +0.757] | +0.109 [-0.005, +0.240] | +0.063 [-0.087, +0.204] | n=0 | +0.066 [-0.079, +0.250] / +0.079 [-0.144, +0.303] | +0.164 [-0.002, +0.345] / +0.042 [-0.106, +0.218] | 42 | 23 | 6.4 |
| FULL SEQUENCE (+ weekly) | 1,387 | +0.481 [+0.220, +0.757] | +0.076 [-0.061, +0.227] | +0.049 [-0.112, +0.196] | n=0 | +0.014 [-0.186, +0.243] / +0.052 [-0.207, +0.304] | +0.153 [+0.025, +0.329] / +0.047 [-0.087, +0.191] | 42 | 23 | 6.2 |

Full sequence: +0.076R vs matched, +0.049R vs same trend, both spanning zero. Names no longer in today's list: 381 trades, +0.28R against +0.56R for today's names, which shows how much a survivor-only list flatters raw results.

**Two earlier runs of this cross-check were wrong and are discarded.** The first had liquid-fund ETFs, missing market days and unadjusted bonus issues. The second showed a clear edge (+0.26R vs matched) that came from hindsight: without intraday highs, a buy-stop "filled" at the trigger price only on days that closed above it. With next-open entries the edge disappears. The main test uses real highs and is not affected; run with next-open entries (exploratory) it gives the same answer:

| FULL SEQUENCE (+ weekly) | 640 | +0.392 [+0.156, +0.637] | -0.016 [-0.175, +0.171] | +0.072 [-0.072, +0.244] | +0.026 [-0.116, +0.190] | +0.033 [-0.161, +0.283] / +0.133 [-0.082, +0.361] | -0.081 [-0.328, +0.209] / -0.008 [-0.191, +0.247] | 44 | 22 | 8.4 |

## Limits

- FII flow is missing from the regime gate (no history). Fundamentals, catalysts and size modulation (Gate 8) are not tested.
- "Reject or extend T1" is two rules; extending was chosen as primary beforehand because a breakout with a base-low stop almost never pays 2R to its measured move.
- The main sample is today's stock list in a mostly rising market. Thresholds the order did not number are design choices.
- The same-trend control is itself a trend trade, as the order points out. That is why matched random and same-sector controls are reported beside it; the full sequence does not beat those either.

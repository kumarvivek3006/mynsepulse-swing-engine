# Parallel setup detectors: first replay (R-131, 23 Dec 2026)

**Result: no detector beats a stock in the same trend. None qualifies for live.** Spring is the only one with a clearly positive spread (+0.203R against same-trend stocks), but it has 98 trades in seven years and its interval includes zero.

Research only; no live change. Code `surge_detectors.py`, `research_21dec/r131_det_replay.py`, `r131_det_report.py`. Data: the 8-year daily file, 519 symbols, trades Dec 2019 to Dec 2026.

## How to read it

- **E[R] net** is after 0.30 % round-trip cost and 0.10 % slippage per side. It is mostly the bull market: a random liquid stock traded with the same stop and targets earned most of it too.
- **vs same-trend** is the number that matters: the trade minus the average of up to 5 other stocks entered the same day, above rising 50 / 200-day structure (close > 50-day > 200-day), with the same rules.
- **touch** buys when the price crosses the order and ignores volume. **confirm** waits for the day to close over the trigger on 1.5x volume, then buys the next open. The order's rule (fill at the trigger only if volume confirms) cannot be replayed on daily bars: the day's volume is not known at the fill.
- Brackets are 95 % intervals (month-block bootstrap). The confirmation half starts 1 Aug 2023.

## Exit rules as ordered

| detector | entry | n | E[R] net | vs random | vs same-trend | sel half vs trend | conf half vs trend | win % | T1 % | T2 % | median MFE | median risk % | median hold |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| breakout | touch | 477 | +0.028 [-0.040, +0.103] | -0.034 [-0.097, +0.025] | -0.034 [-0.086, +0.019] | -0.078 [-0.155, +0.008] | +0.001 [-0.062, +0.068] | 15 | 7 | 3 | 0.12R | 13.8 | 1 |
| breakout | confirm | 169 | +0.030 [-0.073, +0.137] | -0.098 [-0.177, -0.003] | -0.041 [-0.135, +0.064] | -0.087 [-0.228, +0.111] (n<100) | -0.007 [-0.117, +0.118] (n<100) | 24 | 10 | 6 | 0.18R | 15.7 | 8 |
| event | touch | 250 | +0.031 [-0.109, +0.175] | +0.012 [-0.118, +0.134] | -0.076 [-0.215, +0.062] | -0.132 [-0.368, +0.094] | -0.034 [-0.201, +0.139] | 49 | 24 | 0 | 0.76R | 10.3 | 20 |
| event | confirm | 64 | -0.131 [-0.380, +0.126] (n<100) | -0.194 [-0.467, +0.051] (n<100) | -0.232 [-0.452, -0.005] (n<100) | -0.339 [-0.714, +0.011] (n<100) | -0.171 [-0.434, +0.128] (n<100) | 44 | 14 | 0 | 0.67R | 11.0 | 20 |
| pocket_pivot | touch | 4,404 | +0.258 [+0.090, +0.433] | +0.044 [-0.012, +0.102] | -0.004 [-0.054, +0.046] | -0.022 [-0.104, +0.053] | +0.012 [-0.048, +0.077] | 41 | 25 | 13 | 0.95R | 6.6 | 21 |
| pocket_pivot | confirm | 1,798 | +0.229 [+0.082, +0.372] | +0.064 [-0.015, +0.148] | -0.011 [-0.087, +0.066] | -0.028 [-0.147, +0.096] | +0.004 [-0.096, +0.107] | 48 | 28 | 18 | 0.86R | 9.5 | 30 |
| pullback | touch | 5,206 | +0.071 [+0.011, +0.133] | +0.021 [-0.009, +0.053] | -0.013 [-0.037, +0.011] | -0.028 [-0.066, +0.005] | +0.000 [-0.031, +0.035] | 30 | 20 | 11 | 0.43R | 8.2 | 5 |
| pullback | confirm | 823 | +0.042 [-0.027, +0.111] | -0.007 [-0.060, +0.048] | -0.028 [-0.088, +0.028] | -0.012 [-0.101, +0.080] | -0.042 [-0.112, +0.036] | 35 | 18 | 10 | 0.48R | 11.3 | 9 |
| spring | touch | 98 | +0.520 [+0.122, +0.921] (n<100) | +0.200 [-0.087, +0.497] (n<100) | +0.203 [-0.021, +0.433] (n<100) | +0.284 [-0.116, +0.683] (n<100) | +0.145 [-0.128, +0.432] (n<100) | 45 | 39 | 32 | 1.32R | 7.7 | 41 |
| spring | confirm | 25 | +0.254 [-0.238, +0.793] (n<100) | +0.178 [-0.218, +0.635] (n<100) | +0.042 [-0.361, +0.537] (n<100) | -0.026 [-0.236, +0.320] (n<100) | +0.096 [-0.592, +0.973] (n<100) | 52 | 20 | 16 | 0.78R | 11.6 | 60 |

| detector | entry | exits |
|---|---|---|
| breakout | touch | failed 87 %, time 6 %, trail 3 %, max_hold 2 %, be_stop 2 %, stop 0 % |
| breakout | confirm | failed 73 %, time 16 %, trail 5 %, be_stop 3 %, max_hold 2 %, stop 1 % |
| event | touch | time 37 %, stop 22 %, failed 14 %, trail 13 %, max_hold 12 %, be_stop 2 % |
| event | confirm | time 47 %, stop 20 %, failed 16 %, max_hold 8 %, trail 8 %, be_stop 2 % |
| pocket_pivot | touch | stop 36 %, time 21 %, failed 17 %, trail 11 %, max_hold 11 %, be_stop 4 % |
| pocket_pivot | confirm | time 32 %, stop 30 %, trail 15 %, failed 10 %, max_hold 8 %, be_stop 5 % |
| pullback | touch | failed 77 %, trail 17 %, stop 3 %, be_stop 2 %, max_hold 1 %, time 0 % |
| pullback | confirm | failed 77 %, trail 17 %, stop 3 %, time 2 %, max_hold 1 %, be_stop 1 % |
| spring | touch | failed 35 %, trail 32 %, time 13 %, stop 13 %, be_stop 7 % |
| spring | confirm | time 40 %, failed 28 %, trail 16 %, stop 12 %, be_stop 4 % |

| detector (touch) | feature | rank IC with R minus same-trend control, selection | confirmation |
|---|---|---|---|
| breakout | confidence | +0.078 (p 0.26, n 212) | +0.086 (p 0.16, n 265) |
| breakout | base_depth | -0.132 (p 0.06, n 212) | -0.100 (p 0.10, n 265) |
| breakout | base_length | +0.115 (p 0.10, n 212) | +0.103 (p 0.09, n 265) |
| breakout | dry_up | +0.110 (p 0.11, n 212) | +0.022 (p 0.72, n 265) |
| breakout | pivot_proximity | +0.023 (p 0.74, n 212) | -0.062 (p 0.31, n 265) |
| breakout | rs_percentile | +0.032 (p 0.65, n 211) | +0.120 (p 0.05, n 265) |
| breakout | tight_closes | -0.036 (p 0.61, n 212) | +0.016 (p 0.79, n 265) |
| event | confidence | +0.177 (p 0.07, n 107) | +0.071 (p 0.40, n 143) |
| event | close_position | -0.113 (p 0.25, n 107) | +0.015 (p 0.86, n 143) |
| event | gap_size | +0.219 (p 0.02, n 107) | -0.040 (p 0.64, n 143) |
| event | volume_ratio | +0.214 (p 0.03, n 107) | +0.119 (p 0.16, n 143) |
| pocket_pivot | confidence | +0.056 (p 0.01, n 2,051) | +0.038 (p 0.06, n 2,353) |
| pocket_pivot | close_position | +0.029 (p 0.19, n 2,051) | +0.017 (p 0.42, n 2,353) |
| pocket_pivot | location | -0.037 (p 0.09, n 2,051) | -0.017 (p 0.41, n 2,353) |
| pocket_pivot | rs_percentile | +0.079 (p 0.00, n 2,050) | +0.032 (p 0.12, n 2,353) |
| pocket_pivot | trend | +0.024 (p 0.27, n 2,051) | -0.007 (p 0.73, n 2,353) |
| pocket_pivot | volume_ratio | +0.047 (p 0.03, n 2,051) | +0.051 (p 0.01, n 2,353) |
| pullback | confidence | +0.056 (p 0.01, n 2,432) | +0.057 (p 0.00, n 2,774) |
| pullback | depth | +0.054 (p 0.01, n 2,432) | +0.034 (p 0.08, n 2,774) |
| pullback | ma_stack | +0.011 (p 0.58, n 2,432) | -0.018 (p 0.33, n 2,774) |
| pullback | reclaim_volume | +0.006 (p 0.76, n 2,432) | +0.020 (p 0.29, n 2,774) |
| pullback | rs_percentile | +0.039 (p 0.06, n 2,428) | +0.051 (p 0.01, n 2,774) |
| pullback | rsi_reset | +0.017 (p 0.39, n 2,432) | -0.004 (p 0.84, n 2,774) |
| spring | confidence | +0.078 (p 0.63, n 41) | -0.033 (p 0.81, n 57) |
| spring | base_tightness | +0.084 (p 0.60, n 41) | +0.100 (p 0.46, n 57) |
| spring | reclaim_volume | +0.093 (p 0.56, n 41) | -0.020 (p 0.88, n 57) |
| spring | rs_percentile | -0.012 (p 0.94, n 41) | -0.069 (p 0.61, n 57) |
| spring | time_to_reclaim | +0.061 (p 0.71, n 41) | +0.010 (p 0.94, n 57) |
| spring | undercut_depth | +0.057 (p 0.72, n 41) | +0.009 (p 0.95, n 57) |


## Same trades without the failed-setup exit (structural stop only)

| detector | entry | n | E[R] net | vs random | vs same-trend | sel half vs trend | conf half vs trend | win % | T1 % | T2 % | median MFE | median risk % | median hold |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| breakout | touch | 446 | +0.152 [+0.006, +0.304] | -0.056 [-0.135, +0.030] | -0.055 [-0.135, +0.038] | +0.005 [-0.136, +0.141] | -0.104 [-0.202, +0.006] | 52 | 17 | 10 | 0.60R | 14.0 | 40 |
| breakout | confirm | 166 | +0.175 [-0.013, +0.373] | -0.038 [-0.178, +0.121] | -0.001 [-0.133, +0.128] | +0.005 [-0.204, +0.213] (n<100) | -0.005 [-0.182, +0.169] (n<100) | 52 | 18 | 12 | 0.59R | 15.7 | 40 |
| event | touch | 250 | +0.030 [-0.113, +0.176] | +0.030 [-0.110, +0.161] | -0.006 [-0.139, +0.119] | -0.051 [-0.270, +0.150] | +0.029 [-0.134, +0.186] | 49 | 24 | 0 | 0.77R | 10.3 | 20 |
| event | confirm | 64 | -0.125 [-0.377, +0.130] (n<100) | -0.019 [-0.247, +0.203] (n<100) | -0.269 [-0.534, -0.006] (n<100) | -0.289 [-0.808, +0.208] (n<100) | -0.258 [-0.525, +0.052] (n<100) | 44 | 14 | 0 | 0.68R | 11.0 | 20 |
| pocket_pivot | touch | 4,341 | +0.270 [+0.097, +0.455] | +0.028 [-0.040, +0.097] | -0.012 [-0.068, +0.046] | -0.017 [-0.109, +0.072] | -0.008 [-0.079, +0.068] | 42 | 26 | 14 | 1.01R | 6.6 | 24 |
| pocket_pivot | confirm | 1,794 | +0.238 [+0.086, +0.381] | +0.057 [-0.022, +0.140] | -0.011 [-0.094, +0.068] | -0.040 [-0.178, +0.086] | +0.014 [-0.089, +0.123] | 49 | 28 | 19 | 0.88R | 9.5 | 30 |
| pullback | touch | 3,680 | +0.209 [+0.088, +0.331] | +0.044 [-0.007, +0.095] | +0.004 [-0.033, +0.043] | +0.035 [-0.031, +0.102] | -0.024 [-0.062, +0.015] | 50 | 38 | 21 | 1.03R | 8.2 | 24 |
| pullback | confirm | 765 | +0.133 [+0.023, +0.241] | -0.006 [-0.092, +0.080] | -0.029 [-0.113, +0.059] | -0.029 [-0.119, +0.067] | -0.029 [-0.165, +0.117] | 49 | 28 | 15 | 0.82R | 11.3 | 30 |
| spring | touch | 97 | +0.501 [+0.065, +0.923] (n<100) | +0.227 [-0.131, +0.538] (n<100) | +0.186 [-0.110, +0.475] (n<100) | +0.185 [-0.390, +0.668] (n<100) | +0.187 [-0.151, +0.551] (n<100) | 47 | 40 | 32 | 1.37R | 7.7 | 49 |
| spring | confirm | 25 | +0.176 [-0.352, +0.757] (n<100) | +0.097 [-0.382, +0.663] (n<100) | -0.327 [-0.884, +0.286] (n<100) | -0.503 [-1.374, +0.490] (n<100) | -0.189 [-0.895, +0.580] (n<100) | 52 | 20 | 16 | 0.78R | 11.6 | 60 |

## Findings

1. **The failed-setup rule removes the detector's own design.** "Close back inside the base" closes 87 % of breakouts, at a median of 1 session, and "close under the 20-day EMA" closes 77 % of pullbacks. The buy-stop sits 0.25 % over the pivot, so an ordinary down-close ends the trade; T1 is reached 7 % of the time. Without the rule raw E[R] rises (breakout +0.028R to +0.152R, pullback +0.071R to +0.209R), but so does the control's: the spread against same-trend stocks stays at zero.
2. **Breakout stops are very wide:** base low minus 1.5 ATR is a median 13.8 % risk, over the live risk caps. The measured move then pays under 1R, so T1 is the 1.5R floor on almost every breakout.
3. **Pocket pivot location passes 20 % of Stage 2 bars** (sampled), not the 10 % or less the order asks for. With the volume and close rules the whole detector passes 3.8 %.
4. **Confidence ranks weakly inside pullback and pocket pivot** (rank IC about +0.04 to +0.06 in both halves), carried by relative strength. It is an equal-weight score, not fitted.
5. **Spring** needs about 100 more trades before it can be judged. At this rate the live market gives roughly 14 a year.

## Limits

In-sample design choices, a survivor-biased symbol list, a bull-run sample and daily bars. Ten detector-and-entry cells were read here, so one good-looking cell is expected by chance. The earnings tag was not available for the event detector. Half at T1 with the stop moved to entry is my reading of "T1 partial"; the order gives no fraction.

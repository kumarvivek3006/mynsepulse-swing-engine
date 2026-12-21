# R-115: SUE test (seasonal-random-walk SUE, deciles per earnings season)

Research only. Nothing in the live engine changed. Run on the workspace; inputs exported from `swing.sue_quarterly`, `swing.bhav_px` (survivor-free bhavcopy store), `swing.events_calendar`, `swing.symbols`.

## 0. Coverage and sample

- Gate (a): denominator = SUE-eligible symbol-quarters (>= 8 prior quarters). Eligible quarters 25,289; with a SUE 19,923 (78.8% of eligible; interim 50% gate met, final 80% not met and not required by the order). Excluded by flag: std_zero (15).
- **Data horizon limit: the NSE results listing returns almost nothing after about 20 Apr 2025 (see section 8), so SUE events exist for filings 2020-05 .. 2025-04 only.** SUE events per filing year: 2020: 506, 2021: 1,789, 2022: 4,177, 2023: 3,999, 2024: 4,713, 2025: 1,405.
- Funnel: SUE events 19,923; symbol present in the bhavcopy store 16,589 (83.3%); with a 250-session exit window inside the price history 16,589; with an entry price and 20 days of history in the store 8,479 (the store keeps only securities above a monthly turnover cut, Rs 5 crore a day for the older months and Rs 1-3 crore for 2024 onwards, so the universe is more liquid in 2020-23 than in 2024-25). Passing the declared liquidity filter (20-day median traded value >= Rs 1 crore, close >= Rs 10): 8,417 (all symbols); of which in the current 556-name universe table: 4,844.
- Point-in-time deciles assigned (>= 400 reference events in the trailing 120 days): 7,142. Events per SUE decile (eligible): D1: 765, D2: 774, D3: 717, D4: 750, D5: 672, D6: 729, D7: 671, D8: 702, D9: 667, D10: 695.
- Results-calendar date found for the reaction proxy on 57% of events (else the filing date is used). Median lag filing date minus calendar date: 0 days.
- **Price source and survivorship.** Prices are the survivor-free bhavcopy store (delisted names included, prices adjusted with the exchange's previous close). The store keeps only securities above a per-month turnover cut (Rs 1 / 3 / 5 crore a day depending on the month fetched), so a stock whose liquidity collapses leaves the store; its series is closed at the last price (flag `ended`). Controls come from the same store, so the mechanics hit signal and control alike. `All symbols` is survivor-free; `current universe` (the 556-name table) is survivor-only and is shown to measure the survivorship effect.
- R-equivalent below = net return / (2 x ATR% proxy), ATR% proxy = 2.14 x the 20-session mean absolute daily return (calibrated against true ATR14/close on the 533-name adjusted universe). For 60-250 session holds with no stop, R is only a scale to compare with earlier E[R] tables; the return columns are the primary statistic.
- Costs: round trip 0.43% (0.63% when the 20-day median traded value is under Rs 10 crore). The short leg is priced with the same cost (conservative for futures; the cash market cannot hold overnight shorts, so the short leg is theoretical outside F&O names; `in_fno` is not populated in `swing.symbols`, so the F&O subset could not be isolated).

## 1. SUE D10 (long), All symbols (survivor-free); entry = open after the filing date

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 695 | +8.51% | +8.03% [+3.89%, +11.59%] (n=695) | +5.08% | **+2.5109% [+0.9566%, +4.0411%] (n=675)** | +4.6602% [+2.2378%, +7.8651%] (n=256) | +1.4107% [-0.4706%, +3.2494%] (n=399) | +3.59% | 58% | +1.00 [+0.50, +1.45] (n=676) |
| 120 | 695 | +13.93% | +13.45% [+7.37%, +19.91%] (n=695) | +9.31% | **+3.7839% [+1.6924%, +6.0263%] (n=675)** | +5.4317% [+2.8045%, +8.0148%] (n=256) | +2.6786% [+0.1165%, +6.0955%] (n=399) | +7.69% | 61% | +1.76 [+0.95, +2.57] (n=676) |
| 250 | 695 | +19.38% | +18.90% [+10.69%, +28.97%] (n=695) | +18.60% | **-0.1392% [-4.2562%, +4.4192%] (n=675)** | -3.1134% [-7.4630%, +1.4918%] (n=256) | +2.1271% [-3.5566%, +8.7481%] (n=399) | +10.25% | 58% | +2.73 [+1.49, +4.09] (n=676) |

## 2. SUE D1 (short side: excess = - (D1 minus random) - costs), All symbols (survivor-free)

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 765 | +4.34% | +3.84% [+0.83%, +6.76%] (n=765) | +4.06% | **+0.5466% [-0.7083%, +1.8354%] (n=748)** | +1.7706% [+0.4274%, +3.4430%] (n=285) | -0.1586% [-1.7816%, +1.5217%] (n=457) | +0.66% | 53% | +0.45 [+0.03, +0.96] (n=748) |
| 120 | 765 | +8.54% | +8.04% [+3.18%, +12.49%] (n=765) | +8.91% | **+1.4900% [-0.4757%, +3.7748%] (n=748)** | +3.5596% [+1.8449%, +6.2533%] (n=285) | +0.3658% [-2.6349%, +3.6321%] (n=457) | +0.97% | 52% | +0.98 [+0.27, +1.64] (n=748) |
| 250 | 765 | +18.48% | +17.98% [+11.03%, +26.63%] (n=765) | +18.25% | **+1.1543% [-3.5550%, +5.8935%] (n=748)** | +7.4909% [+1.8582%, +14.1683%] (n=285) | -2.4899% [-8.3611%, +2.8549%] (n=457) | +5.16% | 56% | +2.69 [+1.42, +4.18] (n=748) |

(For the 'avoid' reading: the D1 gross and net return columns above are the LONG return of D1 stocks; a negative long excess vs random means avoiding them helps.)

## 3. Long-short D10 minus D1 (theoretical, both legs net of costs), All symbols (survivor-free)

| H | n (long + short) | **L-S net excess vs random, CI** | L-S gross excess | L-S absolute net, no controls (D10 net return + short D1 P&L after cost) | selection half | confirmation half |
|---|---|---|---|---|---|---|
| 60 | 675 + 748 | **+3.0575% [+0.7220%, +5.4944%] (n=1423)** | +3.06% | +3.19% | +6.4308% [+3.6842%, +9.9695%] (n=541) | +1.2521% [-1.8110%, +4.0913%] (n=856) |
| 120 | 675 + 748 | **+5.2740% [+2.0563%, +8.6696%] (n=1423)** | +5.27% | +4.41% | +8.9913% [+5.6969%, +12.3999%] (n=541) | +3.0444% [-0.9331%, +8.1739%] (n=856) |
| 250 | 675 + 748 | **+1.0151% [-5.1420%, +7.9855%] (n=1423)** | +1.01% | -0.09% | +4.3774% [-2.8755%, +13.6228%] (n=541) | -0.3628% [-10.2983%, +9.4490%] (n=856) |

## 1. SUE D10 (long), Current 556-name universe (survivor-only); entry = open after the filing date

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 409 | +8.30% | +7.85% [+4.53%, +11.34%] (n=409) | +4.99% | **+2.7926% [+0.3416%, +5.4957%] (n=407)** | +6.0450% [+2.2246%, +10.6695%] (n=143) | +1.3060% [-1.8308%, +3.9264%] (n=246) | +4.03% | 59% | +1.10 [+0.59, +1.58] (n=408) |
| 120 | 409 | +14.72% | +14.27% [+8.60%, +20.05%] (n=409) | +9.14% | **+5.1302% [+2.4396%, +8.1190%] (n=407)** | +9.4897% [+5.7640%, +14.1246%] (n=143) | +2.7173% [-1.2383%, +5.9791%] (n=246) | +9.49% | 65% | +2.08 [+1.30, +2.96] (n=408) |
| 250 | 409 | +24.73% | +24.28% [+15.55%, +34.47%] (n=409) | +19.00% | **+5.0891% [-0.1058%, +10.5363%] (n=407)** | +10.3239% [+4.0400%, +17.5723%] (n=143) | +3.0729% [-3.9308%, +9.5429%] (n=246) | +16.27% | 64% | +3.75 [+2.37, +5.48] (n=408) |

## 2. SUE D1 (short side: excess = - (D1 minus random) - costs), Current 556-name universe (survivor-only)

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 359 | +5.89% | +5.44% [+1.90%, +9.19%] (n=359) | +3.54% | **-1.7930% [-3.3962%, -0.4451%] (n=356)** | -1.2162% [-3.0128%, +0.3775%] (n=157) | -1.9181% [-4.1633%, +0.3976%] (n=196) | +2.11% | 58% | +0.73 [+0.19, +1.31] (n=356) |
| 120 | 359 | +13.52% | +13.07% [+6.87%, +19.16%] (n=359) | +9.73% | **-2.9487% [-5.7400%, +0.5112%] (n=356)** | -3.6254% [-6.8838%, +1.1308%] (n=157) | -1.8757% [-6.3586%, +4.1483%] (n=196) | +6.92% | 61% | +1.74 [+0.84, +2.70] (n=356) |
| 250 | 359 | +30.46% | +30.01% [+21.13%, +40.43%] (n=359) | +21.87% | **-6.6391% [-11.7664%, -1.7206%] (n=356)** | -2.9220% [-11.8583%, +7.0908%] (n=157) | -9.2133% [-14.0653%, -4.4627%] (n=196) | +15.89% | 66% | +4.49 [+2.90, +6.19] (n=356) |

(For the 'avoid' reading: the D1 gross and net return columns above are the LONG return of D1 stocks; a negative long excess vs random means avoiding them helps.)

## 3. Long-short D10 minus D1 (theoretical, both legs net of costs), Current 556-name universe (survivor-only)

| H | n (long + short) | **L-S net excess vs random, CI** | L-S gross excess | L-S absolute net, no controls (D10 net return + short D1 P&L after cost) | selection half | confirmation half |
|---|---|---|---|---|---|---|
| 60 | 407 + 356 | **+0.9996% [-2.1053%, +4.1654%] (n=763)** | +1.00% | +1.51% | +4.8288% [+0.5832%, +10.5921%] (n=300) | -0.6121% [-4.7618%, +3.1097%] (n=442) |
| 120 | 407 + 356 | **+2.1815% [-1.7430%, +6.3100%] (n=763)** | +2.18% | +0.30% | +5.8643% [+0.3092%, +11.5003%] (n=300) | +0.8416% [-4.9666%, +7.3923%] (n=442) |
| 250 | 407 + 356 | **-1.5500% [-8.8831%, +6.4595%] (n=763)** | -1.55% | -6.63% | +7.4018% [-6.3465%, +21.5813%] (n=300) | -6.1405% [-15.8928%, +2.2461%] (n=442) |

## 4. Per entry year and per market regime (all symbols, net excess vs random; D10 long, D1 short, L-S = sum)

**H = 120 sessions**

| year | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| 2021 | +12.296% (n=18, n<100) | +1.095% (n=40, n<100) | +13.39% |
| 2022 | +4.081% [+0.414%, +7.741%] (n=171) | +3.598% [+0.812%, +7.923%] (n=176) | +7.68% |
| 2023 | +5.204% [+0.798%, +8.239%] (n=157) | +4.103% [+0.667%, +7.616%] (n=158) | +9.31% |
| 2024 | +3.252% [-0.044%, +8.201%] (n=266) | -1.353% [-5.238%, +3.337%] (n=297) | +1.90% |
| 2025 | -0.749% (n=63, n<100) | +2.480% (n=77, n<100) | +1.73% |

| regime at entry | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| market up (EW index above 200-day average) | +3.602% [+1.323%, +5.969%] (n=635) | +1.516% [-0.663%, +3.816%] (n=694) | +5.12% |
| market down | +6.665% [-0.719%, +28.386%] (n=40, n<100) | +1.160% [-6.784%, +5.160%] (n=54, n<100) | +7.82% |

**H = 250 sessions**

| year | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| 2021 | -14.295% (n=18, n<100) | +6.371% (n=40, n<100) | -7.92% |
| 2022 | -2.291% [-8.203%, +3.592%] (n=171) | +7.506% [+1.938%, +14.937%] (n=176) | +5.22% |
| 2023 | +2.696% [-11.103%, +17.456%] (n=157) | +6.803% [-4.638%, +16.830%] (n=158) | +9.50% |
| 2024 | -1.686% [-5.555%, +0.679%] (n=266) | -6.086% [-14.766%, +0.358%] (n=297) | -7.77% |
| 2025 | +9.208% (n=63, n<100) | +0.262% (n=77, n<100) | +9.47% |

| regime at entry | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| market up (EW index above 200-day average) | -1.495% [-5.436%, +3.168%] (n=635) | +1.370% [-3.543%, +6.475%] (n=694) | -0.12% |
| market down | +21.376% [+10.534%, +30.987%] (n=40, n<100) | -1.623% [-12.343%, -0.260%] (n=54, n<100) | +19.75% |

## 5. Robustness (all symbols, net excess vs random)

| variant | H | D10 long | D1 short | L-S |
|---|---|---|---|---|
| industry-matched controls (base) | 60 | +2.511% [+0.949%, +4.286%] (n=675) | +0.547% [-0.729%, +1.736%] (n=748) | +3.06% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 60 | +2.973% [+1.053%, +5.078%] (n=613) | -0.335% [-2.084%, +1.222%] (n=665) | +2.64% |
| liquid tier only (median traded value >= Rs 10 crore) | 60 | +1.529% [-0.413%, +3.335%] (n=512) | -0.018% [-1.337%, +1.499%] (n=495) | +1.51% |
| series did not end early | 60 | +2.944% [+1.294%, +4.656%] (n=630) | -0.586% [-1.978%, +0.961%] (n=663) | +2.36% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 60 | +2.379% [+0.674%, +4.260%] (n=661) | +0.666% [-0.582%, +1.898%] (n=739) | +3.05% |
| industry-matched controls (base) | 120 | +3.784% [+1.658%, +6.217%] (n=675) | +1.490% [-0.409%, +3.686%] (n=748) | +5.27% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 120 | +3.188% [+0.654%, +6.194%] (n=613) | -0.484% [-2.866%, +1.929%] (n=665) | +2.70% |
| liquid tier only (median traded value >= Rs 10 crore) | 120 | +2.131% [-0.028%, +4.790%] (n=512) | +0.774% [-1.551%, +3.064%] (n=495) | +2.91% |
| series did not end early | 120 | +4.714% [+2.344%, +7.474%] (n=624) | -0.606% [-2.508%, +1.597%] (n=657) | +4.11% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 120 | +3.394% [+1.284%, +5.663%] (n=661) | +1.560% [-0.534%, +3.768%] (n=739) | +4.95% |
| industry-matched controls (base) | 250 | -0.139% [-3.962%, +4.033%] (n=675) | +1.154% [-3.844%, +5.363%] (n=748) | +1.02% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 250 | +1.173% [-2.947%, +5.828%] (n=613) | -3.335% [-7.918%, +1.089%] (n=665) | -2.16% |
| liquid tier only (median traded value >= Rs 10 crore) | 250 | +0.776% [-3.325%, +6.135%] (n=512) | +1.813% [-3.429%, +6.435%] (n=495) | +2.59% |
| series did not end early | 250 | +1.570% [-2.495%, +6.066%] (n=608) | -1.542% [-6.563%, +3.017%] (n=649) | +0.03% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 250 | -0.283% [-4.387%, +4.113%] (n=661) | +1.429% [-2.775%, +6.005%] (n=739) | +1.15% |

Winsorized (excess clipped at the 2.5th / 97.5th percentile of all D10+D1 events, base controls):

| H | D10 long | D1 short | L-S |
|---|---|---|---|
| 60 | +1.677% [+0.519%, +2.933%] (n=675) | +0.963% [-0.276%, +2.088%] (n=748) | +2.64% |
| 120 | +2.607% [+0.959%, +4.555%] (n=675) | +2.482% [+0.469%, +4.449%] (n=748) | +5.09% |
| 250 | -0.853% [-4.134%, +2.793%] (n=675) | +3.651% [-0.369%, +8.082%] (n=748) | +2.80% |

### 5b. Decile profile (placebo and monotonicity): every point-in-time SUE decile, LONG net excess vs matched random, entry = open after the filing date, all symbols

A working signal rises with the decile; the middle deciles are the placebo (their excess should be near zero if the controls are unbiased).

| decile | n | 60 sessions | 120 sessions | 250 sessions |
|---|---|---|---|---|
| D1 | 765 | -0.54% [-1.85%, +0.72%] (n=748) | -1.49% [-3.63%, +0.62%] (n=748) | -1.15% [-5.78%, +3.26%] (n=748) |
| D2 | 774 | -2.24% [-4.18%, -0.47%] (n=759) | -3.62% [-5.70%, -1.61%] (n=759) | -8.07% [-11.83%, -4.91%] (n=759) |
| D3 | 717 | -0.84% [-2.82%, +1.23%] (n=698) | -1.14% [-3.45%, +0.80%] (n=698) | -2.16% [-6.12%, +1.69%] (n=698) |
| D4 | 750 | -1.10% [-2.49%, +0.46%] (n=725) | -1.93% [-4.53%, +1.15%] (n=725) | -4.02% [-9.59%, +1.01%] (n=725) |
| D5 | 672 | +0.21% [-1.62%, +2.26%] (n=655) | -1.97% [-4.16%, +0.35%] (n=655) | -2.11% [-6.13%, +1.47%] (n=655) |
| D6 | 729 | +0.25% [-1.85%, +2.29%] (n=710) | +0.54% [-3.58%, +4.19%] (n=710) | +4.43% [-1.76%, +10.31%] (n=710) |
| D7 | 671 | -0.95% [-2.55%, +0.53%] (n=654) | +1.72% [-0.88%, +4.39%] (n=654) | +1.13% [-3.36%, +5.63%] (n=654) |
| D8 | 702 | -0.19% [-2.11%, +1.84%] (n=688) | -0.32% [-3.29%, +2.59%] (n=688) | +0.70% [-4.67%, +5.78%] (n=688) |
| D9 | 667 | -0.14% [-1.58%, +1.59%] (n=649) | -1.36% [-3.55%, +0.84%] (n=649) | -4.54% [-9.14%, +0.24%] (n=649) |
| D10 | 695 | +2.51% [+0.85%, +4.17%] (n=675) | +3.78% [+1.72%, +6.08%] (n=675) | -0.14% [-4.18%, +4.29%] (n=675) |

Spearman rank correlation between the decile and the long net excess (120 sessions, per event): +0.048; D4-D7 pooled placebo excess (120): -1.052% [-1.920%, -0.211%] (n=5538).

Ranking-choice check: of the point-in-time D10 events, 100% are in the top two deciles of the ex-post cross-section of the same fiscal quarter (n=695), so the two ranking schemes pick largely the same names; the ex-post scheme uses filers not yet reported at the time and is not tradable.

## 6. SUE vs the reaction proxy, same universe, same entry (common entry = later of the SUE spec entry and the open after reaction day + 2)

D10 / D1 are the point-in-time deciles of each signal. 'excess' = net excess vs matched random.

| H | signal | D10 long excess | D1 short excess | **L-S** | selection half L-S | confirmation half L-S |
|---|---|---|---|---|---|---|
| 60 | SUE | +1.328% [-0.176%, +2.833%] (n=669) | +0.843% [-0.697%, +2.606%] (n=731) | **+2.171% [-0.201%, +4.496%] (n=1400)** | +4.679% [+0.555%, +9.390%] (n=525) | +1.107% [-1.350%, +3.707%] (n=857) |
| 60 | reaction (AR4) | +2.176% [+0.165%, +4.378%] (n=679) | +3.000% [+0.864%, +5.103%] (n=707) | **+5.176% [+1.253%, +8.452%] (n=1386)** | +7.055% [+0.134%, +12.572%] (n=499) | +4.576% [+0.375%, +9.463%] (n=866) |
| 120 | SUE | +2.845% [+0.857%, +4.694%] (n=669) | +0.122% [-2.482%, +2.833%] (n=731) | **+2.966% [+0.037%, +6.230%] (n=1400)** | +5.096% [-0.187%, +10.889%] (n=525) | +1.707% [-1.725%, +5.738%] (n=857) |
| 120 | reaction (AR4) | +1.050% [-2.065%, +4.425%] (n=679) | +3.100% [-0.235%, +6.475%] (n=707) | **+4.151% [-1.315%, +9.593%] (n=1386)** | +10.777% [+0.830%, +18.410%] (n=499) | +1.153% [-3.794%, +6.771%] (n=866) |
| 250 | SUE | -0.093% [-4.738%, +4.362%] (n=669) | -0.876% [-4.862%, +2.814%] (n=731) | **-0.970% [-7.770%, +4.990%] (n=1400)** | +4.504% [-8.757%, +15.140%] (n=525) | -3.113% [-10.783%, +3.462%] (n=857) |
| 250 | reaction (AR4) | +2.447% [-2.917%, +7.275%] (n=679) | +3.772% [-0.637%, +8.604%] (n=707) | **+6.219% [-1.242%, +14.039%] (n=1386)** | +10.355% [-8.028%, +26.557%] (n=499) | +4.645% [-1.544%, +12.580%] (n=866) |

### 6b. Incremental information: one signal within the neutral band (deciles 4-7) of the other, common entry

| H | test | D10 long excess | D1 short excess | **L-S** |
|---|---|---|---|---|
| 60 | SUE D10 / D1 among reaction D4-D7 | +2.058% [-0.848%, +4.523%] (n=239) | +1.608% [-0.796%, +5.050%] (n=281) | **+3.666% [-0.147%, +7.755%] (n=520)** |
| 60 | reaction D10 / D1 among SUE D4-D7 | +1.755% [-1.464%, +4.733%] (n=233) | +2.109% [-0.935%, +4.931%] (n=228) | **+3.863% [-0.546%, +8.134%] (n=461)** |
| 120 | SUE D10 / D1 among reaction D4-D7 | +3.254% [-0.459%, +6.813%] (n=239) | -1.039% [-4.763%, +3.104%] (n=281) | **+2.215% [-2.524%, +7.318%] (n=520)** |
| 120 | reaction D10 / D1 among SUE D4-D7 | -0.530% [-4.804%, +4.002%] (n=233) | +2.652% [-2.107%, +7.693%] (n=228) | **+2.123% [-5.738%, +9.990%] (n=461)** |
| 250 | SUE D10 / D1 among reaction D4-D7 | +0.247% [-7.372%, +6.779%] (n=239) | -3.263% [-9.717%, +3.560%] (n=281) | **-3.015% [-14.437%, +7.427%] (n=520)** |
| 250 | reaction D10 / D1 among SUE D4-D7 | -1.987% [-12.878%, +8.293%] (n=233) | +3.291% [-2.177%, +8.427%] (n=228) | **+1.303% [-12.797%, +12.755%] (n=461)** |

Neutral-band note: the events above are drawn only from rows that are extreme (D1/D10) on one signal; the other signal's neutral band is therefore thin. Read the n values.

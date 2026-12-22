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
| 60 | 695 | +9.54% | +9.06% [+5.32%, +12.89%] (n=695) | +6.06% | **+2.5876% [+0.8939%, +4.5880%] (n=675)** | +4.0986% [+1.6957%, +7.2595%] (n=256) | +1.9160% [-0.4349%, +4.2479%] (n=399) | +3.90% | 59% | +1.11 [+0.62, +1.62] (n=676) |
| 120 | 695 | +15.51% | +15.03% [+9.15%, +21.22%] (n=695) | +11.70% | **+3.0233% [+0.8633%, +5.5981%] (n=675)** | +2.4469% [-0.9374%, +5.6467%] (n=256) | +3.7576% [+0.7249%, +7.4153%] (n=399) | +8.26% | 62% | +1.95 [+1.10, +2.78] (n=676) |
| 250 | 695 | +26.75% | +26.27% [+17.58%, +36.62%] (n=695) | +24.58% | **+1.0327% [-3.1697%, +4.8971%] (n=675)** | -2.9739% [-9.4150%, +2.6724%] (n=256) | +4.8070% [+0.4654%, +10.2249%] (n=399) | +12.93% | 62% | +3.60 [+2.24, +5.03] (n=676) |

## 2. SUE D1 (short side: excess = - (D1 minus random) - costs), All symbols (survivor-free)

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 765 | +4.78% | +4.28% [+1.24%, +7.37%] (n=765) | +5.76% | **+1.8325% [+0.1275%, +3.6184%] (n=748)** | +3.0248% [+1.1019%, +5.3729%] (n=285) | +1.1743% [-1.1574%, +3.3642%] (n=457) | +0.91% | 53% | +0.51 [+0.06, +0.99] (n=748) |
| 120 | 765 | +9.24% | +8.74% [+4.12%, +13.73%] (n=765) | +10.94% | **+2.8371% [+0.3666%, +5.4321%] (n=748)** | +3.5316% [+1.3949%, +6.3396%] (n=285) | +2.5121% [-1.4020%, +6.6420%] (n=457) | +1.18% | 52% | +1.09 [+0.42, +1.76] (n=748) |
| 250 | 765 | +21.31% | +20.81% [+13.17%, +30.73%] (n=765) | +22.52% | **+2.7780% [-0.6526%, +6.1349%] (n=748)** | +5.5490% [+1.8761%, +9.4694%] (n=285) | +1.1837% [-3.6152%, +5.4456%] (n=457) | +6.06% | 58% | +3.08 [+1.75, +4.75] (n=748) |

(For the 'avoid' reading: the D1 gross and net return columns above are the LONG return of D1 stocks; a negative long excess vs random means avoiding them helps.)

## 3. Long-short D10 minus D1 (theoretical, both legs net of costs), All symbols (survivor-free)

| H | n (long + short) | **L-S net excess vs random, CI** | L-S gross excess | L-S absolute net, no controls (D10 net return + short D1 P&L after cost) | selection half | confirmation half |
|---|---|---|---|---|---|---|
| 60 | 675 + 748 | **+4.4201% [+1.4523%, +7.7330%] (n=1423)** | +4.42% | +3.78% | +7.1235% [+3.4834%, +12.1088%] (n=541) | +3.0903% [-0.9815%, +6.8507%] (n=856) |
| 120 | 675 + 748 | **+5.8604% [+2.2985%, +9.7061%] (n=1423)** | +5.86% | +5.28% | +5.9785% [+1.1027%, +10.0068%] (n=541) | +6.2697% [+1.1530%, +11.9167%] (n=856) |
| 250 | 675 + 748 | **+3.8107% [-1.1275%, +8.9799%] (n=1423)** | +3.81% | +4.45% | +2.5750% [-3.7047%, +9.2245%] (n=541) | +5.9907% [-0.6643%, +13.4609%] (n=856) |

## 1. SUE D10 (long), Current 556-name universe (survivor-only); entry = open after the filing date

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 409 | +9.05% | +8.61% [+4.73%, +12.61%] (n=409) | +5.77% | **+2.7670% [+0.2633%, +5.2891%] (n=407)** | +5.8267% [+2.6875%, +9.8468%] (n=143) | +1.3104% [-2.2580%, +4.6683%] (n=246) | +4.16% | 60% | +1.19 [+0.66, +1.72] (n=408) |
| 120 | 409 | +16.38% | +15.93% [+9.90%, +21.46%] (n=409) | +12.45% | **+3.4930% [+0.3665%, +6.3936%] (n=407)** | +6.7137% [+2.7967%, +10.7188%] (n=143) | +2.1377% [-2.5170%, +6.0994%] (n=246) | +10.15% | 66% | +2.29 [+1.39, +3.12] (n=408) |
| 250 | 409 | +29.91% | +29.47% [+20.63%, +39.09%] (n=409) | +26.19% | **+3.1066% [-2.2472%, +7.9003%] (n=407)** | +6.1358% [-2.8863%, +15.1861%] (n=143) | +2.7014% [-5.4519%, +7.9356%] (n=246) | +18.44% | 67% | +4.43 [+3.03, +6.37] (n=408) |

## 2. SUE D1 (short side: excess = - (D1 minus random) - costs), Current 556-name universe (survivor-only)

| H | n | gross return | net return, CI | matched random net | **net excess vs random, CI** | selection half | confirmation half | median net | win rate | R-equivalent |
|---|---|---|---|---|---|---|---|---|---|---|
| 60 | 359 | +6.15% | +5.69% [+2.27%, +9.48%] (n=359) | +5.62% | **+0.0224% [-1.7996%, +1.9567%] (n=356)** | +1.0264% [-1.4957%, +4.1586%] (n=157) | -0.3821% [-2.6513%, +1.9225%] (n=196) | +2.25% | 59% | +0.76 [+0.15, +1.32] (n=356) |
| 120 | 359 | +14.13% | +13.68% [+8.00%, +19.57%] (n=359) | +11.00% | **-2.2898% [-5.6708%, +1.1793%] (n=356)** | -3.1434% [-7.5689%, +2.2685%] (n=157) | -1.1058% [-5.3827%, +4.2139%] (n=196) | +7.04% | 62% | +1.86 [+0.96, +2.81] (n=356) |
| 250 | 359 | +32.84% | +32.38% [+22.61%, +43.22%] (n=359) | +23.46% | **-7.4441% [-12.5841%, -2.4201%] (n=356)** | -7.8066% [-16.5221%, +2.0122%] (n=157) | -6.7410% [-12.6703%, -1.0336%] (n=196) | +17.85% | 67% | +4.96 [+3.14, +7.04] (n=356) |

(For the 'avoid' reading: the D1 gross and net return columns above are the LONG return of D1 stocks; a negative long excess vs random means avoiding them helps.)

## 3. Long-short D10 minus D1 (theoretical, both legs net of costs), Current 556-name universe (survivor-only)

| H | n (long + short) | **L-S net excess vs random, CI** | L-S gross excess | L-S absolute net, no controls (D10 net return + short D1 P&L after cost) | selection half | confirmation half |
|---|---|---|---|---|---|---|
| 60 | 407 + 356 | **+2.7894% [-0.7650%, +6.8213%] (n=763)** | +2.79% | +2.01% | +6.8531% [+2.2264%, +13.3657%] (n=300) | +0.9283% [-3.1879%, +5.5792%] (n=442) |
| 120 | 407 + 356 | **+1.2032% [-3.6758%, +5.7260%] (n=763)** | +1.20% | +1.35% | +3.5703% [-2.8224%, +9.8611%] (n=300) | +1.0319% [-5.3812%, +7.5311%] (n=442) |
| 250 | 407 + 356 | **-4.3375% [-12.0097%, +2.7703%] (n=763)** | -4.34% | -3.83% | -1.6708% [-13.8625%, +10.3700%] (n=300) | -4.0396% [-13.6102%, +4.3222%] (n=442) |

## 4. Per entry year and per market regime (all symbols, net excess vs random; D10 long, D1 short, L-S = sum)

**H = 120 sessions**

| year | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| 2021 | +15.311% (n=18, n<100) | +1.654% (n=40, n<100) | +16.97% |
| 2022 | +1.971% [-3.076%, +4.801%] (n=171) | +5.123% [+1.998%, +8.502%] (n=176) | +7.09% |
| 2023 | +2.739% [-4.619%, +9.543%] (n=157) | +2.924% [-1.982%, +9.560%] (n=158) | +5.66% |
| 2024 | +3.449% [+0.565%, +7.461%] (n=266) | +1.123% [-3.381%, +6.698%] (n=297) | +4.57% |
| 2025 | +1.276% (n=63, n<100) | +4.662% (n=77, n<100) | +5.94% |

| regime at entry | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| market up (EW index above 200-day average) | +2.627% [+0.156%, +5.182%] (n=639) | +2.804% [+0.296%, +5.564%] (n=709) | +5.43% |
| market down | +10.051% [+1.098%, +25.761%] (n=36, n<100) | +3.440% [-10.623%, +6.463%] (n=39, n<100) | +13.49% |

**H = 250 sessions**

| year | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| 2021 | -10.806% (n=18, n<100) | +2.070% (n=40, n<100) | -8.74% |
| 2022 | -4.405% [-10.601%, +2.571%] (n=171) | +6.949% [+4.217%, +10.890%] (n=176) | +2.54% |
| 2023 | +0.715% [-13.183%, +11.267%] (n=157) | +5.902% [-2.497%, +13.738%] (n=158) | +6.62% |
| 2024 | +3.929% [-0.080%, +10.076%] (n=266) | -2.648% [-8.964%, +2.005%] (n=297) | +1.28% |
| 2025 | +7.738% (n=63, n<100) | +8.133% (n=77, n<100) | +15.87% |

| regime at entry | D10 long excess (n) | D1 short excess (n) | L-S |
|---|---|---|---|
| market up (EW index above 200-day average) | -0.159% [-4.816%, +4.422%] (n=639) | +2.465% [-1.080%, +5.957%] (n=709) | +2.31% |
| market down | +22.186% [+17.076%, +27.579%] (n=36, n<100) | +8.468% [-9.189%, +11.530%] (n=39, n<100) | +30.65% |

## 5. Robustness (all symbols, net excess vs random)

| variant | H | D10 long | D1 short | L-S |
|---|---|---|---|---|
| industry-matched controls (base) | 60 | +2.588% [+0.821%, +4.415%] (n=675) | +1.832% [+0.044%, +3.484%] (n=748) | +4.42% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 60 | +2.462% [+0.730%, +4.274%] (n=611) | +0.361% [-1.285%, +1.968%] (n=664) | +2.82% |
| liquid tier only (median traded value >= Rs 10 crore) | 60 | +1.565% [-0.581%, +3.527%] (n=512) | +1.480% [+0.043%, +3.165%] (n=495) | +3.04% |
| series did not end early | 60 | +3.114% [+1.303%, +5.215%] (n=630) | +0.891% [-0.804%, +2.608%] (n=663) | +4.01% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 60 | +2.437% [+0.515%, +4.497%] (n=661) | +2.002% [+0.288%, +3.658%] (n=739) | +4.44% |
| industry-matched controls (base) | 120 | +3.023% [+0.629%, +5.466%] (n=675) | +2.837% [+0.421%, +5.649%] (n=748) | +5.86% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 120 | +3.955% [+1.462%, +6.604%] (n=611) | +1.242% [-1.211%, +3.491%] (n=664) | +5.20% |
| liquid tier only (median traded value >= Rs 10 crore) | 120 | +2.316% [-0.065%, +5.161%] (n=512) | +1.783% [-0.470%, +4.240%] (n=495) | +4.10% |
| series did not end early | 120 | +3.970% [+1.551%, +6.318%] (n=624) | +0.785% [-1.686%, +3.716%] (n=657) | +4.76% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 120 | +2.757% [+0.504%, +4.895%] (n=661) | +2.853% [+0.322%, +5.385%] (n=739) | +5.61% |
| industry-matched controls (base) | 250 | +1.033% [-3.179%, +5.328%] (n=675) | +2.778% [-0.731%, +6.264%] (n=748) | +3.81% |
| momentum-matched controls (vol, liquidity, 60-day momentum) | 250 | +2.865% [-1.496%, +7.479%] (n=611) | -0.299% [-3.506%, +2.642%] (n=664) | +2.57% |
| liquid tier only (median traded value >= Rs 10 crore) | 250 | -0.396% [-4.661%, +3.737%] (n=512) | +2.171% [-1.837%, +6.094%] (n=495) | +1.77% |
| series did not end early | 250 | +3.059% [-1.086%, +7.311%] (n=608) | -0.492% [-5.063%, +3.429%] (n=649) | +2.57% |
| ex-ante presence (stock already in the store 21 sessions before entry) | 250 | +0.341% [-3.812%, +4.189%] (n=661) | +2.926% [-0.417%, +5.968%] (n=739) | +3.27% |

Winsorized (excess clipped at the 2.5th / 97.5th percentile of all D10+D1 events, base controls):

| H | D10 long | D1 short | L-S |
|---|---|---|---|
| 60 | +1.637% [+0.281%, +3.002%] (n=675) | +2.542% [+0.789%, +4.203%] (n=748) | +4.18% |
| 120 | +1.342% [-0.481%, +3.221%] (n=675) | +3.908% [+1.604%, +6.279%] (n=748) | +5.25% |
| 250 | -0.490% [-3.996%, +2.674%] (n=675) | +5.397% [+2.502%, +8.352%] (n=748) | +4.91% |

### 5b. Decile profile (placebo and monotonicity): every point-in-time SUE decile, LONG net excess vs matched random, entry = open after the filing date, all symbols

A working signal rises with the decile; the middle deciles are the placebo (their excess should be near zero if the controls are unbiased).

| decile | n | 60 sessions | 120 sessions | 250 sessions |
|---|---|---|---|---|
| D1 | 765 | -1.83% [-3.68%, -0.16%] (n=748) | -2.84% [-5.44%, -0.35%] (n=748) | -2.78% [-6.06%, +0.43%] (n=748) |
| D2 | 774 | -2.55% [-4.29%, -0.87%] (n=759) | -3.92% [-6.67%, -1.27%] (n=759) | -5.12% [-8.51%, -1.85%] (n=759) |
| D3 | 717 | -0.16% [-1.96%, +1.50%] (n=698) | -1.92% [-4.45%, +0.50%] (n=698) | -3.68% [-7.61%, -0.12%] (n=698) |
| D4 | 750 | -1.67% [-3.25%, -0.21%] (n=725) | -2.61% [-4.41%, -0.77%] (n=725) | -4.17% [-9.54%, +0.07%] (n=725) |
| D5 | 672 | -1.47% [-3.46%, +0.79%] (n=655) | -2.60% [-5.00%, +0.09%] (n=655) | -1.53% [-7.31%, +3.46%] (n=655) |
| D6 | 729 | +0.60% [-1.10%, +2.35%] (n=710) | +1.23% [-2.21%, +4.88%] (n=710) | +5.92% [-0.22%, +11.66%] (n=710) |
| D7 | 671 | -0.71% [-2.30%, +0.96%] (n=654) | +0.67% [-1.45%, +2.91%] (n=654) | -1.15% [-5.28%, +3.29%] (n=654) |
| D8 | 702 | -0.04% [-2.04%, +1.94%] (n=688) | +1.49% [-1.57%, +4.28%] (n=688) | +1.07% [-4.03%, +6.36%] (n=688) |
| D9 | 667 | -0.25% [-2.29%, +1.78%] (n=649) | -1.13% [-3.71%, +1.74%] (n=649) | -2.73% [-6.94%, +1.20%] (n=649) |
| D10 | 695 | +2.59% [+0.87%, +4.39%] (n=675) | +3.02% [+0.75%, +5.44%] (n=675) | +1.03% [-3.38%, +5.07%] (n=675) |

Spearman rank correlation between the decile and the long net excess (120 sessions, per event): +0.046; D4-D7 pooled placebo excess (120): -1.140% [-1.872%, -0.412%] (n=5538).

Ranking-choice check: of the point-in-time D10 events, 100% are in the top two deciles of the ex-post cross-section of the same fiscal quarter (n=695), so the two ranking schemes pick largely the same names; the ex-post scheme uses filers not yet reported at the time and is not tradable.

## 6. SUE vs the reaction proxy, same universe, same entry (common entry = later of the SUE spec entry and the open after reaction day + 2)

D10 / D1 are the point-in-time deciles of each signal. 'excess' = net excess vs matched random.

| H | signal | D10 long excess | D1 short excess | **L-S** | selection half L-S | confirmation half L-S |
|---|---|---|---|---|---|---|
| 60 | SUE | +2.137% [+0.208%, +4.064%] (n=669) | +0.594% [-0.802%, +2.206%] (n=731) | **+2.731% [+0.324%, +5.194%] (n=1400)** | +4.132% [+0.144%, +8.604%] (n=525) | +2.221% [-0.603%, +5.072%] (n=857) |
| 60 | reaction (AR4) | +2.288% [+0.278%, +4.506%] (n=680) | +4.361% [+2.468%, +6.038%] (n=709) | **+6.649% [+3.136%, +9.578%] (n=1389)** | +7.080% [+0.203%, +13.186%] (n=499) | +6.597% [+3.382%, +9.925%] (n=869) |
| 120 | SUE | +1.643% [-0.482%, +3.663%] (n=669) | +2.846% [-0.157%, +6.300%] (n=731) | **+4.489% [+1.032%, +8.063%] (n=1400)** | +6.322% [+0.632%, +11.395%] (n=525) | +3.592% [-0.684%, +8.727%] (n=857) |
| 120 | reaction (AR4) | +2.921% [+0.256%, +5.956%] (n=680) | +3.563% [+0.933%, +6.597%] (n=709) | **+6.484% [+1.924%, +11.093%] (n=1389)** | +9.230% [+2.345%, +14.840%] (n=499) | +5.435% [+0.146%, +11.946%] (n=869) |
| 250 | SUE | +2.552% [-2.330%, +7.236%] (n=669) | +2.857% [-0.957%, +6.910%] (n=731) | **+5.408% [+0.179%, +11.038%] (n=1400)** | +5.651% [-3.186%, +13.106%] (n=525) | +5.271% [-2.053%, +13.487%] (n=857) |
| 250 | reaction (AR4) | +6.315% [+0.223%, +12.432%] (n=680) | +9.551% [+5.575%, +14.676%] (n=709) | **+15.866% [+8.430%, +24.887%] (n=1389)** | +18.935% [+5.201%, +36.513%] (n=499) | +14.021% [+6.843%, +24.770%] (n=869) |

### 6b. Incremental information: one signal within the neutral band (deciles 4-7) of the other, common entry

| H | test | D10 long excess | D1 short excess | **L-S** |
|---|---|---|---|---|
| 60 | SUE D10 / D1 among reaction D4-D7 | +2.117% [-0.396%, +4.775%] (n=240) | +0.424% [-1.513%, +2.983%] (n=281) | **+2.541% [-0.728%, +6.298%] (n=521)** |
| 60 | reaction D10 / D1 among SUE D4-D7 | +0.110% [-2.663%, +2.648%] (n=234) | +4.148% [+1.016%, +6.917%] (n=230) | **+4.258% [+0.133%, +8.294%] (n=464)** |
| 120 | SUE D10 / D1 among reaction D4-D7 | +1.546% [-1.653%, +5.028%] (n=240) | +0.387% [-3.879%, +4.891%] (n=281) | **+1.933% [-3.062%, +7.627%] (n=521)** |
| 120 | reaction D10 / D1 among SUE D4-D7 | +0.589% [-3.109%, +4.376%] (n=234) | -0.310% [-4.181%, +3.701%] (n=230) | **+0.279% [-5.106%, +5.472%] (n=464)** |
| 250 | SUE D10 / D1 among reaction D4-D7 | +2.587% [-5.180%, +10.048%] (n=240) | -1.943% [-7.887%, +3.678%] (n=281) | **+0.644% [-7.953%, +9.481%] (n=521)** |
| 250 | reaction D10 / D1 among SUE D4-D7 | +2.311% [-5.837%, +10.005%] (n=234) | +7.681% [+3.399%, +13.181%] (n=230) | **+9.992% [+0.050%, +20.518%] (n=464)** |

Neutral-band note: the events above are drawn only from rows that are extreme (D1/D10) on one signal; the other signal's neutral band is therefore thin. Read the n values.

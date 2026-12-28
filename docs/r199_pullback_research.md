# R-199: pullback setups of the best-known traders, researched and replayed on NSE (28 Dec 2026)

> **Correction (28 Dec 2026 ~17:45 IST, R-199b, `research_21dec/r199b_rsi2_standalone.py`):** the RSI(2) < 5 figures in Section 2C came from a subset of the RSI(2) < 10 trade sequence, not from the rule run on its own.
>
> Run on its own (one open trade per stock, the same universe and 0.5 % cost), 5,907 trades:
> - **Bought at the signal day's close:** +0.11 % a trade [−0.01, +0.23], 61 % win, 2024–26 +0.08 % [−0.06, +0.22].
> - **Bought at the next open** (what a user of the evening scan can do): +0.02 % [−0.10, +0.14], 2024–26 −0.00 %.
> - **By year (close entry):** 2020 −0.89, 2021 +0.50, 2022 −0.05, 2023 +0.33, 2024 +0.35, 2025 −0.29, 2026 −0.01.
>
> So RSI(2) < 5 is **not** proven on NSE either. Conclusion 4 and the recommendation to forward-test it are withdrawn: no pullback rule tested here has a proven edge.

**Owner, 28 Dec 15:00 IST:** "before we proceed with any changes, do a complete research on the pullback structure based on the available theories and practices being adopted by the top pro traders in the world and share what is the best set up to be considered which is proven one as well."

## 1. The published pullback methods

| Method (source) | Trend filter | The pullback | Entry | Stop / exit | Published evidence |
|---|---|---|---|---|---|
| **Holy Grail** (Raschke & Connors, *Street Smarts*, 1995) | ADX(14) > 30 and rising | First touch of the 20-period EMA | Buy-stop above the touch bar | Under the pullback low; target a retest of the high | No reliable published win rate |
| **RSI(2)** (Connors & Alvarez, *Short Term Trading Strategies That Work*, 2008) | Close above the 200-day | Close below the 5-day, RSI(2) < 10 (or < 5) | Buy the close | No stop; exit on a close above the 5-day | Positive in his 1995–2007 tests (no costs); mixed in later index replications |
| **Triple Screen value zone** (Elder) | Weekly trend up | Daily price back into the 13–26 EMA "value zone", 2-day Force Index < 0 | Buy-stop above the prior high | Under the recent low | None systematic |
| **Pullback to the 10-week / 50-day after a breakout** (O'Neil, Minervini) | Trend template (price > 50 > 150 > 200, 200 rising) | First or second pullback to the 50-day after a base breakout, volume drying up | Rebound off the line | 7–8 % maximum loss | Case studies only |
| **"Surfing" the 10/20-day** (Kullamägi, Minervini) | A prior strong move, 10 > 20 > 50 | Orderly pullback or tightening onto the 10/20-day | Above the high, with the stop at the low of the day | First close below the 10 or 20-day | Case studies only |
| **High 2 / two-legged pullback** (Al Brooks) | Strong bull trend | Two legs down, often to the 20 EMA | One tick above the signal bar | Under the second leg | Brooks calls it his most reliable with-trend entry; no published win rate |

**What independent research says about the building blocks:**
- **Candlestick reversal patterns:** no reliable predictive power on Dow stocks (Marshall, Young & Rose: 28 signals, 1992–2002). One earlier S&P study found a short-term effect.
- **Fibonacci levels:** they hold no more often than random levels in the same swing (Tsinaslanidis et al. 2022; 160 stocks, 1968–2019).
- **Short horizons:** stocks reverse at 1-week and 1-month horizons (Jegadeesh 1990; Lehmann 1990). This "buy short-term weakness" effect is what RSI(2) trades.
- **Indian indices:** an Indian study of 74 simple rules on the Nifty 50 / Bank Nifty (2012–2026) found the best in-sample rules unreliable out of sample.

## 2. Replay on NSE (`research_21dec/r199_pullback_schools.py`)

**Set-up:**
- **Data and universe:** csv_clean, Dec 2018 – 16 Dec 2026, survivor-only. Liquid stocks only (≥ ₹50 crore a day), one open trade per setup per stock.
- **Cost:** 0.5 % round trip.
- **Rules:** each method coded from its published rules.
- **Exit:** every buy-stop setup uses the same exit, the engine's trailing ladder, so only the entry differs.
- **Baseline:** "buy any uptrend day" (every 10th session with close > rising 50-day > rising 200-day, stop 2 ATR, the same ladder). A pullback rule has to beat this to add anything.

**A. Each method with its own stop** (net R per trade):

| Setup | n | Net R | 2024–26 |
|---|---|---|---|
| Baseline (any uptrend day) | 5,142 | +0.153 | −0.018 |
| Holy Grail | 563 | +0.107 | −0.143 |
| Elder value zone | 6,338 | +0.038 | −0.158 |
| O'Neil 50-day | 507 | +0.028 | −0.230 |
| Kullamägi / Minervini surf | 2,271 | −0.012 | −0.151 |
| Brooks High 2 | 764 | −0.049 | −0.251 |

**B. The same entries with the baseline's 2-ATR stop:**

| Setup | Net R | 2024–26 |
|---|---|---|
| Holy Grail | +0.174 | −0.076 |
| Kullamägi / Minervini surf | +0.165 | −0.040 |
| Elder value zone | +0.153 | −0.100 |
| **Baseline (any uptrend day)** | **+0.153** | **−0.018** |
| Brooks High 2 | +0.149 | −0.128 |
| O'Neil 50-day | +0.075 | −0.178 |

- With equal stops, every entry lands on the baseline.
- The textbook stops (3.6–5.3 % median) lose because normal noise hits them. The same 3,191 entries near the 20 EMA made +0.004R with their own stops and +0.145R with 2 ATR.

**C. Connors RSI(2):**

| Rule | n | Net per trade | Win % | Outside 2023 | 2024–26 | Held |
|---|---|---|---|---|---|---|
| RSI(2) < 10 | 10,824 | −0.03 % | 60 | −0.10 % | −0.11 % | 4 days |
| RSI(2) < 5, subset of the < 10 sequence (superseded) | 2,542 | +0.23 % [+0.03, +0.42] | 62 | +0.22 % | +0.21 % (1,369) | 4 days |
| **RSI(2) < 5 run on its own, buy at the close (R-199b)** | 5,907 | **+0.11 %** [−0.01, +0.23] | 61 | +0.08 % | **+0.08 %** (3,278) | 4 days |
| **RSI(2) < 5 run on its own, buy at the next open (R-199b)** | 5,907 | **+0.02 %** [−0.10, +0.14] | 58 | −0.00 % | **−0.00 %** | 4 days |

- **RSI(2) < 5 by year (superseded subset):** 2020 −0.54 %, 2021 +0.66 %, 2022 +0.10 %, 2023 +0.32 %, 2024 +0.37 %, 2025 −0.02 %, 2026 +0.17 %. Run on its own, close entry (R-199b): 2020 −0.89, 2021 +0.50, 2022 −0.05, 2023 +0.33, 2024 +0.35, 2025 −0.29, 2026 −0.01.
- **Cost-sensitive:** the subset's gross was +0.73 % a trade, of which 0.5 % is cost.

**D. Cross-checks:**
- **The R-198 "20-EMA textbook" filter does not carry over** (pullback ≥ 2 ATR, RSI(14) reset 40–55). On the five independent signal sets: met +0.166R vs not met +0.139R, and 2024–26 −0.085 vs −0.099. On baseline days, 2024–26 is worse when the filter is met (−0.086 vs +0.024). The R-198 result was most likely chance; that proposal is withdrawn.
- **Our live zone pullback with a stop of at least 2 ATR:** +0.207R vs +0.192R live (2024–26 −0.168 vs −0.139). Its structural stops are already wide (median 6.6 %), so no change is needed.

## 3. Conclusion

1. **No published pullback pattern is proven to add an edge over being in an uptrend with a sensible stop.** That holds on liquid NSE stocks 2019–2026, and it matches the independent evidence on candlesticks and Fibonacci levels. The returns come from the trend and the trailing exit; that trend return was flat to slightly negative in 2024–26 (Section 17 of the Surge handover: regime).
2. **Stop width matters more than the pattern.** Textbook stops under the signal bar lose on daily NSE data; about 2 ATR (or a structural stop of similar width, as ours already is) does not.
3. **Our live zone pullback is already as good as any published version.** Replacing it with Holy Grail, Elder, O'Neil, Kullamägi or Brooks rules would not improve it.
4. ~~The one rule with a consistent record here, including 2024–26, is Connors' RSI(2) < 5~~ (withdrawn by R-199b: run on its own it is not proven) above the 200-day, exiting on a close above the 5-day. It is published since 2008, so its rules were not fitted to our data, though the < 5 threshold was chosen after < 10 failed. It is a different trade (3–5 day mean reversion, no stop), the edge is small and depends on costs, and 2020 lost.
5. **Recommendation (revised by R-199b):** no change to the live pullback; no new pullback setup. Neither RSI(2) < 5 nor the R-198 variant has a proven edge.

**Limits:**
- Survivor-only data, which flatters 2019–21.
- One exit design for the comparison.
- Fills at the buy-stop.
- No point-in-time market-breadth gate.

## Sources

- Holy Grail rules and the lack of a published win rate: therighttrader.com/learn/trading-strategies/holy-grail-setup; ebc.com/forex/holy-grail-trading-setup
- RSI(2): chartschool.stockcharts.com (RSI(2)); backtest.substack.com/p/the-2-period-rsi-a-simple-system; cxoadvisory.com/technical-trading/a-few-notes-on-short-term-trading-strategies-that-work; backtrex.com/en/backtests/connors-rsi-2-sp-500
- Elder value zone: tradingview.com/script/iZtGlYkC-Pullback-Trading-Fhenry0331
- O'Neil / Morales & Kacher: oreilly.com, *Trade Like an O'Neil Disciple* (10-day and 50-day rules); Minervini trend template: daytrading.com/mark-minervini
- Kullamägi: completetradersedge.com research sheet; retailtradersrepository.substack.com stream notes
- Brooks High 2: nexusfi.com/a/strategies/two-legged-pullback-trading; luxalgo.com bar counting
- Candlesticks: cxoadvisory.com/technical-trading/candlesticks-fiddlesticks; Caginalp & Laurent 1998
- Fibonacci: thortradecopier.com/blog/does-fibonacci-retracement-work (Tsinaslanidis et al. 2022); en.wikipedia.org/wiki/Fibonacci_retracement
- Short-term reversal: foxholm.com (Jegadeesh & Titman); Medhat & Schmeling, *Short-term Momentum* (openaccess.city.ac.uk)
- Indian rules out of sample: irejournals.com/paperhtml/1725814

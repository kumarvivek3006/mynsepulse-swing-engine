# R-196: the setups on 1-hour and 4-hour bars, for trades from intraday to 5 days (26 Dec 2026)

**Owner, 26 Dec 12:34 IST:** "check if these structures work well on shorter timeframes(1 hour, 4 hours) for ultra short term trades like for intraday to 5 days."

## Run

- **Job:** `r196_timeframes.py`, a one-off engine job (`R196_TF_STUDY=on`). It ran 26 Dec 13:11–14:24 IST, then was set back to off. Log only, nothing stored, no Supabase use.
- **Data:**
  - Upstox V3 hourly candles, 1 Jan 2022 – 24 Dec 2026 (Upstox hourly history starts 2022).
  - 277 liquid symbols (20-day median turnover ≥ ₹50 crore on 16 Dec): 265 fetched (5,280 of 5,300 requests OK; one symbol's 20 requests failed; 12 had no instrument key).
  - 4-hour bars are built per session (09:15–13:15, 13:15–15:30).
  - Volume is divided by the mean of the same hour over the prior 20 sessions, so the opening hour is not read as a volume surge.
- **Rules:** the live unified detectors, levels, gates, cooldown and exit ladder run unchanged on the bars, plus a hard exit after 5 trading days (35 bars at 1 hour, 10 at 4 hours).
- **Result:** 9,154 trades.
- **Analysis:** `research_21dec/r196_analyse.py`.

**Costs:**
- A trade that closes in the session it filled pays the intraday round trip (0.1 %).
- One held overnight pays delivery: 0.3 % (STT 0.1 % each side plus charges and slippage).
- Only **7 %** of 1-hour trades and **1 %** of 4-hour trades closed the same session. These structures need days to work, so they are mostly not intraday trades.

## Results (net R per trade at realistic cost; 95 % interval; outside 2023; 2024–26 and its total)

| Setup | 1 hour | 4 hours |
|---|---|---|
| Base breakout | −0.001 (n 1,934) [−0.06, +0.05]; ex-2023 −0.04; 2024–26 −0.03 (−32R) | −0.023 (781); −0.04; −0.02 (−10R) |
| Zone pullback | −0.028 (1,632); −0.06; −0.09 (−89R) | −0.009 (929); −0.03; −0.04 (−24R) |
| BOS retest | −0.033 (1,084); −0.09; −0.09 (−54R) | −0.048 (587); −0.06; −0.02 (−6R) |
| Liquidity sweep | −0.003 (808); +0.01; −0.04 (−15R) | −0.028 (538); −0.06; −0.08 (−29R) |
| Order block | −0.151 (238) [−0.29, −0.01]; −0.23; −0.16 | +0.070 (130) [−0.07, +0.22]; +0.03; −0.05 |
| Breakout pullback | −0.242 (151) [−0.47, −0.00] | −0.129 (120) |
| Wyckoff | −0.020 (163); −0.08; −0.09 | +0.198 (20; too few to read) |
| Breakout + FVG | 17 trades | 22 trades |

**Other findings:**
- **Before any cost**, the edge is only +0.02 to +0.13R per trade.
- **Stops are tight on short bars.** The median risk is 2–5 % of price at 1 hour, against wider daily stops, so a fixed cost is a much bigger share of R: 0.04–0.05R at 0.1 %, and about 0.2R at 0.5 %.
- **Exits:**
  - at 1 hour: 38 % stopped, 33 % time stop, 14 % at the 5-day cap, 11 % trailed;
  - at 4 hours: 59 % time stop.
  - The moves rarely develop within 5 days.

## Comparison with daily (R-190c replay, net at 0.5 %, 2019–2026)

| Setup | Daily (net R per trade) |
|---|---|
| Base breakout | +0.198 |
| BOS retest | +0.283 |
| Zone pullback | +0.192 |
| Order block | +0.476 |
| Liquidity sweep | +0.135 |

- **Daily beats both shorter timeframes for every setup with a real sample.**
- **Caveat:** the daily 2024–26 cut is also weak for the base breakout (−0.098) and the zone pullback (−0.139). The shorter timeframes do not rescue that period: every setup with a meaningful sample is negative in 2024–26 on 1-hour and 4-hour bars.

## Conclusion

- The structures do not work as ultra-short-term trades on 1-hour or 4-hour bars on liquid NSE stocks in 2022–2026: no setup has a positive net edge that holds outside 2023 and in 2024–26.
- Recommendation: **no 1-hour / 4-hour desk, no live change.**
- The only marginal candidates, order block at 4 hours (+0.07R, 130 trades) and liquidity sweep at 1 hour (+0.01R outside 2023), are within noise and negative in 2024–26.

**Limits:**
- Survivor-only universe (today's liquid list).
- Hourly history starts 2022 (five years, one strong year).
- Fills assume the bar's prices.
- No live intraday stop management beyond the ladder.

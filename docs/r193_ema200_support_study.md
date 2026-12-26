# R-193: downtrend → support at the 200 EMA → accumulation → upward reversal (26 Dec 2026, research only)

**Owner, 26 Dec 09:56 IST:** "Leave Wyckoff on and run another query how it works when a stock in downtrend takes a support at either daily/weekly/monthly 200 ema and then accumulation starts for trend reversal towards upward direction forming a reversal pattern."

- **Script:** `research_21dec/r193_ema200_support_accumulation.py`, run on the local price copy (csv_clean, Dec 2018 – Dec 2026, survivor-only, liquid stocks ≥ ₹50 crore a day). No database use.
- **Data limits:**
  - The daily 200 EMA is testable throughout.
  - The weekly 200 EMA needs 200 weeks of history, so it is testable from Oct 2022 only.
  - The **monthly 200 EMA needs about 17 years of monthly data**, so it cannot be tested on this data. It is not approximated.

## Event definition (point in time)

1. **Downtrend:** the close is ≤ 80 % of the 52-week high and the 50-day average is falling.
2. **Support:** price was above the 200 EMA within the prior 60 sessions. The touch bar's low reaches EMA + 0.25 ATR, while its close holds EMA − 1 ATR. One touch per stock and level per 60 sessions.
3. **Accumulation:** a range of 15–80 sessions after the touch that holds the support (no low under EMA − 1.5 ATR) and is at most 25 % deep.
4. **Reversal:** the first close above the range high, on ≥ 1.5× volume, closing in the top 30 % of the bar (the sign of strength). Each event is also tagged for a higher low and for volume dry-up in the range.
5. **Trade:** the live harness: levels v2, horizon 250, min R:R 1.5, chase rule, ladder exit, 0.5 % cost. Three entries were tested:
   - **A:** breakout buy-stop, stop = range low − 0.5 ATR.
   - **B:** breakout buy-stop, stop = breakout bar low − 0.5 ATR.
   - **C:** the owner's: the first pullback after the breakout to the range top (the last swing high) or the rising 20 EMA, via the shared retest step; stop = the pullback low − 0.5 ATR.

## Results

| | Daily 200 EMA | Weekly 200 EMA (Oct 2022 on) |
|---|---|---|
| Downtrend touches of the 200 EMA | 1,064 | 320 |
| Support broke within 80 sessions | 666 (63 %) | 168 (53 %) |
| Range too deep / no breakout in 80 sessions | 108 | 52 |
| Accumulation + breakout (the pattern) | 290 (27 %) | 100 (31 %) |
| Pattern vs all liquid stocks over the same days, 20 sessions | +0.13 % [−0.97, +1.32] | −0.26 % [−1.76, +1.16] |
| … 60 sessions | −0.43 % [−2.44, +1.68] | −1.48 % [−4.07, +1.14] |
| … 120 sessions | −1.71 % [−4.89, +1.88] | −2.86 % [−6.64, +0.83] |
| A: tradable under the live rules | 0 of 290 (204 stop too far, 86 R:R) | 0 of 100 (70 stop too far, 30 R:R) |
| B: breakout bar stop | 12 trades, −0.59R [−0.97, −0.20] | 0 (all R:R) |
| C: pullback to the range top / 20 EMA | 5 trades, −0.35R | 1 trade, −1.10R |

Notes on the rows above:
- Pattern returns are measured from the breakout close, with no trade gates.

**Tags:**
- A higher low (86–90 % of breakouts) or volume dry-up does not change the result.
- By year, daily excess at 60 sessions swings from −7.5 % (2023) to +4.2 % (2024), with no stable sign.

## Reading

- **Support often fails:** in a downtrend, the 200 EMA fails more often than it holds (63 % daily, 53 % weekly).
- **No edge when it holds:** when it holds, accumulates and breaks out, the stock does no better than the market over the next 1–6 months. If anything it does slightly worse, though not significantly.
- **Survivor bias:** the data holds only today's survivors, which flatters reversals, so the true result is likely worse.
- **Hard to trade under the live rules:**
  - The range-low stop is too far away.
  - The decline left overhead supply, so most breakouts have too little room to the first resistance.
  - The owner's pullback entry and the tight stop produce a handful of trades, and they lose.
- **Verdict:** no evidence for a 200-EMA support-and-accumulation reversal setup on liquid NSE stocks, 2019–2026. Not recommended as a new setup.
- **Wyckoff:** stays live with its current rules, as the owner decided. Its replay record (R-190c, live cooldown) is 17 trades, +0.705R, wide interval.

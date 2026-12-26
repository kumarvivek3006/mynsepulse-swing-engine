# R-192: base breakout volume-pace fill, built and validated on 15-minute data (26 Dec 2026)

**Owner, 26 Dec 09:56 IST, item 2:** "Yes", to building a live volume check for the base breakout (at the moment of the buy-stop, today's volume so far against the 50-day average adjusted for time of day) and replaying it on 15-minute data before it goes live.

## Built (OFF: it runs only with `SURGE_SETUP_FIX` containing `SW_BASE_BREAKOUT`, which is not set)

- **`watchlist_flow.bb_pace_fill`, called at every 15-minute poll for an armed base breakout.** It fills when all of these hold:
  - the LTP is at or above the buy-stop, and within buy-stop × 1.03;
  - at least `surge_l12.MIN_FRAC` of a normal day's volume is due by now (about 09:45);
  - today's volume / (the 50-day average × `surge_l12.day_fraction(now)`) ≥ 1.4.
- **When those don't all hold:** the row waits (`ltf_pending`, with the reason in the poll log) and is checked again at the next poll.
- **Fill price:** the LTP.
- **End-of-day fallback:** the R-190 rule, a close at or above the buy-stop on ≥ 1.4× volume, filled at the close.
- **Volume inputs:** the 50-day average is stored on the armed row (`vol_avg50`) when the setup arms. The time-of-day curve is the Swing Desk's own (`surge_l12`, the hand-set U-curve already used for the Swing triggers).

## Validation (`r192_pace_replay.py`: a one-off engine job, log only, no database writes; `research_21dec/r192_analyse.py`)

**Inputs:**
- The 622 base-breakout signals (arm within 3 %) that passed the levels and chase rule in the R-190c live-cooldown replay.
- Upstox 15-minute candles for every valid day: 653 symbol-month requests, 651 OK.
- Upstox prices are rescaled to the adjusted series by the day high and day volume.

**Coverage:** Upstox 15-minute history starts in 2022, so 117 signals from 2019–2021 have no intraday data. The comparison uses the 505 signals with full coverage.

**Method:** each fill is traded on the daily series with the R-190c harness (levels v2, near horizon, ladder exit, 0.5 % cost).

| Fill rule (same signals, full 15-minute coverage) | Trades | Net R per trade [95 % CI] | Ex-2023 | 2024–26 (n) | Total | Total ex-2023 | Total 2024–26 |
|---|---|---|---|---|---|---|---|
| Buy-stop (current live rule) | 292 | +0.219 [+0.04, +0.40] | −0.118 | −0.085 (188) | +64.0 | −24.5 | −16.1 |
| **Volume pace, 15-minute (built)** | 196 | **+0.255 [+0.03, +0.48]** | **−0.076** | **−0.035 (121)** | +50.0 | **−10.5** | **−4.3** |
| Daily stand-in (R-190c, optimistic: knew the day's final volume) | 166 | +0.308 | +0.095 | +0.128 (110) | +51.1 | | |

- **What the check filters out:** 96 breakouts filled under the buy-stop rule but never confirmed on volume. They averaged **−0.117R**, so the check is removing losing, thin-volume breakouts.
- **When the pace fills land:** median at the 09:45 bar, 0.61 % above the buy-stop. By valid day: day 1 76, day 2 36, day 3 36, day 4 28, day 5 20.
- **The optimistic daily stand-in overstated the gain.** Knowing the day's final volume at the moment of the cross was worth most of its edge. The realistic gain is about +0.04R per trade.

## Reading

- Better per trade in every cut, and less negative in total outside 2023 (−10.5 vs −24.5R) and in 2024–26 (−4.3 vs −16.1R).
- The whole-period total is lower (+50 vs +64R): it takes 96 fewer trades, and 2023 rewarded every breakout.
- The setup is still slightly negative in 2024–26 either way. The check limits losses; it does not create an edge.
- Same shape as the BOS retest decision (R-191): no worse per trade, better outside 2023 and recently. **Recommend ON**, as `SURGE_SETUP_FIX=BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT`.
- That switch also turns on arming within 3 % of the pivot, which changes no trade (R-190) and only stops rows being filed as Skipped.
- `R192_PACE_REPLAY` is set back to off.

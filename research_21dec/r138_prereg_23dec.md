# R-138 state machine test: rules fixed BEFORE the first run (23 Dec 2026)

Order: owner's files of 23 Dec 02:46 IST (state machine, plus clarification). The owner numbered these R-148 to R-151; the next free numbers are R-138 to R-141. One run of these rules is the test; anything after it is labelled exploratory. Research only: nothing here reaches the live report.

## 1. State classifier (one state per stock per day)

Built on the engine's Weinstein stage (`surge_layers_a.stage_of`: 150-day average, slope over 20 sessions, +-0.5 % band, 100-session trend 3 %). Needs 250 bars.

| State | Rule at the close of a bar |
|---|---|
| S5 Stage 4 downtrend | stage 4 |
| S4 Stage 3 distribution | stage 3 |
| S6 base forming | stage 1, close above the 200-day average and the 150-day average at or above its level 20 sessions ago |
| S1 Stage 1 base | stage 1 otherwise |
| S2 early Stage 2 | stage 2 for at most 100 sessions AND close at most 50 % above the lowest low of the 60 sessions before that Stage 2 run began |
| S3 late Stage 2 | stage 2 otherwise |

A Stage 2 run survives an interruption of up to 5 sessions (it does not restart). A trigger is judged against the state at the close of the bar BEFORE its first event bar (the bar before the signal bar; for the episodic pivot the bar before the gap; for the spring the bar before the undercut), so a trigger never classifies itself.

## 2. Allowed triggers

S1: Wyckoff spring, 200-day reclaim. S2: base breakout, pocket pivot, pullback reclaim, episodic pivot, flag, cup with handle. S3: pullback reclaim only. S4, S5, S6: none. Nine cells.

Each trigger has a CORE (the bare event; it defines "the same setup") and CRITICAL confirmations (all must pass to fire). A core event that fails one or more criticals is "same setup, not picked". SOFT confirmations only size.

Shared: **W** weekly (last completed week above a rising 20-week average and 13-week return above NIFTY 500's; R-134 Gate 5). **G** regime not risk-off (India VIX 252-day percentile < 70, NIFTY 500 above a rising 200-day average, more than 50 % of stocks above their 200-day; R-134 Gate 1). ATR = 14-day. Volume ratios use the prior 20-session average unless stated.

| Cell | Core | Critical confirmations |
|---|---|---|
| S2 breakout | first close above the pivot = highest high of the prior 120 sessions, the pivot bar at least 15 sessions old | base depth (1 - lowest low since the pivot / pivot) <= 20 %; dry-up: mean volume of the 10 sessions before the bar <= 0.8x the mean of the 50 before them; close in the top quarter of the bar's range; volume >= 1.5x; close <= 3 % above the pivot; no resistance in (pivot, pivot + 3 %]: no confirmed 5-bar swing high of 252 sessions, no volume point of control, no round number (multiples of half the price's power of ten: 5 / 50 / 500); sector 63-day return rank in the top 5 of 11 OR the sector composite above a rising 200-day average; W; G |
| S2 pocket pivot | up day on volume above the biggest down-day volume of the prior 10 sessions | close within 3 % of the 52-week high, or within 3 % of the 40-session high with that range <= 20 % of its mean; close in the top quarter of the range; close above the 10-day EMA or the 50-day EMA; W; G |
| S2 / S3 pullback | first close back above the 20-day EMA after a close at or below it | uptrend: close > 50-day > 200-day, both rising over 20 sessions, 50-day > 200-day on each of the last 20 sessions; prior advance: swing high (highest high of sessions -20..-3) at least 8 % or 3 ATR above the swing low (lowest low of the 60 sessions before it); depth: retracement 38-62 % of that swing or 1.5-3 ATR from the swing high; reclaim volume >= 1.2x; pullback low above the last confirmed 5-bar swing low before the swing high; W; G. (The file's "touched the 20-day EMA" and "reclaim close above it" are the core.) |
| S2 episodic pivot | gap over 4 % on volume >= 5x (gap day); signal = the next session | gap day closes in the top half of its range; the next session's low stays above the pre-gap close (gap not filled); W; G (judged on the gap day) |
| S2 flag | first close above the flag high; flag top 5-15 sessions back and the highest high of the 20 sessions before it; pole (flag top minus lowest low of the 20 sessions before it) at least 1 ATR | pole >= 2 ATR; flag depth 25-50 % of the pole; flag mean volume <= 0.8x the pole's mean volume; breakout volume >= 1.5x; W; G |
| S2 cup with handle | first close above the handle high; handle 5-15 sessions starting at its own high; left rim = highest high 30-260 sessions before the handle; right rim within 10 % (-10 % to +5 %) of the left rim; cup depth 15-60 % | cup depth 38-50 %; handle depth < half the cup depth; handle mean volume <= 0.8x the 50-day average at the handle start; breakout volume >= 2x; W; G |
| S1 spring | undercut of the 40-session low (support), a close back above support within 5 sessions, then a close above the reclaim day's high within 10 sessions with no low below the spring low (the higher low / last point of support) = the signal | prior base: 40-session range <= 30 % of its mean close; undercut <= 1.5 ATR below support; undercut-day volume >= 2x (capitulation) or <= 0.8x (dry-up); reclaim within 3 sessions; 200-day average down no more than 2 % over 20 sessions |
| S1 200-day reclaim | close crosses above the 200-day average | prior base: 40-session range <= 30 % of its mean close; volume >= 1.5x |

## 3. Trades

- **Entry:** next open after the signal bar. No hindsight fill.
- **Stops:** structural with ATR buffer: breakout base low - 1.5 ATR; pullback low - 0.75 ATR; pocket-pivot day low - 0.5 ATR; gap-day low - 0.5 ATR; flag low / handle low - 0.5 ATR; spring low - 1.0 ATR; 200-day reclaim base low (40 sessions) - 1.0 ATR.
- **Invalidation (PRIMARY, as ordered), until T1, exit at the next open:** breakout close below the pivot from the second session on; pullback close below the pullback low (S3: below the higher of the 50-day EMA and the pullback low); pocket pivot close below the day low; episodic pivot close below the gap-day low; flag / cup close below the flag / handle low; spring and 200-day reclaim close below the base low - 1.0 ATR.
- **Alternate, reported beside it:** structural stop only (no invalidation exit), the R-133 rule.
- **Targets:** T1 = the higher of the measured move and 2R (S3 pullback: the higher of the prior swing high and 2R). Measured moves: breakout pivot + base height; flag high + pole; handle high + cup depth; pocket pivot 40-session high + its range; S2 pullback low + the prior swing; episodic pivot none (2R); spring and reclaim 40-session high + (high - base low). Half at T1, stop to entry. T2 = 3R when T1 is under 3R; the runner trails on closes under the 20-day EMA from T2 (from T1 when there is no T2). The 1.272 extension is not used: no single swing is defined for every trigger.
- **Time stops** (if under +1R and before T1) and maximum holds, sessions: breakout 40 / 120; pullback 30 / 60; pocket pivot 30 / 60; episodic pivot 20 / 20; flag 30 / 60; cup 40 / 120; spring 60 / 250; 200-day reclaim 60 / 250.
- **Costs:** 0.30 % round trip + 0.10 % slippage a side. One open trade per symbol inside a cell (picked and not-picked streams kept apart).
- **Size (reported, never gating):** S1 0.5, S2 1.0, S3 0.5, times (0.5 + 0.5 x share of soft confirmations passing). Soft: RS percentile >= 80; volume >= 2x; close in the top eighth of the range; RS line within 5 % of its 252-session high; plus breakout: base over 25 sessions, rising swing lows inside the base; pullback: retracement 45-55 %, pullback mean volume < 0.6x the 50-day, close above the prior day's high.

## 4. Controls

1. matched random: same sector, ATR % tercile, turnover tercile, same entry day;
2. same trend: close > 50-day > 200-day, same day;
3. same sector, same day;
4. **same setup not picked:** the cell's core events that failed at least one critical, traded with their own levels;
5. state only (reported, not in the bar): stocks in the cell's state that day without the trigger.

Controls 1, 2, 3 and 5 take the trade's stop distance in ATR, T1 multiple, holds and invalidation (as a ratio to the entry; EMA rules on their own EMAs). Up to 5 draws each.

## 5. Bar (per cell)

n >= 100; the 95 % month-block interval of the spread excludes zero against controls 1, 2, 3 AND 4; all four spreads positive in both halves (split 1 Aug 2023); a positive mean spread over controls 1-3 in at least 5 of the 7 years 2020-2026 (a year without trades is not positive); Benjamini-Hochberg q <= 0.10 across the nine cells, using for each cell the largest of its four one-sided bootstrap p-values. Then 3 clean forward shadow sessions.

**No part of 2019-2026 is out of sample:** this project has studied these years for weeks. The only true out-of-sample test is the forward shadow. Data: the 512 current symbols with adjusted OHLC (survivor-free prices lack highs and lows); a close-only survivor-free cross-check is run only for a cell that passes.

## 6. Diagnostics (reported, not used to choose)

State table: liquid stock-days per state and the next-60-session return by state. Per critical: among core events whose OTHER criticals all pass, those failing this one against those passing all (the picked), raw R with a month-block interval; and the plain pass-vs-fail split.

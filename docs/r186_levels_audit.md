# R-186: levels audit of every Surge structure (25 Dec 2026)

The owner approved this at 02:29 IST ("I approve for all three"). It covers:
- the stop, entry, target and trigger rule of every live structure;
- how those rules fare in the replays (live rules, at least ₹50 crore traded a day, 2019–2026, survivor-only data);
- the defects found.

Nothing in this audit changes anything live. Each fix below waits for its own replay and the owner's decision.

## 1. Rules as they run

| Structure | Entry (buy-stop + 0.25 %) | Stop | T1 / T2 | Fill |
|---|---|---|---|---|
| Swing base breakout | Pivot (intact base, close within 5 % below it); today's high on a fresh breakout within 3 % of the pivot; late = wait for a retest | Base's last contraction low − 1.25 ATR | First supply (confirmed swing high, 52-week high), else the measured move as a reference; T2 next level ≥ 0.5R above, else 1.272 extension | Buy-stop |
| Support-zone pullback (v2) | Reversal bar (or the confirming bar after a rejection candle) | Lower of the reversal low and the support − 0.5 ATR | As above; prior 5-5 pivot high | Buy-stop |
| BOS retest | Retest bar | Retest bar low − 0.5 ATR | As above | 15-minute close ≥ buy-stop |
| Order block | Reaction bar | Block low − 0.5 ATR | As above | 15-minute close |
| Liquidity sweep | Reclaim bar | Sweep low − 0.5 ATR (min R:R 1.0) | As above | 15-minute close |
| Breakout pullback | Retest bar | Pivot − 0.5 ATR | Measured move (pivot + base height) | Buy-stop |
| Breakout + FVG pullback (R-184) | Continuation bar | min(gap bottom, pivot) − 0.5 ATR | Measured move | 15-minute close |
| Wyckoff accumulation | Last point of support bar | Spring low − 1.0 ATR | As above | Buy-stop |
| FVG fill (retired 25 Dec) | Continuation bar | Gap bottom − 0.5 ATR (min R:R 1.0) | As above | 15-minute close |

**Shared rules:**
- the risk limit by horizon (10 / 12 / 15 %);
- the chase rule (entry no more than 3 % above the last close);
- a gap open more than 3 % above the buy-stop is not an entry;
- a fill bar closing under the stop exits at that close;
- the ladder exit and 0.5 % cost.

**Trigger:** every 15 minutes, 09:15–15:30 IST. A row fires when the last price or the day's high reaches the buy-stop, with the 15-minute close confirmation where the table says so. Missed polls are caught at end of day (daily close for the smart-money setups, the high for the others).

## 2. How the levels fare (share of armed setups rejected, by reason)

| Structure | Armed | Chase | Stop too far | R:R below min | Not triggered / gap | Traded | Median risk of trades |
|---|---|---|---|---|---|---|---|
| BOS retest | 8,229 | 6 % | 6 % | 69 % | 11 % | 7.4 % | 4.2 % |
| Breakout pullback | 597 | 9 % | 1 % | 72 % | 7 % | 11.9 % | 3.8 % |
| FVG fill (retired) | 7,002 | 7 % | 9 % | 73 % | 7 % | 4.1 % | 4.5 % |
| Liquidity sweep | 6,274 | 2 % | 11 % | 75 % | 7 % | 6.1 % | 4.7 % |
| Order block | 4,900 | 5 % | 10 % | 80 % | 3 % | 1.7 % | 7.8 % |
| Wyckoff accumulation | 1,029 | 0 % | **60 %** | 39 % | 0 % | 0.5 % | 12.3 % |
| Support-zone pullback | 6,736 | 0 % | 25 % | 63 % | 3 % | 9.1 % | 6.8 % |
| Swing base breakout | 13,328 | **66 %** | 20 % | 11 % | 1 % | 1.4 % | 8.1 % |
| Breakout + FVG pullback | 133 | 2 % | 7 % | 77 % | 8 % | 6.8 % | – |

## 3. Findings

### F1. Base breakout: the "within 5 %" arming contradicts the chase rule (defect)

- An intact base arms when the close is within 5 % below the pivot, with the buy-stop at the pivot + 0.25 %.
- The chase rule then rejects any entry more than 3 % above the close.
- So every base whose close sits 3–5 % under its pivot is armed and then rejected at once. It shows as Skipped ("chase entry over 3 % above close") instead of Forming.
- This is 66 % of all armed base breakouts in the replay. These are not trades lost (they could never fill under the chase rule), but the desk misfiles them.
- **Fix:** arm only within 3 % (`NEAR_PIVOT` 0.97). Rows 3–5 % below stay Forming with probable levels. A pending buy-stop is not a chase, so the alternative is to exempt a pivot buy-stop from the chase rule; that one changes trades and needs a replay.

### F2. Breakout pullback reads breakouts newest first (defect, R-184 finding)

- After a real breakout, the base rule can also accept a window that contains the breakout bar itself.
- Reading newest first can then stop on that false "breakout" and miss the real one. The R-184 test case showed exactly this; BO_FVG reads oldest first.
- **Fix:** read oldest first in `bo_pullback.evaluate`. It changes which signals arm, so it needs a replay.

### F3. Late base-breakout retest (R-183 / R-185)

- The structure-based version with no time window replayed **worse** than the current rule (section 4). It stays off.

### F4. Wyckoff accumulation: stop under the spring is usually too far

- 60 % of armed setups were rejected "stop too far" (median armed risk 17 %), and 5 trades in seven years.
- **Candidate fix:** stop under the last point of support − 1 ATR, the same logic as the retest stop. It needs a replay.

### F5. Targets: R:R to the first supply rejects 63–80 % of continuation setups

- T1 is the nearest confirmed swing high or the 52-week high, of any age.
- This is the rule working as designed: there is too little room to the nearest real seller. It is not a defect.
- Loosening it would trade into resistance. No change proposed.

### F6. Confirmation lag of pivots (limitation)

- A swing high or low counts only after its 3 or 5 confirming bars.
- The newest lows (stops) and highs (supply) are missed for those days; example, POONAWALLA's 22 Dec low. A fresh unconfirmed high below the 52-week high is not counted as supply.
- No change proposed without a replay. The 52-week high already covers fresh highs at the top.

### F7. Order block: wide stops

- Median risk is 7.8 %, the widest of the continuation setups, and only 1.7 % of armed setups trade.
- It is still the best-performing setup in R-182 (+0.48R, 84 trades). No change proposed.

## 4. R-185: the structure-based late retest (no time window), replayed through the live code

**Harness:** `research_21dec/r185_late_retest_replay.py` runs `swing_family.candidate` end to end, with `SURGE_LATE_RETEST` off (live) and v2.

| Version | Armed | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) | Total R |
|---|---|---|---|---|---|---|
| Off (live: fresh breakouts only) | 13,328 | 188 | +0.473 [+0.24, +0.72] | +0.165 | +0.138 (89) | +88.9 |
| v2 (fresh + structure-based retests) | 14,193 | 273 | +0.295 [+0.07, +0.53] | +0.124 | +0.113 (133) | +80.5 |
| v2, breakout trades only | 12,310 | 177 | +0.457 | +0.142 | +0.060 (83) | |
| v2, retest trades only | 1,883 | 96 | −0.004 [−0.44, +0.54] | +0.098 | +0.201 (50) | |

**Reading the results:**
- v2 adds 96 retest trades averaging about zero.
- It also takes 11 breakout trades away: a retest arming starts the 10-session cooldown, which then blocks the next breakout.
- v2 is worse overall, outside 2023 and in total R. By the owner's rule it stays **off**.
- The R-183 version (a retest within 10 sessions of the late signal) was +0.19R on 143 trades. Retests that come later, after long sideways moves, are what pull v2 down.

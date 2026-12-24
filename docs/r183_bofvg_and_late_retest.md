# R-183: the FVG + breakout-pullback combination, and the stop on late base-breakout retests (25 Dec 2026)

The owner asked two things at 01:18 IST:
1. "FVG fill and breakout pullback when combined, they create a high-probability setup. validate the structure in combination and report."
2. "I read the SL for Poonawala Finance - showing 468.78 on signal card. review the logic of SL ... review, how entry and targets being calculated."

This is research only. Nothing live changed.

## How the replays were run

- **Script:** `research_21dec/r183_bofvg_and_late_retest_replay.py`, summarised by `research_21dec/r183_report.py`.
- **Data:** csv_clean, 512 symbols, Dec 2019 to Dec 2026, survivor-only.
- **Universe:** 20-day median traded value of at least ₹50 crore.
- **Rules, as live:** levels v2 (risk limit, R:R of at least 1.5 to real supply), a gap of more than 3 % above the buy-stop means no entry, the ladder exit, 0.5 % cost.

## 1. The combination of breakout pullback and FVG fill (BO_FVG)

### Definition tested

1. A tight base breaks out on volume. The base and breakout rules are the live breakout-pullback detector's.
2. The breakout leg leaves a bullish fair-value gap.
   - Variant A: the gap is made by the breakout bar or the bar after it.
   - Variant B: the gap is made anywhere from the bar before the breakout to two bars after it.
3. Price pulls back into the gap (a 50 % fill) within 15 sessions, holding above the lower of the gap bottom and the pivot, minus 0.5 ATR.
4. A continuation bar closes strong.
5. **Entry:** a buy-stop above that continuation bar. **Stop:** the lower of the gap bottom and the pivot, minus 0.5 ATR. **T1:** the measured move.
6. **Fill:** tested two ways, a buy-stop fill and a daily close at or above the buy-stop.

### Results

| Variant | Signals | Fills | Mean net R [95 % CI] | 2024–26 (n) |
|---|---|---|---|---|
| A, buy-stop fill | 125 | 14 | +0.04 [−0.78, +0.98] | −0.29 (5) |
| A, close fill | 125 | 9 | +0.37 [−0.72, +1.72] | −0.48 (4) |
| B, buy-stop fill | 128 | 15 | −0.04 [−0.78, +0.82] | −0.42 (6) |
| B, close fill | 128 | 10 | +0.22 [−0.77, +1.51] | −0.60 (5) |

98 of the roughly 125 signals were rejected because R:R to the first real resistance was below 1.5. After a breakout, the post-breakout high sits close above the entry.

**Verdict:** not a candidate.
- It is very rare: 9–15 trades in seven years across about 275 liquid stocks, about 2 a year.
- The results cannot be told apart from zero.
- It is negative in 2024–26.

Replacing FVG fill and breakout pullback with it would leave the desk with almost nothing from those two. The separate option stands: demote FVG fill and breakout pullback to display-only (R-182).

## 2. POONAWALLA's stop, and late retests of the base breakout

### What happened

- POONAWALLA's base pivot was ₹532.30 (25 Nov high).
- The first close above it was on 17 Dec. It held above until 24 Dec (high ₹548.7, close ₹532.20).
- The engine marks it LATE: wait for a retest of ₹524.47–₹532.30.
- The stop is the base's last contraction low (10 Dec, ₹488.35) − 1.25 ATR (15.66) = ₹468.78, a risk of 12.2 %.
- That is over the 10 % near limit, so the card is 0R watch-only ("stop too far").

### Diagnosis

A late row keeps the stop of the original breakout. For an entry on a retest of the pivot, the protective structure is the retest itself, not the whole base.

In the replay, 2,042 late breakouts retested the zone within 10 sessions. The live rules filled only 1–2 of them: almost every retest was refused as "stop too far".

### Results by entry and stop rule

| Entry / stop | Median risk | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) |
|---|---|---|---|---|---|
| E1 pivot + 0.25 % / S0 base low − 1.25 ATR (live) | 13.9 % | 1 | – | – | – |
| E1 / S1 pivot − 1.25 ATR | 4.4 % | 226 | −0.04 [−0.27, +0.21] | −0.10 | −0.17 (112) |
| E1 / S2 retest-bar low − 0.5 ATR | 2.9 % | 520 | −0.04 [−0.23, +0.15] | −0.12 | −0.05 (255) |
| E2 above the retest bar + 0.25 % / S1 | 7.1 % | 99 | −0.03 [−0.37, +0.36] | −0.06 | +0.06 (50) |
| **E2 / S2** | **5.6 %** | **143** | **+0.19 [−0.19, +0.60]** | **+0.07** | **+0.12 (73)** |

- **E2 / S2 is the only combination positive in every cut:** enter above the retest bar's high, with the stop under that bar's low − 0.5 ATR. This is the same style as the support-zone pullback: enter on the break of the reversal bar. Its interval still includes zero.
- The usual rejection after a retest is R:R below 1.5 to the post-breakout high. That is the supply rule working as designed, not a bug.

### POONAWALLA under E2 / S2

- When a bar dips into ₹524.47–₹532.30 and closes back inside or above it, the buy-stop goes above that bar's high.
- The stop goes under that bar's low − 0.5 ATR, about ₹514–₹517 for a dip to the zone bottom. That is 3–6 % risk instead of 12.2 %.
- It arms only if R:R to ₹548.7 (the 52-week high) is at least 1.5. Otherwise it stays a breakout watch above ₹548.7.

### Entry and targets elsewhere

**No other gap found.**
- **Entry:** pivot + 0.25 % on an intact base within 5 % of it; today's high + 0.25 % on a fresh breakout within 3 % of the pivot.
- **Targets:**
  - T1 is the first real supply (a confirmed swing high or the 52-week high), and it gates R:R.
  - In open air there is no supply, so T1 is the measured move of the base, shown as a reference only. POONAWALLA's measured move is ₹576.25.
  - T2 is the next level above T1, else the 1.272 extension.
  - POONAWALLA's T1 is blank because its levels failed the risk limit.

### Implementing E2 / S2 needs one more change

Live, a broken base counts as "broken" for only 5 sessions after the first close above the pivot (`unified.find_base`). After that it is "no valid base". The replay allowed a retest up to 10 sessions after the late signal.

The fix needs:
- a late-retest arming step in `swing_family` (E2 entry, S2 stop, valid 5 sessions);
- a retest window of about 15 sessions after the breakout;
- a switch (`SURGE_LATE_RETEST=v2`), off until the owner decides.

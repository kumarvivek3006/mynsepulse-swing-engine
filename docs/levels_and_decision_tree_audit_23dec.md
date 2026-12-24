# Audit: decision tree, structure, entry, stop and targets on both desks (23 Dec 2026, about 23:00 IST)

Read-only audit. No code was changed. Each finding gives the code that causes it and its count on tonight's live output: the Swing report of 23 Dec (ready + watchlist rows, all horizons, n = 187) and the Surge scan of 23 Dec.

## 1. Verdict

The structures are coded, and most mechanics are right. But the levels a trader sees are often not anchored to structure:
- **Swing stops:** set by a fixed volatility distance on 96 % of rows.
- **Swing targets:** Fibonacci extensions of a window-defined "leg" on 80 % of rows; a real swing high sets only 1 of 187.
- **Surge targets:** a 1.5R floor on 63 % of rows.
- **R:R minimums:** both desks' minimums are met by construction, so the R:R check never rejects anything on that basis.
- **Exits:** both desks tell you to sell half at T1, against your own measurement.

That is the "synthetic manufacturing" you asked about. It is real, and it is fixable.

## 2. What is correct (keep)

- **Buy-stop entries.** Swing ARMED rows use pivot +0.25 %; Surge uses setup-bar high +0.25 %. The intraday monitor fires on LTP crossing the level, which is worth +0.13R over a next-open entry.
- **LATE handling on Swing.** A row already past its pivot is labelled "not an entry", with a pullback re-entry plan.
- **Non-repainting pivots on Surge.** A 5-5 pivot is only usable 5 bars after it forms, so there is no look-ahead.
- **Surge stops.** They sit beyond the setup's own structure: setup low or zone low −0.5 ATR; Wyckoff spring −1 ATR.
- **Invalidation and housekeeping.** A close below structure invalidates the row. Data quarantine and the stale-bar guard work.
- **The Swing trade tracker's exits.** No partials, trail from +3R, time stop only for laggards: this matches the evidence.

## 3. Faults

### Stops

| # | Fault | Code | Live count | Why it matters to a pro |
|---|---|---|---|---|
| S1 | **Swing stop is an ATR cap, not structure.** When the structural low is further than 1.5 / 2.0 / 2.5 ATR (near / medium / long), the stop is pulled up to that distance and labelled "ATR cap" | `surge_layer13.structural_stop`: `if stop < cap: stop = cap` | **179 of 187** rows | The stop sits inside the base, where normal noise and stop-runs happen, and it invalidates nothing. A pro skips the trade, or waits for a tighter entry, when structure is too far. He does not move the stop. |
| S2 | **The validated wider stop never reaches triggered trades.** v3c computes it from the breakout-day close; the card's entry for an intraday fire is the fill price. The two disagree and the card keeps the narrow stop | `surge_v3c.live_stop` vs the intraday-fire entry in the levels path | **18 of 42** READY rows (every intraday fire) | The one stop rule with evidence (+0.112R) is missing on exactly the trades a user takes |

### Targets

| # | Fault | Code | Live count | Why it matters to a pro |
|---|---|---|---|---|
| T1 | **T1 forced to at least 2R.** Resistance closer than 2R is skipped and only listed as "resistance below T1" | `pick_targets`, `T1_MIN_R = 2` | **161 of 187** rows have real resistance below T1 | A pro takes the first overhead supply as the first obstacle. If it is under 2R the trade is poor and he passes. The engine moves the target past it, so every card shows at least 2:1. |
| T2 | **Targets from a "leg" made of fixed windows.** The leg is the lowest low of 120 bars to the highest high of 252 bars, not two real swing points | `resistance_pool`: `leg_low` / `leg_high` | T1 is a Fib extension on **150 of 187** rows; a swing high on **1** | In open air above a 52-week high there is no structural target. A pro trails; he does not publish a Fib number as a target |
| T3 | **Mechanical T2** ("4.9R, no resistance between 3R and 6R") | `pick_targets` fallback | **60 of 187** rows | A manufactured number |
| T4 | **Surge T1 = 1.5R floor** when there is no resistance above. The R:R gate (minimum 1.5) then passes by definition | `gates.levels` | **63 of 100** Surge rows with a T1 | Manufactured target, and an R:R filter that never filters in open air |
| T5 | **Surge T2** = 1.272 extension of the setup leg, else entry +2R | `gates.levels` | every Surge T2 | Partly manufactured |
| T6 | **Projected levels on Surge forming cards (added tonight, R-162).** Entry, stop and targets assume a setup bar that has not formed | `surge_setup_v2/projection.py` | 128 forming rows | Labelled "projected", but synthetic by definition. I built it at your request tonight; you decide whether it stays |

### Exits

| # | Fault | Code | Live count | Why it matters to a pro |
|---|---|---|---|---|
| E1 | **Cards say "At T1 sell half, stop to breakeven"** ("primary policy until D-SQ-2 is approved") | `trail_plan` text | **187 of 187** Swing cards; Surge exits do the same | R-135: selling half at 1.5R costs 0.165R a trade [−0.253, −0.080]. The tracker does not do it, but you trade from the card |
| E2 | **Card trail ladder ≠ tracked ladder** (known issue 13): +3R 20-EMA vs swing-low-or-20-EMA; +10R 8-EMA vs 5-EMA; +20R vs 30-week MA | `surge_layer13.LADDER` vs `surge_trades` | every card | The manual trader follows a different rule from the one measured |

### Structural identification

| # | Fault | Code | Effect |
|---|---|---|---|
| R1 | **Swing "base" and "pivot" are fixed windows.** The base high is the highest high of the last 40 sessions; the pullback pivot, of the last 20; READY is any close above the 52-week high on 1.5× volume. Nothing checks base depth, length, tightness or contraction | `surge_trigger_types`, `surge_report.classify` | A pro's pivot is the top of a properly formed base (contracting, ≤ 25–35 % deep, ≥ 5–7 weeks). The 8 arming criteria cover part of this, but only for ARMED rows |
| R2 | **Measured move = pivot + (pivot − lowest low of the 60 bars before).** That window can include the prior downtrend, not just the base | `resistance_pool` | Measured-move targets are inflated where the base is shorter than 60 bars |
| R3 | **Surge pivots need strictly higher neighbours.** Equal highs (flat tops, double tops) never register as a pivot. Swing is correct here: its pivot finder takes the first bar of a plateau | `surge_setup_v2/pivot_detector.pivots` | On Surge, the most common breakout structure, a flat-top base, is missed as resistance and as a break-of-structure level |
| R4 | **Smart-money setups (order block, FVG, liquidity sweep) run on daily bars only.** Practitioners mark the zone on the higher timeframe and confirm the entry on the lower one (15-min / 1-hour change of character) | all Surge setups; the 15-min store was truncated on 22 Dec (R-124) | Entries and stops are a full daily bar wide. The lower-timeframe confirmation that gives these setups their tight stop and high R is absent |
| R5 | Surge order block does not require the impulse to break a prior swing high (displacement with a break of structure) | `order_block.find_ob` | Looser than the standard definition |

### Triggering

| # | Fault | Effect |
|---|---|---|
| X1 | Surge fire takes any gap; no chase check at fire, and no fill-day stop check | Reported in the earlier review |
| X2 | Swing READY entry for non-intraday rows is the breakout-day close (36 of 42), shown as "not an entry" with a pullback plan | Correct as labelled. Noted only because S2 comes from this second entry |

## 4. The decision tree: order, gates and compensation

**Swing today.**
1. Eligibility zeros, then the quality gate.
2. Stage filter.
3. A weighted score over 10 layers. This is fully compensatory: a weak input can be outweighed.
4. Percentile tiers.
5. READY / WATCHLIST from the 52-week high.
6. Trigger chosen by range band, then 8 arming criteria.
7. Exhaustion block, then levels.

Market regime and sector are score points (20 each), not a top-down first step. Risk at structure is never a gate (S1).

**Surge today.**
1. Universe, then the regime gate (market first, correctly top-down).
2. Setup detection on daily bars.
3. Every gate as a strict AND: one miss rejects.
4. Red flags and the event block.
5. An R:R check that open-air targets pass automatically (T4).

There is no compensation at all: a strong stock failing one minor check is lost.

**What a professional process looks like, and what I propose, as you described.** Three tiers:

| Tier | Rule | Inputs |
|---|---|---|
| **0. Hard gates (never compensated)** | Fail any one, no trade | Data integrity and liquidity; surveillance list; results within 5 sessions; Stage 4 / falling 200-day; **a real structural stop within the risk limit** (if structure is too far, no trade, never a capped stop); entry not extended more than X ATR above the pivot |
| **1. Core (k of n must pass)** | e.g. 3 of 4 | Trend (Stage 2 / weekly up); relative-strength leadership; setup quality (a real base or zone, identified from swing points); volume confirmation at the trigger |
| **2. Tilts (raise or lower conviction, never reject)** | Weighted, as the derived ranking | Sector; earnings information (SUE / results reaction); fundamentals; delivery / accumulation; candle quality; regime |

- **Order:** market context, then stock trend, then structure and setup, then the trigger on the lower timeframe, then levels from structure.
- **Evidence status:** R-148 found that no gate adds alpha on its own. The tiered design fixes the sample-killing and makes the logic match practice, but it must be pre-registered and measured, not assumed.

## 5. Fixes, in order

| # | Fix | Expected effect |
|---|---|---|
| 1 | One exit rule on both desks: the tracked ladder, no half at T1, card text generated from the tracker (E1, E2) | Measured: up to +0.165R a trade |
| 2 | Apply the validated wider stop to intraday fires (S2) | Brings +0.112R to the trades users take |
| 3 | Stop from structure, never an ATR cap. When structure is too far, the row is "no trade at this price; wait for a tighter entry" (S1, a Tier-0 gate) | Stops outside the noise; risk shown honestly |
| 4 | Targets only from real structure: swing highs (equal highs counted as one level on Surge too), the 52-week high, the base's measured move from real swing points. With no structure above, show "open air: no fixed target, trail" and leave R:R as not applicable instead of manufacturing a number (T1–T5, R2, R3) | Honest R:R; the R:R gate can filter for real |
| 5 | Base and pivot identified from swing points with depth / length / contraction rules (R1) | Swing setups replicate pro bases |
| 6 | Three-tier decision tree on both desks, as a shadow path first (Section 4) | Matches practice; measured before live |
| 7 | Lower-timeframe confirmation for the Surge smart-money setups. Needs the 15-min store back on, for the armed names only, which is small (R4) | Tighter stops, true R multiples |
| 8 | Decide on the projected levels (T6): remove, or keep with the label | Your call |

All of it env-switchable, shadow first, handover in the same commit, golden hash unchanged when off.

## 6. Decisions for you

1. Approve one exit rule (no half at T1) for both desks? This closes D-SQ-2.
2. When structure is too far from entry, the row becomes "no trade at this price" (Tier-0 gate) instead of an ATR-capped stop?
3. In open air, show no target (trail only) instead of a Fib or R-multiple number?
4. Keep or remove tonight's projected levels on Surge forming cards?
5. Build the three-tier decision tree as a shadow path on both desks?

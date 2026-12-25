# R-189: review of the six other live setups (25 Dec 2026, research only, nothing live changed)

**Owner, 25 Dec 16:48 IST:** "Let's do the same exercise for all the remaining structures and based on the outcome we will fix all in one go ... Remember these are winning set ups in stock markets, if not working there must be some flaw."

**Scope:** BOS retest, order block, liquidity sweep, zone pullback v2, Breakout + FVG pullback, Swing base breakout. The breakout pullback and Wyckoff are covered in R-188. FVG fill is retired.

**Data:**
- `research_21dec/r189_diag.py` on the local 2019–26 price copy (survivor-only, liquid stocks ≥ ₹50 crore a day, no database use).
- Each signal's **proxy outcome**: buy-stop fill within the setup's validity (a gap over 3 % means no entry), then +2R or the stop within 20 sessions, else the day-20 close, minus 0.5 % cost.
- The proxy tests entry, stop and confirmation mechanics on many more signals than the live harness lets through, because it applies no R:R or Tier gates.
- It is **not** the live ladder result. Compare versions within a setup, not across setups. The live-harness record is in R-182 / R-181 / R-185.

## 1. BOS retest (live record +0.33R, 2024–26 +0.03R)

**Rules today:**
- Level: a confirmed 5-5 swing high.
- Break: the first close above it on ≥ 1.2× volume, closing in the top 30 % of the bar, above the 50-day average.
- Retest: the **first** bar whose low is within 1 % of the level, only within 5 sessions of the break. It arms on that bar.
- Entry: buy-stop above that bar's high.
- Stop: that bar's low − 0.5 ATR.

**Data (4,402 breaks):**
- The retest comes almost at once: the median first touch is the next day; 9 % of touches come after day 5 and are missed.
- The touch bar is a reversal bar only 18 % of the time, and 68 % make a lower low within 3 days. The stop sits under a bar that is still falling, so it is taken out by the continuing pullback.
- Proxy, live first-touch rule: **−0.081 [−0.14, −0.02]**, 2024–26 −0.17.
- Proxy, shared retest rule (ATR zone, 20-session window, reversal bar, stop under the pullback low): **+0.000 [−0.06, +0.06]**, 2024–26 −0.11.

**Flaw:** entry on the first touch without a turn, and the stop under that bar instead of the pullback low. It is the same flaw as the breakout pullback.

## 2. Order block (live record +0.48R, the best setup)

**Rules today:**
- The block: the last down bar before a 1–3 bar all-green displacement of ≥ 2 ATR that breaks the prior swing high.
- It arms on the **first** bar that trades back into the block.
- Stop: block low − 0.5 ATR.

**Data (6,585 returns):**
- The return bar is a reversal bar only 7 % of the time; 82 % are red.
- 70 % trade below the block's midpoint within 4 days, and 47 % trade through the block low.
- The core "volume" item reads the block candle's own volume (≥ 1.2×), which only 25 % have. The theory puts the volume on the displacement, which 78 % have.
- Proxy, live: +0.006 [−0.03, +0.05]. Reversal inside the block before entry (same stop): +0.037 [−0.00, +0.07].
- An FVG in the impulse adds nothing.

**Flaws:**
- Entry on the first touch; a modest gain from confirmation.
- The volume item reads the wrong bar. Reading the displacement volume keeps the gate honest, but tighter than the block candle, so it needs a replay.

## 3. Liquidity sweep (live record +0.13R, 2024–26 −0.08R)

**Rules today:**
- Level: any confirmed 5-5 swing low of the last 20 sessions.
- Sweep: a low under it, at most 1.5 ATR deep, within 3 bars.
- It arms on the first close back above the low.
- Stop: sweep low − 0.5 ATR.
- No trend requirement: trend is only a promoter, and core allows Stage 1–2.

**Data (6,180 signals):**
- Only 27 % are in an uptrend (above a rising 50-day average); 33 % sweep a 40-day low; 17 % sweep equal lows.
- Proxy, live: +0.025 [−0.01, +0.07], 2024–26 −0.03.
- Sweeps of a 40-day low: +0.058. Uptrend only: +0.046.
- Entering only on the **structure shift** (a close above the last internal swing high after the reclaim), with the same stop: +0.049 on 647 signals.
- The split "a shift came within 5 days" (+0.85 vs −0.18) uses the future, so it is shown only as the reason to wait for the shift. It is not evidence of an edge.

**Flaw:**
- The textbook sweep is a raid on an obvious pool of stops (a range low, equal lows, a multi-week low), followed by displacement and a market-structure shift.
- The code accepts any minor swing low and enters on a bare close back above it.

## 4. Zone pullback v2 (live record +0.32R, 2024–26 +0.13R)

**Rules today:**
- Strong-trend stack, an advance of ≥ 8 % or 3 ATR, and a retracement of up to 78.6 %.
- Support zone: the low within ± 0.5 ATR of any of these levels inside the leg:
  - the 20 EMA and the 50-day average;
  - 5 Fib retracements;
  - weekly and monthly Fib pivots P, S1–S3, R1–R3;
  - the old breakout level.
- A reversal candle is required.
- Entry: buy-stop above the reversal candle.
- Stop: the lower of the reversal low and the zone, − 0.5 ATR.

**Data (4,478 signals):**
- A median of **15 supports** inside the leg, and their ± 0.5 ATR bands cover a median **94 %** of the leg. Almost any pullback low is "at support", so the support test filters almost nothing.
- Confluence is ≥ 3 on 2,687 of 3,558 fills. Those average −0.021, against +0.05 (one support) and +0.08 (two).
- By reversal type:

  | Reversal | Proxy |
  |---|---|
  | Strong bullish close | +0.157 |
  | Morning star | +0.070 |
  | Inside-bar break | +0.021 |
  | Rejection candle | +0.014 |
  | Hammer | −0.009 |
  | Piercing line | −0.063 |
  | Bullish engulfing | −0.076 |

**Flaw:** the support set has grown so large that "support" means nothing. The owner's own method uses the 20 EMA or a Fib pivot (weekly and monthly), not fifteen levels at once. The reversal list treats patterns equally although they behave differently; the type split is shown but not acted on without a replay.

## 5. Breakout + FVG pullback (new 25 Dec, about 9–14 trades in 7 years)

- **Funnel:** 846 volume breakouts of a tight base → 563 leave an FVG in the breakout leg → 470 come back into the gap → 386 reach the 50 % fill → 131 signals.
- Most are lost to the hold rule, the "strong continuation bar" requirement and the R:R gate.
- **Flaw:**
  - It inherits the breakout pullback's base and breakout definition (R-188).
  - Its own retest step is a stricter, one-off version of the missing shared retest step.
  - The shared module (zone = the gap's 50 % fill to the pivot, then a reversal) fits it directly.

## 6. Swing base breakout (live record +0.35R; the Swing Desk's validated structure)

**Rules today:**
- Base from real swing points: pivot = a confirmed swing high, at least 10 sessions, at most 35 % deep.
- Armed when the close is within 5 % of the pivot.
- Entry: buy-stop at pivot + 0.25 %.
- Stop: last contraction low − 1.25 ATR (the validated R-94 buffer).

**Data (11,547 armed candidates):**
- Median risk 12.1 %: 86 % are over 8 %, and 51 % are over 12 % (rejected by the medium-horizon risk limit).
- Yet a stop of ≤ 8 % risk does worse in the proxy (−0.015 vs +0.079), consistent with R-94: the wide stop is not the flaw.
- **Breakout-day volume:** fills on ≥ 1.4× volume make **+0.106**, against **+0.023** under 1.4×. The live trigger fills on the day's high with no volume confirmation. Every pro breakout rule demands volume on the breakout day.
- Prior advance, tightening and handle position show no meaningful split. Bases 15–35 % deep do better (+0.136 vs +0.055).
- **Flaws:**
  - no breakout-volume confirmation;
  - audit F1: arming at 5 % below the pivot, then rejecting as chase, files 66 % of armed rows as Skipped.
- Otherwise the structure is sound.

## 7. Verdict across the eight setups

| Setup | Flaw found | Fix |
|---|---|---|
| Breakout pullback | Narrow support, no reversal, first touch, fixed stop, breakout-bar cap (R-188) | Shared retest module |
| Wyckoff | Not a Wyckoff range; LPS = a calendar day (R-188) | Textbook rebuild + shared retest module |
| BOS retest | First touch, no turn, stop under a falling bar | Shared retest module (proxy −0.08 → 0.00) |
| Order block | First touch; volume read on the wrong bar | Reversal inside the block (proxy +0.006 → +0.037); displacement volume |
| Liquidity sweep | Any minor low; bare reclaim; no context | Significant lows (40-day low or equal lows), uptrend context, entry on the structure shift |
| Zone pullback v2 | 15 supports cover 94 % of the leg | Owner's set only (20 EMA, weekly and monthly Fib pivots, old breakout level); confluence counted by distinct families |
| Breakout + FVG | Inherits the breakout pullback's flaws | Shared retest module with the gap as the zone |
| Swing base breakout | No breakout-volume confirmation; F1 misfiling | Volume confirmation (pace intraday or close-based); NEAR_PIVOT 0.97 |

**The honest limit:**
- The fixes repair real design errors, and every proxy comparison moves the right way.
- But the measured gains are a few hundredths to about 0.1R per trade, and in 2024–26 most setups stay near zero even when fixed.
- R-151 measured the setup class at −0.10R against matched random stocks.
- These patterns win in the right context with selection. On liquid NSE stocks since 2024 the edge from the pattern alone is thin. The decision tree (relative strength, earnings surprise, health, regime) has to do the selecting.
- Each fix ships only if its replay on the live harness is no worse.

## 8. Plan: one build, one replay, one decision

1. **One shared retest module** for the breakout pullback, Breakout + FVG, BOS retest, order block (inside-block confirmation) and the Wyckoff last point of support:
   - ATR-scaled zone, a multi-day pullback allowed, a reversal bar or a two-bar reversal;
   - buy-stop above the reversal bar, stop under the pullback low − 0.5 ATR;
   - invalidated by a close under the level − 0.5 ATR.
2. Wyckoff textbook rebuild (R-188 §4C).
3. Liquidity sweep: significant-low rule, uptrend context, structure-shift entry.
4. Zone pullback: the owner's support set and distinct-family confluence.
5. Swing base breakout: breakout-volume confirmation and NEAR_PIVOT 0.97.
6. Order block: the volume item reads the displacement.

**Delivery:**
- Each fix sits behind its own switch; off = today byte-identical.
- One replay of all eight setups, current vs fixed, on the live harness (levels v2, ladder exit, costs).
- Per setup, switch on only if no worse.
- **Rule check:** none of these loosens a trigger to raise frequency. Each replaces a definition that does not match the textbook pattern, and each is judged by the replay, not by trade count.

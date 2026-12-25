# R-188: breakout pullback and Wyckoff review (25 Dec 2026, research only, nothing live changed)

**Owner, 25 Dec 16:38 IST:** review the breakout pullback (support where price reverses, the reversal pattern, the entry, the decision tree) and the Wyckoff structure ("SL should ideally be defined basis last swing high or 20 ema"), then take a call that fits the strategy.

**Data:** `research_21dec/r188_diag.py` on the local 2019–26 price copy (survivor-only; no Supabase use), liquid stocks (20-day median traded value ≥ ₹50 crore).

## 1. Breakout pullback: what the code does today

- **Base:** 15–40 sessions, at most 20 % deep, range at most 3 ATR, volume dry-up.
- **Breakout:** the first close above the base high (pivot) on at least 1.5× volume, closing in the top quarter of the bar, and **at most 3 % above the pivot**.
- **Support:** the pivot price alone, with a 1 % tolerance (low ≤ pivot × 1.01).
- **Setup bar:** the **first** bar that touches the pivot. If an earlier bar touched it, the setup is dropped ("first retest already happened").
- **Reversal pattern:** none required. Candle and close quality only feed the Core "setup quality" item, and Core needs 3 of 4.
- **Entry:** buy-stop above the touch bar's high + 0.25 %.
- **Stop:** pivot − 0.5 ATR, a fixed number not tied to where the pullback actually stopped.
- **Target:** the first supply above decides the R:R; measured move as the projection; ladder exit.

## 2. Breakout pullback: what the data say (848 volume breakouts of a valid base)

| Finding | Number | Consequence |
|---|---|---|
| Breakout bar closed > 3 % above the pivot | 25 % | Excluded, though a strong breakout that later pulls back is the ideal case. The entry is on the pullback, so the breakout bar's extension is irrelevant |
| Breakout failed (close < pivot − 0.5 ATR within 15 sessions) | 53 % | Waiting for a held retest is right |
| Held, but the pullback stopped between pivot + 1 % and pivot + 1 ATR | 19 % of held | Missed: the 1 % tolerance ignores the stock's volatility (median ATR 2.9 %) |
| Held at the 20 EMA without reaching the pivot | 4 % of held | Missed |
| First touch bar is a reversal bar | 16 % | 84 % of signals arm on a bar that is still falling |
| First touch bar is red | 75 % | |
| A lower low within the next 3 bars | 72 % | Entering on the first touch is catching a falling knife |
| A wick below pivot − 0.5 ATR while the close held | 50 % | Half the stops sit inside normal pullback noise and get shaken out |

**Verdict:**
- The support is defined too narrowly (one price, 1 %).
- There is no reversal confirmation.
- The setup bar is the first touch rather than the turn.
- The stop is not under the actual pullback low.
- The breakout-bar cap removes the best breakouts.
- These are design flaws, not tuning, and they match the live result: −0.17R per trade, 2024–26 −0.34R.

## 3. Wyckoff: what the code does today, and what the data say (1,029 armed signals)

| Wyckoff element | Textbook | Code today | Data |
|---|---|---|---|
| Trading range (Phases A–B) | Weeks to months of building "cause" | Selling climax (SC) = lowest low of the 20 bars before the spring | SC to spring: median 10 bars; 90 % under 20 bars |
| Selling climax | Climactic volume after a decline | No volume test | Only 10 % have ≥ 2× volume |
| Range height | | | Median 2.1 ATR: a dip, not an accumulation |
| Sign of strength (SOS) | Wide-spread up-bar through the creek (range top) on volume | Close above the automatic rally (AR) high on ≥ 1.5× volume | OK |
| Last point of support (LPS) | The low of the first pullback after the SOS, on low volume, at former resistance (the creek) | Any bar 10–20 sessions after the SOS that holds above the AR | **Arms on exactly session 10 after the SOS in > 75 % of cases.** Only 44 % are down bars, 12 % are the lowest low since the SOS, and 38 % are already > 2 ATR above the creek (markup, not an LPS) |
| Stop | Under the LPS low, or under the creek / range support | Spring − 1 ATR | Median risk 17 % (60 % rejected). Creek − 0.5 ATR: 7.3 %; 20 EMA − 0.5 ATR: 6.1 % |

**Verdict:** the detector does not find Wyckoff accumulations. It finds short dip-and-recover patterns, and its "LPS" is a calendar day rather than a pullback. That is why R-187's stop change could not help: the stop was tightened under a bar that is not a point of support.

## 4. The call

The two setups share one missing piece, the **pullback-and-turn step**:
- price breaks a level;
- it comes back on lighter volume to that level (or the rising 20 EMA);
- it shows a reversal;
- you buy above the reversal bar, with the stop under the pullback low.

This is the textbook first pullback after a breakout, and also Wyckoff's LPS / back-up to the creek. One shared module, tested once, serves both.

**A. Shared retest module (new):**
- **Support zone:**
  - zone top = the higher of the broken level and the rising 20 EMA, + 0.25 ATR;
  - zone bottom = the broken level − 0.5 ATR.
  - Scaled by ATR, not a fixed percentage.
- **Pullback:** price comes off the post-breakout high by at least 1 ATR into the zone. The pullback bars average under 0.9× the 20-day volume.
- **Reversal (the setup bar):** within 5 sessions of the zone touch, either:
  - a bullish reversal candle (engulfing, hammer, morning star, piercing, strong close); or
  - a two-bar reversal: a close above the prior bar's high.
  - The pullback may take several days; it no longer has to be the first touch.
- **Entry:** buy-stop above the reversal bar's high + 0.25 %, valid 3 sessions; the chase rule still applies.
- **Stop:** the pullback low − 0.5 ATR, under where support actually held, so the 50 % wick shakeouts are covered.
- **Invalidation:** a close below the broken level − 0.5 ATR, or a new high without a zone touch (the first pullback was missed).

**B. Breakout pullback:**
- Keep the base and the volume breakout.
- Drop the 3 % breakout-bar cap.
- Read breakouts oldest first.
- Use the shared module for the retest.
- Targets unchanged: first supply decides the R:R; measured move as the projection; ladder exit.

**C. Wyckoff, rebuilt to the textbook:**
- **Trading range:** at least 30 sessions after a decline, bounded by the SC low (climactic volume ≥ 2× or a wide-range bar) and the AR high (the creek, the last swing high of the range), no deeper than 35 %.
- **Phase C:** a spring (undercut of the SC low reclaimed within 3 bars), or a secondary test (a higher low near the SC on low volume).
- **SOS:** a close through the creek on ≥ 1.5× volume.
- **LPS:** the shared module with the creek as the broken level, which also covers the 20 EMA.
- **Stop:** the LPS low − 0.5 ATR. This is the owner's "last swing high or 20 EMA", taken at the point where price actually held, not at a fixed line:
  - a stop under the creek is wider than needed when the LPS held higher at the 20 EMA;
  - a stop under the 20 EMA itself moves every day.
- **Target:** the creek + range height (the cause) as the projection; trail with the ladder over the 250-session horizon, since a Wyckoff markup is a long-term trend.

**D. Decision tree:** unchanged for both:
- Tier 0 hard gates;
- Core 3 of 4: trend (Stage 1–2 allowed for Wyckoff), relative strength, setup quality (now always the confirmed reversal), volume (the dry pullback);
- tilts capped at ±15.

**E. Process:**
- Build behind new switches (off = today byte-identical).
- Replay against today's versions on the same harness.
- Switch on only if no worse.
- If the rebuilt breakout pullback still loses money, the recommendation is to retire the standalone breakout pullback (the owner's call).
- **Caveat:** genuine Wyckoff ranges are rare, so expect few trades and wide confidence intervals.

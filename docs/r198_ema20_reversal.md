# R-198: reversal candles at the 20 EMA in an uptrend; ICICI Bank (28 Dec 2026)

> **Superseded by R-199 (`docs/r199_pullback_research.md`, same day):** the "20-EMA textbook" filter below did not hold on five independent sets of pullback signals, so it is most likely chance. The proposal at the end is withdrawn.

**Owner, 28 Dec 13:57 IST (ICICI Bank chart):** "Trend up, price has taken a downturn, took a support close to 20 EMA and now formed a reversal candle pattern. Review the effectiveness of such reversals with similar pattern if good to take entries when formed and report the outcome."

## Test

- **Script:** `research_21dec/r198_ema20_reversal.py` (analysis in the session workspace, `/home/claude/r198/an.py`).
- **Data:** csv_clean, Dec 2018 – 16 Dec 2026, survivor-only, liquid stocks (≥ ₹50 crore a day).
- **Detector:** the live pullback detector (`SURGE_PULLBACK_ZONE=v2`).
  - **Trend:** 20 EMA > 50-day > 200-day, all rising, for the 20 sessions before the swing high.
  - **Advance and pullback:** an advance of ≥ 8 % or 3 ATR, then a pullback of ≥ 1 ATR and ≤ 78.6 %.
  - **Support:** the low within 0.5 ATR of a support, with the close above it.
  - **Candle:** a reversal candle.
- **Trade rules:**
  - Entry: a buy-stop above the reversal bar, valid 3 sessions.
  - Stop: min(reversal low, support) − 0.5 ATR.
  - Exit: the live ladder, with a 0.5 % round-trip cost.
  - Cooldown: the live cooldown.
- **Two variants:**
  - "live": the engine's rules, including the minimum reward-to-risk of 1.5 to the nearest resistance;
  - "take every entry": no reward-to-risk minimum. The risk limit still applies.

## Results

**Live rules.** 6,600 signals became only 637 trades. The other 4,316 were refused for reward-to-risk below 1.5 and 1,447 because the stop was too far.

| Live-rule trades | n | Net R | Outside 2023 | 2024–26 |
|---|---|---|---|---|
| All | 637 | +0.192 | +0.029 | −0.139 |
| 20 EMA among the supports held | 226 | +0.024 | −0.149 | −0.287 |

**Taking every entry at the 20 EMA.** 1,164 trades returned +0.168R [+0.06, +0.29]; outside 2023 +0.064; 2024–26 −0.017. The reward-to-risk check is the problem here:
- the 998 trades it would have refused averaged +0.175R (2024–26 −0.008);
- the 133 it keeps averaged +0.096R (2024–26 −0.185).

On a pullback the nearest resistance is the old high, so a pullback near the high almost always fails the 1.5 test.

**Breakdowns:**
- **Candle type:** no type is reliably better. Inside-bar break +0.16R and piercing line +0.17R; hammer −0.15R in 2024–26.
- **What helps:** an RSI reset into 40–55 and a real pullback (≥ 2 ATR).
- **What hurts:**
  - market breadth < 50 % of stocks above the 200-day (−0.15R; 2024–26 −0.36);
  - shallow pullbacks (2024–26 −0.12);
  - stops ≤ 4 % (−0.73 in 2024–26 on 43).

**The textbook version** is the module's own definition: 20 EMA among the supports held, a pullback ≥ 2 ATR, an RSI reset into 40–55. It takes every entry.

| Group | n | Net R | Win % | Outside 2023 | 2024–26 |
|---|---|---|---|---|---|
| Textbook, 20 EMA held | 363 | **+0.203** [−0.00, +0.42] | 38 | +0.154 | **+0.180** (176) |
| Same, stop > 4 % | 336 | +0.237 | | | +0.28 (162) |
| Same, stop ≤ 4 % | 71 (all textbook) | −0.207 | 30 | −0.521 | −0.614 (40) |
| Textbook, other supports (20 EMA not held) | 524 | +0.080 | 36 | +0.029 | **−0.233** |
| Not textbook (shallow, or RSI outside 40–55) | 1,668 | +0.176 | 39 | +0.028 | −0.059 |

- **By year:** 2020 +0.54, 2021 +0.20, 2022 −0.51, 2023 +0.45, 2024 +0.16, 2025 −0.20, 2026 +0.67. That is 2019–22 +0.12 and 2023–26 +0.25.
- **Exits:** 57 % stopped and 31 % trailed. The median trade held 18 sessions and peaked at +1.0R.
- **Caveat:** the two filters come from the detector's original definition, but this combination was read off the same data, so it is not proven. The interval just touches zero.

## ICICI Bank (bars to 24 Dec; today's candle not closed at the time of writing)

**The live engine shows no signal.** The trend check needs the 20 EMA above the 50-day for the 20 sessions before the swing high (30 Nov). On 2 Nov the 20 EMA was ₹1,377.6 against ₹1,377.7: the uptrend is young.

**If the trend check passed, the levels would be:**
- Reversal: 23 Dec, a piercing line.
- Support held: the 61.8 % retracement ₹1,623 of the 27 Nov–30 Nov leg (₹1,584.9 → ₹1,685.1).
- The 20 EMA (₹1,632.3): the low of ₹1,608.6 went 0.76 ATR under it, and the close of ₹1,632.1 came back to it. Under the engine's "touched and held" rule (low within 0.5 ATR), the 20 EMA was not the support held.
- Buy-stop ≈ ₹1,644.9 (23 Dec high ₹1,640.8 + 0.25 %), valid 24, 28 and 29 Dec.
- Stop ≈ ₹1,592.9 (risk 3.2 %).
- Nearest resistance ₹1,683–1,685, so reward-to-risk ≈ 0.7: the live engine would refuse it.

**Against the evidence:**
- **Matches:** a 2.4 ATR pullback, RSI low 50.6, volume dried up (8–9.5 M against 15–22 M in late November), breadth 61 %, and a piercing line (+0.30R on 179 textbook trades).
- **Does not match:**
  - the support held is the retracement, not the 20 EMA; that group was −0.23R in 2024–26;
  - the stop is 3.2 %, in the ≤ 4 % group that lost (−0.61R in 2024–26 on 40).

## Conclusion

- The owner's pattern works only in its strict form: the 20 EMA actually holds, there is a real pullback (≥ 2 ATR), and RSI resets into 40–55. It is positive in every cut, including 2024–26, but only about 50 trades a year across the universe, and the interval touches zero.
- **The live engine mostly cannot take it:** the reward-to-risk check to the old high refuses about 88 % of these, and the refused trades did better than the ones it kept.
- **ICICI today is not the strict form** (retracement support, tight stop). The evidence is about neutral to negative for that variant.
- **Proposed next step (owner's decision):** build a "20 EMA textbook" pullback variant behind a switch. It would require the 20 EMA among the supports held, a pullback ≥ 2 ATR, an RSI reset 40–55 and a stop > 4 %, with no reward-to-risk minimum. Replay it on the live harness, then run it watch-only for a few weeks before it can arm.

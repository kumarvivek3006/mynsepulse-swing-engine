# R-195: where a Wyckoff edge is supposed to come from, tested (26 Dec 2026)

**Owner, 26 Dec 12:34 IST:** "Wychoff not working is a concern, research more how it creates an edge and then take an appropriate action."

## What the method says the edge is

Practitioner sources name five sources of the Wyckoff edge:
1. **Relative strength:** pick a strong group, then strong stocks within it, then look for the chart signal.
2. **Market context:** trade in harmony with the broad market.
3. **Cause and effect:** a longer, larger accumulation produces a larger move.
4. **Effort versus result / absorption:** retests of the climax low on lighter volume show supply drying up.
5. **Confirmation:** a high-volume sign of strength, then a quiet, shallow last point of support.

Critical reviews note that:
- no broadly accepted statistical study shows the schematics predict outcomes;
- the labels are easier to assign in hindsight;
- a mechanical spring alone was not an edge on gold.

## Test (`research_21dec/r195_wyckoff_edge.py`, local price copy Dec 2018 – Dec 2026, survivor-only, liquid stocks ≥ ₹50 crore; no database use)

**Event definition (deliberately broad, so each edge source can be tested as a tag):**
- a 20–120-session range after a ≥ 15 % decline, at most 30 % deep, with the creek = the high of the first 15 sessions;
- the first close above the creek on ≥ 1.5× volume, closing in the top 30 %.

**Tags, all point in time:**
- relative strength over the range and over 63 sessions vs the equal-weight liquid universe;
- market above its rising 50-day average;
- cause (range length);
- absorption (up-day / down-day volume);
- a secondary test on lighter volume than the climax;
- a spring;
- SOS volume.

**Outcomes:**
- Excess return vs the universe over 20 / 60 / 120 sessions, from the SOS close and from the last point of support (the shared retest step).
- Trades on the live harness.

## Results (3,277 events)

| Tag | Excess 60 sessions, with / without | Excess 120 sessions, with / without |
|---|---|---|
| All events | −0.49 % [−1.13, +0.18] | −0.34 % [−1.36, +0.68] |
| Relative strength during the range > 0 | −0.72 / −0.37 | −1.01 / +0.04 |
| 63-session relative strength, top third | −0.01 / −0.73 | +0.63 / −0.82 |
| Market above its rising 50-day | −0.44 / −0.60 | −0.01 / −1.02 |
| Cause ≥ 90 sessions | **−2.28 [−3.96, −0.59]** / −0.28 | **−3.13** / −0.02 |
| Absorption > 1.1 | −0.40 / −0.58 | +0.12 / −0.82 |
| Secondary test on lighter volume | −0.01 / −0.79 | +0.91 / −1.12 |
| Spring | **−0.99 [−1.85, −0.18]** / +0.06 | −1.18 / +0.58 |
| SOS volume ≥ 2.5× | +0.21 / **−1.10 [−1.92, −0.28]** | +1.09 / −1.57 |
| Best combination: 63-day RS top third + market up | +0.41 (to 2022 −0.53, 2023 on +0.96) | +1.38 |

**Trades:**
- SOS buy-stop with a stop under the range: 5 of 3,277 pass the live risk and R:R gates.
- Last point of support entries: 137 trades, −0.15R. Outside 2023 −0.30R; 2024–26 −0.38R.
- With SOS volume ≥ 2.5×: 68 trades, −0.02R overall but −0.37R outside 2023. The halves flip (−0.51 / +0.19). Its excess return is +0.75 % from 2023 on but −0.58 % outside 2023.
- The current live detector (R-190c): 17 trades, +0.705R overall; outside 2023 −0.133R per trade; 2024–26 −0.85R on 5.

## Reading

- None of the five edge sources gives a reliable edge on liquid NSE stocks in 2019–2026.
- **Two run backwards:** longer accumulations do worse, and springs do worse.
- **The one consistent tilt is effort:** a high-volume sign of strength. That edge comes from 2023 and does not survive as trades. The engine already uses breakout volume, through the base breakout's volume-pace fill (R-192 / R-194).
- **Survivor bias** flatters reversals, so the true picture is likely worse.

## Action taken (owner: "take an appropriate action")

- Wyckoff moved to **watch-only**: `SURGE_SETUP_V2_WYCKOFF=watch_only`.
  - It is still detected and shown as a 0R watch-only card, and never armed or traded. Open rows are still managed.
  - This is reversible with one setting.
  - It follows the owner's "no elimination" principle.
- **Same test as the BOS decision:** the current detector is negative outside 2023 and in 2024–26, and no Wyckoff variant shows an edge.
- **No Wyckoff rebuild is proposed.**

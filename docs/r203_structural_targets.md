# R-203: targets from the setup's own structure (29 Dec 2026)

**Owner, 29 Dec 10:41 IST:** many signals show T1 blank or "open air: trail"; "Must not be a manufactured target/SL, should be basis price action, technicals, structure of the set up."

**Status:** live from 29 Dec 2026, about 15:50 IST (`SURGE_U_ORGANIC=on`, owner approval 11:28 IST). Replaces the R-201 proposal (T1 at least 1R away, 1R spacing), which the owner rejected as manufactured.

## Rules

R is never used to place, space or filter a target.

1. **Real supply above** (confirmed swing high, 52-week high): T1, as today. Still the only level that gates R:R.
2. **Nothing above:** the setup's own measured move.
   - Base: the base height added to the pivot.
   - Pullback / retest / order block: the first leg L-H projected from the pullback low C. C + 60 % of the leg, then C + 100 %, then C + 161.8 %. The 60 % is Bulkowski's measure-rule factor for a second leg up.
3. **Beyond those** (or alone if a setup has none): the top of the rising channel through the last two rising swing lows, and the monthly pivots R1-R3.
4. Levels within 0.5 ATR are one zone: the nearer price, both reasons named. Levels under 0.25 ATR above the entry are not targets.
5. No leg, no pullback yet, or C under the leg's start: nothing is projected.

**Trail target:** at the evening scan, once the final target is reached, the next structural level above the trade's high becomes the target. Forward only.

**Exit unchanged:** the trailing stop decides. **Stops unchanged:** already structural (setup low / support / base contraction low, minus an ATR buffer).

## Replay (`research_21dec/r203b_final_ladder.py`, `r203_analyse.py`)

Live rules, 1,924 filled trades 2020 - 16 Dec 2026, survivor-only, daily fills. "Reached" = before the live exit.

| Group | n | T1 shown | T1 distance (median) | T1 reached | T2 shown | T2 distance | T2 reached |
|---|---|---|---|---|---|---|---|
| All | 1,924 | 99.6 % | +4.4 % | 63 % | 90 % | +8.6 % | 45 % |
| Nothing above (open air) | 1,298 | 99.5 % | +3.2 % | 69 % | 85 % | +7.3 % | 50 % |
| 2024-26 | 1,020 | 99.9 % | +4.4 % | 61 % | 91 % | +8.6 % | 41 % |
| Pullback | 637 | 99.8 % | +5.0 % | 56 % | 96 % | +10.5 % | 38 % |
| BOS retest | 548 | 100 % | +2.1 % | 74 % | 97 % | +6.5 % | 53 % |
| Base breakout | 215 | 100 % | +5.2 % | 61 % | 40 % | +7.2 % | 47 % |

Before (R-201's count, 1,932 trades): 37 % blank.

## Does price respect these levels?

Test: after the first touch, does price fall 1.5 ATR before rising 1.5 ATR, more often than at placebo levels 1 and 2 ATR either side?

- 60 % leg move: +4.5 points [+0.4, +8.6]. The only one of 16 level types whose interval excludes zero, so it may be chance.
- Swing-high supply, base measured move, 100 % and 161.8 % leg moves, channel, weekly and monthly pivots: no difference from placebo.

So the targets are honest chart objectives, not turning points. They should not be used to exit early (R-125, R-135, R-201: early or partial exits cost money).

## Limits

- 38 % of T1s are under 0.5R from the fill. They are shown where the structure puts them, not pushed out.
- In-sample, survivor-only, daily bars.

## Values for the open signals (bars to 28 Dec)

| Signal | Entry | T1 | T2 |
|---|---|---|---|
| ENGINERSIN BOS retest | 343.66 | 357.40 (full leg 295.55-331.90 from 321.05) | 379.86 (1.618) |
| ETERNAL pullback | 411.73 | 429.00 (60 % of 356.50-414.00 from 394.50) | 452.00 (full leg) |
| SONACOMS pullback | 1,010.52 | 1,061.39 (60 % of 846.75-1,013.40 from 961.40) | 1,128.05 (full leg) |
| DIVISLAB base breakout | 13,022.50 | 13,647 (base height, also monthly R3) | 14,944 (channel top) |
| ICICIBANK base breakout | 1,689.31 | 1,761.60 (base height, also monthly R2) | 1,891.70 (monthly R3) |
| URBANCO FVG fill | 208.52 | 212.60 (full leg 190.00-208.90 from 193.70) | 217.91 (base height) |

Tests: test_unified 204 (211 with the live switches and R-203 on), test_setup_v2 354; refresh and roll run on the test database with these six rows.

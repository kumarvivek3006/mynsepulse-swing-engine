# R-182: the six other setups replayed under the current rules (25 Dec 2026)

The owner asked for this at 00:11–00:23 IST on 25 Dec. The base breakout (R-177) and the support-zone pullback (R-166) were already replayed. This covers the six others.

## How the replay was run

- **Script:** `research_21dec/r182_six_setups_replay.py`, summarised by `research_21dec/r182_six_setups_report.py`.
- **Data:** csv_clean, 512 symbols, Dec 2019 to Dec 2026, survivor-only.
- **Universe:** stocks with a 20-day median traded value of at least ₹50 crore on the signal date (the live universe).
- **Rules, as live:**
  - the live detectors (`SURGE_UNIFIED=on`);
  - structural levels v2 (risk limit by horizon, R:R measured to real supply);
  - the chase rule;
  - buy-stop validity per setup;
  - a gap of more than 3 % above the buy-stop means no entry;
  - BOS retest, order block, liquidity sweep and FVG fill fill only on a daily close at or above the buy-stop (the live end-of-day rule);
  - the ladder exit, and 0.5 % cost.
- **Not applied:** the Tier-0 and core inputs, because there are no point-in-time values for them in the replay. They are left out for every setup alike.
- **Results are absolute net R, not compared with matched stocks.** R-151's matched-stock test is the stricter one.

## Results

| Setup | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) | Win % |
|---|---|---|---|---|---|
| BOS retest | 612 | +0.326 [+0.15, +0.50] | +0.158 | +0.028 (317) | 40 |
| Order block | 84 | +0.484 [+0.11, +0.90] | +0.409 | +0.433 (46) | 48 |
| Liquidity sweep | 385 | +0.125 [−0.06, +0.31] | +0.089 | −0.084 (224) | 41 |
| FVG fill | 287 | +0.139 [−0.09, +0.38] | −0.081 | −0.152 (161) | 39 |
| Breakout pullback | 71 | −0.166 [−0.56, +0.28] | −0.472 | −0.344 (40) | 32 |
| Wyckoff accumulation | 5 | (too few) | | (0) | |
| All six | 1,444 | +0.224 [+0.12, +0.33] | +0.075 | −0.036 (788) | 40 |

Most armed setups never become trades. The usual reason is that R:R to the nearest real resistance is below the minimum: 5,715 of 8,229 BOS retests were rejected that way.

### Net R by year (number of fills in brackets)

| Setup | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| BOS retest | +0.77 (57) | +0.57 (107) | −0.70 (44) | +1.33 (87) | +0.10 (157) | −0.32 (74) | +0.20 (86) |
| Order block | +1.05 (11) | −0.06 (11) | −0.57 (3) | +0.89 (13) | +0.52 (28) | +1.15 (5) | −0.03 (13) |
| Liquidity sweep | +0.69 (41) | +0.57 (50) | −0.14 (42) | +0.58 (28) | −0.25 (80) | +0.04 (83) | −0.04 (61) |
| FVG fill | +0.85 (27) | +0.08 (28) | −0.61 (34) | +1.63 (37) | −0.11 (46) | −0.18 (60) | −0.16 (55) |
| Breakout pullback | −0.68 (5) | −0.57 (9) | −1.11 (5) | +1.34 (12) | −0.10 (16) | −0.75 (11) | −0.29 (13) |

## Reading the results

- **Order block** is the strongest: positive outside 2023 and in 2024–26. But it has only 84 trades, 46 of them in 2024–26.
- **BOS retest** is positive overall and outside 2023, and about zero in 2024–26.
- **Liquidity sweep** is weakly positive overall and slightly negative in 2024–26.
- **FVG fill** is negative both outside 2023 and in 2024–26. Its overall average is carried by 2023 and 2020.
- **Breakout pullback** is negative in every cut.
- **Wyckoff accumulation** rarely passes the risk limit (614 of 1,029 armed setups rejected as stop too far), so there is no evidence either way.

None of this changes anything live. Demoting FVG fill and breakout pullback to display-only (shadow) would use the existing per-setup switches (`SURGE_SETUP_V2_FVG_FILL`, `SURGE_SETUP_V2_BO_PULLBACK`). That is the owner's decision.

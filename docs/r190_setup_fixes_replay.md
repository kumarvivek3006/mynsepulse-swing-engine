# R-190: the eight setup fixes, built and replayed (25 Dec 2026)

**Owner, 25 Dec 16:56 IST:** "Approved", to building the R-188 / R-189 fixes for all eight setups behind switches and running one replay so he can decide setup by setup.

## 1. What was built (all OFF: `SURGE_SETUP_FIX` unset = every setup byte-identical to before)

`SURGE_SETUP_FIX` is a comma list of setup names, or `ALL`. `unified.fix_on(name)` reads it.

| Setup | Fix (module) |
|---|---|
| Shared step | `retest.py`, the pullback-and-turn step (see below) |
| Breakout pullback | `bo_pullback.evaluate_v3`: volume breakouts of a tight base read oldest first (`breakouts()`), no breakout-bar cap, then the shared step (pullback ≥ 1 ATR) |
| Breakout + FVG | `bo_fvg.evaluate_v2`: the shared step with the gap's 50 % fill as zone top, invalidation = min(gap bottom, pivot) − 0.5 ATR |
| BOS retest | `bos_retest.evaluate_v2`: the most recent swing high whose first close above came within the read window, then the shared step (any pullback depth) |
| Order block | `order_block.evaluate_v2`: the same block, first return within 20 bars, then a reversal inside / at the block closing ≥ the block low. Stop = min(block low, pullback low) − 0.5 ATR. Volume read on the displacement bars (≥ 1.5×) |
| Liquidity sweep | `liquidity_sweep.evaluate_v2`: the swept low must be a 40-day low or an equal low; reclaim within 3 bars; the structure shift (close above the last internal swing high before the sweep, within 5 sessions) is the setup bar; close above a rising 200-day average. Stop = sweep low − 0.5 ATR |
| Zone pullback | `pullback.supports(..., fix=True)`: the owner's set only (20 EMA, weekly and monthly Fib pivots, old breakout level); confluence = distinct families (`family()`) |
| Swing base breakout | `swing_family.NEAR_PIVOT_FIX` 0.97 (audit F1). Fill only on a daily close ≥ the buy-stop on ≥ 1.4× the 50-day volume, at that close (`watchlist_flow._advance_unified`; `poll` leaves these rows to the close) |
| Wyckoff | `wyckoff_acc.range_v2` / `evaluate_v2`: textbook range, then the last point of support as the shared step with the creek. Range = decline ≥ 20 %, climax at the selling climax, AR = creek, ≥ 30 sessions, depth ≤ 35 %, spring or secondary test, SOS through the creek on ≥ 1.5×. Stop = LPS low − 0.5 ATR; T1 = creek + range height (projection) |

**The shared step (`retest.run`):**
- **Zone:** from the level − 0.5 ATR (a close below kills the structure) up to the higher of the level and the rising 20 EMA, + 0.25 ATR.
- **Pullback:** at least `min_pull_atr` off the post-break high.
- **New high:** a ≥ 1 ATR dip that missed the zone, followed by a close above the high, is a new structure (owner, 25 Dec).
- **Turn:** a reversal bar within 5 sessions of the touch: engulfing, hammer, morning star, piercing line, strong close, or a two-bar reversal.
- **Levels:** entry = reversal high + 0.25 %; stop = the lowest low from touch to turn − 0.5 ATR.
- Forming rows carry `rt_zone` / `rt_low` for `projection._zone`.

**Tests:**
- `test_unified`: 175/175 (4d R-190, 26 checks: each retest state, each fixed setup, projection, the end-of-day volume fill, the switch).
- `test_setup_v2`: 354/354, golden hash unchanged.
- `test_surge_live`: 26/26.
- Smoke run with `ALL` over 20 real symbols × 7 years: no exception, every forming row projected, every armed row entry > stop.

## 2. A replay-harness flaw found and fixed: earlier replays overstated the base breakout and the zone pullback

**The difference:**
- **Live:** `watchlist_flow.handle` starts a setup's cooldown only when a row passes the levels and the chase rule and is stored ARMED.
- **Every replay since R-177:** started it on any detector ARMED, including rows the levels or the chase rule then rejected.

**The effect:** after a rejected arm, the replay skipped 10–30 sessions of signals the live engine takes. For the base breakout, a stock 3–5 % under the pivot arms, is rejected as chase, and (live) arms again days later within 3 %. The replay suppressed those.

**Corrected run:** `research_21dec/r190c_all_setups_replay_live_cooldown.py`, cooldown as live. Old harness for comparison: `r190_all_setups_replay.py`.

| Setup (current rules) | Old harness | Live cooldown | 2024–26, live cooldown |
|---|---|---|---|
| Swing base breakout | +0.473 (188) | **+0.198 (379)** | **−0.098 (190)** |
| Zone pullback v2 | +0.300 (403) | **+0.192 (637)** | **−0.139 (325)** |
| BOS retest | +0.326 (612) | +0.283 (761) | −0.005 (392) |
| Order block | +0.484 (84) | +0.476 (91) | +0.413 (49) |
| Liquidity sweep | +0.125 (385) | +0.135 (407) | −0.102 (239) |
| Breakout pullback | −0.166 (71) | −0.180 (72) | −0.344 (40) |

The live record should be read against the corrected column. The base breakout and the zone pullback are negative in 2024–26 under their current rules.

## 3. Results: current vs fixed, live cooldown (net R per trade after 0.5 % cost; fills in brackets)

| Setup | Current | Fixed | Ex-2023 (cur / fix) | 2024–26 (cur / fix) | Total R (cur / fix) | Total ex-2023 | Total 2024–26 |
|---|---|---|---|---|---|---|---|
| BOS retest | +0.283 (761) | **+0.316 (548)** | +0.118 / **+0.200** | −0.005 / **+0.053** | +215.6 / +173.2 | +76.9 / **+96.0** | −1.8 / **+15.2** |
| Breakout + FVG | +0.368 (9) | +0.979 (9) | +0.368 / +0.716 | −0.478 / −0.338 | +3.3 / +8.8 | +3.3 / +5.7 | −1.9 / −1.4 |
| Base breakout, F1 only (arm within 3 %) | +0.198 (379) | +0.198 (379) | identical | identical | identical | | |
| Base breakout + volume at the close (built) | +0.198 (379) | +0.107 (140) | −0.046 / −0.092 | −0.098 / −0.065 | +74.9 / +15.0 | −13.6 / −10.2 | −18.6 / −5.0 |
| Base breakout + volume pace (not built; optimistic stand-in) | +0.198 (379) | **+0.305 (215)** | −0.046 / **+0.154** | −0.098 / **+0.128** | +74.9 / +65.6 | −13.6 / **+25.9** | −18.6 / **+14.1** |
| Order block | +0.476 (91) | +0.327 (147) | +0.386 / +0.129 | +0.413 / +0.096 | +43.3 / +48.0 | +29.7 / +15.5 | +20.2 / +7.9 |
| Zone pullback | +0.192 (637) | +0.158 (644) | +0.029 / −0.013 | −0.139 / −0.142 | +122.4 / +101.5 | +15.7 / −7.2 | −45.2 / −46.8 |
| Liquidity sweep | +0.135 (407) | no fills (211 armed) | | | +55.1 / 0 | | |
| Breakout pullback | −0.180 (72) | −0.242 (42) | −0.484 / −0.269 | −0.344 / −0.266 | −13.0 / −10.2 | −29.0 / −10.2 | −13.8 / −6.1 |
| Wyckoff | +0.705 (17) | −1.072 (1) | −0.133 / — | −0.850 (5) / — | +12.0 / −1.1 | | |

## 4. Reading

- **BOS retest:**
  - The fix is better per trade in every cut, and better in total outside 2023 (+96.0 vs +76.9R) and in 2024–26 (+15.2 vs −1.8R).
  - The whole-period total is lower (−42R) because it takes 213 fewer trades, the gap coming from 2020–2023 (mostly the 2023 boom).
  - **Recommend ON.**
- **Breakout + FVG:** no worse on any line, but 9 trades either way, so no evidence. It can go on: it uses the shared step, so the mechanics match the rest.
- **Swing base breakout:**
  - F1 changes no trade (filing only), as the audit said.
  - The built volume-at-the-close fill is worse (entering at the close gives up the breakout price): **stays off.**
  - A volume check at the moment of the breakout ("pace") is much better per trade and in recent totals. The replay version is optimistic, though: it knows the day's final volume when the buy-stop is touched.
  - The live equivalent is an intraday volume-pace check (today's volume against the 50-day average scaled by time of day). It is not built. **Recommend building it** and replaying it with the 15-minute store where it exists.
- **Order block:** the fix takes more trades of lower quality (2024–26 +0.096 vs +0.413). **Stays off.** The current order block is the best setup as it is.
- **Zone pullback:** the curated support set does slightly worse. **Stays off.** Even the current rules are negative in 2024–26 once the harness is fixed.
- **Liquidity sweep:**
  - The structure-shift entry leaves the stop under the sweep low far below the entry: 64 % are rejected as too wide and the rest fail R:R. **Stays off.**
  - The current sweep is negative in 2024–26.
- **Breakout pullback:** negative either way. The fix loses less outside 2023 and in 2024–26, but is still negative. **Retire candidate** (owner's call).
- **Wyckoff:** the textbook range appears once in 7 years in these 275 liquid stocks. The current detector's 17 trades are not a Wyckoff pattern (R-188). **Retire candidate, or watch-only** (owner's call).

**The honest lesson:**
- Making the patterns textbook-correct did not unlock a hidden edge. In 4 of 8 setups the textbook version did worse.
- Confirmed entries come later and higher, so risk widens and more signals fail the risk and R:R gates.
- Survivor-only data also flatters buying the first touch of a dip: the stocks that dipped and failed are not in the data.
- The two clear gains are BOS retest confirmation and breakout volume.
- The R:R-to-supply gate (72–87 % of every setup's armed rows) remains the single largest filter.

## 5. Live state

- Nothing switched. `SURGE_SETUP_FIX` is unset; the code is pushed with every fix off.
- R-187's `SURGE_BO_PULLBACK` / `SURGE_WYCKOFF_STOP` stay off and are superseded by these.

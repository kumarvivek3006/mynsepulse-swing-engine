# R-187: late-retest rules removed; breakout-pullback and Wyckoff fixes replayed (25 Dec 2026)

**Owner, 25 Dec 2026 04:10 IST:** "in that case, drop the new rules. let me know if you dont agree. Additionally, approved the fixes for breakout pullback and wyckoff."

## 1. Late-retest rules (R-185) removed

- The structure-based late retest (`SURGE_LATE_RETEST=v2`) replayed worse than the live rule (R-185: +0.295R vs +0.473R per trade, +80.5R vs +88.9R in total), so the owner dropped it.
- The code is removed, not left switched off. `swing_family.py` and `unified.py` are back to their R-183 text (`git checkout d331bf4`), and the R-185 tests (section 4b of `test_unified`) are deleted.
- `SURGE_LATE_RETEST` no longer exists; the variable was never set on Railway.
- The replay record stays: `docs/r186_levels_audit.md` section 4 and `research_21dec/r185_late_retest_replay.py`.

## 2. The two fixes (audit F2 and F4), both behind their own switch

| Switch | Off (live) | On | Module |
|---|---|---|---|
| `SURGE_BO_PULLBACK` | Breakouts read newest first (R-124) | `v2`: oldest first, like BO_FVG | `bo_pullback.evaluate` |
| `SURGE_WYCKOFF_STOP` | Stop = spring low − 1 ATR | `lps`: stop = last point of support (setup bar) low − 1 ATR; the forming row's probable stop follows | `wyckoff_acc.evaluate`, `projection._zone` |

- Both switches are read in `unified.py` (`bo_pullback_oldest_first`, `wyckoff_lps_stop`), so the setup modules stay pure (the `test_setup_v2` purity check).
- Off is byte-identical: the golden hash in `test_setup_v2` is unchanged, 353/353.
- Tests (`test_unified` 4c, 7 checks):
  - the textbook breakout pullback is the same both ways;
  - in a false-breakout case, off arms a "breakout" from a base that contains the real breakout bar (pivot 101.95); v2 finds the real breakout (pivot 100.5), whose retest has already happened, and arms nothing;
  - the Wyckoff stop is spring − 1 ATR when off and LPS low − 1 ATR under `lps`, with the same entry;
  - the forming Wyckoff row's probable stop follows the switch.

## 3. Replay (`research_21dec/r187_bopullback_wyckoff_replay.py`, `r187_report.py`)

**Harness:** the same as R-182.
- Stocks with a 20-day median traded value of at least ₹50 crore; live levels v2 (risk limit by horizon, R:R to supply).
- Chase rule; buy-stop validity per SPEC; a gap over 3 % means no entry; buy-stop fill.
- Ladder exit; 0.5 % cost; 2019–2026; survivor-only data.
- Off and new are run on the same bars.

| Setup | Version | Armed | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) | Total R | Median risk of fills |
|---|---|---|---|---|---|---|---|---|
| Breakout pullback | off (live) | 597 | 71 | −0.166 [−0.56, +0.28] | −0.472 | −0.344 (40) | −11.8 | 3.8 % |
| Breakout pullback | v2 (oldest first) | 597 | 72 | −0.209 [−0.61, +0.23] | −0.518 | −0.414 (41) | −15.0 | 3.8 % |
| Wyckoff | off (live) | 1,029 | 5 | +1.383 [−0.17, +3.09] | −1.045 | none (0) | +6.9 | 12.3 % |
| Wyckoff | lps stop | 1,029 | 73 | +0.012 [−0.38, +0.43] | −0.203 | −0.090 (40) | +0.9 | 6.2 % |

**Breakout pullback:**
- 585 of 597 armed signals are identical. In all 12 that differ, v2 arms the same structure one day earlier, on the real breakout's retest.
- Only two of the 12 change a trade:
  - ZYDUSLIFE fills a day earlier (+5.71R instead of +6.69R);
  - EXIDEIND fills on v2 and is stopped out on a gap (−2.25R) instead of not triggering.
- The −3.2R difference is these two trades, so it is noise. Under the owner's "no worse" rule v2 is still worse, so it stays off.
- **Separate finding:** the standalone breakout pullback loses in both versions (2024–26 −0.34R on 40 trades; 2023 is the only positive year).

**Wyckoff:**
- The tighter stop halves the risk (median armed risk 17.0 % → 6.3 %). Stop-too-far rejections drop from 60 % to 1 %, and fills rise from 5 to 73.
- The 68 extra trades average −0.11R, and the setup's total falls from +6.9R to +0.9R.
- Worse, so it stays off. The old stop's 5 trades are too few to call an edge either.

## 4. Live state after R-187

- No switch changed. `SURGE_BO_PULLBACK` and `SURGE_WYCKOFF_STOP` are unset (off).
- The breakout pullback and Wyckoff behave exactly as before.
- **Waiting for the owner:**
  - F1, base breakout arming within 3 % of the pivot: offered, not yet approved;
  - whether to switch the breakout-pullback correction on despite the two-trade difference;
  - whether to keep the standalone breakout pullback live given its record.

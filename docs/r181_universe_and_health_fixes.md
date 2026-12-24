# R-181: ₹20 crore universe replay and four health fixes (24 Dec 2026)

The owner approved this at 23:11 IST: "approved". It covers two things:
- Replaying a ₹20 crore liquidity floor inside the Nifty 500.
- Building four fixes: market-cap floor, daily trade-for-trade status, promoter-cut refinement, and two loss quarters.

Every fix ships switched off. Nothing goes live until the owner has seen this.

## 1. Universe floor replay: verdict, keep ₹50 crore

- **Data and harness:** csv_clean (512 symbols, 2019–2026, survivor-only). The harnesses are the live rules, unchanged:
  - base breakout: the R-177 harness;
  - support-zone pullback v2: the R-166 shipped variant.
  - Both use levels v2, the ladder exit and 0.5 % cost.
- **Liquidity measure:** the live one, the 20-day median traded value at the signal date.
- Scripts: `research_21dec/r181_liquidity_bands.py`, `research_21dec/r181_liquidity_rank.py`.

### Swing base breakout

| Band | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) | Win % |
|---|---|---|---|---|---|
| ≥ ₹50 cr (now) | 294 | +0.347 [+0.17, +0.55] | +0.076 | +0.001 (139) | 51 |
| ₹20–50 cr | 31 | −0.133 [−0.59, +0.41] | −0.282 | −0.444 (10) | 39 |
| ≥ ₹20 cr (proposed) | 325 | +0.301 [+0.13, +0.48] | +0.047 | −0.029 (149) | 50 |

### Support-zone pullback v2

| Band | Fills | Mean net R [95 % CI] | Ex-2023 | 2024–26 (n) | Win % |
|---|---|---|---|---|---|
| ≥ ₹50 cr (now) | 405 | +0.315 [+0.12, +0.52] | +0.179 | +0.130 (206) | 44 |
| ₹20–50 cr | 98 | +0.135 [−0.18, +0.49] | −0.079 | −0.001 (40) | 45 |
| ≥ ₹20 cr (proposed) | 503 | +0.280 [+0.10, +0.45] | +0.131 | +0.109 (246) | 44 |

### Robustness check by daily liquidity rank

This removes the growth of rupee turnover over 2019–2026. Top 275 stands for the ₹50 crore floor today; top 390 stands for the ₹20 crore floor.

| Setup | Top 275 | Top 390 | Ex-2023 (275 / 390) | 2024–26 (275 / 390) |
|---|---|---|---|---|
| Base breakout | +0.315 (317) | +0.313 (341) | +0.068 / +0.044 | +0.001 / −0.037 |
| Zone pullback | +0.324 (469) | +0.333 (569) | +0.186 / +0.157 | +0.136 / +0.126 |

The lower floor adds about 10–25 % more trades of lower quality. It is worse without 2023 and in 2024–26 for both setups.

**Verdict.** By the owner's rule (switch only if it is no worse), the floor stays at ₹50 crore (about 275 stocks).

## 2. The four fixes (switched off)

### `SURGE_MCAP_FLOOR_CR` (default 0 = off): minimum market cap

**How market cap is computed** (`watchlist_flow.market_caps`):
- Shares = profit / basic EPS of each of the latest four NSE quarterly filings (|EPS| ≥ 0.1).
- Market cap = shares × the raw close at the quarter end × the adjusted return since then. Using the adjusted return means a later split or bonus does not distort it.
- The result is the median over those quarters.
- A stock whose market cap cannot be computed stays in the universe (it is a Nifty 500 member).

**Dry run on today's 269 stocks:**
- 255 have a market cap.
- Median ₹77,000 crore.
- ₹5,000 crore floor removes 0.
- ₹10,000 crore floor removes 3: ZEEL ₹5,685 cr, INOXWIND ₹7,903 cr, SAMMAANCAP ₹9,644 cr.
- ₹20,000 crore floor removes 28.
- No figure for 14: ANTHEM, BBOX, CGCL, HDFCLIFE, HINDZINC, ICICIGI, LICI, MCX, MTARTECH, NATIONALUM, PATANJALI, PTCIL, SBILIFE, TDPOWERSYS. These are mostly insurers (no NSE results filings stored) or companies with no usable quarter.

### `SURGE_SERIES_DAILY` (default off): trade-for-trade status from today's NSE bhavcopy

- The 18:45 IST fundamentals job stores each symbol's series in `surge_symbol_series`.
- The check uses that series when it is under 7 days old, else the monthly symbols list.
- A truncated file (fewer than 500 symbols) fails loudly and stores nothing.

**Found today, comparing the monthly list with November's bhavcopy:**
- MTARTECH trades in EQ again but the list still says BE, so it is wrongly blocked now.
- HFCL trades in BE but the list says EQ, so it is wrongly allowed now.

### `SURGE_PROMOTER_CUT` (default off; `v2`): promoter-holding cut (> 2 points)

A cut is excused in two cases:
1. **Minimum public shareholding:** promoters held more than 75 % before the drop.
2. **Dilution:** the promoters' own share count did not fall.
   - Share count = total shares from profit / EPS, on today's basis across splits and bonuses.
   - The total-share growth must be plausible (more than 0 % and up to 30 %).

**Dry run on the 15 cuts blocked today:**
- **Excused (1):** LICI (96.5 → 90.0, minimum public shareholding).
- **Real promoter selling by the share counts:** COCHINSHIP, GLAND, HINDCOPPER, NHPC, PREMIERENE, PTCIL, RKFORGE, RRKABEL, WELCORP, WELSPUNLIV.
- **Mixed dilution plus sale, still flagged:** NETWEB and STLTECH.
- **Not excused for lack of data:**
  - ANTHEM: no share counts;
  - CPPLUS: an implausible +77 % share-count jump in the filings data.
- **Government stake sales below 75 %** (COCHINSHIP, HINDCOPPER, NHPC) are not excused yet. Telling government promoters apart needs the promoter names in the SHP filings. The SHP parser was rebuilt on 24 Dec (R-170) and is verified at 04:45 IST on 25 Dec; this follows after that.

### `SURGE_HEALTH_TWO_LOSS` (default off): two loss quarters

- **Rule:** the last two quarters were both losses while the four-quarter total is positive.
- **Data:** the quarterly results table, else the NSE filings.
- A four-quarter loss-maker stays under the distress rules: a loss alone never blocks.
- **Dry run today:** 1 stock, IDEA, which is already blocked for negative net worth. So no new block today.

## 3. Tests

- `test_unified`: 133/133 with switches off; 140/140 with v2 / v2 / unified / health v2.
- `test_setup_v2`: 324/324.
- Golden suite: 46/46.

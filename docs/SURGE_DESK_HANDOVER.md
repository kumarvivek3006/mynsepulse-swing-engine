# Surge Desk: handover (as of 29 Dec 2026, about 15:50 IST)

This is the single reference for the Surge Desk. The platform-wide record stays in `PROJECT_HANDOVER.md` (decisions R-152 to R-163, deploy log, switch inventory); this file explains the Surge Desk end to end. The Swing Desk is not described here, except where Surge reads from it. **The Swing Desk is unchanged and keeps operating as it is** (owner, 23 Dec 23:01 IST).

## 1. What the Surge Desk is today

The owner's order (23 Dec 23:00 IST, R-163): combine everything from the Swing Desk into the Surge Desk, then remediate every finding of the three reviews on Surge only.
- `claude/review_swing_to_surge_23dec.md`
- `claude/edge_gap_review_23dec.md`
- `claude/levels_and_decision_tree_audit_23dec.md`

The result is the **unified Surge engine**, switch `SURGE_UNIFIED=on` (set 23 Dec 23:23 IST). It has two candidate families and one decision process:

| Family | Source | Setup id |
|---|---|---|
| Swing structures | Base breakouts found from price on every universe stock (R-177, `SURGE_UNIVERSE=unified`); the Swing Desk's nightly report only lends horizon and layer scores. With the switch off: the Swing report's candidates only | `SW_BASE_BREAKOUT` |
| Setups | The setup detectors on every stock with at least ₹50 crore daily traded value (R-177; off = the 250 most liquid) | `BOS_RETEST`, `ORDER_BLOCK`, `LIQUIDITY_SWEEP`, `PULLBACK`, `BO_PULLBACK`, `BO_FVG` (R-184, breakout + FVG pullback), `WYCKOFF_ACC`; `FVG_FILL` retired 25 Dec (no new signals; open rows still managed) |

**Display only.** The engine never places an order. Position sizing is the user's (owner, 23 Dec 22:20 IST), so every card has `size_r = None`.

**Honest status.**
- No part of this engine has a proven selection edge. R-151 measured the seven setups at −0.10R against matched stocks (3,582 trades). The Swing Desk's own selection matched random stocks in R-117.
- What the remediations do is make every level honest and structural, make exits follow the measured evidence, and measure the forward result against matched stocks (the edge meter, Section 9).
- The forward record from 24 Dec onward is the verdict. Nothing earns a weight or a size change before 30 closed trades per group.

## 2. Data flow

```
19:30 IST  Swing Desk report (surge_report.py, unchanged)  ->  engine_settings['surge_report']
18:45 IST  Upstox fundamentals collector (surge_setup_v2/upstox_fundamentals.py)  ->  surge_setup_v2_fundamentals
08:40 / 13:10 / 18:40 IST  NSE corporate announcements (corp_announcements.py, live: blocks + tilts)  ->  corp_announcements
19:50 IST + 10 min after every start: the Surge daily scan (surge_setup_v2/watchlist_flow.daily_scan)
    1. advance open rows through new bars (fills, gap guard, ladder exits, fill-day stop)
    2. universe = every stock with 20-day traded value >= Rs 50 crore (R-177, SURGE_UNIVERSE=unified; off = top 250 >= Rs 10 crore); quarantined symbols excluded
    3. per symbol context: regime, Weinstein stage, weekly trend, RS percentile, sector strength, fundamentals (Upstox / quarterly),
       red flags, distress-only health block (R-174), announcement blocks / tilts (R-175), results / board-meeting block, ASM / GSM list, falling 200-day, SUE decile, the Swing layer scores
    4. setups family: 7 detectors -> FORMING / ARMED -> structural levels -> three-tier decision
    5. Swing family: every universe stock (R-177; off = every near / medium Swing row) -> base from swing points -> FORMING / ARMED / LATE -> levels -> decision
    6. weak third flagged; cards built (Swing Desk card shape + the unified fields)
    7. edge meter: matched controls for new fills, marks for all
09:15-15:30 IST every 15 minutes: the trigger poll (watchlist_flow.poll): LTP vs buy-stop, gap guard, 15-minute confirmation -> FIRED
GET /jobs/surge-setups-v2?view=...  ->  nse-spark Surge pages (one shared payload build per 300 s and after every scan / poll, gzip; one slice per page)
```

## 3. Code map (engine repo `kumarvivek3006/mynsepulse-swing-engine`)

| File | What it does |
|---|---|
| `surge_setup_v2/unified.py` | Switch `SURGE_UNIFIED`; structural levels (`structural_levels`, `levels`); base detection (`find_base`); the three-tier tree (`tier0`, `core`, `tilts`, `composite`, `decide`); weak third; SUE deciles |
| `surge_setup_v2/swing_family.py` | Reads the Swing report; builds `SW_BASE_BREAKOUT` candidates (`candidate`, `finish`) |
| `surge_setup_v2/exits.py` | The trailing ladder, time stop, fill-day stop, net R, the card's exit text (one definition) |
| `surge_setup_v2/edge_meter.py` | Matched controls, marks, the performance summary |
| `surge_setup_v2/watchlist_flow.py` | Tables, the daily scan, the overnight advance (`_advance_unified`), the poll (`poll`, `last_closed_15m`) |
| `surge_setup_v2/orchestrator.py` | The seven setups per symbol; `_unified_armed` routes armed setups through the tree |
| `surge_setup_v2/projection.py` | Probable levels for FORMING setups (structure-only under unified) |
| `surge_setup_v2/card_row.py` | Card rows in the Swing Desk's shapes; `unified()` adds the tree, levels basis, exit text, conviction |
| `surge_setup_v2/report_integration.py` | Switches and modes (the Swing family joins under unified), jobs, payload, view slices (incl. `performance`) |
| `surge_setup_v2/pivot_detector.py` | 5-5 / 3-3 pivots, non-repainting; equal highs count under unified |
| `surge_setup_v2/{bos_retest, order_block, liquidity_sweep, fvg_fill, pullback, bo_pullback, wyckoff_acc}.py` | The seven detectors (order block needs a break of structure under unified) |
| `corp_announcements.py` | NSE announcements collector + interpreter; `assess` / `for_symbols` give the blocks and tilts (R-175) |
| `surge_routes.py` | `GET /jobs/surge-setups-v2?view=desk\|open\|forming\|skipped\|activity\|health\|performance`, `POST /jobs/surge-setups-v2/scan` |
| `bulk_block.py` | Waits for the shared NSE lock instead of skipping silently |

**Site repo `kumarvivek3006/nse-spark`:**
- `src/surge/surge-shell.tsx`: shell mirroring the Swing Desk.
- `src/surge/pages.tsx`: every page, the decision section, the levels strip, Performance.
- `src/surge/setups-v2.ts`: normaliser.
- `src/lib/surge/setups-v2.{server,functions}.ts`: reads, per-page views, error reasons.
- `src/routes/_authenticated/surge.*.tsx`: routes.

**Tables (schema `swing`, self-creating, RLS on):**
- `surge_setup_v2_signals`
- `surge_setup_v2_state` (new columns `rung`, `max_r`, `net_r`, `ltf_pending`)
- `surge_pivots_v2`
- `surge_setup_v2_heartbeat`
- `surge_setup_v2_fundamentals`
- `surge_edge_meter`
- `corp_announcements`

## 4. The decision tree (both families)

**Tier 0: hard gates.** Any one fails the row; nothing compensates.

| Gate | Rule |
|---|---|
| Liquidity | 20-day traded value >= Rs 10 crore |
| Surveillance | On the ASM / GSM list in the last 7 days (the Swing Desk's own feed, `ctx.data.surveillance`) |
| Event | Results within 5 sessions, or a board meeting within 3 (`events_calendar`) |
| Downtrend | Stage 4, or close below a falling 200-day average |
| Red flags (confirmed data only) | Pledge > 10 %; promoter holding down > 2 points in two quarters; earnings down 2 quarters with D/E > 1.5; weak ROCE with leverage in a strong sector; corporate action within 30 days |
| Earnings | SUE bottom tenth (latest filing within 60 sessions) |
| Structure too far | Risk to the structural stop over 10 % (<= 60-session horizon), 12 % (<= 130), 15 % (longer): `SURGE_U_MAX_RISK_*` |
| Chase | Entry more than 3 % above the last close |

**Tier 1: core, at least 3 of 4 must pass.**
- **Trend:** Stage 2 or a weekly uptrend. Stage 1 or 2 is allowed for Wyckoff and the liquidity sweep.
- **Relative strength:** percentile >= 70.
- **Setup quality:** a confirming candle or close quality, holding above invalidation. For the Swing family: base <= 35 % deep and tightening or volume dry-up <= 0.8.
- **Volume:** the setup's own volume check. For the Swing family: breakout volume >= 1.5× or, for an intact base, dry-up <= 0.9.

**Tier 2: tilts.** These move conviction and never reject. The total is capped at ±15.

| Tilt | Points |
|---|---|
| Regime open / closed | +3 / −3 (owner: regime is a tilt) |
| Sector in the top half | +3 |
| SUE top tenth | +5 |
| Fundamentals quality / weak | +3 / −2 |
| Smart money (Swing layer) >= 60 | +2 |
| Confirming candle | +2 |
| No resistance within 1R | +2 |
| RSI outside 50–75 | −2, plus a warning (owner: RSI is a warning) |

**Where it runs (R-164).** The tree runs on every armed and forming row of both families. A Tier-0 failure on a forming row moves it to Skipped.

**Swing Desk state of each row** (`surge_row.desk_state`, R-164):

| State | Rule |
|---|---|
| armed | ARMED |
| late | Swing-family LATE |
| watchlist (Core Watchlist) | Tier 0 passed, core >= 3 of 4 (a FORMING setup row: trend AND relative strength, since its quality and volume are judged on the setup bar that has not formed; R-165), not WEAK, within 5 % of the trigger |
| watch_only (0R watch-only) | Every other forming row, including a forming / late row whose probable levels fail the risk or R:R rule (R-168); the card says why, and "Breakout watch: wait for a close above the 52-week high X" when the 52-week high blocked an uptrending pullback |
| skipped | REJECTED |

The Surge Trade Desk uses the Swing Desk's own canonical desk and chips, so a signal appears only under those sub-categories.

**Added 24 Dec 2026 (R-173..R-177):**
- **Hard blocks added (Tier 0):**
  - financial distress (`SURGE_HEALTH`): negative net worth; a loss with debt / equity above 1.0; a loss with two years of negative operating cash flow; lenders with a loss or net NPA above 3 %; trade-for-trade or inactive; no financial data at all. A loss alone does not block.
  - severe announcements in the last 7 days (`CORP_ANN=live`): insolvency / liquidation, default, SEBI restraint or trading suspension, fraud / forensic audit, auditor resignation, rating to D.
- **Tilt added:** announcements of the last 14 days, one per category, capped at ±5.
- **One universe** (`SURGE_UNIVERSE=unified`): every stock with at least ₹50 crore of daily traded value goes through all 8 setups, the base breakout included (found from price).
- **Trigger** (`SURGE_POLL_DAY_HIGH`): a buy-stop fills when the day's high reached it.

**Conviction** = the R-123 STRICT composite plus tilts, on a 0–100 scale.
- **Weights:** near: RS 52.5 / price action 47.5. Medium: RS 55.6 / price action 32.5 / accumulation 11.9. Long: RS 27.2 / technical 40.1 / price action 32.8.
- **Inputs:** the Swing Desk's layer scores when the symbol is in the Swing report. Otherwise the RS percentile and a price-action proxy (weekly up, rising 50 / 200 averages, above the 20 EMA).
- **Card tier:** A >= 70, B >= 55, else C.
- **WEAK:** the bottom third of the day's armed + forming rows. The flag is shown on the card; the row is never removed.

## 5. The two families

### Swing structures (`SW_BASE_BREAKOUT`)

**Source.** Every near and medium Swing row (ready, watchlist, background), once per symbol, near first. The row brings its layer scores, tier, thesis and triage.

**Base.** From the latest confirmed swing high (equal highs count):

| Base state | Rule |
|---|---|
| Intact | No close above the pivot since it formed, >= 10 sessions, <= 35 % deep |
| Broken | The first close above the pivot came within the last 5 sessions |
| Neither | "no valid base" (75 of 190 on 23 Dec: mid-trend names, or breakouts older than 5 sessions) |

**Entry.**

| Situation | Result |
|---|---|
| Intact base, close within 5 % of the pivot | ARMED: buy-stop at pivot + 0.25 %, valid 5 sessions |
| Intact base, further than 5 % | FORMING with probable levels |
| Broken base, today's high + 0.25 % within 3 % of the pivot | ARMED |
| Broken base, further above | LATE: FORMING, "wait for a retest of pivot − 0.5 ATR to pivot" (no entry above it) |

**Stop.** The base's last contraction low (the last 3-3 internal swing low inside the base) − 1.25 ATR. That is a 0.25 structure buffer plus the validated 1.0 ATR (R-94).

**Horizon.** Near 40 sessions; medium 130.

### Breakout + FVG pullback (`BO_FVG`, R-184, owner 25 Dec 02:29 IST)

The owner's combination of the breakout pullback and the FVG fill (the standalone FVG fill is retired; the standalone breakout pullback stays):
1. A tight base (15–40 sessions, ≤ 20 % deep, ≤ 3 ATR range, volume dry-up) breaks out: the first close above the pivot, volume ≥ 1.5×, close in the top quarter, within the last 15 sessions (breakouts read oldest first).
2. The breakout leg leaves a strict 3-bar bullish fair-value gap; its strong middle bar (body ≥ 1 ATR, close in the top quarter) is the breakout bar or the next one.
3. Price fills at least half of the gap with no close below min(gap bottom, pivot) − 0.5 ATR.
4. On the fill bar or the next, a continuation bar closes strong (top 30 %, engulfing or hammer): ARMED, buy-stop above it + 0.25 %, 15-minute confirmation.
- Stop: min(gap bottom, pivot) − 0.5 ATR. T1: measured move (pivot + base height); supply gates R:R as for every setup. Time stop 120 sessions.
- Forming: "a pullback into the breakout gap a–b (50 % fill at x) holding above y"; the card shows the gap as the zone.
- Replay (R-184, the shipped module): 131 signals in 7 years, 9 fills with the close fill, +0.37R [−0.72, +1.72], 2024–26 −0.48 on 4: rare, no evidence either way.
- Live from 25 Dec 03:39 IST (push ff2168f). First scan (03:52 IST): 3 forming (BELRISE, BSE, ENGINERSIN), 1 skipped (ANANDRATHI, earnings bottom tenth); FVG fill retired with 0 new rows.

### Setups

The seven detectors are as specified in `docs/SETUP_V2_ARCHITECTURE.md`. Unified changes:
- Equal-high pivots count.
- An order block needs its impulse to break the prior swing high.
- Gates and promoters are replaced by the tree.
- Sizing is removed.
- The stops are each setup's own structure − 0.5 ATR (spring − 1.0 ATR for Wyckoff).

**Pullback, support-zone version (R-165, `SURGE_PULLBACK_ZONE=on`, `pullback.evaluate_zone`).** The owner's two cases (24 Dec 00:47 IST): a pullback that turns near, not on, the 20 EMA; and a turn at a support such as a Fib pivot point with a reversal candle.
- Trend and advance: unchanged (20 > 50 > 200 rising, advance of at least 8 % or 3 ATR from a real swing low).
- Supports (point in time): the 20 EMA, the 50-day average, the 38.2 / 50 / 61.8 % retracements of the advance, the **weekly and monthly** Fibonacci pivot points P, S1, S2 of the previous completed week / month (P = (H + L + C) / 3, S1 = P − 0.382 × range, S2 = P − 0.618 × range), the old breakout level.
- In the zone: the reversal bar's low (or the bar before) within 0.5 ATR of a support, the close at or above it − 0.5 ATR; pullback at least 1 ATR off the high and at most 78.6 % of the advance.
- A reversal pattern is required: hammer, bullish engulfing, piercing line, morning star, inside-bar break, strong bullish close.
- Entry: buy-stop above the reversal bar's high (the next strong candle confirms). Stop: the lower of the reversal low and the support, − 0.5 ATR.
- Two or more supports in the zone: a +2 conviction tilt. RSI reset and volume dry-up stay as checks.
- **Replay before live (R-165, csv_clean, 512 symbols, Dec 2019 - Dec 2026, survivor-only, same fills / levels v2 / ladder exit / 0.5 % cost, no regime or core filter on either):**

  | Version | Fills | Mean net R [95 % CI] | Win % |
  |---|---|---|---|
  | Exact 20-EMA touch (old) | 682 | −0.006 [−0.149, +0.142] | 37 |
  | Support zone (new) | 422 | **+0.229 [+0.045, +0.419]** | 43 |

  Without 2023: old −0.085, zone +0.005. 2024-26: old −0.208 [−0.387, −0.015], zone +0.017. Top 1 % trimmed: zone +0.207. 396 of the 422 zone trades are trades the old rule never took. The zone version is no worse in any cut, so it went live; it is not proof of an edge. Script `/home/claude/r165/replay.py` (session workspace); the live record decides.

**R-166 (`SURGE_PULLBACK_ZONE=v2`, live 24 Dec 2026), from the owner's ETERNAL chart:**
- Supports also include the prior week / month Fib pivot **S3, R1, R2, R3** (in an uptrend the prior period's R levels are support; ETERNAL held monthly R2 393.70 on 22 Dec).
- **Touched and held:** the reversal low within ± 0.5 ATR of the level and the close above it; the card names the level nearest the low.
- **Rejection candle** (lower wick ≥ 1.5× body and ≥ 40 % of the range, close in the upper half) counts, but needs the next candle to close above its high; entry above that confirming candle. A textbook reversal (hammer, engulfing, piercing, morning star, inside-bar break, strong close) is still entered on its own break.
- Replay (same data as R-165): R-165 +0.229R (n 422; 2024-26 +0.017); shipped v2 **+0.302R [+0.15, +0.46]** (n 613; ex-2023 +0.135; 2024-26 +0.069). Entering a rejection candle on its own break was +0.332R over 7 years but −0.149R in 2024-26, so it was not shipped.

**States.**
- FORMING → ARMED → FIRED → CLOSED, or ARMED → EXPIRED / INVALIDATED. REJECTED is a scan-day state.
- Page mapping:
  - FIRED today: Trade Desk "READY TO ENTER".
  - ARMED: "ARMED WATCHLIST".
  - FORMING: Forming & Probable.
  - REJECTED and INVALIDATED: Skipped & Flags.
  - FIRED: Open Trades.
  - CLOSED: My Trades and Performance.

## 6. Levels: no manufactured number

- **Entry:** a buy-stop at the setup bar's high, or the base pivot, + 0.25 %.
- **Stop:** structure minus a buffer (Section 5). Never an ATR cap. Structure too far is a Tier-0 rejection.
- **Targets** (`unified.levels`):
  - **Sources:** confirmed swing highs, the 52-week high, and the setup's own structural target (the measured move of a real base or leg, a prior swing high).
  - **T1** = the first such level above the entry (at least 0.25 ATR above).
  - **T2** = the next one at least 0.5R above T1. Failing that, the 1.272 extension of the setup's own swing leg.
  - **Nothing above:** "open air: no structural level above, trail only". T1 and R:R are not applicable and the card says "Open air: trail only".
  - There is no R-multiple floor anywhere.
- **R:R minimum:** 1.5 (1.0 for the liquidity sweep and FVG fill), applied to a structural T1 only.
- **R-165 targets (`SURGE_U_TARGETS=v2`, live from 24 Dec 2026):** the owner asked how a trending stock at its all-time high can be caught if a close target rejects it.
  - **Supply vs projection.** Supply is a confirmed swing high or the 52-week high, where sellers stood. A projection is the measured move of a real base (`unified.find_base`, for every setup now) or an extension. Labels containing "measured move" or "extension" are projections.
  - **Only supply gates R:R.** T1 = the first supply level; the R:R minimum applies to it.
  - **Open air (no supply above):** T1 = the nearest projection, labelled "projection (reference)", R:R shown for information, never a rejection. T2 = the next projection 0.5R above it, else the 1.272 extension. With no projection either: trail only.
  - **Supply above:** T2 = the next supply or projection at least 0.5R above T1, else the 1.272 extension.
  - **The run is never capped:** the exit is the ladder in every case (Section 8).
  - Example: URBANCO 23 Dec, buy-stop 208.52 under its all-time high 208.90 (too close to count), base 3-17 Dec (pivot 201.09, low 184.27): T1 217.91 projection, R:R 0.49 reference, stays armed.
  - Open-air trades are a separate group on the Performance page ("targets / open air" vs "supply above").
- **R-203 structural targets (`SURGE_U_ORGANIC=on`, live 29 Dec 2026; `docs/r203_structural_targets.md`).** Owner: targets must come from price action, technicals and the setup's structure, never manufactured. R is not used to place or space a target.
  - Real supply above: T1, and still the only R:R gate.
  - Otherwise the setup's own measured move: base height, or the first leg projected from the pullback low (60 %, 100 %, 161.8 %). Beyond those: the top of the rising channel, monthly pivots R1-R3.
  - Levels within 0.5 ATR are one zone. No leg or pullback = nothing projected.
  - The evening and boot scan fill blank targets on open rows and, once the final target is reached, roll to the next level (`watchlist_flow.refresh_targets`; log `SURGE|SETUPV2|TARGETS`).
  - Reference only: price does not reliably turn at these levels. Stops and exits unchanged.
- **Probable levels (FORMING), owner's request:** the same rules applied to the setup bar the setup is waiting for. For the setups, that bar is assumed to form at the zone with a 0.75 ATR range; for the Swing family, the buy-stop is at the pivot. They are labelled "Probable levels (not an entry yet)". They are never stored as an entry and never arm anything.

## 7. Triggering

**Poll.** Every 5 minutes, 09:15–15:30 IST (`SURGE_POLL_MINUTES`, R-197; 15 before 28 Dec). LTP at or above the buy-stop, or (R-173, `SURGE_POLL_DAY_HIGH=on`) today's high at or above it, leads to:
- **Gap open more than 3 % above the buy-stop:** EXPIRED ("not an entry"). Audit X1.
- **BOS retest, order block, FVG fill, liquidity sweep:** fire only when a completed 15-minute bar closes at or above the buy-stop (R-173: the first such bar today, not only the latest). The fill is that close, taken from Upstox intraday candles. Until then the row is flagged `ltf_pending`. Audit R4.
- **R-202 (29 Dec): the 15-minute confirmation now reads 15-minute candles.** From 23 to 29 Dec it was given one daily bar, so these setups could never fire intraday (ENGINERSIN). The poll logs `ltf_wait` (best 15-minute close so far); `LTF_NO_BARS` (ERROR) means candles are missing. From 15:30 to 16:00 the poll re-checks only these confirmations.
- **The others** (Swing base breakout, pullback, breakout pullback, Wyckoff): the validated buy-stop fill.

**End of day** (missed polls):
- The same gap guard applies.
- Smart-money setups need a daily close at or above the buy-stop.
- The others fill on the high.

**Fill-day stop.** A fill bar closing below the stop exits at that close. Audit F4.

## 8. Exits (`exits.py`; the card text is generated from the same code)

- **No partial exit.** T1 and T2 are reference levels (R-135: half at 1.5R cost 0.165R a trade).
- **Rungs.** A rung is reached when a bar's high touches it. The new stop applies from the next bar and never loosens.

| Rung | New stop |
|---|---|
| +2R | Entry + 0.5R |
| +3R | The higher of the last swing low and the 20 EMA |
| +5R | 10 EMA |
| +10R | 5 EMA |
| +20R | 30-week average |

- **Stop hit:** a gap open below the stop exits at the open; otherwise the stop price.
- **Time stop:** at the horizon, only for a trade that never reached +2R and closes below +1R.
- **R values:** gross R and net R (0.5 % round-trip cost) are both stored.

## 9. Edge meter and the Performance page

- **Controls.** Every fired trade gets 3 matched stocks at its fill date: same sector, nearest ATR %, >= Rs 10 crore. Each control buys at the fill-day close and exits on the trade's exit date (or today while open). Its return is expressed in the trade's R and costed the same way.
- **The difference.** Difference = trade net R − mean control net R.
- **Performance page:** groups (all / family / setup) with open, closed, trade net R, matched net R, difference and closed win %, plus the trade list.
- **Verdict rule:** no verdict under 30 closed trades in a group.
- **Table:** `surge_edge_meter`.

## 10. Earnings and announcements

- **SUE.** From `sue_quarterly` (`sue_flag = 'ok'`), point-in-time decile against the filings of the previous 120 days (>= 400 references; the `sue_desk.pit_deciles` rule). The latest filing within 60 sessions counts. D10 is a +5 tilt and a card tag; D1 is a Tier-0 avoid. 189 symbols were scored on 23 Dec.
- **Announcements** (`CORP_ANN=live`, R-175, owner 24 Dec 18:36 IST). NSE `/api/corporate-announcements`, last 3 days, three times a day.
  - **Interpreter:** keyword categories with a polarity (order win, buyback, pledge created / released, promoter buy / sell, management exit, rating up / down, regulatory action, insolvency, fund raise, and so on).
  - **Hard block (Tier 0), 7 days:** insolvency / liquidation (CIRP), default on debt, SEBI restraint / debarment / trading suspension, fraud / forensic audit, statutory auditor resignation, rating to D.
  - **Tilt, 14 days, one per category, capped ±5:** order win +2, capacity +2, promoter buy +3, pledge released +1, rating upgrade +2, buyback +2; management exit −2, litigation −2, regulatory order −2 (mostly routine GST / tax orders, so never a block), pledge created −3, promoter sell −3, rating downgrade −3, disruption −2, fund raise −1.
  - **At switch-on (24 Dec):** 6 symbols blocked, all CIRP filings (AGSTRA, AURIGROW, BILVYAPAR, DPSCLTD, GTLINFRA, SHRENIK); 155 tilted.
  - The Performance page groups trades with announcements in their conviction separately.

## 10a. Financial-health block (R-174, R-179: `SURGE_HEALTH=v2`, distress-only)

Owner (24 Dec 18:28 / 18:36 IST): never trade a stock that is financially unhealthy or at risk of regulatory restriction, liquidation or bankruptcy; distress-only, so funded loss-makers and turnarounds stay tradable.

| Block (Tier 0 red flag) | Rule (last four quarters, `fundamentals_quarterly` / Upstox) |
|---|---|
| `negative_net_worth` | Net worth below zero |
| `distress_loss_with_debt` | Four-quarter loss AND debt / equity above 1.0 |
| `distress_loss_and_cash_burn` | Loss AND operating cash flow negative two years running |
| `lender_loss`, `lender_net_npa_over_3` | Banks / NBFCs: a loss, or net NPA above 3 % |
| `trade_for_trade_or_inactive` | Series not EQ (BE, BZ ...) or inactive |
| `health_no_data` | No profit, net worth or leverage figure at all: health cannot be verified, so no trade |

**First live scan (24 Dec 20:56 IST, boot scan after the push of 3c048cc):** universe 270, 0 new armed, 166 forming, 271 rejected; desk: Core Watchlist 5 symbols, 0R watch-only 108, Skipped 211; no Traceback. Health blocks: no data 16, negative net worth 2 (GMRAIRPORT, IDEA), loss and cash burn 2 (OLAELEC, SWIGGY), loss with debt 1 (INDIGO), lender loss 1 (SAMMAANCAP), trade-for-trade 2 (MTARTECH, STLTECH: series BE). Announcements: 213 symbols read, 0 blocked (the 6 CIRP filers are below the ₹50 crore universe floor). URBANCO stays armed.

**R-179 better rule (`SURGE_HEALTH=v2`, owner 24 Dec 22:02 IST: "make sure such good companies are not excluded because of the rule").** The first live scan refused 16 healthy companies as "no data" only because the quarterly-results table and the Upstox statements were empty for them. Before a stock counts as "cannot be verified", v2 now reads, in this order (the first source that has the figure wins, so no existing distress finding is ever overridden):
1. `swing.fundamentals_quarterly` and the Upstox statements (as R-174);
2. the NSE XBRL quarterly filings already stored (`swing.results_fin`): profit = the sum of the latest four quarters' PAT (consolidated preferred, at least two quarters, filed on or before the scan date), net worth = the latest equity, D/E = borrowings / equity of that filing;
3. the Upstox key ratios: ROE (else P/E) for the sign of the profit, P/B for the sign of net worth, net NPA for lenders.

Only a stock with no figure from any source stays blocked as no data. The distress rules are unchanged: they still need a loss together with debt, cash burn, negative net worth or a lender's bad loans. The Upstox collector also refetches a statement as standalone when the consolidated one comes back empty (companies without subsidiaries, some banks / insurers).
Check on the 16 before switching: all 16 profitable with positive net worth (14 from the filings, ICICIGI and SBILIFE from ROE / P/B), so none is blocked under v2.
Live (push a15e257 at 22:21 IST, boot scan 22:34 IST): health_no_data 0 (was 16); the other health blocks unchanged (GMRAIRPORT, IDEA, OLAELEC, SWIGGY, INDIGO, SAMMAANCAP, MTARTECH, STLTECH). The 16 are now judged on their charts: 12 skipped as Stage 4 / falling 200-day, NETWEB by the older promoter-holding-cut flag, ENRIN, KARURVYSYA and LGEINDIA forming (0R watch-only). Universe 270, 0 new armed, 171 forming, 266 rejected, no Traceback.

A loss alone does not block. At approval 9 of 206 desk stocks had a four-quarter loss (ATHERENERG, COHANCE, CROMPTON, INDIGO, MEESHO, PPLPHARMA, SWIGGY, TMPV, URBANCO); they trade unless one of the rules above applies.

## 11. The Surge pages (nse-spark)

- **Frame (owner, 23 Dec 23:34 IST):** the shell mirrors the Swing Desk — the same sidebar and logo block, market clock with a live dot, sticky blurred header with title and subtitle, a refresh button with "Last refreshed", the mobile header icon and NSE Pulse shortcut, and a 5-column mobile bottom bar.
- **Pages:** Trade Desk, Today's Activity, Open Trades, Forming & Probable, Skipped & Flags, My Trades, Performance, Daily Log, Detectors, Health.
- **Trade Desk (R-164):** the Swing Desk's canonical desk, with the same chips (All, Active, Fires today, Ready, Core Watchlist, 0R watch-only, Skipped, Actionable A/B), horizon tabs and one card per symbol.
- **Card details (R-164):** the structure type, decision tree, levels' basis and exit rule are in the card's expandable details list.
- **Desk switch (R-164):** NSE Pulse / Swing Desk / Surge Desk shows on phones.
- **Cards:**
  - Every card is the Swing Desk's own card component (unchanged), fed with the Swing-shaped row.
  - Beneath it, forming / rejected / open-air cards show the levels strip.
  - Every card has an expandable **Structure & decision** section. Closed, it shows chips: family, Tier 0, core k of 4, conviction, WEAK, earnings tag, LATE. Opened, it shows what the structure type is, this stock's structure, the basis of the stop and targets, the exit rule, the core checks, any Tier-0 failures, the tilts and the warnings.
- **Reads:**
  - Each page reads only its own view.
  - A failed read shows its reason and keeps the earlier rows; "not wired" appears only on a 404 or with no engine settings.
  - The engine builds the payload once per 5 minutes (`SV2_CACHE_SECONDS`, R-176) and again straight after every scan and poll; responses are gzip-compressed (`HTTP_GZIP`).
  - Live prices (R-171): `/jobs/surge-live?desk=surge` quotes every desk symbol (Surge-only ones included).
  - Card front names the setup (R-182, owner 25 Dec 00:11-00:23 IST): every Surge row carries `setup_id`, `setup_label`, `ema20`; a support-zone pullback also carries `support_levels` (each support touched, name and level), `support_range` (those levels ± 0.5 ATR) and `reversal`. The card's line reads e.g. "Pullback · held monthly Fib pivot R2 ₹393.70 · zone ₹388–₹399 · 20 EMA ₹401 · hammer · buy-stop ₹411.73" ("Pullback to 20 EMA ₹x + …" only when the 20 EMA was a support touched); forming: "Pullback forming · nearest support … · 20 EMA … · waiting for a reversal candle in ₹a–₹b"; every other setup: "<setup name> · <the usual line>"; trade cards: "<setup name> · Active …". Under the line, "Also: Order block (forming · medium), …" lists the symbol's other non-skipped setups, which the one-card-per-symbol desk otherwise hides (`desk.surgeDeskInput`, `card-labels.surgeWhy / otherSetupsLine`). Swing rows carry none of these fields, so the Swing Desk is unchanged.
  - Forming cards show the probable wait zone (R-172): "Zone a–b", "To zone", "Not armed yet: waiting for price to come back into …".

## 12. Switches (Railway, scanner service)

| Switch | Value now | Meaning / rollback |
|---|---|---|
| `SURGE_UNIFIED` | **on** | The unified engine; `off` returns to setup v2 exactly as before |
| `SURGE_SETUP_V2_ENGINE` | live_ui | Master for the setups and the Swing family |
| `SURGE_SETUP_V2_UI` | on | The Surge pages show rows |
| `SURGE_SETUP_V2_SWING` | (unset: follows the master) | Per-family override for the Swing family |
| `SURGE_SETUP_V2_{BOS_RETEST,...,WYCKOFF,BO_FVG}` | (unset); **FVG_FILL = retired** (R-184) | Per-setup overrides: off / shadow / live_ui / retired (no new signals, open rows still managed and shown) |
| `SURGE_U_MAX_RISK_NEAR/MEDIUM/LONG` | (unset: 10 / 12 / 15) | Tier-0 structural risk limits |
| `CORP_ANN` | **live** (R-175) | Announcements block and tilt; `shadow` = collect only; `off` stops it |
| `SURGE_HEALTH` | **v2** (R-179) | Distress-only health block reading quarterly results, Upstox statements, NSE filings and key ratios; `on` = R-174 (quarterly results and Upstox statements only); `off` = no health block |
| `SURGE_POLL_DAY_HIGH` | **on** (R-173) | Fill when the day's high reached the buy-stop; `off` = LTP at the check only |
| `SURGE_UNIVERSE` / `SURGE_UNIVERSE_FLOOR_CR` | **unified** / **50** (R-177) | One universe for all 8 setups; `off` = top 250 + Swing report candidates |
| `SV2_CACHE_SECONDS` / `HTTP_GZIP` | (unset: 300 / on) (R-176) | Page cache and compression; `60` / `off` = before |
| `SURGE_MAX_SYMBOLS` | (unset) (R-171) | Cap on the live-price symbol list |
| `SURGE_MCAP_FLOOR_CR` | **5000** (R-181, on 25 Dec) | Minimum market cap; known caps only, unknown stays in |
| `SURGE_SERIES_DAILY` | **on** (R-181, 25 Dec) | Trade-for-trade status from today's NSE bhavcopy instead of the monthly list |
| `SURGE_PROMOTER_CUT` | **v2** (R-181, 25 Dec) | Promoter-cut flag excuses minimum-public-shareholding sales and dilution |
| `SURGE_HEALTH_TWO_LOSS` | **on** (R-181, 25 Dec) | Block two back-to-back loss quarters inside a positive four-quarter total |
| `SURGE_BO_PULLBACK` | (unset: off; `v2`) (R-187) | Breakout pullback reads breakouts oldest first (audit F2). Replayed −0.209R vs −0.166R, total −15.0R vs −11.8R (two trades differ): stays off |
| `SURGE_WYCKOFF_STOP` | (unset: off; `lps`) (R-187) | Wyckoff stop under the last point of support − 1 ATR (audit F4). 73 fills at +0.01R vs 5 at +1.38R; total +0.9R vs +6.9R: stays off |
| `SURGE_SETUP_FIX` | **`BOS_RETEST,BO_FVG,SW_BASE_BREAKOUT`** (R-191 / R-194, 26 Dec; SW_BASE_BREAKOUT = the R-192 volume-pace fill, arm within 3 %; unset = every setup as before; a comma list of setup names, or `ALL`) (R-190) | The R-188 / R-189 fixes, one switch per setup name. Replay with the live cooldown (`docs/r190_setup_fixes_replay.md`): BOS retest better per trade in every cut; Breakout + FVG no worse (9 trades); base breakout close-and-volume fill, order block, zone pullback, liquidity sweep, breakout pullback and Wyckoff fixes worse. Nothing set |
| `SURGE_SETUP_V2_BO_PULLBACK` | **`watch_only`** (R-191, 26 Dec) | New mode: the breakout pullback is detected and shown as a 0R watch-only card with the note "off the trade desk"; an armed candidate becomes FORMING with its would-be levels and is never stored ARMED, so it cannot fire (`watchlist_flow.watch_convert`) |
| `SURGE_SETUP_V2_WYCKOFF` | **`watch_only`** (R-195, 26 Dec) | Wyckoff accumulation shown as a 0R watch-only card, never armed: none of the method's claimed edge sources (relative strength, market context, cause length, absorption, secondary tests, sign-of-strength volume) shows an edge on liquid NSE stocks 2019–2026 (`docs/r195_wyckoff_edge_research.md`) |
| `SURGE_POLL_MINUTES` | **`5`** (R-197, 28 Dec, owner) | How often the armed rows are checked 09:15–15:30 IST (5, 10 or 15; unset = 15). The fill rules are unchanged: a pullback / base breakout fires when the price or the day's high reaches the buy-stop; BOS retest, order block, liquidity sweep and Breakout + FVG wait for a completed 15-minute close at or above it, and the card then says "Touched buy-stop ₹x · fires on a 15-minute close at or above it" |
| `SURGE_U_ORGANIC` | **`on`** (R-203, 29 Dec, owner) | Open-air targets from the setup's own structure (Section 6); needs `SURGE_U_TARGETS=v2`; `off` = the R-165 targets exactly |
| `R196_TF_STUDY` | **off** (ran once 26 Dec 13:11–14:24 IST, R-196) | One-off: Upstox hourly candles 2022 on for 277 liquid symbols; the unified detectors and exit ladder run on 1-hour and 4-hour bars with a 5-day hard exit; log only (`r196_timeframes.py`) |
| `R192_PACE_REPLAY` | **off** (ran once 26 Dec 10:20 IST, R-192) | One-off: fetch 15-minute candles for the 622 base-breakout signals and log when the live volume-pace fill (`watchlist_flow.bb_pace_fill`: price at or above the buy-stop within 3 %, today's volume so far ≥ 1.4× the 50-day average scaled by the time-of-day curve) would have filled. Log only |
| ~~`SURGE_LATE_RETEST`~~ | removed (R-187) | The R-185 structure-based late retest replayed worse; the owner dropped it 25 Dec 04:10 IST and the code is gone |
| `SURGE_U_TARGETS` | **v2** (R-165) | Projections are reference targets, only supply gates R:R; `off` = R-163 levels exactly |
| `SURGE_PULLBACK_ZONE` | **v2** (R-166) | The support-zone pullback; `on` = R-165 as first shipped; `off` = the exact 20-EMA touch exactly |
| `UPSTOX_ANALYTICS_TOKEN` | set by the owner | Never read, logged or asked for |

**Rollback:** set `SURGE_UNIFIED=off`. This is one variable; Railway redeploys and the setup v2 behaviour returns byte for byte. The Swing Desk is unaffected either way.

## 13. Tests

**Engine:**
- `python3 test_r192_pace.py`: 16/16 (R-192: the volume-pace fill and the validation job).
- `python -m surge_setup_v2.tests.test_unified`: 211/211 with the live switches, 204/204 with them off (R-203); earlier 180/180 (R-191: watch_only mode, 5 checks); earlier 175/175 (R-190: 4d, 26 checks of the shared retest step and every fix); earlier 149/149 (R-187: the R-185 tests removed, 4c R-187 added); earlier 147/147 with the switches off (R-185); 154/154 with every switch on; earlier 133/133 (R-181); 140/140 with v2 / v2 / unified / health v2 (earlier: 118/118 off; 125/125 with v2 / v2 / unified, health v2 (and with health on), day high on, announcements live.
- `python -m surge_setup_v2.tests.test_setup_v2`: 354/354 (R-190: the purity check covers retest.py; golden hash unchanged); earlier 353/353 (R-187: unchanged, golden hash too; R-184: the BO_FVG textbook case added).
- `python3 test_surge_live.py`: 26/26 (R-187).
- Golden `python3 test_surge_v3_whole.py`: 46/46, hash `fa3684fb…ab703` unchanged.

Postgres-backed parts use the throwaway database (`host=/tmp/pg port=5544 dbname=suetest user=postgres`).

**Site:** `npx vitest run`: 2,875 passed; `tsc` clean; build OK.

## 14. Daily checks (runbook)

1. **19:30 IST:** the Swing report runs, unchanged.
2. **19:50 IST:** look for `SURGE|SETUPV2|SUMMARY` in the Railway logs. Check `swing_candidates` (about 190), `sue_scored`, `by_setup`, `armed_by_family`, and `edge_meter`.
3. **09:15–15:30 IST:** look for `SURGE|SETUPV2|POLL` every 15 minutes, and `SURGE|SETUPV2|FIRED` lines.
4. **Announcements:** look for `CORPANN|SUMMARY` at 08:40 / 13:10 / 18:40 IST. On `CORPANN|ERROR`, the feed shape changed.
5. **Data:** `select max(trade_date) from swing.ohlcv_daily` should equal the last session by 19:00 IST. The catch-up (`POSTCLOSE_CATCHUP`) repairs a missed 18:30 load.
6. **Push windows:**
   - No engine push 09:10–15:45 on trading days.
   - Avoid 18:25–18:45 (postclose), 19:00, 19:25–19:55 (report and scan), the XBRL slots (:45, 21:45–02:45), the bhav slots (20:35, 21:20, 22:20, 23:20), results_fin (03:15 / 04:15 / 05:15) and the pledge parser (04:45 / 05:45).

## 15. Open items

| # | Item | Status |
|---|---|---|
| 1 | The first forward data | Starts 24 Dec; no verdict before 30 closed trades per group |
| 2 | 75 of 190 Swing candidates have no fresh base | By design (mid-trend or stale breakouts); pullbacks in strong trends are covered by the PULLBACK setup. Review after two weeks of data |
| 3 | Conviction for symbols outside the Swing report uses proxies | Can reach 100 with all tilts; tiers mean less there. The Swing layer scores cover about 190 symbols |
| 4 | Pledge parser (SHP XBRL) | R-170 rebuilt it (0 figures in 1,596 files on 24 Dec); first verification at 04:45 IST 25 Dec. Until then every pledge check is "no data" (never confirmed) |
| 5 | Announcements in signals | Done: live 24 Dec (R-175) |
| 6 | Survivor-free highs / lows in the bhav archive | Not done (database space, free plan 500 MB) |
| 7 | Upstox fundamentals into the Swing Desk's Layer 3 | Not done: the Swing Desk stays as it is |
| 8 | 15-minute store for research | Off (R-124); the poll reads intraday candles live for the armed names only |
| 10 | Forming Swing-family rows more than 5 % under the pivot | Not polled intraday; they arm at the evening scan |
| 11 | Weak 2024–26 record in every replay | See Section 17: a market-regime effect, magnified by survivor-only data flattering 2019–23; measured live on the Performance page |
| 12 | 16 universe stocks blocked as `health_no_data` | Fixed by R-179 (`SURGE_HEALTH=v2`): verified from the NSE filings / key ratios; all 16 pass |
| 13 | No market-cap floor (owner, 24 Dec 22:53 IST: "That's critical"). R-181 built it (`SURGE_MCAP_FLOOR_CR`, off): see `docs/r181_universe_and_health_fixes.md` | The universe is liquidity-only (>= ₹50 crore a day). `symbols.market_cap_cr` is empty for all 269. Rough estimate from stored data (P/E × four-quarter profit, else P/B × book): median ₹75,600 crore, 10th percentile ₹18,400 crore, 3 below ₹10,000 crore. A floor needs a market-cap source first (proposal: NSE issued shares × close, daily); waits for the owner's floor |
| 14 | Exclusions are recomputed every scan (none is sticky) | But two inputs refresh slowly: series / active status (`symbols`, first Saturday of the month: a stock moved back from BE to EQ can stay blocked up to a month) and quarterly results / shareholding (Fridays in results months; the XBRL filings nightly) |
| 15 | The promoter-cut flag (> 2 points in the last three shareholding filings) cannot tell selling from dilution or a government sale to meet minimum public shareholding | 24 Dec: 15 stocks blocked, e.g. LICI 96.5 → 90.0, COCHINSHIP 67.9 → 63.3, HINDCOPPER 66.1 → 60.1, NHPC 67.4 → 61.4, CPPLUS / ANTHEM from 74.7 (post-IPO), GLAND 51.8 → 45.8. Needs promoter share counts (SHP XBRL) to separate selling from dilution; the window counts filings, not quarters (off-cycle filings shorten it) |
| 16 | Health checks not covered | Interest coverage (a profitable company that cannot pay its interest), the trend of the last two quarters inside a positive four-quarter total, auditor qualifications (`auditor_flag` always null; only an auditor resignation announcement blocks), lenders' capital adequacy / gross NPA, insurers' solvency ratio, one-off gains inside PAT, staleness of the Upstox ratios used as fallback, pledge (parser verification 25 Dec 04:45 IST) |
| 17 | R-181 replay: a ₹20 crore floor is worse than ₹50 crore for both setups (ex-2023 and 2024–26), so the floor stays ₹50 crore; `docs/r181_universe_and_health_fixes.md`. Universe size (owner, 24 Dec 23:04 IST: "why we have fixed 269 stocks ... Shouldnt universe be larger") | Not a fixed number: the base list is the Nifty 500 constituents (`UNIVERSE=nifty500`, `ingest.sync_universe`, monthly; 531 active symbols carry prices), then the 20-day median traded value >= ₹50 crore (R-177) -> 275 today (270 after missing / quarantined bars). Counts by floor today: ₹100 cr 190, ₹50 cr 275, ₹25 cr 361, ₹20 cr 388, ₹10 cr 475, ₹5 cr 513. The ₹50 crore line came from the R-177 replay (₹10-50 crore band: 44 fills, ex-2023 −0.17R, 2024-26 −0.48R on 13): thin evidence. Nothing outside the Nifty 500 has price data, so it cannot be scanned at all |
| 20 | R-183 (`docs/r183_bofvg_and_late_retest.md`) | The FVG + breakout-pullback combination is not a candidate (9–15 trades in 7 years, no evidence, 2024–26 negative). Late base-breakout retests keep the original breakout's stop (POONAWALLA ₹468.78, 12.2 %), so the live rule almost never trades them (1 fill in 2,042 retests); entering above the retest bar with the stop under its low − 0.5 ATR replayed +0.19R (ex-2023 +0.07, 2024–26 +0.12, 143 fills). Building it needs a late-retest arming step and a ~15-session retest window; switch off until the owner decides |
| 21 | R-186 levels audit (`docs/r186_levels_audit.md`) | F1 base breakout 3–5 % below the pivot armed then rejected as chase (fix NEAR_PIVOT 0.97): offered, waits for the owner. F2 / F4 built and replayed by R-187 (`docs/r187_bopullback_wyckoff_fixes.md`): both worse, both off. F5 R:R to first supply (by design); F6 pivot confirmation lag; F7 order-block stops widest |
| 22 | Standalone breakout pullback loses in every replay (R-182 / R-187: −0.17R, 2024–26 −0.34R on 40; only 2023 positive) | The owner kept it live (25 Dec 02:29 IST); his call whether to retire it |
| 23 | Replay harness cooldown (found by R-190) | Every replay since R-177 started the per-setup cooldown on any detector ARMED; live starts it only for a row stored ARMED (after levels and chase). With the live cooldown: base breakout +0.198R (2024–26 −0.098), not +0.473; zone pullback +0.192R (2024–26 −0.139), not +0.300. Read the live record against the corrected numbers; future replays use `research_21dec/r190c_all_setups_replay_live_cooldown.py` |
| 27 | 30 Dec (owner) | R-206: desk prices refresh every 30 s in market hours, also behind another window, and show their age. R-207: a FORMING card reads FORMING / not armed, its trigger marked as an estimate (PHOENIXLTD). R-208 (research): firing a BOS retest at the estimated trigger +0.02R (804 trades) vs +0.32R (548) for the live rule; rule kept |
| 26 | 29 Dec (owner) | R-200: a missing 50-day average volume is computed at the poll (DIVISLAB). R-202: 15-minute candles (ENGINERSIN). R-203: structural targets. R-204: a fired card's Entry stays the original buy-stop, the fill is named beneath. R-205: the site never shares an engine read between visitors ("the engine could not be reached") |
| 25 | R-194 items 2 and 3 (owner, 26 Dec 12:34 IST) | Wyckoff edge research done (`docs/r195_wyckoff_edge_research.md`): no edge in any of the method's five claimed sources; long causes and springs do worse; the one positive tilt (sign-of-strength volume ≥ 2.5×) is 2023 only. Wyckoff set to watch-only (R-195). 1-hour / 4-hour timeframe study done (R-196, `docs/r196_timeframes.md`): at realistic cost no setup has a positive net edge on 1-hour or 4-hour bars that holds outside 2023 and in 2024–26 (9,154 trades, 2022–26); daily beats both; no short-timeframe desk recommended |
| 24 | R-190 decisions (owner, 26 Dec 09:56 IST) | Done: BOS_RETEST and BO_FVG fixes on; breakout pullback watch-only; Wyckoff stays live as is; other fixes off. Base breakout volume-pace fill built (R-192, off) and validated on 15-minute data (`docs/r192_volume_pace_validation.md`: +0.255R vs +0.219R per trade, 2024–26 −0.035 vs −0.085; the skipped breakouts averaged −0.117R): switched ON 26 Dec 12:34 IST (R-194). 200 EMA support-and-accumulation study done (`docs/r193_ema200_support_study.md`): no edge, not tradable under the live rules, not recommended |
| 19 | The six other setups, replayed under the current rules (R-182, `docs/r182_six_setups_replay.md`; absolute net R, ex-2023 / 2024–26) | BOS retest +0.33 (+0.16 / +0.03, 612 fills); order block +0.48 (+0.41 / +0.43, 84); liquidity sweep +0.13 (+0.09 / −0.08, 385); FVG fill +0.14 (−0.08 / −0.15, 287); breakout pullback −0.17 (−0.47 / −0.34, 71); Wyckoff 5 fills. FVG fill and breakout pullback are candidates for shadow (owner's call) |
| 18 | Fixed by R-182 (setup name, pullback support line, other setups on the card). The setup name was not on the card front (owner, 25 Dec 00:11 IST: "do not see any mention of other set ups besides pullback and breakout") | All 8 setups are live (modes all live_ui) and run through the same tree: 25 Dec 00:16 IST scan by setup (forming / rejected): BOS retest 13 / 18, order block 31 / 6, liquidity sweep 3 / 12, FVG fill 24 / 11, pullback 32 / 9, breakout pullback 1 / 0, Wyckoff 2 / 6, base breakout 65 / 204; armed: URBANCO is an FVG fill, ETERNAL a pullback, DIVISLAB a base breakout. But the Swing card's front line (`card-labels.setupWhy`) speaks only the Swing vocabulary ("Breakout", "Pullback to 20EMA", "Armed · x % below pivot", "Setting up"), the setup name sits only in the thesis inside the details, and the canonical desk shows one row per symbol and horizon (`desk-canonical` best row), so a symbol's other setups are hidden. The six setups other than the base breakout and the zone pullback have not been replayed under the current rules (R-151 measured the class at −0.10R vs matched before the remediations) |
| 9 | The wider-stop evidence for the seven setups | The setups keep their own −0.5 ATR buffer; only the Swing family uses the validated −1.25 ATR |

## 16. Decisions behind this desk (owner, 23 Dec 2026, IST)

- 29 Dec 10:41 IST (R-203): "Must not be a manufactured target/SL, should be basis price action, technicals, structure of the set up." 11:05 IST (R-204): the entry "should always be the levels signal have triggered originally". 11:28 IST: "yes, approved" (structural targets live after the close).
- 26 Dec 12:34 IST (R-194): "Switch on the breakout volume check. Wychoff not working is a concern, research more how it creates an edge and then take an appropriate action. Additionally, check if these structures work well on shorter timeframes(1 hour, 4 hours) for ultra short term trades like for intraday to 5 days."
- 26 Dec 09:56 IST (R-191): "1. Yes 2. Yes 3. Take the breakout pull black off and show them watch only. Leave Wyckoff on and run another query how it works when a stock in downtrend takes a support at either daily/weekly/monthly 200 ema and then accumulation starts for trend reversal towards upward direction forming a reversal pattern. 4. I agree"
- 25 Dec 16:38–16:56 IST (R-188 / R-189 / R-190): "Let’s do the same excercise for all the remaining structures and based on the outcome we will fix all in one go ... Remember these are winning set ups in stock markets, if not working there must be some flaw." then "Approved" (build all eight fixes behind switches, one replay, decide setup by setup).
- 25 Dec 04:10 IST (R-187): "in that case, drop the new rules. let me know if you dont agree. Additionally, approved the fixes for breakout pullback and wyckoff." (late-retest code removed; both fixes built behind switches and replayed: both worse, both off.)
- 25 Dec 02:29 IST (R-184 / R-185): "I approve for all three. Before you start, I want you to drop standalone FVG structure and combine it with Breakout Pullback. Also, keep one breakout pullback as standalone structure." (all three = switch on the R-181 fixes with the ₹5,000 crore floor; build and replay the structure-based late retest; full levels audit of every structure.)
- 25 Dec 00:23 IST (R-182): "that sounds like a plan. Before you start, pull back to 20 EMA and the support level/range will be better. do you agree?" (agreed: the card always shows the 20 EMA and the support actually held with its range; "Pullback to 20 EMA" only when the 20 EMA was that support).
- 24 Dec 23:11 IST (R-181): "approved" (replay a ₹20 crore floor; build the market-cap floor, daily trade-for-trade status, promoter-cut refinement and two-loss-quarters block, all off until the owner has seen the results).
- 24 Dec 22:02 IST (R-179): "Yes, you should make sure such good companies are not excluded because of the rule. If needed, implement a better rule which only excludes the ones which must be excluded not the healthy ones."
- 24 Dec 18:36 IST (R-173..R-177): "to my knowledge Distress - Only is an option to go with ... If agree, I approve all 4 along with Distress-only call." (day's-high trigger, lighter page, one universe replayed first, announcements as blocks and tilts, distress-only health block.) 03:57 IST: "drop it" (52-week-high breakout trigger, R-169: 2024–26 −0.11R).
- 24 Dec 00:53 IST (R-165): "Yes to all your questions. implement all of these including measured move change and make it live and then report it in daily EOD. Fib pivot points - both weekly and monthly."

- **17:13 / R-158:** the setups are a forward monitoring test, manual execution, live on Surge.
- **18:20:** Surge must differ from the Swing Desk; audit and fix gaps; use the Upstox financials.
- **18:42:** cards in the Swing Desk's format.
- **20:05 / R-162:** fix the "not wired" error; entry, target and stop on cards.
- **23:00 / R-163:** combine the Swing Desk into Surge; remediate everything on Surge only; the Swing Desk stays as is; live on 24 Dec.
- **23:0x answers:** regime is a tilt and RSI a warning; forming cards show probable levels; announcements are built and interpreted in shadow; go-live (push, switches, publish) approved.
- **23:34:** the Surge frame mirrors the Swing Desk, including mobile; the structure types sit inside the card, readable when expanded.
- **23:36:** a detailed Surge handover document (this file).

## 17. Why every replay is weaker in 2024–26 (owner's question, 24 Dec 19:02 IST)

Measured on the replay data itself (csv_clean, 512–539 stocks, rule-free: a "breakout" here is any close above the 20-day high while above the 200-day average):

| Half-year | Stocks above 200-day | Breakout 20-day return | Breakouts up > 3 % in 10 days | Breakouts down > 3 % in 10 days |
|---|---|---|---|---|
| 2023 H1 | 58 % | +4.4 % | 37 % | 20 % |
| 2023 H2 | 86 % | +5.3 % | 39 % | 23 % |
| 2024 H1 | 80 % | +4.7 % | 38 % | 28 % |
| 2024 H2 | 72 % | −0.4 % | 29 % | 35 % |
| 2025 H1 | 34 % | +1.5 % | 29 % | 34 % |
| 2025 H2 | 58 % | +0.3 % | 27 % | 29 % |
| 2026 H1 | 40 % | +1.2 % | 33 % | 34 % |
| 2026 H2 | 48 % | +0.3 % | 26 % | 27 % |

Yearly median stock return: 2021 +37.5 %, 2023 +42.3 %, 2024 +22.5 %, 2025 −1.2 %, 2026 −3.9 %.

1. **Mainly regime.** The break is at the September 2024 market peak: breakout follow-through fell by about a quarter and failures rose by half. That shows in raw prices before any rule of ours touches them. Breakouts still beat the average uptrend stock in 2024–26 (by +0.3 to +0.8 % over 20 days), but the absolute move is too small to pay a 1R stop plus 0.5 % cost.
2. **Data: survivor-only flatters the early years.** The replay universe is today's listed stocks; the ones that collapsed or delisted are missing, and today's large names were picked with hindsight. That bias is largest in 2019–21 (R-117) and shrinks toward today, so 2024–26 is the most honest window, not the broken one. R-115 showed the same direction on a survivor-free set.
3. **No sign of a data fault in recent years:** price jumps above 20 % in a day: 2019 41, 2020 77, 2024 17, 2025 9, 2026 9 (no adjustment glitches); stock counts rise steadily (389 → 539).
4. **2023 carries most averages.** It was the cleanest breakout year in the sample (fewest failures); any strategy averaged across 2019–26 leans on it, which is why "ex-2023" is reported.
5. **Small samples:** 2024–26 cells hold 100–150 trades; most intervals include zero.

Script: `research_21dec/r178_regime_check.py`.

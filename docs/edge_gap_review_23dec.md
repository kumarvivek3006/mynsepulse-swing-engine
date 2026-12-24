# Why the platform has no edge, and what to fix (consolidated review, 23 Dec 2026)

Review only: nothing has been changed. Position sizing is left out, as you asked. Every claim below points to a measurement already on file, or to the live code and database as they stand tonight.

## 1. The diagnosis

The research record is unusually clear. Six independent framings of the daily price-pattern class found that selected trades earn what comparable stocks bought the same day earn:
- factors (R-116);
- the linear score (R-117, R-123);
- single detectors (R-131);
- sequential gates (R-134, R-135);
- state × trigger (R-138);
- the seven setups (R-148, R-151).

That is what an institutional desk would expect. On liquid NSE names, daily OHLCV is the most widely mined information there is. A gross edge of 0.4–0.9 % per trade does not survive a 0.43–0.63 % round trip. The platform has no edge for four reasons, and a fifth stops it from knowing whether anything works:

1. It trades almost only on information everyone has.
2. The one source of information that does carry an edge here is not in any live desk.
3. The live ranking puts most of its weight on inputs that measure as noise or point the wrong way.
4. The exits cut off the large winners that pay for everything else.
5. Data pipes and measurement are partly broken, so it cannot tell whether anything works.

Each is set out below with its evidence and its fix.

## 2. Root causes, ranked by expected edge

### A. The proven edge is not in the product: earnings information (missing)

**Evidence.**
- **Top-tenth earnings surprise (SUE D10):** +3.0 % over matched stocks at 120 sessions, survivor-free, interval clear of zero (R-137). Recent half +3.76 % [+0.72, +7.42]; large caps +4.48 % [+0.23, +9.25] (R-150).
- **Bottom tenth:** trails by 2.84 % [−5.44, −0.35].
- **Price reaction to results** (top minus bottom tenth): +6.48 % at 120 sessions and +15.87 % at 250 sessions [+8.43, +24.89], all three seeds clear of zero. Long only it is weaker (+2.92 %), so most of its value is in avoidance.

These are the only results in the project that hold on survivor-free data in the recent half.

**Current state.** The SUE desk runs in shadow only (385 rows), and the price-reaction scanner in shadow (54 rows). Neither desk's card, ranking or filter reads either signal. The Swing Event-desk earnings tag is shadow too.

**Fix.** Make post-results information a first-class input on both desks, three ways:
1. A positive earnings-information tag: SUE D10, or a top-tenth results reaction, within the last 60 sessions.
2. An avoid flag: SUE D1, or a bottom-tenth results reaction.
3. An "earnings-led" view listing every stock that currently carries the positive tag, with its technical entry state shown as timing.

**Confidence:** highest in the project. Pre-register the forward measurement.

### B. The live Swing ranking is wired to noise (inaccurate)

**Evidence.**
- **Weights on noise:** the live near-horizon conviction puts 80 % of its weight on layers that showed no positive, stable predictive power or could not be tested yet (R-123), mostly regime 20 and sector 20. Relative strength and price action, the two layers that do predict, get 15 and 5.
- **Inverted inputs:** the Swing technical score is inverted on every horizon (long −0.045, t −3.3), because its curve penalises distance above the 200-day average. The accumulation score hurts near and long when present.
- **Better weights tested and parked:** out of sample, the derived weights improved the top-minus-bottom spread on all three horizons, with intervals clear of zero. The near composite went from +0.012 (indistinguishable from random) to +0.045 [+0.015, +0.076]. The monotone technical curve turns the technical score positive on all horizons (R-124). Both sit in shadow (`SURGE_REWORK=shadow`).
- **The avoidance rule inherits it:** the one validated live avoidance rule (bottom-third WEAK_CONVICTION, −0.114R) cuts on the near-random hand-set ranking.

**Fix.** Apply the derived ranking (relative strength + price action, technical_v2 where validated) to conviction, tiers and the bottom-third cut, after the pre-registered Step-3 replay. Regime and stage stay as context and gates, not ranking points.

**Confidence:** medium. The ranking gain is measured on forward returns within the pool. Whether it beats matched random on traded R is the Step-3 question, and R-135 warns that ranking within a setup cohort is weaker.

### C. Exits cut the right tail (inaccurate)

**Evidence.** R-135: taking profit at 1.5R and trailing the rest gave up 0.165R a trade [−0.253, −0.080]. Capping the runner at 2R / 3R / 5R gave up 0.28 / 0.24 / 0.20R. Wins rose only from 47 % to 50 %, because the losses are paid for by a few large winners.

**Current state.**
- **Surge:** sells half at T1 (often 1.5R), moves the stop to entry, trails only after T2, and closes every trade at the horizon, winners included.
- **Swing:** the tracked ladder is right (no partials; trail from +3R; time stop only on laggards). But the ladder text printed on the card differs from the tracked ladder on three rungs (known issue 13), and a manual trader follows the card.

**Fix.**
- One exit policy for both desks: the tracked Swing ladder, with T1 and T2 as reference levels only.
- The card text generated from the same code as the tracker.
- A time stop only on trades that never reached +2R.

**Confidence:** high on the direction (measured, intervals clear of zero).

### D. Signals are held for the wrong horizon (strategic mismatch)

**Evidence.**
- Predictive power rises with horizon: relative strength +0.039 near, +0.071 medium, +0.091 long; price action +0.025 / +0.025 / +0.081 (R-123).
- Earnings drift needs 60–120 sessions, and a −8 % stop removes most of it (R-150: −3 to −8 points in every tier).
- At 2–8 weeks, costs swallow the gross edge (R-116: momentum's 0.8 % gross spread nets to −0.07 %).

**Current state.** The product's centre of gravity is short-horizon technical triggers (the Swing near horizon, the Surge setups).

**Fix.**
- Let each signal's holding logic follow its measured half-life. Earnings-led and relative-strength-led trades get medium-horizon holds and stops wide enough not to cut the drift (or no hard stop, as in your R-149a SUE desk ruling).
- Technical setups decide when to enter, not what to own.

**Confidence:** medium-high. It follows directly from A, B and the cost results.

### E. Non-price data pipes are empty or broken (missing / inaccurate)

What a professional desk would use beyond price, and where each stands tonight:

| Information | State tonight | Consequence |
|---|---|---|
| **Promoter pledge** | `shareholding` has 10,279 rows and **0 with a pledge value**. The parser was switched on today and has not run yet (04:45 IST slot); its element names are unverified | Both pledge vetoes (Swing quality gate, Surge red flag) have never fired |
| **Bulk / block deals** | Collector on since 15:50, but tonight's 20:05 run skipped silently: the XBRL job held the shared lock from 19:56 to 20:11 IST, and the collector returns "skipped" with no log line. The table does not exist yet | History can only build forward, so every skipped day is lost for good |
| **News / corporate announcements** | `news` table exists with 0 rows; nothing writes or reads it. The position engine uses a gap + volume proxy for "catalyst" | Your objective names "latest news"; no desk has it |
| **Point-in-time fundamentals** | XBRL financials at about 14 % coverage (gate 50 %); `fundamentals_quarterly` has no filing date | Layer 3 (fundamentals) cannot be validated; the long horizon carries 35 % hand-set weight on it |
| **Upstox fundamentals** | The Surge collector stores raw bodies; the provisioned tables (`key_ratios`, `balance_sheet`, `cash_flow`, `company_profile`) are empty, and the Swing Layer 3 does not read Upstox | Two half-pipes for one dataset |
| **Exchange surveillance (ASM/GSM)** | Swing reads it; Surge hard-codes "no data" | Surge can arm a stock under surveillance |
| **Delivery %** | Collected since Sep 2023; smart-money weight 0 until a selection half exists (long IC +0.044) | Uniquely Indian data, effectively unused |
| **Insider (SEBI PIT) disclosures, F&O open interest and futures basis, MF holdings changes, index-inclusion events** | Not sourced | Untested here. These are the standard non-price inputs on Indian desks; each needs a pre-registered test before any weight |

**Fix.** These pipes come first:
1. Make collectors fail loudly and retry (no silent skip), and give the bulk/block job its own slot outside the XBRL lock.
2. Verify the pledge parser on its first real files.
3. Wire one news / announcements source (NSE corporate announcements, or Upstox if your token covers it) into the event tag.
4. Merge the two Upstox paths into one table both desks read.

**Confidence:** this is plumbing, not edge. But every non-price edge depends on it.

### F. The platform cannot measure its own edge (missing)

**Evidence and state.**
- **No matched-control forward record:** no desk measures its published picks against matched random stocks on net R going forward. Swing has 89 tracked trades (22 closed), Surge a forward record and SUE a shadow desk, all without matched controls and mostly gross.
- **The survivor-free archive cannot test exits:** it stored open and close but dropped highs and lows (`bhav_px`). No exit, stop or target rule can be tested without survivorship. Every technical verdict on file comes from today's 512 names.
- **No index-membership history:** point-in-time universes are impossible.

**Fix.**
1. One "edge meter" job: for every published pick on every desk, three matched random controls (same day, sector, volatility, liquidity), net of cost, tracked daily. Report by desk, signal and month.
2. Store highs and lows in the survivor-free archive going forward, and backfill when the database plan allows (the free plan's 500 MB limit is the constraint; see the storage plan).

**Confidence:** this is how any edge claim, positive or negative, becomes trustworthy.

## 3. What will not create an edge (stop spending effort here)

- More chart patterns, candles, indicators or gates. Pattern predictive power was +0.002 / +0.012 / +0.010 (R-124); every gate only cut the sample (R-148).
- Regime as a ranking input (a day constant), sector rotation as a selection factor (R-116), and confluence weighting, VSA defer and coiling (all failed).
- Seasonality and short-term reversal (R-116).

## 4. Recommended order

| # | Item | Root cause | Why now |
|---|---|---|---|
| 1 | Edge meter with matched controls, net R, all desks | F | Without it, nothing below can be judged |
| 2 | Earnings-information tag, avoid flag and earnings-led view (shadow, then live with a pre-registered rule) | A, D | The only proven edge |
| 3 | One exit policy (tracked ladder, no partials, laggard-only time stop; card text from the tracker) | C | Measured, intervals clear of zero |
| 4 | Collector reliability: bulk/block own slot, loud failures, pledge parser verification, Surge surveillance | E | Every day lost is lost for good |
| 5 | Step-3 replay, then the derived ranking for conviction, tiers and the bottom-third cut | B | Validated ranking gain; needs the traded-R check |
| 6 | News / announcements into the event tag; Upstox fundamentals merged; point-in-time fundamentals to 50 % | E | Objective requirement; feeds A |
| 7 | Highs and lows in the survivor-free archive | F | Enables honest exit tests |
| 8 | Pre-registered tests of insider buys, F&O open interest, MF holdings, index inclusion | E | New information, each tested before any weight |

All of it would be env-switchable, shadow first, handover updated in the same commit, and golden hash unchanged when off.

## 5. Decisions for you

1. Make earnings information (SUE plus the results reaction) the primary selection input, with technical setups used only for entry timing?
2. One exit policy across both desks (the tracked ladder, no partial at T1)?
3. Build the edge meter first, before anything else changes live?
4. Which new data sources to pursue (news / announcements, insider disclosures, F&O open interest, MF holdings)?

# Review: what the Surge Desk should take from the Swing Desk (23 Dec 2026, 22:xx IST)

Review only. Nothing has been changed. Every item below needs your go before it is built, and everything that could change a card goes in shadow first.

## 1. Bottom line

The research on file says the seven Surge setups have no selection edge of their own: R-151 measured −0.10R against matched stocks on 3,582 trades, with all seven setups negative. Nothing borrowed from the Swing Desk will turn the setups into an edge. What the evidence does support is narrower:

- **How a trade is managed after entry.** Measured effects exist here, and the Surge Desk is set up against them.
- **Earnings surprise (SUE).** This is the only selection signal in the project that beats matched stocks on survivor-free data in the recent half.
- **Avoiding the worst names,** rather than picking the best.

The review also found five wiring faults in the Surge code. Section 5 lists them.

## 2. What has measured evidence, and where it lives today

| Component | Evidence on file | Swing Desk | Surge Desk |
|---|---|---|---|
| Wider stop: the structural stop moved a further 1.0 ATR lower; size down instead of rejecting when risk exceeds the cap | +0.112R [+0.059, +0.171], both halves, every year 2020–2026 | Live (Trend rows) | No: setup low −0.5 ATR (Wyckoff −1.0 ATR), and over-wide risk is rejected |
| Let winners run: no partial exit at T1 | R-135: selling half at 1.5R and trailing the rest gave up 0.165R a trade [−0.253, −0.080]; capping the runner cost 0.20–0.28R | Trades ladder: no partials; stop to entry +0.5R at +2R, trail from +3R | No: half off at T1 (T1 is often 1.5R), stop to entry, trail only after T2 |
| Time stop only on laggards | Swing rule: close at the horizon only if the trade never reached +2R and is below +1R | Yes | No: every open trade is closed at the horizon, winners included |
| Intraday buy-stop entry | +0.13R over next-open entry (11 Dec study) | Yes | Yes (setup-bar high +0.25 %) |
| Earnings surprise, top tenth (SUE D10) | +3.0 % over matched at 120 sessions, survivor-free; recent half +3.76 % [+0.72, +7.42]. Large caps +4.48 % [+0.23, +9.25] | Shadow desk (`sue_desk`, 385 rows) | No |
| Earnings surprise, bottom tenth (avoid) | −2.84 % vs matched at 120 sessions [−5.44, −0.35] | Not used | No |
| A stop on SUE trades | R-150: a −8 % stop cut 3–8 points off the drift in every tier | SUE desk primary is no stop (R-149a) | n/a |
| Avoid the bottom third of a ranking | −0.114R [−0.209, −0.027] vs matched (selection half strong; confirmation half negative but not significant) | Live (WEAK_CONVICTION, near and medium) | No ranking exists |
| Ranking by relative strength + price action (IC-derived) | R-123: top-minus-bottom spread positive out of sample on all horizons; but R-135 found RS quarters inside a setup do not beat matched stocks | Research only (weights not applied) | Promoters add a flat +0.05 each |
| ASM / GSM surveillance exclusion | Risk control, not edge | Live (quality gate; table updated today) | **Not wired**: the flag is hard-coded "no data" |
| Data-quarantine of bad price history | Correctness | Live | Yes (universe skips quarantined names) |

## 3. Recommendations: bring these across (ranked by evidence)

**1. Trade management: use the Swing R-ladder instead of half-at-T1 (strongest evidence).** Replace the Surge exits with the Swing ladder:
- no partial exit;
- at +2R the stop moves to entry +0.5R;
- the trail starts at +3R, using the higher of the swing low and the 20 EMA;
- time stop only for trades below +1R that never reached +2R.

T1 and T2 stay on the card as reference levels. This contradicts your Section E file (half at T1), so it is your call. A shadow column can record both exit policies on the same fired trades from day one, at no risk.

**2. The wider stop.** Move each Surge structural stop a further 1.0 ATR lower, as the Swing Desk does live (for example, setup low −1.5 ATR instead of −0.5 ATR). Where the extra width breaks the risk cap, size the trade down rather than rejecting it, as the Swing Desk does live.
- The +0.112R was measured on Swing breakout-type rows, not on these setups, so it needs its own shadow record on Surge.
- Side effect: a wider stop lowers R:R to T1, so more rows would fail the 1.5 minimum. The R:R rule would need re-stating on the wider stop, or measured against the original one.

**3. Earnings surprise (SUE) as a tag, a promoter and a red flag.** All of it can be read from the SUE table, which has 966 scored filings in the last 120 days.
- **D10 tag and promoter:** a setup on a stock in the top tenth of SUE, filed within the last 60 sessions, gets a card tag and a promoter.
- **D1 red flag:** a bottom-tenth SUE rejects the setup.
- **Caveat:** R-150 showed a tight stop removes most of the drift. A D10 Surge trade would still use its structural stop, so the forward record should note whether D10 trades are stopped early more often.

**4. Wire the surveillance data that already exists (a wiring fix).** The Swing quality gate reads ASM / GSM from `ctx.data.surveillance` (660 rows, updated today). The Surge red flag `asm_gsm` is hard-coded to "no data". I reported this to you earlier as "no source" and that was wrong: the source is there.

**5. Late-entry guard at the moment of fire.** The Surge poll marks a row FIRED at whatever price it gapped to, and shows it as READY TO ENTER. The 3 % chase check runs only when the setup arms. The Swing Desk has LATE logic with an original-levels reference and a pullback re-entry zone. Proposal:
- if the open or LTP is more than 3 % above the buy-stop, label the row LATE ("not an entry at this price");
- recompute R from the real fill.

This is about card honesty more than edge, but it protects you from a real-money mistake.

**6. Avoidance ranking (medium evidence, shadow).** Rank each day's Surge candidates with the IC-derived composite (RS 52.5 / price action 47.5 on near), then mark the bottom third "weak". Show it on the card; don't reject. The Swing bottom-third result supports avoidance. R-135 says ranking within setups does not pick winners, so this is to avoid laggards, not to find leaders.

**7. Card parity, not edge.** Two Swing features the Surge cards lack:
- **Live LTP and distance to trigger:** Surge cards get no live price, because the Surge pages don't call `/jobs/surge-live`.
- **"I took this" user trades:** Surge has its own forward record but no personal trade marks.

## 4. Do not bring across (the evidence says no edge, or harm)

- **More gates or criticals** (sector, weekly, RSI, candle, Fib). R-148: each one only cuts the sample; gated days are good days for every stock.
- **Swing Layer 9 "technical" score.** Inverted on every horizon (long −0.045, t −3.3).
- **Live accumulation score.** Flips sign between halves and hurts near and long.
- **Hand-set conviction weights, the confluence field, the VSA defer, stage as a score.** All measured as no value or fail.
- **Regime as a sizing score.** It is the same number for every stock on a day, so it ranks nothing.

## 5. Faults found in the Surge code (fix regardless of the above)

| # | Fault | Effect | Fix |
|---|---|---|---|
| F1 | `asm_gsm` red flag hard-coded to None | A stock under exchange surveillance can arm | Read `ctx.data.surveillance` as the Swing quality gate does |
| F2 | "ROE" quality input takes `roce_pct` from the quarterly table first, Upstox ROE second | Two different ratios judged by one threshold (ROE > 12) | Use one ratio consistently, ROE from Upstox key-ratios, and label it |
| F3 | D/E falls back to a non-current-liabilities proxy | Banks and NBFCs fail "D/E < 1.5" by construction | Exempt financials, or use their own test (capital adequacy is not in our data) |
| F4 | Poll has no chase check at fire, and the fill-day stop is not checked | READY TO ENTER after a large gap; a trade can be stopped out on its fill day and still show open until the next bar | See recommendation 5; check the fill bar's low against the stop at end of day |
| F5 | Forward record R is gross | Principle 12 says gross and net are always shown | Add net R at the 0.5 % round-trip cost already used in R-148 / R-151 |

## 6. Where the Surge spec conflicts with platform principles (your decision)

- **Regime is a hard gate on six of seven setups.** Platform principle: regime sizes and tilts, never blocks. R-148 found the regime gate adds nothing on its own. Today it blocks every arm.
- **RSI 50–75 is a gate.** Platform principle 4 (R-42): RSI is a warning, not a block. R-148 found RSI behaves like noise.
- **Half at T1 and an unconditional time stop.** See recommendation 1 and R-135.

I have not changed these. They came from your Section E file, so changing them is your decision.

## 7. Gaps against the project objective

The objective names company financials, latest news, price action, technical and candle / chart patterns, and accurate entry, target, stop, trailing stop and trailing target.

| Part of the objective | Swing Desk | Surge Desk |
|---|---|---|
| Company financials | Quality gate (pledge, promoter cut, surveillance, turnover) | Upstox key ratios as a promoter, and a gate on Wyckoff only |
| Latest news | Not covered | Not covered |
| Trailing stop / trailing target | Ladder | Trails only after T2 |

- **News:** the nearest measurable news is results and corporate actions, which the SUE item covers.
- **Trailing:** recommendation 1 closes the Surge gap.

## 7a. Suggested order, if you agree

1. Fix F1–F5. These are correctness fixes, behind a switch where behaviour changes.
2. Record the Swing ladder and the −1.0 ATR stop in shadow beside every fired Surge trade (recommendations 1 and 2).
3. Add the SUE D10 tag and promoter and the D1 red flag, in shadow first (recommendation 3).
4. Add the late-entry label (recommendation 5) and live LTP on cards (recommendation 7).
5. Add the avoidance ranking in shadow (recommendation 6).

Each step: env-switchable, default off or shadow, handover updated in the same commit, tests and the golden hash unchanged when off.

## 8. Questions for you

1. Exits: switch Surge to the Swing R-ladder (no half at T1), or keep your Section E exits and only record the ladder beside them?
2. Regime and RSI gates: keep them as gates, or turn them into warnings and size multipliers as on the Swing Desk?
3. SUE: tag and promoter only, or also the bottom-tenth red flag that rejects?
4. Which of F1–F5 and recommendations 1–7 do you want built, and in what order?

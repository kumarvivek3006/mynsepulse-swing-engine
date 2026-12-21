# R-116 factor panel: one-page determination (research only, nothing built, nothing live)

**Bottom line: none of the five classic factors gives a selectable, cost-surviving edge on this 7.5-year survivor-free panel (Jan 2019 to Jun 2026; Jul-Dec 2026 untouched as a forward holdout).** Momentum, low-volatility, short-term reversal and the 6-month sector rotation all fail the declared rule; seasonality fails in month-of-year, the budget window and the expiry week itself, and one window (the week after the monthly expiry, +0.76% per week, 7 of 8 years) passes in-sample but is the turn-of-month effect in another name and has only five forward months. The existing breakout signal, run through the identical frame as a baseline, is also at zero (-0.08% [-0.49%, +0.32%]), which agrees with the engine's own replay (-0.049R). The finding is therefore about the market and the cost wall (0.43% to 0.63% round trip against a 0.4% to 0.9% gross edge), not about the build.

| factor | declared long leg | net excess vs matched random, CI | halves (selection / confirmation) | years positive | determination |
|---|---|---|---|---|---|
| F1 12-1 momentum | D10, monthly, 21 sessions | -0.07% [-0.67%, +0.54%] (n=3,857) | -0.40% / +0.08% | 3 of 7 | **does not work.** Raw momentum exists (deciles rise D1 +0.75% to D10 +1.55% gross, Spearman +0.92) but the 0.8% gross spread is eaten by costs; long D10 minus short D1 is -0.43% net per month; long D10 minus NIFTY50 is +0.28% [-0.80%, +1.40%]. |
| F2 low volatility | D1 (lowest vol), monthly | -0.60% [-1.43%, +0.20%] (n=4,332) | -0.90% / -0.41% | 0 of 7 | **does not work** (controls not volatility-matched, by construction). Lowest-vol names earned +0.90% gross a month against +1.2% for the universe; the vol-return curve is rising (D9 +2.01%), the low-vol anomaly is absent here. |
| F3 short-term reversal | D1 (5-session losers), every 5 sessions | -0.05% [-0.18%, +0.10%] (n=25,659) | -0.01% / -0.06% | 2 of 7 | **does not work.** Gross +0.50% per 5 sessions equals the universe; deciles are flat (Spearman -0.42). The 3-session variant is significantly negative (-0.11% [-0.19%, -0.04%]). Long losers / short winners loses about 1% per period after costs. |
| F4 seasonality | calendar windows on NIFTY500 | month-of-year: strongest month (April +3.47%) family-wise p = 0.675; budget: pre-budget run-up -2.92% (negative, 6 of 7 years, windows with coincident market-wide shocks), post-budget +1.58% [+0.03%, +3.93%] 5 of 7; expiry week -0.27% [-0.74%, +0.22%] | n/a (years are the sample) | week after expiry 7 of 8 | **month-of-year: does not. Budget: does not (as a long); the pre-budget weakness is not separable from coincident shocks with 7 observations. Expiry week: does not. Week after expiry: passes the declared rule in-sample (+0.76% [+0.32%, +1.18%] per week, both halves positive) but the profile peaks at the month turn (+0.43% for the first five sessions of a month, +0.54% at offset -2), so it is a turn-of-month effect, not an expiry effect; forward Jul-Nov 2026: +1.33% mean, 3 of 5 months positive (too few to say).** |
| F5 sector rotation | top-3 sectors by 6-month momentum, monthly | top-3 minus random sectors +0.36% [-0.20%, +0.82%] per month (n=75 months) | +0.53% / +0.07% | 4 of 7 | **does not work** (declared lookback). The 3-month lookback (+0.65% [+0.12%, +1.19%], 6 of 7 years) is one of three lookbacks tried, post-hoc, and the universe is the survivor-only current Nifty 500 (an optimistic composite: +2.63% a month for the universe itself); treat it as a lead, not a result. |
| Baseline: 55-session breakout | all breakouts, hold 21 | -0.08% [-0.49%, +0.32%] (n=19,682) | +0.11% / -0.13% | 3 of 8 | the existing signal class is at zero in the same frame. |

**What this does and does not say.** Every long leg is measured against matched random stocks (same day, industry, volatility, liquidity), so the numbers are selection alpha, net of 0.43% to 0.63% round-trip cost. Short legs are theoretical (the cash market cannot carry them overnight) and are shown as supplements, with no verdict. Fixed-horizon holds with no stop are the cleanest test of a factor but are not the engine's exit logic; R-equivalent is only a scale (it explodes where the 20-session mean absolute return is tiny, as for low volatility). The panel keeps only securities above a monthly turnover cut, so micro-caps and the most illiquid names are out; the liquid-tier checks (at least Rs 10 crore a day) agree with the full-universe results. Seasonality has only 7 to 8 years per calendar month; the test can only see very large effects. For path A/B/C: nothing in the price-only factors points to a cheap standalone alpha, which supports looking at information the price panel does not contain (path A, point-in-time fundamentals) or at beta-isolating construction (path B), rather than adding more price-only signals.

---

## Full report (all tables)

Panel: survivor-free bhavcopy, 2019-01-01 .. 2026-06-30 (1,932 sessions, 2,403 symbols); Jul-Dec 2026 held out untouched. Declared design is in the docstring of `factor_panel.py`; costs 0.43% round trip (0.63% under Rs 10 crore a day); matched random controls as in R-115 (3 per trade). Fixed-horizon holds, no stop; R-equivalent is a scale only. Halves are purged (selection = exit by 2023-06-30) and embargoed (confirmation from 2023-08-01).

## F1. Cross-sectional 12-1 momentum (Jegadeesh-Titman)

### F1 long D10 (winners), monthly, hold 21 sessions

- Trades 3,879 over 76 signal months; gross +1.55%, net +1.10% per trade (side-adjusted, absolute, before any control); universe mean gross +1.16% over all deciles; R-equivalent +0.12 [-0.09, +0.32] (n=3878) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: -0.07% [-0.67%, +0.54%] (n=3857)**
- Selection half (purged): -0.40% [-1.52%, +0.75%] (n=1396); confirmation half (embargoed): +0.08% [-0.62%, +0.81%] (n=2416).
- Per year (net excess, n): 2020 -1.10% (n=231), 2021 +1.14% (n=412), 2022 -0.91% (n=514), 2023 -0.19% (n=522), 2024 -0.26% (n=767), 2025 +0.21% (n=900), 2026 +0.18% (n=511). Years positive with n>=20: 3 of 7.
- Liquid tier (>= Rs 10 crore): -0.06% [-0.73%, +0.50%] (n=3550). Survivor-only subset (current 556-name universe): -0.01% [-0.69%, +0.65%] (n=2404).
- Decile monotonicity: Spearman +0.92; mean gross return by decile (%): D1 +0.75, D2 +0.88, D3 +1.07, D4 +1.11, D5 +1.21, D6 +1.23, D7 +1.09, D8 +1.43, D9 +1.29, D10 +1.55.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok NO, monotone yes. **Verdict: DOES NOT.** Long-only vs random.

### F1 supplementary: short D1 (losers) as a standalone short, side-adjusted (theoretical; excess vs random is a selection measure, the absolute short return is shown above)

- Trades 3,946 over 76 signal months; gross -0.75%, net -1.22% per trade (side-adjusted, absolute, before any control); universe mean gross +1.16% over all deciles; R-equivalent +0.76 [+0.14, +1.58] (n=3941) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: +0.89% [+0.15%, +1.62%] (n=3936)**
- Selection half (purged): +0.82% [-0.59%, +2.06%] (n=1436); confirmation half (embargoed): +0.87% [+0.04%, +1.70%] (n=2454).
- Per year (net excess, n): 2020 -3.17% (n=243), 2021 +1.51% (n=423), 2022 +2.58% (n=527), 2023 +0.55% (n=531), 2024 +1.61% (n=778), 2025 +0.11% (n=917), 2026 +1.22% (n=517). Years positive with n>=20: 6 of 7.
- Liquid tier (>= Rs 10 crore): +0.56% [-0.09%, +1.28%] (n=3048). Survivor-only subset (current 556-name universe): -0.06% [-0.76%, +0.60%] (n=2051).
- Decile monotonicity: Spearman +0.92; mean gross return by decile (%): D1 +0.75, D2 +0.88, D3 +1.07, D4 +1.11, D5 +1.21, D6 +1.23, D7 +1.09, D8 +1.43, D9 +1.29, D10 +1.55.
- Tests: headline_ci_above_0 yes, both_halves_positive yes, years_5plus yes, liquid_ok yes, monotone yes. **Verdict: no verdict (supplementary, theoretical short leg).** Theoretical only.

- **F1: long D10 / short D1 (theoretical short leg, both legs costed)**: -0.43% [-2.05%, +1.04%] (n=76, n<100) per period (n=76 periods); selection -1.16% [-3.89%, +1.49%] (n=40, n<100), confirmation +0.15% [-1.25%, +1.62%] (n=35, n<100).
- Long D10 minus NIFTY50 (futures proxy, 0.06% round trip): +0.28% [-0.80%, +1.40%] (n=76, n<100) per period (n=76).

## F2. Low volatility (min-vol)

### F2 long D1 (lowest 252-session volatility), monthly, hold 21 sessions

- Trades 4,382 over 76 signal months; gross +0.90%, net +0.45% per trade (side-adjusted, absolute, before any control); universe mean gross +1.27% over all deciles; R-equivalent -10.42 [-12.54, -8.25] (n=4349) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: -0.60% [-1.43%, +0.20%] (n=4332)**
- Selection half (purged): -0.90% [-1.92%, +0.16%] (n=1616); confirmation half (embargoed): -0.41% [-1.66%, +0.73%] (n=2664).
- Per year (net excess, n): 2020 -2.28% (n=273), 2021 -1.27% (n=483), 2022 -0.59% (n=585), 2023 -0.41% (n=597), 2024 -0.70% (n=855), 2025 -0.02% (n=989), 2026 -0.29% (n=550). Years positive with n>=20: 0 of 7.
- Liquid tier (>= Rs 10 crore): -0.44% [-1.30%, +0.43%] (n=3867). Survivor-only subset (current 556-name universe): -0.69% [-1.48%, +0.08%] (n=3090).
- Decile monotonicity: Spearman +0.85; mean gross return by decile (%): D1 +0.90, D2 +0.79, D3 +1.06, D4 +0.96, D5 +1.09, D6 +1.37, D7 +1.51, D8 +1.71, D9 +2.01, D10 +1.27.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok NO, monotone yes. **Verdict: DOES NOT.** Controls are NOT volatility-matched (by construction).

- **F2: long D1 / short D10 (theoretical short leg, both legs costed)**: -1.52% [-3.35%, +0.12%] (n=76, n<100) per period (n=76 periods); selection -1.57% [-4.13%, +1.09%] (n=40, n<100), confirmation -1.34% [-3.53%, +0.93%] (n=35, n<100).
- Long D1 minus NIFTY50 (futures proxy, 0.06% round trip): -0.42% [-0.90%, +0.06%] (n=76, n<100) per period (n=76).

## F3. Short-term reversal

### F3 long D1 (5-session losers), every 5 sessions, hold 5

- Trades 26,764 over 77 signal months; gross +0.50%, net +0.01% per trade (side-adjusted, absolute, before any control); universe mean gross +0.53% over all deciles; R-equivalent -0.27 [-0.52, -0.09] (n=25778) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: -0.05% [-0.18%, +0.10%] (n=25659)**
- Selection half (purged): -0.01% [-0.23%, +0.20%] (n=9941); confirmation half (embargoed): -0.06% [-0.23%, +0.10%] (n=15318).
- Per year (net excess, n): 2020 -0.02% (n=1899), 2021 +0.04% (n=3206), 2022 -0.05% (n=3268), 2023 -0.05% (n=3865), 2024 -0.16% (n=5133), 2025 +0.01% (n=5179), 2026 -0.06% (n=3109). Years positive with n>=20: 2 of 7.
- Liquid tier (>= Rs 10 crore): -0.12% [-0.29%, +0.04%] (n=17532). Survivor-only subset (current 556-name universe): -0.05% [-0.24%, +0.13%] (n=10608).
- Decile monotonicity: Spearman -0.42; mean gross return by decile (%): D1 +0.50, D2 +0.64, D3 +0.60, D4 +0.59, D5 +0.52, D6 +0.54, D7 +0.54, D8 +0.42, D9 +0.37, D10 +0.54.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok NO, monotone NO. **Verdict: DOES NOT.** 

### F3 supplementary: short D10 (5-session winners), side-adjusted (theoretical)

- Trades 26,468 over 77 signal months; gross -0.54%, net -1.05% per trade (side-adjusted, absolute, before any control); universe mean gross +0.53% over all deciles; R-equivalent +0.19 [+0.01, +0.44] (n=24662) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: +0.08% [-0.10%, +0.23%] (n=24506)**
- Selection half (purged): +0.21% [-0.02%, +0.47%] (n=9345); confirmation half (embargoed): -0.01% [-0.24%, +0.20%] (n=14771).
- Per year (net excess, n): 2020 +0.72% (n=1778), 2021 -0.30% (n=3016), 2022 +0.30% (n=3087), 2023 +0.21% (n=3655), 2024 +0.07% (n=4901), 2025 -0.10% (n=5047), 2026 -0.01% (n=3022). Years positive with n>=20: 4 of 7.
- Liquid tier (>= Rs 10 crore): +0.09% [-0.09%, +0.28%] (n=15917). Survivor-only subset (current 556-name universe): -0.03% [-0.21%, +0.16%] (n=9860).
- Decile monotonicity: Spearman -0.42; mean gross return by decile (%): D1 +0.50, D2 +0.64, D3 +0.60, D4 +0.59, D5 +0.52, D6 +0.54, D7 +0.54, D8 +0.42, D9 +0.37, D10 +0.54.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok yes, monotone NO. **Verdict: no verdict (supplementary, theoretical short leg).** 

- **F3 (5-session signal): long D1 / short D10 (theoretical short leg, both legs costed)**: -0.98% [-1.23%, -0.70%] (n=331) per period (n=331 periods); selection -0.87% [-1.30%, -0.45%] (n=177), confirmation -1.09% [-1.39%, -0.80%] (n=149).
- Long D1 minus NIFTY50 (futures proxy, 0.06% round trip): -0.21% [-0.50%, +0.08%] (n=331) per period (n=331).

### F3 variant: long D1 (3-session losers), every 3 sessions, hold 3

- Trades 44,800 over 77 signal months; gross +0.26%, net -0.24% per trade (side-adjusted, absolute, before any control); universe mean gross +0.34% over all deciles; R-equivalent -0.24 [-0.40, -0.10] (n=42953) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: -0.11% [-0.19%, -0.04%] (n=42733)**
- Selection half (purged): -0.15% [-0.27%, -0.01%] (n=16553); confirmation half (embargoed): -0.09% [-0.20%, +0.01%] (n=25538).
- Per year (net excess, n): 2020 -0.09% (n=3094), 2021 +0.00% (n=5386), 2022 -0.28% (n=5406), 2023 -0.11% (n=6411), 2024 +0.02% (n=8625), 2025 -0.05% (n=8715), 2026 -0.39% (n=5096). Years positive with n>=20: 2 of 7.
- Liquid tier (>= Rs 10 crore): -0.09% [-0.18%, -0.01%] (n=28867). Survivor-only subset (current 556-name universe): -0.05% [-0.16%, +0.05%] (n=17416).
- Decile monotonicity: Spearman +0.01; mean gross return by decile (%): D1 +0.26, D2 +0.34, D3 +0.37, D4 +0.36, D5 +0.36, D6 +0.35, D7 +0.35, D8 +0.37, D9 +0.31, D10 +0.32.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok NO, monotone NO. **Verdict: DOES NOT.** 

- **F3 (3-session signal): long D1 / short D10 (theoretical short leg, both legs costed)**: -1.09% [-1.26%, -0.93%] (n=551) per period (n=551 periods); selection -1.08% [-1.32%, -0.85%] (n=295), confirmation -1.10% [-1.33%, -0.88%] (n=248).
- Long D1 minus NIFTY50 (futures proxy, 0.06% round trip): -0.43% [-0.60%, -0.27%] (n=551) per period (n=551).

## Baseline: existing signal class in this frame (55-session closing-high breakout, every 5 sessions, hold 21)

### Baseline: long every eligible 55-session closing-high breakout, hold 21 sessions

- Trades 20,176 over 87 signal months; gross +2.21%, net +1.74% per trade (side-adjusted, absolute, before any control); universe mean gross +2.21% over all deciles; R-equivalent -2.43 [-3.31, -1.64] (n=19761) (a scale only; it explodes where the 20-session mean absolute return is tiny, as for low volatility).
- **Net excess vs matched random: -0.08% [-0.46%, +0.33%] (n=19682)**
- Selection half (purged): +0.11% [-0.45%, +0.64%] (n=8317); confirmation half (embargoed): -0.13% [-0.69%, +0.49%] (n=10452).
- Per year (net excess, n): 2019 +0.42% (n=634), 2020 -0.17% (n=1784), 2021 +0.96% (n=2693), 2022 -0.28% (n=2153), 2023 -1.10% (n=3660), 2024 -0.08% (n=4301), 2025 -0.11% (n=3017), 2026 +0.77% (n=1440). Years positive with n>=20: 3 of 8.
- Liquid tier (>= Rs 10 crore): +0.08% [-0.28%, +0.50%] (n=15912). Survivor-only subset (current 556-name universe): +0.29% [-0.14%, +0.69%] (n=11062).
- Decile monotonicity: Spearman +nan; mean gross return by decile (%): D10 +2.21.
- Tests: headline_ci_above_0 NO, both_halves_positive NO, years_5plus NO, liquid_ok yes, monotone yes. **Verdict: DOES NOT.** Same cost model and controls as the factors; for comparison only. The engine's own replay (D1-on, engine exits): natural rows -0.049R spread [-0.116, +0.016].

## F4. Seasonality (NIFTY500 index, close to close, futures-style cost 0.06% per round trip)

Not a stock-selection factor, so matched random stocks do not apply. Each window is compared with the same year's other windows of the same length (the unconditional drift is removed), over a handful of years: the number of years is the sample size and every table says so. **Data limits:** the store has no Saturday or Sunday special sessions, so the Union Budget reaction of 1 Feb 2020, 1 Feb 2025 (Saturdays) and 1 Feb 2026 (Sunday) sits in the next Monday's return, not on a budget-day row. R-equivalent is not defined for index windows; percentages are the statistic.

### F4a. Month of year (return minus the same year's average month; years in the sample per month shown)

| month | years | mean excess | CI over years | years positive | selection years (<=2022) | confirmation years (>=2023) |
|---|---|---|---|---|---|---|
| 01 | 7 | -2.61% | [-3.97%, -1.06%] | 1 of 7 | -2.30% | -2.83% |
| 02 | 8 | -2.55% | [-5.69%, +0.46%] | 3 of 8 | -2.13% | -2.97% |
| 03 | 8 | -2.81% | [-10.57%, +3.51%] | 3 of 8 | -4.12% | -1.51% |
| 04 | 8 | +3.47% | [+0.17%, +7.20%] | 5 of 8 | +2.22% | +4.72% |
| 05 | 8 | +0.08% | [-2.04%, +2.07%] | 5 of 8 | -0.94% | +1.11% |
| 06 | 7 | +1.29% | [-1.78%, +4.05%] | 4 of 7 | -0.45% | +3.61% |
| 07 | 7 | +1.03% | [-2.73%, +4.68%] | 4 of 7 | +1.48% | +0.44% |
| 08 | 7 | +0.42% | [-1.58%, +2.54%] | 3 of 7 | +2.17% | -1.92% |
| 09 | 7 | +0.04% | [-1.64%, +1.52%] | 5 of 7 | -0.36% | +0.56% |
| 10 | 7 | -0.51% | [-3.63%, +2.33%] | 4 of 7 | +1.30% | -2.94% |
| 11 | 7 | +1.78% | [-1.34%, +5.54%] | 5 of 7 | +2.08% | +1.38% |
| 12 | 7 | +0.64% | [-1.77%, +3.38%] | 3 of 7 | +0.50% | +0.84% |

Strongest month 04 (+3.47%, positive in 5 of 8 years). Family-wise permutation p (largest |month effect| over the 12 months vs shuffling month labels within each year): **0.675**.
**Verdict F4a month-of-year: DOES NOT** (rule: family-wise p < 0.05, positive in >= 6 years, positive in both halves). With 7 to 8 years per calendar month this test can only detect very large effects; an absence of evidence is the honest reading, not proof of absence.

### F4b. Union Budget window (first session on or after 1 Feb; pre-budget run-up = 10 sessions ending the day before, post = 5 sessions from the budget session)

| year | budget session | pre 10d | same-year avg 10d | pre excess | post 5d | same-year avg 5d | post excess |
|---|---|---|---|---|---|---|---|
| 2020 | 2020-02-03 | -2.54% | +0.94% | -3.48% | +1.41% | +0.41% | +1.00% |
| 2021 | 2021-02-01 | -5.27% | +1.11% | -6.38% | +8.65% | +0.56% | +8.09% |
| 2022 | 2022-02-01 | -5.45% | +0.09% | -5.54% | -0.34% | +0.08% | -0.42% |
| 2023 | 2023-02-01 | -2.99% | +0.90% | -3.89% | -0.22% | +0.45% | -0.67% |
| 2024 | 2024-02-01 | +1.61% | +0.48% | +1.13% | +1.55% | +0.28% | +1.28% |
| 2025 | 2025-02-03 | -0.46% | +0.28% | -0.73% | +0.30% | +0.15% | +0.15% |
| 2026 | 2026-02-02 | -1.73% | -0.17% | -1.56% | +1.54% | -0.10% | +1.63% |

- pre-budget run-up: mean excess -2.92% [-4.64%, -1.16%], positive in 1 of 7 years.

- post-budget 5 sessions: mean excess +1.58% [+0.03%, +3.93%], positive in 5 of 7 years.

**Verdict F4b budget effect: DOES NOT** (rule: CI over years above 0 and positive in >= 6 years). 7 years only.

### F4c. Monthly F&O expiry week (expiry = last Thursday of the month until Aug 2025, last Tuesday from Sep 2025; previous session when it is a holiday)

| window | months | mean excess per window | CI (month-block) | selection | confirmation | years positive (of 7-8) |
|---|---|---|---|---|---|---|
| expiry week (5 sessions ending on expiry) | 89 | -0.27% [-0.74%, +0.22%] (n=89, n<100) | [-0.74%, +0.22%] | -0.30% | -0.20% | 3 of 8 |
| week after expiry (5 sessions) | 89 | +0.76% [+0.32%, +1.18%] (n=89, n<100) | [+0.32%, +1.18%] | +0.81% | +0.71% | 7 of 8 |
| expiry day | 89 | -0.02% [-0.23%, +0.18%] (n=89, n<100) | [-0.23%, +0.18%] | +0.04% | -0.10% | 2 of 8 |
| day after expiry | 89 | +0.20% [-0.02%, +0.41%] (n=89, n<100) | [-0.02%, +0.41%] | +0.11% | +0.33% | 6 of 8 |

(4 windows tested; a family-wise reading would raise the bar further.) **Verdict F4c expiry-week: WORKS** (rule: CI above 0, both halves positive, >= 5 positive years).

### F4c robustness: the week after expiry

Event-study profile: mean excess of the 5-session window that STARTS `o` sessions after the expiry session (o = 0 is the declared 'week after expiry'); the declared window was one of four tested, so the profile asks whether the peak is tied to expiry or is a month-start effect.

| offset o | -10 | -5 | -2 | 0 | +2 | +5 | +10 | +15 |
|---|---|---|---|---|---|---|---|---|
| mean excess | -0.17% | -0.27% | +0.54% | +0.76% | +0.11% | -0.27% | -0.03% | -0.40% |

First 5 sessions of every calendar month (turn-of-month window): mean excess +0.43% over 88 months, against +0.76% for the window after expiry (the two windows overlap heavily because expiry falls in the last week of the month).

**Untouched forward holdout (Jul-Nov 2026 expiries; the declared design froze before these were looked at):** 2026-07-28: +2.44%, 2026-08-25: -1.20%, 2026-09-29: -0.23%, 2026-10-27: +3.56%, 2026-11-23: +2.06%. Mean +1.33% over 5 months, positive in 3 of 5. Five months can neither confirm nor refute; it is reported so the in-sample finding is not mistaken for a forward result.

## F5. Sector rotation (sector momentum vs the universe benchmark, standalone)

Universe: today's 556-name table (SURVIVOR-ONLY by construction: it is the current Nifty 500, so every sector composite contains ex-post winners; a survivor-free sector split is not possible because industry is known only for these names). Sectors with >= 8 members: 11 (Financials 101, Consumer & Telecom 65, Chemicals & Materials 44, Industrials 97, Healthcare 49, FMCG 30, Realty 11, Energy 38, Metals & Mining 20, IT 29, Auto 40). Composite = equal-weight of members, |daily return| < 50%. Signal at the close of session e-1, entry at the close of session e (one-day lag), hold 21 sessions, top-3 sectors equal-weight vs (a) the universe composite and (b) 3 randomly drawn sectors (mean of 500 draws). Cost 0.43% round trip on each slot newly entered (rotation turnover).

### F5 6-month sector momentum, monthly (the DECLARED headline)

- **top-3 sectors minus universe composite, net of rotation cost: +0.40% [-0.12%, +0.99%] (n=75, n<100) per month**; selection +0.68% [-0.13%, +1.56%] (n=39, n<100); confirmation +0.02% [-0.59%, +0.67%] (n=34, n<100).
- **top-3 sectors minus 3 random sectors, net of rotation cost: +0.36% [-0.20%, +0.82%] (n=75, n<100) per month**; selection +0.53% [-0.31%, +1.37%] (n=39, n<100); confirmation +0.07% [-0.54%, +0.70%] (n=34, n<100).
- Cross-sectional rank correlation of sector momentum with next-month sector return (Spearman IC): +0.111 [+0.034, +0.191] (n=75, n<100); top-3 absolute net return +3.04% per month vs universe +2.63%.
- Per year (top-3 minus random, net): 2020 +1.32%, 2021 +1.07%, 2022 -0.72%, 2023 +0.61%, 2024 -0.17%, 2025 -0.02%, 2026 +0.87%. Positive in 4 of 7.
- Tests: ci_above_0 NO, both_halves yes, years5 NO, ic_positive yes. **Verdict: DOES NOT.**

### F5 variant, post-hoc (1 of 3 lookbacks tried; not a verdict): 3-month sector momentum

- **top-3 sectors minus universe composite, net of rotation cost: +0.69% [+0.15%, +1.22%] (n=75, n<100) per month**; selection +0.96% [+0.13%, +1.86%] (n=39, n<100); confirmation +0.33% [-0.37%, +1.05%] (n=34, n<100).
- **top-3 sectors minus 3 random sectors, net of rotation cost: +0.65% [+0.12%, +1.19%] (n=75, n<100) per month**; selection +0.84% [-0.02%, +1.71%] (n=39, n<100); confirmation +0.36% [-0.35%, +1.03%] (n=34, n<100).
- Cross-sectional rank correlation of sector momentum with next-month sector return (Spearman IC): +0.081 [+0.009, +0.158] (n=75, n<100); top-3 absolute net return +3.33% per month vs universe +2.63%.
- Per year (top-3 minus random, net): 2020 +0.83%, 2021 +1.32%, 2022 +0.55%, 2023 +0.58%, 2024 +0.65%, 2025 -0.35%, 2026 +1.50%. Positive in 6 of 7.
- Tests: ci_above_0 yes, both_halves yes, years5 yes, ic_positive yes. **Verdict: WORKS (capped at PARTIAL by survivorship).**

### F5 variant, post-hoc: 12-1 sector momentum

- **top-3 sectors minus universe composite, net of rotation cost: +0.37% [-0.16%, +0.90%] (n=75, n<100) per month**; selection +0.54% [-0.27%, +1.36%] (n=39, n<100); confirmation +0.05% [-0.57%, +0.76%] (n=34, n<100).
- **top-3 sectors minus 3 random sectors, net of rotation cost: +0.33% [-0.19%, +0.91%] (n=75, n<100) per month**; selection +0.41% [-0.39%, +1.17%] (n=39, n<100); confirmation +0.09% [-0.65%, +0.79%] (n=34, n<100).
- Cross-sectional rank correlation of sector momentum with next-month sector return (Spearman IC): +0.090 [-0.007, +0.177] (n=75, n<100); top-3 absolute net return +3.01% per month vs universe +2.63%.
- Per year (top-3 minus random, net): 2020 -0.72%, 2021 +0.99%, 2022 +0.54%, 2023 +0.57%, 2024 +0.15%, 2025 -0.18%, 2026 +1.43%. Positive in 5 of 7.
- Tests: ci_above_0 NO, both_halves yes, years5 yes, ic_positive NO. **Verdict: DOES NOT.**

## Summary of determinations

| factor | verdict | headline |
|---|---|---|
| F1 momentum | DOES NOT | -0.07% [-0.67%, +0.60%] (n=3857) |
| F2 low-vol | DOES NOT | -0.60% [-1.48%, +0.22%] (n=4332) |
| F3 reversal 5d | DOES NOT | -0.05% [-0.17%, +0.09%] (n=25659) |
| F3 reversal 3d | DOES NOT | -0.11% [-0.19%, -0.03%] (n=42733) |
| Baseline breakout | DOES NOT | -0.08% [-0.49%, +0.32%] (n=19682) |
| F4 seasonality | PARTIAL: only the week after expiry passes the declared rule in-sample (confounded with turn of month, see robustness); month-of-year DOES NOT, budget window DOES NOT, expiry week itself DOES NOT | see section |
| F5 sector rotation | DOES NOT | see section |

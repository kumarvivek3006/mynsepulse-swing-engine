# R-150 SUE drift per size tier: result (23 Dec 2026)

Pre-registration: `r150_prereg_23dec.md` (commit dbf7113). Script: `research_21dec/r150/tiers.py`. Full tables: `research_21dec/r150/r150_tiers_23dec.md`.

Data: the survivor-free corrected panel; filings from 2020 to April 2025; top-tenth SUE (695 events). Tiers are the point-in-time traded-value rank on the session before entry. This is a proxy for index membership, which isn't in our data.

## Answer to "which universe was used"

The SUE tests (R-115 / R-137) **already included mid, small and micro caps.** They used every NSE stock trading at least Rs 1 crore a day, about 2,400 symbols over time. Only the technical tests and the factor panel used the 512-name list with a Rs 10 crore floor. So the +2.6 % / +3.0 % SUE figures are a whole-market average, not a large-cap lower bound.

## SUE top tenth, excess over matched random (same industry, volatility and liquidity quintile)

| Tier (traded-value rank) | n | 60 sessions | 120 sessions | Net E[R] at 120 after tier cost |
|---|---|---|---|---|
| T1 large (1–100), cost 0.43 % | 116 | +3.08 % [−1.19, +7.03] | **+4.48 % [+0.23, +9.25]** | +13.4 % |
| T2 mid (101–250), cost 0.75 % | 147 | +0.21 % [−3.40, +3.86] | +0.87 % [−3.84, +5.37] | +11.3 % |
| T3 small (251–500), cost 1.25 % | 204 | +3.13 % [−0.76, +6.94] | +1.17 % [−3.90, +6.46] | +13.6 % |
| T4 micro (501–750), cost 2.25 % | 141 | see table file | +0.59 % [−5.22, +7.85] | +15.1 % |
| T5 rest (> 750, still ≥ Rs 1 Cr a day), cost 3 % | 87 (73 matched) | see table file | **+13.11 % [+6.31, +23.00]** | +19.2 % |

The net E[R] column is the absolute return after costs, not excess. It is high in every tier because 2020–2024 was a strong market.

**Findings:**

1. **Mid, small and micro caps do not show a larger SUE edge than large caps.** T2, T3 and T4 are all near zero at 120 sessions, and every range crosses zero. The academic small-cap pattern does not appear in tiers 2 to 4 here.
2. **The only bigger effect is the least-liquid tail (T5).** That is 73 matched events. Small caps there trade Rs 1 crore or so a day, so the capacity is tiny. The 3 % cost assumption is optimistic for those names, because real impact cost isn't modelled, and the momentum-matched control has only 47 pairs. It literally meets the pre-registered rule (lower bound +6.31 % above the T1 point +4.48 %), but T5 is outside the owner's four tiers. **It is not proposed as the primary lead.** At most, it is worth a separate pre-registered check with a realistic impact-cost model.
3. **Large caps carry the clearest result.** At 120 sessions, T1 is +4.48 % over matched, and the range just excludes zero. Its halves: +6.89 % first, +1.99 % second (crosses zero). Its years: 2022 +2.3 %, 2023 +7.4 %, 2024 +5.6 %, 2025 −1.1 %.
4. **The reaction proxy:** at common entry, SUE does not beat the price reaction consistently in any tier. Among reaction-neutral filings, the SUE excess crosses zero in every tier. **The incremental question stays open.**

## The −8 % stop, against no stop

Same events, top-tenth SUE, gross return. This is critical for the R-149 desk.

| Tier | 60 sessions: stop minus no stop | 120 sessions | Share stopped (120) |
|---|---|---|---|
| T1 large | −3.91 % [−6.65, −1.40] | −6.43 % [−11.26, −2.03] | 53 % |
| T2 mid | −2.83 % | −5.87 % | 61 % |
| T3 small | −5.78 % | −7.65 % | 67 % |
| T4 micro | −3.06 % | −4.63 % | 55 % |
| T5 rest | −4.03 % | −5.92 % | 41 % |

**A close-below −8 % stop cuts 3–8 points off the return in every tier, and every range excludes zero.** About half of all signals get stopped before the drift arrives. The stop removes most of the edge the desk exists to capture.

The R-149 desk's pre-registered primary is the −8 % stop. The desk also records the no-stop result, so the information is not lost. Whether to make no-stop the primary is the owner's decision, and should be made before forward data accumulates.

## Not run now (data not ready)

- **Fundamentals factors per tier:** XBRL_FIN is at 13.8 %, against the 50 % gate.
- **Shareholding / bulk-block / pledge per tier:** the collectors start today.
- **Sector rotation per tier:** needs a survivor-free sector map.

# R-149 pre-registration: SUE earnings-surprise desk, long only, shadow (23 Dec 2026, written before any build or run)

Source: the owner's file of 23 Dec 11:24 IST, section "IN PARALLEL — SUE DESK". Shadow only. No live signal, size, UI or row. The switch is `SUE_DESK` (`off` | `shadow`, default `off`); setting it needs the owner's order.

## Signal (identical to the R-115 / R-137 validated definition)

- **SUE:** `swing.sue_quarterly.sue` with `sue_flag = 'ok'`. Seasonal random walk: (EPS_t − EPS_t−4) / the sample std of the four prior surprises. Consolidated filings are preferred.
- **Decile:** point-in-time, ranked against the `ok` SUE values filed in the 120 calendar days before the filing date, excluding same-day filings. It needs at least 400 reference values; with fewer, the filing is not scored. **D10 (the top tenth) is the signal.**
- **Entry:** the open of the first session strictly after the filing date.

## Universe

- The current symbols list (`swing.symbols`, NSE 500).
- 20-session median traded value of at least Rs 10 crore on the session before entry (the platform's liquidity floor).
- Previous close of at least Rs 10.
- The R-137 spec of Rs 1 crore or more is reported as a variant.

## Trade

- **Hold:** 60 sessions is primary; 120 sessions is a variant mark. Exit at the open after the last session held.
- **Stop:** −8 % from the entry open is primary, checked on closes and exited at the next open. 1R = 8 % of entry.
  - Variant: −1.5 × ATR(14) at entry.
  - Variant: no stop (the R-137 spec).
  - Rationale for the primary: R-137 measured the drift with no stop. A 1.5 ATR stop is about 4–5 % for a typical NSE 500 stock and would be hit by ordinary noise inside a 60-session hold. The −8 % stop stays closest to the validated spec. All three are recorded, and the primary is fixed now.
- **Costs:** 0.5 % of entry per trade, as in the other R-tests.
- **Sizing:** 1R each.
- **Portfolio:** at most 20 open positions and at most 4 per sector, in entry-date order. Same-day ties go by SUE, highest first. A skipped signal is stored with its skip reason, and its marks are still recorded.

## Controls (computed by the report, from `ohlcv_daily`, entry at the same open)

- **Matched random:** same sector, same ATR tercile and same turnover tercile on the day.
- **Same sector.**
- **Momentum-matched:** same 60-day return tercile and same ATR tercile.
- **Reaction proxy:** the abnormal 4-day return around the results date (the `pead_scan` rule), at a common entry, which is the later of the SUE entry and the open after reaction day + 2.
- **The incremental question:** does the SUE D10 long leg beat matched stocks among filings whose reaction is in the neutral band (reaction deciles 4–7)?

On corrected prices, R-137 found +2.12 % at 60 sessions, with a 95 % range of −0.40 % to +4.78 % (n = 240). So SUE's incremental edge over the reaction is **not established**. The desk measures it forward, and the backfill below re-measures it out of sample.

## Validation bar (R-133 standard)

All of the following, measured against the 60-session net excess over matched random:

- n ≥ 100 taken trades;
- the bootstrap 95 % CI excludes zero against matched, same-sector and momentum-matched;
- both halves positive;
- at least 3 forward shadow filing cycles.

## Out-of-sample backfill

The R-115 / R-137 SUE data stopped at filings of April 2025. `sue_quarterly` now holds filings to September 2026, from the integrated-filing backfill. On its first run, the desk writes rows for filings from 1 May 2025 onward, flagged `backfill`. This is the first out-of-sample read.

The backfill uses `ohlcv_daily`, which covers today's list only, so it is survivor-only. Rows detected before their entry session are flagged `forward`.

## Data caveat at pre-registration

- `sue_quarterly` has no filings after 4 Sep 2026. The Oct–Nov 2026 season is not yet listed, because the integrated lister works forward in time-boxed windows.
- Recent quarters have more `history_short` rows (634 in Aug 2026, against about 200 a year earlier).
- The first forward cycle is the Jan–Feb 2027 Q3 season, provided the lister is current by then.

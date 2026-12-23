# R-150 pre-registration: SUE drift per size tier (23 Dec 2026, written before the tier numbers were computed)

Source: the owner's file of 23 Dec 11:55 IST, "UNIVERSE QUESTION".

## Answer to item 1: the universe each prior test used

| Test | Universe |
|---|---|
| R-115 / R-137 SUE | **NOT Nifty 500.** The survivor-free bhavcopy archive: every NSE EQ stock with 20-session median traded value ≥ Rs 1 crore and previous close ≥ Rs 10 at entry. About 2,400 symbols appear. Mid and small caps are already included. "Current 556-name universe" was a separate survivor-only cut. |
| R-116 factor panel, R-117 / R-123 / R-131 / R-134 / R-138 / R-142 / R-148 technical tests | csv_clean: 512 current symbols (about Nifty 500), ≥ Rs 10 crore turnover in the trade rules. This is about 300–400 names on a given day. |

## Tiers (point-in-time, by liquidity rank)

Index membership history (Nifty 100 / Midcap 150 / Smallcap 250 / Microcap 250) is not in our data, and neither are shares outstanding, so free-float market cap cannot be computed. The proxy is the rank of the 20-session median traded value on the session before entry, among all symbols trading that day. The index sizes give the cut-offs:

| Tier | Rank by traded value |
|---|---|
| T1 large | 1–100 |
| T2 mid | 101–250 |
| T3 small | 251–500 |
| T4 micro | 501–750 |
| T5 rest | > 750 (still ≥ Rs 1 crore a day) |

The proxy is stated in every table.

## Data and signal

Unchanged from R-137:

- corrected survivor-free panel (`/home/claude/sue_fix/out/panel.npz`, filings 2020 to April 2025);
- D10 = point-in-time top tenth;
- entry at the open after the filing date;
- holds of 60, 120 and 250 sessions;
- matched random controls (same industry, volatility quintile and liquidity quintile; 3 per event);
- momentum-matched controls (volatility, liquidity and 60-day momentum quintile).

The stored R-137 records (`records_spec.csv`, `records_common.csv`) are re-tiered. Nothing is re-drawn.

## Costs per tier (round trip, the owner's ranges, midpoints fixed now)

| Tier | Round-trip cost |
|---|---|
| T1 large | 0.43 % |
| T2 mid | 0.75 % |
| T3 small | 1.25 % |
| T4 micro | 2.25 % |
| T5 rest | 3.0 % |

**Net E[R]** = gross return − tier cost.

**Excess** = gross minus the controls' gross. The controls come from the same liquidity quintile, so they carry about the same cost. The table therefore also shows the net excess with the cost difference set to zero.

## Reported per tier

- D10 net E[R] and excess against matched and momentum-matched controls at 60, 120 and 250 sessions, with month-block bootstrap 95 % CIs (2,000 draws).
- Halves split at 1 Aug 2023.
- Year stability.
- The reaction-proxy head-to-head at common entry: SUE D10 against reaction D10 excess, and SUE D10 among reaction deciles 4–7.

## Stop variant (item 6)

A close-below −8 % stop, exited at the next open. It is simulated on the D10 events on the same close-only survivor-free panel, and reported as the paired difference against no stop. Controls are not re-drawn for the stop variant.

## Decision rule (from the owner's file)

If mid and small tiers show a meaningfully larger excess than T1 (non-overlapping CIs, or the T2/T3 lower bound above the T1 point estimate), an extended-universe SUE desk is proposed as the primary lead. Otherwise, no change.

## Not run now

- **Fundamentals factors per tier:** XBRL_FIN coverage is 13.8 %, against the 50 % gate.
- **Shareholding / bulk-block / pledge per tier:** no sample yet; the collectors start today.
- **Sector rotation per tier:** needs a survivor-free sector map; deferred, and recorded.

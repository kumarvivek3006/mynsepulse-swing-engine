# R-127 spot-check list: obvious setups for a 10-15 minute review (22 Dec 2026)

Scan: every NSE symbol in the 8-year price file, every 3rd session from 3 Jun 2024 (95252 stock-days). The live tagger tagged 15.2 % of them; v2 tags 34.2 % (coverage is not accuracy).

How to review: open each symbol on the date shown (the last bar of the chart) and ask 'is this the named setup?'. If the obvious cases match, the rules go on to the forward shadow as they are; if they fail, tell me which and I rework that rule. No forward returns are shown on purpose. The forward shadow, not this list, is the validation.

Columns: close; vs 20-day EMA / 50-day / 200-day average (%); volume ratio to the 50-day average; 40-session range (% of mean); RSI(14); sessions since the 120-day high; % under the 52-week high; the live tag.

## Breakout, TRIGGERED: a new 52-week high today on 2.5x volume or more, in an uptrend

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SUNTV | 2024-07-11 | 811.75 | 5.5 | 13.3 | 22.6 | 2.62 | 24.9 | 67 | 0 | 0.3 | breakout | breakout:triggered, pocket_pivot:triggered |
| DIXON | 2024-09-16 | 13990.3 | 9.6 | 14.0 | 58.3 | 2.71 | 28.0 | 69 | 0 | 0.5 | breakout | breakout:triggered, pullback:active, pocket_pivot:triggered |
| PATANJALI | 2025-04-16 | 666.9 | 9.0 | 11.0 | 12.0 | 3.17 | 24.5 | 72 | 0 | 0.5 | breakout | breakout:triggered, pullback:active, pocket_pivot:triggered |
| KARURVYSYA | 2025-06-30 | 222.95 | 9.1 | 16.2 | 20.9 | 3.22 | 27.9 | 77 | 0 | 0.5 | breakout | breakout:triggered, pocket_pivot:triggered |
| FEDERALBNK | 2025-10-27 | 234.04 | 9.4 | 16.6 | 18.6 | 2.81 | 23.2 | 83 | 0 | 0.5 | breakout | breakout:triggered |
| ADANIPORTS | 2026-02-04 | 1567.9 | 9.2 | 7.0 | 10.9 | 3.23 | 19.3 | 64 | 0 | 0.3 | breakout | breakout:triggered, pullback:triggered, pocket_pivot:triggered, wyckoff_spring:active |

## Breakout, ACTIVE: broke out in the last 10 sessions, still within 3 % of the pivot (the live tagger shows nothing)

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| MINDACORP | 2024-06-14 | 456.65 | 4.8 | 8.4 | 18.7 | 1.14 | 19.1 | 62 | 6 | 2.7 | - | breakout:active |
| BOSCHLTD | 2024-10-03 | 37122.8 | 4.0 | 9.9 | 23.7 | 1.31 | 21.6 | 66 | 3 | 2.8 | - | breakout:active |
| INDIANB | 2025-10-21 | 813.3 | 6.9 | 14.8 | 34.3 | 0.18 | 25.1 | 76 | 0 | 1.2 | - | breakout:active |
| BIOCON | 2026-05-29 | 428.65 | 4.0 | 12.7 | 13.9 | 1.4 | 26.9 | 69 | 2 | 2.7 | - | breakout:active |

## Breakout, FORMING: a tight coil within 2.5 % under the 52-week high

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CIPLA | 2024-08-21 | 1594.6 | 2.5 | 4.3 | 13.5 | 0.61 | 9.3 | 63 | 5 | 0.8 | - | breakout:forming |
| BAJFINANCE | 2025-07-24 | 958.95 | 2.2 | 3.4 | 17.5 | 0.63 | 10.0 | 59 | 33 | 2.0 | - | breakout:forming |
| GRASIM | 2025-10-30 | 2950.4 | 3.0 | 4.5 | 10.7 | 0.84 | 9.8 | 67 | 1 | 0.9 | - | breakout:forming |
| EICHERMOT | 2025-12-26 | 7324.0 | 2.0 | 4.0 | 20.2 | 0.34 | 9.8 | 62 | 0 | 0.5 | - | breakout:forming |

## Pullback, TRIGGERED: dipped to the 20-day EMA in an uptrend and closed back over it on an up-day

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| IRFC | 2024-06-06 | 173.05 | 1.2 | 10.0 | 50.2 | 1.07 | 40.3 | 53 | 3 | 13.5 | - | pullback:triggered |
| GAIL | 2024-08-12 | 231.9 | 1.3 | 4.3 | 28.9 | 0.72 | 16.7 | 54 | 8 | 5.8 | - | pullback:triggered |
| KIMS | 2024-12-17 | 596.15 | 0.3 | 5.3 | 27.2 | 0.56 | 22.2 | 54 | 5 | 6.1 | - | pullback:triggered |
| FEDERALBNK | 2025-07-16 | 214.69 | 1.5 | 4.0 | 8.8 | 0.92 | 9.8 | 58 | 10 | 2.4 | - | breakout:forming, pullback:triggered |
| IOC | 2025-12-17 | 168.16 | 1.9 | 3.4 | 15.3 | 1.23 | 15.4 | 60 | 25 | 3.6 | - | breakout:forming, pullback:triggered |

## Spring, TRIGGERED: an undercut of the 60-session low that recovered, in a base, on dried-up or demand volume, not in a downtrend

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AMBUJACEM | 2024-09-19 | 608.4 | -2.8 | -5.6 | 0.7 | 0.88 | 15.0 | 36 | 55 | 13.9 | - | wyckoff_spring:triggered |
| TATACONSUM | 2025-08-11 | 1059.1 | -1.0 | -2.7 | 2.9 | 0.57 | 10.4 | 42 | 72 | 14.2 | wyckoff_spring | wyckoff_spring:triggered |
| AZAD | 2025-12-09 | 1637.4 | -0.4 | -0.8 | 4.0 | 0.72 | 14.1 | 49 | 45 | 15.2 | wyckoff_spring | wyckoff_spring:triggered |
| ADANIPORTS | 2026-08-03 | 1701.0 | -4.0 | -5.8 | 7.9 | 0.77 | 13.4 | 36 | 21 | 10.1 | - | wyckoff_spring:triggered |

## Pocket pivot, TRIGGERED: volume over the biggest down-day of 10 sessions, in a base or at support, over the 200-day

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NH | 2024-07-11 | 1234.7 | 0.7 | 0.0 | 1.5 | 2.27 | 19.5 | 52 | 100 | 14.5 | pocket_pivot | pocket_pivot:triggered |
| CEMPRO | 2024-12-31 | 538.15 | 2.9 | 1.9 | 12.9 | 2.13 | 18.0 | 60 | 59 | 22.5 | pocket_pivot | pullback:active, pocket_pivot:triggered |
| TATAPOWER | 2025-09-16 | 396.05 | 2.4 | 1.2 | 2.9 | 2.15 | 9.4 | 60 | 67 | 20.0 | pocket_pivot | pocket_pivot:triggered |
| TORNTPHARM | 2025-12-04 | 3795.7 | 1.9 | 4.2 | 11.4 | 2.11 | 11.0 | 62 | 17 | 2.2 | pocket_pivot | breakout:forming, pocket_pivot:triggered |

## NEGATIVE CONTROL: the live tagger says pocket pivot, v2 rejects it (should look like noise or a downtrend)

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BERGEPAINT | 2024-10-24 | 544.0 | -4.4 | -7.2 | -0.8 | 0.64 | 16.8 | 34 | 26 | 13.6 | pocket_pivot | - |
| CENTRALBK | 2025-05-30 | 38.94 | 4.6 | 2.2 | -22.7 | 2.35 | 27.4 | 60 | 118 | 46.7 | pocket_pivot | - |
| DIXON | 2026-04-28 | 11370.0 | 4.6 | 6.5 | -18.3 | 1.28 | 19.0 | 59 | 107 | 38.4 | pocket_pivot | - |

## NEGATIVE CONTROL: the live tagger says spring, v2 rejects it (a bounce without base / volume / trend context)

| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ACC | 2024-06-11 | 2563.6 | 2.2 | 2.2 | 12.8 | 1.01 | 22.2 | 54 | 77 | 6.7 | wyckoff_spring | pullback:triggered |
| LLOYDSME | 2025-03-07 | 1151.7 | 2.7 | -7.6 | 20.5 | 1.21 | 42.7 | 51 | 40 | 22.1 | wyckoff_spring | pocket_pivot:triggered |
| IOB | 2025-12-09 | 36.81 | -4.4 | -6.3 | -6.2 | 0.81 | 15.2 | 33 | 32 | 38.6 | wyckoff_spring | - |

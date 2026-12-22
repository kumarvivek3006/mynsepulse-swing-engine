# R-134 sequential gate test: rules fixed BEFORE the first run (23 Dec 2026)

Order: owner's file of 23 Dec 00:53 IST. One run of these rules is the test. Anything tried afterwards is labelled exploratory.

**Data.** 512 current symbols with adjusted OHLC, Dec 2018 to Dec 2026, median turnover >= Rs 5 crore. The survivor-free bhavcopy store cannot be the main sample: it holds no highs or lows before Oct 2026, so stops, targets, ATR and swing lows cannot be computed. It is run afterwards as a close-only cross-check (no sector gate: delisted names have no sector).

| Gate | Rule at the close of signal bar j |
|---|---|
| 1 Regime | India VIX 252-day percentile < 70; NIFTY 500 above its 200-day average, itself above its level 20 sessions ago; over 50 % of stocks above their own 200-day average. FII 20-day flow: NO HISTORY AVAILABLE, not applied |
| 2 Sector | sector composite 63-day return rank percentile >= 60 of 11 sectors; over 50 % of members above their 50-day average; composite above a rising 200-day average. Spring (long desk) is exempt, as ordered |
| 3 Structure | Stage 2, close above a rising 200-day average, RS line (stock / NIFTY 500) within 5 % of its 252-session high, last 3 confirmed swing lows (5-bar, 120 sessions) rising. Spring: Stage 1 or early Stage 2 and RS line above its level 20 sessions ago (higher lows cannot hold on an undercut) |
| 4 Setup | spring, event, breakout, cup-with-handle, high tight flag, flag, pullback, pocket pivot (that precedence; one open trade per symbol) |
| 5 Weekly | last completed week closes above its 20-week average, which is above its level 4 weeks earlier; 13-week return above NIFTY 500's |
| 6 Timing | signal bar volume >= 1.5x its prior 20-session average. Breakout / flag / cup / HTF: the FIRST close over the pivot, bought at the next open. Others: buy-stop 0.25 % over the bar's high, valid 2 to 5 sessions, else cancelled |
| 7 R:R | "reject or extend T1" is two rules. PRIMARY = extend: T1 = the structural target or 2R, whichever is farther. STRICT = reject when the structural target pays under 2R; reported beside it |
| 9 Exits | structural stop with the ATR buffer; half at T1 and stop to entry; from T2 (3R) trail on closes under the 20-day EMA (event: 10-day EMA from T1); time stop when under +1R; NO failed-setup exit. Costs 0.30 % round trip + 0.10 % slippage a side |

Gate 8 (size) is not tested: point-in-time fundamentals are at about 11 %. Results are per R, so size does not enter.

**Controls**, entered the same day at the open with the same stop distance in ATR, targets, time stop and trail; mean of up to 5 draws:
1. matched random: same sector, same ATR % tercile, same turnover tercile;
2. same trend: close > 50-day > 200-day, not itself a gated signal that day;
3. same sector (the regime is the same by construction);
4. no-gate baselines: (a) the same setups with gates 4 and 6 only; (b) the live linear-score engine's sized READY rows (R-117 replay) through the same exits.

A same-day control cannot see the value of standing aside. So Gate 1 is also judged by the raw result of ordinary stocks on pass days against fail days.

**Pass.** The full sequence has an edge if, on the primary rule, n >= 100 and its spread over BOTH control 1 and control 2 is above zero with a 95 % month-block interval excluding zero, and positive in both halves (split 1 Aug 2023). Otherwise it does not on this data.

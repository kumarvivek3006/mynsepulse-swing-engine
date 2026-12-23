# Setup v2: architecture (R-152 to R-158, 23 Dec 2026)

**Owner's directive** (23 Dec 2026, 17:13 IST, recorded as R-158): the seven setups are built as a **forward monitoring test** on the Surge Desk. Execution is manual only: the engine displays signals and never places an order. There is no pre-registration or backtest gate. This overrides the R-151 ruling ("no more daily-bar technical detectors"), with full awareness that R-151 measured 3,582 trades at −0.10R against matched stocks.

## Module tree (all new files)

```
surge_setup_v2/
  __init__.py             SETUPS tuple, package note
  definitions.py          N-N pivots constants, ATR / volume / RSI / MA rules, Fib formulas, candle patterns, stage, strong trend, weekly HTF, SPEC per setup
  pivot_detector.py       5-5 swing / 3-3 internal pivots, usable only when B + N <= T
  state_machine.py        FORMING -> ARMED -> FIRED -> CLOSED; ARMED -> EXPIRED / INVALIDATED; triage map
  gates.py                gate / promoter matrix, red-flag and event gates, R:R extension rule, size formula
  bos_retest.py  order_block.py  liquidity_sweep.py  fvg_fill.py  pullback.py  bo_pullback.py  wyckoff_acc.py
  orchestrator.py         daily scan of one symbol across the seven setups (detect, gate, level, size)
  watchlist_flow.py       DB tables, daily scan job, 15-minute trigger poll (live wiring)
  report_integration.py   switches, route payload (setup_v2_* namespace), scheduling
  tests/                  synth.py, cases.py (textbook bars), test_setup_v2.py (280 checks)
```

- **Pure modules:** the setup modules, definitions, pivots, gates, the state machine and the orchestrator import only numpy and the package itself.
- **Engine-touching modules:** only `watchlist_flow` (database, quotes) and `report_integration` (scheduler, ingest) reach the rest of the engine.

**Tables (self-creating, RLS on):**

- `surge_setup_v2_signals`: every candidate each day, FORMING / ARMED / REJECTED, with reasons.
- `surge_setup_v2_state`: one trackable row per symbol × setup × setup day, carrying the forward tracking fields.
- `surge_pivots_v2`: confirmed pivots, last 250 bars, universe only.
- `surge_setup_v2_heartbeat`: the last scan and the last poll.

## Switch hierarchy

| Switch | Values | Default | Effect |
|---|---|---|---|
| `SURGE_SETUP_V2_ENGINE` | off / shadow / live_ui | off | Master. off: nothing scheduled, no code runs. shadow: computed and logged, not shown. live_ui: computed, shown on /surge/setups-v2, trigger poll on. |
| `SURGE_SETUP_V2_BOS_RETEST`, `_ORDER_BLOCK`, `_LIQUIDITY_SWEEP`, `_FVG_FILL`, `_PULLBACK`, `_BO_PULLBACK`, `_WYCKOFF` | off / shadow / live_ui | follow master | Per-setup override, for example a single setup in shadow with the master off. |
| `SURGE_SETUP_V2_UI` | off / on | off | The page shows rows only when on AND the setup runs live_ui. |

There is no execute mode, and any unknown value reads as off.

**Jobs:**

- **Daily scan:** once 10 minutes after start, then Mon–Fri 19:50 IST (after the 19:30 report, outside the 19:25–19:45 window).
- **Trigger poll:** every 15 minutes, 09:15–15:30 IST, live_ui setups only.
- **Manual scan:** `POST /jobs/surge-setups-v2/scan`.
- **Read:** `GET /jobs/surge-setups-v2`.

## Collision avoidance

| Layer | Existing | v2 | Collision |
|---|---|---|---|
| Module | `surge_setup_detectors.py` (R-142), `surge_state_machine.py` (R-138) | `surge_setup_v2/` package | None. The old files are marked DIAGNOSTIC / REDUNDANT with a comment line only; they are not imported by v2. |
| Switches | `SURGE_DET_*` | `SURGE_SETUP_V2_*` | None |
| Tables | `surge_state`, `surge_state_history`, `surge_detector_signals` | `surge_setup_v2_*`, `surge_pivots_v2` | None |
| Payload | Surge report fields | Own endpoint, `setup_v2_*` keys | None. `surge_report.py` is not modified or imported. |
| UI | `/surge/detectors` | `/surge/setups-v2` (new page, one nav entry) | None |
| Trigger monitor | `surge_triggers.py` on report rows | Own 15-minute poll on `surge_setup_v2_state` | None. The same quote client is used read-only. |
| Swing Desk, D1, triage, hysteresis | unchanged | untouched | None |

Existing files changed:

- `scheduler.py`: one try/except hook, like the SUE desk's.
- `surge_routes.py`: two new routes.
- The two DIAGNOSTIC comment lines.
- `PROJECT_HANDOVER.md`.

## State mapping to the existing triage

| v2 state | Desk meaning |
|---|---|
| FORMING | WATCHLIST, showing what it is waiting for |
| ARMED | ARMED WATCHLIST, with entry, stop, T1, T2, R:R and validity visible |
| FIRED | READY TO ENTER, the buy-stop traded. The user places the order. |
| REJECTED | WATCHLIST with the rejection reason |
| EXPIRED | removed |
| INVALIDATED | Skipped tab |

### Trading rules

**Fill rule:** a buy-stop at setup-bar high + 0.25 %.

- A day that opens at or above the entry fills at the open.
- Otherwise the first trade at or above the entry fills at the entry. Intraday, that means LTP at or above the entry.

**Exits:**

- the structural stop;
- half off at T1, with the stop moved to entry;
- after T2, the rest trails at the highest high since T2 minus 2 ATR;
- the time stop at the setup's horizon.

There is no early-exit rule (R-130).

## Golden hash verification

1. **off:** `SURGE_SETUP_V2_ENGINE=off python3 test_surge_v3_whole.py` gives 46/46, golden hash fa3684fb…ab703.
2. **live_ui (and shadow):** the same run keeps the report hash identical. The only other difference is the scheduler job-list check, which sees the v2 jobs added by design (`test_setup_v2.py` group 8).
3. **Route:** the v2 endpoint uses only `setup_v2_*` keys (`test_setup_v2.py` group 17).

## Rollback

Set `SURGE_SETUP_V2_ENGINE=off` (and any per-setup override off). After the redeploy nothing is scheduled and the page shows "switched off". The tables stay and can be read later. No other desk is affected.

## Wiring guardrails, each with its tests (`surge_setup_v2/tests/test_setup_v2.py`)

| # | Guardrail | Test group (count) |
|---|---|---|
| 1 | No repainting / no look-ahead | no_lookahead (8) |
| 2 | No early-exit rule | no_early_exit (4) |
| 3 | Gate wiring | gates (94) |
| 4 | Promoter wiring | promoters (54) |
| 5 | State machine | state_machine (13) |
| 6 | Pivot confirmation | pivots (4) |
| 7 | Fill logic | fill (6) |
| 8 | Golden hash off-identical | golden_hash (4) |
| 9 | No collision | collision (30) |
| 10 | NaN handling | nan (4) |
| 11 | Fib formulas | fib (5) |
| 12 | Candle patterns | candle (8) |
| 13 | Stage 1 exception (Wyckoff only) | stage (14) |
| 14 | Liquidity floor and universe | universe (3) |
| 15 | R:R extension | rr (8) |
| — | Textbook case per setup | textbook (7) |
| — | Switches | switches (5) |
| — | End to end on Postgres | e2e (9) |

## Interpretations made where the spec was silent or self-contradictory (all recorded in R-154)

1. **"Next bar low ≤ entry"** is read as the buy-stop trading: high ≥ entry. This matches "LTP ≥ entry" in the monitor.
2. **Volume signature for LIQUIDITY_SWEEP:** the sweep or reclaim bar must have at least 1.2× the 20-day average volume.
3. **ORDER_BLOCK horizon** is 120 sessions (upper end of "60–120"). **LIQUIDITY_SWEEP** is 40, **FVG_FILL** is 60.
4. **Stops use the setup-bar ATR.**
5. **ROE is not stored:** ROCE stands in for ROE in the Wyckoff quality gate and the red flags.
6. **Corporate actions and ASM/GSM** have no data source yet, so they are never "confirmed".
7. **"Chart pattern" promoter:** ATR contraction (ATR over its value 20 bars ago < 0.85) or a Bollinger squeeze in the last 10 bars.
8. **"No overhead resistance" promoter:** no confirmed 5-5 pivot high between entry and entry + 1R.
9. **"Sector strength" promoter:** the sector's 63-day return is in the top half.
10. **"RS percentile" promoter:** RS percentile of at least 70.
11. **The trail after T2** is the highest high since T2 minus 2 ATR.

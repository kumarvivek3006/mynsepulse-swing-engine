"""
SURGE SETUP V2 (R-152..R-158, owner's directive of 23 Dec 2026 17:13 IST): seven price-action setups as a FORWARD MONITORING TEST on the Surge Desk.
Display only: the engine never places an order. Separate from surge_setup_detectors.py (R-142) and surge_state_machine.py (R-138), which stay as diagnostic references.
Architecture: docs/SETUP_V2_ARCHITECTURE.md. Switches: SURGE_SETUP_V2_ENGINE (off | shadow | live_ui), SURGE_SETUP_V2_<SETUP>, SURGE_SETUP_V2_UI (off | on).
The pure modules (definitions, pivot_detector, gates, state_machine, the seven setups, orchestrator) import nothing from the rest of the engine; only
watchlist_flow (DB, jobs, quotes) and report_integration (switches, route payload, scheduling) touch the live system.
"""
SETUPS = ("BOS_RETEST", "ORDER_BLOCK", "LIQUIDITY_SWEEP", "FVG_FILL", "PULLBACK", "BO_PULLBACK", "WYCKOFF_ACC", "BO_FVG")      # R-184: BO_FVG = breakout pullback + FVG

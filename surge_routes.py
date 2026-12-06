"""
surge_routes.py — HTTP surface of the Surge Opportunities production report (owner's order of 6 Dec 11:51 IST). Isolated like verification and Engine 2: a load failure cannot
affect the live service. Read-only apart from starting the report job; publishes nothing.

  GET  /jobs/surge-report   latest stored report (engine_settings key surge_report), or {"report": null} before the first run
  GET  /jobs/surge-live     last price / day change for the report's symbols (read-only, one batched Upstox call, 20 s cache)
  POST /jobs/surge-scan     start a report run now (background process, returns at once); 409 when a validation run is in progress
"""
from __future__ import annotations

import logging

from fastapi import HTTPException, Request          # module level: with postponed annotations FastAPI resolves `request: Request` from module globals, not from a local import

log = logging.getLogger("surge.routes")


def register(app, require_internal_key, store=None):
    @app.get("/jobs/surge-report")
    def surge_report(request: Request):
        require_internal_key(request)
        import surge_report as R
        from ingest import connect
        conn = connect()
        try:
            rep = R.read_latest(conn)
        finally:
            conn.close()
        return {"report": rep}

    @app.get("/jobs/surge-live")
    def surge_live(request: Request):
        """Last price and day change for the symbols on the stored surge report (read-only; one batched Upstox call, cached 20 s). The stored levels are never touched."""
        require_internal_key(request)
        import surge_live as SL
        import surge_report as R
        from ingest import connect
        conn = connect()
        try:
            rep = R.read_latest(conn)
            syms = SL.report_symbols(rep)
            rows: list[tuple[str, str]] = []
            if syms:
                with conn.cursor() as cur:
                    cur.execute("select symbol, upstox_instrument_key from symbols where symbol = any(%s) and upstox_instrument_key is not null", (syms,))
                    rows = [(r[0], r[1]) for r in cur.fetchall()]
        finally:
            conn.close()

        def fetch(keys):
            if store is None:
                raise RuntimeError("token store not available to the surge routes")
            from upstox_client import UpstoxClient
            return UpstoxClient(store=store).quotes(keys)
        return SL.build(rep, rows, fetch)

    @app.post("/jobs/surge-scan")
    def surge_scan(request: Request):
        require_internal_key(request)
        import e2_service
        if e2_service._running_here():
            raise HTTPException(409, "a validation run is in progress")
        return e2_service._spawn("surge_report", "manual")

"""
surge_routes.py — HTTP surface of the Surge Opportunities production report (owner's order of 6 Dec 11:51 IST). Isolated like verification and Engine 2: a load failure cannot
affect the live service. Read-only apart from starting the report job; publishes nothing.

  GET  /jobs/surge-report   latest stored report (engine_settings key surge_report), or {"report": null} before the first run
  POST /jobs/surge-scan     start a report run now (background process, returns at once); 409 when a validation run is in progress
"""
from __future__ import annotations

import logging

from fastapi import HTTPException, Request          # module level: with postponed annotations FastAPI resolves `request: Request` from module globals, not from a local import

log = logging.getLogger("surge.routes")


def register(app, require_internal_key):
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

    @app.post("/jobs/surge-scan")
    def surge_scan(request: Request):
        require_internal_key(request)
        import e2_service
        if e2_service._running_here():
            raise HTTPException(409, "a validation run is in progress")
        return e2_service._spawn("surge_report", "manual")

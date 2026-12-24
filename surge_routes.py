"""
surge_routes.py — HTTP surface of the Surge Opportunities production report (owner's order of 6 Dec 11:51 IST). Isolated like verification and Engine 2: a load failure cannot
affect the live service. Read-only apart from starting the report job; publishes nothing.

  GET  /jobs/surge-report   latest stored report (engine_settings key surge_report), or {"report": null} before the first run.
                            ?view=core|skipped|background|badges serves a slice of the same report (surge_view.py); no view = the whole report
  GET  /jobs/surge-live     last price / day change for the report's symbols (read-only, one batched Upstox call, 20 s cache)
  GET  /jobs/surge-trades   Item 9b: open and recently closed trades with events (SURGE_V3_TRADES; {"mode": "off"} when off)
  POST /jobs/surge-trades/mark   "I took this" {symbol, horizon, fill_price?, quantity?}; POST /jobs/surge-trades/close {id, exit_price?} (your own trades only)
  POST /jobs/surge-scan     start a report run now (background process, returns at once); 409 when a validation run is in progress
"""
from __future__ import annotations

import logging
import os
import threading

from fastapi import HTTPException, Request          # module level: with postponed annotations FastAPI resolves `request: Request` from module globals, not from a local import

log = logging.getLogger("surge.routes")
try:
    VIEW_CACHE_SECONDS = float(os.environ.get("SURGE_VIEW_CACHE_SECONDS", "20"))     # 0 turns the cache off
except ValueError:
    VIEW_CACHE_SECONDS = 20.0
_VIEW_CACHE: dict = {}
SV2_CACHE_SECONDS = int(os.environ.get("SV2_CACHE_SECONDS", "300") or 300)   # R-176: 5 min (was 60 s: most page loads waited ~4 s for a rebuild); a scan or poll
                                                                                    # rebuilds it at once (report_integration.GENERATION), so a fire is never hidden
_SV2_CACHE: dict = {"lock": threading.Lock(), "at": 0.0, "days": None, "full": None, "bodies": {}}


def _finite(x):
    """NaN / infinity -> None, recursively (R-162)."""
    import math
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def register(app, require_internal_key, store=None):
    @app.get("/jobs/surge-report")
    def surge_report(request: Request, view: str = ""):
        require_internal_key(request)
        import surge_view as V
        if view in V.VIEWS:
            return _cached_view(view)
        return {"report": _build_report("")}

    def _build_report(view: str):
        import surge_report as R
        from ingest import connect
        conn = connect()
        try:
            rep = R.read_latest(conn)
            if rep is not None:
                try:                                                  # intraday triggers laid over the end-of-day report; never able to fail the endpoint (merged_report never raises)
                    import surge_triggers as ST
                    rep = ST.merged_report(conn, rep)
                except Exception:                                     # noqa: BLE001
                    log.exception("surge trigger merge unavailable; end-of-day report served")
            if rep is not None and view:                              # ?view= serves a slice of the same report (surge_view.py); no view = the whole report, as before
                try:
                    import surge_view as V
                    flags = V.data_flags(conn) if view in ("skipped", "badges") else None
                    rep = V.shape(rep, view, flags)
                except Exception:                                     # noqa: BLE001
                    log.exception("surge report view unavailable; the whole report is served")
        finally:
            conn.close()
        return rep

    def _cached_view(view: str):
        """A view is built once per VIEW_CACHE_SECONDS and served as ready-made bytes: the bursts of three or four simultaneous page loads that held the pooled database
        connections and the interpreter for 5-15 s each (known issue 54) become one build; concurrent callers wait for it instead of repeating it."""
        import json
        import time
        from fastapi import Response
        from fastapi.encoders import jsonable_encoder
        slot = _VIEW_CACHE.setdefault(view, {"lock": threading.Lock(), "at": 0.0, "body": None})
        with slot["lock"]:
            if slot["body"] is not None and time.monotonic() - slot["at"] < VIEW_CACHE_SECONDS:
                return Response(content=slot["body"], media_type="application/json", headers={"x-surge-view-cache": "hit"})
            rep = _build_report(view)
            try:
                body = json.dumps({"report": rep}, default=jsonable_encoder, allow_nan=False, separators=(",", ":")).encode()
            except Exception:                                         # noqa: BLE001
                log.exception("surge view could not be serialised once; served the ordinary way")
                return {"report": rep}
            if rep is not None:
                slot["at"], slot["body"] = time.monotonic(), body
            return Response(content=body, media_type="application/json", headers={"x-surge-view-cache": "miss"})

    @app.get("/jobs/surge-trigger-check")
    def surge_trigger_status(request: Request):
        """What the intraday trigger monitor did last (heartbeat) and every trigger stored for the latest report. Read-only."""
        require_internal_key(request)
        import surge_report as R
        import surge_triggers as ST
        from datetime import date
        from ingest import connect
        conn = connect()
        try:
            store = ST.PgStore(conn)
            store.ensure()
            rep = R.read_latest(conn)
            as_of = date.fromisoformat(str((rep or {}).get("as_of"))[:10]) if rep and rep.get("as_of") else None
            states = list(store.states(as_of).values()) if as_of else []
            return {"mode": ST.MODE, "report_as_of": str(as_of) if as_of else None, "last_check": store.read_heartbeat(),
                    "states": [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in s.items() if k != "levels"} for s in states]}
        finally:
            conn.close()

    @app.post("/jobs/surge-trigger-check")
    def surge_trigger_run(request: Request):
        """Run one monitoring poll now. Refuses outside 09:15-15:30 IST on a trading day (an off-hours quote is the previous close and must never fire a trigger)."""
        require_internal_key(request)
        import surge_triggers as ST
        from ingest import connect
        if store is None:
            raise HTTPException(503, "token store not available to the surge routes")

        def fetch(keys):
            from upstox_client import UpstoxClient
            return UpstoxClient(store=store).quotes(keys)
        conn = connect()
        try:
            from datetime import datetime
            import market_calendar as MC
            now = datetime.now(ST.IST)
            if MC.is_trading_holiday(conn, now.date()):
                return {"status": "skipped", "reason": "market_holiday", "at": now.isoformat()}
            return ST.run(conn, fetch, now)
        finally:
            conn.close()

    @app.get("/jobs/surge-live")
    def surge_live(request: Request, desk: str = ""):
        """Last price and day change for the symbols on the stored surge report (read-only; one batched Upstox call, cached 20 s). The stored levels are never touched.
        R-171: ?desk=surge prices the Surge Desk's own symbols instead (armed / fired / latest scan rows), with its own cache; no parameter = the Swing Desk, as before."""
        require_internal_key(request)
        import surge_live as SL
        import surge_report as R
        from ingest import connect
        if (desk or "").strip().lower() == "surge":
            conn = connect()
            try:
                ssyms = SL.surge_desk_symbols(conn)
                srows: list[tuple[str, str]] = []
                if ssyms:
                    with conn.cursor() as cur:
                        cur.execute("select symbol, upstox_instrument_key from symbols where symbol = any(%s) and upstox_instrument_key is not null", (ssyms,))
                        srows = [(r[0], r[1]) for r in cur.fetchall()]
            finally:
                conn.close()

            def sfetch(keys):
                if store is None:
                    raise RuntimeError("token store not available to the surge routes")
                from upstox_client import UpstoxClient
                return UpstoxClient(store=store).quotes(keys)
            return SL.build(None, srows, sfetch, extra_symbols=ssyms, cache=SL._cache_surge, cap=SL.SURGE_MAX_SYMBOLS)
        conn = connect()
        try:
            rep = R.read_latest(conn)
            import surge_trades as TR
            held = TR.open_symbols(conn)                          # open trades are priced even when today's report no longer lists the symbol
            syms = SL.report_symbols(rep, held)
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
        return SL.build(rep, rows, fetch, extra_symbols=held)

    @app.get("/jobs/surge-setups-v2")
    def surge_setups_v2_read(request: Request, days: int = 5, view: str = ""):
        """R-152: setup v2 forward-monitoring rows (setup_v2_* namespace). Rows only for live_ui setups with SURGE_SETUP_V2_UI=on. Display only: no order is ever placed.
        R-162: ?view= serves one page's slice (desk | open | forming | skipped | activity | health); no view = everything, as before. The whole payload is built at
        most once per SV2_CACHE_SECONDS and shared by every caller, and each slice is serialised once (NaN refused, never sent)."""
        import json
        import time
        from fastapi import Response
        from fastapi.encoders import jsonable_encoder
        require_internal_key(request)
        from surge_setup_v2 import report_integration as SV2
        v = (view or "").strip().lower()
        if v and v not in SV2.VIEWS:
            return Response(content=json.dumps({"error": f"unknown view {v}", "views": sorted(SV2.VIEWS)}), status_code=400, media_type="application/json")
        with _SV2_CACHE["lock"]:
            if (_SV2_CACHE["full"] is None or time.monotonic() - _SV2_CACHE["at"] >= SV2_CACHE_SECONDS or _SV2_CACHE["days"] != days
                    or _SV2_CACHE.get("gen") != SV2.GENERATION[0]):
                from ingest import connect
                conn = connect()
                try:
                    _SV2_CACHE["full"] = SV2.read_payload(conn, days)
                finally:
                    conn.close()
                _SV2_CACHE.update({"at": time.monotonic(), "days": days, "bodies": {}, "gen": SV2.GENERATION[0]})
            body = _SV2_CACHE["bodies"].get(v)
            if body is None:
                sl = SV2.slice_payload(_SV2_CACHE["full"], v)
                try:
                    body = json.dumps(sl, default=jsonable_encoder, allow_nan=False, separators=(",", ":")).encode()
                except ValueError:                                    # a NaN / infinity in a row: sent as null and logged, never a broken page
                    log.warning("SURGE|SETUPV2|READ non-finite number in view %r: sent as null", v or "all")
                    body = json.dumps(_finite(jsonable_encoder(sl)), allow_nan=False, separators=(",", ":")).encode()
                _SV2_CACHE["bodies"][v] = body
        return Response(content=body, media_type="application/json")

    @app.post("/jobs/surge-setups-v2/scan")
    def surge_setups_v2_scan(request: Request):
        """R-152: run the setup v2 daily scan now (same job as the 19:50 IST slot). Refuses when every setup is off."""
        require_internal_key(request)
        from surge_setup_v2 import report_integration as SV2
        out = SV2.scan_job()
        _SV2_CACHE["full"] = None                                             # the next read shows the new scan
        return out

    @app.get("/jobs/surge-detectors")
    def surge_detectors_read(request: Request, days: int = 1):
        """R-131: the parallel detectors' stored candidates (shadow, read-only) with each detector's switch state. Empty lists when never switched on."""
        require_internal_key(request)
        import surge_detectors as DET
        from ingest import connect
        conn = connect()
        try:
            return DET.read_signals(conn, days)
        finally:
            conn.close()

    @app.get("/jobs/surge-trades")
    def surge_trades_read(request: Request):
        """Item 9b: open and recently closed trades with their event log and trail-history line; origin auto = "algorithmic", user = "your trade". {"mode": "off"} with the switch off."""
        require_internal_key(request)
        import surge_trades as TR
        if TR.mode() == "off":
            return {"mode": "off", "trades": []}
        from ingest import connect
        conn = connect()
        try:
            return TR.read_trades(conn)
        finally:
            conn.close()

    @app.post("/jobs/surge-trades/mark")
    async def surge_trades_mark(request: Request):
        """"I took this": body {symbol, horizon, fill_price?, quantity?}. Opens the USER trade at the card's original levels (entry = the fill when given). 409 with a reason when refused."""
        require_internal_key(request)
        import surge_trades as TR
        try:
            body = await request.json()
        except Exception:                                         # noqa: BLE001
            raise HTTPException(400, "body must be JSON {symbol, horizon, fill_price?}")
        sym, hn = str((body or {}).get("symbol") or "").strip().upper(), str((body or {}).get("horizon") or "").strip().lower()
        if not sym or hn not in ("near", "medium", "long"):
            raise HTTPException(400, "symbol and horizon (near|medium|long) are required")
        from ingest import connect
        conn = connect()
        try:
            return TR.mark(conn, sym, hn, (body or {}).get("fill_price"), quantity=(body or {}).get("quantity"))
        except TR.MarkError as exc:
            raise HTTPException(409, {"code": exc.code, "message": str(exc)})
        finally:
            conn.close()

    @app.post("/jobs/surge-trades/close")
    async def surge_trades_close(request: Request):
        """The trader's own exit of a USER trade: body {id, exit_price?}. Algorithmic trades cannot be closed by hand."""
        require_internal_key(request)
        import surge_trades as TR
        try:
            body = await request.json()
            tid = int((body or {}).get("id"))
        except Exception:                                         # noqa: BLE001
            raise HTTPException(400, "body must be JSON {id, exit_price?}")
        from ingest import connect
        conn = connect()
        try:
            return TR.user_close(conn, tid, (body or {}).get("exit_price"))
        except TR.MarkError as exc:
            raise HTTPException(409, {"code": exc.code, "message": str(exc)})
        finally:
            conn.close()

    @app.post("/jobs/surge-scan")
    def surge_scan(request: Request):
        require_internal_key(request)
        import e2_service
        if e2_service._running_here():
            raise HTTPException(409, "a validation run is in progress")
        return e2_service._spawn("surge_report", "manual")

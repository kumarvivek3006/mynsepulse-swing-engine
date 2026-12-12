"""
surge_shadow_store.py — surge_shadow_rows: the shadow output kept long enough to read a 20-session forward shadow (owner's ruling of 12 Dec 2026, 03:51 IST).

Railway keeps about six days of logs; a 20-session forward shadow needs the lines for weeks. With SURGE_P0_PERSIST = on, every shadow line this process logs is also kept as a row.
  * ADD-ONLY: the only writes are INSERTs of new rows (plus the retention delete below). Nothing is updated; nothing live READS this table (a test greps the source tree to prove it).
  * It captures the lines the shadow components ALREADY log, by a logging handler: `SURGE|V3|...` (Layers 10-12, taxonomy, confluence), D1 (`HARDZERO|CONVERT|SURFACED|DISMISS|P0|SUMMARY`) and D2 (`SIZE|`,
    `P0|SIZESUMMARY|`). No component's code changes, so with the switch off (the default) not one byte of behaviour differs, and with it on the report JSON is untouched: the rows are written AFTER the report is stored.
  * SELF-CREATING: `create table if not exists`, nobody runs SQL.
  * 90-DAY ROLLING RETENTION (SURGE_SHADOW_RETENTION_DAYS), one daily cleanup job (`surge_shadow_cleanup`), registered only when persistence is on.
  * FAIL LOUDLY, NEVER FATALLY: a failed write logs `SURGE|SHADOW|ERROR` and keeps the buffer for the next flush (capped); it can never fail a report, a monitor poll or a publish.
Rows are flushed by the report process at its end, and by the scheduler process every few minutes (`surge_shadow_flush`) for what the trigger monitor and the Event Desk logged there.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import date

log = logging.getLogger("surge.shadow_store")
TABLE = "surge_shadow_rows"
ENV = "SURGE_P0_PERSIST"
RETENTION_DAYS = int(os.environ.get("SURGE_SHADOW_RETENTION_DAYS", "90"))
MAX_BUFFER = int(os.environ.get("SURGE_SHADOW_MAX_BUFFER", "100000"))
KINDS = ("SURGE|CMP|", "SURGE|V3|", "SURGE|HARDZERO|", "SURGE|CONVERT|", "SURGE|SURFACED|", "SURGE|DISMISS|", "SURGE|P0|", "SURGE|SIZE|")
RUN_ID = uuid.uuid4().hex[:12]

DDL = (f"""create table if not exists {TABLE} (
  id         bigserial primary key,
  created_at timestamptz not null default now(),
  run_id     text not null,
  source     text not null,
  kind       text not null,
  as_of      date,
  horizon    text,
  symbol     text,
  payload    jsonb not null
)""", f"create index if not exists {TABLE}_created_idx on {TABLE} (created_at)", f"create index if not exists {TABLE}_kind_asof_idx on {TABLE} (kind, as_of)")


def _mode() -> str:
    v = os.environ.get(ENV, "off").strip().lower()
    if v not in ("off", "on"):
        log.error("%s=%r is not off|on; using off", ENV, v)
        return "off"
    return v


ON = _mode() == "on"
_buf: list[tuple] = []
_lock = threading.Lock()
_dropped = 0
_handler = None


def parse(line: str):
    """(kind, payload dict, as_of, horizon, symbol) from one shadow log line, or None if it is not one (no JSON body, or not a shadow kind)."""
    if not line.startswith(KINDS):
        return None
    k = line.find("|{")
    if k < 0:
        return None
    try:
        payload = json.loads(line[k + 1:])
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    kind = line[:k]
    d = payload.get("d") or payload.get("as_of")
    try:
        as_of = date.fromisoformat(str(d)[:10]) if d else None
    except ValueError:
        as_of = None
    h = payload.get("h") or payload.get("horizon")
    s = payload.get("s") or payload.get("symbol")
    return kind, payload, as_of, (None if h is None else str(h)), (None if s is None else str(s))


class _Handler(logging.Handler):
    def emit(self, record):                                    # never raises into the caller
        global _dropped
        try:
            p = parse(record.getMessage())
            if p is None:
                return
            with _lock:
                if len(_buf) >= MAX_BUFFER:
                    del _buf[0]
                    _dropped += 1
                _buf.append(p)
        except Exception:                                      # noqa: BLE001
            pass


def install() -> bool:
    """Attach the capture handler to the root logger once; only when persistence is on."""
    global _handler
    if not ON or _handler is not None:
        return _handler is not None
    _handler = _Handler(level=logging.INFO)
    logging.getLogger().addHandler(_handler)
    return True


def pending() -> int:
    with _lock:
        return len(_buf)


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for stmt in DDL:
            cur.execute(stmt)
    conn.commit()


def flush(conn=None, source: str = "surge") -> dict:
    """Write the buffered rows (INSERT only). Own connection when none is given. Returns {written, pending, dropped, error?}; never raises."""
    global _dropped
    if not ON:
        return {"written": 0, "pending": 0, "dropped": 0, "mode": "off"}
    with _lock:
        rows = list(_buf)
    if not rows:
        return {"written": 0, "pending": 0, "dropped": _dropped}
    own = conn is None
    try:
        if own:
            import ingest
            conn = ingest.connect()
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.executemany(f"insert into {TABLE} (run_id, source, kind, as_of, horizon, symbol, payload) values (%s, %s, %s, %s, %s, %s, %s::jsonb)",
                            [(RUN_ID, source, k, a, h, s, json.dumps(p, default=str)) for k, p, a, h, s in rows])
        conn.commit()
        with _lock:
            del _buf[:len(rows)]                               # exactly the rows written; lines logged meanwhile stay for the next flush
        return {"written": len(rows), "pending": pending(), "dropped": _dropped}
    except Exception as exc:                                   # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                      # noqa: BLE001
            pass
        log.error("SURGE|SHADOW|ERROR could not write %d shadow rows (kept for the next flush): %s: %s", len(rows), type(exc).__name__, str(exc)[:200])
        return {"written": 0, "pending": pending(), "dropped": _dropped, "error": f"{type(exc).__name__}"}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:                                  # noqa: BLE001
                pass


def cleanup(conn=None, days: int | None = None) -> dict:
    """The daily retention job: delete rows older than `days` (default 90). Never raises."""
    if not ON:
        return {"deleted": 0, "mode": "off"}
    days = RETENTION_DAYS if days is None else int(days)
    own = conn is None
    try:
        if own:
            import ingest
            conn = ingest.connect()
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute(f"delete from {TABLE} where created_at < now() - make_interval(days => %s)", (days,))
            n = cur.rowcount
        conn.commit()
        log.info("SURGE|SHADOW|CLEANUP deleted %d rows older than %d days", n, days)
        return {"deleted": n, "days": days}
    except Exception as exc:                                   # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                      # noqa: BLE001
            pass
        log.error("SURGE|SHADOW|ERROR cleanup failed: %s: %s", type(exc).__name__, str(exc)[:200])
        return {"deleted": 0, "error": f"{type(exc).__name__}"}
    finally:
        if own and conn is not None:
            try:
                conn.close()
            except Exception:                                  # noqa: BLE001
                pass


def schedule(scheduler, guarded, tz) -> None:
    """Registered only with SURGE_P0_PERSIST=on: flush every 5 minutes (what the monitor and the Event Desk logged in this process), cleanup daily 03:40."""
    if not ON:
        log.info("surge_shadow_rows not scheduled (SURGE_P0_PERSIST=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    scheduler.add_job(guarded, CronTrigger(minute="*/5", timezone=tz), args=["surge_shadow_flush", lambda: flush(source="scheduler")], id="surge_shadow_flush",
                      replace_existing=True, misfire_grace_time=120, coalesce=True, max_instances=1)
    scheduler.add_job(guarded, CronTrigger(hour="3", minute="40", timezone=tz), args=["surge_shadow_cleanup", cleanup], id="surge_shadow_cleanup",
                      replace_existing=True, misfire_grace_time=3600, coalesce=True, max_instances=1)
    log.info("Scheduled surge_shadow_flush every 5 min and surge_shadow_cleanup daily 03:40 IST (SURGE_P0_PERSIST=on, retention %d days)", RETENTION_DAYS)


install()

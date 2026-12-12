"""
test_data_integrity_live.py — the live read of the data flags (owner, 12 Dec 2026 17:35 IST). python test_data_integrity_live.py   (synthetic market; no database: the flag reader is given a stub connection)
  1. the mode: SURGE_V3_DQ overrides, else the Phase 1 master; invalid = off
  2. off: nothing is touched, the report is the same bytes with and without the flags present
  3. shadow: counted and logged, nothing excluded
  4. on: the quarantined symbol is never surfaced and is counted as data_quarantined; a window that does not contain the as-of day does not exclude; the phantom delivery dates are dropped from ctx.delivery
  5. a failure inside live_apply is logged at ERROR and the report runs
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in [k for k in os.environ if k.startswith("SURGE_")]:
    os.environ.pop(k, None)
import data_integrity as DI
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    PASS += bool(cond)
    FAIL += not cond
    print(("  ok    " if cond else "  FAIL  ") + name + ("" if cond else f"   [{detail}]"))


class Cur:
    def __init__(self, rows): self.rows = rows
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, *a, **k): pass
    def fetchall(self): return self.rows


class Conn:
    def __init__(self, rows): self.rows = rows
    def cursor(self): return Cur(self.rows)
    def rollback(self): pass


class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append((r.levelno, r.getMessage()))


cap = Cap()
logging.getLogger("data_integrity").addHandler(cap)
logging.getLogger("data_integrity").setLevel(logging.INFO)

print("1. the mode")
check("nothing set: off", DI.live_mode({}) == "off")
check("follows the Phase 1 master", DI.live_mode({"SURGE_V3_PHASE1": "on"}) == "on" and DI.live_mode({"SURGE_V3_PHASE1": "shadow"}) == "shadow")
check("SURGE_V3_DQ overrides the master both ways", DI.live_mode({"SURGE_V3_PHASE1": "on", "SURGE_V3_DQ": "off"}) == "off" and DI.live_mode({"SURGE_V3_DQ": "on"}) == "on")
check("an invalid value is off", DI.live_mode({"SURGE_V3_DQ": "yes"}) == "off")

data = SM.make_market(n_stocks=40, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * f


def fresh():
    return SD.SurgeCtx(panels=BT.build_panels(data), data=data)


def digest(out):
    return hashlib.sha256(json.dumps(out, default=str).encode()).hexdigest()


base_ctx = fresh()
base = R.compute(base_ctx)
surfaced = sorted({r["symbol"] for h in base["horizons"].values() for r in h["ready"] + h["watchlist"]})
check("the synthetic market surfaces rows to test with", len(surfaced) >= 3, str(surfaced))
target = surfaced[0]
as_of = base_ctx.day(len(base_ctx.panels.cal) - 1)
rows_in = [("quarantine_pair", target, as_of - timedelta(days=90), as_of + timedelta(days=380), "test"),
           ("quarantine_pair", surfaced[1], as_of - timedelta(days=600), as_of - timedelta(days=300), "expired window")]
phantom = [as_of - timedelta(days=3), as_of - timedelta(days=9)]
rows_in += [("phantom_delivery_date", None, d, d, "test") for d in phantom]
conn = Conn(rows_in)

print("2. off")
c = fresh()
r = DI.live_apply(conn, c, "off")
check("off returns at once and sets nothing", r == {"mode": "off"} and not c.quarantined)
check("the report is byte-identical to the one computed without the hook", digest(R.compute(c)) == digest(base))

print("3. shadow")
c = fresh()
c.delivery = {target: (np.array([np.datetime64(d, "D") for d in phantom] + [np.datetime64(as_of, "D")]), np.array([50.0, 60.0, 70.0]))}
r = DI.live_apply(conn, c, "shadow")
check("shadow counts the quarantined symbol and the phantom rows", r["quarantined"] == [target] and r["delivery_rows_dropped"] == 2, str(r))
check("shadow excludes nothing: ctx.quarantined empty, delivery unchanged, report identical", not c.quarantined and len(c.delivery[target][0]) == 3 and digest(R.compute(c)) == digest(base))

print("4. on")
c = fresh()
c.delivery = {target: (np.array([np.datetime64(d, "D") for d in phantom] + [np.datetime64(as_of, "D")]), np.array([50.0, 60.0, 70.0]))}
cap.lines.clear()
r = DI.live_apply(conn, c, "on")
check("the symbol whose window contains the as-of day is quarantined; the expired window is not", c.quarantined == frozenset([target]) and surfaced[1] not in c.quarantined, str(c.quarantined))
check("the phantom delivery dates are dropped and the real one kept", len(c.delivery[target][0]) == 1 and c.delivery[target][0][0] == np.datetime64(as_of, "D") and float(c.delivery[target][1][0]) == 70.0)
check("a DQ|LIVE| line says what happened", any(m.startswith("DQ|LIVE|on") and target in m for _, m in cap.lines))
out = R.compute(c)
now = {r_["symbol"] for h in out["horizons"].values() for r_ in h["ready"] + h["watchlist"]}
check("the quarantined symbol is not surfaced on any horizon", target not in now, str(now & {target}))
check("every other surfaced symbol is still surfaced", (set(surfaced) - {target}) <= now, str(set(surfaced) - {target} - now))
check("the skipped symbol is counted as data_quarantined on the horizons that would have reached it", any(h["counts"].get("data_quarantined") for h in out["horizons"].values()), str([h["counts"] for h in out["horizons"].values()][:1]))

print("5. a failure")
class Bad(Conn):
    def cursor(self): raise RuntimeError("boom")
cap.lines.clear()
c = fresh()
r = DI.live_apply(Bad([]), c, "on")
check("logged at ERROR, no exclusion, no exception", any(lv >= logging.ERROR and "DQ|LIVE|ERROR" in m for lv, m in cap.lines) or "error" in r)
check("the report still runs and equals the baseline", digest(R.compute(c)) == digest(base))
print("6. the history-extension job (gated)")
check("off by default: the job does nothing and schedules nothing", DI.run_extend() == {"skipped": "DQ_EXTEND_HISTORY=off"} and not DI.extend_enabled())
class Sched:
    def __init__(self): self.jobs = []
    def add_job(self, fn, trig, **kw): self.jobs.append(kw.get("id"))
from zoneinfo import ZoneInfo
sc = Sched()
DI.schedule_extend(sc, lambda *a: None, ZoneInfo("Asia/Calcutta"))
check("nothing registered while off", sc.jobs == [])
os.environ["DQ_EXTEND_HISTORY"] = "on"
DI.schedule_extend(sc, lambda *a: None, ZoneInfo("Asia/Calcutta"))
check("on: one start-up run and a Mon-Fri 20:00 retry", sorted(sc.jobs) == ["history_extension", "history_extension_once"], str(sc.jobs))

import ingest
import upstox_client as UC


class FConn:
    def __init__(self, last): self.last, self.logged, self.closed = last, [], False
    def cursor(self): return FCur(self)
    def commit(self): pass
    def rollback(self): pass
    def close(self): self.closed = True


class FCur(Cur):
    def __init__(self, c): self.c, self.rows = c, []
    def execute(self, q, *a):
        self.rows = [self.c.last] if "from ingestion_runs" in q else []
    def fetchone(self): return self.rows[0] if self.rows else None


def run_with(last, token, ext=None):
    fc = FConn(last)
    keep = (ingest.connect, ingest._run_log, UC.TokenStore.valid_token, DI.extend_history, DI._extend_stats)
    ingest.connect = lambda: fc
    ingest._run_log = lambda conn, job, status, rows=0, error=None: fc.logged.append((job, status, rows, error))
    UC.TokenStore.valid_token = lambda self: token
    stats = iter([{"rows": 100, "first": "2023-08-29", "last": "2026-12-11", "sessions": 5, "symbols": 2}, {"rows": 180, "first": "2018-01-01", "last": "2026-12-11", "sessions": 9, "symbols": 2}])
    DI._extend_stats = lambda conn: next(stats)
    DI.extend_history = ext or (lambda conn, client: {"target_start": "2018-12-12", "symbols_to_extend": 2, "symbols_extended": 2, "seam_mismatch": [], "no_older_data": [], "failed": []})
    try:
        return DI.run_extend(), fc
    finally:
        ingest.connect, ingest._run_log, UC.TokenStore.valid_token, DI.extend_history, DI._extend_stats = keep


os.environ["DQ_EXTEND_HISTORY"] = "on"
r, fc = run_with(None, None)
check("no token: waits, logs a failed run 'waiting_for_token', fetches nothing", r == {"status": "waiting_for_token"} and fc.logged == [("history_extension", "failed", 0, "waiting_for_token")] and fc.closed, str((r, fc.logged)))
r, fc = run_with(("success",), "tok")
check("a previous success: says so and does nothing", r == {"status": "already_complete"} and not fc.logged)
cap.lines.clear()
r, fc = run_with(("failed",), "tok")
check("token valid: runs, reports before / after, logs the run as success", r["status"] == "success" and r["bars_added"] == 80 and r["before"]["first"] == "2023-08-29" and r["after"]["first"] == "2018-01-01" and fc.logged[-1][1] == "success", str(r))
check("a DQ|EXTEND|SUMMARY line carries the numbers", any("DQ|EXTEND|SUMMARY" in m and "2018-01-01" in m for _, m in cap.lines))
r, fc = run_with(("failed",), "tok", ext=lambda conn, client: {"target_start": "x", "symbols_to_extend": 2, "symbols_extended": 1, "seam_mismatch": [], "no_older_data": [], "failed": ["ABC"]})
check("a symbol that failed makes the run 'failed' (retried at 20:00), not success", r["status"] == "partial" and fc.logged[-1][1] == "failed", str((r, fc.logged)))
os.environ.pop("DQ_EXTEND_HISTORY")
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

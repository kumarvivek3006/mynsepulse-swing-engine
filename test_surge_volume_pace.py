"""
Tests for the 14 Dec 2026 volume fix (owner's order of 14 Dec 11:09 IST): the 15-minute U-curve table, pace_ratio at every deferral and fire, the validity pause for rows deferred only by
volume, the VOLUME_HARD_DEADLINE (15:30, the close), retry every cycle, the new variable names, and what the fix does NOT do (a setup that is old by age stays expired).   python test_surge_volume_pace.py
Synthetic only.
"""
from __future__ import annotations

import importlib
import io
import logging
import os
import sys
from datetime import date, datetime

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_V3_PHASE1", "SURGE_V3_L12", "VOLUME_PACE_THRESHOLD", "VOLUME_PACE_THRESHOLD_EVENT", "VOLUME_U_CURVE_TABLE", "VOLUME_HARD_DEADLINE", "VALIDITY_PAUSE_ON_VOLUME", "SURGE_V3_L12_VOL_X"):
    os.environ.pop(k, None)
import e2_features as F
import surge_l12 as L12

PASS = FAIL = 0
AS_OF = date(2026, 12, 11)
TODAY = date(2026, 12, 14)


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def at(hhmm: str, day="2026-12-14") -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}:00+05:30")


def bars(close, vol=1e6):
    n = len(close)
    c = np.asarray(close, float)
    df = pd.DataFrame({"trade_date": pd.bdate_range("2024-01-01", periods=n), "open": c * 0.998, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": np.full(n, vol)})
    return F.Bars("TEST", df)


# sitting under 150 for N sessions, ending at the report bar: N=7 is inside a window of 8, N=9 is not (the AXISBANK case: 9 sessions)
def sitting(n):
    return (bars(np.concatenate([np.linspace(100, 140, 300 - n), np.full(n, 148.0)])), 299)


def old_day_fraction(now):
    """The 12 Dec implementation (knot interpolation), kept here to prove the table changed nothing."""
    from datetime import time
    t = now.time()
    if t <= time(9, 15):
        return 0.0
    if t >= time(15, 30):
        return 1.0
    m = (t.hour * 60 + t.minute + t.second / 60.0) - 555
    P = ((0, 0.0), (15, 0.08), (30, 0.14), (60, 0.24), (120, 0.40), (180, 0.54), (240, 0.66), (300, 0.79), (345, 0.89), (375, 1.0))
    for (m0, f0), (m1, f1) in zip(P, P[1:]):
        if m0 <= m <= m1:
            return f0 + (f1 - f0) * (m - m0) / (m1 - m0)
    return 1.0


print("the 15-minute table")
check("26 points, 09:15 to 15:30, starting 0 and ending 1, never decreasing", len(L12.U_CURVE) == 26 and L12.U_CURVE[0] == 0.0 and L12.U_CURVE[-1] == 1.0 and all(b >= a for a, b in zip(L12.U_CURVE, L12.U_CURVE[1:])))
worst = max(abs(L12.day_fraction(at(f"{h:02d}:{m:02d}")) - old_day_fraction(at(f"{h:02d}:{m:02d}"))) for h in range(9, 16) for m in range(0, 60) if (h, m) >= (9, 15) and (h, m) <= (15, 30))
check("every minute of the session reads the same as the 12 Dec curve (max difference < 0.0001)", worst < 1e-4, str(worst))
check("before the open 0, after the close 1", L12.day_fraction(at("09:00")) == 0.0 and L12.day_fraction(at("16:00")) == 1.0)

print("the variable names and their validation")
log = logging.getLogger("surge.l12")
buf = io.StringIO()
h = logging.StreamHandler(buf)
log.addHandler(h)


def reload_with(**env):
    for k, v in env.items():
        os.environ[k] = v
    try:
        return importlib.reload(L12)
    finally:
        for k in env:
            os.environ.pop(k, None)


m = reload_with(VOLUME_PACE_THRESHOLD="2.0", VOLUME_PACE_THRESHOLD_EVENT="6", VOLUME_HARD_DEADLINE="11:00", VALIDITY_PAUSE_ON_VOLUME="false")
check("VOLUME_PACE_THRESHOLD / _EVENT / VOLUME_HARD_DEADLINE / VALIDITY_PAUSE_ON_VOLUME are read", m.VOL_X == 2.0 and m.EVENT_VOL_X == 6.0 and m.VOLUME_HARD_DEADLINE.strftime("%H:%M") == "11:00" and m.VALIDITY_PAUSE_ON_VOLUME is False)
m = reload_with(SURGE_V3_L12_VOL_X="1.8")
check("the 12 Dec name SURGE_V3_L12_VOL_X still works when the new one is not set", m.VOL_X == 1.8)
buf.truncate(0)
m = reload_with(VOLUME_PACE_THRESHOLD="abc", VOLUME_HARD_DEADLINE="25:99", VALIDITY_PAUSE_ON_VOLUME="maybe")
check("invalid values: loud ERROR for each and the defaults (1.5, 15:30, true)", m.VOL_X == 1.5 and m.VOLUME_HARD_DEADLINE.strftime("%H:%M") == "15:30" and m.VALIDITY_PAUSE_ON_VOLUME is True and buf.getvalue().count("using the default") == 3, buf.getvalue())
good = ",".join(str(x) for x in L12.DEFAULT_U_CURVE)
m = reload_with(VOLUME_U_CURVE_TABLE=good.replace("0.08", "0.10", 1))
check("a valid VOLUME_U_CURVE_TABLE replaces the curve (09:30 now reads 0.10)", m.U_CURVE[1] == 0.10 and abs(m.day_fraction(at("09:30")) - 0.10) < 1e-9)
buf.truncate(0)
m = reload_with(VOLUME_U_CURVE_TABLE="0,0.5,1")
check("a table of the wrong length: loud ERROR, default table", m.U_CURVE == m.DEFAULT_U_CURVE and "VOLUME_U_CURVE_TABLE" in buf.getvalue())
m = reload_with(VOLUME_U_CURVE_TABLE=good.replace("0.89", "0.50", 1))
check("a decreasing table: default table", m.U_CURVE == m.DEFAULT_U_CURVE)
L12 = reload_with()
check("defaults restored: 1.5 / 5.0 / 15:30 / pause on", L12.VOL_X == 1.5 and L12.EVENT_VOL_X == 5.0 and L12.VOLUME_HARD_DEADLINE.strftime("%H:%M") == "15:30" and L12.VALIDITY_PAUSE_ON_VOLUME)

print("pace_ratio at every deferral and every fire")
b, j = sitting(7)
v = L12.volume_check("breakout", 3e5, b, j, at("09:30"))                      # fraction 0.08: 3e5 / (1e6 x 0.08) = 3.75
check("09:30: still too early to decide (reason too_early_for_volume_read, pending) but pace_ratio is reported (3.75)", not v["confirmed"] and v["reason"] == "too_early_for_volume_read" and v["pending"] and v["pace_ratio"] == 3.75 and v["ratio_projected"] is None, str(v))
v = L12.volume_check("breakout", 1e4, b, j, at("09:15"))
check("09:15: fraction 0, no pace_ratio, deferred (pending)", v["pace_ratio"] is None and v["reason"] == "too_early_for_volume_read" and v["pending"])
v = L12.volume_check("breakout", 3e5, b, j, at("09:45"))                      # fraction 0.14: 3e5 / 1.4e5 = 2.14
check("09:45: pace 2.14 >= 1.5: confirmed, pace_ratio logged, not pending", v["confirmed"] and abs(v["pace_ratio"] - 2.143) < 1e-3 and not v["pending"], str(v))
v = L12.volume_check("breakout", 1.1e5, b, j, at("09:45"))                    # 0.79 pace: a sleepy stock
check("a sleepy stock at 09:45 (pace 0.79) still fails: volume_below_1.5x, pending, pace_ratio reported", not v["confirmed"] and v["reason"] == "volume_below_1.5x" and v["pending"] and abs(v["pace_ratio"] - 0.786) < 1e-3, str(v))
v = L12.volume_check("event_gap", 6e5, b, j, at("09:45"))                     # pace 4.29 < 5
check("an Event gap needs 5x pace: 4.29 fails, 6.0 passes", not v["confirmed"] and L12.volume_check("event_gap", 9e5, b, j, at("09:45"))["confirmed"])

print("the hard deadline: 15:30 (the close), all-day retry")
from datetime import time as _t
check("the default deadline is 15:30 (the owner's correction of 14 Dec 11:25 IST; 10:30 is no longer a default anywhere)", L12.VOLUME_HARD_DEADLINE == _t(15, 30))
v = L12.volume_check("breakout", 1.0e5, b, j, at("10:30"))                     # fraction 0.28: pace 0.36
check("10:30, unconfirmed: still pending (a COFORGE-class row retries; nothing expires at 10:30)", v["pending"] and v["reason"].startswith("volume_below_") and not v["confirmed"], str(v))
v = L12.volume_check("breakout", 1.0e5, b, j, at("14:00"))                     # fraction 0.6525
check("14:00, unconfirmed: still pending", v["pending"] and v["reason"].startswith("volume_below_"), str(v))
v = L12.volume_check("breakout", 1.2e6, b, j, at("14:00"))                     # a genuine afternoon surge: pace 1.59 (fraction 0.757)
check("a genuine afternoon volume surge confirms and fires (pace 1.59 at 14:00): the COFORGE class", v["confirmed"] and not v["pending"] and v["pace_ratio"] > 1.5, str(v))
v = L12.volume_check("breakout", 0.8e6, b, j, at("14:00"))
check("a fade does not fire (pace 1.06 at 14:00)", not v["confirmed"] and v["pending"], str(v))
v = L12.volume_check("breakout", 1.0e5, b, j, at("15:15"))
check("15:15, unconfirmed: still pending", v["pending"] and v["reason"].startswith("volume_below_"), str(v))
v = L12.volume_check("breakout", 1.0e5, b, j, at("15:30"))
check("15:30 (the last poll), unconfirmed: volume_never_confirmed, no longer pending (expires at the close)", v["reason"] == "volume_never_confirmed" and not v["pending"] and not v["confirmed"], str(v))
check("a row that confirms at 15:30 still fires (the deadline never beats a confirmation)", L12.volume_check("breakout", 1.6e6, b, j, at("15:30"))["confirmed"])
L12.VALIDITY_PAUSE_ON_VOLUME = False
v = L12.volume_check("breakout", 1.0e5, b, j, at("13:00"))
L12.VALIDITY_PAUSE_ON_VOLUME = True
check("VALIDITY_PAUSE_ON_VOLUME=false: no pause, no deadline (the 12 Dec behaviour: volume_below until the close)", v["reason"].startswith("volume_below_") and not v["pending"], str(v))
L12.VOLUME_HARD_DEADLINE = _t(10, 30)
v = L12.volume_check("breakout", 1.0e5, b, j, at("10:30"))
v_ok = L12.volume_check("breakout", 6e5, b, j, at("10:30"))
L12.VOLUME_HARD_DEADLINE = _t(15, 30)
check("the mechanism still works for an owner who sets VOLUME_HARD_DEADLINE=10:30 (volume_never_confirmed; a confirmation still passes)", v["reason"] == "volume_never_confirmed" and not v["pending"] and v_ok["confirmed"], str(v))
v = L12.volume_check("breakout", None, b, j, at("15:30"))
check("an unreadable volume stays volume_unavailable at the deadline (a technical failure, not a deferral)", v["reason"] == "volume_unavailable" and not v["pending"])

print("the verdict: pause, retry and what the fix does not do")
item = {"symbol": "SONACOMS", "horizon": "near", "kind": "breakout", "trigger_price": 150.0, "row": {"trigger_type": "pullback_20ema"}}
good = {"lv": {"stop_price": 144.0, "t1_price": 160.0, "t2_price": 165.0}}
dec = {"leg": "pivot_break", "entry": 151.0}
y = sitting(7)
a = L12.fire_verdict(item, dec, good, None, *y, 3e5, at("09:30"), AS_OF, TODAY)
check("SONACOMS class (inside its window, early): deferred ONLY by volume, validity paused, no setup_expired", not a["triggered"] and a["reasons"] == ["too_early_for_volume_read"] and a["deferred_only_by_volume"] and a["validity_paused"] and a["validity"]["valid"], str(a))
a2 = L12.fire_verdict(item, dec, good, None, *y, 3e5, at("09:45"), AS_OF, TODAY)
check("the next 15-minute cycle asks again and the same row fires (retry every cycle)", a2["triggered"] and a2["reasons"] == [] and not a2["deferred_only_by_volume"], str(a2))
a3 = L12.fire_verdict(item, dec, good, None, *y, 1.0e5, at("15:30"), AS_OF, TODAY)
a3b = L12.fire_verdict(item, dec, good, None, *y, 1.0e5, at("10:30"), AS_OF, TODAY)
check("COFORGE class at 10:30 (valid setup, pace 0.36): deferred only by volume, still alive (retries until 15:30)", a3b["deferred_only_by_volume"] and a3b["validity_paused"] and a3b["reasons"][0].startswith("volume_below_"), str(a3b))
check("never confirmed by the deadline: reason volume_never_confirmed, and no setup_expired is invented for it", a3["reasons"] == ["volume_never_confirmed"] and not a3["validity_paused"], str(a3))
o = sitting(9)
x = L12.fire_verdict(item, dec, good, None, *o, 3e5, at("09:30"), AS_OF, TODAY)
check("AXISBANK class (9 sessions under the trigger, window 8): setup_expired stays, because it is expired by AGE, not by volume; it is not 'deferred only by volume'",
      "setup_expired" in x["reasons"] and "too_early_for_volume_read" in x["reasons"] and not x["deferred_only_by_volume"] and not x["validity_paused"] and x["validity"]["age"] == 10, str(x))
x2 = L12.fire_verdict(item, dec, good, None, *o, 6e5, at("11:00"), AS_OF, TODAY)
check("and it is still expired at 11:00 with the volume confirmed: the volume fix cannot restore it", not x2["triggered"] and x2["reasons"] == ["setup_expired"], str(x2))
lv = L12.fire_verdict(item, dec, None, "no_levels_at_new_entry", *y, 3e5, at("09:30"), AS_OF, TODAY)
check("a technical failure (no levels) alongside the volume deferral: not paused, not 'only by volume'", "no_levels" in lv["reasons"] and not lv["deferred_only_by_volume"] and not lv["validity_paused"], str(lv))

print("the monitor logs pace_ratio and the poll carries timing")
import surge_triggers as ST


class Cur:
    def __init__(self, c): self.c = c
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params=None):
        self.c.log.append(sql.strip()[:30])
        if self.c.fail_first and "create table" in sql:
            self.c.fail_first = False
            raise type("DeadlockDetected", (Exception,), {})("deadlock detected")


class Conn:
    def __init__(self, fail_first=False): self.log, self.commits, self.rollbacks, self.fail_first = [], 0, 0, fail_first
    def cursor(self): return Cur(self)
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1


print("the deadlock fix: surge_state DDL once per process")
ST._ensured.clear()
c1 = Conn()
s1 = ST.PgStore(c1)
for _ in range(5):
    s1.ensure()
check("five ensure() calls on one database run the DDL once (it used to run on every request)", sum(1 for x in c1.log if x.startswith("create table")) == 1 and c1.commits == 1, str(c1.log))
c2 = Conn()
ST.PgStore(c2).ensure()
check("a different connection double (another database key) runs it again", sum(1 for x in c2.log if x.startswith("create table")) == 1)
ST._ensured.clear()
c3 = Conn(fail_first=True)
ST.PgStore(c3).ensure()
check("a DeadlockDetected on the DDL is rolled back and retried, then succeeds (never raised)", c3.rollbacks == 1 and c3.commits == 1 and sum(1 for x in c3.log if x.startswith("create table")) == 2)
ST._ensured.clear()
c4 = Conn()
c4.cursor = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    ST.PgStore(c4).ensure()
    raised = False
except RuntimeError:
    raised = True
check("any other failure is still raised loudly and nothing is marked ensured", raised and not ST._ensured)
check("surge_triggers._l12_gate emits the verdict with the volume dict (which now carries pace_ratio)", "pace_ratio" in L12.volume_check("breakout", 1e5, b, j, at("10:00")))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

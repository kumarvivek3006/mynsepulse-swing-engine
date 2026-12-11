"""
Tests for surge_shadow_rows (surge_shadow_store.py): owner's ruling of 12 Dec 03:51 IST — 90-day rolling retention, daily cleanup, add-only shadow writes, no live reads, self-creating schema.
Needs a Postgres (DATABASE_URL, default the throwaway one used by the other DB tests).   python test_surge_shadow_store.py
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
os.environ.setdefault("INTERNAL_API_KEY", "k")
os.environ["SURGE_P0_PERSIST"] = "on"
os.environ["SURGE_V3_PHASE1"] = "shadow"
import psycopg
import surge_shadow_store as SS

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


print("1. parsing and capture")
p = SS.parse('SURGE|HARDZERO|{"d":"2026-12-10","h":"near","s":"AFFLE","rule":"x"}')
check("a D1 line parses to kind, payload, as_of, horizon, symbol", p and p[0] == "SURGE|HARDZERO" and str(p[2]) == "2026-12-10" and p[3] == "near" and p[4] == "AFFLE", str(p))
p = SS.parse('SURGE|V3|ROW|{"symbol":"PNB","horizon":"medium","tier":"A"}')
check("a V3 ROW line parses (symbol / horizon keys)", p and p[0] == "SURGE|V3|ROW" and p[3] == "medium" and p[4] == "PNB" and p[2] is None, str(p))
check("a line that is not a shadow kind, has no JSON body, or has bad JSON is ignored", SS.parse("SURGE|REPORT|summary text") is None and SS.parse("SURGE|SIZE|nojson") is None and SS.parse('SURGE|SIZE|{bad') is None and SS.parse("hello") is None)
check("a bad as_of is None, not an error", SS.parse('SURGE|SIZE|{"d":"nonsense","s":"X"}')[2] is None)
check("the handler is installed when persistence is on", SS._handler is not None and SS._handler in logging.getLogger().handlers)
logging.getLogger().setLevel(logging.INFO)
n0 = SS.pending()
logging.getLogger("surge.p0").info('SURGE|HARDZERO|{"d":"2026-12-10","h":"near","s":"AFFLE"}')
logging.getLogger("surge.v3").info('SURGE|V3|L1011|{"h":"near","n":3}')
logging.getLogger("other").info('SURGE|REPORT|{"not":"shadow"}')
logging.getLogger("other").info("unrelated line")
check("lines the shadow components log are captured by the handler, others are not", SS.pending() == n0 + 2, str(SS.pending()))

print("2. the table, add-only writes, retention")
conn = psycopg.connect(os.environ["DATABASE_URL"])
conn.autocommit = False
with conn.cursor() as cur:
    cur.execute(f"drop table if exists {SS.TABLE}")
conn.commit()
r = SS.flush(conn, source="test")
check("flush creates the table itself (no SQL run by anyone) and writes exactly the captured rows", r["written"] == 2 and r["pending"] == 0, str(r))
with conn.cursor() as cur:
    cur.execute(f"select kind, as_of, horizon, symbol, payload->>'rule' is null, run_id, source from {SS.TABLE} order by id")
    rows = cur.fetchall()
check("the rows hold kind / as_of / horizon / symbol / payload / run id / source", len(rows) == 2 and rows[0][0] == "SURGE|HARDZERO" and rows[0][3] == "AFFLE" and rows[0][6] == "test" and rows[1][0] == "SURGE|V3|L1011", str(rows))
SS.flush(conn)
check("ensure_schema is idempotent (a second flush with nothing pending changes nothing)", SS.flush(conn)["written"] == 0)
# add-only: a second flush appends, never rewrites
logging.getLogger("surge.p0").info('SURGE|HARDZERO|{"d":"2026-12-11","h":"near","s":"KOTAKBANK"}')
SS.flush(conn, source="test2")
with conn.cursor() as cur:
    cur.execute(f"select count(*), count(distinct source) from {SS.TABLE}")
    cnt = cur.fetchone()
check("a later flush ADDS rows; earlier rows are untouched", cnt == (3, 2), str(cnt))
# retention
with conn.cursor() as cur:
    cur.execute(f"update {SS.TABLE} set created_at = now() - interval '91 days' where id = (select min(id) from {SS.TABLE})")
    cur.execute(f"update {SS.TABLE} set created_at = now() - interval '89 days' where id = (select min(id) + 1 from {SS.TABLE})")
conn.commit()
c = SS.cleanup(conn)
with conn.cursor() as cur:
    cur.execute(f"select count(*) from {SS.TABLE}")
    left = cur.fetchone()[0]
check("cleanup deletes rows older than 90 days and keeps the 89-day-old and the new one", c["deleted"] == 1 and left == 2, str((c, left)))
c = SS.cleanup(conn, days=30)
check("the retention window is a parameter (30 days removes the 89-day-old row)", c["deleted"] == 1, str(c))
# failure is loud and never raises, rows are kept
logging.getLogger("surge.p0").info('SURGE|HARDZERO|{"d":"2026-12-12","h":"near","s":"PNB"}')
class Bad:
    def cursor(self): raise RuntimeError("db down")
    def rollback(self): pass
r = SS.flush(Bad())
check("a failed write is reported, never raised, and the rows stay buffered for the next flush", r.get("error") == "RuntimeError" and SS.pending() == 1 and r["written"] == 0, str(r))
check("the retry after the outage writes them", SS.flush(conn)["written"] == 1)
conn.close()

print("3. no live reads, scheduler, switch off")
reads = []
for fn in sorted(os.listdir(ROOT)):
    if fn.endswith(".py") and fn not in ("surge_shadow_store.py", "test_surge_shadow_store.py"):
        src = open(os.path.join(ROOT, fn)).read()
        if re.search(r"(from|join|into|update|delete|table|select[^;\n]*)\s+surge_shadow_rows|surge_shadow_store\.(TABLE|cleanup|parse)|SSS\.(TABLE|cleanup|parse)", src, re.I):
            reads.append(fn)
check("no other module queries the table (no SELECT / JOIN / UPDATE / DELETE on it anywhere else) and none uses the store's read-side helpers: no live code reads it", reads == [], str(reads))
src = re.sub(r'""".*?"""', "", open(os.path.join(ROOT, "surge_shadow_store.py")).read(), flags=re.S)
sql_stmts = re.findall(r'f?"(?:insert into|delete from|create |select |update |drop |alter )[^"]*"', src, re.I)
check("every SQL statement in the store is create / insert / delete", sql_stmts and all(re.match(r'f?"(insert|delete|create)', s, re.I) for s in sql_stmts), str(sql_stmts))

class FakeSched:
    def __init__(self): self.jobs = {}
    def add_job(self, fn, trig, args=None, id=None, **kw): self.jobs[id] = (str(trig), args[0])
fs = FakeSched()
SS.schedule(fs, lambda *a: None, "Asia/Calcutta")
check("persistence on: a 5-minute flush job and a daily 03:40 cleanup job are scheduled", set(fs.jobs) == {"surge_shadow_flush", "surge_shadow_cleanup"} and "minute='*/5'" in fs.jobs["surge_shadow_flush"][0] and "hour='3', minute='40'" in fs.jobs["surge_shadow_cleanup"][0], str(fs.jobs))

# a fresh process with the switch off: no handler, no jobs, flush and cleanup are no-ops
code = f"""
import sys
sys.path.insert(0, {ROOT!r})
import surge_shadow_store as S
class F:
    jobs = []
    def add_job(self, *a, **k): F.jobs.append(1)
S.schedule(F(), None, None)
print(S.ON, S._handler is None, len(F.jobs), S.flush(), S.cleanup())
"""
import subprocess
env = {k: v for k, v in os.environ.items() if not k.startswith("SURGE_")}
pr = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
out = pr.stdout.strip()
check("switch off (the default): no handler, no jobs, flush and cleanup do nothing", out.startswith("False True 0 ") and "'mode': 'off'" in out, out + pr.stderr[-300:])
env2 = {**env, "SURGE_P0_PERSIST": "yes"}
out2 = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import surge_shadow_store as S; print(S.ON)" % ROOT], capture_output=True, text=True, env=env2).stdout.strip()
check("an invalid value is off, never on", out2 == "False", out2)

print("4. the report is untouched by persistence")
import numpy as np
import hashlib
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
data = SM.make_market(n_stocks=70, n_days=760, seed=21)
drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
for k, (s_, df) in enumerate(sorted(data.frames.items())):
    f = np.exp(drift[k] * np.arange(len(df)))
    for cc in ("open", "high", "low", "close"):
        df[cc] = df[cc] * f
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
before = SS.pending()
h = hashlib.sha256(json.dumps(R.compute(ctx), default=str).encode()).hexdigest()
check("persistence ON + master shadow: the report hash is still the golden fa3684fb...ab703", h == "fa3684fb62252200c52b1b8aa0e891780fc97276cff221c8980244cfc86ab703", h)
check("and the shadow lines of that run were captured into the buffer", SS.pending() > before + 10, f"{before} -> {SS.pending()}")
with psycopg.connect(os.environ["DATABASE_URL"]) as c2:
    r = SS.flush(c2, source="report_test")
    with c2.cursor() as cur:
        cur.execute(f"select kind, count(*) from {SS.TABLE} where source = 'report_test' group by 1 order by 1")
        kinds = dict(cur.fetchall())
check("flushing the report's lines stores them by kind (ROW lines, Layer 10/11 summaries)", kinds.get("SURGE|V3|ROW", 0) > 0 and r["written"] == sum(kinds.values()), str((kinds, r)))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

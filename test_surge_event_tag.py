"""
EVENT-DESK EARNINGS TAG (shadow only)   python test_surge_event_tag.py   (seconds; throwaway Postgres on 127.0.0.1:55432, database eng, schema evtag)
Owner ruling 17 Dec 2026 22:07 IST (R-99): tag each Event-desk signal earnings / other / untagged, SHADOW ONLY, reported monthly. The tag never changes a row.
"""
from __future__ import annotations
import logging, os, sys, types
from datetime import date, timedelta
import numpy as np
import psycopg
os.environ["SURGE_V3C"] = "shadow"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surge_v3c as V

PASS = FAIL = 0
def check(name, ok, detail=""):
    global PASS, FAIL
    ok = bool(ok); PASS += ok; FAIL += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
class Cap(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(f"{r.levelname}|{r.getMessage()}")
cap = Cap(); logging.getLogger("surge.v3c").addHandler(cap); logging.getLogger("surge.v3c").setLevel(logging.INFO)

gap, prev = date(2026, 12, 15), date(2026, 12, 14)
print("1. the rule")
V.EVENT_DATES.clear()
V.EVENT_DATES.update({
    "ONGAP": {"results": [gap], "other": []}, "DAYBEFORE": {"results": [prev], "other": []}, "LATE": {"results": [gap + timedelta(days=1)], "other": []},
    "BOARD": {"results": [], "other": [gap - timedelta(days=3)]}, "FARBOARD": {"results": [], "other": [gap + timedelta(days=4)]},
    "BOTH": {"results": [prev], "other": [gap]}, "OLD": {"results": [gap - timedelta(days=40)], "other": []}})
t = lambda s: V.earnings_tag(s, gap, prev)["tag"]
check("a results event on the gap day = earnings", t("ONGAP") == "earnings")
check("a results event on the trading day before the gap = earnings", t("DAYBEFORE") == "earnings")
check("a results event the day AFTER the gap is not the cause = untagged", t("LATE") == "untagged")
check("no results event but a board event within 3 days = other; 4 days = untagged", t("BOARD") == "other" and t("FARBOARD") == "untagged")
check("results beats other when both are present", t("BOTH") == "earnings")
check("a symbol with no event rows at all is 'unknown' (calendar coverage), never counted as untagged", t("NOROWS") == "unknown")
check("the event date is returned for earnings", V.earnings_tag("ONGAP", gap, prev)["event_date"] == "2026-12-15")

print("2. annotate: Event-desk rows only, the row itself unchanged")
import surge_taxonomy as TX
class B: pass
b = B(); b.date = np.array(["2026-12-11", "2026-12-14", "2026-12-15"], dtype="datetime64[D]")
orig = TX.assess
def fake(tag_arch):
    return lambda *a, **k: {"tags": [{"tag": "event_gap", "arch": tag_arch}]}
row = {"symbol": "ONGAP", "status": "watchlist", "score": 70, "trigger_type": "pivot"}
snap = dict(row)
ctx = types.SimpleNamespace(deliv=lambda s: None, data=None)
try:
    V.begin()
    TX.assess = fake("D")
    rec = V.annotate(row, {"regime": None}, ctx, 0, "near", b, 2, 100.0, 2, False, None, {}, m=V.modes())
    check("an archetype-D row carries earnings_tag = earnings with the gap day", rec and rec.get("earnings_tag", {}).get("tag") == "earnings" and rec["earnings_tag"]["gap_day"] == "2026-12-15", rec and rec.get("earnings_tag"))
    check("the live row is not touched by the tag", row == snap, row)
    V.begin()
    TX.assess = fake("A")
    rec2 = V.annotate(dict(row), {"regime": None}, ctx, 0, "near", b, 2, 100.0, 2, False, None, {}, m=V.modes())
    check("a Trend-desk (A) row gets no earnings tag", rec2 and "earnings_tag" not in rec2, rec2 and rec2.get("earnings_tag"))
    os.environ["SURGE_V3C_EARNTAG"] = "off"
    V.begin(); TX.assess = fake("D")
    rec3 = V.annotate(dict(row), {"regime": None}, ctx, 0, "near", b, 2, 100.0, 2, False, None, {}, m=V.modes())
    check("SURGE_V3C_EARNTAG=off removes the tag", rec3 and "earnings_tag" not in rec3)
    os.environ.pop("SURGE_V3C_EARNTAG")
finally:
    TX.assess = orig

print("3. the stored rows")
url = os.environ.get("DATABASE_URL", "postgresql://postgres@127.0.0.1:55432/eng")
conn = psycopg.connect(url, autocommit=True)
conn.execute("drop schema if exists evtag cascade"); conn.execute("create schema evtag"); conn.execute("set search_path to evtag")
conn.autocommit = False
with conn.cursor() as cur:
    cur.execute("create table events_calendar (symbol text, event_date date, event_type text, description text, is_confirmed boolean, primary key (symbol, event_date, event_type))")
    cur.execute("insert into events_calendar values ('ONGAP', current_date, 'results', 'x', true), ('ONGAP', current_date - 100, 'results', 'x', true), ('ZZ', current_date - 5, 'other', 'x', true)")
conn.commit()
n = V.load_events(conn)
check("load_events keeps the last 60 days only, results and other apart", n == 2 and V.EVENT_DATES["ONGAP"]["results"] == [date.today()] and V.EVENT_DATES["ZZ"]["other"], (n, V.EVENT_DATES))
V.begin(); TX.assess = fake("D")
try:
    V.annotate(dict(row), {"regime": None}, ctx, 0, "near", b, 2, 100.0, 2, False, None, {}, m=V.modes())
finally:
    TX.assess = orig
k = V.persist_event_tags(conn, {"as_of": "2026-12-15"})
with conn.cursor() as cur:
    cur.execute("select symbol, horizon, earnings_tag, gap_day, status from surge_event_tag"); rows = cur.fetchall()
check("one row stored per (as_of, symbol, horizon) and an EARN log line written", k == 1 and len(rows) == 1 and rows[0][0] == "ONGAP" and rows[0][3] == date(2026, 12, 15) and any("SURGE|V3C|EARN|" in x for x in cap.lines), (k, rows))
k2 = V.persist_event_tags(conn, {"as_of": "2026-12-15"})
with conn.cursor() as cur:
    cur.execute("select count(*) from surge_event_tag"); c = cur.fetchone()[0]
check("storing again is idempotent", c == 1)
os.environ["SURGE_V3C"] = "off"
V.EVENT_DATES.clear()
check("with the master off nothing is loaded", V.load_events(conn) == 0 and not V.EVENT_DATES)
class Dead:
    def cursor(self): raise RuntimeError("db down")
    def rollback(self): pass
os.environ["SURGE_V3C"] = "shadow"
check("a dead connection never raises into the report", V.load_events(Dead()) == 0 and V.persist_event_tags(Dead(), {"as_of": "2026-12-15"}) == 0)
conn.rollback(); conn.autocommit = True; conn.execute("drop schema evtag cascade"); conn.close()
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

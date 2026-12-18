"""surge_view: the slices of the served report and the data-flags summary. Pure shaping; the whole report is untouched."""
import copy, json, sys
from datetime import date

import surge_view as V

fails = []
def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok: fails.append(name)

def row(sym, **kw): return {"symbol": sym, "tier": "C", "score": 50.0, "status": "watchlist", "pad": "x" * 200, **kw}
H = lambda: {"span": "2-8 wk", "counts": {"ready": 2, "watchlist": 3}, "ready": [row("R1", status="ready"), row("R2", status="ready", setup_state="late")],
             "watchlist": [row("W1", setup_state="armed"), row("W2", setup_state="watching"), row("W3")],
             "background": [row("B1", triage={"state": "background", "badge": None, "reason": "far"}), row("B2", triage={"state": "background", "badge": "WEAK_CONVICTION", "reason": "weak"})],
             "excluded": [row("E1", exclusion_kind="exhausted", exhaustion_excluded_reason="x"), row("E2", exclusion_kind="invalidated")],
             "skipped_exhausted": [row("E1", exclusion_kind="exhausted", exhaustion_excluded_reason="x"), row("E2", exclusion_kind="invalidated")],
             "triage_events": [{"kind": "promote"}]}
REP = {"as_of": "2026-12-17", "triage": {"mode": "on"}, "horizons": {"near": H(), "medium": H(), "long": H()}}
orig = copy.deepcopy(REP)
size = lambda o: len(json.dumps(o))

check("no view: the very same object", V.shape(REP, None) is REP and V.shape(REP, "") is REP and V.shape(REP, "nonsense") is REP)
check("no report / bad shape: passed through", V.shape(None, "core") is None and V.shape({"x": 1}, "core") == {"x": 1})
core = V.shape(REP, "core")
check("core: READY and WATCHLIST kept, background / excluded / skipped_exhausted dropped", all(set(core["horizons"][h]) >= {"ready", "watchlist", "counts", "triage_events"} and not ({"background", "excluded", "skipped_exhausted"} & set(core["horizons"][h])) for h in REP["horizons"]))
check("core: says what it left out", core["horizons"]["near"]["omitted"] == {"background": 2, "excluded": 2} and core["view"] == "core")
check("core: top-level keys kept", core["as_of"] == "2026-12-17" and core["triage"] == {"mode": "on"})
sk = V.shape(REP, "skipped", {"as_of": "x", "attention": 1, "total": 2, "groups": []})
check("skipped: excluded only, the duplicate dropped", all("excluded" in sk["horizons"][h] and "skipped_exhausted" not in sk["horizons"][h] and "ready" not in sk["horizons"][h] for h in REP["horizons"]) and len(sk["horizons"]["near"]["excluded"]) == 2)
check("skipped: data_flags attached in full", sk["data_flags"]["groups"] == [])
old = copy.deepcopy(REP)
for h in old["horizons"].values(): h["excluded"] = []
sko = V.shape(old, "skipped")
check("skipped: an engine without the exclusion list keeps skipped_exhausted", len(sko["horizons"]["near"]["skipped_exhausted"]) == 2 and "data_flags" not in sko)
bg = V.shape(REP, "background")
check("background: background rows only", [r["symbol"] for r in bg["horizons"]["near"]["background"]] == ["B1", "B2"] and "ready" not in bg["horizons"]["near"] and "excluded" not in bg["horizons"]["near"])
bd = V.shape(REP, "badges", {"as_of": "x", "attention": 3, "total": 9, "groups": [{"key": "k"}]})
n = bd["horizons"]["near"]
check("badges: READY full, ARMED only from the watchlist", [r["symbol"] for r in n["ready"]] == ["R1", "R2"] and [r["symbol"] for r in n["watchlist"]] == ["W1"] and "pad" in n["ready"][0])
check("badges: excluded and weak rows are stubs", [r["symbol"] for r in n["excluded"]] == ["E1", "E2"] and "pad" not in n["excluded"][0] and [r["symbol"] for r in n["background"]] == ["B2"] and n["background"][0]["triage"]["badge"] == "WEAK_CONVICTION")
check("badges: flags summary only", bd["data_flags"] == {"as_of": "x", "attention": 3, "total": 9})
check("the stored report is never mutated", REP == orig)
check("payload: core and badges are a fraction of the whole", size(core) < 0.6 * size(REP) and size(bd) < 0.45 * size(REP), f"{size(core)} {size(bd)} of {size(REP)}")

# data_flags against a stub cursor
class Cur:
    def __init__(self, fail=None): self.fail, self.q = fail or [], ""
    def execute(self, sql, args=()):
        self.q = " ".join(sql.split())
        if any(f in self.q for f in self.fail): raise RuntimeError("boom")
    def fetchall(self):
        q = self.q
        if "from swing.data_flags" in q:
            return [("quarantine_pair", "TECHM", date(2026, 9, 1), date(2027, 12, 15), "bonus_1_1_unadjusted"), ("quarantine_pair", "SIEMENS", date(2025, 1, 7), date(2025, 12, 1), "old"),
                    ("phantom_delivery_date", None, date(2026, 11, 24), None, "copy"), ("phantom_delivery_date", None, date(2024, 1, 1), None, "copy"),
                    ("symbol_key_repair", "JSWDULUX", date(2026, 10, 22), date(2026, 12, 16), "isin_change_key_repaired")]
        if "max(o.trade_date)" in q: return [("HEG", None)]
        if "fundamentals_quarterly" in q: return [(501, 501)]
        if "events_calendar" in q: return [(18272, date(2026, 11, 28), None)]
        return []
class Conn:
    def __init__(self, fail=None): self._c = Cur(fail)
    def cursor(self): return self._c
    def rollback(self): pass
fl = V.data_flags(Conn(), today=date(2026, 12, 18))
g = {x["key"]: x for x in fl["groups"]}
check("flags: every group is present, in order, even when empty", [x["key"] for x in fl["groups"]] == ["quarantine_pair", "phantom_delivery_date", "data_gap", "symbol_key_repair", "unexplained_move", "short_session", "stale_symbols", "fundamentals_thin", "events_calendar"])
check("flags: quarantine counts only the ACTIVE window as attention", g["quarantine_pair"]["count"] == 2 and g["quarantine_pair"]["attention"] == 1)
check("flags: phantom date inside 30 days is attention, old one only counted", g["phantom_delivery_date"]["count"] == 2 and g["phantom_delivery_date"]["attention"] == 1)
check("flags: stale symbols listed", g["stale_symbols"]["count"] == 1 and g["stale_symbols"]["items"][0]["symbol"] == "HEG")
check("flags: fundamentals depth is informational with the numbers", g["fundamentals_thin"]["attention"] == 0 and "501 of 501" in g["fundamentals_thin"]["detail"])
check("flags: events calendar gives facts, no alarm", g["events_calendar"]["attention"] == 0 and "none listed" in g["events_calendar"]["detail"] and "2026-11-28" in g["events_calendar"]["detail"])
check("flags: attention = quarantine 1 + phantom 1 + stale 1 (the key repair is over 30 days old)", fl["attention"] == 3, str(fl["attention"]))
bad = V.data_flags(Conn(["fundamentals_quarterly", "events_calendar"]), today=date(2026, 12, 18))
check("flags: a failed part is named, the rest still served", "fundamentals" in bad["error"] and "events" in bad["error"] and any(x["key"] == "quarantine_pair" for x in bad["groups"]))
dead = V.data_flags(Conn(["swing.data_flags", "max(o.trade_date)", "fundamentals_quarterly", "events_calendar"]), today=date(2026, 12, 18))
check("flags: everything failing never raises", "data_flags" in dead["error"] and isinstance(dead["groups"], list))
print(f"\n{len(fails)} failure(s)" if fails else "\nall pass"); sys.exit(1 if fails else 0)

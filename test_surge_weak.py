"""
Tests for WEAK_CONVICTION (surge_weak.py + the surge_triage rule).   python test_surge_weak.py   (seconds; no database)
"""
from __future__ import annotations

import copy
import logging
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("SURGE_WEAK_CONV", None)
import surge_triage as TRI
import surge_weak as WK

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


class Cap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


cap = Cap()
logging.getLogger("surge.weak").addHandler(cap)
logging.getLogger("surge.weak").setLevel(logging.INFO)


def row(sym, score, status="watchlist", tier="A", setup="watching", conv=False, size=1.0):
    return {"symbol": sym, "score": score, "tier": tier, "status": status, "setup_state": setup, "d1_converted": conv, "size_multiple": size, "on_trigger_size": size, "size_effective_r": size,
            "trigger_price": 101.0, "entry_price": 101.0, "last_close": 100.0, "stage": 2, "trigger_condition": "Buy above 101"}


def report(n_watch=8, n_ready=1):
    rows_w = [row(f"W{i}", 90 - 5 * i, setup="armed" if i % 2 == 0 else "watching", conv=(i % 3 == 0)) for i in range(n_watch)]
    rows_r = [row(f"R{i}", 77 - 3 * i, status="ready", setup="fresh", tier="B") for i in range(n_ready)]
    return {"as_of": "2026-12-17", "horizons": {"near": {"ready": rows_r, "watchlist": rows_w, "counts": {}}}}


print("1. the switch")
check("default off; garbage is off; shadow and on are accepted", WK.mode({}) == "off" and WK.mode({"SURGE_WEAK_CONV": "yes"}) == "off" and WK.mode({"SURGE_WEAK_CONV": "shadow"}) == "shadow" and WK.mode({"SURGE_WEAK_CONV": "ON"}) == "on")
r0 = report()
r1 = copy.deepcopy(r0)
check("off: nothing happens (byte-identical)", WK.apply(r1, "off") == {} and r1 == r0)
r2 = copy.deepcopy(r0)
cap.lines.clear()
c2 = WK.apply(r2, "shadow")
check("shadow: counts are logged, no row changes", r2 == r0 and c2["near"]["bottom_third"] == 3 and any("SURGE|WEAK|SUMMARY" in x for x in cap.lines), str(c2))

print("2. the bottom third")
r3 = copy.deepcopy(r0)
c3 = WK.apply(r3, "on")
n = 9
rows = r3["horizons"]["near"]["ready"] + r3["horizons"]["near"]["watchlist"]
weak = sorted((r for r in rows if r.get("weak_conviction")), key=lambda r: -r["score"])
exp = sorted(rows, key=lambda r: -r["score"])[6:]
check("9 rows (1 ready + 8 watchlist): the 3 lowest scores are WEAK_CONVICTION (rank 7-9 of 9)", [r["symbol"] for r in weak] == [r["symbol"] for r in exp] and [r["weak_conviction"]["rank"] for r in weak] == [7, 8, 9], str([(r["symbol"], r["score"]) for r in weak]))
check("the ready row ranks with the others (score 77 sits in the middle here) and is untouched", r3["horizons"]["near"]["ready"][0].get("weak_conviction") is None)
check("size is 0 on every weak row, the old values are kept, the flag and the note are set, the condition says so", all(r["size_multiple"] == 0.0 and r["on_trigger_size"] == 0.0 and r["size_multiple_before_weak"] == 1.0 and r["conviction_flag"] == "WEAK_CONVICTION" and r["trigger_condition"].startswith("WEAK_CONVICTION") for r in weak))
check("the others are unchanged", all(r["size_multiple"] == 1.0 and "conviction_flag" not in r for r in rows if not r.get("weak_conviction")))
check("counts: 3 weak, converted D1 rows among them counted, the report summary carries it", c3["near"]["bottom_third"] == 3 and r3["weak_conviction"]["horizons"]["near"]["bottom_third"] == 3 and r3["horizons"]["near"]["counts"]["weak_conviction"] == 3 and "d1_converted" in c3["near"])
check("under 3 rows: nobody is weak", WK.apply({"horizons": {"near": {"ready": [], "watchlist": [row("A", 50), row("B", 40)]}}}, "on")["near"]["bottom_third"] == 0)
rr = {"horizons": {"near": {"ready": [row("RA", 10, status="ready", setup="fresh")], "watchlist": [row(f"X{i}", 80 - i) for i in range(5)]}}}
WK.apply(rr, "on")
check("a READY row in the bottom third stays on the READY list with size 0 and the flag (an action row is never hidden)", rr["horizons"]["near"]["ready"][0]["weak_conviction"]["rank"] == 6 and rr["horizons"]["near"]["ready"][0]["size_multiple"] == 0.0)
rt = {"horizons": {"near": {"ready": [], "watchlist": [row("A", 70), row("B", 70), row("C", 70), row("D", 70), row("E", 70), row("F", 70)]}}}
WK.apply(rt, "on")
check("ties are broken by symbol, deterministically: the last two by name are weak", sorted(r["symbol"] for r in rt["horizons"]["near"]["watchlist"] if r.get("weak_conviction")) == ["E", "F"])

print("3. triage: a weak row is never Core")
today = date(2026, 12, 17)
w = row("WK", 40, setup="armed", tier="A")
w["weak_conviction"] = {"third": 3}
d = TRI.decide(w, "watchlist", None, today)
check("an ARMED Tier A row within 1% of its trigger, weak: Background, badge WEAK_CONVICTION, 'would have been Core' recorded", d["state"] == "background" and d["badge"] == "WEAK_CONVICTION" and d["would_be_core"] is True and "WEAK_CONVICTION" in d["missing"][0], str(d))
prior = {"state": "core", "reason": "ARMED", "sessions_in_core": 4, "promoted_on": "2026-12-10", "dist_at_promo": 1.0, "fail_streak": 0, "below_b_streak": 0}
d2 = TRI.decide(w, "watchlist", prior, today)
check("a row already in Core is demoted at once (no 3-session hysteresis), with a demote event", d2["state"] == "background" and d2["event"] and d2["event"]["kind"] == "demote", str(d2))
n_ = {k: v for k, v in w.items() if k != "weak_conviction"}
d3 = TRI.decide(n_, "watchlist", None, today)
check("the same row without the flag is Core (the rule is the only difference)", d3["state"] == "core", str(d3))
rd = {**w, "status": "ready", "setup_state": "fresh"}
check("a weak READY row stays Core / READY (action rows are never hidden)", TRI.decide(rd, "ready", None, today)["state"] == "core")
out = report()
WK.apply(out, "on")
TRI.apply(None, out, m="on", prior={}, persist=False)
h = out["horizons"]["near"]
check("full pass: no weak row on the Core watchlist, all of them in Background with the badge, counts reported",
      not any(r.get("weak_conviction") for r in h["watchlist"]) and sum(1 for r in h["background"] if r.get("weak_conviction")) == 3 and all(r["triage"]["badge"] == "WEAK_CONVICTION" for r in h["background"] if r.get("weak_conviction"))
      and h["counts"]["triage"]["weak_background"] == 3, str(h["counts"].get("triage")))
out2 = report()
TRI.apply(None, out2, m="on", prior={}, persist=False)
check("without the rule (off) the same rows reach Core as before: the rule alone moved them", len(out2["horizons"]["near"]["watchlist"]) > len(h["watchlist"]) and out2["horizons"]["near"]["counts"]["triage"]["weak_background"] == 0)
# ---- owner's ruling of 18 Dec (R-105): the exclusion applies only where it was validated (near, medium); long is suspended
def _three(h):
    return {"ready": [row("RA", 10, status="ready", setup="late")], "watchlist": [row(f"X{i}", 80 - i) for i in range(5)], "counts": {}}
rl = {"horizons": {"near": _three("near"), "medium": _three("medium"), "long": _three("long")}}
cl = WK.apply(rl, "on")
check("near and medium: the bottom third is zeroed as before", all(any(r.get("weak_conviction") for r in rl["horizons"][h]["ready"] + rl["horizons"][h]["watchlist"]) for h in ("near", "medium")))
lg = rl["horizons"]["long"]
check("long: nothing is marked, nothing is zeroed, the READY row keeps its D1 size", not any(r.get("weak_conviction") or r.get("conviction_flag") for r in lg["ready"] + lg["watchlist"]) and lg["ready"][0]["size_multiple"] == row("RA", 10, status="ready", setup="late")["size_multiple"] and "weak_conviction" not in lg.get("counts", {}))
check("long is reported as suspended (counts still logged), near is not", cl["long"]["suspended"] is True and cl["near"]["suspended"] is False and rl["weak_conviction"]["horizons"]["long"]["suspended"] is True)
os.environ["SURGE_WEAK_HORIZONS"] = "near,medium,long"
rl2 = {"horizons": {"long": _three("long")}}
WK.apply(rl2, "on")
check("SURGE_WEAK_HORIZONS widens it again (the switch back)", any(r.get("weak_conviction") for r in rl2["horizons"]["long"]["ready"] + rl2["horizons"]["long"]["watchlist"]))
os.environ.pop("SURGE_WEAK_HORIZONS")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

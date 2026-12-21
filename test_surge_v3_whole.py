"""
THE WHOLE-PHASE-1 TEST (item 8).   python test_surge_v3_whole.py     (about 3 minutes; synthetic markets only)
  1. the master switch and every sub-switch resolve as ordered (off / shadow / on, own switch overrides, invalid = off, D1/D2 follow the master)
  2. master OFF and master SHADOW leave the 70-stock synthetic report byte-identical to 79e24f4 (sha256 fa3684fb...ab703), and SHADOW really ran (log lines, no ERROR)
  3. the shadow-vs-live diff on a FIXED 50-symbol sample over 5 report days: shadow = identical; `on` = additive fields and conviction-derived changes only, no level ever moves
  4. registration of Layers 10 / 11 in the funnel only under `on`, per component
  5. SCHEDULER WIRING (owner's addition C): with the master in shadow the 15-minute trigger check, the 19:30 report, the 08:00 premarket and the rest are registered exactly as with the master off
     and the jobs' callables run their code paths; broken wiring is a Phase 1 defect
  6. the CSV loader round-trip and the mini-backtest pipeline end to end (statistics rule: n < 100 is inconclusive)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.abspath(__file__))
for k in ("SURGE_V3_PHASE1", "SURGE_V3_L10", "SURGE_V3_L11", "SURGE_V3_L12", "SURGE_V3_TAXONOMY", "SURGE_V3_CONFLUENCE", "SURGE_P0_HARDZERO", "SURGE_P0_SIZINGV2"):
    os.environ.pop(k, None)
import e2_backtest as BT
import e2_synthmarket as SM
import surge_data as SD
import surge_report as R
import surge_v3 as V3
import surge_v3_diff as DF
import surge_v3_hooks as HK

PASS = FAIL = 0
GOLDEN = "fa3684fb62252200c52b1b8aa0e891780fc97276cff221c8980244cfc86ab703"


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
for n in ("surge.v3", "surge.v3.hooks", "surge.report"):
    logging.getLogger(n).addHandler(cap)
    logging.getLogger(n).setLevel(logging.INFO)


def setenv(master=None, **subs):
    for k in ("SURGE_V3_PHASE1", "SURGE_V3_L10", "SURGE_V3_L11", "SURGE_V3_L12", "SURGE_V3_TAXONOMY", "SURGE_V3_CONFLUENCE"):
        os.environ.pop(k, None)
    os.environ["SURGE_V3_LEVELS"] = "off"                                                  # Item 9a re-bases LATE rows on purpose (test_surge_levels.py): this test isolates the Phase 1 components
    os.environ["SURGE_V3_DQ"] = "off"
    if master:
        os.environ["SURGE_V3_PHASE1"] = master
    for k, v in subs.items():
        os.environ[f"SURGE_V3_{k.upper()}"] = v


def market(n, seed=21):
    data = SM.make_market(n_stocks=n, n_days=760, seed=seed)
    drift = np.random.default_rng(8).normal(0.0006, 0.0012, len(data.frames))
    for k, (s, df) in enumerate(sorted(data.frames.items())):
        f = np.exp(drift[k] * np.arange(len(df)))
        for c in ("open", "high", "low", "close"):
            df[c] = df[c] * f
    return data


print("1. the switches")
E = lambda **kw: {k.upper() if k.startswith("surge") else k: v for k, v in kw.items()}   # noqa: E731
check("no master, no sub-switch: everything off (79e24f4)", all(V3.resolve(c, {}) == "off" for c in V3.COMPONENTS))
check("master shadow: every component shadow; master on: every component on", all(V3.resolve(c, {"SURGE_V3_PHASE1": "shadow"}) == "shadow" for c in V3.COMPONENTS if c not in V3.OWN_ONLY) and all(V3.resolve(c, {"SURGE_V3_PHASE1": "on"}) == "on" for c in V3.COMPONENTS if c not in V3.OWN_ONLY))
check("R-119: patterns and volfeat NEVER follow the master (off under master shadow / on), and obey only their own variable", all(V3.resolve(c, {"SURGE_V3_PHASE1": m}) == "off" for c in V3.OWN_ONLY for m in ("shadow", "on")) and all(V3.resolve(c, {"SURGE_V3_PHASE1": "on", V3.COMPONENTS[c]: "shadow"}) == "shadow" for c in V3.OWN_ONLY) and all(V3.resolve(c, {V3.COMPONENTS[c]: "on"}) == "on" for c in V3.OWN_ONLY))
check("a sub-switch overrides the master in both directions", V3.resolve("l11", {"SURGE_V3_PHASE1": "on", "SURGE_V3_L11": "off"}) == "off" and V3.resolve("l11", {"SURGE_V3_PHASE1": "off", "SURGE_V3_L11": "on"}) == "on" and V3.resolve("l10", {"SURGE_V3_PHASE1": "on", "SURGE_V3_L11": "off"}) == "on")
check("an invalid value is off, never on, for the master and for a sub-switch", V3.master({"SURGE_V3_PHASE1": "true"}) == "off" and V3.resolve("l12", {"SURGE_V3_PHASE1": "on", "SURGE_V3_L12": "yes"}) == "off")
check("D1 and D2 follow the master but have no live effect: `on` runs them as shadow", V3.log_only(V3.resolve("hardzero", {"SURGE_V3_PHASE1": "on"})) == "shadow" and V3.log_only(V3.resolve("sizingv2", {"SURGE_V3_PHASE1": "off"})) == "off")
for master, want in (("off", "off"), ("shadow", "shadow")):
    out = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {ROOT!r}); import surge_p0 as P, surge_p0_size as Z; print(P.MODE, Z.MODE)"], capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if not k.startswith("SURGE_")}, "SURGE_V3_PHASE1": master}).stdout.split()
    check(f"a fresh process with SURGE_V3_PHASE1={master}: D1 and D2 modes are {want}", out == [want, want], str(out))
check("a fresh process with nothing set: D1 and D2 are off (the default used to be shadow before the master switch)", subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {ROOT!r}); import surge_p0 as P; print(P.MODE)"], capture_output=True, text=True, env={k: v for k, v in os.environ.items() if not k.startswith("SURGE_")}).stdout.split() == ["off"])

print("2. the golden hash, master off and master shadow")
data70 = market(70)
ctx70 = SD.SurgeCtx(panels=BT.build_panels(data70), data=data70)
hashes = {}
for m in ("off", "shadow"):
    setenv(m if m != "off" else None)
    cap.lines.clear()
    t0 = time.time()
    out = R.compute(ctx70)
    txt = json.dumps(out, default=str)
    hashes[m] = hashlib.sha256(txt.encode()).hexdigest()
    if m == "shadow":
        rows70 = sum(len(h["ready"]) + len(h["watchlist"]) for h in out["horizons"].values())
        row_lines = [x for x in cap.lines if x.startswith("SURGE|V3|ROW|")]
        sc_lines = [x for x in cap.lines if x.startswith("SURGE|V3|L1011|")]
        errs = [x for x in cap.lines if "SURGE|V3|ERROR" in x]
    print(f"        {m}: {time.time() - t0:.0f}s, {len(txt)} chars")
check("master OFF: the report hash is the 79e24f4 golden fa3684fb...ab703", hashes["off"] == GOLDEN, hashes["off"])
check("master SHADOW: the report hash is the same golden hash (shadow changes no byte of the report)", hashes["shadow"] == GOLDEN, hashes["shadow"])
check("SHADOW really ran: one ROW line per surfaced row and one Layer 10/11 summary per horizon with candidates, no ERROR lines", rows70 > 0 and len(row_lines) >= rows70 and len(sc_lines) >= 1 and not errs, f"rows {rows70} lines {len(row_lines)} summaries {len(sc_lines)} errors {errs[:2]}")
j = json.loads(row_lines[0].split("SURGE|V3|ROW|", 1)[1])
check("a ROW line carries the Phase 1 readings for the row: Layer 10, Layer 11, the tagged setups with their levels beside Layer 13's, the confluence names", {"l10", "l11", "taxonomy", "confluence"} <= set(j) and "text" in j["confluence"], str(list(j)))

print("3. the shadow-vs-live diff on a fixed 50-symbol sample, 5 report days")
base = market(50, seed=21)
full, ix, vx = base.frames, base.index_close, base.vix
rows_live = rows_on = 0
diffs = {"shadow": [], "on": []}
for cut in (60, 100, 130, 160, 200):
    n = len(ix) - cut
    base.frames = {s_: df.iloc[:n].reset_index(drop=True) for s_, df in full.items()}
    base.index_close, base.vix = ix.iloc[:n], vx.iloc[:n]
    ctx = SD.SurgeCtx(panels=BT.build_panels(base), data=base)
    setenv(None)
    live = R.compute(ctx)
    setenv("shadow")
    sh = R.compute(ctx)
    setenv("on")
    on = R.compute(SD.SurgeCtx(panels=BT.build_panels(base), data=base))
    diffs["shadow"].append(DF.diff_reports(live, sh))
    diffs["on"].append(DF.diff_reports(live, on))
    rows_live += sum(len(h["ready"]) + len(h["watchlist"]) for h in live["horizons"].values())
    rows_on += sum(len(h["ready"]) + len(h["watchlist"]) for h in on["horizons"].values())
setenv(None)
print(DF.markdown(diffs["on"][-1], "last report day, `on` vs live"))
check("the sample has surfaced rows (live and on)", rows_live >= 15 and rows_on >= 15, f"{rows_live} / {rows_on}")
check("SHADOW is byte-identical to live on every one of the 5 days", all(d["identical"] for d in diffs["shadow"]))
allh = [h for d in diffs["on"] for h in d["horizons"].values()]
check("ON: no level ever moves (entry, stop, T1, T2, trigger price, risk %) on any row present in both", all(not h["levels_moved"] for h in allh), str([h["levels_moved"] for h in allh if h["levels_moved"]]))
check("ON: every differing key on a common row is either a v3_* field or conviction-derived (score, tier, size, coverage, missing layers, breakdown, thesis)", all(not h["unexplained_key_diffs"] for h in allh), str([h["unexplained_key_diffs"] for h in allh if h["unexplained_key_diffs"]]))
check("ON: the additive fields appear on the common rows (Layer 10, Layer 11, taxonomy, confluence)", all({"v3_l10", "v3_l11", "v3_taxonomy", "v3_confluence"} <= set(h["new_keys"]) for h in allh if h["in_both"]))
check("ON: layers_active and layers_not_built change as Layers 10 / 11 register (the report says what it is)", all(("layers_active" in d["top_level_diff"]) and ("layers_not_built" in d["top_level_diff"]) for d in diffs["on"]))

print("4. registration of Layers 10 / 11 in the funnel, per component")
setenv(None, l10="on")
R.apply_v3_modes()
check("L10 on alone: price_action registered, entry_refinement not", "price_action" in R.LAYER_FNS and "entry_refinement" not in R.LAYER_FNS and "price_action" in R.BUILT)
setenv(None, l11="on")
R.apply_v3_modes()
check("L11 on alone: entry_refinement registered, price_action not", "entry_refinement" in R.LAYER_FNS and "price_action" not in R.LAYER_FNS)
setenv("shadow")
R.apply_v3_modes()
check("master shadow: neither registered (the nine live layers, exactly 79e24f4)", list(R.LAYER_FNS) == ["regime", "sector", "fundamental", "quality", "rs", "accumulation", "smart_money", "stage", "technical"] and R.BUILT == list(R.LAYER_FNS))
setenv(None)
R.apply_v3_modes()
check("everything off: the nine live layers", len(R.LAYER_FNS) == 9)

print("5. scheduler wiring with the master in shadow (owner's addition C)")
os.environ.setdefault("DATABASE_URL", "postgresql://x:y@localhost:1/z")
try:
    from apscheduler.schedulers.background import BackgroundScheduler
    import scheduler as SC
    import e2_service as E2
    started = []
    BackgroundScheduler.start = lambda self, *a, **k: started.append(1)                    # register the jobs, do not run a thread
    SC._kill_switch_active = lambda *a, **k: False
    jobs_by_master = {}
    for m in (None, "shadow", "on"):
        setenv(m)
        SC._scheduler = None
        sch = SC.start()
        jobs_by_master[m or "off"] = {j.id: str(j.trigger) for j in sch.get_jobs() if str(j.trigger).startswith("cron")}
        jobs_by_master[(m or "off") + "_all"] = sorted(j.id for j in sch.get_jobs())
    setenv(None)
    j_off, j_sh = jobs_by_master["off"], jobs_by_master["shadow"]
    check("the master switch changes NO scheduled job: the same ids and the same cron triggers for off, shadow and on", j_off == j_sh == jobs_by_master["on"] and jobs_by_master["off_all"] == jobs_by_master["shadow_all"] == jobs_by_master["on_all"])
    check("the 15-minute trigger check is registered: Mon-Fri, hours 9-15, minutes 0, 15, 30, 45", j_sh.get("surge_trigger") == "cron[day_of_week='mon-fri', hour='9-15', minute='0,15,30,45']", str(j_sh.get("surge_trigger")))
    check("the 19:30 Surge report is registered (every day, 19:30 IST)", j_sh.get("surge_report_daily") == "cron[hour='19', minute='30']", str(j_sh.get("surge_report_daily")))
    check("the premarket slots are registered Mon-Fri: Engine 2 (the Event Desk's scan) at 08:00, the position engine at 08:15", "hour='8', minute='0'" in j_sh.get("engine2_premarket", "") and "mon-fri" in j_sh.get("engine2_premarket", "") and "hour='8', minute='15'" in j_sh.get("premarket", "") and "mon-fri" in j_sh.get("premarket", ""), str((j_sh.get("premarket"), j_sh.get("engine2_premarket"))))
    check("the 18:30 postclose and the hourly intraday slots are registered", "hour='18', minute='30'" in j_sh.get("postclose", "") and "intraday" in j_sh and "engine2_postclose" in j_sh and "engine2_intraday" in j_sh)
    check("the Engine 2 event desk publishes through the same jobs (premarket / intraday / postclose scans) and the report boot job exists", {"engine2_premarket", "engine2_intraday", "engine2_postclose"} <= set(jobs_by_master["shadow_all"]) and "surge_report_boot" in jobs_by_master["shadow_all"])
    code = f"""
import os, sys
sys.path.insert(0, {ROOT!r})
os.environ.setdefault("DATABASE_URL", "postgresql://x:y@localhost:1/z")
from apscheduler.schedulers.background import BackgroundScheduler
BackgroundScheduler.start = lambda self, *a, **k: None
import scheduler as SC
SC._kill_switch_active = lambda *a, **k: False
print(sorted(j.id for j in SC.start().get_jobs()))
"""
    base_env = {k: v for k, v in os.environ.items() if not k.startswith("SURGE_")}
    ids_off = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=base_env).stdout.strip()
    ids_on = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**base_env, "SURGE_P0_PERSIST": "on"}).stdout.strip()
    check("surge_shadow_rows persistence adds exactly two jobs (5-minute flush, daily 03:40 cleanup) and only when SURGE_P0_PERSIST=on; with it off the job list is the unchanged one", ids_off.startswith("[") and ids_off == str(jobs_by_master["off_all"]) and set(eval(ids_on)) - set(eval(ids_off)) == {"surge_shadow_flush", "surge_shadow_cleanup"} and set(eval(ids_off)) <= set(eval(ids_on)), ids_on[:300])
    # the callables run their code paths with the master in shadow
    setenv("shadow")
    calls = {}
    import surge_triggers as ST
    ST.run = lambda conn, fetch, now=None, report=None: calls.setdefault("run", []).append(now) or {"status": "ok"}
    import ingest, upstox_client
    class FakeConn:
        def close(self): calls["closed"] = True
    ingest.connect = lambda: FakeConn()
    class FakeStore:
        def valid_token(self): return "tok"
    upstox_client.TokenStore = FakeStore
    upstox_client.UpstoxClient = lambda store=None: type("C", (), {"quotes": staticmethod(lambda keys: {})})()
    ST.in_window = lambda now: True
    SC._skip_today = lambda name: None
    r = SC._surge_trigger_job()
    check("with the master in shadow the 15-minute job runs surge_triggers.run with a connection and the quote client, and closes the connection", r == {"status": "ok"} and len(calls.get("run", [])) == 1 and calls.get("closed") is True, str((r, calls)))
    SC._skip_today = lambda name: {"status": "skipped", "reason": "holiday"}
    check("on a holiday the job skips before touching the token or the database (unchanged by the master)", SC._surge_trigger_job() == {"status": "skipped", "reason": "holiday"})
    spawned = []
    class P:
        pid = 1
        def wait(self): return 0
    real_popen = subprocess.Popen
    E2.subprocess.Popen = lambda cmd, **kw: spawned.append((cmd, kw.get("env", {}).get("SURGE_V3_PHASE1"))) or P()
    E2._running_here = lambda: False
    r = E2._surge_report_if_idle("daily")
    E2.subprocess.Popen = real_popen
    check("the 19:30 report job starts the report process and the master switch reaches it through the environment", r.get("started") is True and spawned and spawned[0][0][-2:] == ["surge_report", "daily"] and spawned[0][1] == "shadow", str((r, spawned)))
    setenv(None)
except ModuleNotFoundError as exc:
    check("scheduler wiring test needs apscheduler and the engine's imports", False, str(exc))

print("6. the CSV loader and the mini-backtest pipeline")
import surge_v3_csv as CSV
import surge_v3_minibt as MB
small = SM.make_market(n_stocks=30, n_days=760, seed=4)
with tempfile.TemporaryDirectory() as td:
    CSV.write_synthetic(td, small)
    lctx = CSV.load_ctx(td)
check("the Q1 / Q2 CSV layout round-trips into the same bars, the index and the VIX", len(lctx.data.frames) == 30 and all(np.allclose(lctx.data.frames[s]["close"].values, small.frames[s]["close"].values) for s in small.frames) and lctx.data.index_symbol == "NIFTY500" and lctx.data.vix is not None)
cal = lctx.panels.cal
recs = MB.collect(lctx, [cal[-1 - k] for k in (60, 90, 120)])
a = MB.analyze(recs)
check("the pipeline runs end to end: rows, fills, every component table, no exception", a["rows"] == len(recs) > 0 and a["filled"] > 0 and {"l12_volume_lookahead", "l12_validity", "l11", "l10", "taxonomy_paired", "confluence", "confluence_rho"} <= set(a))
check("every record carries the component readings (Layer 10, Layer 11, tags, confluence count, volume, age) and the simulated R", all({"l10", "l11", "tags", "n_agree", "relvol20_signal", "setup_age", "r"} <= set(r) for r in recs))
tv = a["t1_variants"]
check("the four T1 variants (no floor, structure only, Fibonacci stand-in, measured move) and the two measured-move sensitivities run on the same rows, overall / per setup / per desk, and each reports tagged / actionable / rejected / simulated counts", set(tv) == {"no_floor", "floor1.5_ceil3", "floor1.5_ceil3_fib", "floor1.5_ceil3_mm", "mm_1.5x", "mm_2.0x"} and all(v["rows"] == a["rows"] for v in tv.values()) and all({"by_setup", "by_desk"} <= set(v) for v in tv.values()) and "measured_move_required" in a["no_structural_target"] and all("t1v" in r for r in recs))
check("a floor can only reject or push T1 out, never add setups: no_floor actionable >= floor actionable, and the stand-in recovers some of what the literal rule rejects", tv["no_floor"]["actionable"] >= tv["floor1.5_ceil3"]["actionable"] and tv["floor1.5_ceil3_fib"]["actionable"] >= tv["floor1.5_ceil3"]["actionable"] and tv["floor1.5_ceil3_mm"]["actionable"] >= tv["floor1.5_ceil3"]["actionable"] and tv["no_floor"]["rejected_no_structural_target"] == 0)
check("under the structure-only and Fibonacci variants no T1 pays under 1R (the walk worked on every row); the measured-move variant is allowed to (it is the defined target)", tv["floor1.5_ceil3"]["rr_t1_under_1"] == 0 and tv["floor1.5_ceil3_fib"]["rr_t1_under_1"] == 0, str(tv))
check("n < 100 is INCONCLUSIVE in every cell, never a pass", MB.stat([0.5] * 99)["verdict"] == "inconclusive" and MB.stat(list(np.random.default_rng(1).normal(0.5, 0.2, 200)))["verdict"] == "positive" and MB.stat(list(np.random.default_rng(1).normal(-0.5, 0.2, 200)))["verdict"] == "negative" and MB.stat(list(np.random.default_rng(1).normal(0.0, 1.0, 200)))["verdict"] == "no edge shown")
check("all cells on this small sample are inconclusive (the rule does its job)", a["baseline"]["verdict"] == "inconclusive" and all(v["verdict"] == "inconclusive" for t in (a["l11"], a["l10"], a["confluence"]) for v in t.values()))
cl_ = a["coverage_layers"]
check("the per-layer report on surfaced rows: weight sum 100 per horizon, mean / std / scans under the bar for every layer, Layers 10 and 11 marked as not counting toward coverage, the multiplier distribution", cl_["weight_sum"] == {"near": 100, "medium": 100, "long": 100} and set(cl_["layers"]) == set(__import__("surge_core").WEIGHTS) and cl_["layers"]["price_action"]["counts_toward_coverage"] is False and cl_["layers"]["rs"]["counts_toward_coverage"] is True and set(cl_["surfaced_mult_dist"]) == {"0.25", "0.5", "1.0"}, str(cl_["weight_sum"]))
v4_ = a["variant4_t1_r"]
check("variant 4's T1 in R for Archetype A is reported at 1.0x / 1.5x / 2.0x with the share under 1R, and the >30% flag with the default candidates is an explicit field", set(v4_["by_multiple"]) == {"1.0x", "1.5x", "2.0x"} and v4_["threshold"] == 0.30 and "flag_over_30pct_under_1R" in v4_ and "default_candidates" in v4_ and all("share_under_1R" in v for v in v4_["by_multiple"].values()), str(v4_))
rt_ = a["regime_time_series"]
check("the regime's time-series std over the last 250 scan days is reported per horizon with the verdict", set(rt_) <= {"near", "medium", "long"} and len(rt_) >= 1 and all("latest" in v and "days_non_discriminating" in v for v in rt_.values()), str(rt_)[:200])
check("the OBV check runs and decides on |rho| < 0.5", MB.obv_correlation(lctx, stride=60)["decision"] is not None)
check("spearman is exact on a monotone pair and None on too few points", MB.spearman(list(range(20)), [x * 2 for x in range(20)]) == 1.0 and MB.spearman([1, 2], [1, 2]) is None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

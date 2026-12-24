"""R-184 replay of the shipped BO_FVG module (surge_setup_v2.bo_fvg.evaluate, breakouts read oldest first), same harness as R-183: >= Rs 50 cr, levels v2 (SPEC h 120,
R:R 1.5), chase rule, valid 3, gap > 3 % = no entry, fill = daily close >= buy-stop (the smart-money rule, as live) and, for reference, buy-stop; ladder exit, 0.5 % cost."""
import os, sys, pickle, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
os.environ["SURGE_UNIFIED"] = "on"; os.environ["SURGE_U_TARGETS"] = "v2"
import e2_features as F
from surge_setup_v2 import bo_fvg as M
from surge_setup_v2.definitions import SPEC
from surge_setup_v2.pivot_detector import Pivots
from surge_setup_v2.orchestrator import chase_ok
sys.path.insert(0, "/home/claude/r183"); import importlib.util
spec = importlib.util.spec_from_file_location("r183", "/home/claude/r183/replay.py")
part, nparts = int(sys.argv[1]), int(sys.argv[2])
src = open("/home/claude/r183/replay.py").read(); ns = {}
exec(src.split("A, L = [], []")[0].replace("part, nparts = int(sys.argv[1]), int(sys.argv[2])", "part, nparts = 0, 1"), ns)
run = ns["run"]; df = ns["df"]
syms = sorted(df.symbol.unique())[part::nparts]
out = []; t0 = time.time()
for i, s in enumerate(syms):
    d = df[df.symbol == s].sort_values("trade_date").reset_index(drop=True)
    if len(d) < 300: continue
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    try: b = F.compute_features(s, d[["trade_date", "open", "high", "low", "close", "volume"]])
    except Exception: continue
    P = Pivots(b); tv = (d["close"] * d["volume"] / 1e7).rolling(20).median().values; last = -999
    for t in range(260, b.n - 1):
        if not (tv[t] >= 50.0) or t - last < SPEC["BO_FVG"]["cool"]: continue
        c = M.evaluate(b, t, P)
        if not c or c.get("stage") != "ARMED": continue
        last = t
        if not chase_ok(c["entry"], c["close"]): out.append({"symbol": s, "date": str(b.date[t])[:10], "rejected": "chase"}); continue
        own = [(c["t1_struct"], c["t1_name"])]
        for fm in ("close", "stop"):
            out.append({"symbol": s, "date": str(b.date[t])[:10], "fill": fm, **run(b, P, t, c["entry"], c["stop"], own, 120, 1.5, fm == "close")})
    if i % 50 == 0: print(part, i, len(syms), len(out), round(time.time() - t0), flush=True)
pickle.dump(out, open(f"/home/claude/r184/out_{part}.pkl", "wb")); print("done", part, len(out), round(time.time() - t0), flush=True)

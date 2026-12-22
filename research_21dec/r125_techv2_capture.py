"""r125_techv2_capture.py — R-125 (research only): the R-123 capture with the technical layer replaced by the monotone curve (technical_v2: base only, no stack / divergence bonus),
so the Layer 14 weights can be re-derived with it. technical_v2 is computed from the near-row details (rsi, dist200, slope50, slope200) and joined to every horizon by (day, symbol)."""
import pickle, sys
import numpy as np
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
from surge_rework import technical_v2_base                                          # noqa: E402  (the production function, so the research and the shadow use one formula)

near = pickle.load(open("/home/claude/r124/near_recs.pkl", "rb"))
tv2 = {}
for r in near:
    d = r.get("detail") or {}
    if all(k in d and d[k] == d[k] for k in ("technical.rsi", "technical.dist200", "technical.slope50", "technical.slope200")):
        tv2[(r["day"], r["symbol"])] = technical_v2_base(d["technical.rsi"], d["technical.dist200"], d["technical.slope50"], d["technical.slope200"])
print("technical_v2 available for", len(tv2), "of", len(near), "near rows", flush=True)
for part in ("p0", "p1"):
    recs = pickle.load(open(f"/home/claude/r123/cap_{part}.pkl", "rb"))
    hit = 0
    for r in recs:
        v = tv2.get((r["day"], r["symbol"]))
        if "layers" in r:
            r["layers"]["technical"] = v
            hit += v is not None
    pickle.dump(recs, open(f"/home/claude/r125/cap_v2_{part}.pkl", "wb"), protocol=4)
    print(part, len(recs), "rows,", hit, "with technical_v2", flush=True)

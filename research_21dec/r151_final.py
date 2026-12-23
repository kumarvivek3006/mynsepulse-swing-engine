"""r151_final.py csv_dir events.pkl outdir — R-151 final seven-setup test (r151_prereg_23dec.md)."""
import os, pickle, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import surge_v3_csv as CV, surge_setup_detectors as SD
from r148_diag import select, trades, Controls, notpicked, attach_np, stats

def main(csv, evp, outdir):
    t0 = time.time(); os.makedirs(outdir, exist_ok=True); rng = np.random.default_rng(1510)
    EV = pickle.load(open(evp, "rb")); ctx = CV.load_ctx(csv); P0 = ctx.panels
    syms = [s for s in P0.close.columns if ctx.bars(s) is not None and ctx.bars(s).n > 320]; B = {s: ctx.bars(s) for s in syms}
    tv = pd.DataFrame({s: pd.Series(B[s].turnover20_cr, index=[str(d) for d in B[s].date]) for s in syms})
    rk = tv.rank(axis=1, ascending=False, method="first")
    for e in EV:
        r = rk.at[e["day"], e["symbol"]] if e["day"] in rk.index else np.nan
        e["tier"] = None if not np.isfinite(r) else ("large" if r <= 100 else "mid" if r <= 250 else "small")
    base = {"T1": ["STRUCTURE", "REGIME"], "T2": ["SETUP", "STRUCTURE", "REGIME"], "T3": ["SETUP", "STRUCTURE", "REGIME", "RR"]}
    C = Controls(B, syms, P0.sector_of); RES = {}
    for name, req in base.items():
        L = select(EV, req); T = trades(B, L, "RR" in req)
        tier_of = {(e["symbol"], e["setup"], e["t"]): e["tier"] for e in L}
        for t in T:
            j = next((e for e in L if e["symbol"] == t["symbol"] and e["setup"] == t["setup"] and str(B[t["symbol"]].date[t["k0"]]) == t["day"]), None)
        # tier from the evaluation-day rank: map by symbol/setup via the select list order
        by = {}
        for e in L: by.setdefault((e["symbol"], e["setup"]), []).append(e)
        for t in T:
            cands = [e for e in by[(t["symbol"], t["setup"])] if e["t"] < t["k0"]]
            t["tier"] = cands[-1]["tier"] if cands else None
        firing = {}
        for t in T: firing.setdefault(t["day"], set()).add(t["symbol"])
        C.apply(T, firing); attach_np(T, notpicked(B, EV, req))
        RES[name] = {"fired": len(L), "all": stats(T, rng), "per": {s: stats([t for t in T if t["setup"] == s], rng) for s in SD.SPEC}}
        for tr in ("large", "mid", "small"):
            RES[f"{name}-{tr}"] = {"fired": None, "all": stats([t for t in T if t["tier"] == tr], rng), "per": None}
        pickle.dump(T, open(os.path.join(outdir, f"trades_{name}.pkl"), "wb"))
        print(name, len(L), RES[name]["all"].get("n"), round(RES[name]["all"].get("er", 0), 3), round(time.time() - t0), flush=True)
    pickle.dump(RES, open(os.path.join(outdir, "r151.pkl"), "wb")); print("done", flush=True)

if __name__ == "__main__":
    main(*sys.argv[1:])

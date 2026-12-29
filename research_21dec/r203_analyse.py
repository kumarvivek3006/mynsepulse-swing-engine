"""R-203: coverage, distance and reach of the final structural targets (r203b_final_ladder.py output)."""
import pickle, numpy as np
R = pickle.load(open("/home/claude/r203/f_0.pkl", "rb")) + pickle.load(open("/home/claude/r203/f_1.pkl", "rb"))
def line(nm, g):
    a = [r["lv"][0] for r in g if r["lv"][0]]; b = [r["lv"][1] for r in g if r["lv"][1]]
    print("%-18s n %4d | T1 on %5.1f%%, median %+.1f%%, reached %2.0f%% (in the time stop's window %2.0f%%), %2.0f sessions | T2 on %3.0f%%, median %+.1f%%, reached %2.0f%%" % (nm, len(g), 100*len(a)/len(g),
        np.median([x[1] for x in a]), 100*np.mean([x[2] is not None for x in a]), 100*np.mean([x[3] is not None for x in a]), np.median([x[2] for x in a if x[2] is not None]),
        100*len(b)/len(g), np.median([x[1] for x in b]), 100*np.mean([x[2] is not None for x in b])))
line("ALL", R); line("open air", [r for r in R if r["open_air"]]); line("2024-26", [r for r in R if r["date"] >= "2024"])
for s in sorted({r["setup"] for r in R}): line(s, [r for r in R if r["setup"] == s])
print("mean net R", round(np.mean([r["net_r"] for r in R]), 3), "R above T1 under 0.5R:", round(np.mean([r["lv"][0][0] < .5 for r in R if r["lv"][0]]), 2))

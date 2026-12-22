"""r134_nextopen.py csv_dir out.pkl [nosector] — EXPLORATORY: main sample, every setup bought at the next open (the cross-check's entry), to compare the two samples like for like."""
import pickle, sys
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine"); sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import r134_gate_test as GT, surge_v3_csv as CV      # noqa: E401
GT.fill = lambda b, j, x: (j + 1, float(b.o[j + 1]), True) if j + 1 < b.n else None
pickle.dump(GT.run(CV.load_ctx(sys.argv[1]), len(sys.argv) < 4), open(sys.argv[2], "wb"))

"""
THE CSV LOADER'S DELIVERY FILE (q3_delivery.csv)   python test_surge_v3_csv_delivery.py     (seconds; synthetic data)
14 Dec 2026: surge_v3_csv.load_ctx raised ValueError on the delivery step (`.dt.date.astype("datetime64[D]")`) with pandas 2.2.3 and 3.x. The synthetic
round-trip tests never wrote a q3 file, so the defect was invisible until the real files were pulled. This test writes one and reads it back.
"""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2_synthmarket as SM
import surge_v3_csv as CSV

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


small = SM.make_market(n_stocks=6, n_days=300, seed=4)
syms = sorted(small.frames)
s0, s1 = syms[0], syms[1]
dates0 = [d.date().isoformat() for d in small.frames[s0]["trade_date"].iloc[-6:]]
dates1 = [d.date().isoformat() for d in small.frames[s1]["trade_date"].iloc[-3:]]
rows = ["symbol,trade_date,delivery_pct"]
# s0 written out of date order, with one empty value (the loader drops it); s1 plain; the file is in the layout the connector export produces
order = [3, 0, 5, 1, 4, 2]
vals0 = [41.5, 42.0, 43.25, 44.0, 45.5, 46.0]
for k in order:
    rows.append(f"{s0},{dates0[k]},{'' if k == 2 else vals0[k]}")
for d, v in zip(dates1, (60.0, 61.5, 62.25)):
    rows.append(f"{s1},{d},{v}")

print("1. a q3_delivery.csv in the export layout loads")
with tempfile.TemporaryDirectory() as td:
    CSV.write_synthetic(td, small)
    with open(os.path.join(td, "q3_delivery.csv"), "w") as f:
        f.write("\n".join(rows) + "\n")
    try:
        lctx = CSV.load_ctx(td)
        err = None
    except Exception as exc:                                  # the 14 Dec defect raised ValueError here
        lctx, err = None, repr(exc)
check("load_ctx reads the q1 / q2 / q3 files without an exception", lctx is not None, str(err))
if lctx is not None:
    dl = lctx.delivery
    check("the delivery series exist for both symbols", set(dl) == {s0, s1}, str(sorted(dl)))
    d0, v0 = dl[s0]
    check("dates are datetime64[D] and sorted ascending even when the file is not", d0.dtype == np.dtype("datetime64[D]") and bool(np.all(np.diff(d0.astype("int64")) > 0)), str(d0))
    check("the empty value is dropped and the rest keep their dates (41.5 42.0 44.0 45.5 46.0 plus 43.25 absent only at index 2)", list(v0) == [41.5, 42.0, 44.0, 45.5, 46.0] and len(d0) == 5, str(list(v0)))
    check("the dates line up with the values (the first date carries 41.5 and the last 46.0)", str(d0[0]) == dates0[0] and v0[0] == 41.5 and str(d0[-1]) == dates0[5] and v0[-1] == 46.0)
    d1, v1 = dl[s1]
    check("the second symbol loads in order with float values", list(v1) == [60.0, 61.5, 62.25] and v1.dtype == np.float64 and d1.dtype == np.dtype("datetime64[D]"))

print("2. a directory without a q3 file still loads (the file is optional)")
with tempfile.TemporaryDirectory() as td:
    CSV.write_synthetic(td, small)
    l2 = CSV.load_ctx(td)
check("no q3 file: an empty delivery mapping, no exception", l2.delivery == {})

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)

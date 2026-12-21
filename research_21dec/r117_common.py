"""r117_common.py — helpers for the R-117 analyses (bootstrap by month block, halves, loaders, conviction recompute). Research only."""
import pickle
import numpy as np
from collections import defaultdict

SEL_END, CONF_START = "2023-06-30", "2023-08-01"
RNG = np.random.default_rng(117)
B = 1000
W = {"regime": (20, 12, 8), "sector": (20, 15, 8), "fundamental": (5, 25, 35), "rs": (15, 12, 10), "accumulation": (10, 12, 15), "smart_money": (10, 8, 7), "stage": (5, 5, 5),
     "technical": (8, 5, 5), "price_action": (5, 4, 4), "entry_refinement": (2, 2, 3)}
HI = {"near": 0, "medium": 1, "long": 2}


def load(paths):
    recs = []
    for p in paths:
        recs += [r for r in pickle.load(open(p, "rb")) if "error" not in r]
    recs.sort(key=lambda r: (r["day"], r["horizon"], r["symbol"]))
    return recs


def half(day):
    return "sel" if day <= SEL_END else ("conf" if day >= CONF_START else "embargo")


def bs(x, blocks):
    x = np.asarray(x, float)
    n = len(x)
    if n == 0:
        return {"n": 0, "mean": None, "lo": None, "hi": None}
    keys, inv = np.unique(np.asarray(blocks), return_inverse=True)
    num = np.bincount(inv, weights=x, minlength=len(keys))
    den = np.bincount(inv, minlength=len(keys)).astype(float)
    m = float(x.mean())
    if len(keys) < 3:
        return {"n": n, "mean": m, "lo": None, "hi": None}
    idx = RNG.integers(0, len(keys), (B, len(keys)))
    means = num[idx].sum(1) / np.maximum(den[idx].sum(1), 1e-12)
    return {"n": n, "mean": m, "lo": float(np.percentile(means, 2.5)), "hi": float(np.percentile(means, 97.5))}


def fmt(s, d=3):
    if s["n"] == 0 or s["mean"] is None:
        return "n=0"
    ci = "" if s["lo"] is None else f" [{s['lo']:+.{d}f}, {s['hi']:+.{d}f}]"
    return f"{s['mean']:+.{d}f}{ci} n={s['n']}" + (" (n<100)" if s["n"] < 100 else "")


def conv(layers, h, skip=(), only=None):
    num = den = 0.0
    for k, w in W.items():
        if k in skip or (only is not None and k not in only):
            continue
        s = layers.get(k)
        if s is None:
            continue
        num += w[HI[h]] * min(max(s, 0.0), 100.0)
        den += w[HI[h]]
    return num / den if den else None


def trade_rows(recs, plan="v2", cohort=lambda r: True):
    """unique filled trades with matched controls: list of dict(day, sym, h, R, ctrl, spread, rec). plan v2 = base/ctrl2, v3 = var v3 / ctrl, wider = var wider (v3 controls' geometry not matched: skipped)."""
    seen, out = set(), []
    for r in recs:
        if not cohort(r):
            continue
        if plan == "v2":
            t, ctr = r["base"], r.get("ctrl2")
        else:
            t, ctr = (r.get("var") or {}).get("v3"), r.get("ctrl")
        if not t or not t[2] or not ctr:
            continue
        k = (r["symbol"], t[5], r["horizon"])
        if k in seen:
            continue
        cs = [p[0] for _s, p in ctr if p and p[2]]
        if not cs:
            continue
        seen.add(k)
        out.append({"day": r["day"], "sym": r["symbol"], "h": r["horizon"], "R": float(t[0]), "ctrl": float(np.mean(cs)), "spread": float(t[0]) - float(np.mean(cs)), "rec": r})
    return out


def cell(rows, key="spread"):
    return fmt(bs([x[key] for x in rows], [x["day"][:7] for x in rows])) if rows else "n=0"


def thirds(recs, member=lambda r: True, score=lambda r: r.get("score") or 0):
    grp = defaultdict(list)
    for i, r in enumerate(recs):
        if member(r):
            grp[(r["day"], r["horizon"])].append(i)
    out = {}
    for idx in grp.values():
        idx = sorted(idx, key=lambda i: -score(recs[i]))
        n = len(idx)
        for rank, i in enumerate(idx):
            out[i] = 1 if rank < n / 3 else (2 if rank < 2 * n / 3 else 3)
    return out

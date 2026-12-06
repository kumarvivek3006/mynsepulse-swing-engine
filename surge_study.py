"""
surge_study.py — SURGE OPPORTUNITIES: the per-layer forward-return study and the Gate 1 measurement (owner's orders of 6 Dec 2026). Measurement only: nothing here writes to
a signal table, the live scan, the position engine or the swing shadow. Output: a JSON document in engine_settings (key surge_study) and `SURGE|` log lines.

Population: every symbol with price history, on every 5th SESSION from bar 260 on (the same calendar day for every symbol), so the layers that need a year of history can speak.
Signal at the close of day i; entry at the next open; forward return = next open -> close of session i+h, MINUS the index over the same stretch (market-adjusted, no costs).
Horizons: near 20 sessions, medium 126 (about 6 months), long 252 (12 months; the history gives roughly two years of signal days, so long is labelled LOW-N).
For every horizon every layer is computed with that horizon's regime tilt, stage table and quality gate, so what is measured is what the funnel would have shown.

Per layer and per horizon (train = before the window's midpoint, test = after; the mid is printed):
  coverage   share of observations on which the layer could score (a data gap is NaN, never a neutral)
  spearman   score vs forward return, train / test / all, with a MONTH-block 95% bootstrap interval (observations in a month share the market's mood)
  partial    the same after removing the effect of ATR% (volatile stocks move more whichever way; this is the control the owner asked for)
  spread     mean forward return of the top fifth minus the bottom fifth of the score (test half)
Conviction (the order's weights): additive (headline) and geometric, overall and on the rows that would be surfaced (coverage >= 0.6 and the quality gate passed), and tier A
(top 10% of that day's candidates) against the rest. Weights fitted on the train half (non-negative least squares, scores rescaled 0-1, missing filled neutral FOR THE FIT ONLY)
against the hand-set table, on the test half, with a paired month-block interval on the difference. Delivery parts (layers 6 and 7) get a fitted sign: the ATR-partial correlation on
train, kept only if the test half has the same sign (otherwise that part's weight is set to zero, as ordered).

Gate 1 (21 Dec): the backtest runs, every layer scores, and the test-half Spearman of a horizon's conviction exceeds 0.15 for at least one horizon. Caveats printed every time:
the universe is today's constituents (survivorship), overlapping windows (hence month blocks), long horizon low-n, in-sample choices (hand-set weights chosen before the data).
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone

import numpy as np

import surge_core as S
import surge_layers_a as LA

log = logging.getLogger("surge.study")
KEY = "surge_study"
LOG_PREFIX = S.LOG_PREFIX
HZ = {"near": 20, "medium": 126, "long": 252}
START_BAR = 260
STEP = 5
BOOT_REPS = 1000
LAYER_FNS = {"regime": LA.layer_regime, "sector": LA.layer_sector, "fundamental": LA.layer_fundamental, "quality": LA.layer_quality, "rs": LA.layer_rs,
             "accumulation": LA.layer_accumulation, "smart_money": LA.layer_smart_money, "stage": LA.layer_stage, "technical": LA.layer_technical}
SCORED = ["regime", "sector", "fundamental", "rs", "accumulation", "smart_money", "stage", "technical"]       # price_action and entry_refinement arrive in week 2 (layers 10-11)
GATE1_SPEARMAN = 0.15


def _f(x, nd=3):
    try:
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- pure statistics
def ranks(x):
    """Average ranks (ties share the mean rank), 0-based."""
    x = np.asarray(x, float)
    o = np.argsort(x, kind="stable")
    r = np.empty(len(x))
    r[o] = np.arange(len(x))
    s = x[o]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[i]:
            j += 1
        if j > i:
            r[o[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return r


def spearman(x, y) -> float:
    x, y = np.asarray(x, float), np.asarray(y, float)
    m = ~(np.isnan(x) | np.isnan(y))
    if m.sum() < 30:
        return float("nan")
    a, b = ranks(x[m]), ranks(y[m])
    if a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def partial_spearman(x, y, control) -> float:
    """Spearman of x with y after removing the linear effect (on ranks) of the control (ATR%)."""
    x, y, c = (np.asarray(v, float) for v in (x, y, control))
    m = ~(np.isnan(x) | np.isnan(y) | np.isnan(c))
    if m.sum() < 50:
        return float("nan")
    rx, ry, rc = ranks(x[m]), ranks(y[m]), ranks(c[m])
    Z = np.column_stack([np.ones(m.sum()), rc])
    ex = rx - Z @ np.linalg.lstsq(Z, rx, rcond=None)[0]
    ey = ry - Z @ np.linalg.lstsq(Z, ry, rcond=None)[0]
    if ex.std() == 0 or ey.std() == 0:
        return float("nan")
    return float(np.corrcoef(ex, ey)[0, 1])


def block_boot(blocks, xs: dict, y, pairs=(), reps=BOOT_REPS, seed=41):
    """Month-block bootstrap of the Spearman of each x in `xs` with y, and of the difference for each (a, b) in `pairs`, on the rows where y and every x exist (common rows, so
    differences are paired). Ranks are taken once on the pooled rows (the usual shortcut: a resample reuses the pooled ranks), which keeps 50k rows and 1000 reps fast.
    Returns {"n", "ci95": {name: [lo, hi]}, "diff_ci95": {"a-b": [lo, hi]}} or None when there is too little data."""
    y = np.asarray(y, float)
    m = ~np.isnan(y)
    for v in xs.values():
        m &= ~np.isnan(np.asarray(v, float))
    if m.sum() < 200:
        return None
    b = np.asarray(blocks)[m]
    u, inv = np.unique(b, return_inverse=True)
    if len(u) < 6:
        return None
    ry = ranks(y[m])
    rx = {k: ranks(np.asarray(v, float)[m]) for k, v in xs.items()}
    nb = len(u)
    cnt = np.bincount(inv, minlength=nb).astype(float)

    def sums(a, c):
        return (np.bincount(inv, weights=a, minlength=nb), np.bincount(inv, weights=c, minlength=nb), np.bincount(inv, weights=a * a, minlength=nb),
                np.bincount(inv, weights=c * c, minlength=nb), np.bincount(inv, weights=a * c, minlength=nb))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, nb, size=(reps, nb))
    n = cnt[idx].sum(1)
    out = {}
    for k, a in rx.items():
        sa, sc, saa, scc, sac = (s[idx].sum(1) for s in sums(a, ry))
        cov = sac / n - (sa / n) * (sc / n)
        va, vc = saa / n - (sa / n) ** 2, scc / n - (sc / n) ** 2
        with np.errstate(divide="ignore", invalid="ignore"):
            out[k] = cov / np.sqrt(va * vc)
    ci = lambda v: [_f(np.nanpercentile(v, 2.5)), _f(np.nanpercentile(v, 97.5))]               # noqa: E731
    return {"n": int(m.sum()), "months": int(nb), "ci95": {k: ci(v) for k, v in out.items()}, "diff_ci95": {f"{a}-{b_}": ci(out[a] - out[b_]) for a, b_ in pairs}}


def nnls(X, y, iters=3000):
    """Non-negative least squares by coordinate descent (small problems; no scipy on the service). Returns the weight vector."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    w = np.zeros(X.shape[1])
    G = X.T @ X
    b = X.T @ y
    for _ in range(iters):
        old = w.copy()
        for k in range(len(w)):
            if G[k, k] <= 0:
                continue
            w[k] = max(0.0, (b[k] - G[k] @ w + G[k, k] * w[k]) / G[k, k])
        if np.abs(w - old).max() < 1e-10:
            break
    return w


def quintile_spread(x, y):
    """(mean y of the top fifth of x) - (mean y of the bottom fifth), and the two group sizes; NaN rows dropped."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    m = ~(np.isnan(x) | np.isnan(y))
    if m.sum() < 100:
        return None
    x, y = x[m], y[m]
    lo, hi = np.percentile(x, 20), np.percentile(x, 80)
    top, bot = y[x >= hi], y[x <= lo]
    if len(top) < 20 or len(bot) < 20:
        return None
    return float(top.mean() - bot.mean())


def layer_stats(x, y, atr, month, train, test) -> dict:
    x = np.asarray(x, float)
    cov = float((~np.isnan(x)).mean()) if len(x) else 0.0
    out = {"coverage": _f(cov, 3), "n_scored": int((~np.isnan(x)).sum())}
    for nm, sel in (("all", np.ones(len(x), bool)), ("train", train), ("test", test)):
        out[f"rho_{nm}"] = _f(spearman(x[sel], y[sel]))
        out[f"partial_{nm}"] = _f(partial_spearman(x[sel], y[sel], atr[sel]))
    for nm, sel in (("all", np.ones(len(x), bool)), ("test", test)):
        bb = block_boot(np.asarray(month)[sel], {"x": x[sel]}, y[sel])
        out[f"ci95_{nm}"] = bb["ci95"]["x"] if bb else None
    sp = quintile_spread(x[test], y[test])
    out["top_minus_bottom_fifth_test_pp"] = _f(sp, 2)
    pa, pb = out["partial_train"], out["partial_test"]
    out["sign_train_test_agree"] = None if pa is None or pb is None else bool(np.sign(pa) == np.sign(pb) and abs(pa) > 0.005 and abs(pb) > 0.005)
    return out


# ---------------------------------------------------------------------------------------------- collection
def collect(ctx, step: int = STEP, start_bar: int = START_BAR, prog=None, symbols=None) -> dict:
    """{horizon: {column: array}} with one row per (symbol, sampled day) that has a forward return for that horizon."""
    from e2_fwd import _market
    P = ctx.panels
    cal = P.cal.values.astype("datetime64[D]")
    days = list(range(start_bar, len(cal) - 1, step))
    syms = [s for s in (symbols or P.close.columns) if ctx.bars(s) is not None]
    cols = SCORED + ["conv_add", "conv_geo", "coverage", "gate", "acc_deliv", "sm_deliv", "adj", "atr", "date", "month", "sym", "tier_day"]
    acc = {h: {c: [] for c in cols} for h in HZ}
    for si, s in enumerate(syms):
        b = ctx.bars(s)
        mk = _market(ctx.data, b)
        for i in days:
            j = ctx.bi(s, i)
            if j is None or b.date[j] != cal[i] or np.isnan(b.atr_pct[j]) or j + 1 >= b.n or b.o[j + 1] <= 0 or np.isnan(mk[j]):
                continue
            for hn, hs in HZ.items():
                if j + hs >= b.n or np.isnan(mk[j + hs]):
                    continue
                adj = 100.0 * (b.c[j + hs] / b.o[j + 1] - 1.0) - 100.0 * (mk[j + hs] / mk[j] - 1.0)
                res = {nm: fn(ctx, s, i, hn) for nm, fn in LAYER_FNS.items()}
                ca, cv, _ = S.conviction(res, hn, "additive")
                cg, _, _ = S.conviction(res, hn, "geometric")
                a = acc[hn]
                for nm in SCORED:
                    a[nm].append(np.nan if res[nm].score is None else res[nm].score)
                a["conv_add"].append(np.nan if ca is None else ca)
                a["conv_geo"].append(np.nan if cg is None else cg)
                a["coverage"].append(cv)
                a["gate"].append(1.0 if res["quality"].passed is not False else 0.0)
                a["acc_deliv"].append(res["accumulation"].detail.get("parts", {}).get("delivery", np.nan) if res["accumulation"].score is not None else np.nan)
                a["sm_deliv"].append(res["smart_money"].detail.get("parts", {}).get("deliv_spikes", np.nan) if res["smart_money"].score is not None else np.nan)
                a["adj"].append(adj)
                a["atr"].append(float(b.atr_pct[j]))
                a["date"].append(cal[i])
                a["month"].append(int(str(cal[i])[:4]) * 12 + int(str(cal[i])[5:7]))
                a["sym"].append(s)
                a["tier_day"].append(i)
        if prog and (si + 1) % 50 == 0:
            prog(f"{si + 1}/{len(syms)} symbols")
    out = {}
    for hn, a in acc.items():
        out[hn] = {c: (np.array(v, dtype="datetime64[D]") if c == "date" else np.array(v, dtype=object) if c == "sym" else np.array(v, dtype=float)) for c, v in a.items()}
    return out


# ---------------------------------------------------------------------------------------------- study
def tier_flags(day, conv, surfaced):
    """True for rows in the top 10% of that day's surfaced candidates (tier A)."""
    out = np.zeros(len(conv), bool)
    for d in np.unique(day[surfaced]):
        ix = np.flatnonzero((day == d) & surfaced)
        if len(ix) < 10:
            continue
        cut = np.percentile(conv[ix], 90)
        out[ix[conv[ix] >= cut]] = True
    return out


def study_h(A: dict, mid64, hn: str) -> dict:
    y, atr, mon, d = A["adj"], A["atr"], A["month"], A["date"]
    train = d < mid64
    test = ~train
    res = {"horizon": hn, "forward_sessions": HZ[hn], "n": int(len(y)), "n_train": int(train.sum()), "n_test": int(test.sum()), "low_n": bool(hn == "long"),
           "signal_days": int(len(np.unique(d))), "mean_adj_pct": _f(np.nanmean(y), 3) if len(y) else None}
    if len(y) < 500:
        res["error"] = "too few observations"
        return res
    res["layers"] = {k: layer_stats(A[k], y, atr, mon, train, test) for k in SCORED + ["conv_add", "conv_geo"]}
    surfaced = (A["coverage"] >= S.MIN_COVERAGE) & (A["gate"] == 1.0) & ~np.isnan(A["conv_add"])
    res["surfaced"] = {"rows": int(surfaced.sum()), "share": _f(surfaced.mean()), "coverage_mean": _f(np.nanmean(A["coverage"]), 3),
                       "share_with_coverage_ge_min": _f((A["coverage"] >= S.MIN_COVERAGE).mean()), "gate_fail_share": _f(1.0 - A["gate"].mean())}
    if surfaced.sum() > 300:
        s_ = {k: v[surfaced] for k, v in A.items()}
        sl = layer_stats(s_["conv_add"], s_["adj"], s_["atr"], s_["month"], s_["date"] < mid64, s_["date"] >= mid64)
        res["conv_surfaced"] = sl
        tf = tier_flags(s_["tier_day"], s_["conv_add"], np.ones(len(s_["adj"]), bool))
        te = s_["date"] >= mid64
        res["tier_A_vs_rest_test"] = {"A_n": int((tf & te).sum()), "A_mean_pp": _f(s_["adj"][tf & te].mean(), 2) if (tf & te).sum() else None,
                                      "rest_mean_pp": _f(s_["adj"][~tf & te].mean(), 2) if (~tf & te).sum() else None}
    # fitted weights (train half) against the hand-set table (test half)
    X = np.column_stack([np.where(np.isnan(A[k]), 50.0, A[k]) / 100.0 for k in SCORED])
    lo, hi = np.nanpercentile(y, 1), np.nanpercentile(y, 99)
    yw = np.clip(y, lo, hi)
    if train.sum() > 300:
        Xc, yc = X[train] - X[train].mean(0), yw[train] - yw[train].mean()
        w = nnls(Xc, yc)
        if w.sum() > 0:
            wn = 100.0 * w / w.sum()
            fitted = X @ wn
            hand = A["conv_add"]
            bb = block_boot(mon[test], {"fitted": fitted[test], "hand": hand[test]}, y[test], pairs=[("fitted", "hand")])
            res["fitted_vs_hand_set"] = {"fitted_weights": {k: _f(v, 1) for k, v in zip(SCORED, wn)},
                                         "hand_set_weights": {k: S.WEIGHTS[k][hn] for k in SCORED},
                                         "rho_test_fitted": _f(spearman(fitted[test], y[test])), "rho_test_hand": _f(spearman(hand[test], y[test])),
                                         "rho_train_fitted": _f(spearman(fitted[train], y[train])),
                                         "paired_ci95": bb, "deploy_fitted_rule": "fitted replaces hand-set only if it beats it on the test half by the owner's margin (0.02R); R arrives with layers 10-14 "
                                                                                  "(this table is in forward return, rank correlation, as the proxy)"}
    # delivery parts: fitted sign with ATR control
    ds = {}
    for k in ("acc_deliv", "sm_deliv"):
        x = A[k]
        pa, pb = partial_spearman(x[train], y[train], atr[train]), partial_spearman(x[test], y[test], atr[test])
        bt = block_boot(mon[train], {"x": x[train]}, y[train])
        stable = bool(not np.isnan(pa) and not np.isnan(pb) and np.sign(pa) == np.sign(pb) and abs(pa) > 0.005 and abs(pb) > 0.005)
        ds[k] = {"coverage": _f(float((~np.isnan(x)).mean())), "partial_train": _f(pa), "partial_test": _f(pb), "ci95_train_raw": bt["ci95"]["x"] if bt else None,
                 "fitted_sign": (1 if pa > 0 else -1) if not np.isnan(pa) else None, "stable_across_halves": stable, "weight": "keep fitted sign" if stable else "set to zero (unstable)"}
    res["delivery_parts"] = ds
    return res


def compute(ctx, out: dict, prog=None, step: int = STEP) -> dict:
    P = ctx.panels
    import e2_backtest as BT
    mid = P.cal[max(0, len(P.cal) - BT.WINDOW_BARS // 2)]
    mid64 = np.datetime64(mid, "D")
    out["window"] = {"start": str(P.cal[0].date()), "split": str(mid.date()), "end": str(P.cal[-1].date()), "first_signal_bar": START_BAR, "sample_every_sessions": step}
    out["data"] = {"symbols": int(len(P.close.columns)), "fundamentals_symbols": len(ctx.fund), "shareholding_symbols": len(ctx.share), "delivery_symbols": len(ctx.delivery),
                   "gaps": ["events_calendar empty", "no FII/DII flow", "no F&O OI", "no block deals", "no results announcement dates (filing lag used)", "no MF-only holding (DII total)",
                            "no intraday (VWAP/POC are daily approximations)"]}
    cols = collect(ctx, step=step, prog=prog)
    out["horizons"] = {hn: study_h(A, mid64, hn) for hn, A in cols.items()}
    g1 = {}
    for hn, r in out["horizons"].items():
        c = (r.get("layers") or {}).get("conv_add") or {}
        t, ci = c.get("rho_test"), c.get("ci95_test")
        g1[hn] = {"rho_test": t, "ci95_test": ci, "pass_gt_0.15": bool(t is not None and t > GATE1_SPEARMAN), "ci_excludes_zero": bool(ci and ci[0] is not None and ci[0] > 0)}
    out["gate1"] = {"rule": "test-half Spearman of the horizon's conviction > 0.15 for at least one horizon", "by_horizon": g1,
                    "pass": any(v["pass_gt_0.15"] for v in g1.values()),
                    "all_layers_score": {k: all(((r.get("layers") or {}).get(k) or {}).get("n_scored", 0) > 0 for r in out["horizons"].values()) for k in SCORED}}
    return out


def render(d: dict) -> str:
    L = [f"SURGE study {d.get('state')} runtime {d.get('runtime_sec')}s  window {json.dumps(d.get('window'))}", f"data {json.dumps(d.get('data'), default=str)}"]
    for hn, r in (d.get("horizons") or {}).items():
        L.append(f"== {hn} ({r.get('forward_sessions')} sessions){' LOW-N' if r.get('low_n') else ''}: n {r.get('n')} (train {r.get('n_train')}, test {r.get('n_test')}), signal days {r.get('signal_days')}, "
                 f"mean adj {r.get('mean_adj_pct')}%  {r.get('error', '')}")
        for k, v in (r.get("layers") or {}).items():
            L.append(f"  {k:12s} cov {v['coverage']}  rho train {v['rho_train']} test {v['rho_test']} ci_test {v['ci95_test']} | atr-partial train {v['partial_train']} test {v['partial_test']} "
                     f"| top-bottom fifth {v['top_minus_bottom_fifth_test_pp']}pp | sign agrees {v['sign_train_test_agree']}")
        for k in ("surfaced", "conv_surfaced", "tier_A_vs_rest_test", "fitted_vs_hand_set", "delivery_parts"):
            if r.get(k) is not None:
                L.append(f"  {k} " + json.dumps(r[k], default=str))
    L.append("gate1 " + json.dumps(d.get("gate1"), default=str))
    L.append("caveats: survivorship (today's constituents); overlapping windows (month blocks); long horizon low-n; hand-set weights chosen before the data; no costs; R-multiple results need layers 10-14")
    if d.get("error"):
        L.append(f"error: {d['error']}")
    return "\n".join(L)


def log_markdown(md: str) -> int:
    n = 0
    for line in md.splitlines():
        for i in range(0, max(len(line), 1), 1400):
            log.info("%s%s", LOG_PREFIX, line[i:i + 1400])
            n += 1
    return n


def run(conn=None, trigger: str = "manual") -> dict:
    from ingest import connect
    import surge_data as SD
    own = conn is None
    conn = conn or connect()
    t0 = time.time()
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trigger": trigger, "state": "running", "note": "Measurement only."}
    try:
        ctx = SD.build_ctx(conn)
        compute(ctx, out, prog=lambda m: log.info("%sprogress %s", LOG_PREFIX, m))
        out["state"] = "done"
    except Exception as e:                                                             # noqa: BLE001
        log.exception("surge study failed")
        out["state"], out["error"] = "failed", f"{type(e).__name__}: {e}"[:300]
    out["runtime_sec"] = round(time.time() - t0)
    try:
        with conn.cursor() as cur:
            cur.execute("insert into engine_settings (key, value, updated_at) values (%s, %s::jsonb, now()) "
                        "on conflict (key) do update set value = excluded.value, updated_at = now()", (KEY, json.dumps(out, default=str)))
        conn.commit()
    except Exception:                                                                  # noqa: BLE001
        conn.rollback()
        log.exception("could not store the surge study")
    try:
        log_markdown(render(out))
    finally:
        if own:
            conn.close()
    return out

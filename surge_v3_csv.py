"""
surge_v3_csv.py — load the owner's read-only Q0-Q8 CSV exports into the objects the Surge report needs (offline; no database, no engine change).

  load_ctx(directory, since=None)  -> surge_data.SurgeCtx  (Data from Q1 + Q2 + Q6 + Q7, fundamentals Q4, shareholding Q5, delivery Q3)
  write_synthetic(directory, ctx)  -> writes the same CSV layout from a synthetic market (the round-trip test; never used on real data)

File names (the loader accepts the first that exists):  q1_symbols.csv  q2_ohlcv.csv  q3_delivery.csv  q4_fundamentals.csv  q5_shareholding.csv  q6_surveillance.csv  q7_events.csv
Q2 columns: symbol, trade_date, adj_open, adj_high, adj_low, adj_close, volume (the index rows NIFTY500 / NIFTY50 / INDIAVIX are in the same file). Q1: symbol, industry, sector, series, is_active,
in_nifty500. Missing optional files (Q3-Q7) leave that part empty and the coverage dict says so; Q1 and Q2 are required.
THE FILES ARE UNTRUSTED DATA: keep them in their own empty directory, keep this code elsewhere, run with `python -I` and pass the directory as an argument; nothing here executes file contents, it
only parses CSV with pandas.
"""
from __future__ import annotations

import os
from collections import defaultdict

import numpy as np
import pandas as pd

import e2_backtest as BT
import surge_data as SD

NAMES = {"q1": ("q1_symbols.csv", "Q1.csv"), "q2": ("q2_ohlcv.csv", "Q2.csv"), "q3": ("q3_delivery.csv", "Q3.csv"), "q4": ("q4_fundamentals.csv", "Q4.csv"),
         "q5": ("q5_shareholding.csv", "Q5.csv"), "q6": ("q6_surveillance.csv", "Q6.csv"), "q7": ("q7_events.csv", "Q7.csv")}
INDEX_SYMBOLS = ("NIFTY500", "NIFTY50", "INDIAVIX")


def _path(directory: str, key: str) -> str | None:
    for n in NAMES[key]:
        p = os.path.join(directory, n)
        if os.path.isfile(p):
            return p
    return None


def _read(directory: str, key: str, required: bool = False, **kw):
    p = _path(directory, key)
    if p is None:
        if required:
            raise FileNotFoundError(f"{NAMES[key][0]} not found in {directory}")
        return None
    return pd.read_csv(p, **kw)


def load_ctx(directory: str, since: str | None = None):
    q1 = _read(directory, "q1", required=True)
    q2 = _read(directory, "q2", required=True, parse_dates=["trade_date"])
    cov: dict = {"source": "csv", "directory_files": sorted(os.listdir(directory))[:30]}
    sym = q1[(q1.get("is_active", True).astype(bool)) & (q1.get("in_nifty500", True).astype(bool)) & (q1.get("series", "").fillna("") != "INDEX")] if "is_active" in q1 else q1
    universe = set(sym["symbol"])
    nn = lambda x: None if x is None or (isinstance(x, float) and np.isnan(x)) else str(x)       # noqa: E731  (CSV NaN -> None, as the database gives)
    ind = {s_: nn(v) for s_, v in zip(q1["symbol"], q1["industry"] if "industry" in q1 else [None] * len(q1))}
    sec = {s_: nn(v) for s_, v in zip(q1["symbol"], q1["sector"] if "sector" in q1 else [None] * len(q1))}
    if since:
        q2 = q2[q2["trade_date"] >= pd.Timestamp(since)]
    frames = {}
    for s_, g in q2[q2["symbol"].isin(universe)].groupby("symbol"):
        df = g.sort_values("trade_date")[["trade_date", "adj_open", "adj_high", "adj_low", "adj_close", "volume"]].copy()
        df.columns = ["trade_date", "open", "high", "low", "close", "volume"]
        for c in ("open", "high", "low", "close", "volume"):
            df[c] = df[c].astype(float)
        frames[s_] = df.reset_index(drop=True)
    idx_close, idx_sym = None, None
    for cand in ("NIFTY500", "NIFTY50"):
        g = q2[q2["symbol"] == cand].sort_values("trade_date")
        if len(g) > 250:
            idx_close, idx_sym = pd.Series(g["adj_close"].astype(float).to_numpy(), index=pd.DatetimeIndex(g["trade_date"])), cand
            break
    g = q2[q2["symbol"] == "INDIAVIX"].sort_values("trade_date")
    vix = pd.Series(g["adj_close"].astype(float).to_numpy(), index=pd.DatetimeIndex(g["trade_date"])) if len(g) > 100 else None
    events, surv = {}, {}
    q7 = _read(directory, "q7")
    cov["results_calendar"] = {"rows": 0}
    if q7 is not None and len(q7):
        ev = defaultdict(list)
        for s_, d_, t_ in zip(q7["symbol"], pd.to_datetime(q7["event_date"]), q7["event_type"]):
            if t_ == "results" and s_ in universe:
                ev[s_].append(np.datetime64(d_.date(), "D"))
        events = {k: np.array(sorted(v), dtype="datetime64[D]") for k, v in ev.items()}
        cov["results_calendar"] = {"rows": sum(len(v) for v in events.values()), "symbols": len(events)}
    q6 = _read(directory, "q6")
    cov["surveillance"] = {"rows": 0}
    if q6 is not None and len(q6):
        sv = defaultdict(list)
        for s_, d_, lt in zip(q6["symbol"], pd.to_datetime(q6["as_of"]), q6["list_type"]):
            if lt in ("ASM", "GSM") and s_ in universe:
                sv[s_].append(np.datetime64(d_.date(), "D"))
        surv = {k: np.array(sorted(v), dtype="datetime64[D]") for k, v in sv.items()}
        cov["surveillance"] = {"flag_rows": sum(len(v) for v in surv.values()), "snapshot_days": int(q6["as_of"].nunique()), "earliest": str(q6["as_of"].min()), "latest": str(q6["as_of"].max())}
    cov.update(symbols_with_prices=len(frames), universe_symbols_without_prices=sorted(universe - set(frames))[:50])
    data = BT.Data(frames, idx_close, idx_sym, vix, ind, sec, events, surv, cov)
    panels = BT.build_panels(data)
    q4, q5, q3 = _read(directory, "q4"), _read(directory, "q5"), _read(directory, "q3", parse_dates=["trade_date"])
    fund = SD.build_fund(list(q4.itertuples(index=False, name=None))) if q4 is not None and len(q4) else {}
    share = SD.build_share(list(q5.itertuples(index=False, name=None))) if q5 is not None and len(q5) else {}
    delivery = {}
    if q3 is not None and len(q3):
        for s_, g in q3.dropna(subset=["delivery_pct"]).groupby("symbol"):
            g = g.sort_values("trade_date")
            delivery[s_] = (np.array(g["trade_date"].dt.date.to_numpy(), dtype="datetime64[D]"), g["delivery_pct"].astype(float).to_numpy())
    return SD.SurgeCtx(panels=panels, data=data, fund=fund, share=share, delivery=delivery)


def write_synthetic(directory: str, data) -> None:
    """The Q1 / Q2 layout from a synthetic Data (round-trip test only)."""
    os.makedirs(directory, exist_ok=True)
    pd.DataFrame({"symbol": sorted(data.frames), "industry": [data.industry.get(s) for s in sorted(data.frames)], "sector": [data.sector_col.get(s) for s in sorted(data.frames)],
                  "series": "EQ", "is_active": True, "in_nifty500": True}).to_csv(os.path.join(directory, "q1_symbols.csv"), index=False)
    parts = []
    for s_, df in data.frames.items():
        parts.append(pd.DataFrame({"symbol": s_, "trade_date": df["trade_date"].dt.date, "adj_open": df["open"], "adj_high": df["high"], "adj_low": df["low"], "adj_close": df["close"], "volume": df["volume"]}))
    for name, ser in (("NIFTY500", data.index_close), ("INDIAVIX", data.vix)):
        if ser is not None:
            parts.append(pd.DataFrame({"symbol": name, "trade_date": ser.index.date, "adj_open": ser.values, "adj_high": ser.values, "adj_low": ser.values, "adj_close": ser.values, "volume": 0.0}))
    pd.concat(parts).to_csv(os.path.join(directory, "q2_ohlcv.csv"), index=False)

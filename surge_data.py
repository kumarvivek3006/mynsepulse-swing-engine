"""
surge_data.py — SURGE OPPORTUNITIES adapter layer (6 Dec 2026). Turns database rows into the context the layers read. Pure builders (testable without a database) plus thin
loaders. Nothing here writes to the database. Slow data (fundamentals, shareholding) is wrapped in surge_core.AsOf, so a layer asking "as of day d" can only see what had
been filed by d (45-day lag, 60 for the March quarter).

Layers never touch the database: they get a SurgeCtx. A symbol with no rows simply has no AsOf entry; the layer then reports a data gap instead of failing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

import surge_core as S


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _d(x) -> date:
    return x.date() if isinstance(x, datetime) else x


FUND_COLS = ("revenue", "ebitda", "opm_pct", "pat", "eps", "debt_equity", "roce_pct", "operating_cashflow", "receivable_days")
SHARE_COLS = ("promoter_pct", "promoter_pledge_pct", "fii_pct", "dii_pct")


def build_fund(rows) -> dict[str, S.AsOf]:
    """rows: (symbol, period_end, revenue, ebitda, opm_pct, pat, eps, debt_equity, roce_pct, operating_cashflow, receivable_days) -> symbol -> AsOf."""
    by: dict[str, list] = {}
    for r in rows:
        pe = _d(r[1])
        rec = {"period_end": pe}
        for k, v in zip(FUND_COLS, r[2:]):
            rec[k] = _f(v)
        by.setdefault(r[0], []).append((pe, rec))
    return {s: S.AsOf(v) for s, v in by.items()}


def build_share(rows) -> dict[str, S.AsOf]:
    """rows: (symbol, period_end, promoter_pct, promoter_pledge_pct, fii_pct, dii_pct) -> symbol -> AsOf."""
    by: dict[str, list] = {}
    for r in rows:
        pe = _d(r[1])
        rec = {"period_end": pe}
        for k, v in zip(SHARE_COLS, r[2:]):
            rec[k] = _f(v)
        by.setdefault(r[0], []).append((pe, rec))
    return {s: S.AsOf(v) for s, v in by.items()}


def load_fundamentals(conn) -> dict[str, S.AsOf]:
    with conn.cursor() as cur:
        cur.execute("select symbol, period_end, revenue, ebitda, opm_pct, pat, eps, debt_equity, roce_pct, operating_cashflow, receivable_days "
                    "from fundamentals_quarterly order by symbol, period_end")
        return build_fund(cur.fetchall())


def load_shareholding(conn) -> dict[str, S.AsOf]:
    with conn.cursor() as cur:
        cur.execute("select symbol, period_end, promoter_pct, promoter_pledge_pct, fii_pct, dii_pct from shareholding order by symbol, period_end")
        return build_share(cur.fetchall())


@dataclass
class SurgeCtx:
    panels: object                                   # e2_backtest.Panels (close, rs_pct, sector_of, sector_rank, regime, cal)
    data: object = None                              # e2_backtest.Data (frames per symbol, vix, industry)
    fund: dict[str, S.AsOf] = field(default_factory=dict)
    share: dict[str, S.AsOf] = field(default_factory=dict)
    cache: dict = field(default_factory=dict)            # per-run memo for cross-sectional work (percentiles per day, rolling highs)

    def day(self, i: int) -> date:
        return self.panels.cal[i].date()

    def bars(self, sym: str):
        """Per-symbol arrays (e2_features.Bars), built once. None when the symbol has too little history."""
        k = ("bars", sym)
        if k not in self.cache:
            import e2_features as F
            df = self.data.frames.get(sym) if self.data is not None else None
            self.cache[k] = F.compute_features(sym, df) if df is not None else None
        return self.cache[k]

    def bi(self, sym: str, i: int) -> int | None:
        """Index of the symbol's own bar for panel day i: the bar on that date, else the latest one before it (never after). None when there is none."""
        import numpy as np
        b = self.bars(sym)
        if b is None:
            return None
        d = np.datetime64(self.panels.cal[i].date(), "D")
        j = int(np.searchsorted(b.date, d, side="right")) - 1
        return j if j >= 0 else None


def build_ctx(conn, window_bars: int | None = None) -> SurgeCtx:
    """Production loader: daily bars -> panels (same builders the position engine uses), plus the as-of fundamentals and shareholding."""
    import e2_backtest as BT
    data = BT.load_from_db(conn, window_bars) if window_bars else BT.load_from_db(conn)
    return SurgeCtx(panels=BT.build_panels(data), data=data, fund=load_fundamentals(conn), share=load_shareholding(conn))

"""
surge_harness.py — OFFLINE VALIDATION HARNESS (Phase 1 item 1, owner's order of 12 Dec 2026).

One trade at a time, event-driven on daily bars, in R terms: signal -> fill -> stop / targets / ladder -> exits -> costs. It is the instrument every Phase 1 mini-backtest uses.
Nothing live imports this module; it reads no database and writes nothing. Gated by nothing because it has no live effect (SURGE_V3_PHASE1 governs the components, not this tool).

Design: the fill, gap, circuit, halt, results-date and costs-in-prices rules are the position engine's own (e2_manage.simulate), re-implemented here around a POLICY so the same loop can run
  E2Policy        the position engine's exits: tightest-of stop, T1 2R sells 50%, break-even next bar, T2 3R sells 25%, trail min(EMA20, chandelier). With FlatCost this reproduces
                  e2_manage.simulate trade by trade (test_surge_harness.py compares every field on a fixed sample): that is the proof the harness's fills are the engine's fills.
  SurgeL13Policy  the Surge card as written: Layer 13's stop and T1 / T2 as ABSOLUTE prices, the R-ladder (+2R stop to BE + 0.5R, +3R trail 20EMA, +5R 10EMA, +10R 8EMA, +20R lock +15R),
                  the per-horizon time stop. Pre-registered readings of the card text, stated here and in the report that uses them (each a constructor argument):
                    * a rung arms on the bar whose HIGH reaches entry + r x R and takes effect from the NEXT bar (as the engine's break-even does);
                    * the stop only ratchets up ("never below" every earlier stage);
                    * partials (owner's order of 12 Dec): PRIMARY variant A = 50% at T1, 50% on the trail (the 7 Dec and 11 Dec handovers, literally); B = 50% T1 / 25% T2 / 25% trail;
                      C = 50% at T2, 50% trail. The live card text says "at T2 sell half", which is variant C and contradicts the handover: a UI correction item, not a code change;
                    * time stop: at session `time_stop_sessions`, if the close is under entry + TIME_STOP_R x R the position leaves at the next open; above that it stays, to max_hold =
                      1.5 x time_stop_sessions (primary, the 7 Dec handover's "1.5x extension above +1R"); 2.0 x is the sensitivity (max_hold_mult=2.0).
Costs: a CostModel adds price slippage per side and the charges.
  FlatCost         COST_RT 0.30% round trip + 0.10% slippage per side (the engine's; used for the equivalence proof)
  IndianDelivery   itemised: STT 0.1% each side, DP charge Rs 15.34 per sell DAY, GST 18% on (brokerage + exchange + DP), slippage 0.10% per side and 0.20% when the 20-session median turnover is under
                   LOW_LIQ_CR (Rs 10 crore: MY choice, the order names no threshold). Profile "owner" = exactly those four items; profile "full" also adds exchange 0.00345% and stamp 0.015% on the buy.
                   Position value = min(equity x risk% / risk_frac, equity x max position %) (Rs 10 lakh, 1%, 20%: e2_portfolio's own caps), so the flat DP fee is a real fraction of the trade.
Intrabar: a bar that touches the stop and a target resolves AGAINST us (stop first); a gap through a stop fills at the open; a buy-stop fills at max(trigger, open); a pullback row's touch and reclaim in the SAME
bar is not counted unless same_bar_pullback=True (the order inside a daily bar is unknown).
R is the engine's R: net return on the position / risk fraction (entry - stop) / entry.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

import e2_manage as M
from e2_core import ema

LOW_LIQ_CR = float(os.environ.get("HARNESS_LOW_LIQ_CR", "10"))


# ---------------------------------------------------------------------------------------------- costs
class FlatCost:
    """The position engine's: flat round-trip cost subtracted from the return, slippage in the prices."""
    name = "flat"

    def __init__(self, cost_rt: float = M.COST_RT, slip: float = M.SLIP):
        self.cost_rt, self.slip = cost_rt, slip

    def slip_in(self, liq_cr=None) -> float:
        return self.slip

    def slip_out(self, liq_cr=None) -> float:
        return self.slip

    def charges(self, entry: float, exits: list, sell_days: list, notional: float | None) -> dict:
        return {"total_frac": self.cost_rt, "total_rs": None}


@dataclass
class Sizing:
    equity: float = 1_000_000.0
    risk_pct: float = 0.01
    max_pos_pct: float = 0.20

    def notional(self, risk_frac: float) -> float:
        return min(self.equity * self.risk_pct / risk_frac, self.equity * self.max_pos_pct) if risk_frac > 0 else 0.0


class IndianDelivery:
    """Itemised delivery costs. Quantity is fractional (no lot rounding): the error is far below the cost being measured."""

    def __init__(self, profile: str = "owner", stt: float = 0.001, dp_rs: float = 15.34, gst: float = 0.18, slip: float = 0.001, slip_low: float = 0.002,
                 low_liq_cr: float = LOW_LIQ_CR, sizing: Sizing | None = None, brokerage: float = 0.0):
        if profile not in ("owner", "full"):
            raise ValueError("profile is owner | full")
        self.name = f"indian_delivery_{profile}"
        self.stt, self.dp_rs, self.gst, self.slip, self.slip_low, self.low_liq_cr = stt, dp_rs, gst, slip, slip_low, low_liq_cr
        self.exchange = 0.0000345 if profile == "full" else 0.0
        self.stamp_buy = 0.00015 if profile == "full" else 0.0
        self.brokerage = brokerage
        self.sizing = sizing or Sizing()

    def _low(self, liq_cr) -> bool:
        return liq_cr is not None and liq_cr < self.low_liq_cr

    def slip_in(self, liq_cr=None) -> float:
        return self.slip_low if self._low(liq_cr) else self.slip

    def slip_out(self, liq_cr=None) -> float:
        return self.slip_low if self._low(liq_cr) else self.slip

    def charges(self, entry: float, exits: list, sell_days: list, notional: float | None) -> dict:
        """entry and exit prices are the post-slippage fills. exits: (idx, price, fraction, reason). Rupee charges on a position of `notional` rupees bought at `entry`."""
        qty = notional / entry
        buy_value = notional
        sell_value = sum(qty * f * px for _, px, f, _ in exits)
        stt = self.stt * (buy_value + sell_value)
        dp = self.dp_rs * len(set(sell_days))                      # one DP debit per scrip per sell day, however many sells that day
        exch = self.exchange * (buy_value + sell_value)
        stamp = self.stamp_buy * buy_value
        brok = self.brokerage * (buy_value + sell_value)
        gst = self.gst * (brok + exch + dp)
        total = stt + dp + exch + stamp + brok + gst
        return {"stt": stt, "dp": dp, "exchange": exch, "stamp": stamp, "brokerage": brok, "gst": gst, "total_rs": total, "total_frac": total / notional, "notional": notional}


def turnover_cr(b, j: int, n: int = 20) -> float | None:
    """Median daily turnover (close x volume) of the n sessions ending at j, in Rs crore."""
    lo = j - n + 1
    if lo < 0:
        return None
    x = b.c[lo:j + 1] * b.v[lo:j + 1]
    return float(np.median(x)) / 1e7 if np.isfinite(x).all() else None


# ---------------------------------------------------------------------------------------------- signal and trade
@dataclass
class Signal:
    symbol: str
    idx: int                                  # bar on whose close the signal exists
    date: object
    stop: float                               # the setup's invalidation price (Layer 13's stop for a Surge row)
    entry_stop: float | None = None           # buy-stop trigger; None = market on the next open
    entry_expiry: int = 5                     # sessions the buy-stop rests
    t1: float | None = None
    t2: float | None = None
    horizon: str | None = None
    legs: dict | None = None                  # {"pullback": {"ema20": x, "reclaim": y, "touched_at_report": bool}} : the second trigger leg of a pullback row
    liq_cr: float | None = None
    levels_fn: object = None                  # callable(entry) -> {"stop", "t1", "t2", "time_stop_sessions"} or (None, reason): levels recomputed at the actual fill, as the live monitor does
    detector: str = "surge"
    family: str = ""
    quality: float = 0.0
    score: float | None = None
    sector: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class HTrade(M.Trade):
    gross_ret: float = 0.0                    # return before the flat / itemised charges (slippage is already in the prices)
    cost_frac: float = 0.0
    cost_detail: dict = field(default_factory=dict)
    notional: float | None = None
    r_gross: float = 0.0
    policy: str = ""
    cost_model: str = ""
    levels: dict = field(default_factory=dict)


def from_candidate(c) -> Signal:
    """A position-engine Candidate as a Signal (the equivalence test and any e2 detector run)."""
    return Signal(c.symbol, c.idx, c.date, float(c.stop), entry_stop=c.meta.get("entry_stop"), entry_expiry=int(c.meta.get("entry_expiry", 5)), detector=c.detector, family=c.family,
                  quality=c.quality, score=c.score, sector=c.sector, meta=c.meta, levels_fn=None, t1=None, t2=None, horizon=None)


# ---------------------------------------------------------------------------------------------- policies
def _ema_cached(b, span: int) -> np.ndarray:
    k = f"_h_ema{span}"
    if not hasattr(b, k):
        setattr(b, k, ema(np.asarray(b.c, float), span))
    return getattr(b, k)


class E2Policy:
    """The position engine's trade management. Same arithmetic as e2_manage.simulate, in the harness's hooks."""
    name = "e2"

    def init(self, b, sig, entry, ref_open):
        atr = float(b.atr14[sig.idx])
        opts = [entry * (1 - M.STOP_PCT)]
        if not np.isnan(atr):
            opts.append(entry - M.STOP_ATR * atr)
        if sig.stop < entry:
            opts.append(sig.stop)
        stop = max(opts)
        floored = False
        if not np.isnan(atr) and entry - stop < M.MIN_RISK_ATR * atr:
            stop, floored = entry - M.MIN_RISK_ATR * atr, True
        if ref_open <= sig.stop or ref_open <= stop:
            return None, False, "open_below_stop", {}
        return float(stop), floored, None, {}

    def targets(self, sig, entry, R, extra):
        return {"t1": entry + M.T1_R * R, "t2": entry + M.T2_R * R}

    def new_state(self):
        return {"stage": 0}

    def max_hold(self, sig, extra):
        return M.MAX_HOLD

    def sells(self, st, b, t, entry, R, tg, tr):
        out, pending = [], None
        if st["stage"] == 0 and b.h[t] >= tg["t1"]:
            out.append((max(tg["t1"], float(b.o[t])), M.T1_FRAC, "T1"))
            st["stage"] = 1
            tr.be_idx, tr.be_date = t + 1, b.date[min(t + 1, b.n - 1)]
            pending = entry
        if st["stage"] == 1 and b.h[t] >= tg["t2"]:
            out.append((max(tg["t2"], float(b.o[t])), M.T2_FRAC, "T2"))
            st["stage"] = 2
        return out, pending

    def stop_reason(self, st):
        return "stop" if st["stage"] == 0 else ("breakeven_stop" if st["stage"] == 1 else "trail_stop")

    def next_stop(self, st, b, t, entry, R, stop_now, pending, hh_close):
        if pending is not None:
            stop_now = max(stop_now, pending)
        if st["stage"] == 2:
            trail = min(float(b.ema20[t]), hh_close - M.TRAIL_ATR * float(b.atr14[t]))
            stop_now = max(stop_now, trail, entry)
        return stop_now

    def time_stop(self, st, k, b, t, entry, R, extra):
        return k == M.TIME_STOP_BARS and st["stage"] == 0 and b.c[t] < entry + M.TIME_STOP_R * R


LADDER = ((2.0, "be_half", None), (3.0, "trail", 20), (5.0, "trail", 10), (10.0, "trail", 8), (20.0, "lock15", 8))
TIME_STOP_DEFAULT = {"near": 40, "medium": 130, "long": 250}


class SurgeL13Policy:
    """The Surge card: Layer 13's stop and absolute T1 / T2, the R-ladder and the horizon time stop (readings in the module docstring)."""
    name = "surge_l13"

    VARIANTS = {"A": (("t1", 0.5),),                          # PRIMARY (owner, 12 Dec; the 7 Dec and 11 Dec handovers): 50% at T1, 50% on the trail
                "B": (("t1", 0.5), ("t2", 0.25)),             # 50% at T1, 25% at T2, 25% on the trail
                "C": (("t2", 0.5),)}                          # 50% at T2, 50% on the trail (what the live card text says: "at T2 sell half")

    @classmethod
    def variant(cls, name: str, **kw):
        return cls(partials=cls.VARIANTS[name], **kw)

    def __init__(self, partials=None, time_stop_r: float = 1.0, max_hold_mult: float = 1.5, time_stop=None):
        self.partials = tuple(self.VARIANTS["A"] if partials is None else partials)
        self.time_stop_r, self.max_hold_mult = time_stop_r, max_hold_mult
        self.ts_by_horizon = dict(time_stop or TIME_STOP_DEFAULT)

    def init(self, b, sig, entry, ref_open):
        stop, t1, t2, tss = sig.stop, sig.t1, sig.t2, None
        if sig.levels_fn is not None:                                   # the live monitor recomputes at the fill; so does the harness
            lv = sig.levels_fn(entry)
            if not isinstance(lv, dict):
                return None, False, (lv[1] if isinstance(lv, tuple) and len(lv) > 1 and lv[1] else "no_levels_at_fill"), {}
            stop, t1, t2, tss = lv["stop"], lv["t1"], lv["t2"], lv.get("time_stop_sessions")
        if stop is None or t1 is None or t2 is None:
            return None, False, "no_levels", {}
        if ref_open <= stop:
            return None, False, "open_below_stop", {}
        if stop >= entry:
            return None, False, "stop_not_below_entry", {}
        if entry >= t1:
            return None, False, "entry_beyond_t1", {}
        ts = int(tss or self.ts_by_horizon.get(sig.horizon or "near", 40))
        return float(stop), False, None, {"t1": float(t1), "t2": float(t2), "ts": ts}

    def targets(self, sig, entry, R, extra):
        return {"t1": extra["t1"], "t2": extra["t2"]}

    def new_state(self):
        return {"rungs": 0, "done": set(), "trail": None, "armed": False}

    def max_hold(self, sig, extra):
        return int(self.max_hold_mult * extra["ts"])

    def sells(self, st, b, t, entry, R, tg, tr):
        out = []
        for key, frac in self.partials:
            if key not in st["done"] and b.h[t] >= tg[key]:
                out.append((max(tg[key], float(b.o[t])), frac, key.upper()))
                st["done"].add(key)
        pending = None
        while st["rungs"] < len(LADDER) and b.h[t] >= entry + LADDER[st["rungs"]][0] * R:      # rungs reached on this bar's high arm for the NEXT bar
            r, kind, span = LADDER[st["rungs"]]
            st["rungs"] += 1
            st["armed"] = True
            if kind == "be_half":
                pending = max(pending or 0.0, entry + 0.5 * R)
            elif kind == "trail":
                st["trail"] = span
            else:                                                                                  # lock15
                pending = max(pending or 0.0, entry + 15.0 * R)
                st["trail"] = span
        return out, pending

    def stop_reason(self, st):
        return "stop" if not st["armed"] else ("breakeven_stop" if st["trail"] is None else "trail_stop")

    def next_stop(self, st, b, t, entry, R, stop_now, pending, hh_close):
        if pending is not None:
            stop_now = max(stop_now, pending)
        if st["trail"] is not None:
            e = _ema_cached(b, st["trail"])[t]
            if np.isfinite(e):
                stop_now = max(stop_now, float(e))                                                # ratchet: never below an earlier stage
        return stop_now

    def time_stop(self, st, k, b, t, entry, R, extra):
        return k == extra["ts"] and b.c[t] < entry + self.time_stop_r * R


# ---------------------------------------------------------------------------------------------- fill
def _find_fill(b, sig, same_bar_pullback: bool):
    """(bar, reference price, leg) of the first fill, or (None, None, reason). Market on the next open when there is no buy-stop."""
    e0 = sig.idx + 1
    if sig.entry_stop is None:
        return e0, float(b.o[e0]), "market_open"
    pb = (sig.legs or {}).get("pullback")
    hi_end = min(sig.idx + 1 + int(sig.entry_expiry), b.n)
    for t in range(e0, hi_end):
        if b.h[t] >= sig.entry_stop:                                                              # the pivot leg wins when both legs are met
            return t, max(float(sig.entry_stop), float(b.o[t])), "buy_stop"
        if pb is not None:
            touched = bool(pb.get("touched_at_report")) or any(b.l[s] <= pb["ema20"] for s in range(e0, t))
            if not touched and same_bar_pullback and b.l[t] <= pb["ema20"]:
                touched = True
            if touched and b.h[t] >= pb["reclaim"]:
                return t, max(float(pb["reclaim"]), float(b.o[t])), "pullback_reclaim"
    return None, None, "never_triggered"


# ---------------------------------------------------------------------------------------------- the trade
def simulate(b, sig: Signal, policy=None, cost=None, sizing: Sizing | None = None, events: np.ndarray | None = None, same_bar_pullback: bool = False) -> HTrade:
    """events: sorted np.datetime64[D] results dates of this symbol (or None)."""
    policy = policy or E2Policy()
    cost = cost or FlatCost()
    sizing = sizing or getattr(cost, "sizing", None) or Sizing()
    liq = sig.liq_cr
    s_in, s_out = cost.slip_in(liq), cost.slip_out(liq)
    tr = HTrade(b.symbol, sig.detector, sig.idx, sig.date, family=sig.family, quality=sig.quality, score=sig.score, sector=sig.sector, meta=sig.meta,
                policy=policy.name, cost_model=cost.name)
    e = sig.idx + 1
    if e >= b.n:
        tr.skipped = "no_next_bar"
        return tr
    e, ref_open, leg = _find_fill(b, sig, same_bar_pullback)
    if e is None:
        tr.skipped = leg
        return tr
    entry = ref_open * (1 + s_in)
    if M._locked(b, e):
        tr.skipped = "entry_bar_circuit_locked"
        return tr
    stop, floored, skip, extra = policy.init(b, sig, entry, ref_open)
    if skip:
        tr.skipped = skip
        return tr
    d_end = b.date[e + 1] if e + 1 < b.n else b.date[e] + np.timedelta64(1, "D")
    if events is not None and len(events) and M._event_between(events, b.date[sig.idx], d_end):
        tr.skipped = "results_before_entry"
        return tr
    R = entry - stop
    tr.entry_idx, tr.entry_date, tr.entry, tr.stop0 = e, b.date[e], entry, stop
    tr.risk_frac, tr.floored = R / entry, floored
    tg = policy.targets(sig, entry, R, extra)
    tr.levels = {"stop": stop, **tg, "leg": leg, **{k: v for k, v in extra.items() if k not in tg}}
    st = policy.new_state()
    max_hold = policy.max_hold(sig, extra)

    rem, stop_now, realised = 1.0, stop, 0.0
    marks, mfe, mae = [], 0.0, 0.0
    flatten_next = None
    hh_close = entry
    last = min(b.n - 1, e + max_hold)
    sell_days: list = []

    def leave(t: int, px: float, frac: float, reason: str) -> None:
        nonlocal rem, realised
        px = px * (1 - s_out)
        tr.exits.append((int(t), float(px), float(frac), reason))
        sell_days.append(b.date[t])
        realised += frac * (px / entry - 1.0)
        rem -= frac

    for t in range(e, last + 1):
        k = t - e + 1
        if t > e and (b.date[t] - b.date[t - 1]).astype(int) > M.HALT_GAP_DAYS and flatten_next is None:
            leave(t, float(b.o[t]), rem, "halt_gap_exit")
            tr.reason = "halt_gap_exit"
            break
        if flatten_next is not None:
            leave(t, float(b.o[t]), rem, flatten_next)
            tr.reason = flatten_next
            break
        locked = M._locked(b, t)
        if t > e and b.o[t] <= stop_now and not locked:
            leave(t, float(b.o[t]), rem, "stop_gap")
            tr.reason = "stop_gap"
            break
        pending = None
        if not locked:
            if b.l[t] <= stop_now:
                leave(t, stop_now, rem, "stop")
                tr.reason = policy.stop_reason(st)
                break
            sells, pending = policy.sells(st, b, t, entry, R, tg, tr)
            for px, frac, why in sells:
                leave(t, px, frac, why)
        else:
            flatten_next = "circuit_exit"
        r_hi, r_lo = (b.h[t] - entry) / R, (b.l[t] - entry) / R
        mfe, mae = max(mfe, r_hi), min(mae, r_lo)
        marks.append(realised + rem * (b.c[t] / entry - 1.0))
        hh_close = max(hh_close, float(b.c[t]))
        stop_now = policy.next_stop(st, b, t, entry, R, stop_now, pending, hh_close)
        if rem > 1e-9 and flatten_next is None:
            if events is not None and len(events) and t + 1 < b.n and M._event_between(events, b.date[t], b.date[t + 1]):
                leave(t, float(b.c[t]), rem, "results_exit")
                tr.reason = "results_exit"
                break
            if policy.time_stop(st, k, b, t, entry, R, extra):
                flatten_next = "time_stop"
        if t == last and rem > 1e-9:
            leave(t, float(b.c[t]), rem, "open_at_end" if t == b.n - 1 and k < max_hold else "max_hold")
            tr.reason = tr.exits[-1][3]
            tr.open_at_end = (t == b.n - 1 and k < max_hold)
        if rem <= 1e-9:
            break

    if rem > 1e-9:
        t = len(marks) + e - 1
        leave(t, float(b.c[t]), rem, "open_at_end")
        tr.reason, tr.open_at_end = "open_at_end", True
    tr.exit_idx = tr.exits[-1][0]
    tr.exit_date = b.date[tr.exit_idx]
    tr.bars = tr.exit_idx - e + 1
    if not tr.reason:                                                  # a position sold out by its partials alone (Surge policy with partials summing to 1)
        tr.reason = tr.exits[-1][3]
    notional = sizing.notional(tr.risk_frac) if tr.risk_frac > 0 else None
    ch = cost.charges(entry, tr.exits, sell_days, notional)
    tr.gross_ret, tr.cost_frac, tr.cost_detail, tr.notional = realised, ch["total_frac"], ch, notional
    tr.ret = realised - tr.cost_frac
    tr.r = tr.ret / tr.risk_frac if tr.risk_frac > 0 else 0.0
    tr.r_gross = realised / tr.risk_frac if tr.risk_frac > 0 else 0.0
    tr.mfe_r, tr.mae_r = float(mfe), float(mae)
    m = np.array(marks, float)
    tr.marks = m
    tr.mark_dates = b.date[e:e + len(m)]
    return tr


# ---------------------------------------------------------------------------------------------- Surge report rows
def signal_from_row(row: dict, b, as_of, hn: str | None = None, recompute: bool = True) -> Signal | None:
    """A Surge report row as a Signal. READY / LATE: market on the next open. ARMED: the buy-stop (valid arm_expiry_sessions). Any other watchlist row: its trigger, resting ONE session (the next
    19:30 report replaces it); a pullback row carries its second leg. With recompute (the live monitor's behaviour) the levels are re-derived at the actual fill by surge_report.levels_for and the
    horizon's risk cap applies at that entry."""
    hn = hn or row.get("horizon")
    j = int(np.searchsorted(b.date, np.datetime64(as_of, "D"), side="right")) - 1
    if j < 0 or hn is None:
        return None
    status, ss = row.get("status"), row.get("setup_state")
    entry_stop, expiry, legs = None, 1, None
    if status != "ready":
        entry_stop = row.get("trigger_price") or row.get("entry_price")
        if entry_stop is None:
            return None
        if ss == "armed":
            expiry = int(row.get("arm_expiry_sessions") or 5)
        z = row.get("pullback_zone") or {}
        if row.get("trigger_type") == "pullback_20ema" and z.get("ema20") and z.get("reclaim"):
            lc = row.get("last_close")
            legs = {"pullback": {"ema20": float(z["ema20"]), "reclaim": float(z["reclaim"]), "touched_at_report": bool(lc is not None and lc <= z["ema20"])}}
    levels_fn = None
    if recompute:
        import surge_report as R
        trig = dict(row.get("trigger") or {"status": "watchlist"})
        trig.setdefault("status", status or "watchlist")
        if "bar" not in trig and trig.get("sessions_ago") is not None:
            trig["bar"] = j - int(trig["sessions_ago"])

        def levels_fn(entry, _b=b, _j=j, _hn=hn, _t=trig):
            lv, info = R.levels_for(_b, _j, entry, _hn, _t)
            if lv is None:
                return None, "no_levels_at_new_entry"
            if lv["risk_pct"] > R.RISK_CAP[_hn]:
                return None, f"risk_cap_at_fill_{lv['risk_pct']}"
            return {"stop": lv["stop_price"], "t1": lv["t1_price"], "t2": lv["t2_price"], "time_stop_sessions": lv.get("time_stop_sessions")}
    return Signal(row["symbol"], j, b.date[j], float(row["stop_price"]), entry_stop=None if entry_stop is None else float(entry_stop), entry_expiry=expiry,
                  t1=float(row["t1_price"]), t2=float(row["t2_price"]), horizon=hn, legs=legs, liq_cr=turnover_cr(b, j), levels_fn=levels_fn, detector=f"surge:{row.get('trigger_type') or status}",
                  score=row.get("score"), meta={"row_status": status, "setup_state": ss, "tier": row.get("tier")})


# ---------------------------------------------------------------------------------------------- summaries
def summarize(trades: list, boot: int = 1000, seed: int = 0) -> dict:
    """Filled trades only. n, mean net R and gross R, cost drag in R, win rate, bootstrap 95% interval of mean net R (resampling trades; callers that need the date-block interval resample themselves).
    n < 100 is flagged `inconclusive`: the order's rule is that such a cell gets no verdict."""
    f = [t for t in trades if not t.skipped]
    out = {"signals": len(trades), "filled": len(f), "skipped": {}}
    for t in trades:
        if t.skipped:
            out["skipped"][t.skipped] = out["skipped"].get(t.skipped, 0) + 1
    if not f:
        return {**out, "inconclusive": True}
    r = np.array([t.r for t in f], float)
    rg = np.array([t.r_gross for t in f], float)
    rng = np.random.default_rng(seed)
    means = np.array([r[rng.integers(0, len(r), len(r))].mean() for _ in range(boot)]) if len(r) > 1 else np.array([r.mean()])
    out.update(net_r=float(r.mean()), gross_r=float(rg.mean()), cost_r=float((rg - r).mean()), win_rate=float((r > 0).mean()), ci95=[float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))],
               inconclusive=len(f) < 100)
    return out

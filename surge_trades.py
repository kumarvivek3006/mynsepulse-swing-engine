"""
surge_trades.py — ITEM 9b: THE DYNAMIC LEVEL ENGINE (owner's order of 12 Dec 2026, 19:11 IST). Built locally; not pushed.

What it is. Once a trigger fires, the card's stop and target stop being a snapshot. A TRADE is opened and its levels move with price, day by day, by the R-ladder. Two kinds of trade, both kept, never conflated:
  auto   origin 'auto'  ("algorithmic")  a shadow trade opened by the trigger monitor on EVERY ARMED fire: entry = the fire's entry, stop / T1 / T2 = the fire's lock. Nothing a trader did.
  user   origin 'user'  ("your trade")   the trader clicked "I took this" (optional fill price). Entry = the fill when given, else the card's original entry; stop / T1 / T2 = the card's original levels.
The same symbol can carry one of each: two rows, two badges. The ladder moves each from ITS OWN entry (R = entry - initial stop).

The ladder (R = entry - initial stop; a rung is reached when a bar's HIGH touches entry + rung x R). A stop only ratchets UP, never down, and applies from the NEXT bar (no look-ahead):
  +2R   stop to entry + 0.5R
  +3R   TRAIL_3R  "swing_or_20ema" (default) | "20ema"      swing_or_20ema = the HIGHER of the latest confirmed swing low (3 bars each side, last 30 sessions, below the close) and the 20-day EMA
  +5R   10-day EMA
  +10R  TRAIL_10R "5ema" (default) | "8ema"
  +20R  TRAIL_20R "30wma" (default) | "lock15_8ema"        30wma = the 150-session simple average (30 weeks of 5 sessions); lock15_8ema = a stop of at least entry + 15R and the 8-day EMA
R-40 (owner, 12 Dec 19:40 IST): at +20R the trail REFERENCE switches from the 5-day EMA to the 30wma; the stop still only ratchets up (STOP_NEVER_LOOSENS = True). If the 30wma is below the stop in force, the stop is HELD
until the 30wma catches up; from +20R the 5-day EMA no longer moves it (the winner breathes), and the profit already protected is never given back. The rung event says so, and every trade stores STOP_NEVER_LOOSENS.
A bar whose OPEN is at or below the stop exits at the open (a gap through the stop); otherwise a bar whose LOW touches the stop exits at the stop. Time stop: at the horizon's session count (from the fire's levels, else 40 / 130 / 250), a trade that has
not reached +2R and closes below +1R exits at that close. The fire day's own bar is NOT processed (the intraday order of the entry and the low is unknowable): the first bar is the next session.
TARGET_EXTENSION "on" | "off" (default off): with a bar volume of at least 1.5 x the prior 20-day average, reaching +3R extends the working target to +5R, +5R to +8R, +8R to +15R (one step per bar volume-confirmed).
Targets are tracked, not traded: T1 / T2 touches are events; partial exits are NOT modelled (closed_r is the whole position's R).

The variant (all four settings) is stored on every trade and logged on every event.

Switch SURGE_V3_TRADES = off | shadow | on. DEFAULT OFF, and it does NOT follow the Phase 1 master (an explicit decision: a push must not start writing trades on its own).
  off     nothing: no table, no write, no route data, no job. 79e24f4 / adab329 byte-identical.
  shadow  auto trades are opened and the daily job moves them, logged as SURGE|TRADES|; the trades route serves them; "I took this" is refused.
  on      shadow plus user marks.
Writes only surge_trades and surge_trade_events (self-creating, RLS on). Never reads a layer, never changes a tier, a score, a size, a report row or a published signal.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone

import numpy as np

log = logging.getLogger("surge.trades")
IST = timezone(timedelta(hours=5, minutes=30))
T = "surge_trades"
TE = "surge_trade_events"
ACT = "surge_trade_activity"
VALUES = ("off", "shadow", "on")
RUNGS = (2.0, 3.0, 5.0, 10.0, 20.0)
EXT_STEPS = ((3.0, 5.0), (5.0, 8.0), (8.0, 15.0))        # reaching the first on volume extends the target to the second
EXT_VOLUME_RATIO = 1.5
SWING_K, SWING_LOOK = 3, 30
SMA_30W = 150
TIME_STOP_DEFAULT = {"near": 40, "medium": 130, "long": 250}
TIME_STOP_R = 1.0
BARS_LOOKBACK = 420
RECENT_CLOSED_DAYS = 30
EVENT_KINDS = ("opened", "t1_hit", "t2_hit", "rung_hit", "stop_trailed", "target_extended", "stopped", "time_stop", "data_flag", "manual_close", "trigger_ignored_already_active", "cleanup_closed")

DDL = f"""
create table if not exists {T} (
    id              bigserial primary key,
    origin          text not null check (origin in ('auto', 'user')),
    symbol          text not null,
    horizon         text not null,
    signal_key      text not null,
    state           text not null default 'ACTIVE' check (state in ('ACTIVE', 'CLOSED')),
    entry_date      date not null,
    entry_price     numeric not null,
    fill_given      boolean not null default false,
    initial_stop    numeric not null,
    initial_t1      numeric,
    initial_t2      numeric,
    r_unit          numeric not null,
    current_stop    numeric not null,
    current_t1      numeric,
    current_t2      numeric,
    rung            int not null default 0,
    trail_ref       text,
    ext_level       int not null default 0,
    t1_hit          boolean not null default false,
    t2_hit          boolean not null default false,
    sessions        int not null default 0,
    time_stop_sessions int not null,
    last_bar_date   date not null,
    ref_close       numeric,
    last_close      numeric,
    r_now           numeric,
    mfe_r           numeric,
    mae_r           numeric,
    variant         jsonb not null,
    exit_date       date,
    exit_price      numeric,
    exit_reason     text,
    closed_r        numeric,
    flagged         text,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);
create unique index if not exists {T}_uq on {T} (signal_key, origin);
create index if not exists {T}_active on {T} (state, symbol);
create table if not exists {TE} (
    id          bigserial primary key,
    trade_id    bigint not null references {T}(id) on delete cascade,
    event_date  date not null,
    kind        text not null,
    rung        int not null default 0,
    from_stop   numeric,
    to_stop     numeric,
    from_target numeric,
    to_target   numeric,
    price       numeric,
    note        text,
    variant     jsonb,
    created_at  timestamptz not null default now()
);
create unique index if not exists {TE}_uq on {TE} (trade_id, event_date, kind, rung);
create index if not exists {TE}_trade on {TE} (trade_id, event_date);
alter table {T} add column if not exists quantity numeric;
alter table {T} add column if not exists signal_snapshot jsonb;
create table if not exists {ACT} (
    id          bigserial primary key,
    event_at    timestamptz not null default now(),
    event_date  date not null,
    symbol      text not null,
    horizon     text not null,
    kind        text not null,
    signal_key  text not null,
    price       numeric,
    trade_id    bigint,
    note        text,
    created_at  timestamptz not null default now()
);
create unique index if not exists {ACT}_uq on {ACT} (signal_key, kind);
create index if not exists {ACT}_day on {ACT} (event_date desc);
alter table {T} enable row level security;
alter table {TE} enable row level security;
alter table {ACT} enable row level security;
"""


# ------------------------------------------------------------------------------------------------ the switch
def mode(env=None) -> str:
    """off | shadow | on. SURGE_V3_TRADES only (default off; the Phase 1 master does NOT turn it on). An invalid value is off, loudly."""
    env = os.environ if env is None else env
    raw = env.get("SURGE_V3_TRADES")
    if raw is None or raw.strip() == "":
        return "off"
    v = raw.strip().lower()
    if v not in VALUES:
        log.error("SURGE_V3_TRADES=%r is not off|shadow|on; using off", raw)
        return "off"
    return v


_OFF = ("0", "off", "false", "no")
_ON = ("1", "on", "true", "yes")


def _flag(name: str, env=None) -> bool:
    """A behavioural switch that is ON by default (the owner's ruling of 19 Dec). An invalid value is ON, loudly."""
    env = os.environ if env is None else env
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return True
    v = raw.strip().lower()
    if v in _OFF:
        return False
    if v not in _ON:
        log.error("%s=%r is not on|off; using on", name, raw)
    return True


def skip_zero_size() -> bool:
    """SURGE_TRADES_SKIP_ZERO_SIZE (default on): a size-0 row never opens a tracking trade."""
    return _flag("SURGE_TRADES_SKIP_ZERO_SIZE")


def one_open_per_horizon() -> bool:
    """SURGE_TRADES_ONE_OPEN (default on): one open algorithmic trade per symbol and horizon."""
    return _flag("SURGE_TRADES_ONE_OPEN")


_ensured: set = set()


def ensure_schema(conn) -> None:
    """Self-creating (the owner runs no SQL). Once per process."""
    if T in _ensured:
        return
    with conn.cursor() as cur:
        cur.execute(DDL)
    conn.commit()
    _ensured.add(T)


# ------------------------------------------------------------------------------------------------ the ladder's settings
class TradeLadder:
    """The rung choices, as constructor arguments (the Phase 2 backtests build one per variant). An unknown value raises: a typo never silently runs another ladder."""
    TRAIL_3R_CHOICES = ("swing_or_20ema", "20ema")
    TRAIL_10R_CHOICES = ("5ema", "8ema")
    TRAIL_20R_CHOICES = ("30wma", "lock15_8ema")

    def __init__(self, TRAIL_3R: str = "swing_or_20ema", TRAIL_10R: str = "5ema", TRAIL_20R: str = "30wma", TARGET_EXTENSION: str = "off"):
        if TRAIL_3R not in self.TRAIL_3R_CHOICES:
            raise ValueError(f"TRAIL_3R={TRAIL_3R!r} is not one of {self.TRAIL_3R_CHOICES}")
        if TRAIL_10R not in self.TRAIL_10R_CHOICES:
            raise ValueError(f"TRAIL_10R={TRAIL_10R!r} is not one of {self.TRAIL_10R_CHOICES}")
        if TRAIL_20R not in self.TRAIL_20R_CHOICES:
            raise ValueError(f"TRAIL_20R={TRAIL_20R!r} is not one of {self.TRAIL_20R_CHOICES}")
        if TARGET_EXTENSION not in ("on", "off"):
            raise ValueError(f"TARGET_EXTENSION={TARGET_EXTENSION!r} is not on|off")
        self.TRAIL_3R, self.TRAIL_10R, self.TRAIL_20R, self.TARGET_EXTENSION = TRAIL_3R, TRAIL_10R, TRAIL_20R, TARGET_EXTENSION

    @classmethod
    def from_env(cls, env=None) -> "TradeLadder":
        """SURGE_TRAIL_3R / SURGE_TRAIL_10R / SURGE_TRAIL_20R / SURGE_TARGET_EXTENSION; unset = the defaults. An invalid value raises (the caller logs it at ERROR and opens no trade)."""
        env = os.environ if env is None else env
        kw = {k: env[f"SURGE_{k}"].strip().lower() for k in ("TRAIL_3R", "TRAIL_10R", "TRAIL_20R", "TARGET_EXTENSION") if (env.get(f"SURGE_{k}") or "").strip()}
        return cls(**kw)

    def as_dict(self) -> dict:
        return {"TRAIL_3R": self.TRAIL_3R, "TRAIL_10R": self.TRAIL_10R, "TRAIL_20R": self.TRAIL_20R, "TARGET_EXTENSION": self.TARGET_EXTENSION}

    def trail_ref_for(self, rung: int) -> str | None:
        """The trailing reference once `rung` rungs (1..5) have been reached. Rung 1 (+2R) has none: it is a flat stop."""
        return {1: None, 2: self.TRAIL_3R, 3: "10ema", 4: self.TRAIL_10R, 5: self.TRAIL_20R}[rung]


# ------------------------------------------------------------------------------------------------ pure helpers
def _tick(x: float) -> float:
    return round(round(float(x) / 0.05) * 0.05, 2)


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _day(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    try:
        return date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def _ema(a: np.ndarray, span: int) -> np.ndarray:
    import e2_core as C
    return C.ema(np.asarray(a, float), span)


def _sma(a: np.ndarray, n: int) -> np.ndarray:
    a = np.asarray(a, float)
    out = np.full(len(a), np.nan)
    if len(a) >= n:
        cs = np.cumsum(np.insert(a, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


class Series:
    """The causal indicator series of one symbol's bars (each value at bar t uses bars up to t only)."""

    def __init__(self, dates, o, h, l, c, v):
        self.d = [_day(x) for x in dates]
        self.o, self.h, self.l, self.c, self.v = (np.asarray(x, float) for x in (o, h, l, c, v))
        self.n = len(self.d)
        self.ema = {s: _ema(self.c, s) for s in (5, 8, 10, 20)}
        self.sma150 = _sma(self.c, SMA_30W)
        import e2_core as C
        j, conf = C.swing_points(self.l, SWING_K, "low")
        self.sw_j, self.sw_conf = j, conf

    def swing_low(self, t: int) -> float | None:
        """The latest swing low confirmed by bar t (3 bars each side) within the last 30 sessions and below the close at t."""
        m = (self.sw_conf <= t) & (self.sw_j >= t - SWING_LOOK) & (self.l[self.sw_j] < self.c[t]) if len(self.sw_j) else np.array([], dtype=bool)
        if not m.any():
            return None
        return float(self.l[self.sw_j[m][-1]])

    def vol_ratio(self, t: int) -> float | None:
        if t < 20:
            return None
        base = float(np.mean(self.v[t - 20:t]))
        return float(self.v[t] / base) if base > 0 else None

    def ref_value(self, name: str | None, t: int) -> float | None:
        if name is None:
            return None
        if name == "20ema":
            x = self.ema[20][t] if t >= 19 else np.nan
        elif name == "10ema":
            x = self.ema[10][t] if t >= 9 else np.nan
        elif name == "8ema":
            x = self.ema[8][t] if t >= 7 else np.nan
        elif name == "5ema":
            x = self.ema[5][t] if t >= 4 else np.nan
        elif name == "30wma":
            x = self.sma150[t]
        elif name == "lock15_8ema":
            x = self.ema[8][t] if t >= 7 else np.nan
        elif name == "swing_or_20ema":                                   # the HIGHER (tighter) of the two that exist
            e = float(self.ema[20][t]) if t >= 19 else np.nan
            s = self.swing_low(t)
            cands = [v for v in (e, s) if v is not None and np.isfinite(v)]
            x = max(cands) if cands else np.nan
        else:
            raise ValueError(f"unknown trail reference {name!r}")
        return float(x) if np.isfinite(x) else None


def new_trade(symbol, horizon, origin, entry_date, entry, stop, t1, t2, ladder: TradeLadder, time_stop_sessions=None, signal_key=None, fill_given=False) -> dict:
    """The trade dict (what the table holds). R = entry - initial stop. None when the levels do not make a long trade."""
    entry, stop = _f(entry), _f(stop)
    if entry is None or stop is None or stop >= entry or entry <= 0:
        return {}
    r = entry - stop
    ts = int(time_stop_sessions or TIME_STOP_DEFAULT.get(horizon or "near", 40))
    return {"origin": origin, "symbol": symbol, "horizon": horizon, "signal_key": signal_key or f"{symbol}|{horizon}|{entry_date}", "state": "ACTIVE", "entry_date": _day(entry_date), "entry_price": entry,
            "fill_given": bool(fill_given), "initial_stop": stop, "initial_t1": _f(t1), "initial_t2": _f(t2), "r_unit": r, "current_stop": stop, "current_t1": _f(t1), "current_t2": _f(t2),
            "rung": 0, "trail_ref": None, "ext_level": 0, "t1_hit": False, "t2_hit": False, "sessions": 0, "time_stop_sessions": ts, "last_bar_date": _day(entry_date), "ref_close": None,
            "last_close": None, "r_now": None, "mfe_r": None, "mae_r": None, "variant": ladder.as_dict(), "exit_date": None, "exit_price": None, "exit_reason": None, "closed_r": None, "flagged": None}


def _fmt(x) -> str:
    s = f"{float(x):,.2f}"
    return s[:-3] if s.endswith(".00") else s


STOP_NEVER_LOOSENS = True                                                     # R-40: a rung switching the trail reference never lowers the stop (advance() only ever raises it; tested)


def advance(trade: dict, ser: Series, ladder: TradeLadder | None = None) -> tuple[dict, list[dict]]:
    """Apply every bar of `ser` dated after trade['last_bar_date'] to the trade, oldest first. Pure: returns (the new trade dict, the events). A closed trade is returned unchanged.
    The causal series is passed whole (indicators need the pre-entry history); only bars after last_bar_date are acted on, so a rerun adds nothing."""
    tr = dict(trade)
    events: list[dict] = []
    if tr["state"] != "ACTIVE":
        return tr, events
    ladder = ladder or TradeLadder(**tr["variant"])
    var = ladder.as_dict()
    entry, R = float(tr["entry_price"]), float(tr["r_unit"])
    last = tr["last_bar_date"]
    for t in range(ser.n):
        day = ser.d[t]
        if day is None or day <= last:
            continue
        o, h, l, c = float(ser.o[t]), float(ser.h[t]), float(ser.l[t]), float(ser.c[t])
        if tr["ref_close"] is None and t >= 1 and ser.d[t - 1] == tr["entry_date"]:     # the entry day's close is the adjustment reference (checked on every later run)
            tr["ref_close"] = float(ser.c[t - 1])
        tr["sessions"] += 1
        stop = float(tr["current_stop"])
        # 1. the stop in force from the previous bars
        if o <= stop or l <= stop:
            px = o if o <= stop else stop
            reason = "stop" if tr["rung"] == 0 else ("breakeven_stop" if tr["trail_ref"] is None else "trail_stop")
            tr.update(state="CLOSED", exit_date=day, exit_price=_tick(px) if px != o else o, exit_reason=reason, last_bar_date=day, last_close=c)
            tr["closed_r"] = round((tr["exit_price"] - entry) / R, 3)
            tr["mae_r"] = round(min(float(tr["mae_r"]) if tr["mae_r"] is not None else 0.0, (l - entry) / R), 3)
            events.append({"date": day, "kind": "stopped", "rung": tr["rung"], "from_stop": stop, "price": tr["exit_price"], "note": f"{reason} at {_fmt(tr['exit_price'])} ({tr['closed_r']:+.2f}R)", "variant": var})
            break
        tr["mfe_r"] = round(max(float(tr["mfe_r"]) if tr["mfe_r"] is not None else -9e9, (h - entry) / R), 3)
        tr["mae_r"] = round(min(float(tr["mae_r"]) if tr["mae_r"] is not None else 9e9, (l - entry) / R), 3)
        # 2. targets are tracked
        if not tr["t1_hit"] and tr["initial_t1"] is not None and h >= float(tr["initial_t1"]):
            tr["t1_hit"] = True
            events.append({"date": day, "kind": "t1_hit", "rung": 0, "price": float(tr["initial_t1"]), "note": f"T1 {_fmt(tr['initial_t1'])} touched", "variant": var})
        if not tr["t2_hit"] and tr["initial_t2"] is not None and h >= float(tr["initial_t2"]):
            tr["t2_hit"] = True
            events.append({"date": day, "kind": "t2_hit", "rung": 0, "price": float(tr["initial_t2"]), "note": f"T2 {_fmt(tr['initial_t2'])} touched", "variant": var})
        # 3. rungs reached on this bar's high arm the stop for the NEXT bar
        floor, rung_note = None, None
        while tr["rung"] < len(RUNGS) and h >= entry + RUNGS[tr["rung"]] * R:
            tr["rung"] += 1
            rn = tr["rung"]
            rr = RUNGS[rn - 1]
            ref = ladder.trail_ref_for(rn)
            if rn == 1:
                floor = max(floor or 0.0, entry + 0.5 * R)
            if rn == 5 and ladder.TRAIL_20R == "lock15_8ema":
                floor = max(floor or 0.0, entry + 15.0 * R)
            if ref is not None:
                tr["trail_ref"] = ref
            rung_note = f"+{rr:g}R hit"
            if rn == 5 and ref == "30wma":
                rung_note += "; trail reference switches 5ema -> 30wma, stop held until the 30wma catches up (never loosens)"
            events.append({"date": day, "kind": "rung_hit", "rung": rn, "price": _tick(entry + rr * R), "note": rung_note + (f"; trailing {ref}" if ref and not (rn == 5 and ref == "30wma") else "") + ("" if ref else "; stop to breakeven + 0.5R"), "variant": var})
        # 4. the stop for the next bar: only ever up
        cand = stop
        if floor is not None:
            cand = max(cand, floor)
        if tr["trail_ref"] is not None:
            rv = ser.ref_value(tr["trail_ref"], t)
            if rv is not None:
                cand = max(cand, rv)
        cand = _tick(cand)
        if cand > stop + 1e-9:
            tr["current_stop"] = cand
            note = rung_note if rung_note else f"{tr['trail_ref']} trail"
            events.append({"date": day, "kind": "stop_trailed", "rung": tr["rung"], "from_stop": stop, "to_stop": cand, "note": note, "variant": var})
        # 5. target extension (off by default): a volume-confirmed touch of +3R / +5R / +8R lifts the working target
        if ladder.TARGET_EXTENSION == "on" and tr["ext_level"] < len(EXT_STEPS):
            thr, nxt = EXT_STEPS[tr["ext_level"]]
            vr = ser.vol_ratio(t)
            if h >= entry + thr * R and vr is not None and vr >= EXT_VOLUME_RATIO:
                old = tr["current_t2"]
                tr["ext_level"] += 1
                tr["current_t2"] = _tick(entry + nxt * R)
                events.append({"date": day, "kind": "target_extended", "rung": tr["ext_level"], "from_target": old, "to_target": tr["current_t2"], "price": _tick(entry + thr * R),
                               "note": f"+{thr:g}R on {vr:.1f}x volume: target to +{nxt:g}R", "variant": var})
        tr["last_bar_date"], tr["last_close"] = day, c
        tr["r_now"] = round((c - entry) / R, 2)
        # 6. the time stop: not yet at +2R and closing below +1R at the horizon's session count
        if tr["sessions"] == int(tr["time_stop_sessions"]) and tr["rung"] == 0 and c < entry + TIME_STOP_R * R:
            tr.update(state="CLOSED", exit_date=day, exit_price=c, exit_reason="time_stop")
            tr["closed_r"] = round((c - entry) / R, 3)
            events.append({"date": day, "kind": "time_stop", "rung": 0, "price": c, "note": f"time stop after {tr['sessions']} sessions at {_fmt(c)} ({tr['closed_r']:+.2f}R)", "variant": var})
            break
    return tr, events


def trail_history_line(events: list[dict], max_items: int = 1) -> str | None:
    """The card's trail-history line from the event log, e.g. 'SL trailed 2,891 -> 2,948 on 12 Dec (+2R hit)'. The latest `max_items` stop moves, newest last."""
    moves = [e for e in events if e.get("kind") == "stop_trailed"]
    if not moves:
        return None
    parts = []
    for e in moves[-max_items:]:
        d = _day(e["event_date"] if "event_date" in e else e["date"])
        parts.append(f"SL trailed {_fmt(e['from_stop'])} -> {_fmt(e['to_stop'])} on {d.day} {d:%b} ({e.get('note') or 'trail'})")
    return "; ".join(parts)


# ------------------------------------------------------------------------------------------------ storage
_COLS = ("origin", "symbol", "horizon", "signal_key", "state", "entry_date", "entry_price", "fill_given", "initial_stop", "initial_t1", "initial_t2", "r_unit", "current_stop", "current_t1", "current_t2",
         "rung", "trail_ref", "ext_level", "t1_hit", "t2_hit", "sessions", "time_stop_sessions", "last_bar_date", "ref_close", "last_close", "r_now", "mfe_r", "mae_r", "variant",
         "exit_date", "exit_price", "exit_reason", "closed_r", "flagged")


def _insert_trade(conn, tr: dict) -> int | None:
    vals = [json.dumps(tr[c]) if c == "variant" else tr[c] for c in _COLS]
    ph = ", ".join("%s::jsonb" if c == "variant" else "%s" for c in _COLS)
    with conn.cursor() as cur:
        cur.execute(f"insert into {T} ({', '.join(_COLS)}) values ({ph}) on conflict (signal_key, origin) do nothing returning id", vals)
        r = cur.fetchone()
    conn.commit()
    return r[0] if r else None


def _save_events(cur, trade_id: int, events: list[dict]) -> None:
    for e in events:
        cur.execute(f"insert into {TE} (trade_id, event_date, kind, rung, from_stop, to_stop, from_target, to_target, price, note, variant) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) "
                    f"on conflict (trade_id, event_date, kind, rung) do nothing",
                    (trade_id, e["date"], e["kind"], e.get("rung", 0), e.get("from_stop"), e.get("to_stop"), e.get("from_target"), e.get("to_target"), e.get("price"), e.get("note"), json.dumps(e.get("variant"))))


def _row_to_trade(names, row) -> dict:
    d = dict(zip(names, row))
    for k, v in list(d.items()):
        if hasattr(v, "as_tuple"):                                       # Decimal
            d[k] = float(v)
    if isinstance(d.get("variant"), str):
        d["variant"] = json.loads(d["variant"])
    return d


def effective_size(conn, symbol: str, horizon: str) -> float | None:
    """The size the card carries for this row now (the natural size once past the trigger), or None when the report has no such row (unknown is never treated as zero)."""
    row, as_of = report_row(conn, symbol, horizon)
    snap = snapshot_of(row, as_of)
    return _f(snap.get("size_multiple")) if snap else None


def _already_registered(conn, signal_key: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(f"select 1 from {T} where signal_key = %s and origin = 'auto'", (signal_key,))
        return cur.fetchone() is not None


def _open_auto_trade(conn, symbol: str, horizon: str) -> int | None:
    """The earliest open algorithmic trade on this symbol and horizon (a "your trade" row is the user's own and does not count)."""
    with conn.cursor() as cur:
        cur.execute(f"select id from {T} where origin = 'auto' and symbol = %s and horizon = %s and state = 'ACTIVE' order by entry_date, id limit 1", (symbol, horizon))
        r = cur.fetchone()
    return r[0] if r else None


def _log_activity(conn, day, symbol: str, horizon: str, kind: str, signal_key: str, price, trade_id, note: str) -> None:
    """The activity feed's own rows (events that have no trade row to hang on). Best effort, never raises."""
    try:
        with conn.cursor() as cur:
            cur.execute(f"insert into {ACT} (event_date, symbol, horizon, kind, signal_key, price, trade_id, note) values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (signal_key, kind) do nothing",
                        (day, symbol, horizon, kind, signal_key, price, trade_id, note))
        conn.commit()
    except Exception:                                                              # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        log.exception("SURGE|TRADES|ACTIVITY could not log %s for %s/%s", kind, symbol, horizon)


def register_fire(conn, rec: dict) -> int | None:
    """Called by the trigger monitor after a fire is stored (and promoted): open the AUTO (algorithmic) shadow trade. Add-only; never raises; a no-op with the switch off."""
    if mode() == "off" or rec.get("stop_price") is None or rec.get("entry_price") is None:
        return None
    try:
        ladder = TradeLadder.from_env()
        ensure_schema(conn)
        at = rec["trigger_fired_at"]
        day = at.astimezone(IST).date() if isinstance(at, datetime) else date.today()
        lv = (rec.get("levels") or {}).get("lv") or {}
        tr = new_trade(rec["symbol"], rec["horizon"], "auto", day, rec["entry_price"], rec["stop_price"], rec.get("t1_price"), rec.get("t2_price"), ladder,
                       time_stop_sessions=lv.get("time_stop_sessions"), signal_key=f"{rec['symbol']}|{rec['horizon']}|{rec['report_date']}")
        if not tr:
            log.error("SURGE|TRADES|ERROR %s/%s fire has no valid long levels (entry %s stop %s): no trade opened", rec["symbol"], rec["horizon"], rec.get("entry_price"), rec.get("stop_price"))
            return None
        if _already_registered(conn, tr["signal_key"]):                      # the same fire twice: the unique key below makes it a no-op, no second log line
            return None
        if skip_zero_size():                                                  # owner ruling 1 (19 Dec): size 0 is watch-only, it never opens a tracking trade
            size = effective_size(conn, tr["symbol"], tr["horizon"])
            if size is not None and size <= 0:
                _log_activity(conn, day, tr["symbol"], tr["horizon"], "zero_size_fire_not_traded", tr["signal_key"], tr["entry_price"], None,
                              f"fire at {_fmt(tr['entry_price'])} on a size-0 row (weak conviction, D1 split or invalidated): watch-only, no trade opened")
                log.info("SURGE|TRADES|SIZE_ZERO_SKIPPED %s", json.dumps({"symbol": tr["symbol"], "horizon": tr["horizon"], "entry": tr["entry_price"], "signal_key": tr["signal_key"]}, sort_keys=True, default=str))
                return None
        if one_open_per_horizon():                                            # owner ruling 2: one open trade per symbol and horizon; a fresh trigger is logged, not opened
            open_id = _open_auto_trade(conn, tr["symbol"], tr["horizon"])
            if open_id is not None:
                note = f"Fresh trigger {_fmt(tr['entry_price'])} on {day}: ignored, a trade is already open on this horizon (re-entry / add-on candidate)"
                with conn.cursor() as cur:
                    _save_events(cur, open_id, [{"date": day, "kind": "trigger_ignored_already_active", "rung": 0, "price": tr["entry_price"], "note": note}])
                conn.commit()
                _log_activity(conn, day, tr["symbol"], tr["horizon"], "trigger_ignored_already_active", tr["signal_key"], tr["entry_price"], open_id, note)
                log.info("SURGE|TRADES|TRIGGER_IGNORED_ALREADY_ACTIVE %s", json.dumps({"symbol": tr["symbol"], "horizon": tr["horizon"], "open_trade": open_id, "fresh_entry": tr["entry_price"], "signal_key": tr["signal_key"]}, sort_keys=True, default=str))
                return None
        tid = _insert_trade(conn, tr)
        if tid is not None:
            store_snapshot(conn, tid, tr["symbol"], tr["horizon"])
            with conn.cursor() as cur:
                _save_events(cur, tid, [{"date": day, "kind": "opened", "rung": 0, "price": tr["entry_price"], "note": f"algorithmic trade opened at {_fmt(tr['entry_price'])}, stop {_fmt(tr['initial_stop'])}", "variant": tr["variant"]}])
            conn.commit()
            log.info("SURGE|TRADES|OPENED %s", json.dumps({"id": tid, "origin": "auto", "symbol": tr["symbol"], "horizon": tr["horizon"], "entry": tr["entry_price"], "stop": tr["initial_stop"], "variant": tr["variant"]}, default=str, sort_keys=True))
        return tid
    except Exception:                                                              # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        log.exception("SURGE|TRADES|ERROR could not open the algorithmic trade for %s/%s", rec.get("symbol"), rec.get("horizon"))
        return None


class MarkError(Exception):
    """A user action refused: .code is a short machine reason, .args[0] a sentence for the trader."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _card_levels(conn, symbol: str, horizon: str, today: date):
    """The original levels of the card the trader is looking at: the latest intraday fire lock within 15 days, else the latest stored report's READY row with original_* fields.
    Returns (entry, stop, t1, t2, time_stop_sessions, signal_key, source)."""
    with conn.cursor() as cur:
        cur.execute("select report_date, entry_price, stop_price, t1_price, t2_price, levels from surge_state where symbol = %s and horizon = %s and trigger_fired_at is not null and stop_price is not null "
                    "and not coalesce(risk_cap_violated, false) and (trigger_fired_at at time zone 'Asia/Kolkata')::date >= %s order by trigger_fired_at desc limit 1", (symbol, horizon, today - timedelta(days=15)))
        r = cur.fetchone()
    if r:
        lv = r[5] if not isinstance(r[5], str) else json.loads(r[5])
        return _f(r[1]), _f(r[2]), _f(r[3]), _f(r[4]), ((lv or {}).get("lv") or {}).get("time_stop_sessions"), f"{symbol}|{horizon}|{r[0]}", "intraday_fire"
    import surge_report as R
    rep = R.read_latest(conn) or {}
    for row in ((rep.get("horizons") or {}).get(horizon) or {}).get("ready") or []:
        if row.get("symbol") == symbol and row.get("original_stop") is not None:
            return (_f(row.get("original_entry")), _f(row.get("original_stop")), _f(row.get("original_t1")), _f(row.get("original_t2")), row.get("time_stop_sessions"),
                    f"{symbol}|{horizon}|{rep.get('as_of')}", row.get("original_source") or "late_original")
    return None


def mark(conn, symbol: str, horizon: str, fill_price=None, now: datetime | None = None, quantity=None) -> dict:
    """"I took this": open the USER trade. `quantity` (optional, shares) is what makes the rupee P&L of a "your trade" row (owner, 12 Dec 19:40 IST: rupees only on your-trade rows). Raises MarkError (refused: switch not on, no levels, bad fill, already marked). Returns the trade summary."""
    if mode() != "on":
        raise MarkError("trades_not_on", "Marking a trade is not switched on.")
    now = (now or datetime.now(IST)).astimezone(IST)
    ensure_schema(conn)
    found = _card_levels(conn, symbol, horizon, now.date())
    if not found or found[1] is None or found[0] is None:
        raise MarkError("no_levels", f"{symbol} ({horizon}) has no fired or original levels to track.")
    entry0, stop, t1, t2, ts, key, source = found
    fill = _f(fill_price)
    if fill_price is not None and (fill is None or fill <= 0):
        raise MarkError("bad_fill", "The fill price is not a positive number.")
    qty = _f(quantity)
    if quantity is not None and (qty is None or qty <= 0):
        raise MarkError("bad_quantity", "The quantity is not a positive number.")
    entry = fill if fill is not None else entry0
    if entry <= stop:
        raise MarkError("fill_at_or_below_stop", f"A fill of {_fmt(entry)} is at or below the stop {_fmt(stop)}: there is no long trade to track.")
    tr = new_trade(symbol, horizon, "user", now.date(), entry, stop, t1, t2, TradeLadder.from_env(), time_stop_sessions=ts, signal_key=key, fill_given=fill is not None)
    tid = _insert_trade(conn, tr)
    if tid is None:
        raise MarkError("already_marked", f"{symbol} ({horizon}) is already marked as your trade.")
    if qty is not None:
        with conn.cursor() as cur:
            cur.execute(f"update {T} set quantity = %s where id = %s", (qty, tid))
    store_snapshot(conn, tid, symbol, horizon)
    with conn.cursor() as cur:
        _save_events(cur, tid, [{"date": now.date(), "kind": "opened", "rung": 0, "price": entry, "variant": tr["variant"],
                                 "note": f"your trade opened at {_fmt(entry)}{' (your fill)' if fill is not None else ' (the card entry)'}, stop {_fmt(stop)}, levels from the {source.replace('_', ' ')}"}])
    conn.commit()
    log.info("SURGE|TRADES|OPENED %s", json.dumps({"id": tid, "origin": "user", "symbol": symbol, "horizon": horizon, "entry": entry, "stop": stop, "fill_given": fill is not None, "quantity": qty, "variant": tr["variant"]}, default=str, sort_keys=True))
    return {"id": tid, "origin": "user", "symbol": symbol, "horizon": horizon, "entry_price": entry, "initial_stop": stop, "r_unit": round(entry - stop, 4), "levels_source": source}


def user_close(conn, trade_id: int, exit_price=None, now: datetime | None = None) -> dict:
    """The trader's own exit of a USER trade (an addition to the order: without it a marked trade would trail forever). Auto trades cannot be closed by hand."""
    if mode() != "on":
        raise MarkError("trades_not_on", "Closing a trade is not switched on.")
    now = (now or datetime.now(IST)).astimezone(IST)
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute(f"select origin, state, entry_price, r_unit, last_close from {T} where id = %s", (trade_id,))
        r = cur.fetchone()
    if not r:
        raise MarkError("not_found", "No such trade.")
    if r[0] != "user":
        raise MarkError("not_your_trade", "Only your own trades can be closed by hand.")
    if r[1] != "ACTIVE":
        raise MarkError("already_closed", "That trade is already closed.")
    px = _f(exit_price) if exit_price is not None else _f(r[4])
    if px is None or px <= 0:
        raise MarkError("no_exit_price", "Give the exit price (no close is stored for this trade yet).")
    cr = round((px - float(r[2])) / float(r[3]), 3)
    with conn.cursor() as cur:
        cur.execute(f"update {T} set state = 'CLOSED', exit_date = %s, exit_price = %s, exit_reason = 'manual', closed_r = %s, updated_at = now() where id = %s", (now.date(), px, cr, trade_id))
        _save_events(cur, trade_id, [{"date": now.date(), "kind": "manual_close", "rung": 0, "price": px, "note": f"you closed at {_fmt(px)} ({cr:+.2f}R)"}])
    conn.commit()
    log.info("SURGE|TRADES|CLOSED %s", json.dumps({"id": trade_id, "origin": "user", "exit": px, "r": cr}))
    return {"id": trade_id, "exit_price": px, "closed_r": cr}


# ------------------------------------------------------------------------------------------------ the trade card (owner's order 15 Dec 02:44 IST: parity with the signal cards)
# The setup context (tier, score, coverage, range band, size, trigger, thesis, layers) is what the signal card showed when the trade opened. It is stored once, at open, as `signal_snapshot`
# (additive column). A trade opened before the column existed, or whose card is gone, is filled from the latest stored report row of the same symbol and horizon and says so
# (`setup_source`); when neither exists `setup` is null and the card says the context was not stored. Nothing here changes a level, a trail or an exit.
SNAPSHOT_KEYS = ("tier", "score", "coverage_pct", "range_band", "range_label", "range_size_multiplier", "size_multiple", "size_note", "regime_size_mult", "breakout_date", "breakout_pivot",
                 "sessions_since_breakout", "trigger_type", "trigger_label", "trigger_condition", "trigger_price", "setup_archetype", "setup_state", "stage", "key_thesis", "layer_breakdown",
                 "sector_name", "sector_rank", "risk_pct", "rr_to_t1", "rr_to_t2", "trail_plan_text", "trail_plan", "atr14", "rsi_14", "missing_layers", "v3_taxonomy", "v3_confluence",
                 "v3_coiling", "v3_coil_score", "v3_coil_total", "v3_coil_criteria", "d1_converted", "tier_label", "arming_criteria_met", "arming_criteria_total", "distance_to_pivot_pct",
                 "original_entry", "original_stop", "original_t1", "original_t2", "late_plan")
RUNG_LABELS = {1: "+2R: stop to breakeven + 0.5R", 2: "+3R: trail the swing low or the 20 EMA", 3: "+5R: trail the 10 EMA", 4: "+10R: trail the 5 or 8 EMA", 5: "+20R: trail the 30-week average"}


def report_row(conn, symbol: str, horizon: str, rep: dict | None = None):
    """The latest stored report row for (symbol, horizon) and the report's as_of, or (None, None). Ready and watchlist first, then any other list that carries the symbol.
    `rep` is the stored report when the caller already holds it (read_trades reads it once for all rows)."""
    try:
        if rep is None:
            import surge_report as R
            rep = R.read_latest(conn) or {}
        h = (rep.get("horizons") or {}).get(horizon) or {}
        for status in ("ready", "watchlist"):
            for row in h.get(status) or []:
                if row.get("symbol") == symbol:
                    return row, rep.get("as_of")
        for status, rows in h.items():
            if isinstance(rows, list) and status not in ("ready", "watchlist"):
                for row in rows:
                    if isinstance(row, dict) and row.get("symbol") == symbol and ("layer_breakdown" in row or "tier" in row):
                        return row, rep.get("as_of")
    except Exception:                                                              # noqa: BLE001
        log.exception("SURGE|TRADES|SNAPSHOT lookup failed for %s/%s", symbol, horizon)
    return None, None


def snapshot_of(row: dict | None, as_of=None) -> dict | None:
    if not row:
        return None
    snap = {k: row[k] for k in SNAPSHOT_KEYS if k in row}
    if row.get("size_state") == "pre_trigger_cap" and row.get("on_trigger_size") is not None:   # R-71: a trade is past its trigger, so the card shows the natural size, not the pre-trigger cap
        snap["size_multiple"] = row["on_trigger_size"]
        snap["size_note"] = f"Natural size {row['on_trigger_size']:g}R (the report row said {row.get('size_multiple'):g}R while it was a pre-trigger WATCHLIST row)"
        snap.pop("tier_label", None)
    snap["report_as_of"] = as_of
    snap["report_status"] = row.get("status")
    return snap


def store_snapshot(conn, trade_id: int, symbol: str, horizon: str) -> bool:
    """Best effort, never raises: write the card's context onto the trade row at open."""
    try:
        row, as_of = report_row(conn, symbol, horizon)
        snap = snapshot_of(row, as_of)
        if not snap:
            return False
        with conn.cursor() as cur:
            cur.execute(f"update {T} set signal_snapshot = %s::jsonb where id = %s", (json.dumps(snap, default=str), trade_id))
        conn.commit()
        return True
    except Exception:                                                              # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        log.exception("SURGE|TRADES|SNAPSHOT could not store the setup context for trade %s", trade_id)
        return False


def card_fields(tr: dict, events: list[dict], now: datetime | None = None) -> dict:
    """The additive card fields of one trade row (pure). Every existing key is left alone; these are new keys only."""
    now = (now or datetime.now(IST)).astimezone(IST)
    entry, r = float(tr["entry_price"]), float(tr["r_unit"])
    rung = int(tr.get("rung") or 0)
    moves = [{"date": str(e.get("event_date")), "from_stop": e.get("from_stop"), "to_stop": e.get("to_stop"), "note": e.get("note"), "rung": e.get("rung")} for e in events if e.get("kind") == "stop_trailed"]
    trailed = float(tr["current_stop"]) > float(tr["initial_stop"]) + 1e-9
    nxt = RUNGS[rung] if rung < len(RUNGS) else None
    sessions, limit = int(tr.get("sessions") or 0), int(tr.get("time_stop_sessions") or 0)
    above_2r = rung >= 1
    last = tr.get("last_bar_date")
    last_d = _day(last)
    closed = tr.get("state") == "CLOSED"
    out = {
        "original_entry": entry, "original_stop": tr["initial_stop"], "original_t1": tr.get("initial_t1"), "original_t2": tr.get("initial_t2"),
        "stop_trail_history": moves,
        "stop_source": "initial stop, not trailed" if not trailed else (f"{tr['trail_ref']} trail" if tr.get("trail_ref") else f"+{RUNGS[max(rung, 1) - 1]:g}R rung (breakeven + 0.5R)"),
        "stop_note": "initial, not trailed" if not trailed else f"trailed from {_fmt(tr['initial_stop'])}",
        "trail_rung": rung, "trail_rung_label": RUNG_LABELS.get(rung) if rung else "no rung yet",
        "trail_rungs": [{"rung": k + 1, "r": x, "price": _tick(entry + x * r), "hit": rung > k, "label": RUNG_LABELS[k + 1]} for k, x in enumerate(RUNGS)],
        "next_trail_threshold": nxt, "next_trail_price": _tick(entry + nxt * r) if nxt is not None else None,
        "next_trail_label": RUNG_LABELS.get(rung + 1) if nxt is not None else "all rungs reached",
        "time_stop": {"sessions": sessions, "limit": limit, "remaining": max(limit - sessions, 0), "rule_met_to_stay": above_2r,
                      "text": (f"{sessions}/{limit} sessions. Out at session {limit} if the trade has not reached +2R and closes below +1R; it stays once +2R has been reached." if not closed else f"closed after {sessions} sessions")},
        "max_r": tr.get("mfe_r"), "max_adverse_r": tr.get("mae_r"), "mfe": tr.get("mfe_r"), "mae": tr.get("mae_r"),
        "risk_pct": round(100.0 * r / entry, 2) if entry else None,
        "rr_to_t1": round((float(tr["initial_t1"]) - entry) / r, 2) if tr.get("initial_t1") is not None else None,
        "rr_to_t2": round((float(tr["initial_t2"]) - entry) / r, 2) if tr.get("initial_t2") is not None else None,
        "target_status": {"t1_hit": bool(tr.get("t1_hit")), "t2_hit": bool(tr.get("t2_hit")), "extended": int(tr.get("ext_level") or 0) > 0,
                          "text": ("T2 touched" if tr.get("t2_hit") else "T1 touched" if tr.get("t1_hit") else "no target touched yet") + ("; target extended" if int(tr.get("ext_level") or 0) else "")
                                  + ". No partial exit is recorded: the engine tracks the whole position and trails it."},
        "close_reason": tr.get("exit_reason") if closed else None,
        "close_text": {"stop": "stopped out at the initial stop", "breakeven_stop": "stopped at breakeven plus", "trail_stop": "stopped out by the trailing stop", "time_stop": "time stop",
                       "manual": "closed by you"}.get(tr.get("exit_reason")) if closed else None,
        "as_of": last_d.isoformat() if last_d else None,
        "stale_sessions": None,
        "first_session_pending": bool(tr.get("last_close") is None and not closed),
        "r_now_note": "first full session pending" if (tr.get("last_close") is None and not closed) else None,
        "market_open": bool(now.weekday() < 5 and 9 * 60 + 15 <= now.hour * 60 + now.minute <= 15 * 60 + 30),
        "alerts": {"stop_near": None, "t1_hit": bool(tr.get("t1_hit"))},
    }
    lc, cs = tr.get("last_close"), float(tr["current_stop"])
    if lc is not None and not closed and lc > 0:
        gap = round(100.0 * (float(lc) - cs) / float(lc), 2)
        out["distance_to_stop_pct"] = gap
        out["alerts"]["stop_near"] = bool(gap <= 2.0)
    if last_d is not None:
        out["stale_sessions"] = max(0, sum(1 for k in range(1, (now.date() - last_d).days + 1) if (last_d + timedelta(days=k)).weekday() < 5))
    return out


# ------------------------------------------------------------------------------------------------ the daily job
def _bars(conn, symbol: str, upto: date) -> Series | None:
    with conn.cursor() as cur:
        cur.execute("select trade_date, adj_open, adj_high, adj_low, adj_close, volume from ohlcv_daily where symbol = %s and trade_date <= %s order by trade_date desc limit %s", (symbol, upto, BARS_LOOKBACK))
        rows = cur.fetchall()[::-1]
    if not rows:
        return None
    return Series([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows], [r[4] for r in rows], [r[5] for r in rows])


def update_all(conn, today: date | None = None) -> dict:
    """The daily ladder, run after the 19:30 report: every ACTIVE trade is advanced over the new daily bars and its events are stored. Never raises; per-trade failures are logged at ERROR
    and counted. An adjusted-price change of the reference close (a split or bonus after the entry) or a quarantine window over the new bars FREEZES the trade (flagged) instead of guessing."""
    m = mode()
    if m == "off":
        return {"mode": "off"}
    summ = {"mode": m, "active": 0, "moved": 0, "closed": 0, "stop_trailed": 0, "rungs": 0, "flagged": 0, "no_new_bar": 0, "errors": 0}
    today = today or datetime.now(IST).date()
    try:
        ensure_schema(conn)
        try:
            cleanup(conn, today)                                                   # the invariant (no size-0 and no second open trade) is also enforced every day
        except Exception:                                                          # noqa: BLE001
            conn.rollback()
            log.exception("SURGE|TRADES|ERROR the cleanup failed")
        import data_integrity as DI
        flags = DI.load_flags(conn)
        with conn.cursor() as cur:
            cur.execute(f"select id, {', '.join(_COLS)} from {T} where state = 'ACTIVE' and flagged is null order by id")
            names = [d[0] for d in cur.description]
            rows = [_row_to_trade(names, r) for r in cur.fetchall()]
        summ["active"] = len(rows)
        for tr in rows:
            tid = tr.pop("id")
            try:
                ser = _bars(conn, tr["symbol"], today)
                if ser is None:
                    summ["no_new_bar"] += 1
                    continue
                new_days = [d for d in ser.d if d is not None and d > tr["last_bar_date"]]
                if not new_days:
                    summ["no_new_bar"] += 1
                    continue
                reason = None
                if tr["ref_close"] is not None:                                   # the reference close of the entry day must still read the same in the adjusted history
                    ref_now = next((float(ser.c[i]) for i, d in enumerate(ser.d) if d == tr["entry_date"]), None)
                    if ref_now is not None and abs(ref_now / float(tr["ref_close"]) - 1.0) > 0.002:
                        reason = f"adjusted prices changed since entry (reference close {tr['ref_close']} now {ref_now:.2f}): a split, bonus or restatement"
                lo, hi = new_days[0], new_days[-1]
                if reason is None and any(a <= hi and b >= lo for a, b, _ in flags.quarantine.get(tr["symbol"], ())):
                    reason = "a data-quality quarantine window covers the new bars"
                if reason:
                    with conn.cursor() as cur:
                        cur.execute(f"update {T} set flagged = %s, updated_at = now() where id = %s", (reason, tid))
                        _save_events(cur, tid, [{"date": hi, "kind": "data_flag", "rung": 0, "note": reason}])
                    conn.commit()
                    summ["flagged"] += 1
                    log.error("SURGE|TRADES|DATA_FLAG %s %s trade %s frozen: %s", tr["symbol"], tr["origin"], tid, reason)
                    continue
                before_stop = tr["current_stop"]
                new, events = advance(tr, ser)
                with conn.cursor() as cur:
                    sets = [c for c in _COLS if c not in ("origin", "symbol", "horizon", "signal_key", "entry_date", "entry_price", "fill_given", "initial_stop", "initial_t1", "initial_t2", "r_unit", "variant")]
                    cur.execute(f"update {T} set {', '.join(c + ' = %s' for c in sets)}, updated_at = now() where id = %s", [new[c] for c in sets] + [tid])
                    _save_events(cur, tid, events)
                conn.commit()
                summ["moved"] += 1
                summ["closed"] += new["state"] == "CLOSED"
                summ["stop_trailed"] += sum(1 for e in events if e["kind"] == "stop_trailed")
                summ["rungs"] += sum(1 for e in events if e["kind"] == "rung_hit")
                for e in events:
                    if e["kind"] in ("rung_hit", "stop_trailed", "stopped", "time_stop", "target_extended"):
                        log.info("SURGE|TRADES|EVENT %s", json.dumps({"id": tid, "origin": tr["origin"], "symbol": tr["symbol"], "date": str(e["date"]), "kind": e["kind"], "rung": e.get("rung"), "from_stop": e.get("from_stop"),
                                                                    "to_stop": e.get("to_stop"), "price": e.get("price"), "note": e.get("note"), "variant": e.get("variant")}, default=str, sort_keys=True))
            except Exception as exc:                                              # noqa: BLE001
                conn.rollback()
                summ["errors"] += 1
                log.error("SURGE|TRADES|ERROR %s %s trade %s: %s: %s", tr.get("symbol"), tr.get("origin"), tid, type(exc).__name__, str(exc)[:200])
    except Exception as exc:                                                      # noqa: BLE001
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        summ["errors"] += 1
        summ["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        log.error("SURGE|TRADES|ERROR the daily update failed: %s", summ["error"])
    log.info("SURGE|TRADES|SUMMARY %s", json.dumps(summ, sort_keys=True, separators=(",", ":")))
    return summ


def cleanup(conn, today: date | None = None, dry_run: bool = False) -> dict:
    """Owner ruling 3 (19 Dec), idempotent: (a) every open ALGORITHMIC trade whose snapshot size is 0 is closed `size_zero_not_tradeable`; (b) of several open algorithmic trades on one symbol and
    horizon the earliest (entry date, then id) stays and the others are closed `duplicate_superseded`. Closed rows keep their history and events; closed_r and exit_price stay NULL (they were never
    a sized trade, so they are not an outcome). A "your trade" row is never touched. Returns the counts and the list before and after."""
    summ = {"mode": mode(), "dry_run": dry_run, "before": {}, "after": {}, "closed": []}
    if summ["mode"] == "off":
        return summ
    today = today or datetime.now(IST).date()
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute(f"select id, symbol, horizon, entry_date, (signal_snapshot->>'size_multiple')::numeric as size, flagged from {T} where origin = 'auto' and state = 'ACTIVE' order by symbol, horizon, entry_date, id")
        rows = cur.fetchall()
    zero = [r for r in rows if r[4] is not None and float(r[4]) <= 0]
    zero_ids = {r[0] for r in zero}
    kept: dict = {}
    dup = []
    for r in rows:
        if r[0] in zero_ids:
            continue
        key = (r[1], r[2])
        if key in kept:
            dup.append((r, kept[key]))
        else:
            kept[key] = r[0]
    summ["before"] = {"open_auto": len(rows), "size_zero": len(zero), "duplicates": len(dup), "symbol_horizons_with_duplicates": len({(r[1], r[2]) for r, _ in dup})}
    for r in zero:
        summ["closed"].append({"id": r[0], "symbol": r[1], "horizon": r[2], "entry_date": str(r[3]), "reason": "size_zero_not_tradeable"})
    for r, keep in dup:
        summ["closed"].append({"id": r[0], "symbol": r[1], "horizon": r[2], "entry_date": str(r[3]), "reason": "duplicate_superseded", "kept_trade": keep})
    if not dry_run:
        for c in summ["closed"]:
            note = ("size 0 (weak conviction): never a sized trade, closed as not tradeable; history kept" if c["reason"] == "size_zero_not_tradeable"
                    else f"a second open trade on this horizon: superseded by the earlier trade {c['kept_trade']}; history kept")
            with conn.cursor() as cur:
                cur.execute(f"update {T} set state = 'CLOSED', exit_date = %s, exit_reason = %s, exit_price = null, closed_r = null, updated_at = now() where id = %s and state = 'ACTIVE'", (today, c["reason"], c["id"]))
                _save_events(cur, c["id"], [{"date": today, "kind": "cleanup_closed", "rung": 0, "note": note}])
            conn.commit()
    after_open = len(rows) - (0 if dry_run else len(summ["closed"]))
    summ["after"] = {"open_auto": after_open, "size_zero": 0 if not dry_run else len(zero), "duplicates": 0 if not dry_run else len(dup)}
    if summ["closed"]:
        log.info("SURGE|TRADES|CLEANUP %s", json.dumps(summ, sort_keys=True, default=str))
    return summ


# ------------------------------------------------------------------------------------------------ the read side (the trades route)
def open_symbols(conn) -> list[str]:
    """Distinct symbols of ACTIVE trades, for the live-quote route (an open trade is priced whether or not today's report lists it). [] when the switch is off or on any error: never raises."""
    if mode() == "off":
        return []
    try:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute(f"select distinct symbol from {T} where state = 'ACTIVE' order by symbol")
            return [r[0] for r in cur.fetchall()]
    except Exception:                                                              # noqa: BLE001
        log.exception("open trade symbols unavailable")
        try:
            conn.rollback()
        except Exception:                                                          # noqa: BLE001
            pass
        return []


def read_trades(conn, now: datetime | None = None) -> dict:
    """Active trades plus those closed in the last 30 days, each with its events and the trail-history line. Two kinds side by side: `origin` auto ("algorithmic") and user ("your trade")."""
    m = mode()
    if m == "off":
        return {"mode": "off", "trades": []}
    now = (now or datetime.now(IST)).astimezone(IST)
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute(f"select id, quantity, signal_snapshot, {', '.join(_COLS)} from {T} where state = 'ACTIVE' or exit_date >= %s order by (state = 'ACTIVE') desc, symbol, origin", (now.date() - timedelta(days=RECENT_CLOSED_DAYS),))
        names = [d[0] for d in cur.description]
        rows = [_row_to_trade(names, r) for r in cur.fetchall()]
        ids = [r["id"] for r in rows]
        ev: dict = {}
        if ids:
            cur.execute(f"select trade_id, event_date, kind, rung, from_stop, to_stop, from_target, to_target, price, note from {TE} where trade_id = any(%s) order by event_date, id", (ids,))
            for tid, d, k, rg, fs, ts_, ft, tt, px, note in cur.fetchall():
                ev.setdefault(tid, []).append({"event_date": str(d), "kind": k, "rung": rg, "from_stop": _f(fs), "to_stop": _f(ts_), "from_target": _f(ft), "to_target": _f(tt), "price": _f(px), "note": note})
    out = []
    rep_cache: dict = {}
    for r in rows:
        events = ev.get(r["id"], [])
        r["badge"] = "algorithmic" if r["origin"] == "auto" else "your trade"
        q = r.pop("quantity", None)
        if r["origin"] == "user" and q:                                  # rupees ONLY on a "your trade" row: the engine does not know an algorithmic trade's quantity
            px = r["exit_price"] if r["state"] == "CLOSED" else r.get("last_close")
            r["quantity"] = q
            r["risk_rupees"] = round(q * float(r["r_unit"]), 2)
            r["pnl_rupees"] = round(q * (float(px) - float(r["entry_price"])), 2) if px is not None else None
        r["events"] = events
        r["trail_history"] = trail_history_line(events)
        snap = r.pop("signal_snapshot", None)
        if isinstance(snap, str):
            snap = json.loads(snap)
        src = "snapshot at open" if snap else None
        if not snap:
            if "rep" not in rep_cache:
                try:
                    import surge_report as _R
                    rep_cache["rep"] = _R.read_latest(conn) or {}
                except Exception:                                                  # noqa: BLE001
                    log.exception("SURGE|TRADES|SNAPSHOT could not read the stored report")
                    rep_cache["rep"] = {}
            rep_cache["rep"] = rep_cache.get("rep", {})
            row, as_of = report_row(conn, r["symbol"], r["horizon"], rep_cache["rep"])
            snap, src = snapshot_of(row, as_of), ("latest report (no snapshot was stored at open)" if row else None)
        r["setup"], r["setup_source"] = snap, src
        r.update(card_fields(r, events, now))
        for k in ("entry_date", "last_bar_date", "exit_date"):
            r[k] = str(r[k]) if r.get(k) is not None else None
        out.append(r)
    activity = []
    try:
        with conn.cursor() as cur:
            cur.execute(f"select event_at, event_date, symbol, horizon, kind, price, trade_id, note from {ACT} where event_date >= %s order by event_at desc, id desc limit 500", (now.date() - timedelta(days=14),))
            for at, d, sym, hz, k, px, tid, note in cur.fetchall():
                activity.append({"at": at.astimezone(IST).isoformat(), "date": str(d), "symbol": sym, "horizon": hz, "kind": k, "price": _f(px), "trade_id": tid, "note": note})
    except Exception:                                                              # noqa: BLE001
        conn.rollback()
        log.exception("SURGE|TRADES|ACTIVITY could not be read")
    return {"mode": m, "as_of": now.isoformat(), "trades": out, "activity": activity}

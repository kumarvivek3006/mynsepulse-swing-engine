"""Light views of the stored surge report (owner order of 18 Dec 2026 17:25 IST: safe performance fixes).

`GET /jobs/surge-report` served the whole stored report (about 6.95 MB; `excluded` and `skipped_exhausted` are identical lists, and the Background pool is a
third of the bytes). `?view=` serves a slice of the SAME report, so the UI fetches only what a page shows:

  (no view)   the whole report, byte-identical to before (rollback, older clients)
  core        everything except `background`, `excluded`, `skipped_exhausted` (READY, WATCHLIST, counts, triage events)
  skipped     `excluded` only (the duplicate `skipped_exhausted` is dropped when `excluded` has rows) + `data_flags`
  background  `background` only
  badges      counts, READY rows, ARMED rows, one-line stubs for excluded and weak-conviction rows, a `data_flags` summary: what the sidebar dots need

Nothing here changes a row, a level, a size or a switch: it is shaping of the served JSON, never raises, and an unknown view serves the whole report.
"""
from __future__ import annotations

import logging
import time
from datetime import date

log = logging.getLogger("surge.view")

VIEWS = ("core", "skipped", "background", "badges")
STUB_KEYS = ("symbol", "tier", "score", "status", "setup_state", "exclusion_kind", "exhaustion_excluded_reason", "range_label")
FLAG_ITEMS_MAX = 30
FLAG_CACHE_SECONDS = 300
_cache: dict = {"at": 0.0, "val": None}


def _stub(row: dict) -> dict:
    out = {k: row.get(k) for k in STUB_KEYS if k in row}
    tri = row.get("triage")
    if isinstance(tri, dict):
        out["triage"] = {"state": tri.get("state"), "badge": tri.get("badge")}
    return out


def _is_weak(row: dict) -> bool:
    tri = row.get("triage")
    return isinstance(tri, dict) and tri.get("badge") == "WEAK_CONVICTION"


def _rows(h: dict, key: str) -> list:
    v = h.get(key)
    return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []


def shape(rep: dict | None, view: str | None, flags: dict | None = None) -> dict | None:
    """The slice of `rep` for `view`; the report itself is never mutated."""
    if not rep or not isinstance(rep, dict) or view not in VIEWS:
        return rep
    horizons = rep.get("horizons")
    if not isinstance(horizons, dict):
        return rep
    out = {k: v for k, v in rep.items() if k != "horizons"}
    out["view"] = view
    hs: dict = {}
    for hn, h in horizons.items():
        if not isinstance(h, dict):
            hs[hn] = h
            continue
        if view == "core":
            s = {k: v for k, v in h.items() if k not in ("background", "excluded", "skipped_exhausted")}
            s["omitted"] = {"background": len(_rows(h, "background")), "excluded": len(_rows(h, "excluded") or _rows(h, "skipped_exhausted"))}
        elif view == "skipped":
            s = {k: h[k] for k in ("span", "counts") if k in h}
            exc = _rows(h, "excluded")
            s["excluded"] = h.get("excluded") if "excluded" in h else []
            if not exc and "skipped_exhausted" in h:
                s["skipped_exhausted"] = h["skipped_exhausted"]          # an engine without the exclusion list: the old list is the only one
        elif view == "background":
            s = {k: h[k] for k in ("span", "counts") if k in h}
            s["background"] = h.get("background", [])
        else:                                                              # badges
            s = {k: h[k] for k in ("span", "counts") if k in h}
            s["ready"] = h.get("ready", [])
            s["watchlist"] = [r for r in _rows(h, "watchlist") if r.get("setup_state") == "armed"]
            s["excluded"] = [_stub(r) for r in (_rows(h, "excluded") or _rows(h, "skipped_exhausted"))]
            s["background"] = [_stub(r) for r in _rows(h, "background") if _is_weak(r)]
        hs[hn] = s
    out["horizons"] = hs
    if view in ("skipped", "badges") and flags is not None:
        out["data_flags"] = flags if view == "skipped" else {k: flags.get(k) for k in ("as_of", "attention", "total", "error") if k in flags}
    return out


def _fetch(cur, sql: str, args: tuple = ()):
    cur.execute(sql, args)
    return cur.fetchall()


def data_flags(conn, today: date | None = None) -> dict:
    """What the database knows about the data's health, read at serve time (cached 5 minutes). Never raises: a failed part is reported inside `error`."""
    now = time.monotonic()
    if _cache["val"] is not None and now - _cache["at"] < FLAG_CACHE_SECONDS and today is None:
        return _cache["val"]
    today = today or date.today()
    groups: list[dict] = []
    errors: list[str] = []
    cur = conn.cursor()
    try:
        rows = _fetch(cur, "select kind, symbol, from_date, to_date, reason from swing.data_flags order by kind, from_date desc, id desc")
    except Exception as exc:                                              # noqa: BLE001
        errors.append(f"data_flags: {type(exc).__name__}")
        rows = []
        try:
            conn.rollback()
        except Exception:                                                  # noqa: BLE001
            pass
    by_kind: dict[str, list] = {}
    for kind, symbol, f, t, reason in rows:
        by_kind.setdefault(kind, []).append({"symbol": symbol, "from": f.isoformat() if f else None, "to": t.isoformat() if t else None, "reason": (reason or "")[:160],
                                              "active": bool(f and f <= today and (t is None or t >= today))})
    spec = [
        ("quarantine_pair", "Quarantined symbols", "unadjusted corporate action: the symbol is skipped while the window is active"),
        ("phantom_delivery_date", "Phantom delivery dates", "delivery rows that copy the previous date on an exchange holiday; the Surge context drops them"),
        ("data_gap", "Data gaps", "history seam mismatches found by the extension"),
        ("symbol_key_repair", "Symbol key repairs", "instrument key repaired after an ISIN change (the seam is recorded, nothing rescaled)"),
        ("unexplained_move", "Unexplained moves", "close move over 25% with no matching corporate action; informational"),
        ("short_session", "Short sessions", "Muhurat and special sessions; volume baselines use the neighbouring median"),
    ]
    attention = 0
    for kind, label, note in spec:
        items = by_kind.get(kind, [])
        recent = [i for i in items if i["from"] and (today - date.fromisoformat(i["from"])).days <= 30]
        if kind == "quarantine_pair":
            n_att = sum(1 for i in items if i["active"])
        elif kind in ("phantom_delivery_date", "symbol_key_repair", "data_gap"):
            n_att = len(recent)
        else:
            n_att = 0
        attention += n_att
        groups.append({"key": kind, "label": label, "note": note, "count": len(items), "attention": n_att, "items": items[:FLAG_ITEMS_MAX]})
    # stale symbols: an active Nifty-500 name with no bar within three days of the index's latest bar
    stale: list[dict] = []
    try:
        for sym, last in _fetch(cur, """select s.symbol, max(o.trade_date) from swing.symbols s
              left join swing.ohlcv_daily o on o.symbol = s.symbol and o.trade_date >= %s
             where s.is_active and s.in_nifty500 group by s.symbol
            having max(o.trade_date) is null or max(o.trade_date) < (select max(trade_date) from swing.ohlcv_daily where symbol = 'NIFTY50' and trade_date >= %s) - 3""",
                                (date.fromordinal(today.toordinal() - 45), date.fromordinal(today.toordinal() - 10))):
            stale.append({"symbol": sym, "from": last.isoformat() if last else None, "to": None, "reason": "no bar in the last 45 days" if last is None else "last bar " + last.isoformat(), "active": True})
    except Exception as exc:                                              # noqa: BLE001
        errors.append(f"stale: {type(exc).__name__}")
        try:
            conn.rollback()
        except Exception:                                                  # noqa: BLE001
            pass
    attention += len(stale)
    groups.append({"key": "stale_symbols", "label": "Stale symbols", "note": "active Nifty-500 names whose last bar is more than three days behind the index", "count": len(stale), "attention": len(stale), "items": stale[:FLAG_ITEMS_MAX]})
    # fundamentals depth (known issue 9: fewer than eight quarters on nearly every name)
    try:
        thin, uni = _fetch(cur, """select count(*) filter (where n < 8), count(*) from (select s.symbol, count(f.symbol) n from swing.symbols s
              left join swing.fundamentals_quarterly f on f.symbol = s.symbol where s.is_active and s.in_nifty500 group by s.symbol) t""")[0]
        groups.append({"key": "fundamentals_thin", "label": "Fundamentals depth", "note": "Quality_conf is a near-constant 0.5 while history is under eight quarters (known issue 9); informational",
                       "count": int(thin or 0), "attention": 0, "items": [], "detail": f"{int(thin or 0)} of {int(uni or 0)} universe names have fewer than 8 quarters"})
    except Exception as exc:                                              # noqa: BLE001
        errors.append(f"fundamentals: {type(exc).__name__}")
        try:
            conn.rollback()
        except Exception:                                                  # noqa: BLE001
            pass
    # events calendar: facts, not an alarm (the results calendar is empty between seasons)
    try:
        n, last_r, next_r = _fetch(cur, """select count(*), max(event_date) filter (where event_type = 'results' and event_date <= %s),
              min(event_date) filter (where event_type = 'results' and event_date > %s) from swing.events_calendar""", (today, today))[0]
        gap = next_r is None or (next_r - today).days > 21
        groups.append({"key": "events_calendar", "label": "Events calendar", "note": "results dates feed the earnings tag and the PEAD scanner; a quiet calendar between seasons is expected",
                       "count": 1 if gap else 0, "attention": 0, "items": [],
                       "detail": f"{int(n or 0)} rows; last results event {last_r.isoformat() if last_r else 'none'}; next {next_r.isoformat() if next_r else 'none listed'}"})
    except Exception as exc:                                              # noqa: BLE001
        errors.append(f"events: {type(exc).__name__}")
        try:
            conn.rollback()
        except Exception:                                                  # noqa: BLE001
            pass
    out = {"as_of": today.isoformat(), "attention": attention, "total": sum(g["count"] for g in groups), "groups": groups}
    if errors:
        out["error"] = "; ".join(errors)
    if today == date.today():
        _cache["at"], _cache["val"] = now, out
    return out

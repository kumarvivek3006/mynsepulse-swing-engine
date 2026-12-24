"""
Pure parsers for the Upstox Analytics fundamentals bodies (shapes confirmed by the 23 Dec 2026 probe):
  key-ratios         list[{name, company_value, sector_value}] (7 rows)
  cash-flow          {cash_flow: [{category: operating | investing | financing, history: [{value, period}]}], full_statement: [...]} (yearly)
  income-statement   {income_statement: [{category, history: [{value, period}]}], full_statement: [{particular, history?...}]} (quarterly)
  share-holdings     list[{category: promoters | fii | other_dii | mutual_funds | retail_and_other, history: [{value, period}]}] (4 quarters)
  corporate-actions  list[{name, expiry_date, amount, ratio, event_details: [{name, value}]}]
Every helper returns None when the body or the field is missing: a missing field never confirms a red flag and never passes a gate.
"""
from __future__ import annotations

import re
from datetime import date, datetime

_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _f(x) -> float | None:
    if x is None:
        return None
    try:
        s = str(x).replace(",", "").replace("%", "").strip()
        return float(s) if s not in ("", "-", "NA", "N/A", "null") else None
    except ValueError:
        return None


def _period_key(p) -> tuple:
    """'Sep 2026' -> (2026, 9); unknown -> (0, 0)."""
    m = re.match(r"\s*([A-Za-z]{3})[a-z]*\s+(\d{4})", str(p or ""))
    return (int(m.group(2)), _MON.get(m.group(1).lower(), 0)) if m else (0, 0)


def _hist(items, pick) -> list[float] | None:
    """Values of the first item whose category / particular / name matches `pick`, oldest first."""
    if not isinstance(items, list):
        return None
    for it in items:
        if not isinstance(it, dict):
            continue
        label = str(it.get("category") or it.get("particular") or it.get("name") or "")
        if pick(label):
            h = it.get("history")
            if not isinstance(h, list):
                return None
            rows = [(_period_key(x.get("period")), _f(x.get("value"))) for x in h if isinstance(x, dict)]
            rows = [r for r in rows if r[1] is not None]
            rows.sort(key=lambda r: r[0])
            return [v for _, v in rows] or None
    return None


def ratio(body, *patterns) -> tuple[float | None, float | None, str | None]:
    """(company value, sector value, matched name) of the first key ratio whose name matches any pattern (case-insensitive)."""
    if not isinstance(body, list):
        return None, None, None
    for row in body:
        if not isinstance(row, dict):
            continue
        n = str(row.get("name") or "")
        if any(re.search(p, n, re.I) for p in patterns):
            return _f(row.get("company_value")), _f(row.get("sector_value")), n
    return None, None, None


def roe(body):
    return ratio(body, r"\bROE\b", r"return\s+on\s+equity")


def debt_equity(body):
    return ratio(body, r"debt\s*(to|/)\s*equity", r"\bD\s*/\s*E\b")


def de_from_balance(body) -> float | None:
    """Debt / equity from the balance sheet: borrowings (every full-statement line naming borrowings or debt, latest period) over equity (total assets minus total liabilities,
    latest period). None when either side is missing or equity is not positive."""
    if not isinstance(body, dict):
        return None
    hist = body.get("history")
    if not isinstance(hist, list) or not hist:
        return None
    rows = sorted([h for h in hist if isinstance(h, dict)], key=lambda h: _period_key(h.get("period")))
    if not rows:
        return None
    ta, tl = _f(rows[-1].get("total_asset")), _f(rows[-1].get("total_liability"))
    if ta is None or tl is None or ta - tl <= 0:
        return None
    debt, found = 0.0, False
    for it in body.get("full_statement") or []:
        if not isinstance(it, dict):
            continue
        name = str(it.get("particular") or "")
        if re.search(r"borrowing|\bdebt\b", name, re.I) and not re.search(r"net\s+debt|debtor", name, re.I):
            h = _hist([it], lambda s: True)
            if h:
                debt += h[-1]; found = True
    if found:
        return round(debt / (ta - tl), 4)
    for it in body.get("full_statement") or []:                                        # Upstox carries no borrowings line: non-current liabilities stand in for debt (a proxy, stated)
        if isinstance(it, dict) and re.search(r"non[\s-]*current\s+liabilit", str(it.get("particular") or ""), re.I):
            h = _hist([it], lambda s: True)
            if h:
                return round(h[-1] / (ta - tl), 4)
    return None


def ratio_names(body) -> list[str]:
    return [str(r.get("name")) for r in body if isinstance(r, dict)] if isinstance(body, list) else []


def cfo_positive_last2(body) -> bool | None:
    """Operating cash flow > 0 in the last two reported periods (yearly from this endpoint)."""
    if not isinstance(body, dict):
        return None
    h = _hist(body.get("cash_flow"), lambda s: s.lower().startswith("operat"))
    if not h or len(h) < 2:
        return None
    return bool(h[-1] > 0 and h[-2] > 0)


def earnings_series(body) -> list[float] | None:
    """Quarterly EPS when the statement carries it, else quarterly net profit; oldest first."""
    if not isinstance(body, dict):
        return None
    h = _hist(body.get("full_statement"), lambda s: bool(re.search(r"\bEPS\b|earnings\s+per\s+share", s, re.I)))
    if h:
        return h
    return _hist(body.get("income_statement"), lambda s: bool(re.search(r"net[_\s]*profit|\bpat\b|net[_\s]*income", s, re.I)))


def earnings_declined_2q(body) -> bool | None:
    e = earnings_series(body)
    if not e or len(e) < 3:
        return None
    return bool(e[-1] < e[-2] < e[-3])


def promoter_series(body) -> list[float] | None:
    return _hist(body, lambda s: s.lower().startswith("promoter"))


def promoter_cut_over_2(body) -> bool | None:
    """Promoter holding down more than 2 points over the last two quarters (latest vs two quarters earlier)."""
    p = promoter_series(body)
    if not p or len(p) < 3:
        return None
    return bool(p[-3] - p[-1] > 2.0)


RESTRUCTURE = re.compile(r"merger|demerger|amalgamation|arrangement|restructur|scheme|spin[\s-]*off|delist|buy[\s-]*back|takeover|open\s+offer", re.I)


def _date(x) -> date | None:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d %b %Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(str(x)[:19], fmt).date()
        except (TypeError, ValueError):
            continue
    return None


def corporate_action_30d(body, d: date) -> bool | None:
    """A merger / demerger / restructuring type action dated within 30 days either side of d. A list with none -> False; no body -> None."""
    if not isinstance(body, list):
        return None
    for a in body:
        if not isinstance(a, dict):
            continue
        text = " ".join([str(a.get("name") or "")] + [str(e.get("name") or "") + " " + str(e.get("value") or "") for e in (a.get("event_details") or []) if isinstance(e, dict)])
        if not RESTRUCTURE.search(text):
            continue
        dates = [_date(a.get("expiry_date"))] + [_date(e.get("value")) for e in (a.get("event_details") or []) if isinstance(e, dict)]
        if any(x is not None and abs((x - d).days) <= 30 for x in dates):
            return True
    return False


def net_worth(body) -> float | None:
    """R-174: total assets - total liabilities, latest period (negative = negative net worth). None when missing."""
    if not isinstance(body, dict) or not isinstance(body.get("history"), list) or not body["history"]:
        return None
    rows = sorted([h for h in body["history"] if isinstance(h, dict)], key=lambda h: _period_key(h.get("period")))
    if not rows:
        return None
    ta, tl = _f(rows[-1].get("total_asset")), _f(rows[-1].get("total_liability"))
    return None if ta is None or tl is None else round(ta - tl, 4)


def cfo_negative_last2(body) -> bool | None:
    """R-174: operating cash flow below zero in BOTH of the last two reported periods (cash burn)."""
    if not isinstance(body, dict):
        return None
    h = _hist(body.get("cash_flow"), lambda s: s.lower().startswith("operat"))
    if not h or len(h) < 2:
        return None
    return bool(h[-1] < 0 and h[-2] < 0)


def ttm_profit(body) -> float | None:
    """R-174: the sum of the last four quarterly net profits (EPS when the statement carries only EPS: same sign). None with fewer than four quarters."""
    e = earnings_series(body)
    if not e or len(e) < 4:
        return None
    return round(sum(e[-4:]), 4)


def net_npa(body) -> float | None:
    """R-174: a lender's net NPA % from the key ratios (Upstox carries it for banks / NBFCs)."""
    return ratio(body, r"net\s*npa")[0]


def summarise(bodies: dict, d: date) -> dict:
    """All the fields setup v2 uses, from the stored bodies of one symbol (missing -> None)."""
    kr = bodies.get("key-ratios")
    r, r_sec, r_name = roe(kr)
    de, _, de_name = debt_equity(kr)
    if de is None:
        de, de_name = de_from_balance(bodies.get("balance-sheet")), "balance sheet: borrowings (else non-current liabilities) / (assets - liabilities)"
    return {"roe": r, "roe_sector": r_sec, "roe_name": r_name, "de": de, "de_name": de_name, "ratio_names": ratio_names(kr),
            "cfo_pos2": cfo_positive_last2(bodies.get("cash-flow")), "earnings_decline_2q": earnings_declined_2q(bodies.get("income-statement")),
            "promoter_cut_over_2": promoter_cut_over_2(bodies.get("share-holdings")), "corporate_action_30d": corporate_action_30d(bodies.get("corporate-actions"), d),
            "net_worth": net_worth(bodies.get("balance-sheet")), "cfo_neg2": cfo_negative_last2(bodies.get("cash-flow")), "ttm_profit": ttm_profit(bodies.get("income-statement")),
            "net_npa": net_npa(kr), "pe": ratio(kr, r"^\s*P\s*/\s*E\s*$", r"price\s*(to|/)\s*earn")[0], "pb": ratio(kr, r"^\s*P\s*/\s*B\s*$", r"price\s*(to|/)\s*book")[0]}

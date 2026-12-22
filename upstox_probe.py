"""
upstox_probe.py — UPSTOX DATA PROBE (owner's order of 22 Dec 2026, R-125). Which datasets does the Upstox v2 / v3 API give the ANALYTICS TOKEN?

Read-only. GET only. Writes NOTHING to the database. UPSTOX_PROBE = off | on, default off; `on`: once per process, in a daemon thread started after the scheduler (never delays start-up, every failure caught).
The token (UPSTOX_ANALYTICS_TOKEN, a Railway variable the owner set) is read here, sent as the Bearer, removed from anything logged, and never printed.

One log line per call, tag UPSTOX|PROBE|<DATASET>:
    UPSTOX|PROBE|<NAME>|status=<HTTP>|path=<path, no query>|shape=<what the body is>|n=<rows>|fields=<first field names>|body=<first 90 chars, ONLY when the status is not 200>
and one summary line per dataset UPSTOX|PROBE|SUMMARY|<dataset>|ok=<k>/<n>|statuses=<counts> (coverage across a sample of symbols), then UPSTOX|PROBE|DONE.

Datasets: fundamentals (profile, income statement quarterly + yearly, balance sheet, cash flow, key ratios, share holdings, corporate actions, competitors), F&O (option contracts, option chain,
option greeks, futures quote, futures daily history, expired-instrument expiries), market status. Not in Upstox (the probe does not look for them): FII / DII stock-level daily flow, bulk and
block deals, pledge: the engine's NSE paths (bulk_block.py, shp_pledge.py) are the source for those.
Call budget: about 12 symbols x 6 fundamentals endpoints + 12 F&O calls = under 100 GETs, paced at 4 per second, once per process.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import date, timedelta

log = logging.getLogger(__name__)

ENV, TOKEN_ENV = "UPSTOX_PROBE", "UPSTOX_ANALYTICS_TOKEN"
BASE = os.environ.get("UPSTOX_API_BASE", "https://api.upstox.com")
TIMEOUT_SECONDS, BODY_CHARS, FIELD_CHARS, PACE_SECONDS = 20, 90, 700, 0.25
FUND = "/v2/fundamentals"
NIFTY = "NSE_INDEX%7CNifty%2050"
_lock = threading.Lock()
_done = False


def mode(env=None) -> str:
    v = ((os.environ if env is None else env).get(ENV, "off") or "off").strip().lower()
    return v if v in ("off", "on") else "off"


def token(env=None) -> str | None:
    v = ((os.environ if env is None else env).get(TOKEN_ENV) or "").strip()
    return v or None


def _clean(text, tok: str, n: int) -> str:
    s = (text or "").replace("\r", " ").replace("\n", " ")
    if tok:
        s = s.replace(tok, "***")
    s = s[:n]
    if tok:
        for k in range(len(tok) - 1, 3, -1):                                   # a fragment of the token left at the cut is removed as well
            if s.endswith(tok[:k]):
                s = s[:-k] + "***"
                break
    return s


def _names(x, depth: int = 0, prefix: str = "", out: list | None = None, limit: int = 60) -> list[str]:
    """Field names of a JSON value, nested keys joined with '.', lists looked into through their first element."""
    out = [] if out is None else out
    if len(out) >= limit or depth > 3:
        return out
    if isinstance(x, dict):
        for k, v in x.items():
            if len(out) >= limit:
                break
            if isinstance(v, (dict, list)) and v:
                _names(v, depth + 1, f"{prefix}{k}.", out, limit)
            else:
                out.append(f"{prefix}{k}")
    elif isinstance(x, list) and x:
        _names(x[0], depth + 1, prefix, out, limit)
    return out


def shape(body) -> tuple[str, int | None, list[str]]:
    """(shape text, row count, field names) of a parsed response body: the `data` member when there is one."""
    if not isinstance(body, dict):
        return type(body).__name__, None, []
    data = body.get("data", body)
    if isinstance(data, list):
        return f"list[{type(data[0]).__name__ if data else 'empty'}]", len(data), _names(data)
    if isinstance(data, dict):
        lists = {k: len(v) for k, v in data.items() if isinstance(v, list)}
        n = max(lists.values()) if lists else None
        return "object(" + ",".join(f"{k}:{v}" for k, v in list(lists.items())[:6]) + ")" if lists else "object", n, _names(data)
    return type(data).__name__, None, []


CAT_KEYS = (("promoter", ("promoter",)), ("fii", ("fii", "fpi", "foreign")), ("dii", ("dii", "mutual", "insurance", "domestic inst")), ("public", ("public", "retail", "non-institution")))


def share_detail(body) -> list[dict]:
    """Share-holdings body -> [{cat, n, first, last}] per category row (history length and the first / last period). [] when the shape is not the documented list of {category, history}."""
    data = (body or {}).get("data") if isinstance(body, dict) else None
    out = []
    if isinstance(data, list):
        for it in data:
            if not isinstance(it, dict):
                continue
            hist = [h for h in (it.get("history") or []) if isinstance(h, dict)]
            per = sorted(str(h.get("period")) for h in hist if h.get("period") is not None and h.get("value") is not None)
            out.append({"cat": str(it.get("category")), "n": len(per), "first": per[0] if per else None, "last": per[-1] if per else None})
    return out


def data_sample(body, chars: int = 200) -> str:
    """The first data item as compact JSON, cut short: proof the endpoint returns real values (public financial data; the token is scrubbed by the caller)."""
    data = (body or {}).get("data") if isinstance(body, dict) else None
    item = data[0] if isinstance(data, list) and data else data
    try:
        return json.dumps(item, separators=(",", ":"), default=str)[:chars]
    except (TypeError, ValueError):
        return "-"


def _default_get(url: str, headers: dict):
    import requests
    return requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS, allow_redirects=False)


class Prober:
    def __init__(self, tok: str, get=None, sleep=time.sleep):
        self.tok, self.get, self.sleep = tok, get or _default_get, sleep
        self.lines: list[str] = []
        self.stats: dict[str, dict[str, int]] = {}
        self.sh: dict[str, list[dict]] = {}

    def call(self, dataset: str, name: str, path: str, query: str = "") -> dict | None:
        """One GET; logs the line; returns the parsed body on a 200, else None. Never raises."""
        url = f"{BASE}{path}" + (f"?{query}" if query else "")
        status, body, parsed = "ERR", "", None
        try:
            r = self.get(url, {"Authorization": f"Bearer {self.tok}", "Accept": "application/json"})
            status, body = r.status_code, r.text
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = None
        except Exception as exc:                                                # noqa: BLE001
            body = f"{type(exc).__name__}: {exc}"
        finally:
            self.sleep(PACE_SECONDS)
        st = self.stats.setdefault(dataset, {})
        st[str(status)] = st.get(str(status), 0) + 1
        sh, n, fields = shape(parsed) if status == 200 else ("-", None, [])
        line = (f"UPSTOX|PROBE|{name}|status={status}|path={path}|shape={sh}|n={n}|fields={_clean(','.join(fields), self.tok, FIELD_CHARS)}"
                + ("" if status == 200 else f"|body={_clean(body, self.tok, BODY_CHARS)}"))
        self.lines.append(line)
        log.info("%s", line)
        if status == 200 and parsed is not None:
            try:
                if "SHAREHOLDING" in name:                                       # owner's follow-up 22 Dec 20:54 IST: categories, history length and period range per ISIN
                    det = share_detail(parsed)
                    self.sh[name] = det
                    dl = f"UPSTOX|PROBE|SHAREHOLDING_DETAIL|{name}|cats=" + ";".join(f"{d['cat']}:{d['n']}:{d['first']}..{d['last']}" for d in det)
                    self.lines.append(_clean(dl, self.tok, 600))
                    log.info("%s", self.lines[-1])
                elif any(k in name for k in ("INCOME", "BALANCE", "CASHFLOW", "KEY_RATIOS")):
                    dl = f"UPSTOX|PROBE|DATA|{name}|sample={data_sample(parsed)}"
                    self.lines.append(_clean(dl, self.tok, 400))
                    log.info("%s", self.lines[-1])
            except Exception:                                                    # noqa: BLE001
                log.exception("UPSTOX|PROBE|detail failed for %s", name)
        return parsed if status == 200 else None

    def summary(self, dataset: str) -> str:
        st = self.stats.get(dataset, {})
        n = sum(st.values())
        line = f"UPSTOX|PROBE|SUMMARY|{dataset}|ok={st.get('200', 0)}/{n}|statuses={json.dumps(st, sort_keys=True, separators=(',', ':'))}"
        self.lines.append(line)
        log.info("%s", line)
        return line


def _expiries(contracts) -> list[str]:
    rows = (contracts or {}).get("data") or []
    return sorted({str(r.get("expiry"))[:10] for r in rows if isinstance(r, dict) and r.get("expiry")})


def sh_coverage(sh: dict[str, list[dict]]) -> str:
    """One line: how many probed ISINs returned share-holdings, how many carry all four categories (promoter / FII / DII / public) with at least 8 quarters, the history depth range and the newest period."""
    n = len(sh)
    full, depths, newest, oldest = 0, [], [], []
    for det in sh.values():
        cats = {}
        for d in det:
            for key, words in CAT_KEYS:
                if any(w in d["cat"].lower() for w in words):
                    cats[key] = d
        if len(cats) == 4 and all(c["n"] >= 8 for c in cats.values()):
            full += 1
        for d in det:
            if d["n"]:
                depths.append(d["n"]); newest.append(d["last"]); oldest.append(d["first"])
    return (f"UPSTOX|PROBE|SHAREHOLDING_COVERAGE|isins_with_data={sum(1 for v in sh.values() if any(d['n'] for d in v))}/{n}|four_categories_8q={full}/{n}|"
            f"quarters_min={min(depths) if depths else None}|quarters_max={max(depths) if depths else None}|oldest={min(oldest) if oldest else None}|newest={max(newest) if newest else None}")


def run(isins: list[tuple[str, str]] | None = None, env=None, get=None, sleep=time.sleep) -> list[str] | None:
    """Run the probe. `isins`: (symbol, isin) sample for the fundamentals coverage (the first is probed on every endpoint, the others on key-ratios and share-holdings and income-statement).
    Returns the log lines (tests), or None when off / no token / already done in this process."""
    global _done
    tok = token(env)
    if mode(env) != "on" or tok is None:
        return None
    with _lock:
        if _done:
            return None
        _done = True
    p = Prober(tok, get, sleep)
    sample = list(isins or [("RELIANCE", "INE002A01018"), ("HDFCBANK", "INE040A01034")])
    # ---- fundamentals
    sym0, isin0 = sample[0]
    for name, path, q in (("FUND_PROFILE", f"{FUND}/{isin0}/profile", ""),
                          ("FUND_INCOME_Q", f"{FUND}/{isin0}/income-statement", "type=consolidated&time_period=quarterly&fs=true"),
                          ("FUND_INCOME_Y", f"{FUND}/{isin0}/income-statement", "type=consolidated&time_period=yearly&fs=true"),
                          ("FUND_BALANCE", f"{FUND}/{isin0}/balance-sheet", "type=consolidated&fs=true"),
                          ("FUND_CASHFLOW", f"{FUND}/{isin0}/cash-flow", "type=consolidated&time_period=yearly&fs=true"),
                          ("FUND_KEY_RATIOS", f"{FUND}/{isin0}/key-ratios", ""),
                          ("FUND_SHAREHOLDING", f"{FUND}/{isin0}/share-holdings", ""),
                          ("FUND_CORP_ACTIONS", f"{FUND}/{isin0}/corporate-actions", ""),
                          ("FUND_COMPETITORS", f"{FUND}/{isin0}/competitors", "")):
        p.call("fundamentals", name, path, q)
    for sym, isin in sample[1:]:                                                # coverage across the sample: the three endpoints Layer 3 and Layer 7 need
        p.call("fundamentals", f"COV_KEY_RATIOS_{sym}", f"{FUND}/{isin}/key-ratios")
        p.call("fundamentals", f"COV_INCOME_Q_{sym}", f"{FUND}/{isin}/income-statement", "type=consolidated&time_period=quarterly&fs=true")
        p.call("fundamentals", f"COV_SHAREHOLDING_{sym}", f"{FUND}/{isin}/share-holdings")
    p.summary("fundamentals")
    p.lines.append(sh_coverage(p.sh)); log.info("%s", p.lines[-1])
    # ---- F&O
    contracts = p.call("fno", "FNO_OPTION_CONTRACT_INDEX", "/v2/option/contract", f"instrument_key={NIFTY}")
    exp = _expiries(contracts)
    if exp:
        today = date.today().isoformat()
        nxt = next((e for e in exp if e >= today), exp[0])
        chain = p.call("fno", "FNO_OPTION_CHAIN_INDEX", "/v2/option/chain", f"instrument_key={NIFTY}&expiry_date={nxt}")
        rows = (chain or {}).get("data") or []
        ce = next((r.get("call_options", {}).get("instrument_key") for r in rows if isinstance(r, dict) and r.get("call_options")), None) if isinstance(rows, list) else None
        if ce:
            p.call("fno", "FNO_OPTION_GREEKS", "/v3/market-quote/option-greek", f"instrument_key={ce.replace('|', '%7C')}")
    c2 = p.call("fno", "FNO_OPTION_CONTRACT_STOCK", "/v2/option/contract", f"instrument_key=NSE_EQ%7C{isin0}")
    e2 = _expiries(c2)
    if e2:
        p.call("fno", "FNO_OPTION_CHAIN_STOCK", "/v2/option/chain", f"instrument_key=NSE_EQ%7C{isin0}&expiry_date={next((e for e in e2 if e >= date.today().isoformat()), e2[0])}")
    p.call("fno", "FNO_EXPIRED_EXPIRIES", "/v2/expired-instruments/expiries", f"instrument_key={NIFTY}")
    fut = next((r.get("instrument_key") for r in (c2 or {}).get("data", []) if isinstance(r, dict) and str(r.get("instrument_type", "")).upper() == "FUT"), None)
    if fut:                                                                     # only when the contract list carries a futures key
        k = fut.replace("|", "%7C")
        p.call("fno", "FNO_FUTURES_QUOTE", "/v2/market-quote/quotes", f"instrument_key={k}")
        p.call("fno", "FNO_FUTURES_HISTORY", f"/v3/historical-candle/{k}/days/1/{date.today().isoformat()}/{(date.today() - timedelta(days=30)).isoformat()}")
    else:
        p.lines.append("UPSTOX|PROBE|FNO_FUTURES|note=no futures key in the contract list; futures quote and history not probed (the instrument master has them)")
        log.info("%s", p.lines[-1])
    p.summary("fno")
    # ---- market status
    p.call("market", "MARKET_STATUS", "/v2/market/status/NSE")
    p.summary("market")
    p.lines.append("UPSTOX|PROBE|DONE")
    log.info("UPSTOX|PROBE|DONE")
    return p.lines


def start_background(isins_fn=None, env=None, get=None) -> threading.Thread | None:
    """Daemon thread; None when the switch is off or the variable unset (no thread, no calls, no log lines)."""
    if mode(env) != "on" or token(env) is None:
        return None
    t = threading.Thread(target=_safe_run, args=(isins_fn, env, get), name="upstox-probe", daemon=True)
    t.start()
    return t


def _safe_run(isins_fn, env, get) -> None:
    try:
        sample = isins_fn() if isins_fn else None
        run(sample, env, get)
    except Exception:                                                           # noqa: BLE001
        log.exception("UPSTOX|PROBE failed (scanner unaffected)")


def sample_from_db(n: int = 12) -> list[tuple[str, str]]:
    """RELIANCE first (probed on every endpoint), then a spread of active symbols (F&O and not) for the coverage lines. Read-only."""
    import ingest
    conn = ingest.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("select symbol, isin from swing.symbols where is_active and isin is not null and symbol = 'RELIANCE'")
            first = [tuple(r) for r in cur.fetchall()]
            cur.execute("select symbol, isin from swing.symbols where is_active and isin is not null and symbol <> 'RELIANCE' order by md5(symbol) limit %s", (n - 1,))
            rest = [tuple(r) for r in cur.fetchall()]
        return first + rest
    finally:
        conn.close()


def _reset_for_tests() -> None:
    global _done
    with _lock:
        _done = False

"""
STARTUP DIAGNOSTIC FOR THE UPSTOX ANALYTICS TOKEN (owner's order of 14 Dec 2026, 13:20 IST; R-65).

If UPSTOX_ANALYTICS_TOKEN is set, the scanner makes three read-only GET calls once per process after start-up and logs one line per endpoint:

    SURGE|TOKEN|V3_HIST|status=<HTTP>|body_prefix=<first 100 chars>
    SURGE|TOKEN|QUOTE|status=<HTTP>|body_prefix=<first 100 chars>
    SURGE|TOKEN|INTRADAY|status=<HTTP>|body_prefix=<first 100 chars>

Why: the owner needs to know, before the token store is built, whether the V3 historical-candle, the quote and the intraday endpoints accept the Analytics Token.
This replaces the three-call curl script (the owner works without a terminal). A 200 on V3_HIST means the token store is built; 401 / 403 means the engine stays on the daily login.

Rules: no variable, no calls, no log lines, no behaviour change. The token is read here and only here; it is never logged, and neither is a full body (status and the first 100 characters).
The call runs in a daemon thread so start-up never waits for it, every failure is caught (an endpoint that fails does not stop the others and cannot stop the scanner), and it
runs once per process. Three calls are far below the Upstox limits. Nothing else in the engine reads the variable.
"""
from __future__ import annotations

import logging
import os
import threading

log = logging.getLogger(__name__)

ENV = "UPSTOX_ANALYTICS_TOKEN"
KEY = "NSE_EQ%7CINE002A01018"                                   # RELIANCE, NSE_EQ|ISIN with the pipe URL-encoded
BASE = "https://api.upstox.com"
TIMEOUT_SECONDS = 15
BODY_CHARS = 100

ENDPOINTS = (
    ("V3_HIST", f"/v3/historical-candle/{KEY}/days/1/2026-12-11/2026-12-01"),
    ("QUOTE", f"/v2/market-quote/quotes?instrument_key={KEY}"),
    ("INTRADAY", f"/v3/historical-candle/intraday/{KEY}/days/1"),
)

_lock = threading.Lock()
_done = False


def token(env=None) -> str | None:
    """The token, or None when the variable is unset or blank."""
    v = (os.environ if env is None else env).get(ENV)
    v = (v or "").strip()
    return v or None


def _prefix(text, tok: str) -> str:
    """The first BODY_CHARS characters of the body, newlines flattened. The token is removed from the whole body BEFORE the cut, and a fragment of it left at the cut
    (the first 4 or more characters of the token ending the prefix) is removed too, so not even part of a token can be logged."""
    s = (text or "").replace("\r", " ").replace("\n", " ")
    if tok:
        s = s.replace(tok, "***")
    s = s[:BODY_CHARS]
    if tok:
        for k in range(len(tok) - 1, 3, -1):
            if s.endswith(tok[:k]):
                s = s[:-k] + "***"
                break
    return s


def _default_get(url: str, headers: dict):
    import requests
    return requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS, allow_redirects=False)


def run(env=None, get=None) -> list[str] | None:
    """Make the three calls and log the three lines. Returns the lines (for tests), or None when there was nothing to do (no token, or already run in this process)."""
    global _done
    tok = token(env)
    if tok is None:
        return None
    with _lock:
        if _done:
            return None
        _done = True
    get = get or _default_get
    headers = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    lines = []
    for tag, path in ENDPOINTS:
        try:
            resp = get(f"{BASE}{path}", headers)
            line = f"SURGE|TOKEN|{tag}|status={resp.status_code}|body_prefix={_prefix(getattr(resp, 'text', ''), tok)}"
        except Exception as exc:                                  # noqa: BLE001  (a failed call is a result, never a crash; the class name only, an exception text could carry a URL)
            line = f"SURGE|TOKEN|{tag}|status=error|body_prefix={type(exc).__name__}"
        lines.append(line)
        log.info("%s", line)
    return lines


def start_background(env=None, get=None) -> threading.Thread | None:
    """Start the diagnostic in a daemon thread; None when the variable is unset (no thread, no calls, no log lines)."""
    if token(env) is None:
        return None
    t = threading.Thread(target=_safe_run, args=(env, get), name="surge-token-diag", daemon=True)
    t.start()
    return t


def _safe_run(env, get) -> None:
    try:
        run(env, get)
    except Exception:                                             # noqa: BLE001
        log.exception("SURGE|TOKEN|DIAG failed (scanner unaffected)")


def _reset_for_tests() -> None:
    global _done
    with _lock:
        _done = False

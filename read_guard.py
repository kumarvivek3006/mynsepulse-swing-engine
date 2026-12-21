"""
read_guard.py - pool-saturation guard for the read endpoints (owner order R-115, 21 Dec 2026, item 2). READ-ONLY, no trade or signal logic.

The 21 Dec 15:20-15:22 IST episode: 14 pooler checkout timeouts (ECHECKOUTTIMEOUT, 30-60 s waits) and ~35 client-closed requests (499, 11-14 s) on /my-trades, /signals, /signals/live,
/jobs/surge-live, /jobs/surge-trades and /jobs/surge-report, because one page load fires about a dozen requests at once and every request opens its own pooler connection.

What this adds (a pure ASGI middleware; the handlers are untouched):
  1. a short-lived response cache (READ_GUARD_TTL, default 15 s) for the guarded GET paths, with SINGLE-FLIGHT: concurrent identical requests wait for one build instead of repeating it;
  2. a cap on the number of guarded requests that hold a database connection at the same time (READ_GUARD_MAX_DB, default 4); a request that cannot get a slot within READ_GUARD_WAIT seconds (default 20)
     is answered from the last good copy (up to READ_GUARD_STALE seconds old, default 120) or with 503 + Retry-After, never left hanging until the proxy gives up;
  3. a stale answer when the handler fails (5xx or exception) and a recent good copy exists (header x-read-guard: stale);
  4. log lines: READGUARD|STATS once a minute (hits, misses, stale, busy, slow, max concurrent), READGUARD|BUSY, READGUARD|SLOW (handler over READ_GUARD_SLOW seconds), READGUARD|STALE.
Authentication is checked HERE before a cached copy is served (same x-internal-key rule as require_internal_key); a request with a wrong key goes straight to the handler, which answers 401.
Any non-GET request clears the cache when it finishes (take / close / mark change what the reads show). The key never appears in the cache key or the logs.
Switch: READ_GUARD=on|off (default on). Off = a pure pass-through. Fails open: an error inside the guard sends the request on to the handler.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time

log = logging.getLogger("readguard")

DEFAULT_PATHS = "/my-trades,/signals,/signals/live,/jobs/surge-live,/jobs/surge-trades,/jobs/surge-report"


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def enabled() -> bool:
    return os.environ.get("READ_GUARD", "on").strip().lower() not in ("off", "0", "false", "no")


def guarded_paths() -> set[str]:
    return {p.strip() for p in os.environ.get("READ_GUARD_PATHS", DEFAULT_PATHS).split(",") if p.strip()}


def _key_ok(headers) -> bool:
    expected = os.environ.get("INTERNAL_API_KEY")
    if not expected:
        return False
    provided = ""
    for k, v in headers:
        if k == b"x-internal-key":
            provided = v.decode("latin-1")
            break
    return hmac.compare_digest(hashlib.sha256(provided.encode()).digest(), hashlib.sha256(expected.encode()).digest())


class ReadGuard:
    def __init__(self, app):
        self.app = app
        self._cache: dict = {}                 # key -> (monotonic time, status, headers list, body bytes)
        self._locks: dict = {}                 # key -> asyncio.Lock (single flight)
        self._sem: asyncio.Semaphore | None = None
        self._running = 0
        self._stats = {"hit": 0, "miss": 0, "stale": 0, "busy": 0, "slow": 0, "max_running": 0, "errors": 0}
        self._last_log = time.monotonic()

    # ------------------------------------------------------------------ helpers
    def _semaphore(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(max(1, int(_f("READ_GUARD_MAX_DB", 4))))
        return self._sem

    def _maybe_log(self) -> None:
        now = time.monotonic()
        if now - self._last_log < 60:
            return
        s = self._stats
        if any(s[k] for k in ("hit", "miss", "stale", "busy", "slow", "errors")):
            log.info("READGUARD|STATS %s", json.dumps(s, separators=(",", ":")))
        self._stats = {"hit": 0, "miss": 0, "stale": 0, "busy": 0, "slow": 0, "max_running": 0, "errors": 0}
        self._last_log = now

    def clear(self) -> None:
        self._cache.clear()

    def _store(self, key, status, headers, body) -> None:
        if len(self._cache) >= 64:                                          # a handful of paths x views; drop the oldest if it ever grows
            oldest = min(self._cache, key=lambda k: self._cache[k][0])
            self._cache.pop(oldest, None)
        self._cache[key] = (time.monotonic(), status, headers, body)

    async def _reply(self, send, status, headers, body, tag, st=None) -> None:
        hs = [(k, v) for k, v in headers if k.lower() not in (b"content-length", b"x-read-guard")]
        hs += [(b"content-length", str(len(body)).encode()), (b"x-read-guard", tag.encode())]
        if st is not None:
            st["sent"] = True
        await send({"type": "http.response.start", "status": status, "headers": hs})
        await send({"type": "http.response.body", "body": body})

    # ------------------------------------------------------------------ ASGI
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not enabled():
            return await self.app(scope, receive, send)
        method = scope["method"]
        if method in ("HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        if method != "GET":
            try:
                await self.app(scope, receive, send)
            finally:
                self.clear()                                                # a take / close / mark changes what the reads show
            return
        path = scope["path"]
        if path not in guarded_paths() or not _key_ok(scope["headers"]):
            return await self.app(scope, receive, send)
        st = {"ran": False, "sent": False}
        scope["_rg"] = st
        try:
            await self._guarded(scope, receive, send, path, st)
        except Exception:                                                   # noqa: BLE001
            if st["ran"] or st["sent"]:
                raise                                                       # the handler itself failed (or a reply began): nothing to repeat
            self._stats["errors"] += 1
            log.exception("READGUARD|ERROR guard failed before the handler ran for %s; passing the request through", path)
            await self.app(scope, receive, send)

    async def _guarded(self, scope, receive, send, path, st):
        key = (path, _norm_query(scope.get("query_string", b"")))
        ttl = _f("READ_GUARD_TTL", 15)
        stale_max = _f("READ_GUARD_STALE", 120)
        wait = _f("READ_GUARD_WAIT", 20)
        self._maybe_log()
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            self._stats["hit"] += 1
            return await self._reply(send, hit[1], hit[2], hit[3], "hit", st)
        if len(self._locks) > 256:                                          # query strings the UI invents must not grow this without bound
            for k in [k for k, v in self._locks.items() if not v.locked()]:
                self._locks.pop(k, None)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:                                                    # single flight: the first caller builds, the others wait here and then read the fresh copy
            hit = self._cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                self._stats["hit"] += 1
                return await self._reply(send, hit[1], hit[2], hit[3], "hit", st)
            sem = self._semaphore()
            try:
                await asyncio.wait_for(sem.acquire(), timeout=wait)
            except asyncio.TimeoutError:
                self._stats["busy"] += 1
                log.error("READGUARD|BUSY %s: no database slot within %.0f s (cap %d)", path, wait, int(_f("READ_GUARD_MAX_DB", 4)))
                old = self._cache.get(key)
                if old and time.monotonic() - old[0] < stale_max:
                    self._stats["stale"] += 1
                    return await self._reply(send, old[1], old[2], old[3], "stale", st)
                return await self._reply(send, 503, [(b"content-type", b"application/json"), (b"retry-after", b"5")], b'{"detail":"busy, retry shortly"}', "busy", st)
            self._running += 1
            self._stats["max_running"] = max(self._stats["max_running"], self._running)
            t0 = time.monotonic()
            captured: dict = {"status": 500, "headers": [], "body": b""}
            failed = None

            async def cap(message):
                if message["type"] == "http.response.start":
                    captured["status"] = message["status"]; captured["headers"] = list(message.get("headers", []))
                elif message["type"] == "http.response.body":
                    captured["body"] += message.get("body", b"")
            st["ran"] = True
            try:
                await self.app(scope, receive, cap)
            except Exception as exc:                                        # noqa: BLE001
                failed = exc
            finally:
                self._running -= 1
                sem.release()
            dur = time.monotonic() - t0
            if dur > _f("READ_GUARD_SLOW", 8):
                self._stats["slow"] += 1
                log.warning("READGUARD|SLOW %s took %.1f s (status %s)", path, dur, captured["status"])
            if failed is not None or captured["status"] >= 500:
                self._stats["errors"] += 1
                old = self._cache.get(key)
                if old and time.monotonic() - old[0] < stale_max:
                    self._stats["stale"] += 1
                    log.warning("READGUARD|STALE %s: handler %s; served the copy from %.0f s ago", path, failed or captured["status"], time.monotonic() - old[0])
                    return await self._reply(send, old[1], old[2], old[3], "stale", st)
                if failed is not None:
                    raise failed
            self._stats["miss"] += 1
            if captured["status"] == 200 and not any(k.lower() == b"set-cookie" for k, _ in captured["headers"]):
                self._store(key, captured["status"], captured["headers"], captured["body"])
            await self._reply(send, captured["status"], captured["headers"], captured["body"], "miss", st)


_BUSTERS = {"_", "t", "ts", "cb", "_t", "nocache", "timestamp"}


def _norm_query(qs: bytes) -> bytes:
    """Cache key part of the query: parameters sorted, cache-busters (a timestamp the browser adds) dropped, so they cannot defeat the cache or grow the tables."""
    from urllib.parse import parse_qsl, urlencode
    items = sorted((k, v) for k, v in parse_qsl(qs.decode("latin-1"), keep_blank_values=True) if k.lower() not in _BUSTERS)
    return urlencode(items).encode()


def install(app) -> None:
    """Adds the middleware. Called once from server.py; a failure here must not stop the service."""
    app.add_middleware(ReadGuard)
    log.info("READGUARD|ON paths=%s ttl=%.0fs max_db=%d wait=%.0fs stale=%.0fs", ",".join(sorted(guarded_paths())), _f("READ_GUARD_TTL", 15), int(_f("READ_GUARD_MAX_DB", 4)), _f("READ_GUARD_WAIT", 20), _f("READ_GUARD_STALE", 120))

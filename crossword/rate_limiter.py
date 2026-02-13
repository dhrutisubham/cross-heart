"""
IP-based rate limiter — in-memory sliding-window counter.
==========================================================
Implemented as Starlette middleware so it runs *before* any
route handler and covers every endpoint uniformly.

Default limits (per IP):
  - /api/generate     :  5 req / 10 s   (expensive CPU work)
  - /api/games/*/verify: 10 req / 60 s  (brute-force guard)
  - everything else   : 30 req / 10 s   (general)

Returns 429 Too Many Requests with a Retry-After header.
"""

from __future__ import annotations

import time
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


@dataclass
class _RateRule:
    max_requests: int
    window_seconds: float


# ── Configurable per-route rules ─────────────────────────────────────
_RULES: list[tuple[str, _RateRule]] = [
    # Prefix match — first match wins
    ("/api/generate",        _RateRule(max_requests=5,  window_seconds=10)),
    ("/api/games/*/verify",  _RateRule(max_requests=10, window_seconds=60)),
    ("/api/games/*/complete", _RateRule(max_requests=10, window_seconds=60)),
    ("/api/games",           _RateRule(max_requests=30, window_seconds=10)),
    ("/api/",                _RateRule(max_requests=30, window_seconds=10)),
]

# Fallback for anything not matched above (static files, etc.)
_DEFAULT_RULE = _RateRule(max_requests=60, window_seconds=10)


def _match_rule(path: str) -> _RateRule:
    """Return the first rate rule whose pattern matches *path*."""
    for pattern, rule in _RULES:
        if "*" in pattern:
            # Simple wildcard: "/api/games/*/verify"
            # Split on '*' and check prefix + suffix
            parts = pattern.split("*", 1)
            if path.startswith(parts[0]) and path.endswith(parts[1]):
                return rule
        elif path.startswith(pattern):
            return rule
    return _DEFAULT_RULE


class _SlidingWindowCounter:
    """Per-IP sliding-window tracker.  Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key = (ip, rule_pattern) -> deque of timestamps
        self._windows: dict[str, deque[float]] = defaultdict(deque)

    def is_allowed(self, key: str, rule: _RateRule) -> tuple[bool, float]:
        """
        Returns ``(allowed, retry_after_seconds)``.
        """
        now = time.monotonic()
        cutoff = now - rule.window_seconds

        with self._lock:
            dq = self._windows[key]
            # Purge expired timestamps
            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= rule.max_requests:
                # Earliest expiry
                retry_after = dq[0] + rule.window_seconds - now
                return False, max(retry_after, 0.1)

            dq.append(now)
            return True, 0.0

    def cleanup_stale(self, max_age: float = 120.0) -> None:
        """Remove IP buckets that haven't been touched in *max_age* seconds."""
        now = time.monotonic()
        with self._lock:
            stale_keys = [
                k for k, dq in self._windows.items()
                if not dq or (now - dq[-1]) > max_age
            ]
            for k in stale_keys:
                del self._windows[k]


# Module-level singleton
_counter = _SlidingWindowCounter()


def _get_client_ip(request: Request) -> str:
    """Extract the real client IP, respecting X-Forwarded-For behind a proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Starlette middleware that enforces IP-based rate limits."""

    async def dispatch(self, request: Request, call_next: Callable):
        # Skip rate-limiting for static files
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        ip = _get_client_ip(request)
        rule = _match_rule(request.url.path)
        bucket_key = f"{ip}::{request.url.path}"

        allowed, retry_after = _counter.is_allowed(bucket_key, rule)

        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "status": "error",
                    "detail": "Too many requests. Please slow down.",
                },
                headers={"Retry-After": str(int(retry_after) + 1)},
            )

        response = await call_next(request)
        return response


# ── Periodic cleanup (called from app lifespan or background task) ───
def cleanup_rate_limiter() -> None:
    """Remove stale IP buckets to prevent unbounded memory growth."""
    _counter.cleanup_stale()

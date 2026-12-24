"""Sliding-window rate limiter.

In-process implementation (per API worker). For multi-replica deployments the
reverse proxy (nginx limit_req) provides the shared outer limit; see DEPLOYMENT.md.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_gc = time.monotonic()

    def hit(self, key: str, limit: int, window_seconds: float) -> tuple[bool, float]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            cutoff = now - window_seconds
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                return False, max(0.0, q[0] + window_seconds - now)
            q.append(now)
            if now - self._last_gc > 300:
                self._gc(now)
            return True, 0.0

    def _gc(self, now: float) -> None:
        stale = [k for k, q in self._hits.items() if not q or q[-1] < now - 3600]
        for k in stale:
            del self._hits[k]
        self._last_gc = now

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()

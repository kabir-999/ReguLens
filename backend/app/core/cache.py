"""Small in-process caches for data that rarely changes.

Nothing here is shared between users without the caller putting the tenant in the key, and nothing
replaces an authorization check: routes check access first, then consult the cache.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any


class LRUCache:
    """Bounded least-recently-used cache with an optional time-to-live and a byte budget."""

    def __init__(self, max_items: int = 256, ttl_seconds: float | None = None, max_bytes: int | None = None):
        self.max_items, self.ttl, self.max_bytes = max_items, ttl_seconds, max_bytes
        self._data: OrderedDict[Hashable, tuple[float, int, Any]] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Any | None:
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            stored, _size, value = hit
            if self.ttl is not None and time.monotonic() - stored > self.ttl:
                self._drop(key)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: Hashable, value: Any) -> None:
        size = len(value) if isinstance(value, bytes | bytearray) else 0
        if self.max_bytes is not None and size > self.max_bytes:
            return
        with self._lock:
            if key in self._data:
                self._drop(key)
            self._data[key] = (time.monotonic(), size, value)
            self._bytes += size
            while len(self._data) > self.max_items or (self.max_bytes is not None and self._bytes > self.max_bytes):
                self._drop(next(iter(self._data)))

    def get_or_set(self, key: Hashable, compute: Callable[[], Any]) -> Any:
        value = self.get(key)
        if value is None:
            value = compute()
            self.set(key, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._bytes = 0

    def _drop(self, key: Hashable) -> None:
        _stored, size, _value = self._data.pop(key)
        self._bytes -= size

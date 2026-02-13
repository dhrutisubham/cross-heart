"""
Size-bounded LRU cache with 256 MB default cap.
=================================================
Pure-Python, thread-safe, in-memory only.
Uses ``sys.getsizeof`` with recursive estimation for dicts/lists
to enforce a hard memory ceiling.  Evicts least-recently-used
entries when the cap would be exceeded.
"""

from __future__ import annotations

import sys
import threading
from collections import OrderedDict
from typing import Any, Optional

# ── Default 256 MB ───────────────────────────────────────────────────
DEFAULT_MAX_BYTES: int = 256 * 1024 * 1024  # 256 MB


def _deep_sizeof(obj: Any, _seen: set[int] | None = None) -> int:
    """Recursively estimate the memory footprint of *obj*."""
    if _seen is None:
        _seen = set()
    obj_id = id(obj)
    if obj_id in _seen:
        return 0
    _seen.add(obj_id)

    size = sys.getsizeof(obj)

    if isinstance(obj, dict):
        for k, v in obj.items():
            size += _deep_sizeof(k, _seen) + _deep_sizeof(v, _seen)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            size += _deep_sizeof(item, _seen)
    return size


class LRUCache:
    """
    Thread-safe LRU cache bounded by *max_bytes*.

    * ``get(key)``   — returns value or ``None``; promotes key to MRU.
    * ``put(key, value)`` — inserts/updates; evicts LRU entries as needed.
    * ``delete(key)`` — removes a single key.
    * ``clear()``    — wipes the entire cache.
    * ``stats()``    — returns current size, item count, and hit/miss counters.
    """

    def __init__(self, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        self._max_bytes = max_bytes
        self._store: OrderedDict[str, Any] = OrderedDict()
        self._sizes: dict[str, int] = {}  # key -> estimated byte size
        self._current_bytes: int = 0
        self._lock = threading.Lock()
        self._hits: int = 0
        self._misses: int = 0

    # ── public API ───────────────────────────────────────────────────
    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)  # mark as most-recently used
                self._hits += 1
                return self._store[key]
            self._misses += 1
            return None

    def put(self, key: str, value: Any) -> None:
        entry_size = _deep_sizeof(key) + _deep_sizeof(value)

        with self._lock:
            # If the key already exists, remove old size first
            if key in self._store:
                self._current_bytes -= self._sizes[key]
                del self._store[key]
                del self._sizes[key]

            # Evict LRU entries until there's room
            while self._store and self._current_bytes + entry_size > self._max_bytes:
                self._evict_one()

            # If a single entry is larger than the cap, don't cache it
            if entry_size > self._max_bytes:
                return

            self._store[key] = value
            self._sizes[key] = entry_size
            self._current_bytes += entry_size
            self._store.move_to_end(key)

    def delete(self, key: str) -> bool:
        """Remove *key* if present. Returns True if removed."""
        with self._lock:
            if key not in self._store:
                return False
            self._current_bytes -= self._sizes.pop(key)
            del self._store[key]
            return True

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._sizes.clear()
            self._current_bytes = 0

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "items": len(self._store),
                "current_bytes": self._current_bytes,
                "max_bytes": self._max_bytes,
                "utilisation_pct": round(
                    self._current_bytes / self._max_bytes * 100, 2
                )
                if self._max_bytes
                else 0,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate_pct": round(
                    self._hits / (self._hits + self._misses) * 100, 2
                )
                if (self._hits + self._misses)
                else 0,
            }

    # ── internals (caller must hold lock) ────────────────────────────
    def _evict_one(self) -> None:
        key, _ = self._store.popitem(last=False)  # pop LRU (oldest)
        self._current_bytes -= self._sizes.pop(key)


# ══════════════════════════════════════════════════════════════════════
#  Global singleton caches
# ══════════════════════════════════════════════════════════════════════
#  We maintain separate namespaces so game data and generator results
#  don't compete unfairly.  Total budget: 256 MB split as follows:
#    - game_cache:      64 MB  (small JSON blobs, high hit rate)
#    - generator_cache: 192 MB (larger layout payloads)
# ──────────────────────────────────────────────────────────────────────
game_cache = LRUCache(max_bytes=64 * 1024 * 1024)
generator_cache = LRUCache(max_bytes=192 * 1024 * 1024)

"""Thread-safe bounded content-addressed LRU cache for deterministic planning and comparisons."""

from collections import OrderedDict
from copy import deepcopy
from threading import RLock


class LRUCache:
    """Bounded thread-safe LRU cache keyed by immutable content digests (e.g., (catalog_version, request_sha256)).

    Returns defensive copies so callers cannot mutate cached outputs across concurrent requests.
    """

    def __init__(self, maxsize: int = 256):
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        self._maxsize = maxsize
        self._lock = RLock()
        self._items: OrderedDict = OrderedDict()
        self._hits = 0
        self._misses = 0

    def get(self, key):
        with self._lock:
            if key not in self._items:
                self._misses += 1
                return None
            self._items.move_to_end(key)
            self._hits += 1
            return deepcopy(self._items[key])

    def put(self, key, value) -> None:
        stored = deepcopy(value)
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
            self._items[key] = stored
            while len(self._items) > self._maxsize:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> dict:
        with self._lock:
            total = self._hits + self._misses
            return {
                "size": len(self._items),
                "maxsize": self._maxsize,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total, 4) if total else 0.0,
            }

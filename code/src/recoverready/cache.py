"""Thread-safe bounded content-addressed LRU cache with single-flight miss coalescing."""

from collections import OrderedDict
from copy import deepcopy
from threading import Lock, RLock


class LRUCache:
    """Bounded thread-safe LRU cache keyed by immutable content digests (e.g., (catalog_version, request_sha256)).

    Returns defensive copies so callers cannot mutate cached outputs across concurrent requests, and coalesces
    simultaneous misses for the same key via single-flight per-key locks so expensive work runs once.
    """

    def __init__(self, maxsize: int = 256):
        if maxsize <= 0:
            raise ValueError("maxsize must be positive")
        self._maxsize = maxsize
        self._lock = RLock()
        self._items: OrderedDict = OrderedDict()
        self._inflight: dict[object, tuple[Lock, int]] = {}
        self._hits = 0
        self._misses = 0
        self._coalesced = 0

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

    def get_or_compute(self, key, factory):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                self._hits += 1
                return deepcopy(self._items[key])
            entry = self._inflight.get(key)
            if entry is None:
                key_lock = Lock()
                self._inflight[key] = (key_lock, 1)
                waited = False
            else:
                key_lock, waiters = entry
                self._inflight[key] = (key_lock, waiters + 1)
                waited = True

        try:
            with key_lock:
                with self._lock:
                    if key in self._items:
                        self._items.move_to_end(key)
                        self._hits += 1
                        if waited:
                            self._coalesced += 1
                        return deepcopy(self._items[key])
                    self._misses += 1
                value = factory()
                self.put(key, value)
                return deepcopy(value)
        finally:
            with self._lock:
                cur = self._inflight.get(key)
                if cur is not None:
                    lock_obj, waiters = cur
                    if waiters <= 1:
                        del self._inflight[key]
                    else:
                        self._inflight[key] = (lock_obj, waiters - 1)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._hits = 0
            self._misses = 0
            self._coalesced = 0

    def stats(self) -> dict:
        with self._lock:
            total = self._hits + self._misses
            return {
                "size": len(self._items),
                "maxsize": self._maxsize,
                "hits": self._hits,
                "misses": self._misses,
                "coalesced": self._coalesced,
                "hit_rate": round(self._hits / total, 4) if total else 0.0,
            }

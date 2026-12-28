"""Per-process bounded cache of numeric scores, never source text or final results."""
import json
import math
from collections import OrderedDict
from hashlib import sha256
from threading import Lock


class BatchCache:
    def __init__(self, capacity=512):
        self.capacity = capacity
        self._items = OrderedDict()
        self._lock = Lock()
        # Run one CPU inference at a time. A hit only needs the short metadata lock.
        self._inference = Lock()
        self._generation = 0
        self._hits = self._misses = 0

    def clear(self, owner=None):
        with self._lock:
            self._generation += 1
            if owner is None:
                self._items.clear()
                self._hits = self._misses = 0
            else:
                for key in list(self._items):
                    if key[0] == owner:
                        del self._items[key]

    def info(self):
        with self._lock:
            return dict(hits=self._hits, misses=self._misses, size=len(self._items))

    def _lookup(self, key):
        if key is not None and key in self._items:
            self._hits += 1
            self._items.move_to_end(key)
            return self._items[key]

    def score(self, owner, question, texts, infer, *, cached):
        key = None
        if cached and owner is not None:
            # INT8 outputs may depend on batch composition and padding. Preserve order.
            payload = json.dumps([question, *texts], ensure_ascii=False).encode()
            key = (owner, sha256(payload).digest())
        with self._lock:
            generation = self._generation
            result = self._lookup(key)
            if result is not None:
                return result, True
        with self._inference:
            # A simultaneous request may have populated the batch while we waited.
            with self._lock:
                result = self._lookup(key)
                if result is not None:
                    return result, True
                self._misses += 1
            result = tuple(infer(question, texts))
            if len(result) != len(texts) or not all(math.isfinite(score) for score in result):
                raise ValueError("Invalid reranker output")
            with self._lock:
                if key is not None and generation == self._generation:
                    self._items[key] = result
                    if len(self._items) > self.capacity:
                        self._items.popitem(last=False)
            return result, False

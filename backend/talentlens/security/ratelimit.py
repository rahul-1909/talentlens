"""Fixed-window rate limiter for abuse-prone endpoints (login, uploads).

With a Redis client, every API replica shares the same counters, so running more replicas
doesn't multiply an attacker's attempts. Without one (tests, a single box), counters are
in-process.

If Redis fails, the limiter falls back to in-process counters instead of either blocking
every login (fail closed) or letting everything through (fail open): still limited per
replica while Redis recovers.
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("talentlens.ratelimit")


class RateLimiter:
    def __init__(self, limit: int, window_s: int, redis=None, prefix: str = "rl"):
        self.limit = limit
        self.window_s = window_s
        self.redis = redis
        self.prefix = prefix
        self._lock = threading.Lock()
        self._hits: dict[str, tuple[int, int]] = {}

    def hit(self, key: str) -> bool:
        """Count one attempt; return False if the caller is over the limit."""
        window = int(time.time()) // self.window_s
        if self.redis is not None:
            try:
                return self._hit_redis(key, window) <= self.limit
            except Exception as exc:  # any Redis/network error: degrade, don't fail
                log.warning("ratelimit_redis_unavailable", extra={"error": type(exc).__name__})
        return self._hit_local(key, window) <= self.limit

    def _hit_redis(self, key: str, window: int) -> int:
        rkey = f"{self.prefix}:{key}:{window}"
        pipe = self.redis.pipeline(transaction=True)  # INCR and EXPIRE together, atomically
        pipe.incr(rkey)
        pipe.expire(rkey, self.window_s * 2)
        count, _ = pipe.execute()
        return int(count)

    def _hit_local(self, key: str, window: int) -> int:
        with self._lock:
            w, count = self._hits.get(key, (window, 0))
            count = count + 1 if w == window else 1
            self._hits[key] = (window, count)
            if len(self._hits) > 50_000:  # bound memory under a flood of distinct keys
                self._hits = {k: v for k, v in self._hits.items() if v[0] == window}
            return count

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
        if self.redis is not None:
            try:
                for k in self.redis.scan_iter(f"{self.prefix}:*"):
                    self.redis.delete(k)
            except Exception:  # noqa: S110 - best effort, used by tests and ops tooling
                pass

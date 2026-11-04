"""Token-bucket rate limiting that answers 429 with a Retry-After header."""

import math
import threading
import time
from collections.abc import Callable

from fastapi import HTTPException, Request, status


class TokenBucket:
    """One bucket per key. Holds up to `burst` tokens, refilled at `per_minute / 60` per second."""

    def __init__(
        self,
        per_minute: int,
        burst: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._rate = per_minute / 60.0
        self._capacity = float(burst or per_minute)
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_seen)

    def acquire(self, key: str) -> float:
        """Take one token. Returns 0.0 if allowed, else seconds until one is available."""
        with self._lock:
            now = self._clock()
            tokens, last = self._state.get(key, (self._capacity, now))
            tokens = min(self._capacity, tokens + (now - last) * self._rate)
            if tokens >= 1.0:
                self._state[key] = (tokens - 1.0, now)
                return 0.0
            self._state[key] = (tokens, now)
            return (1.0 - tokens) / self._rate


def enforce_rate_limit(request: Request) -> None:
    """Dependency. Runs after authentication, so unauthenticated calls use no budget."""
    limiter: TokenBucket | None = request.app.state.limiter
    if limiter is None:
        return
    token = request.headers.get("Authorization", "")
    wait = limiter.acquire(token)
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )

"""Per-caller rate limits for the expensive endpoints (search, Ask, webhooks).

A token bucket per caller: it holds up to one minute's worth of requests and
refills continuously, so a burst of typing or paging is fine and only a steady
flood is slowed down. In memory, per process: limits reset on restart.
"""

import threading
import time
from collections.abc import Callable

from starlette.requests import Request

from findling.api.errors import ApiError, Code

#: Forget callers idle this long once the table grows past MAX_CALLERS.
IDLE_SECONDS = 600.0
MAX_CALLERS = 10_000


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last seen)

    def wait(self, key: str, per_minute: int) -> float:
        """Take one request for ``key``: 0 if allowed, else seconds until it would be.

        ``per_minute`` 0 means no limit.
        """
        if per_minute <= 0:
            return 0.0
        rate = per_minute / 60.0
        now = self._clock()
        with self._lock:
            tokens, seen = self._buckets.get(key, (float(per_minute), now))
            tokens = min(float(per_minute), tokens + (now - seen) * rate)
            if tokens < 1.0:
                self._buckets[key] = (tokens, now)
                return (1.0 - tokens) / rate
            self._buckets[key] = (tokens - 1.0, now)
            if len(self._buckets) > MAX_CALLERS:
                self._forget_idle(now)
            return 0.0

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, (_, seen) in self._buckets.items() if now - seen > IDLE_SECONDS]:
            del self._buckets[key]


def caller(request: Request) -> str:
    """Who to count a request against: the signed-in user, else the client address."""
    principal = getattr(request.state, "principal", None)
    if principal is not None and principal.via != "open":
        return f"user:{principal.user.id}"
    client = getattr(request.state, "client", None)
    address = client.address if client is not None else None
    if address is None and request.client is not None:
        address = request.client.host
    return f"ip:{address or 'unknown'}"


def enforce(limiter: RateLimiter, bucket: str, request: Request, per_minute: int) -> None:
    """Raise 429 ``too_many_requests`` with Retry-After if the caller is over the limit."""
    wait = limiter.wait(f"{bucket}:{caller(request)}", per_minute)
    if wait > 0:
        raise ApiError(
            429,
            Code.TOO_MANY_REQUESTS,
            "Too many requests; try again shortly.",
            headers={"Retry-After": str(int(wait) + 1)},
        )

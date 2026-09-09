"""In-process fixed-window rate limiting.

Deliberately simple and deliberately per-process: a shared limiter would need Redis, which
is out of scope. This is enough to blunt credential stuffing and runaway clients on a
single-instance deployment; behind multiple replicas the effective limit multiplies by the
replica count, which is documented rather than hidden.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from app.core.config import settings


class FixedWindowRateLimiter:
    """Counts hits per key within a sliding window of ``window_seconds``."""

    def __init__(self, *, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, now: float | None = None) -> tuple[bool, int, int]:
        """Record a hit. Returns ``(allowed, remaining, retry_after_seconds)``."""
        moment = now if now is not None else time.monotonic()
        window = self._hits[key]

        cutoff = moment - self.window_seconds
        while window and window[0] <= cutoff:
            window.popleft()

        if len(window) >= self.limit:
            retry_after = max(1, int(window[0] + self.window_seconds - moment) + 1)
            return False, 0, retry_after

        window.append(moment)
        return True, max(0, self.limit - len(window)), 0

    def reset(self) -> None:
        self._hits.clear()


#: Tighter bucket for credential endpoints, looser one for everything else.
auth_limiter = FixedWindowRateLimiter(
    limit=settings.RATE_LIMIT_AUTH_REQUESTS,
    window_seconds=settings.RATE_LIMIT_AUTH_WINDOW_SECONDS,
)
general_limiter = FixedWindowRateLimiter(
    limit=settings.RATE_LIMIT_REQUESTS,
    window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
)

#: Paths that get the stricter bucket. Account-lifecycle endpoints that email a token
#: (or would reveal account existence through response timing/volume if left unlimited)
#: share this bucket rather than getting a limiter of their own — see docs/security.md's
#: "Known limitation" note, which applies identically here.
AUTH_PATHS: tuple[str, ...] = (
    "/auth/login",
    "/auth/register",
    "/auth/refresh",
    "/auth/password-reset/request",
    "/auth/password-reset/confirm",
    "/auth/email-verification/verify",
    "/auth/email-verification/resend",
)


def limiter_for(path: str) -> FixedWindowRateLimiter:
    if any(path.endswith(suffix) for suffix in AUTH_PATHS):
        return auth_limiter
    return general_limiter


def reset_all() -> None:
    """Test helper — clears both buckets."""
    auth_limiter.reset()
    general_limiter.reset()

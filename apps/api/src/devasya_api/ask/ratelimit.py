"""Fixed-window per-user rate limit on Redis."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError

from devasya_api.core.errors import AppError

WINDOW_SECONDS = 60


class RateLimitedError(AppError):
    code = "rate_limited"
    status_code = 429

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            "Too many questions. Try again shortly.", headers={"Retry-After": str(retry_after)}
        )


class RateLimitUnavailableError(AppError):
    code = "rate_limit_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("Rate limiting is temporarily unavailable.")


class FixedWindowRateLimiter:
    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def check(self, user_id: UUID, limit: int, *, now: float | None = None) -> None:
        """Count one request; raise when the user exceeded ``limit`` in this minute."""
        moment = time.time() if now is None else now
        window = int(moment // WINDOW_SECONDS)
        key = f"devasya:ask:rl:{user_id}:{window}"
        try:
            count = await self._redis.incr(key)
            await self._redis.expire(key, WINDOW_SECONDS + 5)
        except (RedisError, OSError, TimeoutError):
            raise RateLimitUnavailableError from None
        if count > limit:
            retry_after = max(1, int((window + 1) * WINDOW_SECONDS - moment) + 1)
            raise RateLimitedError(retry_after)

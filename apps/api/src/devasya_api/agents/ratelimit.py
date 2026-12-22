"""Fixed-window per-user rate limit for creating agent runs (Redis, like ``ask/ratelimit``)."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError

from devasya_api.ask.ratelimit import WINDOW_SECONDS, RateLimitUnavailableError
from devasya_api.core.errors import AppError


class AgentRateLimitedError(AppError):
    code = "rate_limited"
    status_code = 429

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            "Too many agent runs. Try again shortly.", headers={"Retry-After": str(retry_after)}
        )


class AgentRateLimiter:
    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def check(self, user_id: UUID, limit: int, *, now: float | None = None) -> None:
        moment = time.time() if now is None else now
        window = int(moment // WINDOW_SECONDS)
        key = f"devasya:agent:rl:{user_id}:{window}"
        try:
            count = await self._redis.incr(key)
            await self._redis.expire(key, WINDOW_SECONDS + 5)
        except (RedisError, OSError, TimeoutError):
            raise RateLimitUnavailableError from None
        if count > limit:
            raise AgentRateLimitedError(max(1, int((window + 1) * WINDOW_SECONDS - moment) + 1))

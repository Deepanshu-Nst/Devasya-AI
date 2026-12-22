"""Fixed-window limiter with a fake Redis."""

from __future__ import annotations

from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from devasya_api.ask.ratelimit import (
    FixedWindowRateLimiter,
    RateLimitedError,
    RateLimitUnavailableError,
)


class FakeRedis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.ttls: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]

    async def expire(self, name: str, time: int) -> bool:
        self.ttls[name] = time
        return True


class DownRedis:
    async def incr(self, name: str) -> int:
        raise RedisConnectionError("down")

    async def expire(self, name: str, time: int) -> bool:
        raise RedisConnectionError("down")


async def test_allows_up_to_limit_then_429_with_retry_after() -> None:
    redis = FakeRedis()
    limiter = FixedWindowRateLimiter(redis)
    user = uuid4()
    for _ in range(3):
        await limiter.check(user, 3, now=600.0)
    with pytest.raises(RateLimitedError) as info:
        await limiter.check(user, 3, now=630.0)
    assert info.value.status_code == 429
    assert info.value.code == "rate_limited"
    assert info.value.headers == {"Retry-After": "31"}
    assert all(ttl > 60 for ttl in redis.ttls.values())


async def test_new_window_and_other_users_are_independent() -> None:
    limiter = FixedWindowRateLimiter(FakeRedis())
    user, other = uuid4(), uuid4()
    await limiter.check(user, 1, now=0.0)
    await limiter.check(other, 1, now=0.0)
    await limiter.check(user, 1, now=60.0)
    with pytest.raises(RateLimitedError):
        await limiter.check(user, 1, now=61.0)


async def test_redis_failure_is_503() -> None:
    with pytest.raises(RateLimitUnavailableError) as info:
        await FixedWindowRateLimiter(DownRedis()).check(uuid4(), 5)
    assert info.value.status_code == 503
    assert info.value.code == "rate_limit_unavailable"

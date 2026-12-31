"""Session caps (per user and global) and the session-creation rate limit, on Redis."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError

from devasya_api.core.errors import AppError

GLOBAL_KEY = "devasya:voice:sessions"
USER_KEY = "devasya:voice:sessions:user:"
RATE_KEY = "devasya:voice:rl:"

# Atomically drop expired slots, check both caps, then claim a slot. Returns 1 / 0 (user cap)
# / -1 (global cap).
_ACQUIRE = """
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
if redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[3]) then return 0 end
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[4]) then return -1 end
redis.call('ZADD', KEYS[1], ARGV[2], ARGV[5])
redis.call('ZADD', KEYS[2], ARGV[2], ARGV[5])
redis.call('EXPIRE', KEYS[2], ARGV[6])
return 1
"""


class TooManySessionsError(AppError):
    code = "too_many_sessions"
    status_code = 429

    def __init__(self) -> None:
        super().__init__("Too many active voice sessions. End one and try again.")


class VoiceRateLimitedError(AppError):
    code = "rate_limited"
    status_code = 429

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            "Too many voice sessions started. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )


class VoiceBackendUnavailableError(AppError):
    code = "voice_unavailable"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("Voice is temporarily unavailable.")


class SessionSlots:
    """Session slots expire on their own (``lifetime`` seconds) so a crash never leaks one."""

    def __init__(self, redis: Any, per_user: int, total: int) -> None:
        self._redis = redis
        self._per_user = per_user
        self._total = total

    async def acquire(self, user_id: UUID, session_id: UUID, lifetime_seconds: int) -> None:
        now = time.time()
        try:
            result = await self._redis.eval(
                _ACQUIRE,
                2,
                GLOBAL_KEY,
                f"{USER_KEY}{user_id}",
                now,
                now + lifetime_seconds,
                self._per_user,
                self._total,
                str(session_id),
                lifetime_seconds + 60,
            )
        except (RedisError, OSError, TimeoutError):
            raise VoiceBackendUnavailableError from None
        if int(result) != 1:
            raise TooManySessionsError

    async def extend(self, user_id: UUID, session_id: UUID, lifetime_seconds: int) -> None:
        """Push an existing slot's expiry out (never creates one); best effort."""
        until = time.time() + lifetime_seconds
        try:
            await self._redis.zadd(GLOBAL_KEY, {str(session_id): until}, xx=True)
            await self._redis.zadd(f"{USER_KEY}{user_id}", {str(session_id): until}, xx=True)
            await self._redis.expire(f"{USER_KEY}{user_id}", lifetime_seconds + 60)
        except (RedisError, OSError, TimeoutError):
            return

    async def release(self, user_id: UUID, session_id: UUID) -> None:
        try:
            await self._redis.zrem(GLOBAL_KEY, str(session_id))
            await self._redis.zrem(f"{USER_KEY}{user_id}", str(session_id))
        except (RedisError, OSError, TimeoutError):
            return  # the slot expires on its own


async def check_session_rate(redis: Any, user_id: UUID, limit: int) -> None:
    window = int(time.time() // 60)
    key = f"{RATE_KEY}{user_id}:{window}"
    try:
        count = await redis.incr(key)
        await redis.expire(key, 65)
    except (RedisError, OSError, TimeoutError):
        raise VoiceBackendUnavailableError from None
    if count > limit:
        raise VoiceRateLimitedError(max(1, (window + 1) * 60 - int(time.time())))

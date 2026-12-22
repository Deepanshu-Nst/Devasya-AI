from __future__ import annotations

import pytest

from devasya_api.auth.errors import JwksUnavailableError
from devasya_api.auth.jwks import JwksCache
from tests.unit.jwt_support import JwksServer, make_ec_key


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _cache(server: JwksServer, clock: Clock, ttl: float = 600) -> JwksCache:
    return JwksCache(server, ttl_seconds=ttl, min_refresh_interval_seconds=30, clock=clock)


async def test_known_kid_is_cached() -> None:
    key = make_ec_key()
    server, clock = JwksServer([key]), Clock()
    cache = _cache(server, clock)
    assert (await cache.get_key(key.kid)) is not None
    assert (await cache.get_key(key.kid)) is not None
    assert server.calls == 1


async def test_unknown_kid_refreshes_once_and_is_rate_limited() -> None:
    key = make_ec_key()
    server, clock = JwksServer([key]), Clock()
    cache = _cache(server, clock)
    await cache.get_key(key.kid)
    assert await cache.get_key("nope") is None  # inside 30 s of the load: no refetch
    assert server.calls == 1
    clock.now += 31
    assert await cache.get_key("nope") is None  # refresh
    assert await cache.get_key("nope") is None  # rate limited
    assert server.calls == 2
    clock.now += 31
    assert await cache.get_key("nope") is None
    assert server.calls == 3


async def test_rotation_picks_up_new_key() -> None:
    old, new = make_ec_key(), make_ec_key()
    server, clock = JwksServer([old]), Clock()
    cache = _cache(server, clock)
    await cache.get_key(old.kid)
    server.keys = [old, new]
    clock.now += 31
    assert await cache.get_key(new.kid) is not None


async def test_ttl_expiry_refetches() -> None:
    key = make_ec_key()
    server, clock = JwksServer([key]), Clock()
    cache = _cache(server, clock, ttl=60)
    await cache.get_key(key.kid)
    clock.now += 61
    await cache.get_key(key.kid)
    assert server.calls == 2


async def test_outage_with_empty_cache_fails_closed() -> None:
    server, clock = JwksServer([make_ec_key()], fail=True), Clock()
    cache = _cache(server, clock)
    with pytest.raises(JwksUnavailableError):
        await cache.get_key("any")
    with pytest.raises(JwksUnavailableError):  # inside the rate-limit window: no new fetch
        await cache.get_key("any")
    assert server.calls == 1


async def test_outage_after_ttl_drops_stale_keys() -> None:
    key = make_ec_key()
    server, clock = JwksServer([key]), Clock()
    cache = _cache(server, clock, ttl=60)
    await cache.get_key(key.kid)
    server.fail = True
    clock.now += 61
    with pytest.raises(JwksUnavailableError):
        await cache.get_key(key.kid)


async def test_failed_refresh_for_unknown_kid_keeps_fresh_cache() -> None:
    key = make_ec_key()
    server, clock = JwksServer([key]), Clock()
    cache = _cache(server, clock)
    await cache.get_key(key.kid)
    server.fail = True
    clock.now += 31
    assert await cache.get_key("other") is None
    assert await cache.get_key(key.kid) is not None


async def test_malformed_document_fails_closed() -> None:
    async def bad() -> dict[str, object]:
        return {"keys": "nope"}

    cache = JwksCache(bad, ttl_seconds=60)
    with pytest.raises(JwksUnavailableError):
        await cache.get_key("x")

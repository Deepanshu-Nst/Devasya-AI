"""JWKS cache with TTL, rate-limited refresh on unknown ``kid`` and an injectable fetcher."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

from devasya_api.auth.errors import JwksUnavailableError

logger = logging.getLogger(__name__)

JwksFetcher = Callable[[], Awaitable[Mapping[str, Any]]]

_MAX_JWKS_BYTES = 256 * 1024


def make_http_fetcher(url: str, timeout_seconds: float, *, allow_http: bool) -> JwksFetcher:
    """Fetcher that runs a blocking, size-limited GET in a worker thread."""
    scheme = urlsplit(url).scheme
    if scheme != "https" and not (allow_http and scheme == "http"):
        raise ValueError("JWKS URL must be https")

    def _fetch() -> Mapping[str, Any]:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})  # noqa: S310
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
            body = response.read(_MAX_JWKS_BYTES + 1)
        if len(body) > _MAX_JWKS_BYTES:
            raise ValueError("JWKS response too large")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise TypeError("JWKS must be an object")
        return data

    async def fetch() -> Mapping[str, Any]:
        return await asyncio.wait_for(asyncio.to_thread(_fetch), timeout_seconds + 1)

    return fetch


class JwksCache:
    """Caches signing keys by ``kid``.

    * Fresh cache + known kid: no network.
    * Unknown kid: one refresh, at most once per ``min_refresh_interval`` (key rotation).
    * Stale or empty cache: refresh; if that fails the keys are dropped and the lookup
      raises :class:`JwksUnavailableError` (fail closed, never accept unverified tokens).
    """

    def __init__(
        self,
        fetcher: JwksFetcher,
        *,
        ttl_seconds: float,
        min_refresh_interval_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetcher = fetcher
        self._ttl = ttl_seconds
        self._min_interval = min_refresh_interval_seconds
        self._clock = clock
        self._keys: dict[str, Mapping[str, Any]] | None = None
        self._fetched_at = 0.0
        self._last_attempt: float | None = None
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str) -> Mapping[str, Any] | None:
        """Return the JWK for ``kid`` or None if the issuer does not publish it."""
        async with self._lock:
            now = self._clock()
            fresh = self._keys is not None and now - self._fetched_at < self._ttl
            if fresh and self._keys is not None:
                if kid in self._keys:
                    return self._keys[kid]
                if self._may_attempt(now):
                    try:
                        await self._refresh(now)
                    except JwksUnavailableError:
                        return None
                return self._keys.get(kid) if self._keys else None
            if not self._may_attempt(now):
                self._keys = None
                raise JwksUnavailableError
            try:
                await self._refresh(now)
            except JwksUnavailableError:
                self._keys = None
                raise
            return self._keys.get(kid) if self._keys else None

    def _may_attempt(self, now: float) -> bool:
        return self._last_attempt is None or now - self._last_attempt >= self._min_interval

    async def _refresh(self, now: float) -> None:
        self._last_attempt = now
        try:
            document = await self._fetcher()
            keys = _index_keys(document)
        except Exception as exc:
            logger.warning("jwks_fetch_failed", extra={"error_type": type(exc).__name__})
            raise JwksUnavailableError from exc
        self._keys = keys
        self._fetched_at = now


def _index_keys(document: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    raw = document.get("keys")
    if not isinstance(raw, list):
        raise TypeError("JWKS has no keys list")
    indexed: dict[str, Mapping[str, Any]] = {}
    for jwk in raw:
        if not isinstance(jwk, dict):
            continue
        kid = jwk.get("kid")
        if isinstance(kid, str) and kid and jwk.get("use", "sig") == "sig":
            indexed[kid] = jwk
    return indexed

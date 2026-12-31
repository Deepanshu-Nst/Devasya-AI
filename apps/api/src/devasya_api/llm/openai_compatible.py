"""OpenAI-compatible chat completions client over httpx (OpenAI, Groq, Gemini, local mocks).

* Non-streaming: ``complete``. Streaming: ``stream`` parses ``data:`` SSE chunks.
* Retries with exponential backoff on 429, 5xx and connection errors, honouring a numeric
  ``Retry-After`` up to 30 s (longer hints fail fast). A stream is never
  retried once its first byte has been delivered.
* The API key travels only in the ``Authorization`` header. Errors raised from here carry
  fixed messages: provider response bodies and request content are never logged or echoed.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from typing import Any

import httpx
from pydantic import SecretStr

from devasya_api.llm.errors import (
    LLMEmptyResponseError,
    LLMError,
    LLMRateLimitedError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from devasya_api.llm.protocols import ChatMessage, TokenUsage

logger = logging.getLogger("devasya_api.llm")

_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_BACKOFF_SECONDS = 8.0
# Upper bound for a provider's Retry-After (429/503). Longer waits fail fast instead.
_MAX_RETRY_AFTER_SECONDS = 30.0


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from a numeric ``Retry-After`` header, or None (HTTP dates are ignored)."""
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


class OpenAICompatibleProvider:
    """Implements :class:`devasya_api.llm.protocols.LLMProvider`."""

    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: SecretStr | None,
        temperature: float = 0.1,
        max_tokens: int = 800,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        response_hook: Callable[[httpx.Response], None] | None = None,
    ) -> None:
        self.name = name
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._transport = transport
        self._sleep = sleep
        # Optional observer of every HTTP response (status and headers; evaluations record
        # rate-limit headers with it). Never given the request, so never the API key.
        self.response_hook = response_hook
        # Ask streaming servers for a final usage chunk; dropped if a server rejects it.
        self._stream_usage = True
        # Sent only when set (Ask "deep" mode on providers known to accept it).
        self._reasoning_effort: str | None = None

    def with_limits(
        self, *, temperature: float, max_tokens: int, timeout_seconds: float, max_retries: int
    ) -> OpenAICompatibleProvider:
        """A copy for small side requests (conversation titles): same endpoint and key."""
        return OpenAICompatibleProvider(
            name=self.name,
            base_url=self._url.removesuffix("/chat/completions"),
            api_key=self._api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            backoff_seconds=self._backoff,
            transport=self._transport,
            sleep=self._sleep,
        )

    def with_options(
        self, *, reasoning_effort: str | None = None, max_tokens: int | None = None
    ) -> OpenAICompatibleProvider:
        """A copy for one Ask mode: optional ``reasoning_effort`` and output limit."""
        copy = OpenAICompatibleProvider(
            name=self.name,
            base_url=self._url.removesuffix("/chat/completions"),
            api_key=self._api_key,
            temperature=self._temperature,
            max_tokens=max_tokens if max_tokens is not None else self._max_tokens,
            timeout_seconds=self._timeout,
            max_retries=self._max_retries,
            backoff_seconds=self._backoff,
            transport=self._transport,
            sleep=self._sleep,
            response_hook=self.response_hook,
        )
        copy._reasoning_effort = reasoning_effort
        copy._stream_usage = self._stream_usage
        return copy

    def __repr__(self) -> str:  # never include the key
        return f"OpenAICompatibleProvider(name={self.name!r})"

    # ------------------------------------------------------------------ request building
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key.get_secret_value()}"
        return headers

    def _payload(
        self, messages: Sequence[ChatMessage], model: str, *, stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump() for m in messages],
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
            "stream": stream,
        }
        if stream and self._stream_usage:
            payload["stream_options"] = {"include_usage": True}
        if self._reasoning_effort is not None:
            payload["reasoning_effort"] = self._reasoning_effort
        return payload

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport, timeout=httpx.Timeout(self._timeout), trust_env=False
        )

    async def _wait(self, attempt: int, retry_after: float | None = None) -> None:
        delay = min(self._backoff * (2**attempt), _MAX_BACKOFF_SECONDS)
        if retry_after is not None:
            delay = max(delay, min(retry_after, _MAX_RETRY_AFTER_SECONDS))
        await self._sleep(delay)

    @staticmethod
    def _status_error(status: int) -> LLMError:
        error: LLMError
        if status == 429:
            error = LLMRateLimitedError()
        elif status == 408 or status == 504:
            error = LLMTimeoutError()
        else:
            error = LLMUnavailableError()
        error.provider_status = status
        return error

    # ------------------------------------------------------------------ non-streaming
    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        return (await self.complete_with_usage(messages, model=model))[0]

    async def complete_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> tuple[str, TokenUsage | None]:
        payload = self._payload(messages, model, stream=False)
        async with self._client() as client:
            for attempt in range(self._max_retries + 1):
                last = attempt == self._max_retries
                wait_hint: float | None = None
                try:
                    response = await client.post(self._url, json=payload, headers=self._headers())
                except httpx.TimeoutException:
                    error: LLMError = LLMTimeoutError()
                except httpx.HTTPError:
                    error = LLMUnavailableError()
                else:
                    self._observe(response)
                    if response.status_code == 200:
                        return self._parse_completion(response)
                    error = self._status_error(response.status_code)
                    if response.status_code not in _RETRY_STATUSES:
                        self._log_failure(error, attempt)
                        raise error
                    wait_hint = _retry_after(response)
                self._log_failure(error, attempt)
                if last or (wait_hint is not None and wait_hint > _MAX_RETRY_AFTER_SECONDS):
                    raise error
                await self._wait(attempt, wait_hint)
        raise LLMUnavailableError  # pragma: no cover - loop always returns or raises

    @staticmethod
    def _parse_completion(response: httpx.Response) -> tuple[str, TokenUsage | None]:
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMUnavailableError from None
        if not isinstance(content, str) or not content.strip():
            raise LLMEmptyResponseError
        return content, _usage(body.get("usage") if isinstance(body, dict) else None)

    # ------------------------------------------------------------------ streaming
    async def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]:
        async for item in self.stream_with_usage(messages, model=model):
            if isinstance(item, str):
                yield item

    async def stream_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> AsyncIterator[str | TokenUsage]:
        payload = self._payload(messages, model, stream=True)
        headers = {**self._headers(), "Accept": "text/event-stream"}
        async with self._client() as client:
            for attempt in range(self._max_retries + 1):
                last = attempt == self._max_retries
                stream_hint: float | None = None
                try:
                    async with client.stream(
                        "POST", self._url, json=payload, headers=headers
                    ) as response:
                        self._observe(response)
                        if response.status_code != 200:
                            await response.aread()
                            if response.status_code == 400 and self._stream_usage:
                                # Some servers reject stream_options: retry once without it.
                                self._stream_usage = False
                                async for item in self.stream_with_usage(messages, model=model):
                                    yield item
                                return
                            error = self._status_error(response.status_code)
                            if response.status_code not in _RETRY_STATUSES:
                                self._log_failure(error, attempt)
                                raise error
                            stream_hint = _retry_after(response)
                        else:
                            async for text in self._deltas(response):
                                yield text
                            return
                except httpx.TimeoutException:
                    error = LLMTimeoutError()
                except httpx.HTTPError:
                    error = LLMUnavailableError()
                except _StreamStartedError as started:
                    # Output was already delivered: retrying would duplicate text.
                    raise started.error from None
                self._log_failure(error, attempt)
                if last or (stream_hint is not None and stream_hint > _MAX_RETRY_AFTER_SECONDS):
                    raise error
                await self._wait(attempt, stream_hint)

    async def _deltas(self, response: httpx.Response) -> AsyncIterator[str | TokenUsage]:
        delivered = False
        try:
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                item = _parse_chunk(data)
                if isinstance(item, TokenUsage):
                    yield item
                elif item:
                    delivered = True
                    yield item
        except httpx.TimeoutException:
            if delivered:
                raise _StreamStartedError(LLMTimeoutError()) from None
            raise
        except httpx.HTTPError:
            if delivered:
                raise _StreamStartedError(LLMUnavailableError()) from None
            raise

    def _observe(self, response: httpx.Response) -> None:
        if self.response_hook is None:
            return
        try:
            self.response_hook(response)
        except Exception:  # noqa: BLE001 - an observer must never break generation
            logger.warning("llm response hook failed")

    def _log_failure(self, error: LLMError, attempt: int) -> None:
        logger.warning(
            "llm request failed",
            extra={"provider": self.name, "code": error.code, "attempt": attempt + 1},
        )


class _StreamStartedError(Exception):
    """Internal: a transport error after output started (never retried)."""

    def __init__(self, error: LLMError) -> None:
        super().__init__()
        self.error = error


def _usage(raw: object) -> TokenUsage | None:
    if not isinstance(raw, dict):
        return None
    prompt, completion = raw.get("prompt_tokens"), raw.get("completion_tokens")
    if not isinstance(prompt, int) or not isinstance(completion, int):
        return None
    return TokenUsage(prompt_tokens=prompt, completion_tokens=completion)


def _parse_chunk(data: str) -> str | TokenUsage:
    """Delta text of one stream chunk, or the usage of the final chunk (``""`` if neither)."""
    try:
        body = json.loads(data)
        choices = body.get("choices") or []
    except (ValueError, AttributeError):
        raise LLMUnavailableError from None
    if not choices:
        return _usage(body.get("usage")) or ""
    content = (choices[0].get("delta") or {}).get("content")
    return content if isinstance(content, str) else ""

"""OpenAI-compatible provider over httpx.MockTransport: streaming, retries, errors, secrecy."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.llm.errors import (
    LLMEmptyResponseError,
    LLMRateLimitedError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from devasya_api.llm.factory import build_llm_provider, resolve_base_url
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import ChatMessage, TokenUsage

KEY = "sk-test-secret-value-123"
MESSAGES = [ChatMessage(role="system", content="sys"), ChatMessage(role="user", content="hi")]


def _provider(
    handler: Callable[[httpx.Request], httpx.Response], *, retries: int = 2
) -> tuple[OpenAICompatibleProvider, list[float]]:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    provider = OpenAICompatibleProvider(
        name="openai_compatible",
        base_url="http://llm.test/v1/",
        api_key=SecretStr(KEY),
        max_retries=retries,
        transport=httpx.MockTransport(handler),
        sleep=sleep,
    )
    return provider, sleeps


def _sse(*chunks: str, done: bool = True) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


async def _collect(provider: OpenAICompatibleProvider) -> str:
    return "".join([c async for c in provider.stream(MESSAGES, model="m")])


async def test_complete_returns_content_and_sends_key_and_payload() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "answer"}}]})

    provider, _ = _provider(handler)
    assert await provider.complete(MESSAGES, model="m1") == "answer"
    request = seen[0]
    assert str(request.url) == "http://llm.test/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["model"] == "m1"
    assert body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "sys"}


async def test_stream_parses_chunks_ignores_noise() -> None:
    body = (
        b": keepalive\n\n"
        + _sse("Hel", "lo", done=False)
        + b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
        + b'data: {"choices":[]}\n\n'
        + _sse(" world")
    )
    provider, _ = _provider(lambda r: httpx.Response(200, content=body))
    assert await _collect(provider) == "Hello world"


async def test_retries_on_429_and_5xx_then_succeeds_with_backoff() -> None:
    codes = iter([429, 503])

    def handler(request: httpx.Request) -> httpx.Response:
        code = next(codes, 200)
        if code != 200:
            return httpx.Response(code, text="provider body secret-detail")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    provider, sleeps = _provider(handler)
    assert await provider.complete(MESSAGES, model="m") == "ok"
    assert sleeps == [0.5, 1.0]


async def test_retry_after_is_honoured_and_bounded() -> None:
    hints = iter(["7", "not-a-number"])

    def handler(request: httpx.Request) -> httpx.Response:
        hint = next(hints, None)
        if hint is not None:
            return httpx.Response(429, headers={"retry-after": hint})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    provider, sleeps = _provider(handler)
    assert await provider.complete(MESSAGES, model="m") == "ok"
    assert sleeps == [7.0, 1.0]  # numeric hint wins over the 0.5 s backoff; junk is ignored


async def test_retry_after_beyond_the_bound_fails_fast() -> None:
    provider, sleeps = _provider(lambda r: httpx.Response(429, headers={"retry-after": "120"}))
    with pytest.raises(LLMRateLimitedError):
        await provider.complete(MESSAGES, model="m")
    assert sleeps == []


async def test_stream_honours_retry_after() -> None:
    hints = iter(["3"])

    def handler(request: httpx.Request) -> httpx.Response:
        if next(hints, None) is not None:
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(200, content=_sse("hi"))

    provider, sleeps = _provider(handler)
    assert await _collect(provider) == "hi"
    assert sleeps == [3.0]


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, LLMRateLimitedError), (500, LLMUnavailableError), (504, LLMTimeoutError)],
)
async def test_gives_up_after_retries_with_safe_error(status: int, error: type[Exception]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, text="provider said: secret-detail")

    provider, _ = _provider(handler, retries=2)
    with pytest.raises(error) as info:
        await provider.complete(MESSAGES, model="m")
    assert calls == 3
    assert "secret-detail" not in str(info.value)


async def test_client_errors_are_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, text="bad key sk-live")

    provider, _ = _provider(handler)
    with pytest.raises(LLMUnavailableError) as info:
        await provider.complete(MESSAGES, model="m")
    assert calls == 1
    assert "sk-live" not in str(info.value)


async def test_timeout_and_connect_errors_map_and_retry() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("boom", request=request)
        raise httpx.ReadTimeout("slow", request=request)

    provider, _ = _provider(handler)
    with pytest.raises(LLMTimeoutError):
        await provider.complete(MESSAGES, model="m")
    assert attempts == 3


async def test_empty_and_malformed_completions() -> None:
    provider, _ = _provider(
        lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "  "}}]})
    )
    with pytest.raises(LLMEmptyResponseError):
        await provider.complete(MESSAGES, model="m")
    provider, _ = _provider(lambda r: httpx.Response(200, json={"unexpected": True}))
    with pytest.raises(LLMUnavailableError):
        await provider.complete(MESSAGES, model="m")


async def test_stream_retries_before_first_byte_only() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503)
        return httpx.Response(200, content=_sse("a", "b"))

    provider, sleeps = _provider(handler)
    assert await _collect(provider) == "ab"
    assert attempts == 2
    assert len(sleeps) == 1


async def test_stream_error_after_output_is_not_retried() -> None:
    attempts = 0

    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            yield _sse("partial", done=False)
            raise httpx.ReadError("connection reset")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, stream=Broken())

    provider, _ = _provider(handler)
    received: list[str] = []

    async def consume() -> None:
        async for chunk in provider.stream(MESSAGES, model="m"):
            received.append(chunk)

    with pytest.raises(LLMUnavailableError):
        await consume()
    assert received == ["partial"]
    assert attempts == 1


async def test_stream_http_error_status_is_mapped() -> None:
    provider, _ = _provider(lambda r: httpx.Response(429, text="slow down"), retries=1)
    with pytest.raises(LLMRateLimitedError):
        await _collect(provider)


async def test_key_never_in_repr_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    provider, _ = _provider(lambda r: httpx.Response(500, text=f"echo {KEY}"), retries=1)
    with caplog.at_level(logging.DEBUG), pytest.raises(LLMUnavailableError) as info:
        await provider.complete(MESSAGES, model="m")
    assert KEY not in repr(provider)
    assert KEY not in str(info.value)
    assert KEY not in caplog.text
    assert "hi" not in caplog.text  # prompt content is not logged either


def test_factory_base_urls_and_disabled() -> None:
    base: dict[str, Any] = {
        "_env_file": None,
        "supabase_url": "https://auth.devasya.test",
        "app_env": "test",
    }
    assert build_llm_provider(Settings(**base)) is None
    cases = {
        "openai": "https://api.openai.com/v1",
        "groq": "https://api.groq.com/openai/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    }
    for name, url in cases.items():
        settings = Settings(**base, llm_provider=name, llm_model="m", llm_api_key=SecretStr("k"))
        assert resolve_base_url(settings) == url
        provider = build_llm_provider(settings)
        assert provider is not None
        assert provider.name == name
    custom = Settings(
        **base, llm_provider="openai_compatible", llm_model="m", llm_base_url="http://x.test/v1"
    )
    assert resolve_base_url(custom) == "http://x.test/v1"


async def test_usage_is_returned_for_complete_and_stream() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        if not body["stream"]:
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
                },
            )
        last = {"choices": [], "usage": {"prompt_tokens": 20, "completion_tokens": 5}}
        return httpx.Response(
            200,
            content=_sse("a", "b", done=False)
            + f"data: {json.dumps(last)}\n\ndata: [DONE]\n\n".encode(),
        )

    provider, _ = _provider(handler)
    text, usage = await provider.complete_with_usage(MESSAGES, model="m")
    assert (text, usage) == ("ok", TokenUsage(prompt_tokens=12, completion_tokens=3))
    items = [i async for i in provider.stream_with_usage(MESSAGES, model="m")]
    assert items == ["a", "b", TokenUsage(prompt_tokens=20, completion_tokens=5)]
    assert seen[1]["stream_options"] == {"include_usage": True}
    assert "stream_options" not in seen[0]
    assert await _collect(provider) == "ab"  # plain stream() hides the usage chunk


async def test_missing_usage_is_none() -> None:
    provider, _ = _provider(
        lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    )
    assert await provider.complete_with_usage(MESSAGES, model="m") == ("ok", None)


async def test_stream_retries_without_stream_options_when_rejected() -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "stream_options" in body:
            return httpx.Response(400, text="unknown parameter stream_options")
        return httpx.Response(200, content=_sse("x"))

    provider, sleeps = _provider(handler)
    assert await _collect(provider) == "x"
    assert "stream_options" in bodies[0]
    assert "stream_options" not in bodies[1]
    assert sleeps == []

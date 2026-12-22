"""Supabase ``/auth/v1/user`` client against a fake transport."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from devasya_api.auth.email_verification import (
    EmailNotVerifiedError,
    SupabaseEmailVerifier,
    VerificationUnavailableError,
)
from devasya_api.auth.errors import InvalidTokenError
from devasya_api.core.config import Settings

UID = uuid4()


def _verifier(
    handler: Any, *, url: str | None = "https://auth.example.test", key: str | None = "pk"
) -> SupabaseEmailVerifier:
    return SupabaseEmailVerifier(
        supabase_url=url,
        publishable_key=key,
        timeout_seconds=1,
        transport=httpx.MockTransport(handler),
    )


def _ok(**overrides: Any) -> Any:
    body: dict[str, Any] = {
        "id": str(UID),
        "email": "  Person@Example.Test ",
        "email_confirmed_at": "2025-01-01T00:00:00Z",
    }
    body.update(overrides)
    return lambda request: httpx.Response(200, json=body)


async def test_confirmed_email_is_returned_lower_cased_and_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok()(request)  # type: ignore[no-any-return]

    assert await _verifier(handler).verified_email("tok", UID) == "person@example.test"
    request = seen[0]
    assert str(request.url) == "https://auth.example.test/auth/v1/user"
    assert request.headers["authorization"] == "Bearer tok"
    assert request.headers["apikey"] == "pk"


@pytest.mark.parametrize(
    "overrides",
    [
        {"email_confirmed_at": None},
        {"id": str(uuid4())},
        {"id": "not-a-uuid"},
        {"email": ""},
        {"email": None},
        {"email": 5},
    ],
)
async def test_unconfirmed_or_mismatched_users_are_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(EmailNotVerifiedError) as exc:
        await _verifier(_ok(**overrides)).verified_email("tok", UID)
    assert exc.value.status_code == 403
    assert exc.value.code == "email_not_verified"


async def test_missing_confirmation_field_is_unverified() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": str(UID), "email": "a@b.test"})

    with pytest.raises(EmailNotVerifiedError):
        await _verifier(handler).verified_email("tok", UID)


async def test_401_means_invalid_token() -> None:
    with pytest.raises(InvalidTokenError):
        await _verifier(lambda r: httpx.Response(401)).verified_email("tok", UID)


@pytest.mark.parametrize("status", [403, 404, 429, 500, 503])
async def test_other_statuses_are_unavailable(status: int) -> None:
    with pytest.raises(VerificationUnavailableError) as exc:
        await _verifier(lambda r: httpx.Response(status)).verified_email("tok", UID)
    assert exc.value.status_code == 503
    assert exc.value.code == "auth_unavailable"


async def test_timeout_and_connection_errors_are_unavailable() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    for handler in (timeout, refused):
        with pytest.raises(VerificationUnavailableError):
            await _verifier(handler).verified_email("tok", UID)


async def test_garbage_bodies_are_unavailable() -> None:
    for response in (httpx.Response(200, text="<html>"), httpx.Response(200, json=["x"])):
        with pytest.raises(VerificationUnavailableError):
            await _verifier(lambda r, resp=response: resp).verified_email("tok", UID)


@pytest.mark.parametrize(("url", "key"), [(None, "pk"), ("https://auth.example.test", None)])
async def test_missing_configuration_fails_closed_without_a_request(
    url: str | None, key: str | None
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may be sent")

    with pytest.raises(VerificationUnavailableError):
        await _verifier(handler, url=url, key=key).verified_email("tok", UID)


def test_from_settings_uses_configured_values() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.example.test/",
        supabase_publishable_key="pk",
        auth_user_fetch_timeout_seconds=2.5,
    )
    verifier = SupabaseEmailVerifier.from_settings(settings)
    assert verifier._url == "https://auth.example.test/auth/v1/user"
    assert verifier._timeout == 2.5
    assert isinstance(UID, UUID)

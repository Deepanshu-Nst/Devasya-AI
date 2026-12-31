from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from devasya_api.core.errors import AppError


class TeapotError(AppError):
    code = "teapot"
    status_code = 418


def _add_routes(app: FastAPI) -> None:
    @app.get("/_t/boom")
    async def boom() -> None:
        raise RuntimeError("super secret internal detail")

    @app.get("/_t/app-error")
    async def app_error() -> None:
        raise TeapotError("short and stout")

    @app.get("/_t/int/{n}")
    async def integer(n: int) -> dict[str, int]:
        return {"n": n}


async def test_request_id_generated_and_echoed(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    uuid.UUID(r.headers["x-request-id"])


async def test_safe_request_id_is_kept(client: AsyncClient) -> None:
    r = await client.get("/health/live", headers={"X-Request-ID": "abc.DEF_123-x"})
    assert r.headers["x-request-id"] == "abc.DEF_123-x"


async def test_unsafe_request_id_replaced(client: AsyncClient) -> None:
    for bad in ("has space", "semi;colon", "a" * 129, "<script>"):
        r = await client.get("/health/live", headers={"X-Request-ID": bad})
        assert r.headers["x-request-id"] != bad
        uuid.UUID(r.headers["x-request-id"])


async def test_404_envelope(client: AsyncClient) -> None:
    r = await client.get("/nope", headers={"X-Request-ID": "req-1"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {
            "code": "not_found",
            "message": "Not Found",
            "request_id": "req-1",
            "details": None,
        }
    }


async def test_validation_envelope(app: FastAPI, client: AsyncClient) -> None:
    _add_routes(app)
    r = await client.get("/_t/int/abc")
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert err["request_id"] == r.headers["x-request-id"]
    assert isinstance(err["details"], list)
    assert err["details"][0]["loc"] == ["path", "n"]


async def test_app_error_envelope(app: FastAPI, client: AsyncClient) -> None:
    _add_routes(app)
    r = await client.get("/_t/app-error")
    assert r.status_code == 418
    assert r.json()["error"]["code"] == "teapot"


async def test_unhandled_500_is_generic(
    app: FastAPI, client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    _add_routes(app)
    r = await client.get("/_t/boom")
    assert r.status_code == 500
    err = r.json()["error"]
    assert err["code"] == "internal_error"
    assert err["message"] == "An internal error occurred."
    assert err["request_id"] == r.headers["x-request-id"]
    assert "secret" not in r.text
    assert any(rec.exc_info for rec in caplog.records)

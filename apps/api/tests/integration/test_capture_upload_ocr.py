"""Scanned PDF upload through the REAL collab document service with a fake vision client
injected via ``app.state.ocr_client`` (never a real OCR provider)."""

# ruff: noqa: F811
from __future__ import annotations

from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import Response
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.documents.client import HttpDocumentClient
from devasya_api.documents.extract import NO_PDF_TEXT
from devasya_api.documents.ocr import BUSY_MESSAGE, OCR_NOTE, OcrRateLimitedError
from tests.document_support import PDF_TYPE
from tests.integration.conftest import API, Api, World
from tests.integration.test_changesets_collab import Collab, collab  # noqa: F401
from tests.ocr_support import FakeVisionClient, make_scanned_pdf

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(collab: Collab) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.devasya.test",
        collab_internal_url=collab.url,
        collab_internal_secret=SecretStr(collab.secret),
        ocr_max_pages=2,
    )


async def _upload(api: Api, world: World, data: bytes) -> Response:
    return await api.client.post(
        f"{API}/workspaces/{world.ws_a}/captures/upload",
        params={"filename": "scanned-contract.pdf"},
        headers={**world.a.headers, "Content-Type": PDF_TYPE},
        content=data,
    )


async def _texts(app: FastAPI, world: World, page_id: str) -> list[str]:
    client: HttpDocumentClient = app.state.document_client
    snap = await client.snapshot(
        user_id=world.a.user_id, workspace_id=world.ws_a, page_id=UUID(page_id)
    )
    return [b.text for b in snap.blocks]


async def test_scanned_pdf_is_recognised_and_marked(app: FastAPI, api: Api, world: World) -> None:
    fake = FakeVisionClient(["# Service contract", "Signed by both parties."])
    app.state.ocr_client = fake
    r = await _upload(api, world, make_scanned_pdf(3))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["ocr"] is True
    assert body["file_type"] == "pdf"
    assert body["origin"] == "import"
    assert body["title"] == "scanned-contract"
    assert body["truncated"] is True  # page 3 is over OCR_MAX_PAGES=2
    assert len(fake.calls) == 2
    texts = await _texts(app, world, body["page_id"])
    assert texts == [
        OCR_NOTE,
        "Service contract",
        "Signed by both parties.",
        "Pages after 2 were not transcribed.",
    ]


async def test_text_pdf_upload_is_not_ocr(app: FastAPI, api: Api, world: World) -> None:
    from tests.document_support import make_pdf

    fake = FakeVisionClient()
    app.state.ocr_client = fake
    r = await _upload(api, world, make_pdf([["A page with enough selectable text to import."]]))
    assert r.status_code == 201, r.text
    assert r.json()["ocr"] is False
    assert fake.calls == []


async def test_busy_ocr_is_a_plain_error_and_saves_nothing(
    app: FastAPI, api: Api, world: World
) -> None:
    app.state.ocr_client = FakeVisionClient([OcrRateLimitedError("rate_limited")])
    recent = f"/workspaces/{world.ws_a}/pages/recent"
    before = (await api.get(world.a, recent)).json()["items"]
    r = await _upload(api, world, make_scanned_pdf(1))
    assert r.status_code == 503, r.text
    error = r.json()["error"]
    assert error["code"] == "ocr_busy"
    assert error["message"] == BUSY_MESSAGE
    after = (await api.get(world.a, recent)).json()["items"]
    assert [p["id"] for p in after] == [p["id"] for p in before]


async def test_disabled_ocr_keeps_the_no_text_error(api: Api, world: World) -> None:
    # No app.state.ocr_client: built from settings, and OCR is disabled without a Groq key.
    r = await _upload(api, world, make_scanned_pdf(1))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["message"] == NO_PDF_TEXT

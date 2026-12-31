"""M9 document upload through the REAL collab document service: PDF, DOCX and TXT become
pages; permissions, type checks, size limit and the "no selectable text" error."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import Response
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.documents.client import HttpDocumentClient
from devasya_api.documents.extract import NO_PDF_TEXT
from tests.document_support import DOCX_TYPE, PDF_TYPE, docx_paragraph, make_docx, make_pdf
from tests.integration.conftest import API, Actor, Api, World
from tests.integration.test_changesets_collab import Collab, collab  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def settings(collab: Collab) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.devasya.test",
        collab_internal_url=collab.url,
        collab_internal_secret=SecretStr(collab.secret),
    )


async def _upload(
    api: Api, actor: Actor, world: World, name: str, data: bytes, content_type: str
) -> Response:
    return await api.client.post(
        f"{API}/workspaces/{world.ws_a}/captures/upload",
        params={"filename": name},
        headers={**actor.headers, "Content-Type": content_type},
        content=data,
    )


async def _snapshot_texts(app: FastAPI, world: World, page_id: str) -> list[str]:
    client: HttpDocumentClient = app.state.document_client
    snap = await client.snapshot(
        user_id=world.a.user_id, workspace_id=world.ws_a, page_id=UUID(page_id)
    )
    return [b.text for b in snap.blocks]


async def _page(api: Api, world: World, page_id: str) -> dict[str, Any]:
    r = await api.get(world.a, f"/workspaces/{world.ws_a}/pages/{page_id}")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_owner_uploads_a_pdf(app: FastAPI, api: Api, world: World) -> None:
    pdf = make_pdf([["Pricing decision", "We decided on usage-based pricing."], ["Page two."]])
    r = await _upload(api, world.a, world, "pricing-memo.pdf", pdf, PDF_TYPE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["origin"] == "import"
    assert body["file_type"] == "pdf"
    assert body["truncated"] is False
    assert body["title"] == "pricing-memo"
    texts = await _snapshot_texts(app, world, body["page_id"])
    assert texts == ["Pricing decision", "We decided on usage-based pricing.", "Page two."]
    page = await _page(api, world, body["page_id"])
    assert page["origin"] == "import"
    assert page["title"] == "pricing-memo"


async def test_owner_uploads_a_docx_with_headings(app: FastAPI, api: Api, world: World) -> None:
    docx = make_docx(
        docx_paragraph("Launch plan", "Heading1")
        + docx_paragraph("Ship the beta", numbered=True)
        + docx_paragraph("Owner: Priya.")
    )
    r = await _upload(api, world.a, world, "plan.docx", docx, DOCX_TYPE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["file_type"] == "docx"
    assert body["title"] == "Launch plan"
    assert body["block_count"] == 3
    texts = await _snapshot_texts(app, world, body["page_id"])
    assert texts == ["Launch plan", "Ship the beta", "Owner: Priya."]


async def test_editor_uploads_a_text_file(app: FastAPI, api: Api, world: World) -> None:
    r = await _upload(
        api, world.editor, world, "notes.txt", b"Call Priya\n- keep as text", "text/plain"
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["file_type"], body["title"]) == ("text", "notes")
    texts = await _snapshot_texts(app, world, body["page_id"])
    assert texts == ["Call Priya", "- keep as text"]


async def test_upload_permissions(api: Api, world: World) -> None:
    r = await _upload(api, world.viewer, world, "notes.txt", b"nope", "text/plain")
    assert r.status_code == 403
    r = await _upload(api, world.b, world, "notes.txt", b"not my workspace", "text/plain")
    assert r.status_code == 404
    r = await api.client.post(
        f"{API}/workspaces/{world.ws_a}/captures/upload",
        params={"filename": "notes.txt"},
        content=b"anonymous",
    )
    assert r.status_code == 401


async def test_upload_type_checks(api: Api, world: World) -> None:
    r = await _upload(api, world.a, world, "fake.pdf", b"<html>not a pdf</html>", PDF_TYPE)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_file"
    r = await _upload(api, world.a, world, "fake.docx", b"plain words", DOCX_TYPE)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_file"
    r = await _upload(api, world.a, world, "photo.png", b"\x89PNG\r\n", "image/png")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "unsupported_file_type"
    r = await _upload(api, world.a, world, "report.pdf", make_pdf([["x"]]), "text/html")
    assert r.status_code == 415
    r = await api.client.post(
        f"{API}/workspaces/{world.ws_a}/captures/upload",
        headers={**world.a.headers, "Content-Type": "text/plain"},
        content=b"no file name",
    )
    assert r.status_code == 422  # filename query parameter is required


async def test_upload_size_limit(app: FastAPI, api: Api, world: World) -> None:
    app.state.settings = app.state.settings.model_copy(update={"capture_upload_max_bytes": 4096})
    r = await _upload(api, world.a, world, "big.txt", b"a" * 5000, "text/plain")
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "file_too_large"

    async def chunks() -> Any:  # no Content-Length: the streamed body is counted
        for _ in range(5):
            yield b"b" * 1000

    r = await api.client.post(
        f"{API}/workspaces/{world.ws_a}/captures/upload",
        params={"filename": "big.txt"},
        headers={**world.a.headers, "Content-Type": "text/plain"},
        content=chunks(),
    )
    assert r.status_code == 413


async def test_pdf_without_text_is_a_plain_error_and_saves_nothing(api: Api, world: World) -> None:
    before = (await api.get(world.a, f"/workspaces/{world.ws_a}/pages/recent")).json()["items"]
    r = await _upload(api, world.a, world, "scan.pdf", make_pdf([]), PDF_TYPE)
    assert r.status_code == 422
    error = r.json()["error"]
    assert error["code"] == "no_text_found"
    assert error["message"] == NO_PDF_TEXT
    after = (await api.get(world.a, f"/workspaces/{world.ws_a}/pages/recent")).json()["items"]
    assert [p["id"] for p in after] == [p["id"] for p in before]

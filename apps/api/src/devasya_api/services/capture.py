"""Quick capture and text/Markdown import (M9).

A capture is content the user wrote or imported themselves, so it is written directly (no
changeset review; that is for AI-proposed edits). It reuses the existing path end to end:

1. ``pages.create_page`` (permission check, ordering, outbox ``page.created``) with
   ``origin`` = ``capture`` or ``import`` for provenance;
2. the collab document service applies ``insert_blocks`` operations, keyed by a
   deterministic idempotency id derived from the page id so a retry can never duplicate the content;
3. collab's projection then emits ``page.projection.updated`` and the outbox worker embeds
   and graph-indexes the blocks exactly like typed text.

Uploaded documents (PDF, DOCX, CSV, HTML, text, Markdown) are converted to text on the
server by :mod:`devasya_api.documents.extract` and then take the same path as an imported file.

If the document service is unavailable the new (empty) page is archived again and the
caller gets ``503 capture_unavailable``: nothing half-saved is left behind.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.auth.protocols import Principal
from devasya_api.core.errors import AppError
from devasya_api.db.models import Page
from devasya_api.documents.client import DocumentService, DocumentServiceUnavailableError
from devasya_api.documents.extract import (
    DocumentKind,
    ExtractedDocument,
    ScannedPdfError,
    detect_kind,
    extract_document,
)
from devasya_api.documents.markdown import (
    MarkdownError,
    _new,
    append_position,
    chunk_insert_ops,
    markdown_to_blocks,
)
from devasya_api.documents.ocr import (
    VisionClient,
    collect_scanned_pages,
    ocr_document,
    transcribe_pages,
)
from devasya_api.domain.changesets import MAX_BLOCK_TEXT, BlockSpec
from devasya_api.domain.schemas import PageCreate
from devasya_api.services import pages

logger = logging.getLogger("devasya_api.capture")

MAX_CAPTURE_CHARS = 100_000
CaptureFormat = Literal["text", "markdown"]
CaptureSource = Literal["note", "file"]


class CaptureUnavailableError(AppError):
    code = "capture_unavailable"
    status_code = 503

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message
            or "Notes can't be saved right now because the document service is unavailable. "
            "An administrator needs to start the collaboration service and set "
            "COLLAB_INTERNAL_SECRET for both the API and the collaboration service."
        )


class InvalidCaptureError(AppError):
    code = "invalid_content"
    status_code = 422


class CaptureCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[str, Field(min_length=1, max_length=MAX_CAPTURE_CHARS)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    format: CaptureFormat = "text"
    source: CaptureSource = "note"
    file_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = (
        None
    )


class CaptureCreated(BaseModel):
    page_id: UUID
    title: str
    origin: Literal["capture", "import"]
    block_count: int
    created_at: datetime


class CaptureUploaded(CaptureCreated):
    file_type: DocumentKind
    # True when the document was longer than the limits and only its first part was saved.
    truncated: bool
    # True when the text was recognised from page images of a scanned PDF (OCR).
    ocr: bool = False


# Idempotency key for the document service: a capture's content is applied at most once.
_CAPTURE_NAMESPACE = UUID("8f0f5f1e-4d3a-5b7c-9a61-6a1d3c2b9e40")


def capture_key(page_id: UUID) -> UUID:
    return uuid5(_CAPTURE_NAMESPACE, f"capture:{page_id}")


_MD_HEADING = re.compile(r"^#{1,6}\s+")
_FILE_EXT = re.compile(r"\.(md|markdown|txt|text)$", re.IGNORECASE)


def derive_title(body: CaptureCreate) -> str:
    """Explicit title, else the file name, else the first non-empty line (max 80 chars)."""
    if body.title:
        return body.title[:200]
    if body.source == "file" and body.file_name:
        name = _FILE_EXT.sub("", body.file_name.rsplit("/", 1)[-1]).strip()
        if name:
            return name[:200]
    for line in body.content.splitlines():
        line = _MD_HEADING.sub("", line.strip()).strip()
        if line:
            return line if len(line) <= 80 else line[:79].rstrip() + "…"
    return "Untitled note"


def text_to_blocks(text: str) -> list[BlockSpec]:
    """Plain text: one paragraph per non-empty line, exactly as written (no Markdown)."""
    blocks: list[BlockSpec] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip():
            continue
        for start in range(0, len(line), MAX_BLOCK_TEXT):
            blocks.append(_new("paragraph", line[start : start + MAX_BLOCK_TEXT]))
    return blocks


def to_blocks(body: CaptureCreate) -> list[BlockSpec]:
    try:
        blocks = (
            markdown_to_blocks(body.content)
            if body.format == "markdown"
            else text_to_blocks(body.content)
        )
    except MarkdownError as exc:
        raise InvalidCaptureError(f"This content can't be saved: {exc}.") from exc
    if not blocks:
        raise InvalidCaptureError("There is nothing to save: the content is empty.")
    return blocks


async def create_capture(
    session_factory: async_sessionmaker[AsyncSession],
    documents: DocumentService,
    principal: Principal,
    workspace_id: UUID,
    body: CaptureCreate,
    *,
    origin: Literal["capture", "import", "sample"] | None = None,
    parent_page_id: UUID | None = None,
) -> CaptureCreated:
    blocks = to_blocks(body)
    configured = getattr(documents, "configured", True)
    if not configured:
        raise CaptureUnavailableError
    origin = origin or ("import" if body.source == "file" else "capture")
    title = derive_title(body)
    page_id = uuid4()
    async with tenant_transaction(session_factory, principal.user_id) as session:
        detail = await pages.create_page(
            session,
            principal,
            workspace_id,
            PageCreate(title=title, parent_page_id=parent_page_id),
            page_id=page_id,
            origin=origin,
        )
    operations = [
        op.model_dump(mode="json", exclude_none=True)
        for op in chunk_insert_ops(append_position(), blocks)
    ]
    try:
        result = await documents.apply(
            user_id=principal.user_id,
            workspace_id=workspace_id,
            page_id=page_id,
            changeset_id=capture_key(page_id),
            source_revision=0,
            operations=operations,
        )
    except DocumentServiceUnavailableError:
        await _archive(session_factory, principal.user_id, workspace_id, page_id)
        raise CaptureUnavailableError from None
    except AppError:
        await _archive(session_factory, principal.user_id, workspace_id, page_id)
        raise
    if result.status == "conflict":  # pragma: no cover - a brand-new page cannot conflict
        await _archive(session_factory, principal.user_id, workspace_id, page_id)
        raise CaptureUnavailableError("The note could not be written. Try again.")
    logger.info(
        "capture saved",
        extra={"origin": origin, "blocks": len(blocks), "format": body.format},
    )
    return CaptureCreated(
        page_id=page_id,
        title=title,
        origin="import" if origin == "import" else "capture",
        block_count=len(blocks),
        created_at=detail.created_at,
    )


async def _archive(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    workspace_id: UUID,
    page_id: UUID,
) -> None:
    """Hide the empty page of a capture that could not be written (best effort)."""
    try:
        async with tenant_transaction(session_factory, user_id) as session:
            await session.execute(
                update(Page)
                .where(Page.workspace_id == workspace_id, Page.id == page_id)
                .values(archived_at=datetime.now().astimezone())
            )
    except Exception as exc:  # noqa: BLE001 - never mask the original failure
        logger.warning("capture cleanup failed", extra={"error_class": type(exc).__name__})


def _extract_upload(
    file_name: str, content_type: str | None, data: bytes, max_chars: int, ocr: bool
) -> tuple[DocumentKind, ExtractedDocument]:
    kind = detect_kind(file_name, content_type, data)
    return kind, extract_document(kind, data, file_name=file_name, max_chars=max_chars, ocr=ocr)


async def _ocr_pdf(
    client: VisionClient, data: bytes, *, file_name: str, max_chars: int, max_pages: int
) -> tuple[ExtractedDocument, bool]:
    """Recognise a scanned PDF's page images. Without any page image, the PDF's own (sparse)
    text is used, or the plain "no selectable text" error is raised as without OCR."""
    scan = await asyncio.to_thread(collect_scanned_pages, data, max_pages)
    if not scan.image_pages:
        logger.info(
            "ocr skipped", extra={"reason": "no_page_images", "pages_total": scan.total_pages}
        )
        fallback = await asyncio.to_thread(
            extract_document, "pdf", data, file_name=file_name, max_chars=max_chars
        )
        return fallback, False
    outcome = await transcribe_pages(client, scan)
    document = ocr_document(
        scan, outcome, file_name=file_name, max_chars=max_chars, max_pages=max_pages
    )
    return document, True


async def create_upload_capture(
    session_factory: async_sessionmaker[AsyncSession],
    documents: DocumentService,
    principal: Principal,
    workspace_id: UUID,
    *,
    file_name: str,
    content_type: str | None,
    data: bytes,
    max_chars: int,
    ocr_client: VisionClient | None = None,
    ocr_max_pages: int = 10,
) -> CaptureUploaded:
    """Validate and extract an uploaded document, then save it like an imported file.

    Extraction is CPU-bound (PDF parsing), so it runs in a worker thread. The caller has
    already checked EDIT_PAGES and the size limit. File content is never logged. With an
    ``ocr_client``, a PDF with (almost) no selectable text is recognised from its page images.
    """
    used_ocr = False
    try:
        kind, extracted = await asyncio.to_thread(
            _extract_upload, file_name, content_type, data, max_chars, ocr_client is not None
        )
    except ScannedPdfError:
        if ocr_client is None:  # pragma: no cover - only raised when OCR was requested
            raise
        kind = "pdf"
        extracted, used_ocr = await _ocr_pdf(
            ocr_client, data, file_name=file_name, max_chars=max_chars, max_pages=ocr_max_pages
        )
    logger.info(
        "capture upload extracted",
        extra={
            "file_type": kind,
            "bytes": len(data),
            "chars": len(extracted.content),
            "truncated": extracted.truncated,
            "ocr": used_ocr,
        },
    )
    created = await create_capture(
        session_factory,
        documents,
        principal,
        workspace_id,
        CaptureCreate(
            content=extracted.content,
            title=extracted.title,
            format=extracted.format,
            source="file",
            file_name=file_name,
        ),
    )
    return CaptureUploaded(
        **created.model_dump(), file_type=kind, truncated=extracted.truncated, ocr=used_ocr
    )

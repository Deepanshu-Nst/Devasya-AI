"""M9 product routes: capabilities, quick capture/import and the sample workspace.

Everything here composes existing services (pages, the collab document service, workspaces);
there is no new storage engine or AI component.
"""

from __future__ import annotations

import time
from typing import Annotated, Any, get_args
from uuid import UUID

import httpx
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select

from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.auth.protocols import Principal
from devasya_api.core.config import Settings
from devasya_api.db.models import Page
from devasya_api.documents.client import DocumentService, HttpDocumentClient
from devasya_api.documents.extract import FileTooLargeError, kind_for_name, safe_file_name
from devasya_api.documents.ocr import build_vision_client
from devasya_api.domain.ask import AnswerSpeed, AnswerStyle
from devasya_api.domain.roles import Permission, can
from devasya_api.domain.schemas import WorkspaceSummary
from devasya_api.services import workspaces
from devasya_api.services.access import require_permission
from devasya_api.services.capture import (
    CaptureCreate,
    CaptureCreated,
    CaptureUnavailableError,
    CaptureUploaded,
    create_capture,
    create_upload_capture,
)
from devasya_api.services.sample_content import SAMPLE_PAGES
from devasya_api.voice import service as voice_service
from devasya_api.web.search import provider_problem

router = APIRouter(tags=["workspace-home"])

_PROBE_TTL_SECONDS = 15.0


class Capability(BaseModel):
    available: bool
    # Plain words for anyone using the app (V0/V1); no setting names.
    reason: str | None = None
    code: str | None = None
    # What an administrator must change (setting names, never values).
    setup: str | None = None


class WebSearchCapability(Capability):
    # "duckduckgo" | "tavily" | "brave"; None when web search is off.
    provider: str | None = None
    # True when Ask also searches the web unasked for general questions (WEB_SEARCH_AUTO).
    auto: bool = False


class Capabilities(BaseModel):
    ask: Capability
    delegate: Capability
    capture: Capability
    voice: Capability
    semantic_search: Capability
    mcp_server: Capability
    web_search: WebSearchCapability
    # Values accepted by the Ask request's ``mode`` and ``style`` fields on this server.
    ask_modes: list[AnswerSpeed]
    ask_styles: list[AnswerStyle]


def _ok() -> Capability:
    return Capability(available=True)


_PLAIN_REASONS: dict[str, str] = {
    "llm_not_configured": "Devasya's AI isn't set up on this server yet.",
    "agent_disabled": "Devasya can't make changes to pages on this server.",
    "agent_queue_unavailable": "Devasya can't start tasks right now. Try again shortly.",
    "document_service_not_configured": "Saving and editing through Devasya isn't set up yet.",
    "document_service_unreachable": "Saving through Devasya is temporarily unavailable.",
    "forbidden": "You have view-only access to this workspace.",
    "voice_disabled": "Voice is turned off on this server.",
    "voice_not_configured": "Voice isn't set up on this server yet.",
    "embeddings_disabled": "Search matches exact words only on this server.",
    "mcp_disabled": "Connecting other apps is turned off on this server.",
    "web_search_disabled": "Web search is turned off on this server.",
    "web_search_not_configured": "Web search isn't set up on this server yet.",
}


def _off(code: str, setup: str, reason: str | None = None) -> Capability:
    plain = reason or _PLAIN_REASONS.get(code, "This isn't available on this server yet.")
    return Capability(available=False, code=code, reason=plain, setup=setup)


def document_client(state: Any) -> DocumentService:
    client: DocumentService | None = getattr(state, "document_client", None)
    if client is None:
        client = HttpDocumentClient(state.settings)
        state.document_client = client
    return client


async def document_service_status(state: Any) -> Capability:
    """Configured (URL + shared secret) and answering its health check; cached briefly."""
    settings: Settings = state.settings
    client = document_client(state)
    if not getattr(client, "configured", True):
        return _off(
            "document_service_not_configured",
            "The document service is not configured. Set COLLAB_INTERNAL_SECRET (at least 32 "
            "characters, the same value for the API and the collaboration service).",
        )
    if not isinstance(client, HttpDocumentClient):
        return _ok()  # injected client (tests): trust it
    cached = getattr(state, "_document_probe", None)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _PROBE_TTL_SECONDS:
        return Capability.model_validate(cached[1])
    url = (settings.collab_internal_url or "").rstrip("/") + "/health"
    try:
        async with httpx.AsyncClient(timeout=1.5, follow_redirects=False) as http:
            healthy = (await http.get(url)).status_code == 200
    except httpx.HTTPError:
        healthy = False
    status = (
        _ok()
        if healthy
        else _off(
            "document_service_unreachable",
            "The collaboration service is not reachable. Start it (make dev-collab) and check "
            "COLLAB_INTERNAL_URL.",
        )
    )
    state._document_probe = (now, status.model_dump())
    return status


@router.get("/workspaces/{workspace_id}/capabilities", response_model=Capabilities)
async def capabilities(
    workspace_id: UUID, request: Request, principal: PrincipalDep
) -> Capabilities:
    """What this deployment can actually do for the caller in this workspace.

    The UI uses it to offer only working actions and to explain the rest. Reasons name the
    setting an administrator must change, never a value.
    """
    state = request.app.state
    settings: Settings = state.settings
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        role = await require_permission(
            session, principal.user_id, workspace_id, Permission.READ_WORKSPACE
        )
    can_edit = can(role, Permission.EDIT_PAGES)
    llm_ready = getattr(state, "llm_provider", None) is not None
    docs = await document_service_status(state)

    ask = (
        _ok()
        if llm_ready
        else _off(
            "llm_not_configured",
            "Ask needs a language model. An administrator must set LLM_PROVIDER and LLM_MODEL.",
        )
    )
    if not settings.agent_enabled:
        delegate = _off("agent_disabled", "Agents are turned off (AGENT_ENABLED=false).")
    elif not llm_ready:
        delegate = _off(
            "llm_not_configured",
            "Agents need a language model. An administrator must set LLM_PROVIDER and LLM_MODEL.",
        )
    elif not docs.available:
        delegate = _off(docs.code or "document_service_unavailable", docs.setup or "")
    elif getattr(state, "agent_queue", None) is None:
        delegate = _off("agent_queue_unavailable", "The agent queue (Redis) is not available.")
    else:
        delegate = _ok()
    if not can_edit:
        capture = _off(
            "forbidden",
            "Viewers can read this workspace but can't add notes.",
            "You have view-only access, so you can't save pages here.",
        )
    elif not docs.available:
        capture = _off(docs.code or "document_service_unavailable", docs.setup or "")
    else:
        capture = _ok()

    providers = voice_service.get_providers(request.app)
    if not settings.voice_enabled:
        voice = _off("voice_disabled", "Voice is turned off (VOICE_ENABLED=false).")
    elif not providers.available:
        missing = "; ".join(providers.missing()) or "speech providers"
        voice = _off(
            "voice_not_configured",
            f"Voice needs speech recognition and speech synthesis. Missing: {missing}.",
        )
    elif not llm_ready:
        voice = _off("llm_not_configured", "Voice answers need a language model (LLM_PROVIDER).")
    else:
        voice = _ok()

    semantic = (
        _ok()
        if getattr(state, "embedder", None) is not None
        else _off(
            "embeddings_disabled",
            "Only keyword search is available. Set EMBEDDING_PROVIDER=local for semantic search.",
        )
    )
    mcp = (
        _ok()
        if settings.mcp_server_enabled
        else _off("mcp_disabled", "The MCP server is turned off (MCP_SERVER_ENABLED=false).")
    )
    return Capabilities(
        ask=ask,
        delegate=delegate,
        capture=capture,
        voice=voice,
        semantic_search=semantic,
        mcp_server=mcp,
        web_search=web_search_status(state, llm_ready),
        ask_modes=list(get_args(AnswerSpeed)),
        ask_styles=list(get_args(AnswerStyle)),
    )


def web_search_status(state: Any, llm_ready: bool) -> WebSearchCapability:
    settings: Settings = state.settings
    searcher = getattr(state, "web_search", None)
    if searcher is None:
        code = provider_problem(settings) or "web_search_disabled"
        setup = (
            "Web search is turned off (WEB_SEARCH_PROVIDER=disabled)."
            if code == "web_search_disabled"
            else f"WEB_SEARCH_PROVIDER={settings.web_search_provider} needs WEB_SEARCH_API_KEY "
            "(or use WEB_SEARCH_PROVIDER=duckduckgo, which needs no key)."
        )
        return WebSearchCapability(**_off(code, setup).model_dump())
    if not llm_ready:
        off = _off(
            "llm_not_configured", "Web answers need a language model (LLM_PROVIDER, LLM_MODEL)."
        )
        return WebSearchCapability(**off.model_dump(), provider=searcher.provider)
    return WebSearchCapability(
        available=True, provider=searcher.provider, auto=settings.web_search_auto
    )


@router.post("/workspaces/{workspace_id}/captures", response_model=CaptureCreated, status_code=201)
async def capture(
    workspace_id: UUID, body: CaptureCreate, request: Request, principal: PrincipalDep
) -> CaptureCreated:
    """Save a quick note or an imported text/Markdown file as a new page."""
    state = request.app.state
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        await require_permission(session, principal.user_id, workspace_id, Permission.EDIT_PAGES)
    status = await document_service_status(state)
    if not status.available:
        raise CaptureUnavailableError(status.reason)
    return await create_capture(
        state.session_factory, document_client(state), principal, workspace_id, body
    )


async def _read_body(request: Request, max_bytes: int) -> bytes:
    """The raw request body, refused (413) as soon as it exceeds ``max_bytes``."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise FileTooLargeError(max_bytes)
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > max_bytes:
            raise FileTooLargeError(max_bytes)
    return bytes(body)


@router.post(
    "/workspaces/{workspace_id}/captures/upload",
    response_model=CaptureUploaded,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "The file's raw bytes; Content-Type is the file's own type.",
            "content": {"application/octet-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def capture_upload(
    workspace_id: UUID,
    request: Request,
    principal: PrincipalDep,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
) -> CaptureUploaded:
    """Save an uploaded PDF, Word, text, Markdown, CSV or HTML file as a new page.

    The body is the file itself (not multipart). Text is extracted on the server; the file
    is not stored.
    """
    state = request.app.state
    settings: Settings = state.settings
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        await require_permission(session, principal.user_id, workspace_id, Permission.EDIT_PAGES)
    file_name = safe_file_name(filename)
    kind_for_name(file_name)  # unsupported extensions fail before the body is read
    status = await document_service_status(state)
    if not status.available:
        raise CaptureUnavailableError(status.reason)
    data = await _read_body(request, settings.capture_upload_max_bytes)
    if not hasattr(state, "ocr_client"):  # tests inject a fake (or None = disabled)
        state.ocr_client = build_vision_client(settings)
    return await create_upload_capture(
        state.session_factory,
        document_client(state),
        principal,
        workspace_id,
        file_name=file_name,
        content_type=request.headers.get("content-type"),
        data=data,
        max_chars=settings.capture_upload_max_chars,
        ocr_client=state.ocr_client,
        ocr_max_pages=settings.ocr_max_pages,
    )


@router.post("/me/sample-workspace", response_model=WorkspaceSummary)
async def sample_workspace(
    request: Request, response: Response, principal: PrincipalDep
) -> WorkspaceSummary:
    """Create (201) or restore (200) the caller's separate sample workspace.

    It is seeded with clearly labelled synthetic pages. Seeding needs the document service;
    a sample whose seeding was interrupted is completed on the next call.
    """
    state = request.app.state
    status = await document_service_status(state)
    if not status.available:
        raise CaptureUnavailableError(
            "The sample workspace can't be prepared because the document service is "
            f"unavailable. {status.reason or ''}".strip()
        )
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        summary, created = await workspaces.ensure_sample_workspace(session, principal)
    await _seed_sample(state, principal, summary.id)
    response.status_code = 201 if created else 200
    return summary


async def _seed_sample(state: Any, principal: Principal, workspace_id: UUID) -> None:
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        existing = set(
            (
                await session.execute(
                    select(Page.title).where(
                        Page.workspace_id == workspace_id,
                        Page.origin == "sample",
                        Page.archived_at.is_(None),
                    )
                )
            ).scalars()
        )
    for page in SAMPLE_PAGES:
        if page.title in existing:
            continue
        await create_capture(
            state.session_factory,
            document_client(state),
            principal,
            workspace_id,
            CaptureCreate(content=page.markdown, title=page.title, format="markdown"),
            origin="sample",
        )


@router.delete("/workspaces/{workspace_id}", status_code=204)
async def remove_sample_workspace(
    workspace_id: UUID, request: Request, principal: PrincipalDep
) -> Response:
    """Remove the sample workspace from the caller's list (409 for any other workspace).

    Only sample workspaces can be removed; it is hidden, not deleted, and "Explore the
    sample workspace" brings it back.
    """
    state = request.app.state
    async with tenant_transaction(state.session_factory, principal.user_id) as session:
        await workspaces.dismiss_sample_workspace(session, principal.user_id, workspace_id)
    return Response(status_code=204)

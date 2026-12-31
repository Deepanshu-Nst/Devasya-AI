"""``POST /workspaces/{id}/ask``: JSON, or SSE when ``Accept: text/event-stream``."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from devasya_api.api.v1.conversations import interrupted_after_seconds
from devasya_api.ask.events import ConversationEvent, DoneEvent, ErrorEvent, GraphEvent
from devasya_api.ask.pipeline import AskDeps, Retriever, run_ask, tenant_transaction
from devasya_api.ask.ratelimit import FixedWindowRateLimiter
from devasya_api.ask.sse import SSE_HEADERS
from devasya_api.ask.streaming import sse_body
from devasya_api.ask.validation import validate_question
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.domain.ask import AskRequest, AskResponse
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker
from devasya_api.llm.errors import LLMNotConfiguredError
from devasya_api.llm.protocols import LLMProvider
from devasya_api.retrieval import retrieve
from devasya_api.services import conversations

router = APIRouter(prefix="/workspaces/{workspace_id}/ask", tags=["ask"])


def _deps(request: Request, llm: LLMProvider) -> AskDeps:
    state = request.app.state
    retriever: Retriever = getattr(state, "ask_retriever", None) or retrieve
    embedder: AsyncEmbedder | None = getattr(state, "embedder", None)
    reranker: AsyncReranker | None = getattr(state, "reranker", None)
    return AskDeps(
        settings=state.settings,
        session_factory=state.session_factory,
        llm=llm,
        retriever=retriever,
        embedder=embedder,
        reranker=reranker,
        title_llm=getattr(state, "title_llm_provider", None),
        web_search=getattr(state, "web_search", None),
    )


def _limiter(request: Request) -> FixedWindowRateLimiter:
    state = request.app.state
    limiter: FixedWindowRateLimiter | None = getattr(state, "ask_rate_limiter", None)
    return limiter or FixedWindowRateLimiter(state.redis)


@router.post("", response_model=AskResponse)
async def ask(
    workspace_id: UUID, body: AskRequest, request: Request, principal: PrincipalDep
) -> StreamingResponse | AskResponse:
    state = request.app.state
    settings: Settings = state.settings
    factory = state.session_factory
    # Membership and conversation ownership first (404), then everything that can reject
    # the request before any message exists.
    async with tenant_transaction(factory, principal.user_id) as session:
        await conversations.assert_can_ask(
            session, principal.user_id, workspace_id, body.conversation_id
        )
        await conversations.expire_interrupted(
            session, principal.user_id, workspace_id, interrupted_after_seconds(settings)
        )
    question = validate_question(body.question, settings.ask_max_question_chars)
    llm: LLMProvider | None = getattr(state, "llm_provider", None)
    if llm is None:
        raise LLMNotConfiguredError
    await _limiter(request).check(principal.user_id, settings.ask_rate_limit_per_minute)

    deps = _deps(request, llm)
    wants_stream = "text/event-stream" in request.headers.get("accept", "")
    events = run_ask(
        deps,
        user_id=principal.user_id,
        workspace_id=workspace_id,
        conversation_id=body.conversation_id,
        question=question,
        stream=wants_stream,
        use_graph=body.use_graph,
        web_search=body.web_search,
        speed=body.mode,
        style=body.style,
    )
    if wants_stream:
        return StreamingResponse(
            sse_body(request, events), media_type="text/event-stream", headers=SSE_HEADERS
        )

    ids: ConversationEvent | None = None
    graph: GraphEvent | None = None
    async for event in events:
        if isinstance(event, ConversationEvent):
            ids = event
        elif isinstance(event, GraphEvent):
            graph = event
        elif isinstance(event, ErrorEvent):
            raise AppError(event.message, code=event.code, status_code=event.status_code)
        elif isinstance(event, DoneEvent) and ids is not None:
            async with tenant_transaction(factory, principal.user_id) as session:
                user_message = (
                    await conversations.load_messages(
                        session, workspace_id, ids.conversation_id, [ids.user_message_id]
                    )
                )[0]
            return AskResponse(
                conversation_id=ids.conversation_id,
                user_message=user_message,
                assistant_message=event.message,
                graph=graph.context if graph is not None else None,
            )
    raise AppError("An internal error occurred.", code="internal_error", status_code=500)

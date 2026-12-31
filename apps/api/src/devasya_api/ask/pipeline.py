"""The Ask pipeline: retrieve -> bound context -> prompt -> generate -> validate -> persist.

``run_ask`` is an async generator of events. The caller (JSON or SSE handler) has already
authenticated, checked membership, validated the question and applied the rate limit.

Transactions are short and owned here (the request-scoped session commits before a streaming
body runs): one to create the messages, one for retrieval, one for the final update. No
database connection is held while the model generates.

Nothing in this module logs or traces the question, evidence or answer; only counts and
latencies are recorded.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

import anyio
from opentelemetry import trace
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.citations import validate_citations, validate_web_citations
from devasya_api.ask.context import (
    EvidenceItem,
    build_evidence,
    screening_mode,
    summarize_screening,
)
from devasya_api.ask.events import (
    AskEvent,
    ConversationEvent,
    DeltaEvent,
    DoneEvent,
    ErrorEvent,
    GraphEvent,
    RetrievalEvent,
    StatusEvent,
    WebSearchEvent,
)
from devasya_api.ask.history import Turn, history_messages, retrieval_query, select_turns
from devasya_api.ask.modes import plan_generation, provider_for
from devasya_api.ask.overview import (
    add_overview_section,
    is_overview_question,
    recent_page_titles,
)
from devasya_api.ask.prompt import (
    build_general_messages,
    build_hybrid_messages,
    build_messages,
    build_web_messages,
)
from devasya_api.ask.titles import schedule_title, title_provider
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.db.rls import set_request_context
from devasya_api.domain.ask import AnswerSpeed, AnswerStyle, Message, WebSourceOut
from devasya_api.domain.search import excerpt_of
from devasya_api.graph.ask import add_graph_section, graph_enabled_for, retrieve_with_graph
from devasya_api.graph.retrieval import GraphFact
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker
from devasya_api.llm.errors import LLMEmptyResponseError, LLMRateLimitedError
from devasya_api.llm.protocols import ChatMessage, LLMProvider, TokenUsage, UsageAwareProvider
from devasya_api.retrieval.service import StageCallback
from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock
from devasya_api.safety.hooks import record_ask_screening
from devasya_api.services import conversations
from devasya_api.services.conversations import NewCitation, TurnIds
from devasya_api.web.lookup import evidence_covers, is_lookup_question
from devasya_api.web.safety import screen_web_sources
from devasya_api.web.service import WebSearch, WebSearchOutcome, WebSource

logger = logging.getLogger("devasya_api.ask")
tracer = trace.get_tracer("devasya_api.ask")

NO_INFORMATION_ANSWER = "The workspace does not contain enough information to answer this question."
MAX_ANSWER_CHARS = 40000

AnswerMode = Literal["hybrid", "grounded"]


class Retriever(Protocol):
    """Same shape as :func:`devasya_api.retrieval.retrieve` (contract section 6)."""

    async def __call__(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        query: str,
        top_k: int,
        rerank: bool,
        embedder: AsyncEmbedder | None,
        reranker: AsyncReranker | None,
        settings: Settings,
        on_stage: StageCallback | None = None,
    ) -> RetrievalResult: ...


@dataclass(frozen=True, slots=True)
class AskDeps:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    llm: LLMProvider
    retriever: Retriever
    embedder: AsyncEmbedder | None = None
    reranker: AsyncReranker | None = None
    # Explicit provider for conversation titles (``app.state.title_llm_provider``); by
    # default the Ask provider is reused with title limits (see ``ask.titles``).
    title_llm: LLMProvider | None = None
    # Web search (``app.state.web_search``); ``None``: unavailable on this server.
    web_search: WebSearch | None = None


@asynccontextmanager
async def tenant_transaction(
    factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> AsyncIterator[AsyncSession]:
    async with factory() as session, session.begin():
        await set_request_context(session, user_id)
        yield session


def usable_blocks(result: RetrievalResult, min_score: float) -> list[RetrievedBlock]:
    """Abstention rule: drop blocks whose rerank score is below the floor.

    Without rerank scores (reranker disabled) every retrieved block is usable.
    """
    return [b for b in result.results if b.rerank_score is None or b.rerank_score >= min_score]


def to_new_citation(item: EvidenceItem) -> NewCitation:
    block = item.block
    return NewCitation(
        label=item.label,
        ordinal=item.ordinal,
        page_id=block.page_id,
        block_id=block.block_id,
        source_block_id=block.source_block_id,
        source_revision=block.source_revision,
        page_title=block.page_title,
        heading_path=list(block.heading_path),
        excerpt=excerpt_of(block.text),
    )


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


async def run_ask(
    deps: AskDeps,
    *,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID | None,
    question: str,
    stream: bool,
    use_graph: bool | None = None,
    answer_mode: AnswerMode | None = None,
    web_search: bool = False,
    speed: AnswerSpeed = "auto",
    style: AnswerStyle = "default",
) -> AsyncIterator[AskEvent]:
    """Answer one question.

    ``answer_mode`` (default ``settings.ask_answer_mode``): ``grounded`` answers only from
    evidence and abstains without it; ``hybrid`` also answers from general knowledge, keeps
    workspace claims cited, and records ``metadata.answer_mode``
    (``workspace``/``web``/``general``).

    ``web_search`` (hybrid only): search the web while retrieval runs and give the results to
    the model as ``[W#]`` sources (``WEB_SEARCH_AUTO`` also searches, unasked, when the
    workspace has nothing relevant). ``speed`` picks the model (``ask.modes``); ``style`` adds
    a constant style instruction to the system prompt.
    """
    settings = deps.settings
    mode: AnswerMode = answer_mode or settings.ask_answer_mode
    span = tracer.start_span("ask.pipeline")
    span.set_attribute("ask.question_chars", len(question))
    span.set_attribute("ask.stream", stream)
    ids: TurnIds | None = None
    partial: list[str] = []
    retrieval_meta: dict[str, int] = {"candidates": 0, "evidence": 0}
    outcome = "failed"
    web_task: asyncio.Future[WebSearchOutcome] | None = None
    try:
        history: list[ChatMessage] = []
        previous_question: str | None = None
        async with tenant_transaction(deps.session_factory, user_id) as session:
            if conversation_id is not None and settings.ask_history_turns > 0:
                past = await conversations.load_turns(
                    session, user_id, workspace_id, conversation_id, settings.ask_history_turns
                )
                previous_question = past[-1][0] if past else None
                history = history_messages(
                    select_turns(
                        [Turn(q, a) for q, a in past],
                        max_turns=settings.ask_history_turns,
                        token_budget=settings.ask_history_token_budget,
                    )
                )
            ids = await conversations.start_turn(
                session, user_id, workspace_id, conversation_id, question
            )
        yield ConversationEvent(ids.conversation_id, ids.user_message_id, ids.assistant_message_id)

        web_query = retrieval_query(question, previous_question)
        web_requested = web_search and mode == "hybrid"
        if web_requested and deps.web_search is not None:
            # Runs while the workspace is searched; awaited before generation.
            web_task = asyncio.ensure_future(deps.web_search.run(web_query))

        yield StatusEvent("retrieving")
        started = time.perf_counter()
        result: RetrievalResult | None = None
        async for item in _retrieve_with_progress(
            deps, user_id, workspace_id, retrieval_query(question, previous_question)
        ):
            if isinstance(item, RetrievalResult):
                result = item
            else:
                yield item
        assert result is not None  # noqa: S101 - the helper always ends with the result
        span.set_attribute("ask.retrieval_ms", _ms(started))
        span.set_attribute("ask.rerank_ms", float(result.timings_ms.get("rerank", 0.0)))
        span.set_attribute("ask.candidates", result.fused_candidates)

        # M7 GraphRAG: graph evidence fused with the hybrid result (RRF, then the reranker).
        graph_event: GraphEvent | None = None
        graph_facts: list[GraphFact] = []
        graph_meta: dict[str, Any] | None = None
        if graph_enabled_for(settings, use_graph):
            started = time.perf_counter()
            graph = await retrieve_with_graph(
                deps.session_factory,
                user_id=user_id,
                workspace_id=workspace_id,
                query=retrieval_query(question, previous_question),
                hybrid=result,
                settings=settings,
                reranker=deps.reranker,
                top_k=settings.ask_max_evidence,
            )
            result = graph.result
            graph_facts = graph.facts if graph.context.used else []
            graph_event = GraphEvent(graph.context)
            graph_meta = {
                "used": graph.context.used,
                "entities": len(graph.context.entities),
                "facts": len(graph.context.facts),
            }
            span.set_attribute("ask.graph_ms", _ms(started))
            span.set_attribute("ask.graph_used", graph.context.used)

        screening = screening_mode(
            settings.safety_injection_screening, settings.safety_injection_action
        )
        evidence = build_evidence(
            usable_blocks(result, settings.ask_min_rerank_score),
            token_budget=settings.ask_context_token_budget,
            max_evidence=settings.ask_max_evidence,
            screening=screening,
        )
        screened = summarize_screening(evidence, screening)
        retrieval_meta = {"candidates": result.fused_candidates, "evidence": len(evidence)}
        if screened.flagged:
            # M8: flagged evidence is neutralized in build_evidence; one event per request.
            retrieval_meta["flagged_evidence"] = screened.flagged
            await record_ask_screening(
                deps.session_factory,
                user_id,
                workspace_id,
                screened,
                message_id=ids.assistant_message_id,
            )
        span.set_attribute("ask.evidence", len(evidence))
        yield RetrievalEvent(result.fused_candidates, len(evidence))
        if graph_event is not None:
            yield graph_event

        if not evidence:
            span.set_attribute("ask.empty_retrieval", True)
        if not evidence and mode == "grounded":
            message = await _finish(
                deps,
                user_id,
                workspace_id,
                ids,
                status="completed",
                content=NO_INFORMATION_ANSWER,
                metadata={
                    "confidence": "none",
                    "insufficient_evidence": True,
                    "rejected_citations": 0,
                    "retrieval": retrieval_meta,
                    **({"graph": graph_meta} if graph_meta is not None else {}),
                },
            )
            outcome = "abstained"
            _title_after_first_answer(deps, user_id, workspace_id, ids, question, message)
            yield DoneEvent(message)
            return

        web_outcome: WebSearchOutcome | None = None
        sources: list[WebSource] = []
        web_flagged = 0
        auto_web = (
            not web_requested
            and mode == "hybrid"
            and settings.web_search_auto
            and is_lookup_question(question)
            and (not evidence or not evidence_covers(question, [item.text for item in evidence]))
            and deps.web_search is not None
        )
        if web_requested or auto_web:
            yield StatusEvent("searching_web")
            started = time.perf_counter()
            if web_task is None and deps.web_search is not None:
                web_task = asyncio.ensure_future(deps.web_search.run(web_query))
            web_outcome = (
                await web_task
                if web_task is not None
                else WebSearchOutcome("unavailable", "", reason="web_search_unavailable")
            )
            sources, web_flagged = screen_web_sources(web_outcome.sources, screening)
            span.set_attribute("ask.web_ms", _ms(started))
            span.set_attribute("ask.web_sources", len(sources))
            yield WebSearchEvent(
                web_outcome.status,
                web_outcome.provider or None,
                [_web_source_out(source, cited=False) for source in sources],
            )

        yield StatusEvent("generating")
        if sources:
            prompt = build_web_messages(question, sources, evidence, history, style=style)
        elif not evidence:
            # Hybrid mode, nothing relevant in the workspace: a general answer, no evidence.
            prompt = build_general_messages(
                question, history, style=style, web_search_failed=web_outcome is not None
            )
        elif mode == "hybrid":
            prompt = build_hybrid_messages(question, evidence, history, style=style)
        else:
            prompt = build_messages(question, evidence, history, style=style)
        if graph_facts and evidence:
            # Untrusted, labelled section in the user message; the system prompt is unchanged.
            prompt = add_graph_section(prompt, graph_facts)
        if mode == "hybrid" and is_overview_question(question):
            async with tenant_transaction(deps.session_factory, user_id) as overview_session:
                titles = await recent_page_titles(overview_session, workspace_id)
            prompt = add_overview_section(prompt, titles)
        started = time.perf_counter()
        raw = ""
        usage: TokenUsage | None = None
        plan = plan_generation(settings, speed)
        llm = provider_for(deps.llm, plan)
        fallback = plan_generation(settings, "fast").model
        async with aclosing(
            _generate(llm, plan.model, prompt, stream, fallback if fallback != plan.model else None)
        ) as chunks:
            async for chunk in chunks:
                if isinstance(chunk, TokenUsage):
                    usage = chunk
                    continue
                raw += chunk
                partial.append(chunk)
                if stream:
                    yield DeltaEvent(chunk)
        span.set_attribute("ask.llm_ms", _ms(started))
        if not raw.strip():
            raise LLMEmptyResponseError  # noqa: TRY301

        # [W#] first (every marker not naming a supplied web source is removed), then [S#].
        web_answer = validate_web_citations(raw, {source.ref for source in sources})
        answer = validate_citations(web_answer.text, {item.label for item in evidence})
        rejected = answer.rejected + web_answer.rejected
        span.set_attribute("ask.rejected_citations", rejected)
        span.set_attribute("ask.cited", len(answer.cited))
        span.set_attribute("ask.web_cited", len(web_answer.cited))
        span.set_attribute("ask.answer_chars", len(answer.text))
        by_label = {item.label: item for item in evidence}
        grounded = bool(answer.cited)
        web_grounded = bool(web_answer.cited)
        metadata: dict[str, Any] = {
            "confidence": (answer.confidence or "low") if grounded or web_grounded else "low",
            "insufficient_evidence": not grounded,
            "rejected_citations": rejected,
            "retrieval": retrieval_meta,
            "generation": {"mode": plan.mode, "style": style, "model": plan.model},
        }
        if plan.reasoning_effort is not None:
            metadata["generation"]["reasoning_effort"] = plan.reasoning_effort
        if mode == "hybrid":
            # "general": no workspace or web fact was used (and none is claimed: every
            # marker that is not a supplied label was removed above).
            metadata["answer_mode"] = (
                "workspace" if grounded else "web" if web_grounded else "general"
            )
            if not grounded and not web_grounded:
                metadata["confidence"] = "none"
        if web_outcome is not None:
            cited_refs = set(web_answer.cited)
            metadata["web_search"] = {
                "status": web_outcome.status,
                "provider": web_outcome.provider or None,
                "results": len(sources),
                "pages_read": web_outcome.pages_read,
                "cited": len(cited_refs),
                "auto": auto_web,
                **({"flagged": web_flagged} if web_flagged else {}),
            }
            metadata["web_sources"] = [
                _web_source_out(source, cited=source.ref in cited_refs).model_dump(mode="json")
                for source in sources
            ]
        if graph_meta is not None:
            metadata["graph"] = graph_meta
        if usage is not None:
            metadata["usage"] = usage.model_dump()
            span.set_attribute("ask.prompt_tokens", usage.prompt_tokens)
            span.set_attribute("ask.completion_tokens", usage.completion_tokens)
        message = await _finish(
            deps,
            user_id,
            workspace_id,
            ids,
            status="completed",
            content=answer.text[:MAX_ANSWER_CHARS],
            metadata=metadata,
            citations=[to_new_citation(by_label[label]) for label in answer.cited],
        )
        outcome = "completed" if grounded or web_grounded or mode == "grounded" else "general"
        _title_after_first_answer(deps, user_id, workspace_id, ids, question, message)
        yield DoneEvent(message)
    except (asyncio.CancelledError, GeneratorExit):
        # Cancelled after the final update (client left right after ``done``): nothing to undo.
        if outcome == "failed":
            outcome = "cancelled"
        if ids is not None and outcome == "cancelled":
            with anyio.CancelScope(shield=True):
                await _finish_quietly(
                    deps,
                    user_id,
                    workspace_id,
                    ids,
                    "cancelled",
                    None,
                    "".join(partial),
                    retrieval_meta,
                )
        raise
    except AppError as exc:
        yield await _fail(
            deps,
            user_id,
            workspace_id,
            ids,
            exc.code,
            exc.message,
            exc.status_code,
            "".join(partial),
            retrieval_meta,
        )
    except Exception as exc:  # noqa: BLE001
        # Never log exc_info: driver errors can embed statement parameters (question text).
        logger.error(  # noqa: TRY400 - no exc_info on purpose
            "ask pipeline failed", extra={"error_type": type(exc).__name__}
        )
        yield await _fail(
            deps,
            user_id,
            workspace_id,
            ids,
            "internal_error",
            "An internal error occurred.",
            500,
            "".join(partial),
            retrieval_meta,
        )
    finally:
        if web_task is not None and not web_task.done():
            web_task.cancel()
            with anyio.CancelScope(shield=True), suppress(BaseException):
                await web_task
        span.set_attribute("ask.outcome", outcome)
        span.end()
        counts = {f"ask_{k}": v for k, v in retrieval_meta.items()}
        logger.info("ask finished", extra={"outcome": outcome, **counts})


def _title_after_first_answer(
    deps: AskDeps,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds,
    question: str,
    message: Message,
) -> None:
    """After the first stored answer, title the conversation in the background.

    Scheduled before ``done`` is yielded (a JSON caller stops iterating at ``done``); the
    task has its own transaction and never delays or fails the answer.
    """
    if not ids.needs_title or message.status != "completed":
        return
    try:
        schedule_title(
            title_provider(deps.settings, deps.llm, deps.title_llm),
            settings=deps.settings,
            session_factory=deps.session_factory,
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=ids.conversation_id,
            question=question,
            answer=message.content,
        )
    except Exception as exc:  # noqa: BLE001 - a title must never break an answer
        logger.warning("conversation title not scheduled", extra={"error_type": type(exc).__name__})


def _web_source_out(source: WebSource, *, cited: bool) -> WebSourceOut:
    return WebSourceOut(
        ref=source.ref, title=source.title, url=source.url, snippet=source.snippet, cited=cited
    )


async def _generate(
    llm: LLMProvider,
    model: str,
    prompt: Sequence[ChatMessage],
    stream: bool,
    fallback_model: str | None = None,
) -> AsyncGenerator[str | TokenUsage, None]:
    """One answer. When the model is rate limited before anything was produced and a
    different (smaller) model is available, the answer comes from that model instead: free
    tiers limit tokens per minute per model, so the user gets an answer, not an error."""
    produced = False
    try:
        async for chunk in _generate_once(llm, model, prompt, stream):
            produced = True
            yield chunk
    except LLMRateLimitedError:
        if produced or fallback_model is None:
            raise
        logger.info("answer model rate limited, using the fallback model")
        async for chunk in _generate_once(llm, fallback_model, prompt, stream):
            yield chunk


async def _generate_once(
    llm: LLMProvider, model: str, prompt: Sequence[ChatMessage], stream: bool
) -> AsyncGenerator[str | TokenUsage, None]:
    if not stream:
        if isinstance(llm, UsageAwareProvider):
            text, usage = await llm.complete_with_usage(prompt, model=model)
            yield text
            if usage is not None:
                yield usage
        else:
            yield await llm.complete(prompt, model=model)
        return
    chunks: AsyncIterator[str | TokenUsage]
    chunks = (
        llm.stream_with_usage(prompt, model=model)
        if isinstance(llm, UsageAwareProvider)
        else llm.stream(prompt, model=model)
    )
    try:
        async for chunk in chunks:
            yield chunk
    finally:
        close = getattr(chunks, "aclose", None)
        if close is not None:
            await close()


async def _retrieve_with_progress(
    deps: AskDeps, user_id: UUID, workspace_id: UUID, query: str
) -> AsyncIterator[StatusEvent | RetrievalResult]:
    """Run retrieval and relay the stages it reports while they start.

    ``retrieving`` is sent by the caller before this runs, so it is not repeated here;
    ``reranking`` is relayed from the retrieval service when a rerank really begins.
    """
    stages: asyncio.Queue[str] = asyncio.Queue()
    sent = {"retrieving"}

    async def on_stage(stage: str) -> None:
        stages.put_nowait(stage)

    async def work() -> RetrievalResult:
        async with tenant_transaction(deps.session_factory, user_id) as session:
            return await deps.retriever(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                query=query,
                top_k=deps.settings.ask_max_evidence,
                rerank=True,
                embedder=deps.embedder,
                reranker=deps.reranker,
                settings=deps.settings,
                on_stage=on_stage,
            )

    def fresh(stage: str) -> StatusEvent | None:
        if stage in sent or stage not in ("retrieving", "reranking"):
            return None
        sent.add(stage)
        return StatusEvent(stage)  # type: ignore[arg-type]

    task = asyncio.ensure_future(work())
    try:
        while not task.done():
            getter = asyncio.ensure_future(stages.get())
            await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
            if getter.done() and not getter.cancelled():
                event = fresh(getter.result())
                if event is not None:
                    yield event
            else:
                getter.cancel()
        while not stages.empty():
            event = fresh(stages.get_nowait())
            if event is not None:
                yield event
        yield task.result()
    finally:
        if not task.done():
            task.cancel()
            with anyio.CancelScope(shield=True), suppress(BaseException):
                await task


async def _finish(
    deps: AskDeps,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds,
    *,
    status: str,
    content: str,
    metadata: dict[str, Any],
    error_code: str | None = None,
    citations: Sequence[NewCitation] = (),
) -> Message:
    async with tenant_transaction(deps.session_factory, user_id) as session:
        message = await conversations.finish_assistant(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            ids=ids,
            status=status,
            content=content,
            metadata=metadata,
            error_code=error_code,
            citations=citations,
        )
    if message is None:
        raise AppError("The answer was already finalised.", code="conflict", status_code=409)
    return message


async def _finish_quietly(
    deps: AskDeps,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds,
    status: str,
    error_code: str | None,
    content: str,
    retrieval_meta: dict[str, int],
) -> None:
    try:
        await _finish(
            deps,
            user_id,
            workspace_id,
            ids,
            status=status,
            content=content[:MAX_ANSWER_CHARS],
            metadata={"retrieval": retrieval_meta},
            error_code=error_code,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(  # noqa: TRY400
            "could not finalise message", extra={"error_type": type(exc).__name__}
        )


async def _fail(
    deps: AskDeps,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds | None,
    code: str,
    message: str,
    status_code: int,
    content: str,
    retrieval_meta: dict[str, int],
) -> ErrorEvent:
    if ids is not None:
        await _finish_quietly(
            deps, user_id, workspace_id, ids, "failed", code, content, retrieval_meta
        )
    return ErrorEvent(code, message, status_code)

"""Assemble ``ToolContext.services`` for the agent worker, the MCP server and voice.

``build_tool_services(source)`` accepts either ``Settings`` (a worker process that has no
FastAPI app: providers are built lazily, models load on first use) or an object with the
``app.state`` attributes (``settings``, ``embedder``, ``reranker``, ``llm_provider``,
optional ``document_client``). Keys of the returned mapping:

* ``retrieval``: :class:`RetrievalDeps` (embedder, reranker, retriever, settings)
* ``llm``: the LLM provider (absent when the LLM is disabled; ``summarize_material`` then
  fails with ``service_unavailable``)
* ``documents``: a ``DocumentService`` (collab client)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from devasya_api.core.config import Settings
from devasya_api.documents.client import DocumentService, HttpDocumentClient
from devasya_api.knowledge.providers import (
    AsyncEmbedder,
    AsyncReranker,
    build_embedder,
    build_reranker,
)
from devasya_api.llm.factory import build_llm_provider
from devasya_api.llm.protocols import LLMProvider
from devasya_api.retrieval import retrieve
from devasya_api.retrieval.types import RetrievalResult

Retriever = Callable[..., Awaitable[RetrievalResult]]


@dataclass(frozen=True, slots=True)
class RetrievalDeps:
    """What the ``search_workspace`` tool needs: the M3 retrieval service and its providers."""

    settings: Settings
    embedder: AsyncEmbedder | None = None
    reranker: AsyncReranker | None = None
    retriever: Retriever = retrieve


def build_tool_services(
    source: Settings | Any,
    *,
    documents: DocumentService | None = None,
    llm: LLMProvider | None = None,
    embedder: AsyncEmbedder | None = None,
    reranker: AsyncReranker | None = None,
    retriever: Retriever | None = None,
) -> Mapping[str, Any]:
    """Services mapping for ``ToolContext(services=...)``. Overrides win (tests, fakes)."""
    if isinstance(source, Settings):
        settings = source
        embedder = embedder if embedder is not None else build_embedder(settings)
        reranker = reranker if reranker is not None else build_reranker(settings)
        llm = llm if llm is not None else build_llm_provider(settings)
    else:
        settings = source.settings
        embedder = embedder if embedder is not None else getattr(source, "embedder", None)
        reranker = reranker if reranker is not None else getattr(source, "reranker", None)
        llm = llm if llm is not None else getattr(source, "llm_provider", None)
        documents = documents or getattr(source, "document_client", None)
    services: dict[str, Any] = {
        "retrieval": RetrievalDeps(
            settings=settings,
            embedder=embedder,
            reranker=reranker,
            retriever=retriever or retrieve,
        ),
        "documents": documents or HttpDocumentClient(settings),
    }
    if llm is not None:
        services["llm"] = llm
    return services

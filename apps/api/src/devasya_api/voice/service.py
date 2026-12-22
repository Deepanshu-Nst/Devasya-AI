"""Wiring helpers: provider singletons and Ask dependencies from ``app.state``."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from devasya_api.ask.pipeline import AskDeps, Retriever
from devasya_api.core.config import Settings
from devasya_api.retrieval import retrieve
from devasya_api.voice.ports import AgentPort, ChangesetPort
from devasya_api.voice.providers.factory import VoiceProviders, build_providers


def get_providers(app: FastAPI) -> VoiceProviders:
    """One provider set per process (models load lazily on first use)."""
    providers: VoiceProviders | None = getattr(app.state, "voice_providers", None)
    if providers is None:
        settings: Settings = app.state.settings
        providers = build_providers(settings)
        app.state.voice_providers = providers
    return providers


def ask_deps(app: FastAPI) -> AskDeps | None:
    state: Any = app.state
    llm = getattr(state, "llm_provider", None)
    if llm is None:
        return None
    retriever: Retriever = getattr(state, "ask_retriever", None) or retrieve
    return AskDeps(
        settings=state.settings,
        session_factory=state.session_factory,
        llm=llm,
        retriever=retriever,
        embedder=getattr(state, "embedder", None),
        reranker=getattr(state, "reranker", None),
    )


def agent_port(app: FastAPI) -> AgentPort | None:
    port: AgentPort | None = getattr(app.state, "voice_agent_port", None)
    return port


def changeset_port(app: FastAPI) -> ChangesetPort | None:
    port: ChangesetPort | None = getattr(app.state, "voice_changeset_port", None)
    return port

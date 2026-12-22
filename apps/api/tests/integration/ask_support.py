"""Harness for the Ask / conversations integration tests (real Postgres, Redis and retrieval).

The LLM is a fake provider injected on ``app.state`` (the production wiring point). It
records every prompt so tests can assert what the model was allowed to see. Authentication
is the real JWT path; nothing here bypasses it or row level security.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import Response

from devasya_api.llm.errors import LLMTimeoutError, LLMUnavailableError
from devasya_api.llm.protocols import ChatMessage, TokenUsage
from tests.integration.conftest import Actor, Api
from tests.integration.knowledge_support import (
    Corpus,
    KnowledgeEnv,
    fake_reranker,
    seed_corpus,
)

QUESTION = "How does reciprocal rank fusion work?"
_LABEL = re.compile(r'<evidence id="(S\d+)"')


class FakeLLM:
    """Deterministic provider. ``mode``: cite, fabricate, error, error_mid, hold, lacks."""

    name = "fake"

    def __init__(self, mode: str = "cite") -> None:
        self.mode = mode
        self.calls: list[list[ChatMessage]] = []
        self.stream_closed = False
        self.streaming = asyncio.Event()
        self.report_usage = False

    def _answer(self, messages: Sequence[ChatMessage]) -> str:
        labels = _LABEL.findall(messages[-1].content)
        if self.mode == "lacks" or not labels:
            return "The notes do not say.\nConfidence: low"
        first = labels[0]
        if self.mode == "fabricate":
            return (
                f"Fusion merges rankings [{first}]. It was invented in 1999 [S99].\n"
                "Confidence: high"
            )
        return f"Reciprocal rank fusion merges the rankings [{first}].\nConfidence: high"

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        self.calls.append(list(messages))
        if self.mode == "error":
            raise LLMUnavailableError
        return self._answer(messages)

    async def stream(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> AsyncGenerator[str, None]:
        self.calls.append(list(messages))
        if self.mode == "error":
            raise LLMUnavailableError
        try:
            if self.mode == "hold":
                yield "Partial answer "
                self.streaming.set()
                await asyncio.Event().wait()
            if self.mode == "error_mid":
                yield "Half an answer "
                raise LLMTimeoutError
            for piece in re.findall(r"\S+\s*", self._answer(messages)):
                yield piece
        finally:
            self.stream_closed = True

    async def complete_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> tuple[str, TokenUsage | None]:
        text = await self.complete(messages, model=model)
        return text, TokenUsage(
            prompt_tokens=11, completion_tokens=7
        ) if self.report_usage else None

    async def stream_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> AsyncIterator[str | TokenUsage]:
        async with aclosing(self.stream(messages, model=model)) as pieces:
            async for piece in pieces:
                yield piece
        if self.report_usage:
            yield TokenUsage(prompt_tokens=11, completion_tokens=7)

    @property
    def prompt_text(self) -> str:
        return "\n".join(m.content for call in self.calls for m in call)


def parse_sse(body: str) -> list[tuple[str, Any]]:
    events: list[tuple[str, Any]] = []
    for frame in body.split("\n\n"):
        if not frame.strip() or frame.startswith(":"):
            continue
        name, data = "", ""
        for line in frame.split("\n"):
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        events.append((name, json.loads(data)))
    return events


@dataclass
class AskEnv:
    kenv: KnowledgeEnv
    corpus: Corpus
    llm: FakeLLM
    app: FastAPI
    api: Api
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def owner(self) -> Actor:
        return self.corpus.a.owner

    @property
    def ws(self) -> UUID:
        return self.corpus.a.workspace_id

    async def ask(
        self,
        actor: Actor | None = None,
        question: str = QUESTION,
        *,
        workspace_id: UUID | None = None,
        conversation_id: UUID | str | None = None,
        stream: bool = False,
    ) -> Response:
        actor = actor or self.owner
        body: dict[str, Any] = {"question": question}
        if conversation_id is not None:
            body["conversation_id"] = str(conversation_id)
        headers = dict(actor.headers)
        if stream:
            headers["Accept"] = "text/event-stream"
        return await self.api.client.post(
            f"/api/v1/workspaces/{workspace_id or self.ws}/ask", headers=headers, json=body
        )

    async def conversations(self, actor: Actor, workspace_id: UUID | None = None) -> list[Any]:
        r = await self.api.get(actor, f"/workspaces/{workspace_id or self.ws}/conversations")
        assert r.status_code == 200, r.text
        items: list[Any] = r.json()["items"]
        return items


@pytest.fixture
async def ask_env(kenv: KnowledgeEnv, make_actor: Any, app: FastAPI, api: Api) -> AskEnv:
    corpus = await seed_corpus(kenv, make_actor)
    settings = kenv.settings.model_copy(
        update={
            "ask_min_rerank_score": 0.5,
            "ask_rate_limit_per_minute": 1000,
            "llm_model": "fake-model",
            # The M3 contract tests below pin the grounded mode; hybrid has its own tests.
            "ask_answer_mode": "grounded",
        }
    )
    app.state.settings = settings
    app.state.reranker = fake_reranker(["reciprocal", "fusion", "budget", "zebra", "pasta"])
    llm = FakeLLM()
    app.state.llm_provider = llm
    return AskEnv(kenv, corpus, llm, app, api)

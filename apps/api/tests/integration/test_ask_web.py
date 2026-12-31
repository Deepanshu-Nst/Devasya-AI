"""Ask with web search, answer modes and styles (real Postgres, Redis, retrieval and HTTP).

The web search provider is a fake injected on ``app.state.web_search`` (the production
wiring point) and the LLM is the fake from ``ask_support``: nothing here touches the network.
"""

# ruff: noqa: F811

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from httpx import Response

from devasya_api.ask.prompt import (
    GENERAL_SYSTEM_PROMPT,
    STYLE_INSTRUCTIONS,
    WEB_SEARCH_FAILED_NOTE,
    WEB_SYSTEM_PROMPT,
)
from devasya_api.llm.protocols import ChatMessage
from devasya_api.web.service import WebSearchOutcome, WebSource
from tests.integration.ask_support import QUESTION, AskEnv, ask_env, parse_sse  # noqa: F401
from tests.integration.knowledge_support import fake_reranker, kenv  # noqa: F401

pytestmark = pytest.mark.integration

FEST = "do you know about quantica esports fest"
SOURCES = [
    WebSource(
        "W1",
        "Quantica - Esports Fest",
        "https://quantica.fun/",
        "Quantica is the esports fest of Rishihood University.",
        "Quantica is the esports fest of Rishihood University, held on 7-8 February 2026.",
    ),
    WebSource(
        "W2",
        "Rishihood University events",
        "https://rishihood.edu.in/events",
        "Campus events.",
        "Campus events including Quantica.",
    ),
]


class FakeWebSearch:
    provider = "fake"

    def __init__(self, outcome: WebSearchOutcome | None = None) -> None:
        self.outcome = outcome or WebSearchOutcome("ok", "fake", list(SOURCES), pages_read=2)
        self.queries: list[str] = []

    async def run(self, query: str) -> WebSearchOutcome:
        self.queries.append(query)
        return self.outcome


@pytest.fixture
def web(ask_env: AskEnv) -> AskEnv:
    settings = ask_env.app.state.settings
    # Manual web search by default here; the automatic path has its own test.
    ask_env.app.state.settings = settings.model_copy(
        update={"ask_answer_mode": "hybrid", "web_search_auto": False}
    )
    ask_env.app.state.web_search = FakeWebSearch()
    ask_env.app.state.reranker = fake_reranker(["xylophone"])  # nothing relevant in the notes
    models: list[str] = []
    ask_env.extra["models"] = models
    complete = ask_env.llm.complete

    async def recording_complete(messages: Sequence[ChatMessage], *, model: str) -> str:
        models.append(model)
        return await complete(messages, model=model)

    ask_env.llm.complete = recording_complete  # type: ignore[method-assign]
    return ask_env


def answer_with(env: AskEnv, text: str) -> None:
    def answer(messages: Sequence[ChatMessage]) -> str:
        return text

    env.llm._answer = answer  # type: ignore[method-assign]


def searcher(env: AskEnv) -> FakeWebSearch:
    search: FakeWebSearch = env.app.state.web_search
    return search


async def ask(env: AskEnv, *, stream: bool = False, **body: Any) -> Response:
    headers = dict(env.owner.headers)
    if stream:
        headers["Accept"] = "text/event-stream"
    payload = {"question": FEST, **body}
    return await env.api.client.post(
        f"/api/v1/workspaces/{env.ws}/ask", headers=headers, json=payload
    )


async def test_web_sources_are_cited_persisted_and_returned(web: AskEnv) -> None:
    answer_with(
        web,
        "Quantica is the esports fest of Rishihood University [W1], on 7-8 February 2026 "
        "[W1]. It has a huge prize pool [W9].\nConfidence: medium",
    )
    r = await ask(web, web_search=True)
    assert r.status_code == 200, r.text
    body = r.json()
    msg = body["assistant_message"]
    assert msg["content"] == (
        "Quantica is the esports fest of Rishihood University [W1], on 7-8 February 2026 "
        "[W1]. It has a huge prize pool."
    )
    assert msg["citations"] == []
    expected = [
        {
            "ref": "W1",
            "title": "Quantica - Esports Fest",
            "url": "https://quantica.fun/",
            "snippet": "Quantica is the esports fest of Rishihood University.",
            "cited": True,
        },
        {
            "ref": "W2",
            "title": "Rishihood University events",
            "url": "https://rishihood.edu.in/events",
            "snippet": "Campus events.",
            "cited": False,
        },
    ]
    assert msg["web_sources"] == expected
    meta = msg["metadata"]
    assert meta["web_sources"] == expected
    assert meta["answer_mode"] == "web"
    assert meta["confidence"] == "medium"
    assert meta["rejected_citations"] == 1  # [W9] was not a provided source
    assert meta["web_search"] == {
        "status": "ok",
        "provider": "fake",
        "results": 2,
        "pages_read": 2,
        "cited": 1,
        "auto": False,
    }
    assert meta["generation"] == {"mode": "auto", "style": "default", "model": "fake-model"}
    assert searcher(web).queries == [FEST]

    [call] = web.llm.calls
    assert call[0].content == WEB_SYSTEM_PROMPT
    user = call[-1].content
    assert '<web_result id="W1" title="Quantica - Esports Fest" url="https://quantica.fun/">' in (
        user
    )
    assert "7-8 February 2026" in user  # the page text, not only the snippet
    assert "<evidence " not in user

    # Reloading the conversation returns the same sources.
    detail = await web.api.get(
        web.owner, f"/workspaces/{web.ws}/conversations/{body['conversation_id']}"
    )
    assert detail.status_code == 200, detail.text
    stored = detail.json()["messages"][-1]
    assert stored["web_sources"] == expected
    assert stored["content"] == msg["content"]


async def test_web_search_streams_sources_before_tokens(web: AskEnv) -> None:
    answer_with(web, "Quantica is an esports fest [W2].")
    events = parse_sse((await ask(web, stream=True, web_search=True)).text)
    names = [name for name, _ in events]
    assert ("status", {"stage": "searching_web"}) in events
    web_event = next(data for name, data in events if name == "web_search")
    assert web_event["status"] == "ok"
    assert web_event["provider"] == "fake"
    assert [s["ref"] for s in web_event["sources"]] == ["W1", "W2"]
    assert names.index("web_search") < names.index("delta")
    assert names.index("retrieval") < names.index("web_search")
    final = events[-1]
    assert final[0] == "done"
    message = final[1]["message"]
    assert [(s["ref"], s["cited"]) for s in message["web_sources"]] == [
        ("W1", False),
        ("W2", True),
    ]
    assert message["content"] == "Quantica is an esports fest [W2]."


async def test_without_web_search_nothing_is_searched(web: AskEnv) -> None:
    answer_with(web, "I don't have reliable information about that [W1].")
    r = await ask(web)
    msg = r.json()["assistant_message"]
    assert searcher(web).queries == []
    assert msg["content"] == "I don't have reliable information about that."
    assert msg["web_sources"] == []
    assert "web_search" not in msg["metadata"]
    assert "web_sources" not in msg["metadata"]
    assert msg["metadata"]["answer_mode"] == "general"
    [call] = web.llm.calls
    assert call[0].content == GENERAL_SYSTEM_PROMPT
    assert "<web_result" not in call[-1].content
    assert WEB_SEARCH_FAILED_NOTE not in call[-1].content


async def test_workspace_and_web_citations_together(web: AskEnv) -> None:
    web.app.state.reranker = fake_reranker(["reciprocal", "fusion"])
    answer_with(web, "Your notes say fusion merges rankings [S1]. More on the web [W1][W5].")
    r = await ask(web, question=QUESTION, web_search=True)
    msg = r.json()["assistant_message"]
    assert [c["ref"] for c in msg["citations"]] == ["S1"]
    assert [s["ref"] for s in msg["web_sources"] if s["cited"]] == ["W1"]
    assert msg["metadata"]["answer_mode"] == "workspace"
    assert msg["metadata"]["rejected_citations"] == 1
    assert msg["content"] == "Your notes say fusion merges rankings [S1]. More on the web [W1]."
    [call] = web.llm.calls
    assert call[0].content == WEB_SYSTEM_PROMPT
    assert '<evidence id="S1"' in call[-1].content
    assert '<web_result id="W1"' in call[-1].content


async def test_failed_or_unavailable_search_falls_back_to_an_honest_general_answer(
    web: AskEnv,
) -> None:
    web.app.state.web_search = FakeWebSearch(WebSearchOutcome("failed", "fake", reason="timeout"))
    answer_with(web, "I don't have reliable information about Quantica.")
    msg = (await ask(web, web_search=True)).json()["assistant_message"]
    assert msg["status"] == "completed"
    assert msg["web_sources"] == []
    assert msg["metadata"]["web_search"]["status"] == "failed"
    assert msg["metadata"]["answer_mode"] == "general"
    [call] = web.llm.calls
    assert call[0].content == GENERAL_SYSTEM_PROMPT
    assert call[-1].content.startswith(WEB_SEARCH_FAILED_NOTE)

    web.app.state.web_search = None  # disabled on this server
    msg = (await ask(web, web_search=True)).json()["assistant_message"]
    assert msg["metadata"]["web_search"]["status"] == "unavailable"
    assert msg["status"] == "completed"


async def test_grounded_mode_never_searches(web: AskEnv) -> None:
    settings = web.app.state.settings
    web.app.state.settings = settings.model_copy(update={"ask_answer_mode": "grounded"})
    msg = (await ask(web, web_search=True)).json()["assistant_message"]
    assert searcher(web).queries == []
    assert "does not contain enough information" in msg["content"]


async def test_auto_web_search_for_general_questions_when_enabled(web: AskEnv) -> None:
    settings = web.app.state.settings
    web.app.state.settings = settings.model_copy(update={"web_search_auto": True})
    answer_with(web, "Quantica is at Rishihood University [W1].")
    msg = (await ask(web)).json()["assistant_message"]
    assert searcher(web).queries == [FEST]
    assert msg["metadata"]["web_search"]["auto"] is True
    assert msg["metadata"]["answer_mode"] == "web"

    # With relevant workspace evidence, auto mode does not search.
    web.app.state.reranker = fake_reranker(["reciprocal", "fusion"])
    await ask(web, question=QUESTION)
    assert searcher(web).queries == [FEST]


async def test_mode_and_style_choose_model_and_instruction(web: AskEnv) -> None:
    settings = web.app.state.settings
    web.app.state.settings = settings.model_copy(update={"llm_fast_model": "fake-fast"})
    msg = (await ask(web, mode="fast", style="concise")).json()["assistant_message"]
    assert web.extra["models"] == ["fake-fast"]
    assert msg["metadata"]["generation"] == {
        "mode": "fast",
        "style": "concise",
        "model": "fake-fast",
    }
    [call] = web.llm.calls
    assert call[0].content == GENERAL_SYSTEM_PROMPT + "\n" + STYLE_INSTRUCTIONS["concise"] + "\n"

    await ask(web, mode="deep", style="explanatory")
    # Not Groq/gpt-oss: deep uses LLM_MODEL and sends no reasoning_effort.
    assert web.extra["models"][-1] == "fake-model"


async def test_invalid_mode_or_style_is_rejected(web: AskEnv) -> None:
    for bad in ({"mode": "turbo"}, {"style": "pirate"}, {"web_search": "maybe"}):
        r = await ask(web, **bad)
        assert r.status_code == 422, r.text
    assert web.llm.calls == []


async def test_capabilities_report_web_search_and_modes(web: AskEnv) -> None:
    r = await web.api.get(web.owner, f"/workspaces/{web.ws}/capabilities")
    assert r.status_code == 200, r.text
    caps = r.json()
    assert caps["web_search"] == {
        "available": True,
        "reason": None,
        "code": None,
        "setup": None,
        "provider": "fake",
        "auto": False,
    }
    assert caps["ask_modes"] == ["auto", "fast", "deep"]
    assert caps["ask_styles"] == ["default", "concise", "formal", "explanatory"]

    web.app.state.web_search = None
    off = (await web.api.get(web.owner, f"/workspaces/{web.ws}/capabilities")).json()
    assert off["web_search"]["available"] is False
    assert off["web_search"]["code"] == "web_search_disabled"
    assert "WEB_SEARCH_PROVIDER" in off["web_search"]["setup"]
    assert "WEB_SEARCH_PROVIDER" not in off["web_search"]["reason"]

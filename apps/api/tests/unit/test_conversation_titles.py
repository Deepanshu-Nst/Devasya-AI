"""Automatic conversation titles: heuristic, cleaner, the "automatic only" rule, the LLM call."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import SecretStr

from devasya_api.ask import titles
from devasya_api.core.config import Settings
from devasya_api.llm.errors import LLMUnavailableError
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import ChatMessage
from devasya_api.services.conversation_titles import (
    FALLBACK_TITLE,
    GREETING_TITLE,
    clean_title,
    heuristic_title,
    is_automatic_title,
    title_from_question,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("hi", GREETING_TITLE),
        ("Hello!", GREETING_TITLE),
        ("  hey there  ", GREETING_TITLE),
        ("Good morning.", GREETING_TITLE),
        ("thanks!", "Thanks"),
        ("What is the deadline for the project submission next week?", "What is the deadline"),
        ("How does reciprocal rank fusion work?", "How does reciprocal rank fusion work"),
        ("summarise the Q3 plan. Then list risks.", "Summarise the Q3 plan"),
        ("Save: the root note", "Save: the root note"),
        ("\n\n  # Budget review\nmore lines", "Budget review"),
        ('"quoted words"', "Quoted words"),
        ("?!", FALLBACK_TITLE),
        ("", FALLBACK_TITLE),
    ],
)
def test_heuristic_title(text: str, expected: str) -> None:
    assert heuristic_title(text) == expected


def test_heuristic_title_is_bounded() -> None:
    title = heuristic_title("Supercalifragilisticexpialidocious " * 3 + "x" * 80)
    assert len(title) <= 60
    assert len(heuristic_title(" ".join(["word"] * 40)).split()) == 6


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Greeting", "Greeting"),
        ('"Project deadline overview."', "Project deadline overview"),
        ("Title: Reciprocal rank fusion basics", "Reciprocal rank fusion basics"),
        ("**Budget planning for Q3**\nExtra explanation", "Budget planning for Q3"),
        ("  `pto policy`  ", "Pto policy"),
        ("One two three four five six seven eight", "One two three four five six"),
        ("...", None),
        ("", None),
        ("\n\n", None),
    ],
)
def test_clean_title(raw: str, expected: str | None) -> None:
    assert clean_title(raw) == expected


def test_clean_title_is_at_most_sixty_chars() -> None:
    cleaned = clean_title("Extraordinarily " * 6)
    assert cleaned is not None
    assert len(cleaned) <= 60


def test_only_automatic_titles_count_as_replaceable() -> None:
    first = "What is the deadline for the project submission next week?"
    assert is_automatic_title("", first)
    assert is_automatic_title(heuristic_title(first), first)
    # Conversations titled before automatic titles carry the raw first message.
    assert is_automatic_title(title_from_question(first), first)
    # A title the user chose (renamed, or created with a title) is never replaced.
    assert not is_automatic_title("Launch planning", first)
    assert not is_automatic_title("Launch planning", None)
    assert is_automatic_title("", None)


def test_title_messages_are_small_and_drop_citation_markers() -> None:
    messages = titles.title_messages("q" * 2000, "Fusion merges rankings [S1] [S2]. " * 100)
    assert [m.role for m in messages] == ["system", "user"]
    assert "[S1]" not in messages[1].content
    assert len(messages[1].content) < 1500


class _Fake:
    name = "fake"

    def __init__(self, reply: str = "Deadline question", *, error: bool = False) -> None:
        self.reply = reply
        self.error = error
        self.delay = 0.0
        self.calls: list[list[ChatMessage]] = []

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        self.calls.append(list(messages))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise LLMUnavailableError
        return self.reply

    async def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]:
        yield await self.complete(messages, model=model)


async def test_generate_title_cleans_the_reply() -> None:
    llm = _Fake('"Deadline question."')
    assert await titles.generate_title(llm, "m", titles.title_messages("q", "a")) == (
        "Deadline question"
    )


async def test_generate_title_swallows_provider_errors_and_timeouts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    private_question = "secret question text"
    assert (
        await titles.generate_title(
            _Fake(error=True), "m", titles.title_messages(private_question, "a")
        )
        is None
    )
    monkeypatch.setattr(titles, "TITLE_TIMEOUT_SECONDS", 0.01)
    slow = _Fake()
    slow.delay = 1.0
    assert await titles.generate_title(slow, "m", titles.title_messages("q", "a")) is None
    assert private_question not in caplog.text


def _settings(**update: object) -> Settings:
    return Settings(_env_file=None, app_env="test").model_copy(update=update)  # type: ignore[call-arg]


def test_title_provider_respects_the_setting_and_limits() -> None:
    fake = _Fake()
    assert titles.title_provider(_settings(conversation_titles_llm=False), fake, fake) is None
    assert titles.title_provider(_settings(), fake, fake) is fake
    # Unknown providers (fakes, evaluation wrappers) are not reused for titles.
    assert titles.title_provider(_settings(), fake) is None
    real = OpenAICompatibleProvider(
        name="openai",
        base_url="https://llm.example/v1",
        api_key=SecretStr("k"),
        temperature=0.7,
        max_tokens=800,
        timeout_seconds=60,
        max_retries=2,
    )
    tuned = titles.title_provider(_settings(), real)
    assert isinstance(tuned, OpenAICompatibleProvider)
    assert tuned is not real
    assert tuned._max_tokens == titles.TITLE_MAX_TOKENS
    assert tuned._temperature == 0.0
    assert tuned._max_retries == 0
    assert tuned._timeout == titles.TITLE_TIMEOUT_SECONDS
    assert tuned._url == "https://llm.example/v1/chat/completions"


def test_a_sentence_reply_is_not_cut_into_a_title() -> None:
    from devasya_api.services.conversation_titles import clean_title

    reply = "The workspace does not contain any information about the budget for Atlas."
    assert clean_title(reply) is None
    assert clean_title("Atlas budget question") == "Atlas budget question"


def test_title_model_defaults_to_a_small_model_on_groq() -> None:
    from devasya_api.ask.titles import GROQ_TITLE_MODEL, title_model
    from devasya_api.core.config import Settings

    groq = Settings(llm_provider="groq", llm_model="openai/gpt-oss-120b", llm_api_key="x")
    assert title_model(groq) == GROQ_TITLE_MODEL
    other = Settings(llm_provider="openai_compatible", llm_model="m", llm_base_url="http://x/v1")
    assert title_model(other) == "m"
    pinned = groq.model_copy(update={"conversation_title_model": "custom"})
    assert title_model(pinned) == "custom"


def test_conversational_openers_are_dropped_from_heuristic_titles() -> None:
    from devasya_api.services.conversation_titles import heuristic_title

    assert heuristic_title("do you know about quantica esports fest") == "Quantica esports fest"
    assert heuristic_title("Can you tell me about the Atlas deadline?") == "The Atlas deadline"


async def test_a_rate_limited_title_is_retried_once(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from devasya_api.ask import titles
    from devasya_api.llm.errors import LLMRateLimitedError

    async def instant(_s: float) -> None:
        return None

    monkeypatch.setattr(titles.asyncio, "sleep", instant)

    class Flaky:
        calls = 0

        async def complete(self, messages, *, model):  # type: ignore[no-untyped-def]
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise LLMRateLimitedError
            return "Quantica esports fest"

    assert await titles.generate_title(Flaky(), "m", []) == "Quantica esports fest"  # type: ignore[arg-type]
    assert Flaky.calls == 2

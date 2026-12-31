"""Spans and logs from an Ask request carry counts and latencies only."""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from devasya_api.ask import pipeline
from tests.integration.ask_support import QUESTION, AskEnv, ask_env  # noqa: F401
from tests.integration.knowledge_support import kenv  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def exporter(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    """A private tracer provider: no process-global OpenTelemetry state is touched."""
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    monkeypatch.setattr(pipeline, "tracer", provider.get_tracer("test"))
    return exp


async def test_no_question_evidence_or_answer_in_spans_or_logs(
    exporter: InMemorySpanExporter,
    ask_env: AskEnv,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    assert (await ask_env.ask()).status_code == 200
    assert (await ask_env.ask(stream=True)).status_code == 200
    spans = exporter.get_finished_spans()
    pipeline = [s for s in spans if s.name == "ask.pipeline"]
    assert len(pipeline) == 2
    attrs: dict[str, object] = dict(pipeline[0].attributes or {})
    assert attrs["ask.outcome"] == "completed"
    assert int(str(attrs["ask.evidence"])) >= 1
    assert {"ask.llm_ms", "ask.retrieval_ms"} <= attrs.keys()
    secrets = ["reciprocal rank fusion", "merges the rankings", "sk-"]
    blob = " ".join(str(v) for span in spans for v in (span.attributes or {}).values()).lower()
    blob += " ".join(str(span.events) for span in spans).lower()
    for secret in secrets:
        assert secret not in blob
    assert QUESTION.lower() not in blob
    logs = caplog.text.lower()
    assert QUESTION.lower() not in logs
    assert "merges the rankings" not in logs

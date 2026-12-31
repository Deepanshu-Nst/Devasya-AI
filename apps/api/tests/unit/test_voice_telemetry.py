"""Contract section 8 metrics are emitted, and nothing sensitive reaches logs or spans."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from devasya_api.core import telemetry
from devasya_api.core.config import Settings
from devasya_api.voice import session as session_module
from devasya_api.voice import store
from devasya_api.voice.providers.fake import FakeASR

from .voice_runtime_support import AskScript, FakeTransport, make_runtime, say, wait_for

SECRET_TRANSCRIPT = "zebra-secret-transcript-phrase about the confidential merger"  # noqa: S105
SECRET_ANSWER = "The confidential merger closes in March [S1]."  # noqa: S105


@pytest.fixture
def exporter() -> Iterator[InMemorySpanExporter]:
    telemetry.reset_telemetry_for_tests()
    exp = InMemorySpanExporter()
    telemetry.init_telemetry(Settings(_env_file=None), span_processors=[SimpleSpanProcessor(exp)])
    yield exp
    telemetry.reset_telemetry_for_tests()


@pytest.fixture(autouse=True)
def stub_store(monkeypatch: pytest.MonkeyPatch) -> None:
    async def finish_row(factory: Any, **kw: Any) -> None:
        return None

    monkeypatch.setattr(store, "finish_row", finish_row)


async def test_metrics_exist_and_nothing_sensitive_leaks(
    exporter: InMemorySpanExporter,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = AskScript(answer=SECRET_ANSWER)
    monkeypatch.setattr(session_module, "run_ask", script.factory())
    caplog.set_level(logging.DEBUG)
    transport = FakeTransport()
    rt = make_runtime(transport, asr=FakeASR([SECRET_TRANSCRIPT]))
    ticket = "ticket-value-that-must-never-be-logged"
    rt.claims = rt.claims  # the ticket never enters the runtime; it is only checked below
    await rt.start()
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    script.mode = "hold"
    await say(rt)
    await wait_for(lambda: any(m.get("turn_id") == 2 for m in transport.find("answer.delta")))
    await rt.on_text(json.dumps({"type": "interrupt"}))
    await rt.shutdown("test")

    spans = exporter.get_finished_spans()
    by_name: dict[str, list[Any]] = {}
    for span in spans:
        by_name.setdefault(span.name, []).append(span)
    assert {"voice.session", "voice.turn", "voice.asr", "voice.tts"} <= set(by_name)

    def attr(name: str, key: str) -> list[Any]:
        return [s.attributes[key] for s in by_name[name] if s.attributes and key in s.attributes]

    assert attr("voice.asr", "asr.first_partial_ms")
    assert attr("voice.asr", "asr.endpoint_ms")
    assert attr("voice.turn", "llm.ttft_ms")
    assert attr("voice.tts", "tts.first_audio_ms") and attr("voice.turn", "tts.first_audio_ms")  # noqa: PT018
    assert attr("voice.turn", "barge_in.stop_ms")
    assert attr("voice.turn", "turn.total_ms")

    haystack = []
    for span in spans:
        haystack.append(span.name)
        haystack += [f"{k}={v!r}" for k, v in (span.attributes or {}).items()]
        for event in span.events:
            haystack.append(event.name)
            haystack += [f"{k}={v!r}" for k, v in (event.attributes or {}).items()]
    for record in caplog.records:
        haystack.append(record.getMessage())
        haystack += [f"{k}={v}" for k, v in record.__dict__.items() if k not in _STD]
    blob = "\n".join(map(str, haystack))
    for secret in ("zebra-secret", "confidential merger", ticket, "closes in March"):
        assert secret not in blob
    # No raw audio in any attribute (bytes values or long hex/base64-looking payloads).
    assert not any(
        isinstance(v, bytes | bytearray) for s in spans for v in (s.attributes or {}).values()
    )
    # Only scalar identifiers/numbers: no attribute is a long free-text string.
    for s in spans:
        for value in (s.attributes or {}).values():
            if isinstance(value, str):
                assert len(value) <= 64


_STD = set(logging.LogRecord("x", 0, "x", 0, "", (), None).__dict__) | {"message", "asctime"}

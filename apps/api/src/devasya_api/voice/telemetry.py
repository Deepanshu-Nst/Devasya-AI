"""Voice telemetry (contract section 8): spans plus metric attributes. Only ids, counts and
durations are recorded; never audio, transcripts or tickets."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry.trace import Span

tracer = trace.get_tracer("devasya_api.voice")


def now() -> float:
    return time.perf_counter()


def ms_since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


@dataclass
class TurnMetrics:
    """Latency metrics for one turn; ``None`` until measured."""

    asr_first_partial_ms: float | None = None
    asr_endpoint_ms: float | None = None
    llm_ttft_ms: float | None = None
    tts_first_audio_ms: float | None = None
    barge_in_stop_ms: float | None = None
    turn_total_ms: float | None = None
    extra: dict[str, float] = field(default_factory=dict)

    def as_attributes(self) -> dict[str, float]:
        mapping = {
            "asr.first_partial_ms": self.asr_first_partial_ms,
            "asr.endpoint_ms": self.asr_endpoint_ms,
            "llm.ttft_ms": self.llm_ttft_ms,
            "tts.first_audio_ms": self.tts_first_audio_ms,
            "barge_in.stop_ms": self.barge_in_stop_ms,
            "turn.total_ms": self.turn_total_ms,
        }
        return {k: v for k, v in mapping.items() if v is not None}


def set_metrics(span: Span, metrics: TurnMetrics) -> None:
    for key, value in metrics.as_attributes().items():
        span.set_attribute(key, value)

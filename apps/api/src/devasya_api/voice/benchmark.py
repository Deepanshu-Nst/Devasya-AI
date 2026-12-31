"""Voice latency benchmark with REAL local providers and synthesized speech.

``python -m devasya_api.voice.benchmark`` (via ``make voice-benchmark``) measures, per sample:

* ``asr.first_partial_ms``   first audio pushed -> first partial transcript,
* ``asr.endpoint_ms``        end of utterance (endpointer decision) -> final transcript,
* ``tts.first_audio_ms``     synthesis request -> first PCM chunk,
* ``barge_in.stop_ms``       user speech detected while the assistant is speaking ->
                             ``turn.interrupted`` sent (audio stops at that instant),
* WER of the final transcript against the text that was synthesized.

Speech is generated with the macOS ``say`` + ``afconvert`` tools (the committed fixture is the
fallback). The report goes to a NEW directory ``ml/evaluation/reports/voice-<timestamp>/``;
existing reports are never touched. Fake providers are refused here: results must come from the
real models, and the report labels every provider.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from devasya_api.core.config import Settings
from devasya_api.voice.providers.factory import build_providers
from devasya_api.voice.session import VoiceRuntime
from devasya_api.voice.tickets import TicketClaims
from devasya_api.voice.vad import Endpointer, SpeechAudio, SpeechEnd, SpeechStart

PHRASES = [
    "What is reciprocal rank fusion?",
    "How do I rename a page in the workspace?",
    "Summarize the quarterly planning notes for me.",
    "Which pages mention the onboarding checklist?",
    "Create a new page called meeting notes.",
]
ANSWER = (
    "Reciprocal rank fusion merges several ranked lists into one by adding the inverse "
    "of each item's rank. It is simple and works well without tuning. "
    "Pages that rank high in more than one list rise to the top."
)
REPO = Path(__file__).resolve().parents[5]


def synthesize_phrase(text: str, directory: Path, index: int) -> bytes:
    """16 kHz mono PCM16 of ``text`` using macOS ``say``; raises if unavailable."""
    aiff, wav = directory / f"p{index}.aiff", directory / f"p{index}.wav"
    subprocess.run(["say", "-o", str(aiff), text], check=True)  # noqa: S603, S607
    subprocess.run(  # noqa: S603
        ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)],  # noqa: S607
        check=True,
    )
    from devasya_ml.speech.audio import read_wav_pcm16

    pcm, rate = read_wav_pcm16(wav)
    assert rate == 16000  # noqa: S101
    return pcm


def load_samples(directory: Path) -> tuple[list[tuple[str, bytes]], str]:
    if shutil.which("say") and shutil.which("afconvert"):
        return [(t, synthesize_phrase(t, directory, i)) for i, t in enumerate(PHRASES)], "macos-say"
    from devasya_ml.speech.audio import read_wav_pcm16

    fixture = REPO / "apps/api/tests/fixtures/voice/question.wav"
    return [("What is reciprocal rank fusion?", read_wav_pcm16(fixture)[0])], "fixture"


class Recorder:
    def __init__(self) -> None:
        self.log: list[tuple[float, str, Any]] = []

    async def send_text(self, data: str) -> None:
        self.log.append((time.perf_counter(), "text", json.loads(data)))

    async def send_bytes(self, data: bytes) -> None:
        self.log.append((time.perf_counter(), "audio", len(data)))

    async def close(self, code: int = 1000) -> None:
        return None

    def first(self, kind: str) -> float | None:
        for t, k, p in self.log:
            if k == "text" and p.get("type") == kind:
                return t
        return None


async def bench_asr(
    settings: Settings, samples: list[tuple[str, bytes]], repeats: int
) -> dict[str, Any]:
    from devasya_ml.speech.metrics import summarize_latency, wer

    providers = build_providers(settings)
    assert providers.asr is not None and providers.tts is not None  # noqa: PT018, S101
    await providers.asr.warm()
    vad = providers.vad
    first_partial: list[float] = []
    endpoint: list[float] = []
    wers: list[float] = []
    details: list[dict[str, Any]] = []
    for _ in range(repeats):
        for text, pcm in samples:
            stream = providers.asr.create_stream()
            ep = Endpointer(
                vad.create_stream(),
                threshold=settings.voice_vad_threshold,
                min_speech_ms=settings.voice_min_speech_ms,
                endpoint_silence_ms=settings.voice_endpoint_silence_ms,
            )
            marks: dict[str, float] = {}

            async def on_partial(_t: str, marks: dict[str, float] = marks) -> None:
                marks.setdefault("partial", time.perf_counter())

            audio = (
                b"\x00" * 16000 + pcm + b"\x00" * (32 * settings.voice_endpoint_silence_ms + 4000)
            )
            started = False
            final = ""
            for i in range(0, len(audio), 640):
                for ev in ep.feed(audio[i : i + 640]):
                    if isinstance(ev, SpeechStart):
                        marks["start"] = time.perf_counter()
                        await stream.start_utterance("b", on_partial)
                        await stream.push(ev.audio)
                        started = True
                    elif isinstance(ev, SpeechAudio) and started:
                        await stream.push(ev.audio)
                    elif isinstance(ev, SpeechEnd) and started:
                        marks["end"] = time.perf_counter()
                        final = await stream.finalize()
                        marks["final"] = time.perf_counter()
                        started = False
                await asyncio.sleep(0.02)  # real-time pacing, like a microphone
            await stream.close()
            if "partial" in marks:
                first_partial.append((marks["partial"] - marks["start"]) * 1000)
            if "end" in marks:
                endpoint.append((marks["final"] - marks["end"]) * 1000)
            sample_wer = wer(text, final)
            wers.append(sample_wer)
            details.append({"reference_chars": len(text), "wer": round(sample_wer, 3)})
    return {
        "provider": providers.asr.name,
        "model": providers.asr.model,
        "vad": vad.name,
        "is_fake": providers.asr.name == "fake",
        "first_partial_ms": _summary(summarize_latency(first_partial), first_partial),
        "end_of_utterance_to_final_ms": _summary(summarize_latency(endpoint), endpoint),
        "wer_mean": round(sum(wers) / len(wers), 4) if wers else None,
        "samples": details,
    }


def _summary(summary: Any, values: list[float]) -> dict[str, Any]:
    return {
        "count": summary.count,
        "p50": summary.p50,
        "p95": summary.p95,
        "max": summary.max,
        "values": [round(v, 1) for v in values],
    }


async def bench_tts(settings: Settings, repeats: int) -> dict[str, Any]:
    from devasya_ml.speech.metrics import summarize_latency

    providers = build_providers(settings)
    tts = providers.tts
    assert tts is not None  # noqa: S101
    await tts.warm()
    values: list[float] = []
    sentences = ["Reciprocal rank fusion merges several ranked lists.", "It is simple and robust."]
    for _ in range(repeats):
        for sentence in sentences:
            t0 = time.perf_counter()
            async for _chunk in tts.stream(sentence):
                values.append((time.perf_counter() - t0) * 1000)
                break
    return {
        "provider": tts.name,
        "sample_rate": tts.sample_rate,
        "is_fake": tts.name == "fake",
        "first_audio_ms": _summary(summarize_latency(values), values),
    }


async def bench_barge_in(settings: Settings, speech: bytes, repeats: int) -> dict[str, Any]:
    from devasya_ml.speech.metrics import summarize_latency

    providers = build_providers(settings)
    await providers.tts.warm()  # type: ignore[union-attr]
    await providers.asr.warm()  # type: ignore[union-attr]
    stops: list[float] = []
    wall: list[float] = []
    for _ in range(repeats):
        recorder = Recorder()
        runtime = VoiceRuntime(
            transport=recorder,
            claims=TicketClaims(uuid4(), uuid4(), uuid4()),
            mode="ask",
            conversation_id=None,
            settings=settings,
            providers=providers,
            session_factory=None,  # type: ignore[arg-type]
            ask_deps=lambda: None,
        )

        async def no_persist(*_a: Any, **_k: Any) -> None:
            return None

        runtime._persist_end = no_persist  # type: ignore[method-assign]
        await runtime.start()

        async def speak(turn: Any, queue: asyncio.Queue[str | None]) -> None:
            for sentence in ANSWER.split(". "):
                await queue.put(sentence.strip() + ".")

        runtime._begin_turn("ask", "bench", speak)
        deadline = time.perf_counter() + 20
        while (  # noqa: ASYNC110
            not any(k == "audio" for _t, k, _p in recorder.log) and time.perf_counter() < deadline
        ):
            await asyncio.sleep(0.01)
        speak_started = time.perf_counter()
        for i in range(0, len(speech), 640):  # the user talks over the assistant
            runtime.on_audio(speech[i : i + 640])
            if recorder.first("turn.interrupted") is not None:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        interrupted = recorder.first("turn.interrupted")
        turn = runtime.last_turn_metrics
        if interrupted is not None and turn is not None and turn.barge_in_stop_ms is not None:
            stops.append(turn.barge_in_stop_ms)
            wall.append((interrupted - speak_started) * 1000)
        await runtime.shutdown("benchmark")
    return {
        "stop_ms_after_detection": _summary(summarize_latency(stops), stops),
        "speech_start_to_interrupted_ms": _summary(summarize_latency(wall), wall),
        "note": "stop_ms_after_detection: VAD decision -> turn.interrupted sent (server audio "
        "stops at that instant). speech_start_to_interrupted_ms includes the "
        f"{settings.voice_barge_in_min_speech_ms} ms minimum speech.",
    }


def _machine() -> dict[str, Any]:
    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": __import__("os").cpu_count(),
    }


async def main_async(args: argparse.Namespace) -> int:
    settings = Settings(
        _env_file=None,
        app_env="development",
        voice_asr_provider="local",
        voice_tts_provider="local",
        voice_partial_interval_ms=args.partial_interval_ms,
    )
    providers = build_providers(settings)
    if not providers.available:
        print("voice-benchmark: local providers unavailable: " + "; ".join(providers.missing()))
        print("Install with: cd apps/api && uv sync --extra inference --extra speech")
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        samples, source = load_samples(Path(tmp))
    report: dict[str, Any] = {
        "kind": "voice-benchmark",
        "created_at": datetime.now(UTC).isoformat(),
        "fake_providers": False,
        "audio_source": source,
        "repeats": args.repeats,
        "settings": {
            "vad": settings.voice_vad,
            "endpoint_silence_ms": settings.voice_endpoint_silence_ms,
            "min_speech_ms": settings.voice_min_speech_ms,
            "partial_interval_ms": settings.voice_partial_interval_ms,
            "asr_model": settings.voice_asr_model,
            "asr_compute_type": settings.voice_asr_compute_type,
        },
        "machine": _machine(),
    }
    report["asr"] = await bench_asr(settings, samples, args.repeats)
    report["tts"] = await bench_tts(settings, args.repeats)
    report["barge_in"] = await bench_barge_in(settings, samples[0][1], args.repeats)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.output or REPO / "ml" / "evaluation" / "reports" / f"voice-{stamp}"
    out.mkdir(parents=True, exist_ok=False)  # never overwrite an existing report directory
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(_headline(report), indent=2))
    print(f"report: {out / 'report.json'}")
    return 0


def _headline(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "providers": {
            "asr": f"{report['asr']['provider']}:{report['asr']['model']}",
            "tts": report["tts"]["provider"],
            "vad": report["asr"]["vad"],
            "fake": False,
        },
        "asr.first_partial_ms": {k: report["asr"]["first_partial_ms"][k] for k in ("p50", "p95")},
        "asr.endpoint_to_final_ms": {
            k: report["asr"]["end_of_utterance_to_final_ms"][k] for k in ("p50", "p95")
        },
        "asr.wer_mean": report["asr"]["wer_mean"],
        "tts.first_audio_ms": {k: report["tts"]["first_audio_ms"][k] for k in ("p50", "p95")},
        "barge_in.stop_ms": {
            k: report["barge_in"]["stop_ms_after_detection"][k] for k in ("p50", "p95")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--partial-interval-ms", type=int, default=700)
    parser.add_argument("--output", type=Path, default=None)
    sys.exit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()

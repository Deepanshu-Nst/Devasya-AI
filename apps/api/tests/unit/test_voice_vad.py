"""VAD + endpointing on real speech (fixture), silence and noise."""

from __future__ import annotations

import pytest

from devasya_api.voice.providers.local import SileroVAD
from devasya_api.voice.vad import (
    Endpointer,
    EnergyVAD,
    SpeechAudio,
    SpeechEnd,
    SpeechStart,
    VadEvent,
)

from .voice_support import HAS_SPEECH_EXTRA, frames, noise_pcm, silence_pcm, speech_pcm


def make(kind: str, **kw: int) -> Endpointer:
    stream = SileroVAD().create_stream() if kind == "silero" else EnergyVAD().create_stream()
    return Endpointer(stream, **kw)


def run(ep: Endpointer, pcm: bytes) -> list[VadEvent]:
    out: list[VadEvent] = []
    for f in frames(pcm):
        out.extend(ep.feed(f))
    return out


KINDS = [
    "energy",
    pytest.param("silero", marks=pytest.mark.skipif(not HAS_SPEECH_EXTRA, reason="speech extra")),
]


@pytest.mark.parametrize("kind", KINDS)
def test_real_speech_yields_one_utterance_and_only_speech_audio(kind: str) -> None:
    ep = make(kind)
    stream = silence_pcm(1500) + speech_pcm() + silence_pcm(1500)
    events = run(ep, stream)
    starts = [e for e in events if isinstance(e, SpeechStart)]
    ends = [e for e in events if isinstance(e, SpeechEnd)]
    assert len(starts) == 1 and len(ends) == 1 and ends[0].reason == "silence"  # noqa: PT018
    sent = len(starts[0].audio) + sum(len(e.audio) for e in events if isinstance(e, SpeechAudio))
    speech_bytes = len(speech_pcm())
    # Everything handed to ASR: the speech, the pre-roll and the bounded trailing silence.
    assert speech_bytes * 0.8 < sent < speech_bytes + 32000 * 1.6
    assert sent < len(stream) - 32000  # leading silence was dropped


@pytest.mark.parametrize("kind", KINDS)
def test_preroll_keeps_the_first_syllable(kind: str) -> None:
    ep = make(kind)
    events = run(ep, silence_pcm(800) + speech_pcm() + silence_pcm(1200))
    start = next(e for e in events if isinstance(e, SpeechStart))
    # The start event replays the audio that triggered it plus the pre-roll, so it holds at
    # least min_speech (250 ms) of audio and begins before the detection point.
    assert len(start.audio) >= 16 * 250 * 2
    full = start.audio + b"".join(e.audio for e in events if isinstance(e, SpeechAudio))
    # the utterance must contain the whole recorded speech
    assert len(full) >= len(speech_pcm()) * 0.95


@pytest.mark.parametrize("kind", KINDS)
def test_silence_never_triggers(kind: str) -> None:
    assert run(make(kind), silence_pcm(10_000)) == []


@pytest.mark.parametrize("kind", KINDS)
def test_stationary_noise_never_triggers(kind: str) -> None:
    assert run(make(kind), noise_pcm(10_000, rms=0.01)) == []


def test_energy_noise_floor_adapts_to_louder_background() -> None:
    ep = make("energy")
    # 6 s of steady 2 % RMS noise: the floor rises and no speech is reported.
    assert run(ep, noise_pcm(6000, rms=0.02)) == []


@pytest.mark.parametrize("kind", KINDS)
def test_short_click_is_ignored(kind: str) -> None:
    ep = make(kind)
    click = speech_pcm()[: 16 * 100 * 2]  # 100 ms < min_speech_ms
    assert run(ep, silence_pcm(500) + click + silence_pcm(1500)) == []


def test_max_utterance_length_forces_an_end() -> None:
    ep = make("energy", max_utterance_ms=3000)
    long_speech = speech_pcm() * 4  # ~9 s of speech, no pause
    events = run(ep, long_speech)
    assert any(isinstance(e, SpeechEnd) and e.reason == "max_length" for e in events)


def test_endpoint_silence_is_respected() -> None:
    ep = make("energy", endpoint_silence_ms=1200)
    events = run(ep, speech_pcm() + silence_pcm(900))
    assert not any(isinstance(e, SpeechEnd) for e in events)
    events += run(ep, silence_pcm(800))
    assert any(isinstance(e, SpeechEnd) for e in events)


def test_two_utterances_are_separated() -> None:
    ep = make("energy")
    events = run(ep, speech_pcm() + silence_pcm(1200) + speech_pcm() + silence_pcm(1200))
    assert sum(isinstance(e, SpeechStart) for e in events) == 2
    assert sum(isinstance(e, SpeechEnd) for e in events) == 2


def test_odd_sized_frames_are_reassembled() -> None:
    ep = make("energy")
    pcm = silence_pcm(500) + speech_pcm() + silence_pcm(1200)
    events: list[VadEvent] = []
    for i in range(0, len(pcm), 333):  # deliberately misaligned chunks
        events.extend(ep.feed(pcm[i : i + 333]))
    assert sum(isinstance(e, SpeechStart) for e in events) == 1

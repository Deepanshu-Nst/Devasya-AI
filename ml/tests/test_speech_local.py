"""Real local speech models (skipped when the speech extra or model files are absent)."""

import importlib.util
from pathlib import Path

import pytest

from devasya_ml.speech import pcm16_to_float32, read_wav_pcm16, wer

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "apps/api/tests/fixtures/voice/question.wav"
KOKORO = Path.home() / ".cache" / "devasya" / "kokoro"
HAS = importlib.util.find_spec("faster_whisper") is not None


@pytest.mark.skipif(not HAS, reason="speech extra not installed")
def test_whisper_transcribes_real_speech() -> None:
    from devasya_ml.speech.whisper import WhisperTranscriber

    pcm, _ = read_wav_pcm16(FIXTURE)
    text = WhisperTranscriber().transcribe(pcm16_to_float32(pcm))
    assert wer("What is reciprocal rank fusion?", text) <= 0.2


@pytest.mark.skipif(not HAS, reason="speech extra not installed")
def test_silero_stream_separates_speech_from_silence() -> None:
    import numpy as np

    from devasya_ml.speech.silero import WINDOW, SileroStream

    pcm, _ = read_wav_pcm16(FIXTURE)
    audio = pcm16_to_float32(pcm)
    stream = SileroStream()
    probs = [
        stream.probability(audio[i : i + WINDOW]) for i in range(0, len(audio) - WINDOW, WINDOW)
    ]
    assert max(probs) > 0.8
    stream.reset()
    silence = np.zeros(WINDOW, dtype=np.float32)
    assert all(stream.probability(silence) < 0.2 for _ in range(10))


@pytest.mark.skipif(
    not (HAS and (KOKORO / "kokoro-v1.0.int8.onnx").exists()), reason="Kokoro models missing"
)
def test_kokoro_synthesizes_24k_audio() -> None:
    from devasya_ml.speech.kokoro import KokoroSynthesizer, missing_model_files

    assert missing_model_files(KOKORO) == []
    samples = KokoroSynthesizer(KOKORO).synthesize("Hello there.")
    assert samples.size > 24000 * 0.4 and float(abs(samples).max()) > 0.05


def test_kokoro_reports_missing_files(tmp_path: Path) -> None:
    from devasya_ml.speech.kokoro import KokoroSynthesizer
    from devasya_ml.speech.whisper import SpeechExtraMissingError

    with pytest.raises(SpeechExtraMissingError):
        KokoroSynthesizer(tmp_path).load()

import math
from pathlib import Path

import numpy as np
import pytest

from devasya_ml.speech import (
    float32_to_pcm16,
    pcm16_to_float32,
    percentile,
    read_wav_pcm16,
    summarize_latency,
    wer,
)

FIXTURE = Path(__file__).resolve().parents[2] / "apps/api/tests/fixtures/voice/question.wav"


def test_wer_basic() -> None:
    assert wer("what is rank fusion", "What is rank fusion?") == 0.0
    assert wer("what is rank fusion", "what is fusion") == 0.25
    assert wer("a b c d", "x y z w") == 1.0
    assert wer("", "") == 0.0
    assert wer("", "noise") == 1.0
    assert wer("well-known fact", "well known fact") == 0.0


def test_percentile_and_summary() -> None:
    assert percentile([10, 20, 30, 40], 50) == 25
    assert percentile([5.0], 95) == 5.0
    assert math.isnan(percentile([], 50))
    s = summarize_latency([100, 200, 300])
    assert (s.count, s.p50, s.max) == (3, 200.0, 300.0)


def test_pcm_roundtrip_and_odd_byte() -> None:
    samples = np.array([0.0, 0.5, -0.5, 1.0], dtype=np.float32)
    back = pcm16_to_float32(float32_to_pcm16(samples))
    assert np.allclose(back, samples, atol=1e-3)
    assert pcm16_to_float32(b"\x00\x10\x01").shape == (1,)


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture missing")
def test_reads_fixture_wav() -> None:
    pcm, rate = read_wav_pcm16(FIXTURE)
    assert rate == 16000 and len(pcm) > 16000 * 2

"""Local speech building blocks (faster-whisper ASR, Kokoro TTS, Silero VAD) and evaluation helpers.

Heavy dependencies (``speech`` extra) are imported lazily inside the wrappers, so importing this
package (for the metric helpers) never requires them.
"""

from devasya_ml.speech.audio import float32_to_pcm16, pcm16_to_float32, read_wav_pcm16
from devasya_ml.speech.metrics import LatencySummary, percentile, summarize_latency, wer

__all__ = [
    "LatencySummary",
    "float32_to_pcm16",
    "pcm16_to_float32",
    "percentile",
    "read_wav_pcm16",
    "summarize_latency",
    "wer",
]

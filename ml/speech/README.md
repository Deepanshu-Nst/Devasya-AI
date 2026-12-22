# ml/speech

**Responsibility:** local speech building blocks used by real-time voice, plus evaluation helpers.
Code: `ml/src/devasya_ml/speech/` (`whisper.py` faster-whisper wrapper, `kokoro.py` Kokoro ONNX
wrapper, `silero.py` streaming Silero VAD, `metrics.py` WER and latency percentiles, `audio.py`
PCM helpers). Real-time serving and sessions live in `apps/api/src/devasya_api/voice/`.

**Install:** `uv sync --extra speech` (ml) or `cd apps/api && uv sync --extra inference --extra speech`.
Kokoro files go in `~/.cache/devasya/kokoro/` (`kokoro-v1.0.int8.onnx`, `voices-v1.0.bin`).

**Rules:** audio is passed to faster-whisper as float32 numpy arrays (the installed PyAV breaks
file decoding); heavy imports are lazy; no audio or transcripts are stored by default.

**Evaluation:** `make voice-benchmark` (real local models, speech synthesized with macOS `say`)
writes `ml/evaluation/reports/voice-<timestamp>/report.json`: first partial, end-of-utterance
to final, TTS first audio, barge-in stop latency, WER. Fake providers are refused there.

**Tests:** `ml/tests/test_speech_*.py` (skipped when the extra or models are absent).
kokoro-onnx uses espeak-ng (GPL-3.0): development and self-hosted use only.

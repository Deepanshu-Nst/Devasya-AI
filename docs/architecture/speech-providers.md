# Speech providers

Protocols: `voice/providers/base.py` (`StreamingASR`, `TTSProvider`, `VADProvider`).
Selected by `VOICE_ASR_PROVIDER`, `VOICE_TTS_PROVIDER` (`disabled | local | openai_compatible | fake`)
and `VOICE_VAD` (`silero | energy`).

| Provider            | ASR                                                             | TTS                                                         | Notes                                                                  |
| ------------------- | --------------------------------------------------------------- | ----------------------------------------------------------- | ---------------------------------------------------------------------- |
| `local`             | faster-whisper (`VOICE_ASR_MODEL`, default `base.en`, int8 CPU) | Kokoro ONNX (`af_heart`, 24 kHz)                            | needs the `speech` extra and model files                               |
| `openai_compatible` | `POST {base}/audio/transcriptions` once per utterance           | `POST {base}/audio/speech`, `response_format=pcm`, streamed | no partials (`streaming_partials=false` in `/voice/config`)            |
| `fake`              | scripted text                                                   | 220 Hz tone                                                 | test double, development/test only, labelled `fake` in `/voice/config` |

## Local setup (development)

```
cd apps/api && uv sync --extra inference --extra speech
# Kokoro files in ~/.cache/devasya/kokoro/: kokoro-v1.0.int8.onnx, voices-v1.0.bin
VOICE_ASR_PROVIDER=local VOICE_TTS_PROVIDER=local make dev-voice
```

kokoro-onnx loads espeak-ng (GPL-3.0): development and self-hosted use only. The Whisper model is
downloaded by faster-whisper on first load. Do not put keys in the repository; for
`openai_compatible` set `VOICE_ASR_API_KEY` / `VOICE_TTS_API_KEY` in `apps/api/.env`.

## Behaviour

- Imports are lazy. Without the extra or model files the provider is _unavailable_:
  `/voice/config` returns `available:false` with `missing` entries (package or file names), session
  creation answers 503 `voice_not_configured`, and the app starts normally.
- Models load once per process (thread-safe) and inference runs on a two-thread pool, never on
  the event loop. `warm()` is available for pre-loading.
- Local ASR audio is passed to faster-whisper as float32 arrays (never file paths) with
  `condition_on_previous_text=False`. Partials re-decode the growing buffer every
  `VOICE_PARTIAL_INTERVAL_MS` with a single-flight guard; the final decodes the full utterance.
- Local TTS synthesizes one sentence at a time (the session sends sentences as the LLM
  produces them) and slices PCM into 100 ms chunks. Cancellation takes effect between chunks.
- OpenAI-compatible providers keep keys in the Authorization header only; bodies are never logged.

## Measured latency

`make voice-benchmark` writes `ml/evaluation/reports/voice-<timestamp>/report.json` (first
partial, end-of-utterance to final, TTS first audio, barge-in stop, WER) using the real local
models and macOS `say` speech. Numbers depend on the machine; the report records it.

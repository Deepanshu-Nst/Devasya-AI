#!/usr/bin/env bash
# Voice latency benchmark with the REAL local providers (faster-whisper + Kokoro) and speech
# synthesized with macOS `say`. Writes a NEW directory ml/evaluation/reports/voice-<timestamp>/
# (existing reports are never touched). Needs: cd apps/api && uv sync --extra inference --extra speech
#   scripts/voice-benchmark.sh [--repeats N] [--partial-interval-ms MS] [--output DIR]
set -euo pipefail
cd "$(dirname "$0")/../apps/api"
exec uv run python -m devasya_api.voice.benchmark "$@"

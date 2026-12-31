#!/usr/bin/env bash
# M8 grounding evaluation (citations, claim checkers, Ask abstention gate with the local
# embedder and reranker) on a freshly provisioned scratch database, then drop it.
#   scripts/grounding-eval.sh [--device cpu|mps] [extra args]
# Report: ml/evaluation/reports/grounding-<UTC>-<sha>/. Synthetic data; no LLM calls.
set -euo pipefail
cd "$(dirname "$0")/.."
db=devasya_tmp_grounding
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
(cd apps/api && uv run python -m devasya_api.evaluation.grounding_eval --database "$db" "$@")

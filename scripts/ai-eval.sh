#!/usr/bin/env bash
# Run an evaluation against a freshly provisioned scratch database, then drop it.
#   scripts/ai-eval.sh retrieval|embedding|reranker|all [extra args]
# Reports are written to ml/evaluation/reports/<run_id>/. Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."
cmd="${1:?usage: $0 retrieval|embedding|reranker|all [args]}"; shift
db=devasya_tmp_eval
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
(cd apps/api && uv run python -m devasya_api.evaluation "$cmd" --database "$db" "$@")

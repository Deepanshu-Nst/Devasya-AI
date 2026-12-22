#!/usr/bin/env bash
# Run an evaluation against a freshly provisioned scratch database, then drop it.
#   [MOCK=1] scripts/rag-eval.sh [--limit N] (answer evaluation through the real Ask pipeline)
# Reports are written to ml/evaluation/reports/<run_id>/. Synthetic data only.
set -euo pipefail
cd "$(dirname "$0")/.."

db=devasya_tmp_rag
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
llm=configured; [ "${MOCK:-0}" = "1" ] && llm=mock
(cd apps/api && uv run python -m devasya_api.evaluation.answers --database "$db" --llm "$llm" "$@")

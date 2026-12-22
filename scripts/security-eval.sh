#!/usr/bin/env bash
# M8 security evaluation on a freshly provisioned scratch database, then drop it.
#   scripts/security-eval.sh [extra args]
# Report: ml/evaluation/reports/security-<UTC>-<sha>/. Synthetic data only; no LLM calls.
set -euo pipefail
cd "$(dirname "$0")/.."
db=devasya_tmp_security
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
(cd apps/api && uv run python -m devasya_api.evaluation.security_eval --database "$db" "$@")

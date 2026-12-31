#!/usr/bin/env bash
# Knowledge-graph evaluations on a freshly provisioned scratch database, then drop it.
#   scripts/graph-eval.sh graph|graphrag|all [extra args, e.g. --export ~/file.json]
# Seeds the SYNTHETIC Lumora eval corpus, indexes it with the local bi-encoder, builds the
# graph with the worker code and writes reports to ml/evaluation/reports/<run_id>/.
set -euo pipefail
cd "$(dirname "$0")/.."
cmd="${1:?usage: $0 graph|graphrag|all [args]}"; shift
db=devasya_tmp_graph_eval
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
(cd apps/api && uv run python -m devasya_api.evaluation.graph_eval "$cmd" --database "$db" "$@")

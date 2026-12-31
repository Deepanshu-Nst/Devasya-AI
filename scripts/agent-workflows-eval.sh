#!/usr/bin/env bash
# Scripted multi-agent workflow evaluation on a fresh scratch database (synthetic data only).
#   scripts/agent-workflows-eval.sh          scripted LLM + fake tools (deterministic); writes
#                                            an agent_workflows report to ml/evaluation/reports
#   LIVE=1 scripts/agent-workflows-eval.sh   the configured provider (spends provider quota)
set -euo pipefail
cd "$(dirname "$0")/.."

db=devasya_tmp_agent_workflows
scratch() { scripts/scratch-db.sh "$@"; }
scratch drop "$db" >/dev/null 2>&1 || true
scratch create "$db"
trap 'scratch drop "$db"' EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)
live=(); [ "${LIVE:-0}" = "1" ] && live=(--live)
(cd apps/api && uv run python -m devasya_api.agents.workflow_evaluation --database "$db" ${live[@]+"${live[@]}"} "$@")

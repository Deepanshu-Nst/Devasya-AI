#!/usr/bin/env bash
# Controlled ten-question live AI evaluation on a fresh scratch database (synthetic data only).
#   scripts/live-10q-eval.sh
#       DRY RUN (default): validate the dataset, seed the Atlas fixture, check retrieval.
#       No provider object is built and no LLM is called.
#   COLLAB=1 scripts/live-10q-eval.sh
#       dry run + write the brief through a local collab document service (still no LLM).
#   LIVE=1 DEVASYA_LIVE_EVAL_APPROVAL=<hash prefix from the dry run> scripts/live-10q-eval.sh
#       LIVE: the configured provider (spends quota, about 11-20 requests). Starts collab on the
#       scratch database for Q9/Q10. See docs/evaluation/DEVASYA_LIVE_AI_10Q_EXECUTION.md.
# The report stays in ml/evaluation/reports/<run_id>/ (override: REPORTS_DIR=...); the scratch
# database is dropped and collab stopped on exit.
set -euo pipefail
cd "$(dirname "$0")/.."

db=devasya_tmp_live10q
reports="${REPORTS_DIR:-$PWD/ml/evaluation/reports}"
collab_pid=""
router_json=""
scratch() { scripts/scratch-db.sh "$@"; }
cleanup() {
  if [ -n "$collab_pid" ]; then kill -- "-$collab_pid" 2>/dev/null || kill "$collab_pid" 2>/dev/null || true; fi
  if [ -n "$router_json" ]; then rm -f "$router_json"; fi
  scratch drop "$db"
}

# Refuse a live run without approval before touching anything (the module checks it again,
# bound to the dataset hash).
if [ "${LIVE:-0}" = "1" ] && [ -z "${DEVASYA_LIVE_EVAL_APPROVAL:-}" ]; then
  (cd apps/api && uv run python -m devasya_api.evaluation.live_10q) || true
  echo "REFUSED: LIVE=1 needs DEVASYA_LIVE_EVAL_APPROVAL=<approval token printed above>" >&2
  exit 2
fi

scratch drop "$db" >/dev/null 2>&1 || true
scratch create "$db"
trap cleanup EXIT
(cd apps/api && MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db" \
  uv run alembic upgrade head >/dev/null)

extra=()
if [ "${LIVE:-0}" = "1" ] || [ "${COLLAB:-0}" = "1" ]; then
  # Local collab on the scratch database with a throw-away internal secret (never .env).
  port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
  secret=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  set -m  # own process group, so the whole pnpm/tsx/node tree is stopped on exit
  env -i PATH="$PATH" HOME="$HOME" \
    COLLAB_AUTH_MODE=supabase SUPABASE_URL=https://auth.devasya.test \
    COLLAB_DATABASE_URL="postgres://devasya_collab:devasya_collab_dev_password@localhost:5433/$db" \
    COLLAB_PORT="$port" COLLAB_INTERNAL_SECRET="$secret" \
    pnpm --filter @devasya/collab exec tsx src/index.ts >/dev/null 2>&1 &
  collab_pid=$!
  set +m
  for _ in $(seq 1 180); do
    curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1 && break
    kill -0 "$collab_pid" 2>/dev/null || { echo "collab exited during startup" >&2; exit 1; }
    sleep 0.5
  done
  curl -fsS "http://127.0.0.1:$port/health" >/dev/null || { echo "collab not healthy" >&2; exit 1; }
  export COLLAB_INTERNAL_URL="http://127.0.0.1:$port" COLLAB_INTERNAL_SECRET="$secret"
fi

if [ "${LIVE:-0}" = "1" ]; then
  # Router intent evidence for the report (the Python runner executes expected_route).
  router_json=$(mktemp -t live10q-router.XXXXXX)
  (cd apps/web && pnpm exec vitest run src/features/ask/route-message.live10q.test.ts \
    --reporter=json --outputFile="$router_json" >/dev/null 2>&1) || echo "router test failed (recorded)" >&2
  extra=(--live --router-check "$router_json")
else
  extra=(--seed-only)
  [ "${COLLAB:-0}" = "1" ] && extra+=(--check-documents)
fi

(cd apps/api && uv run python -m devasya_api.evaluation.live_10q --database "$db" \
  --reports-dir "$reports" "${extra[@]}" "$@")

#!/usr/bin/env bash
# Fresh-installation check: start an empty Postgres (separate compose project, tmpfs, port
# 5434), let the init scripts provision roles, run every migration, run the role audit and
# the tenant-isolation suite against it, round-trip the migrations, then remove that
# project. The development database and its volume are never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$(pwd)"
port="${FRESH_POSTGRES_PORT:-5434}"
compose=(docker compose -f "$root/infra/docker/compose.fresh.yaml" --env-file "$root/.env.example")
"${compose[@]}" up -d --wait
trap '"${compose[@]}" down' EXIT

base="localhost:${port}/devasya"
export DATABASE_URL="postgresql+asyncpg://devasya_app:devasya_app_dev_password@${base}"
export MIGRATION_DATABASE_URL="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@${base}"
export WORKER_DATABASE_URL="postgresql+asyncpg://devasya_worker:devasya_worker_dev_password@${base}"
export TEST_COLLAB_DATABASE_URL="postgresql+asyncpg://devasya_collab:devasya_collab_dev_password@${base}"

cd apps/api
echo "== migrate (fresh)"
uv run alembic upgrade head 2>&1 | grep -E "Running|rror"
echo "== role audit + tenant isolation (fresh)"
uv run pytest -q -m integration tests/integration/test_role_audit.py \
  tests/integration/test_tenant_isolation.py "$@"
echo "== round-trip (fresh)"
uv run alembic downgrade base 2>&1 | grep -cE "Running downgrade" | sed 's/^/downgrade steps: /'
uv run alembic upgrade head 2>&1 | grep -cE "Running upgrade" | sed 's/^/upgrade steps: /'
uv run pytest -q -m integration tests/integration/test_role_audit.py | tail -1
echo "fresh database check OK"

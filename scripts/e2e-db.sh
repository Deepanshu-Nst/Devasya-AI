#!/usr/bin/env bash
# The isolated end-to-end database (M9). The Playwright suite runs against `devasya_e2e` in the
# local compose Postgres and Redis database 1, never against the shared `devasya` database.
#
#   scripts/e2e-db.sh ensure   # create devasya_e2e if missing, then migrate it to head (default)
#   scripts/e2e-db.sh reset    # drop and recreate devasya_e2e (only that database), then migrate
#
# Both commands are safe to run at any time: the database name is fixed and checked by
# scripts/scratch-db.sh, so no command here can touch `devasya`.
set -euo pipefail
cd "$(dirname "$0")/.."
DB=devasya_e2e
action="${1:-ensure}"
case "$action" in
  ensure) ;;
  reset) scripts/scratch-db.sh drop "$DB" ;;
  *) echo "usage: $0 ensure|reset" >&2; exit 2 ;;
esac
scripts/scratch-db.sh create "$DB" >/dev/null
url="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$DB"
(cd apps/api && MIGRATION_DATABASE_URL="$url" uv run alembic upgrade head 2>&1 | grep -E "Running|rror" || true)
(cd apps/api && MIGRATION_DATABASE_URL="$url" uv run alembic current 2>/dev/null | tail -1)
echo "e2e database $DB ready"

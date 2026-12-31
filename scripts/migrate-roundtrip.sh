#!/usr/bin/env bash
# Alembic upgrade -> downgrade -> re-upgrade on a throw-away database (never `devasya`).
#   scripts/migrate-roundtrip.sh            # uses devasya_tmp_roundtrip, dropped afterwards
set -euo pipefail
cd "$(dirname "$0")/.."
db="${1:-devasya_tmp_roundtrip}"
scripts/scratch-db.sh create "$db"
trap 'scripts/scratch-db.sh drop "$db"' EXIT
url="postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/$db"
run() {
  echo "== alembic $*"
  local out status
  set +e
  out="$(cd apps/api && MIGRATION_DATABASE_URL="$url" uv run alembic "$@" 2>&1)"
  status=$?
  set -e
  grep -E "Running|rror" <<<"$out" || true
  if [ "$status" -ne 0 ]; then
    echo "alembic $* FAILED (exit $status)" >&2
    exit "$status"
  fi
  (cd apps/api && MIGRATION_DATABASE_URL="$url" uv run alembic current 2>/dev/null | tail -1)
}
run upgrade head
run downgrade 0006
run downgrade 0005
run downgrade 0004
run downgrade 0003
run downgrade 0002
run downgrade base
run upgrade head
run downgrade 0006
run upgrade head
run downgrade 0005
run downgrade 0004
run downgrade 0003
run upgrade head
echo "round-trip OK on $db"

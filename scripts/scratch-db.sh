#!/usr/bin/env bash
# Create or drop a throw-away database in the LOCAL compose Postgres, provisioned like the
# real one (pgvector, schema owned by devasya_migrator, role grants), for migration
# round-trips, evaluations and benchmarks. It never touches the `devasya` database.
#
#   scripts/scratch-db.sh create devasya_tmp_eval
#   scripts/scratch-db.sh drop   devasya_tmp_eval
#
# Only names starting with devasya_tmp_, and the dedicated end-to-end database devasya_e2e
# (M9), are accepted. Runs psql inside the postgres
# container as the superuser (local tooling only; never used at runtime).
set -euo pipefail

action="${1:-}"
name="${2:-}"
if [[ ! "$name" =~ ^devasya_tmp_[a-z0-9_]{1,40}$ && "$name" != "devasya_e2e" ]]; then
  echo "usage: $0 create|drop devasya_tmp_<name>|devasya_e2e" >&2
  exit 2
fi
cd "$(dirname "$0")/.."
psql_su() {
  docker compose -f infra/docker/compose.yaml --env-file .env.example exec -T postgres \
    psql -v ON_ERROR_STOP=1 -q -U postgres "$@"
}

case "$action" in
  create)
    psql_su -d postgres -v db="$name" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER devasya_migrator', :'db')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db')
\gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'db') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO devasya_app, devasya_worker, devasya_collab', :'db') \gexec
SQL
    psql_su -d "$name" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
ALTER SCHEMA public OWNER TO devasya_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public
  TO devasya_app, devasya_authz, devasya_invites, devasya_worker, devasya_collab;
SQL
    echo "created $name"
    ;;
  drop)
    psql_su -d postgres -v db="$name" <<'SQL'
SELECT format('DROP DATABASE IF EXISTS %I WITH (FORCE)', :'db') \gexec
SQL
    echo "dropped $name"
    ;;
  *)
    echo "usage: $0 create|drop devasya_tmp_<name>" >&2
    exit 2
    ;;
esac

#!/bin/sh
# Runs once, on first initialization of the data directory (postgres entrypoint).
# Passwords come from the container environment and are passed to psql as variables;
# they are quoted by psql (:'var') and never interpolated by the shell into SQL text.
set -eu

: "${DEVASYA_DB:?DEVASYA_DB is required}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"
: "${POSTGRES_MIGRATOR_PASSWORD:?POSTGRES_MIGRATOR_PASSWORD is required}"

# 1. Cluster-level: roles and the database.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v app_password="$POSTGRES_APP_PASSWORD" \
  -v migrator_password="$POSTGRES_MIGRATOR_PASSWORD" \
  -v dbname="$DEVASYA_DB" <<'SQL'
CREATE ROLE devasya_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'migrator_password';
CREATE ROLE devasya_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD :'app_password';
CREATE DATABASE :"dbname" OWNER devasya_migrator;
REVOKE ALL ON DATABASE :"dbname" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"dbname" TO devasya_app;
SQL

# 2. Database-level: extension (needs superuser), schema ownership and privileges.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$DEVASYA_DB" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;

ALTER SCHEMA public OWNER TO devasya_migrator;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO devasya_app;

-- Objects created by the migration role become usable by the runtime role.
ALTER DEFAULT PRIVILEGES FOR ROLE devasya_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO devasya_app;
ALTER DEFAULT PRIVILEGES FOR ROLE devasya_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO devasya_app;
SQL

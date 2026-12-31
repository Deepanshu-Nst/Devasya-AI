#!/bin/sh
# M2 database roles. Idempotent: safe to run on a fresh volume (postgres entrypoint runs it
# once after 01-init-devasya.sh) and again on an existing volume (`make db-provision`).
#
# Must run as a superuser / platform owner, because the migration role has NOCREATEROLE.
#   devasya_authz   NOLOGIN. Owns the SECURITY DEFINER helper functions that RLS policies
#                   call to read memberships without recursive policy evaluation.
#   devasya_invites NOLOGIN. Owns the SECURITY DEFINER invitation preview/accept functions (M2.1).
#   devasya_worker  LOGIN. ARQ outbox relay and worker: queue metadata, indexing (M3).
#   devasya_collab  LOGIN. Hocuspocus: page/membership lookups and page_documents state only.
# None of them has BYPASSRLS. Table-level grants and policies are created by Alembic (0002).
#
# Passwords come from the container environment and are passed to psql as variables,
# quoted by psql (:'var'), never interpolated by the shell into SQL text.
set -eu

: "${DEVASYA_DB:?DEVASYA_DB is required}"
: "${POSTGRES_WORKER_PASSWORD:?POSTGRES_WORKER_PASSWORD is required}"
: "${POSTGRES_COLLAB_PASSWORD:?POSTGRES_COLLAB_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$DEVASYA_DB" \
  -v worker_password="$POSTGRES_WORKER_PASSWORD" \
  -v collab_password="$POSTGRES_COLLAB_PASSWORD" \
  -v dbname="$DEVASYA_DB" <<'SQL'
SELECT 'CREATE ROLE devasya_authz NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'devasya_authz')
\gexec

-- M2.1: NOLOGIN owner of the SECURITY DEFINER invitation functions (preview/accept).
SELECT 'CREATE ROLE devasya_invites NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'devasya_invites')
\gexec

SELECT format('CREATE ROLE devasya_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'worker_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'devasya_worker')
\gexec

SELECT format('CREATE ROLE devasya_collab LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD %L', :'collab_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'devasya_collab')
\gexec

-- The migrator must be able to SET ROLE devasya_authz to hand it ownership of helper
-- functions (ALTER FUNCTION ... OWNER TO). It does not inherit its privileges.
GRANT devasya_authz TO devasya_migrator WITH INHERIT FALSE, SET TRUE;
GRANT devasya_invites TO devasya_migrator WITH INHERIT FALSE, SET TRUE;

GRANT CONNECT ON DATABASE :"dbname" TO devasya_worker, devasya_collab;
GRANT USAGE ON SCHEMA public TO devasya_authz, devasya_invites, devasya_worker, devasya_collab;

-- M1 default privileges gave devasya_app DML on every new table. From M2 each migration
-- grants privileges explicitly per table and column, so the blanket default is removed.
ALTER DEFAULT PRIVILEGES FOR ROLE devasya_migrator IN SCHEMA public
  REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM devasya_app;
SQL

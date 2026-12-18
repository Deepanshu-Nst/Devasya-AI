# Legacy Devasya application (frozen)

This directory holds the pre-M1 Devasya codebase: a Next.js app with a FastAPI
backend (`backend/`), Supabase SQL migrations (`supabase/`) and ChromaDB data
(`data/`). It was moved here with `git mv` during Milestone 1 so the repository
root could become the monorepo root. Git history is preserved (`git log --follow`).

Status:

- Not part of the pnpm workspace, the uv projects or CI. Nothing in `apps/`
  imports from here.
- Kept as a reference for features worth porting: BlockNote custom blocks
  (`app/components/editor/`), the Supabase RLS policies (`supabase/migrations/01_rls.sql`)
  and the MCP tool adapters (`backend/mcp/`).
- Do not run it in production. Known problems, recorded in
  `docs/milestones/M1.md`: `Base.metadata.create_all()` at startup,
  `typescript.ignoreBuildErrors: true`, tracked `__pycache__` files and a tracked ChromaDB database,
  React 18 under Next 16, and error responses that echo exception text.

Each feature is ported into `apps/` deliberately in later milestones, with tests,
rather than copied wholesale.

## Credentials removed in M1

`test_db.py` contained a hard-coded Neon owner connection string and `test_auth.py`
a hard-coded Supabase JWT whose `role` claim is `service_role`. Both literals were
replaced with environment-variable reads in M1. The values remain in Git history
(first committed in `8e09e8c` / `ee1559f`), so both credentials must be rotated.

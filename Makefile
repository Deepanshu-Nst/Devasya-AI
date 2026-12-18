# Devasya developer task runner. Run `make help` for targets.
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE := docker compose -f infra/docker/compose.yaml --env-file .env.example
API := cd apps/api &&
ML := cd ml &&

.PHONY: help
help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ----------------------------------------------------------------- setup
.PHONY: setup
setup: ## Install JS and Python dependencies from lockfiles
	pnpm install --frozen-lockfile
	$(API) uv sync --locked
	$(ML) uv sync --locked
	@test -f apps/api/.env || (cp apps/api/.env.example apps/api/.env && echo "Created apps/api/.env from template")
	@test -f apps/web/.env.local || (cp apps/web/.env.example apps/web/.env.local && echo "Created apps/web/.env.local from template")
	@test -f apps/collab/.env || (cp apps/collab/.env.example apps/collab/.env && echo "Created apps/collab/.env from template")

# ----------------------------------------------------------------- infra
.PHONY: infra-up infra-down infra-ps infra-logs
infra-up: ## Start Postgres (pgvector) and Redis and wait until healthy
	$(COMPOSE) up -d --wait
infra-down: ## Stop local infrastructure (keeps volumes)
	$(COMPOSE) down
infra-ps: ## Show local infrastructure status
	$(COMPOSE) ps
infra-logs: ## Tail local infrastructure logs
	$(COMPOSE) logs -f

# ----------------------------------------------------------------- database
.PHONY: migrate migrate-down migration
migrate: ## Apply Alembic migrations (uses MIGRATION_DATABASE_URL)
	$(API) uv run alembic upgrade head
migrate-down: ## Revert all Alembic migrations
	$(API) uv run alembic downgrade base
migration: ## Create a new revision: make migration m="add pages"
	$(API) uv run alembic revision -m "$(m)"

# ----------------------------------------------------------------- run
.PHONY: dev-web dev-api dev-collab
dev-web: ## Run Next.js dev server on :3000
	pnpm --filter @devasya/web dev
dev-api: ## Run FastAPI with reload on :8000
	$(API) uv run uvicorn devasya_api.main:app --reload --port 8000
dev-collab: ## Run Hocuspocus collaboration service on :1234
	pnpm --filter @devasya/collab dev

# ----------------------------------------------------------------- quality
.PHONY: lint typecheck test test-integration e2e build format check secrets
lint: ## Lint JS/TS and Python
	pnpm lint
	pnpm format:check
	$(API) uv run ruff check . && uv run ruff format --check .
	$(ML) uv run ruff check .
typecheck: ## Type-check JS/TS and Python
	pnpm typecheck
	$(API) uv run mypy
	$(ML) uv run mypy src
test: ## Unit tests (no external services required)
	pnpm test
	$(API) uv run pytest
	$(ML) uv run pytest
test-integration: ## API integration tests (requires make infra-up)
	$(API) uv run pytest -m integration
e2e: ## Playwright end-to-end tests for the web app
	pnpm --filter @devasya/web test:e2e
build: ## Production builds of web and collab
	pnpm build
format: ## Auto-format JS/TS and Python
	pnpm format
	$(API) uv run ruff format .
	$(ML) uv run ruff format .
secrets: ## Scan tracked files for credential patterns
	./scripts/check-secrets.sh
check: secrets lint typecheck test build ## Everything CI runs except e2e and integration

# Devasya developer task runner. Run `make help` for targets.
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE := docker compose -f infra/docker/compose.yaml --env-file .env.example
# Local-only placeholder passwords from .env.example (never real credentials).
ENV_EXAMPLE_VALUE = $(shell grep -E '^$(1)=' .env.example | cut -d= -f2-)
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
.PHONY: db-provision migrate migrate-down migration migrate-roundtrip db-fresh-check db-audit
db-provision: ## Create/refresh M2 database roles on an existing volume (idempotent, superuser)
	$(COMPOSE) exec -T \
	  -e POSTGRES_WORKER_PASSWORD=$(call ENV_EXAMPLE_VALUE,POSTGRES_WORKER_PASSWORD) \
	  -e POSTGRES_COLLAB_PASSWORD=$(call ENV_EXAMPLE_VALUE,POSTGRES_COLLAB_PASSWORD) \
	  postgres sh /docker-entrypoint-initdb.d/02-devasya-m2-roles.sh
migrate: ## Apply Alembic migrations (uses MIGRATION_DATABASE_URL)
	$(API) uv run alembic upgrade head
migrate-down: ## Revert all Alembic migrations
	$(API) uv run alembic downgrade base
migration: ## Create a new revision: make migration m="add pages"
	$(API) uv run alembic revision -m "$(m)"
migrate-roundtrip: ## upgrade/downgrade/re-upgrade on a throw-away database (never touches `devasya`)
	./scripts/migrate-roundtrip.sh
db-fresh-check: ## Fresh install check: empty Postgres (tmpfs, :5434), init scripts, migrations, role audit, isolation
	./scripts/fresh-db-check.sh
db-audit: ## Automated role and privilege audit against the local database
	$(API) uv run pytest -q -m integration tests/integration/test_role_audit.py

# ----------------------------------------------------------------- run
.PHONY: dev-secrets doctor
dev-secrets: ## Generate local dev secrets (COLLAB_INTERNAL_SECRET, MCP_ENCRYPTION_KEYS) into the git-ignored .env files; never overwrites
	./scripts/dev-secrets.sh
doctor: ## Check which product capabilities the current configuration enables (prints names, never values)
	$(API) uv run python -m devasya_api.cli.doctor

.PHONY: dev-web dev-api dev-collab dev-worker dev-agent dev-mcp
dev-web: ## Run Next.js dev server on :3000
	pnpm --filter @devasya/web dev
dev-api: ## Run FastAPI with reload on :8000
	$(API) uv run uvicorn devasya_api.main:app --reload --port 8000
dev-collab: ## Run Hocuspocus collaboration service on :1234
	pnpm --filter @devasya/collab dev
dev-worker: ## Run the ARQ outbox relay and worker (uses WORKER_DATABASE_URL, REDIS_URL)
	$(API) uv run arq devasya_api.workers.settings.WorkerSettings
dev-agent: ## Run the ARQ agent worker (AGENT_QUEUE_NAME; WORKER_DATABASE_URL, DATABASE_URL, REDIS_URL)
	$(API) uv run arq devasya_api.workers.agent_settings.AgentWorkerSettings
dev-mcp: ## Show how to connect to the Devasya MCP server (served by the API, no extra process)
	@echo "The MCP server is part of the API process: run 'make dev-api' (MCP_SERVER_ENABLED=true)."
	@echo "Endpoint : http://127.0.0.1:8000/mcp   (Streamable HTTP, Authorization: Bearer dvs_mcp_...)"
	@echo "Token    : POST /api/v1/workspaces/<id>/mcp/tokens {\"name\":\"...\",\"scopes\":[\"read\"]} (secret shown once)"
	@echo "Client   : npx @modelcontextprotocol/inspector, then pick Streamable HTTP and add the Authorization header"
	@echo "Docs     : docs/architecture/mcp-server.md"

# ----------------------------------------------------------------- knowledge (M3)
.PHONY: projection-rebuild index-rebuild index-health dead-letters
projection-rebuild: ## Re-project blocks from canonical Yjs: make projection-rebuild WORKSPACE=<uuid> [PAGE=<uuid>]
	@test -n "$(WORKSPACE)" || (echo "WORKSPACE=<uuid> is required (scope is mandatory)" && exit 2)
	pnpm --filter @devasya/collab projection:rebuild -- --workspace $(WORKSPACE) $(if $(PAGE),--page $(PAGE))
index-rebuild: ## Request re-embedding: make index-rebuild WORKSPACE=<uuid> [PAGE=<uuid>] (worker must run)
	@test -n "$(WORKSPACE)" || (echo "WORKSPACE=<uuid> is required (scope is mandatory)" && exit 2)
	$(API) uv run python -m devasya_api.cli.index rebuild --workspace $(WORKSPACE) $(if $(PAGE),--page $(PAGE))
index-health: ## Indexing status counts, oldest pending age, dead letters: [WORKSPACE=<uuid>]
	$(API) uv run python -m devasya_api.cli.index health $(if $(WORKSPACE),--workspace $(WORKSPACE))
dead-letters: ## List dead-lettered outbox events (ids, type, error class): [LIMIT=50]
	$(API) uv run python -m devasya_api.cli.index dead-letters --limit $(or $(LIMIT),50)

# ----------------------------------------------------------------- evaluation (M3, synthetic data)
.PHONY: eval-dataset-check embedding-evaluate retrieval-evaluate reranker-evaluate rag-evaluate ai-evaluation benchmark reranker-train
FINETUNED := $(wildcard ml/artifacts/reranking/0.1.0)
eval-dataset-check: ## Validate the versioned evaluation dataset (schema, keys, hashes)
	$(ML) uv run python -m devasya_ml.evaluation.corpus.build --check
embedding-evaluate: ## Compare Bi-Encoders (bge-small vs all-MiniLM) on the eval set (scratch DB)
	./scripts/ai-eval.sh embedding
retrieval-evaluate: ## Lexical vs vector vs hybrid RRF vs hybrid+Cross-Encoder (scratch DB)
	./scripts/ai-eval.sh retrieval
reranker-evaluate: ## Cross-Encoder ablation incl. the fine-tuned artifact if present (scratch DB)
	./scripts/ai-eval.sh reranker $(if $(FINETUNED),--finetuned ../../$(FINETUNED))
rag-evaluate: ## Answer/citation metrics through the real Ask pipeline (LLM_* env, or MOCK=1)
	./scripts/rag-eval.sh
.PHONY: live-10q-evaluate
live-10q-evaluate: ## Ten-question live AI eval: dry run + seed check by default; LIVE=1 DEVASYA_LIVE_EVAL_APPROVAL=<hash prefix> spends quota
	./scripts/live-10q-eval.sh
ai-evaluation: ## Embedding + retrieval + reranker evaluations on one seeded scratch DB
	./scripts/ai-eval.sh all $(if $(FINETUNED),--finetuned ../../$(FINETUNED))
benchmark: ## Indexing/query benchmark at 100 / 1,000 / 10,000 synthetic blocks (scratch DB)
	$(API) uv run python -m devasya_api.evaluation benchmark
reranker-train: ## Fine-tune the Cross-Encoder on the TRAIN split (artifact in ml/artifacts, git-ignored)
	$(ML) uv run python -m devasya_ml.training.reranker

# ----------------------------------------------------------------- models (M6-M8, synthetic data)
.PHONY: model-registry embedding-train embedding-finetune-evaluate classifier-dataset-check classifier-train classifier-evaluate fairness-evaluate graph-ml-evaluate
EMBEDDING_ARTIFACT ?= artifacts/embeddings/0.1.0
CLASSIFIER_ARTIFACT ?= artifacts/classification/0.1.0
model-registry: ## List ml/artifacts with checksum verification
	$(ML) uv run python -m devasya_ml.registry list
embedding-train: ## Fine-tune bge-small (contrastive, TRAIN split) and compare it with the base model on the eval split
	$(ML) uv run python -m devasya_ml.training.embeddings
	$(ML) uv run python -m devasya_ml.training.embeddings_eval --artifact $(EMBEDDING_ARTIFACT)
embedding-finetune-evaluate: ## Base vs fine-tuned Bi-Encoder on the eval split: [EMBEDDING_ARTIFACT=artifacts/embeddings/<v>]
	$(ML) uv run python -m devasya_ml.training.embeddings_eval --artifact $(EMBEDDING_ARTIFACT)
classifier-dataset-check: ## Regenerate the content-type dataset and compare it with the stored files
	$(ML) uv run python -m devasya_ml.classification.dataset check
classifier-train: ## Fine-tune the content-type classifier (MiniLM encoder + linear head)
	$(ML) uv run python -m devasya_ml.classification.train
classifier-evaluate: ## Classifier vs majority and TF-IDF+LR on test and OOD sets: [CLASSIFIER_ARTIFACT=...]
	$(ML) uv run python -m devasya_ml.classification.evaluate --artifact $(CLASSIFIER_ARTIFACT)
fairness-evaluate: ## Counterfactual name-substitution fairness of the classifier: [CLASSIFIER_ARTIFACT=...]
	$(ML) uv run python -m devasya_ml.fairness.evaluate --artifact $(CLASSIFIER_ARTIFACT)
graph-ml-evaluate: ## Link prediction (heuristics vs GraphSAGE): make graph-ml-evaluate GRAPH=<export.json>
	@test -n "$(GRAPH)" || (echo "GRAPH=<path to a graph export JSON> is required" && exit 2)
	$(ML) uv run python -m devasya_ml.graph.evaluate --graph "$(if $(filter /% ~%,$(GRAPH)),$(GRAPH),$(abspath $(GRAPH)))"

# ----------------------------------------------------------------- quality
.PHONY: lint typecheck test test-integration test-mcp e2e build format check secrets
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
test-mcp: ## MCP unit + interop tests (real SDK servers/clients; needs make infra-up and pnpm install)
	$(API) uv run pytest -m "integration or not integration" tests/unit/test_mcp_units.py tests/unit/test_mcp_ssrf.py tests/unit/test_mcp_client_interop.py tests/integration/test_mcp_server.py tests/integration/test_mcp_connections.py tests/integration/test_mcp_typescript_interop.py
e2e: ## Playwright end-to-end tests on the ISOLATED database devasya_e2e (mock auth + mock LLM)
	./scripts/e2e-db.sh ensure
	pnpm --filter @devasya/web test:e2e
e2e-db-reset: ## Drop and recreate only the e2e database devasya_e2e (never touches devasya)
	./scripts/e2e-db.sh reset
build: ## Production builds of web and collab
	pnpm build
format: ## Auto-format JS/TS and Python
	pnpm format
	$(API) uv run ruff format .
	$(ML) uv run ruff format .
secrets: ## Scan tracked files for credential patterns
	./scripts/check-secrets.sh
check: secrets lint typecheck test build ## Everything CI runs except e2e and integration

# ----------------------------------------------------------------- voice (M5)
.PHONY: dev-voice test-voice voice-benchmark
dev-voice: ## Run the API with local voice providers (needs: cd apps/api && uv sync --extra inference --extra speech)
	cd apps/api && VOICE_ENABLED=true VOICE_ASR_PROVIDER=local VOICE_TTS_PROVIDER=local \
		uv run uvicorn devasya_api.main:app --reload --port 8000
test-voice: ## Voice unit + integration tests (real local ASR/TTS; integration needs make infra-up)
	$(API) uv run pytest -q tests/unit/test_voice_*.py
	$(API) uv run pytest -q -m integration tests/integration/test_voice_*.py
	$(ML) uv run pytest -q tests/test_speech_*.py
voice-benchmark: ## Voice latency benchmark (real local providers) -> ml/evaluation/reports/voice-<timestamp>/
	./scripts/voice-benchmark.sh

# ----------------------------------------------------------------- agents (M4)
.PHONY: test-agents agent-evaluate
test-agents: ## Agent runtime tests: unit + integration incl. the SIGKILL restart test (requires make infra-up)
	$(API) uv run pytest -m "integration or not integration" tests/unit/test_agent_*.py tests/integration/test_agent_*.py
agent-evaluate: ## Scripted agent task set on a scratch DB (scripted LLM); LIVE=1 uses the configured provider
	./scripts/agent-eval.sh
.PHONY: agent-workflows-evaluate
agent-workflows-evaluate: ## M6 multi-agent workflows vs delegate baseline on a scratch DB (scripted LLM; report agent_workflows); LIVE=1 uses the provider
	./scripts/agent-workflows-eval.sh

# ----------------------------------------------------------------- responsible AI (M8)
.PHONY: security-evaluate grounding-evaluate test-safety
security-evaluate: ## M8 injection screening, prompt containment, tool denial, cross-workspace isolation (scratch DB; report security)
	./scripts/security-eval.sh
grounding-evaluate: ## M8 citation fabrication, lexical vs NLI claim checker, Ask abstention gate (scratch DB, local models; report grounding)
	./scripts/grounding-eval.sh
test-safety: ## M8 unit + integration tests (integration needs make infra-up)
	$(API) uv run pytest -q tests/unit/test_safety_*.py tests/unit/test_voice_no_audio_persistence.py
	$(API) uv run pytest -q -m integration tests/integration/test_safety_db.py tests/integration/test_responsible_ai_api.py tests/integration/test_ask_screening.py

# ----------------------------------------------------------------- knowledge graph (M7)
.PHONY: graph-rebuild graph-evaluate graphrag-evaluate
GRAPH_EXPORT ?= $(HOME)/devasya-m6m8/graph-export/lumora-eval.json
graph-rebuild: ## Re-extract the knowledge graph of a workspace: make graph-rebuild WORKSPACE=<uuid> (worker role)
	@test -n "$(WORKSPACE)" || (echo "WORKSPACE=<uuid> is required (scope is mandatory)" && exit 2)
	$(API) uv run python -m devasya_api.graph rebuild --workspace $(WORKSPACE)
graph-evaluate: ## Graph extraction vs gold annotations + person recall per name group (scratch DB); writes GRAPH_EXPORT
	./scripts/graph-eval.sh graph --export $(GRAPH_EXPORT)
graphrag-evaluate: ## Hybrid vs hybrid+graph retrieval on the GraphRAG question set (scratch DB, no LLM)
	./scripts/graph-eval.sh graphrag

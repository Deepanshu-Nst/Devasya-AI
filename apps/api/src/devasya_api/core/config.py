"""Application settings loaded from environment variables and an optional ``.env`` file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Local docker compose placeholders only. Staging and production must set explicit values.
_DEV_DATABASE_URL = (
    "postgresql+asyncpg://devasya_app:devasya_app_dev_password@localhost:5433/devasya"
)
_DEV_MIGRATION_DATABASE_URL = (
    "postgresql+asyncpg://devasya_migrator:devasya_migrator_dev_password@localhost:5433/devasya"
)
_DEV_WORKER_DATABASE_URL = (
    "postgresql+asyncpg://devasya_worker:devasya_worker_dev_password@localhost:5433/devasya"
)

# Supabase issues asymmetric JWTs (ES256 by default, RS256 supported). HS256 is accepted
# only when a legacy secret is configured explicitly (server-only).
AsymmetricAlgorithm = Literal["ES256", "RS256", "EdDSA"]


def _default_jwt_algorithms() -> list[AsymmetricAlgorithm]:
    return ["ES256", "RS256"]


class Settings(BaseSettings):
    """Typed configuration. Secrets use ``SecretStr`` so they never appear in repr or logs."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: AppEnv = "development"
    app_name: str = "devasya-api"
    app_version: str = "0.1.0"

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)

    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # Restricted application role (subject to row level security).
    database_url: SecretStr = SecretStr(_DEV_DATABASE_URL)
    # Owner role, used only by Alembic.
    migration_database_url: SecretStr = SecretStr(_DEV_MIGRATION_DATABASE_URL)
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    health_check_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    # --- Supabase Auth (JWT verification) -------------------------------------------
    # Project URL, e.g. https://<ref>.supabase.co. Unset = authentication not configured:
    # every protected route fails closed with 401 auth_not_configured.
    supabase_url: str | None = None
    # Defaults derived from supabase_url: {url}/auth/v1 and {url}/auth/v1/.well-known/jwks.json
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_algorithms: Annotated[list[AsymmetricAlgorithm], NoDecode] = Field(
        default_factory=_default_jwt_algorithms
    )
    # Legacy symmetric signing (HS256). Server-only; enables HS256 only when set.
    supabase_jwt_legacy_secret: SecretStr | None = None
    jwks_cache_ttl_seconds: int = Field(default=600, ge=30, le=86400)
    jwks_fetch_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    jwt_leeway_seconds: int = Field(default=10, ge=0, le=60)

    # --- Outbox worker (ARQ) ----------------------------------------------------------
    # Restricted worker role: outbox queue metadata only.
    worker_database_url: SecretStr = SecretStr(_DEV_WORKER_DATABASE_URL)
    outbox_poll_interval_seconds: float = Field(default=1.0, gt=0, le=60)
    outbox_batch_size: int = Field(default=100, ge=1, le=1000)
    outbox_max_attempts: int = Field(default=8, ge=1, le=100)
    outbox_claim_timeout_seconds: int = Field(default=300, ge=10, le=86400)
    arq_queue_name: str = "devasya:queue:default"
    outbox_retry_base_seconds: float = Field(default=5.0, gt=0, le=3600)
    outbox_retry_max_seconds: float = Field(default=900.0, gt=0, le=86400)

    # --- Observability ----------------------------------------------------------------
    # Sentry: errors only (tracing is OpenTelemetry's job, so nothing is instrumented twice).
    sentry_dsn: SecretStr | None = None
    sentry_environment: str | None = None
    sentry_release: str | None = None
    # OpenTelemetry: tracing is enabled only when an OTLP endpoint is configured.
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "devasya-api"
    otel_traces_sample_ratio: float = Field(default=1.0, ge=0, le=1)

    # --- M2.1 sharing -----------------------------------------------------------------
    # Public web origin used to build invitation links (``{web_app_url}/invite#token=...``).
    web_app_url: str = "http://localhost:3000"
    invitation_ttl_hours: int = Field(default=168, ge=1, le=720)
    # Supabase publishable (anon) key. Public value, sent as ``apikey`` when the API asks
    # Supabase Auth (``GET /auth/v1/user`` with the caller's own token) whether the
    # caller's e-mail is confirmed. Never the service-role key.
    supabase_publishable_key: str | None = None
    auth_user_fetch_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    # --- M3 knowledge engine -------------------------------------------------------------
    # "local": sentence-transformers in-process (requires the `inference` extra).
    # "hash": deterministic feature-hashing test double (development/test only).
    # "disabled": semantic search and indexing are unavailable (fail closed, never zeros).
    embedding_provider: Literal["local", "hash", "disabled"] = "disabled"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    embedding_device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    embedding_max_concurrency: int = Field(default=1, ge=1, le=8)
    reranker_provider: Literal["local", "disabled"] = "disabled"
    # Load local models in a background task at API startup (first request stays fast).
    model_warmup: bool = True
    # Hugging Face Hub access when loading pinned local models (M9):
    # "auto": use the local cache when the pinned revision is already there (no network
    #   request at startup), otherwise download it once.
    # "offline": never contact the Hub (fails if the model is not cached).
    # "online": always let the Hub client check for the pinned revision (pre-M9 behaviour).
    model_hub_access: Literal["auto", "offline", "online"] = "auto"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_model_revision: str = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    reranker_device: Literal["auto", "cpu", "mps", "cuda"] = "auto"
    reranker_batch_size: int = Field(default=16, ge=1, le=128)
    # Hybrid retrieval bounds.
    retrieval_lexical_candidates: int = Field(default=50, ge=1, le=200)
    retrieval_semantic_candidates: int = Field(default=50, ge=1, le=200)
    retrieval_rrf_k: int = Field(default=60, ge=1, le=1000)
    retrieval_rerank_candidates: int = Field(default=30, ge=1, le=100)
    retrieval_timeout_seconds: float = Field(default=15.0, gt=0, le=120)

    # --- M3 Ask (LLM) --------------------------------------------------------------------
    # "disabled": Ask returns 503 llm_not_configured. Other providers speak the
    # OpenAI-compatible chat completions API.
    llm_provider: Literal["disabled", "openai", "groq", "gemini", "openai_compatible"] = "disabled"
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    # Required for openai_compatible; optional override for the others.
    llm_base_url: str | None = None
    llm_temperature: float = Field(default=0.1, ge=0, le=2)
    llm_max_output_tokens: int = Field(default=800, ge=16, le=8192)
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    ask_context_token_budget: int = Field(default=3000, ge=200, le=32000)
    ask_max_evidence: int = Field(default=8, ge=1, le=20)
    ask_max_question_chars: int = Field(default=2000, ge=10, le=8000)
    # Cross-Encoder logit below which evidence is treated as irrelevant (abstain).
    ask_min_rerank_score: float = -4.0
    ask_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    # Earlier completed turns of the conversation sent as chat history (0 disables).
    ask_history_turns: int = Field(default=3, ge=0, le=10)
    ask_history_token_budget: int = Field(default=1000, ge=0, le=16000)
    # V0/V1: "hybrid" answers general questions from the model's own knowledge when the
    # workspace has no relevant evidence, and blends cited workspace facts with general
    # knowledge (kept apart) when it has. "grounded" is the M3 behaviour: evidence only,
    # fixed abstention without evidence (the answer-quality evaluation uses it).
    ask_answer_mode: Literal["hybrid", "grounded"] = "hybrid"
    # After the first answer of a conversation, ask the LLM for a short title (one tiny
    # request, no retries, in the background). Off, or without an LLM: heuristic titles.
    conversation_titles_llm: bool = True
    # Model for titles. Unset: a small non-reasoning model on Groq (reasoning models spend
    # the tiny token budget on hidden reasoning and return an empty title), else LLM_MODEL.
    conversation_title_model: str | None = None

    # --- M3 evaluation dashboard ---------------------------------------------------------
    # Disabled by default; never allowed in production. Only listed user ids may read it.
    eval_dashboard_enabled: bool = False
    eval_dashboard_user_ids: Annotated[list[UUID], NoDecode] = Field(default_factory=list)
    eval_reports_dir: Path = Path(__file__).resolve().parents[5] / "ml" / "evaluation" / "reports"

    # --- M4 agent runtime (docs/architecture/agent-runtime.md) ---------------------------
    # The agent uses the Ask LLM settings unless AGENT_LLM_MODEL overrides the model.
    agent_enabled: bool = True
    agent_llm_model: str | None = None
    agent_max_steps: int = Field(default=8, ge=1, le=30)
    agent_max_tool_calls: int = Field(default=12, ge=1, le=60)
    agent_max_retries: int = Field(default=2, ge=0, le=5)
    agent_timeout_seconds: float = Field(default=300.0, gt=0, le=3600)
    agent_max_llm_calls: int = Field(default=12, ge=1, le=60)
    agent_max_output_tokens: int = Field(default=1500, ge=64, le=8192)
    agent_token_budget: int = Field(default=60000, ge=1000, le=1_000_000)
    agent_max_external_calls: int = Field(default=4, ge=0, le=30)
    # Runs one user may have queued/planning/running at once.
    agent_max_active_runs_per_user: int = Field(default=3, ge=1, le=20)
    agent_concurrency: int = Field(default=4, ge=1, le=32)
    agent_lease_seconds: int = Field(default=60, ge=10, le=600)
    agent_rate_limit_per_minute: int = Field(default=6, ge=1, le=600)
    agent_queue_name: str = "devasya:agents"
    # Changesets waiting longer than this are not resumed automatically.
    agent_approval_ttl_hours: int = Field(default=168, ge=1, le=24 * 30)
    # M9 recovery policy. The sweeper re-enqueues interrupted runs of THIS worker's queue only
    # (``agent_runs.queue_name``); runs from other queues/environments are never touched.
    agent_sweeper_enabled: bool = True
    # Queued runs that no worker started within this many hours are failed as ``expired``
    # instead of being started long after the user asked.
    agent_queued_max_age_hours: int = Field(default=24, ge=1, le=24 * 30)
    # A run resumed after an approval always has at least this long to finish.
    agent_resume_min_seconds: float = Field(default=60.0, ge=5, le=3600)

    # --- M4 document mutation service (collab internal API) ------------------------------
    # Base URL of apps/collab's internal HTTP API and the HS256 secret both sides share.
    # Unset: changesets can be proposed but not applied (503 document_service_unavailable).
    collab_internal_url: str | None = "http://127.0.0.1:1234"
    collab_internal_secret: SecretStr | None = None
    collab_internal_timeout_seconds: float = Field(default=15.0, gt=0, le=120)

    # --- M4 MCP (docs/architecture/mcp-server.md, mcp-client.md) -------------------------
    mcp_server_enabled: bool = True
    mcp_server_path: str = "/mcp"
    mcp_rate_limit_per_minute: int = Field(default=60, ge=1, le=6000)
    mcp_token_ttl_days: int = Field(default=90, ge=1, le=365)
    # Extra Host header values accepted on the MCP endpoint (DNS-rebinding protection), for
    # example the public API host behind a reverse proxy: ``api.example.com``. Loopback names
    # and the web/CORS hosts are always accepted in development and test.
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Fernet key(s), comma separated, newest first (rotation). Unset: credentials for
    # external MCP servers cannot be stored and authenticated connections are refused.
    mcp_encryption_keys: SecretStr | None = None
    mcp_client_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    mcp_client_max_tools: int = Field(default=100, ge=1, le=1000)
    mcp_client_max_result_bytes: int = Field(default=65536, ge=1024, le=1_048_576)
    # host:port pairs on private/loopback networks that owners may connect to. Honoured only
    # when APP_ENV is development or test (administrator-configured local integrations).
    mcp_client_allowed_private_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    mcp_client_allow_http: bool = False

    # --- M5 voice (docs/architecture/voice-pipeline.md, speech-providers.md) -------------
    voice_enabled: bool = True
    # "local": faster-whisper in-process (requires the `speech` extra and a model download).
    # "openai_compatible": /audio/transcriptions per utterance (final transcripts only).
    # "fake": deterministic test double (development/test only).
    voice_asr_provider: Literal["disabled", "local", "openai_compatible", "fake"] = "disabled"
    voice_asr_model: str = "base.en"
    voice_asr_language: str | None = "en"
    voice_asr_api_key: SecretStr | None = None
    voice_asr_base_url: str | None = None
    voice_asr_device: Literal["auto", "cpu", "cuda"] = "cpu"
    voice_asr_compute_type: str = "int8"
    voice_partial_interval_ms: int = Field(default=700, ge=200, le=5000)
    # "local": Kokoro ONNX in-process (requires the `speech` extra and model files).
    # "openai_compatible": /audio/speech with streamed PCM.
    voice_tts_provider: Literal["disabled", "local", "openai_compatible", "fake"] = "disabled"
    voice_tts_model: str = "kokoro-v1.0"
    voice_tts_voice: str = "af_heart"
    voice_tts_api_key: SecretStr | None = None
    voice_tts_base_url: str | None = None
    voice_tts_model_dir: Path = Path.home() / ".cache" / "devasya" / "kokoro"
    # Server-side Silero VAD (bundled with faster-whisper) or an energy detector fallback.
    voice_vad: Literal["silero", "energy"] = "silero"
    voice_vad_threshold: float = Field(default=0.5, gt=0, lt=1)
    voice_endpoint_silence_ms: int = Field(default=700, ge=200, le=3000)
    voice_min_speech_ms: int = Field(default=250, ge=50, le=2000)
    voice_barge_in_min_speech_ms: int = Field(default=250, ge=50, le=2000)
    voice_max_utterance_seconds: int = Field(default=30, ge=3, le=120)
    voice_session_timeout_seconds: int = Field(default=900, ge=60, le=7200)
    voice_idle_timeout_seconds: int = Field(default=120, ge=10, le=3600)
    voice_max_sessions_per_user: int = Field(default=2, ge=1, le=10)
    voice_max_sessions: int = Field(default=20, ge=1, le=1000)
    voice_ticket_ttl_seconds: int = Field(default=30, ge=5, le=300)
    voice_rate_limit_per_minute: int = Field(default=10, ge=1, le=600)

    # --- M6 multi-agent workflows (docs/architecture/multi-agent-orchestration.md) -------
    # Bounds for supervisor workflows (in addition to the M4 per-run limits above).
    multi_agent_max_subtasks: int = Field(default=8, ge=1, le=16)
    multi_agent_max_parallel: int = Field(default=3, ge=1, le=8)
    multi_agent_max_verification_rounds: int = Field(default=1, ge=0, le=3)
    multi_agent_subtask_timeout_seconds: float = Field(default=120.0, gt=0, le=1800)

    # --- M6 fine-tuned model adapters (docs/architecture/model-registry.md) --------------
    # Directory of a versioned artifact (``ml/artifacts/<task>/<version>``, with
    # ``artifact.json``). Unset: the base model / heuristic is used. A missing or invalid
    # artifact (checksum mismatch) logs a warning and falls back; it never yields fake output.
    reranker_artifact_dir: Path | None = None
    embedding_artifact_dir: Path | None = None
    classifier_artifact_dir: Path | None = None
    classifier_device: Literal["auto", "cpu", "mps", "cuda"] = "cpu"
    model_registry_dir: Path = Path(__file__).resolve().parents[5] / "ml" / "artifacts"

    # --- M7 knowledge graph (docs/architecture/knowledge-graph.md) -----------------------
    graph_enabled: bool = True
    # "heuristic": deterministic structural + pattern extractor (no model needed).
    # "llm": heuristic plus LLM relation extraction (uses the LLM_* settings; costs quota).
    graph_extractor: Literal["heuristic", "llm", "disabled"] = "heuristic"
    graph_max_entities_per_page: int = Field(default=80, ge=1, le=500)
    graph_auto_merge_threshold: float = Field(default=0.92, gt=0, le=1)
    graph_candidate_threshold: float = Field(default=0.75, gt=0, le=1)
    graph_max_depth: int = Field(default=2, ge=1, le=4)
    graph_max_nodes: int = Field(default=60, ge=1, le=500)
    graph_query_timeout_ms: int = Field(default=2000, ge=50, le=30000)
    # Ask uses graph retrieval in addition to hybrid retrieval when true.
    graph_rag_enabled: bool = True

    # --- M8 responsible AI (docs/architecture/responsible-ai.md) -------------------------
    # Prompt-injection screening of untrusted content (retrieved blocks, tool/MCP output).
    safety_injection_screening: bool = True
    # "flag": keep the content (spotlighted) and record a security event;
    # "redact": also replace detected instruction spans before the content reaches an LLM.
    safety_injection_action: Literal["flag", "redact"] = "redact"
    # Claim support checker for verification and grounding evaluation: "lexical" is
    # deterministic word coverage; "nli" loads a local NLI Cross-Encoder (inference extra).
    safety_claim_checker: Literal["lexical", "nli"] = "lexical"
    safety_nli_model: str = "cross-encoder/nli-deberta-v3-xsmall"
    safety_nli_device: Literal["auto", "cpu", "mps", "cuda"] = "cpu"
    # Data retention (days, 0 = keep). Applied by the worker's retention job.
    retention_agent_events_days: int = Field(default=90, ge=0, le=3650)
    retention_tool_invocations_days: int = Field(default=180, ge=0, le=3650)
    retention_voice_sessions_days: int = Field(default=30, ge=0, le=3650)
    retention_security_events_days: int = Field(default=365, ge=0, le=3650)
    # Owners see the Responsible AI dashboard of their workspace; global evaluation reports
    # are additionally gated by the M3 EVAL_DASHBOARD_* settings.
    responsible_ai_enabled: bool = True

    # --- M9 document upload (POST /captures/upload) --------------------------------------
    # Largest accepted file (bytes). Larger requests get 413 file_too_large.
    capture_upload_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    # Extracted text kept per file; longer documents are truncated with a visible note. The
    # upper bound is the capture content limit.
    capture_upload_max_chars: int = Field(default=100_000, ge=1000, le=100_000)

    # --- Web search and answer modes ------------------------------------------------------
    # Ask can search the web before answering (request ``web_search: true``) and cite the
    # results as [W1]... "duckduckgo" needs no key (HTML endpoint); "tavily" and "brave"
    # need WEB_SEARCH_API_KEY. "disabled" turns web search off. Pages are fetched through the
    # SSRF guard (public https addresses only, redirects re-validated, size capped).
    # "auto" (default): "groq" when LLM_PROVIDER=groq (Groq's built-in browser_search tool,
    # same key, no extra signup), else "duckduckgo" (which often answers bots with a
    # challenge page, so treat it as best effort).
    web_search_provider: Literal["auto", "groq", "duckduckgo", "tavily", "brave", "disabled"] = (
        "auto"
    )
    web_search_groq_model: str = "openai/gpt-oss-20b"
    web_search_api_key: SecretStr | None = None
    # Also search the web, without the user asking, when the workspace has nothing relevant.
    # Only factual lookups ("what is X", "who is", news, dates) with no workspace evidence.
    web_search_auto: bool = True
    web_search_max_results: int = Field(default=5, ge=1, le=10)
    # Top results whose pages are fetched and read (the rest contribute their snippet).
    web_search_fetch_pages: int = Field(default=3, ge=0, le=5)
    web_search_timeout_seconds: float = Field(default=4.0, gt=0, le=30)
    web_fetch_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    # Budget for all page fetches together; slower pages fall back to their snippet.
    web_fetch_total_seconds: float = Field(default=5.0, gt=0, le=60)
    web_fetch_max_bytes: int = Field(default=1_500_000, ge=10_000, le=10_000_000)
    web_fetch_max_chars: int = Field(default=3000, ge=200, le=20_000)
    # Answer modes. "fast": LLM_FAST_MODEL (unset: openai/gpt-oss-20b on Groq, else
    # LLM_MODEL). "deep": LLM_MODEL with more reasoning. "auto": LLM_MODEL as configured.
    llm_fast_model: str | None = None
    # reasoning_effort sent in deep mode. "auto": "high" only where it is known to be
    # accepted (Groq gpt-oss models), otherwise not sent. "none": never sent.
    llm_deep_reasoning_effort: Literal["auto", "none", "low", "medium", "high"] = "auto"
    # Reasoning tokens count against the output limit, so deep mode gets a larger one.
    llm_deep_max_output_tokens: int = Field(default=4096, ge=16, le=32768)

    @field_validator("web_search_api_key", "llm_fast_model", mode="before")
    @classmethod
    def _blank_web_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # --- OCR for scanned documents ---------------------------------------------------------
    # PDFs without selectable text are sent page by page (as images) to a vision model on an
    # OpenAI-compatible chat completions API. Unset: "groq" when LLM_PROVIDER=groq and
    # LLM_API_KEY is set, else "disabled" (scanned PDFs get the plain "no selectable text"
    # error). Resolution lives in devasya_api.documents.ocr.
    ocr_provider: Literal["groq", "openai_compatible", "disabled"] | None = None
    ocr_model: str = "qwen/qwen3.8-27b"
    # Unset: LLM_BASE_URL (or Groq's URL for OCR_PROVIDER=groq).
    ocr_base_url: str | None = None
    # Unset: LLM_API_KEY, reused only when OCR talks to the same base URL as the LLM.
    ocr_api_key: SecretStr | None = None
    ocr_max_pages: int = Field(default=10, ge=1, le=50)
    ocr_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    ocr_max_output_tokens: int = Field(default=2000, ge=100, le=8192)

    @field_validator("ocr_provider", "ocr_base_url", "ocr_api_key", mode="before")
    @classmethod
    def _blank_ocr_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "sentry_dsn",
        "llm_api_key",
        "agent_llm_model",
        "collab_internal_url",
        "collab_internal_secret",
        "mcp_encryption_keys",
        "voice_asr_api_key",
        "voice_asr_base_url",
        "voice_asr_language",
        "voice_tts_api_key",
        "voice_tts_base_url",
        "supabase_jwt_legacy_secret",
        "supabase_publishable_key",
        "otel_exporter_otlp_endpoint",
        "llm_base_url",
        "llm_model",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """``KEY=`` in an env file means "not configured", never an empty credential."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("eval_dashboard_user_ids", mode="before")
    @classmethod
    def _split_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def embedding_model_key(self) -> str:
        """Identifier stored with every vector; models are never mixed."""
        if self.embedding_provider == "hash":
            return "hash-test-double@v1"
        return f"{self.embedding_model}@{self.embedding_model_revision[:12]}"

    @field_validator(
        "cors_allowed_origins",
        "supabase_jwt_algorithms",
        "mcp_client_allowed_private_hosts",
        "mcp_allowed_hosts",
        mode="before",
    )
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def jwt_issuer(self) -> str | None:
        """Expected ``iss`` claim."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return None

    @property
    def jwks_url(self) -> str | None:
        """JWKS endpoint for asymmetric signing keys."""
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return None

    @model_validator(mode="after")
    def _validate_knowledge_settings(self) -> Settings:
        if self.embedding_provider == "hash" and self.app_env not in ("development", "test"):
            raise ValueError("EMBEDDING_PROVIDER=hash is a test double (development/test only)")
        if self.eval_dashboard_enabled and self.app_env == "production":
            raise ValueError("EVAL_DASHBOARD_ENABLED must be false in production")
        if self.llm_provider != "disabled":
            if not self.llm_model:
                raise ValueError("LLM_MODEL is required when LLM_PROVIDER is set")
            if self.llm_provider == "openai_compatible" and not self.llm_base_url:
                raise ValueError("LLM_BASE_URL is required for LLM_PROVIDER=openai_compatible")
            if self.llm_provider != "openai_compatible" and (
                self.llm_api_key is None or not self.llm_api_key.get_secret_value()
            ):
                raise ValueError("LLM_API_KEY is required for this LLM_PROVIDER")
        dev = self.app_env in ("development", "test")
        if not dev and "fake" in (self.voice_asr_provider, self.voice_tts_provider):
            raise ValueError("VOICE_*_PROVIDER=fake is a test double (development/test only)")
        if self.voice_asr_provider == "openai_compatible" and not self.voice_asr_base_url:
            raise ValueError(
                "VOICE_ASR_BASE_URL is required for VOICE_ASR_PROVIDER=openai_compatible"
            )
        if self.voice_tts_provider == "openai_compatible" and not self.voice_tts_base_url:
            raise ValueError(
                "VOICE_TTS_BASE_URL is required for VOICE_TTS_PROVIDER=openai_compatible"
            )
        if self.mcp_client_allow_http and not dev:
            raise ValueError("MCP_CLIENT_ALLOW_HTTP is allowed in development/test only")
        return self

    @model_validator(mode="after")
    def _validate_deployed_environments(self) -> Settings:
        if self.app_env not in ("staging", "production"):
            return self
        for origin in self.cors_allowed_origins:
            if origin == "*":
                raise ValueError("CORS_ALLOWED_ORIGINS must not contain '*' in staging/production")
            if urlsplit(origin).scheme != "https":
                raise ValueError("CORS_ALLOWED_ORIGINS must be https origins in staging/production")
        for name in ("database_url", "redis_url"):
            if name not in self.model_fields_set:
                raise ValueError(f"{name.upper()} must be set explicitly in staging/production")
        if (
            self.app_env == "production"
            and self.database_url.get_secret_value()
            == self.migration_database_url.get_secret_value()
        ):
            raise ValueError("DATABASE_URL and MIGRATION_DATABASE_URL must differ in production")
        if not self.supabase_url or urlsplit(self.supabase_url).scheme != "https":
            raise ValueError("SUPABASE_URL must be an https URL in staging/production")
        if "worker_database_url" not in self.model_fields_set:
            raise ValueError("WORKER_DATABASE_URL must be set explicitly in staging/production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings (cached)."""
    return Settings()

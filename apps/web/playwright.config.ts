import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end harness. Authentication is SIMULATED: a local mock Supabase Auth server
 * (e2e/support/mock-auth-server.ts, port 54329) stands in for Supabase + Google. It issues
 * real ES256-signed tokens that the API and collab server verify through its JWKS.
 * Nothing here exercises Google OAuth itself.
 *
 * Required local infra: Postgres on :5433 (migrated), Redis on :6379.
 * Set E2E_REUSE_SERVERS=1 to reuse servers that are already running (they must use the
 * same mock auth settings).
 */
const WEB_PORT = 3000;
const AUTH_PORT = 54329;
const API_PORT = 8000;
const COLLAB_PORT = 1234;
const LLM_PORT = 54330;
// Real external MCP server (official TypeScript SDK) used by the integrations spec.
const EXTERNAL_MCP_PORT = 8124;

const webUrl = `http://localhost:${WEB_PORT}`;
const authUrl = `http://127.0.0.1:${AUTH_PORT}`;
const llmUrl = `http://127.0.0.1:${LLM_PORT}`;
// Fixed id of mock user "a" so the API can allow-list it for the evaluation dashboard.
const EVAL_USER_A_ID = "0a0a0a0a-1111-4222-8333-a0a0a0a0a0a0";
const reuse = process.env.E2E_REUSE_SERVERS === "1";
/**
 * Extra Chromium flags, space-separated, e.g. E2E_CHROMIUM_ARGS="--single-process" where a
 * restricted environment (an agent sandbox) can't start Chromium's renderer processes.
 * Empty by default. e2e/support/voice-audio.ts applies the same flags to its own launches.
 */
function extraChromiumArgs(): string[] {
  return (process.env.E2E_CHROMIUM_ARGS ?? "").split(/\s+/).filter(Boolean);
}

// ISOLATION (M9). The suite never touches the shared development database or Redis DB 0:
// it runs on the dedicated database `devasya_e2e` (created/migrated by scripts/e2e-db.sh,
// `make e2e` does this) and Redis database 1, with its own agent queue. Refuse to start if
// anything points at the development database.
const E2E_DB = process.env.E2E_DATABASE_NAME ?? "devasya_e2e";
if (E2E_DB === "devasya" || !/^devasya_(e2e|tmp_[a-z0-9_]+)$/.test(E2E_DB)) {
  throw new Error(`E2E_DATABASE_NAME must be devasya_e2e or devasya_tmp_*, got "${E2E_DB}"`);
}
const pgUrl = (role: string, driver = "postgresql+asyncpg") =>
  `${driver}://devasya_${role}:devasya_${role}_dev_password@localhost:5433/${E2E_DB}`;
const E2E_REDIS_URL = "redis://localhost:6379/1";
const dbEnv = {
  DATABASE_URL: pgUrl("app"),
  WORKER_DATABASE_URL: pgUrl("worker"),
  // Migrations are applied by scripts/e2e-db.sh; the servers never migrate.
  MIGRATION_DATABASE_URL: pgUrl("migrator"),
  REDIS_URL: E2E_REDIS_URL,
};
const collabDatabaseUrl = pgUrl("collab", "postgres");
for (const [name, value] of Object.entries(dbEnv)) {
  if (!value.endsWith(`/${E2E_DB}`) && name !== "REDIS_URL")
    throw new Error(`${name} not isolated`);
}
// Test helpers (e2e/support/db.ts, graph.ts) read these.
process.env.COLLAB_DATABASE_URL = collabDatabaseUrl;
process.env.E2E_WORKER_PG_URL = pgUrl("worker", "postgres");

// Embeddings: the real cached bge-small model by default; E2E_EMBEDDING_PROVIDER=hash uses the
// deterministic test double (CI without a model cache). Reports must say which one ran.
const embeddingProvider = process.env.E2E_EMBEDDING_PROVIDER === "hash" ? "hash" : "local";
const retrievalEnv = {
  EMBEDDING_PROVIDER: embeddingProvider,
  RERANKER_PROVIDER: "local",
  // The API and worker also read apps/api/.env. Environment variables win, so blank out
  // anything a developer may have configured there for live use: no real LLM key is sent to
  // the mock server and no E2E errors or traces reach a real Sentry/OTLP project.
  // Provider isolation: whatever apps/api/.env says, the LLM is the local mock server below
  // and the key is a dummy, so no test can reach Groq/OpenAI or spend quota.
  LLM_API_KEY: "e2e-dummy-not-a-real-key",
  SENTRY_DSN: "",
  OTEL_EXPORTER_OTLP_ENDPOINT: "",
};
console.log(
  `[e2e] embeddings: ${embeddingProvider === "local" ? "REAL local model (bge-small)" : "HASH test double"}; ` +
    "reranker: REAL local cross-encoder; LLM: SIMULATED mock server; auth: SIMULATED",
);

// TEST-ONLY secrets. They protect nothing real: they exist so the agent, MCP and collab
// document service run for end-to-end tests against local, disposable data.
const E2E_COLLAB_INTERNAL_SECRET = "e2e-only-collab-internal-secret-0123456789abcdef";
const E2E_MCP_ENCRYPTION_KEYS = "kRinXfSP6PVTUcCXd-0a8hEikaWT2TcDzsfpYwSIfxo=";
// A queue of its own so a developer's long-running agent worker never picks up test runs.
const E2E_AGENT_QUEUE = "devasya:agents:e2e";
// Voice (M5): REAL local providers (faster-whisper ASR, Kokoro TTS, Silero VAD). Only the LLM
// that writes the answers is simulated. Needs the API's `speech` extra and the cached models.
const voiceEnv = {
  VOICE_ENABLED: "true",
  VOICE_ASR_PROVIDER: "local",
  VOICE_TTS_PROVIDER: "local",
  // Many sessions come from the same few test users.
  VOICE_MAX_SESSIONS_PER_USER: "10",
  VOICE_RATE_LIMIT_PER_MINUTE: "300",
};
const agentEnv = {
  AGENT_ENABLED: "true",
  AGENT_QUEUE_NAME: E2E_AGENT_QUEUE,
  // Many runs come from the same few test users.
  AGENT_RATE_LIMIT_PER_MINUTE: "300",
  AGENT_MAX_ACTIVE_RUNS_PER_USER: "20",
  COLLAB_INTERNAL_URL: `http://127.0.0.1:${COLLAB_PORT}`,
  COLLAB_INTERNAL_SECRET: E2E_COLLAB_INTERNAL_SECRET,
  MCP_ENCRYPTION_KEYS: E2E_MCP_ENCRYPTION_KEYS,
};

export default defineConfig({
  testDir: "./e2e",
  testMatch: /.*\.spec\.ts/,
  // Knowledge specs wait for projection, indexing and (first request) model loading.
  timeout: 120_000,
  fullyParallel: true,
  workers: process.env.CI ? 2 : 3,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: { baseURL: webUrl, trace: "on-first-retry" },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], launchOptions: { args: extraChromiumArgs() } },
    },
  ],
  webServer: [
    {
      name: "mock-auth (simulated Supabase Auth)",
      command: "node --experimental-strip-types e2e/support/mock-auth-server.ts",
      url: `${authUrl}/auth/v1/health`,
      reuseExistingServer: reuse,
      timeout: 30_000,
      env: {
        MOCK_AUTH_PORT: String(AUTH_PORT),
        MOCK_AUTH_ALLOWED_ORIGINS: webUrl,
        MOCK_AUTH_USER_A_ID: EVAL_USER_A_ID,
      },
    },
    {
      name: "api",
      command: `cd ../api && uv run uvicorn devasya_api.main:app --host 127.0.0.1 --port ${API_PORT}`,
      url: `http://127.0.0.1:${API_PORT}/api/v1/health`,
      reuseExistingServer: reuse,
      timeout: 120_000,
      env: {
        SUPABASE_URL: authUrl,
        // Dummy value: the mock auth server does not check the apikey.
        SUPABASE_PUBLISHABLE_KEY: "sb_publishable_e2e_dummy_not_a_real_key",
        WEB_APP_URL: webUrl,
        CORS_ALLOWED_ORIGINS: webUrl,
        APP_ENV: "development",
        LOG_LEVEL: "WARNING",
        ...dbEnv,
        ...retrievalEnv,
        // SIMULATED LLM (e2e/support/mock-llm-server.ts): no model runs.
        LLM_PROVIDER: "openai_compatible",
        LLM_MODEL: "mock-grounded-1",
        LLM_BASE_URL: `${llmUrl}/v1`,
        // Many Ask calls come from the same few test users.
        ASK_RATE_LIMIT_PER_MINUTE: "300",
        // Evaluation dashboard: enabled for mock user "a" only (user "b" must get a 404).
        EVAL_DASHBOARD_ENABLED: "true",
        EVAL_DASHBOARD_USER_IDS: EVAL_USER_A_ID,
        ...agentEnv,
        ...voiceEnv,
        // The external MCP server of the integrations spec listens on loopback over http.
        MCP_CLIENT_ALLOW_HTTP: "true",
        MCP_CLIENT_ALLOWED_PRIVATE_HOSTS: `127.0.0.1:${EXTERNAL_MCP_PORT}`,
      },
    },
    {
      name: "mock-llm (simulated OpenAI-compatible LLM)",
      command: "node --experimental-strip-types e2e/support/mock-llm-server.ts",
      url: `${llmUrl}/health`,
      reuseExistingServer: reuse,
      timeout: 30_000,
      env: { MOCK_LLM_PORT: String(LLM_PORT) },
    },
    {
      name: "worker (ARQ: outbox relay and indexing)",
      // ARQ logs to stderr; merge it so Playwright can see the start-up line.
      command: "cd ../api && uv run arq devasya_api.workers.settings.WorkerSettings 2>&1",
      wait: { stdout: /Starting worker for/ },
      reuseExistingServer: reuse,
      timeout: 120_000,
      env: {
        ...dbEnv,
        APP_ENV: "development",
        LOG_LEVEL: "WARNING",
        ...retrievalEnv,
        // The outbox worker never calls an LLM (heuristic graph), but pin it anyway.
        LLM_PROVIDER: "openai_compatible",
        LLM_MODEL: "mock-grounded-1",
        LLM_BASE_URL: `${llmUrl}/v1`,
      },
    },
    {
      name: "agent worker (ARQ: agent runs and approvals)",
      // ARQ logs to stderr; merge it so Playwright can see the start-up line.
      command:
        "cd ../api && uv run arq devasya_api.workers.agent_settings.AgentWorkerSettings 2>&1",
      wait: { stdout: /Starting worker for/ },
      reuseExistingServer: reuse,
      timeout: 120_000,
      env: {
        ...dbEnv,
        APP_ENV: "development",
        LOG_LEVEL: "WARNING",
        ...retrievalEnv,
        // SIMULATED LLM (e2e/support/mock-llm-server.ts, agent mode): no model runs.
        LLM_PROVIDER: "openai_compatible",
        LLM_MODEL: "mock-grounded-1",
        LLM_BASE_URL: `${llmUrl}/v1`,
        ...agentEnv,
      },
    },
    {
      name: "external MCP server (official TypeScript SDK test server)",
      command: `node --experimental-strip-types e2e/support/mcp-server.ts --port ${EXTERNAL_MCP_PORT}`,
      url: `http://127.0.0.1:${EXTERNAL_MCP_PORT}/health`,
      reuseExistingServer: reuse,
      timeout: 30_000,
    },
    {
      name: "collab",
      command: "pnpm --filter @devasya/collab exec tsx src/index.ts",
      url: `http://127.0.0.1:${COLLAB_PORT}/health`,
      reuseExistingServer: reuse,
      timeout: 120_000,
      env: {
        COLLAB_AUTH_MODE: "supabase",
        SUPABASE_URL: authUrl,
        COLLAB_DATABASE_URL: collabDatabaseUrl,
        COLLAB_ALLOWED_ORIGINS: webUrl,
        COLLAB_PORT: String(COLLAB_PORT),
        COLLAB_INTERNAL_SECRET: E2E_COLLAB_INTERNAL_SECRET,
      },
    },
    {
      name: "web (production build)",
      // The build inlines NEXT_PUBLIC_* values, so they are set for both steps.
      command: "pnpm build && pnpm start",
      url: webUrl,
      reuseExistingServer: reuse,
      timeout: 300_000,
      env: {
        NEXT_PUBLIC_SUPABASE_URL: authUrl,
        // Dummy value: the mock auth server does not check it.
        NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "sb_publishable_e2e_dummy_not_a_real_key",
        NEXT_PUBLIC_SITE_URL: webUrl,
        NEXT_PUBLIC_API_BASE_URL: `http://127.0.0.1:${API_PORT}`,
        NEXT_PUBLIC_COLLAB_URL: `ws://127.0.0.1:${COLLAB_PORT}`,
      },
    },
  ],
});

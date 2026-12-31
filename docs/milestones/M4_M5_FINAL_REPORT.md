# M4 + M5 final engineering report

Date: 2026-12-22. Branch `m4-m5-agents-voice` (local, created from the uncommitted M3 tree, HEAD
`6db8ded`). **Nothing is committed, pushed or deployed. No git remote is configured.**
Details per milestone: [M4.md](M4.md), [M5.md](M5.md).

## How to read this report

| Label           | Meaning                                                                                                                                           |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Real provider   | A third-party hosted service was called. **None in M4/M5.**                                                                                       |
| Real local      | Real software on this machine: PostgreSQL 17 + pgvector, Redis, collab, ARQ workers, faster-whisper, Silero, Kokoro, Chromium, official MCP SDKs. |
| Synthetic audio | Speech generated with macOS `say`, fed as a WAV (Python tests) or through Chromium's fake microphone (Playwright). Not a physical microphone.     |
| Scripted LLM    | Deterministic test double (Python scripted provider, `e2e/support/mock-llm-server.ts`). Not Groq.                                                 |
| Simulated auth  | Mock Supabase Auth issuing real ES256 tokens (M2/M3 harness).                                                                                     |

## 1. Branch and repository state

- Branch `m4-m5-agents-voice`; 457 changed or untracked paths relative to `6db8ded` (this includes
  the earlier uncommitted M2–M3 work).
- `docs/PRODUCT_SPEC.md` (untracked, last modified 2026-12-18 16:27, before M4) and `legacy/`
  are unchanged.
- Dev database backed up before migration 0006: `~/devasya-m4m5/backup/devasya-pre-0006.dump`.
  No volumes deleted. On 2026-12-22 Colima had stopped; it was restarted with `colima start` and
  the existing volumes (`devasya-postgres-data`, `devasya-redis-data`) came back intact
  (head `0006`, 21,001 pages).

## 2–9. What was built

| #   | Area                  | Summary                                                                                                                                                                                                                                                                                                        |
| --- | --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2   | M4 architecture       | Agent runtime inside the existing API package plus an ARQ agent worker (`make dev-agent`). No new microservice. Contract: [m4-m5-integration-contract.md](../architecture/m4-m5-integration-contract.md).                                                                                                      |
| 3   | LangGraph             | One graph: resolve scope → plan → select tool → execute → validate (bounded loop) → approval interrupt → summarize. [agent-runtime.md](../architecture/agent-runtime.md), ADR 0007.                                                                                                                            |
| 4   | Durability            | `AsyncPostgresSaver` on schema `agent_checkpoint` (worker-only); leases, sweeper, resume after crash or approval, cancel, retry from checkpoint, idempotent tool keys, limits on steps/tools/LLM calls/tokens/external calls/time.                                                                             |
| 5   | Tools and permissions | Typed registry; 14 Devasya tools shared by agent, MCP and voice; WRITE tools only propose changesets; ADMIN tools cannot be registered; role checked at call time; every call audited in `tool_invocations` without content. [agent-tools-and-permissions.md](../architecture/agent-tools-and-permissions.md). |
| 6   | Changesets            | Proposal → preview diff → approve (apply via collab on the live Y.Doc) / reject → undo by a compensating changeset. Block fingerprints detect conflicts; only touched blocks change. [agent-changesets.md](../architecture/agent-changesets.md).                                                               |
| 7   | MCP server            | Official Python SDK 2.3.0, Streamable HTTP at `/mcp`, personal workspace-scoped tokens (hashed, `read` / `propose` scopes), rate limit, audit. [mcp-server.md](../architecture/mcp-server.md).                                                                                                                 |
| 8   | MCP client            | Official SDK Streamable HTTP client; SSRF guard with IP pinning; Fernet-encrypted credentials; tools disabled on discovery; jsonschema input validation; external side effects only after approval. [mcp-client.md](../architecture/mcp-client.md).                                                            |
| 9   | Agent UI              | Delegate page (task input, history, live events over SSE, plan, tool activity, cancel, retry, waiting-for-approval state), changeset review (diff, audit, approve/reject/undo), Settings → Integrations (tokens, external servers, tool permissions, recent invocations).                                      |

## 10–14. Voice

| #   | Area               | Summary                                                                                                                                                                                                                                                                                        |
| --- | ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 10  | Architecture       | Browser AudioWorklet → authenticated WebSocket → server VAD/endpointing → streaming ASR → M3 Ask or M4 agent → sentence-chunked streaming TTS → Web Audio playback. ADR 0009, [voice-pipeline.md](../architecture/voice-pipeline.md).                                                          |
| 11  | ASR                | Local faster-whisper `base.en` (int8, CPU) with partials by re-decoding; `openai_compatible` adapter (final only). Tested with real local model + synthetic speech; hosted adapter not tested against a real service. WER 0.067 on 5 synthetic utterances.                                     |
| 12  | TTS                | Local Kokoro ONNX (24 kHz, 54 voices); `openai_compatible` adapter. Local tested for real; hosted adapter not tested against a real service.                                                                                                                                                   |
| 13  | VAD / interruption | Server Silero VAD (energy fallback) with endpointing; browser energy VAD for instant local barge-in. Barge-in cancels the turn's LLM stream and TTS; frames of old turn ids are dropped on both ends. [voice-interruption.md](../architecture/voice-interruption.md).                          |
| 14  | Voice UI           | Talk page in the shell: Ask/Delegate mode, start/stop, mute, push-to-talk and hands-free, interrupt, replay, voice and sensitivity selectors, live + editable transcript, citations, delegate panel with explicit Approve/Reject, clear mic indicator, missing-provider and permission states. |

## 15. Database migrations

`0006_agents_mcp_voice`: agent runs/events, tool invocations, changesets/events, MCP access
tokens (hash only; resolved by SECURITY DEFINER `app_security.resolve_mcp_token`, owned by
`devasya_authz`), MCP connections/secrets/tools, voice sessions, LangGraph checkpoint schema.
All tables FORCE RLS with explicit per-role policies and column grants. Round-trip
(0006 → 0005 → … → base → head) and fresh-database install pass; the role audit snapshot covers
the new tables.

## 16. Security assessment (evidence-based, local)

- Tenant isolation: RLS on every new table; runs, changesets, voice sessions and tokens are
  private to their user and require current membership. Tests: another user's run, changeset,
  checkpoint and foreign page ids return not found.
- No elevation: tools run as `devasya_app` with the run user's id; no SQL, shell, file,
  environment or admin tools exist; viewers cannot propose.
- Untrusted data: tool output, retrieved text, MCP descriptions/results and transcripts are placed
  in delimited data sections; malicious MCP tool output tests pass.
- SSRF: loopback, private, link-local and metadata addresses, IPv4-mapped and decimal/octal IP
  forms, DNS names resolving to private IPs and redirects are refused (unit + Playwright test).
- Secrets: MCP credentials stored as Fernet ciphertext only; MCP tokens hashed; voice tickets
  hashed and single use; collab internal API signed per request with body hash and replay
  protection. Log-scrubbing tests for voice telemetry and MCP pass. `make secrets` passes.
- Not assessed: external penetration test, multi-instance deployment, production proxy headers.

## 17. Tests and E2E evidence (2026-12-22, logs in `~/devasya-m4m5/final/`)

| Suite                                                                                                               | Result                                                        |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `make check` (secrets, ESLint/Prettier/ruff, TypeScript strict, mypy strict API 296 files + ML, unit tests, builds) | exit 0                                                        |
| API unit                                                                                                            | 576 passed                                                    |
| API integration (`make test-integration`)                                                                           | 416 passed                                                    |
| `make test-agents`                                                                                                  | 98 passed                                                     |
| `make test-mcp`                                                                                                     | 173 passed                                                    |
| `make test-voice`                                                                                                   | 107 unit + 19 integration + 8 ML speech passed                |
| Collab                                                                                                              | 268 passed (15 files)                                         |
| Web unit / UI package                                                                                               | 326 passed / 5 passed                                         |
| ML                                                                                                                  | 66 passed; mypy and ruff clean                                |
| `make db-audit`                                                                                                     | 10 passed                                                     |
| `make migrate-roundtrip`                                                                                            | OK                                                            |
| `make db-fresh-check`                                                                                               | OK (44 isolation + 10 audit tests on an empty tmpfs Postgres) |
| API Docker image (`docker build -f apps/api/Dockerfile .`)                                                          | built                                                         |
| `make e2e`: full Playwright suite, all servers started by Playwright from a clean process state                     | **65 passed, 0 failed, 0 skipped** (2.3 min)                  |

Playwright scenarios (all in the full run above):

| Scenario                                                                                             | Spec               | Result | Real / simulated                                             |
| ---------------------------------------------------------------------------------------------------- | ------------------ | ------ | ------------------------------------------------------------ |
| A delegate → plan → changeset → diff → approve → page + audit                                        | `delegate.spec.ts` | PASS   | real agent worker, collab, DB; scripted LLM                  |
| B reject unchanged; approve another; undo keeps an unrelated editor edit                             | `delegate.spec.ts` | PASS   | same                                                         |
| C MCP: token in UI → TS SDK client reads, proposes create_page → approve in UI → client sees applied | `mcp.spec.ts`      | PASS   | official TS SDK client against the real server               |
| D voice Ask → transcript → streamed answer → TTS → citation opens page                               | `talk.spec.ts`     | PASS   | real ASR/TTS/browser pipeline; synthetic audio; scripted LLM |
| E voice Delegate → plan → spoken summary → explicit approve → applied                                | `talk.spec.ts`     | PASS   | same                                                         |
| F barge-in while speaking → playback stops, old turn cancelled, new utterance handled                | `talk.spec.ts`     | PASS   | same                                                         |

Fixes made during final verification: one ESLint error in `e2e/talk.spec.ts` (Playwright fixture
callback named `use`); Prettier formatting of 10 new docs; a race in the unit test
`test_barge_in_during_tts_stops_old_audio_and_next_turn_runs` (the test assumed generation had
finished before barge-in; it now waits for `answer.done`, and barge-in during generation remains
covered by separate unit and integration tests). After the fix it passed 5 runs in a row and in
`make check`.

## 18. Measured latency and performance (local, CPU, synthetic speech, no LLM time)

| Metric                              | p50     | p95     |
| ----------------------------------- | ------- | ------- |
| First partial transcript            | 1050 ms | 1589 ms |
| End of utterance → final transcript | 533 ms  | 1333 ms |
| TTS first audio                     | 928 ms  | 1499 ms |
| Barge-in detection → stop (server)  | 0.4 ms  | 0.5 ms  |
| Speech start → `turn.interrupted`   | 298 ms  | 303 ms  |

Source: `ml/evaluation/reports/voice-20261218T211654Z/report.json`. Agent restart recovery ≈ 20 s
(lease expiry). No load tests. LLM time-to-first-token was not measured against a real provider.

## 19. Provider configuration completed

- Local: Postgres/Redis (Colima), local embeddings and reranker (M3), local faster-whisper and
  Kokoro (`uv sync --extra inference --extra speech`; Kokoro files in `~/.cache/devasya/kokoro`).
- Existing from M3: Groq key and Supabase project URL/publishable key in git-ignored env files.
  Groq was **not** used in M4/M5 (quota preserved).

## 20. External setup still required

- Groq (or another LLM) quota for a live agent evaluation: `LIVE=1 make agent-evaluate`.
- Resuming the M3 live answer evaluation: `scripts/rag-eval.sh --offset 86` (87 questions still
  unscored; M3 live answer metrics remain partial and indicative).
- `COLLAB_INTERNAL_SECRET` (same value in API and collab) and `MCP_ENCRYPTION_KEYS` in local env
  files to use changesets and authenticated MCP connections outside the test harness.
- Optional hosted ASR/TTS (`VOICE_*_PROVIDER=openai_compatible` + base URL + key).
- Google OAuth in Supabase, Sentry DSN, CI on GitHub, deployment: unchanged from M3, not done.

## 21. Known limitations

- No real LLM in any M4/M5 test; agent planning quality with a real model is unknown.
- No physical microphone or human speech tested; WER from 5 synthetic utterances only.
- Hosted `openai_compatible` speech adapters untested against real services.
- Collab internal API replay cache and locks are per process (single collab instance).
- Checkpoints are not pruned; no load tests; Kokoro depends on GPL espeak-ng.
- Earlier evaluation reports were not modified; no new M3 evaluation was run.

## 22. Acceptance checklist

PASS = verified by a test or command run in this effort. NOT TESTED = not verified. FAIL = verified
not to meet the requirement (none).

### M4 agents

| Criterion                                               | Status     | Evidence                                             |
| ------------------------------------------------------- | ---------- | ---------------------------------------------------- |
| LangGraph orchestration works                           | PASS       | agent tests, Scenario A (scripted LLM)               |
| Durable agent runs persist                              | PASS       | integration tests, `agent_runs`/events               |
| Checkpoints survive worker restart                      | PASS       | SIGKILL restart test                                 |
| Tool registry typed and permission-scoped               | PASS       | registry/tool unit + integration tests               |
| Agent retrieves real workspace knowledge                | PASS       | M3 retrieval via `search_workspace`; Scenario A      |
| Multi-step bounded tasks                                | PASS       | limit tests, 26/26 scripted tasks                    |
| Agent can be cancelled                                  | PASS       | unit/integration + Playwright cancel test            |
| Agent can resume safely                                 | PASS       | approval resume, retry from checkpoint, restart test |
| Changesets preview/approve/reject/undo                  | PASS       | 9 real-collab tests, Scenarios A/B                   |
| Stale changesets cannot overwrite newer edits           | PASS       | conflict and undo-conflict tests                     |
| AI changes flow through canonical Yjs/document services | PASS       | projection/outbox/revision asserted after apply      |
| Agent UI works end to end                               | PASS       | Scenarios A/B, run error/retry/cancel specs          |
| Agent quality with a real LLM                           | NOT TESTED | no live provider run                                 |

### M4 MCP

| Criterion                                         | Status     | Evidence                                              |
| ------------------------------------------------- | ---------- | ----------------------------------------------------- |
| Official MCP server works with a real test client | PASS       | Python + TS SDK interop, Scenario C                   |
| Tool discovery                                    | PASS       | interop tests                                         |
| Tool invocation                                   | PASS       | interop tests, real tools                             |
| User and workspace permissions enforced           | PASS       | scope, role and foreign-id tests                      |
| Mutating tools require approval                   | PASS       | pending changeset → UI approval (Scenario C)          |
| MCP client connects to an external test server    | PASS       | SDK test server subprocess + Playwright               |
| External tool schemas validated                   | PASS       | invalid-argument and schema-change tests              |
| Secrets encrypted                                 | PASS       | ciphertext-only DB check, no secret in responses/logs |
| SSRF protection works                             | PASS       | unit SSRF matrix + Playwright                         |
| MCP invocation audited                            | PASS       | `tool_invocations` assertions                         |
| Third-party MCP clients (Claude Desktop, Cursor)  | NOT TESTED | only official SDK clients                             |

### M5 voice

| Criterion                                             | Status             | Evidence                                                        |
| ----------------------------------------------------- | ------------------ | --------------------------------------------------------------- |
| Browser audio capture works                           | PASS (fake device) | Chromium fake microphone with synthetic speech; no physical mic |
| Authenticated audio streaming                         | PASS               | ticket auth tests, E2E                                          |
| VAD works                                             | PASS               | endpointing tests on synthetic speech, silence, noise           |
| Streaming ASR with a configured provider              | PASS (local)       | faster-whisper; hosted adapter NOT TESTED                       |
| Partial and final transcripts                         | PASS               | integration + Scenario D                                        |
| Ask mode through voice                                | PASS               | Scenario D (scripted LLM)                                       |
| Delegate mode through voice                           | PASS               | Scenario E (scripted LLM)                                       |
| Streaming TTS with a configured provider              | PASS (local)       | Kokoro; hosted adapter NOT TESTED                               |
| User can interrupt spoken responses                   | PASS               | Scenario F, barge-in tests                                      |
| Interruption cancels the correct generation and audio | PASS               | turn-id tests, barge-in during TTS and during generation        |
| Sessions clean up after logout/disconnect             | PASS               | Playwright cleanup specs, session tests                         |
| No raw audio stored by default                        | PASS               | schema has no audio column; telemetry scrubbing test            |
| Voice approval respects changeset rules               | PASS               | confirmation-id tests, Scenario E                               |
| Real microphone and human speech                      | NOT TESTED         | synthetic audio only                                            |

### Engineering

| Criterion                            | Status              | Evidence                                                                  |
| ------------------------------------ | ------------------- | ------------------------------------------------------------------------- |
| Existing M1–M3 tests still pass      | PASS                | full suites above                                                         |
| New unit / integration tests pass    | PASS                | 576 / 416                                                                 |
| Agent / MCP / voice tests pass       | PASS                | 98 / 173 / 134                                                            |
| Playwright E2E passes                | PASS                | 65/65, full suite                                                         |
| TypeScript strict / mypy strict      | PASS                | `make check`                                                              |
| Secret scanning                      | PASS                | `make secrets` in `make check`                                            |
| Fresh database migrations            | PASS                | `make db-fresh-check`                                                     |
| No private data in logs or telemetry | PASS (tested paths) | scrubbing tests for voice, MCP, tools; not a full audit of every log line |
| Documentation complete               | PASS                | architecture docs, ADRs 0007–0009, M4.md, M5.md, this report              |
| Production readiness                 | NOT TESTED          | no real provider verification, no deployment                              |

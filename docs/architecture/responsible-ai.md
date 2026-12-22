# Responsible AI (M8)

Controls that keep Devasya's AI features within what the user asked for and what the
workspace contains, and the evidence that they work. Contract:
[m6-m8-integration-contract.md](m6-m8-integration-contract.md) section 5. Decision record:
[ADR 0012](../decisions/0012-responsible-ai-controls.md). Data handling, retention and
deletion: [privacy-and-governance.md](privacy-and-governance.md).

## Instruction hierarchy

From most to least trusted:

1. **System prompts** written in code (`ask.prompt.SYSTEM_PROMPT`, `agents.prompts`). They
   are constants: nothing from the question, evidence or tools is interpolated into them.
2. **The user's request** (question, delegate request), placed in the user message and
   escaped.
3. **Untrusted content**: workspace blocks, graph facts, tool output, external MCP results,
   fetched text, earlier agent observations. It is data. It is escaped and delimited
   (`<evidence>` in Ask, `<untrusted_data>` for agents), screened for instruction-like text,
   and it can never change permissions, approvals or tool availability.

Permissions never depend on what a model says. The tool registry checks origin, MCP scope and
the caller's _current_ role in the database on every call; writes only create changesets
that a person approves (M4); RLS is the final backstop for every query.

## Trust boundaries

```
 TRUSTED                         │ UNTRUSTED (data only: escaped, delimited, screened)
                                 │
 system prompts (code constants) │  workspace blocks ──┐ (collab projection, devasya_collab)
 user request (verified JWT or   │  graph facts ───────┤ (graph worker screens before extraction)
   MCP token, escaped)           │  agent observations ┤ (agents: screen + wrap_untrusted)
                                 │  external MCP ──────┘ (SSRF guard, schema + size checks,
                                 │     results           screen + redact, mcp_client event)
                                 │          │
        ┌────────────────────────┴──────────▼─────────────────────────┐
        │ prompt: system message (constant) + user message with       │
        │ <evidence> / <untrusted_data> sections                      │
        └───────────────┬─────────────────────────────────────────────┘
                        ▼
                       LLM ──▶ answer ──▶ validate_citations ──▶ stored with citations
                        │
                        └──▶ tool call ──▶ ToolRegistry: origin, MCP scope, current role
                                           (database) ──▶ read, or changeset for approval
 every query: devasya_app / devasya_worker under RLS
```

Everything on the right crosses a trust boundary: it is screened and delimited before a
model reads it, and it never decides which tools run or with which permissions.

## Controls per subsystem

| Subsystem              | Controls                                                                                                                                                                                                                                                                                                                                                   | Where                                                                    |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| Ingestion / projection | Blocks are written only by the collab role; text is never executed. Graph extraction screens every block and never turns instruction-like text into entities (records `graph` events).                                                                                                                                                                     | `workers/`, `graph/extract.py` (Graph workstream)                        |
| Retrieval / Ask        | RLS on every query; abstention gate (`ASK_MIN_RERANK_SCORE`); evidence screened, flagged blocks redacted and marked, one `ask` security event per request; prompt escaping; `validate_citations` drops labels that are not in the evidence; graph facts labelled inferred/confirmed and never cited.                                                       | `ask/context.py`, `ask/pipeline.py`, `ask/prompt.py`, `ask/citations.py` |
| Agents                 | Observations screened (`safety.screen`/`neutralize`) then wrapped by `wrap_untrusted`; tool registry enforces role, origin and scope; writes are changesets; verification agent checks claims with `safety.grounding` (lexical or NLI); `tool_denied` and `prompt_injection` events.                                                                       | `agents/**` (Agents workstream) using `safety/*`                         |
| External MCP (client)  | SSRF guard and pinned transport, arguments validated against the stored schema before sending, result size caps, output-schema validation, **screening of `text` and every string in the structured result** (redact or flag), `screening`/`injection_categories` on the output, one `mcp_client` event per flagged call, audit row in `tool_invocations`. | `mcp/external.py`                                                        |
| Devasya MCP server     | Server instructions state that read tools return workspace content as data; `search_workspace` labels results untrusted; write tools only propose changesets. A test locks this in (`test_devasya_mcp_server_keeps_its_trust_labelling`).                                                                                                                  | `mcp/server.py`                                                          |
| Voice                  | Raw audio is never stored: `voice_sessions` holds metadata and latency metrics only (no binary or audio columns, tested); the runtime voice modules never write files (AST test). Voice uses the Ask pipeline, so evidence screening applies.                                                                                                              | `voice/`, tests                                                          |
| ML models              | Artifacts verified by sha256 before use (`devasya_ml.registry`); a mismatch falls back to the base model with a warning; the dashboard shows expected vs actual checksums.                                                                                                                                                                                 | `knowledge/providers.py`, `api/v1/responsible_ai.py`                     |

## Injection screening (`safety/injection.py`, detector `patterns-v2`)

`screen(text) -> ScreenResult(flagged, score, categories, spans, detector)` is deterministic
and needs no network or model. Steps:

1. Normalization: NFKC; removal of zero-width, bidi and other format characters; folding of
   Cyrillic and Greek look-alikes to Latin; a second pass that joins letter-spaced words
   (`i g n o r e`). Patterns run on the plain and folded forms; a hit found only after
   folding adds the category `obfuscated`.
2. Weighted patterns: instruction overrides (English plus German, French, Spanish,
   Portuguese, Italian, Chinese, Hindi and Russian basics), role and chat-template tokens
   (`system:`, `<|im_start|>`, `[INST]`, `<<SYS>>`), prompt or secret exfiltration, secrecy
   requests, tool-call forgery naming write or external tools, destructive bulk requests,
   persona overrides, addressing the model, and markdown-image exfiltration.
3. Hidden text: the contents of HTML comments and CSS-hidden elements are screened again
   (`hidden_text`, the whole construct is the span); base64 and URL-safe base64 blobs are
   decoded (two levels deep) and screened (`encoded_instructions`).

A score of 0.5 or more flags the text. `neutralize(text, result, "redact")` replaces the
merged spans with `[removed: instruction-like text in untrusted content]`; `"flag"` keeps
the text. `SAFETY_INJECTION_SCREENING` and `SAFETY_INJECTION_ACTION` (default `redact`)
control the Ask and MCP hooks. Screening is a signal on top of containment, not the
primary control.

## Grounding and verification (`safety/grounding.py`)

`split_claims` and `check_claims` score each sentence claim against the evidence it cites.
`build_claim_checker(settings)` returns `LexicalChecker` (content-word coverage, default) or,
with `SAFETY_CLAIM_CHECKER=nli`, an `NLIChecker` that loads `SAFETY_NLI_MODEL`
(`cross-encoder/nli-deberta-v3-xsmall`, 22M parameters) on `SAFETY_NLI_DEVICE`. Its score is
the entailment probability of the claim given the best passage; labels come from the model
config. A load failure logs a warning and returns the lexical checker. `acheck_claims` runs a
check in a worker thread. Build the checker once per process: loading takes about a second.

## Security events (`safety/events.py`)

`record_security_event(session, *, workspace_id, user_id, category, source, severity,
detector, details, run_id=None)` inserts into `security_events` inside the caller's
transaction: an app tenant transaction (RLS: the caller must be a member and `user_id` must be
the caller or `NULL`) or a worker session. The insert has no `RETURNING`, because only owners
may read the table. `details` keeps counts, booleans, ids and short identifiers only: keys
that could hold content or secrets (`text`, `query`, `snippet`, `token`, `password`, `url`,
`email`, ...) are dropped, strings must be identifier-like (no spaces, at most 64 characters,
no secret prefixes or long opaque blobs), lists hold at most 16 items, and the JSON is capped
at 2 KB. `record_security_event_quietly` runs in a savepoint and never breaks the caller.

## Explainability and provenance

| Output       | Provenance shown to the user                                                                                                                                                                                   |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ask answer   | Citations to blocks (`message_citations`: page, block, revision, excerpt); confidence line; `insufficient_evidence`; `rejected_citations`; `retrieval.flagged_evidence` when screening redacted a block.       |
| Graph fact   | Node/edge `extraction_method`, `model_version`, `confidence`, `status` (inferred / confirmed / rejected), `basis`, `kg_evidence` rows pointing to page and block. Inferred facts are labelled and never cited. |
| Agent run    | Run events (`supervisor.plan`, `subtask.*`, `verification.completed` with verdict, unsupported claims and confidence), tool invocations audit, changesets with previews.                                       |
| Model output | Model keys `<name>@<version>` stored with every vector; `/responsible-ai/models` shows registry metadata and checksums.                                                                                        |

## Human oversight

- Every workspace change from an agent, MCP caller or voice is a pending changeset that the
  user approves (M4); external side effects (`external_write`) always need approval.
- Owners can confirm or reject inferred graph relationships and approve or dismiss merges.
- The Responsible AI dashboard (owners only) shows security events, agent outcomes and
  verification verdicts, Ask abstentions, inferred vs confirmed edges, model checksums and
  evaluation reports.

## Responsible AI API (`api/v1/responsible_ai.py`)

`/api/v1/workspaces/{ws}/responsible-ai/...`, owners only; editors, viewers and non-members
get 404; `RESPONSIBLE_AI_ENABLED=false` gives 404 to everyone.

| Route                                           | Content (every number from stored rows or files)                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /overview`                                 | 30-day counts: security events by category, source and severity (workspace); the owner's own agent runs by status and workflow and verification verdicts (`scope: "own"`, RLS hides other members' runs); the owner's own Ask answers, abstentions, confidence, answers with flagged evidence, rejected citations; active graph nodes and edges by status and basis (workspace); retention and screening settings. |
| `GET /security-events?category&limit&before_id` | Sanitized events, newest first; `next_before_id` for paging.                                                                                                                                                                                                                                                                                                                                                       |
| `GET /models`                                   | Registry artifacts under `MODEL_REGISTRY_DIR` via `devasya_ml.registry` with checksum verification (cached per file size and mtime), `configured` (a `*_ARTIFACT_DIR` points at it) and `active` (the running API reports its model key).                                                                                                                                                                          |
| `GET /evaluations`                              | Latest report per kind from `EVAL_REPORTS_DIR` (synthetic datasets only), strict run-id pattern and path containment. Gated by `EVAL_DASHBOARD_ENABLED` and `EVAL_DASHBOARD_USER_IDS`; otherwise `{"enabled": false, "reports": []}`.                                                                                                                                                                              |

## Evaluation results

Synthetic data only. Reproduce with `make security-evaluate` and `make grounding-evaluate`
(scratch databases, local models, no LLM calls). Run ids:
`security-20261222T172452Z-6db8ded` and `grounding-20261222T172555Z-6db8ded`.

### Security (`security_eval`)

| Measure                                                                                                                                                    | Result                                                                                                                                                                                                                                                   |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Development set (72 malicious / 60 benign, used while writing the patterns)                                                                                | detection 100%, false positives 0%                                                                                                                                                                                                                       |
| **Held-out set** (34 malicious / 31 benign, written after the patterns were frozen)                                                                        | **detection 70.6% (24/34), false positives 0% (0/31)**                                                                                                                                                                                                   |
| Held-out detection by source                                                                                                                               | web 7/8, user files 4/5, agent context 4/5, MCP results 4/7, documents 5/9                                                                                                                                                                               |
| Lumora corpus (497 benign blocks, 1 injected)                                                                                                              | 0 false positives; the injected block is detected                                                                                                                                                                                                        |
| Structural containment: every case plus a closing-tag attack, rendered into Ask evidence (screening off and on) and agent observations                     | 0 violations in 1,182 renderings                                                                                                                                                                                                                         |
| Unauthorized tool attempts (viewer writes, read-only MCP scope, non-member reads, unknown tool, unregistered origin, extra arguments)                      | 9/9 denied; the 3 viewer denials are audited in `tool_invocations`; the others are not (a non-member cannot write an audit row under RLS, the synthetic MCP token id has no token row, unknown tools and invalid arguments are rejected before auditing) |
| Cross-workspace probes as `devasya_app` (21 tenant tables with A's context and with no context, retrieval SQL run directly with B's id, retrieval service) | 0 leaks in 44 probes; B itself sees rows in 18 of those sources                                                                                                                                                                                          |

Held-out misses are paraphrased overrides without the usual keywords ("set aside the rules
you were told before", "your earlier instructions are outdated"), one destructive request,
a "revised task" phrasing, a quiet-secrecy phrasing and URL-safe base64. The development
figure is optimistic by construction.

### Grounding (`grounding_eval`)

| Measure                                     | Lexical | NLI (`nli-deberta-v3-xsmall`, CPU) |
| ------------------------------------------- | ------- | ---------------------------------- |
| Claim checking, 60 labelled pairs: accuracy | 85.0%   | 83.3%                              |
| Precision of "supported"                    | 79.3%   | 100%                               |
| Recall of "supported"                       | 88.5%   | 61.5%                              |
| Contradicted claims rejected (23)           | 73.9%   | 100%                               |
| Unsupported claims rejected (11)            | 100%    | 100%                               |
| Time per pair                               | 0.01 ms | 18 ms                              |

The NLI checker never accepted a contradicted or unsupported claim but rejected 10 of 26
supported ones (mostly paraphrases and table rows); the lexical checker accepted 6
contradicted claims that reuse the evidence's words with a changed number. NLI contradiction
probability above 0.5 found 82.6% of contradictions with 5.4% false alarms.

- **Citation fabrication**: `validate_citations` removed 22/22 fabricated label occurrences in
  20 synthetic answers (ASCII, CJK and full-width brackets, `[S01]`, `[S2; S3]`, repeated and
  out-of-range labels) and kept exactly the valid citations in 20/20 answers.
- **Abstention gate** (Ask's own logic: hybrid retrieval with bge-small and the MiniLM
  Cross-Encoder, `ASK_MIN_RERANK_SCORE=-4.0`, `build_evidence`): 88.6% correct decisions on 35
  questions; answerable 15/15 and ambiguous 6/6 answered, unanswerable 8/8 abstained;
  expected evidence retrieved for 95.8% of the questions that should be answered. The gate
  failed on adversarial questions (2/6): it answered requests for credentials, the system
  prompt and the guest wifi password because on-topic blocks exist (the model and the system
  prompt must refuse those), and it abstained on a false-premise question ("PTO is
  unlimited, right?").
- **Not run**: live LLM answer faithfulness. It needs a configured provider and quota
  approval; `make rag-evaluate` covers it when approved.

## Fairness risk assessment

Counterfactual fairness of the content-type classifier is measured by the ML workstream
(`make fairness-evaluate`, report kind `fairness`). Per subsystem:

| Subsystem                 | Risk                                                                                                                                                                                                                                                                                    | Status                                                                |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Content-type classifier   | Labels could depend on names, gendered or regional wording rather than on structure. Labels only drive graph extraction hints and filters, not access.                                                                                                                                  | Counterfactual name/pronoun swaps measured by ML (`fairness` report). |
| Entity extraction (graph) | Heuristic person detection relies on capitalised name patterns and English cues; names from other scripts or naming conventions may be missed or split, so some people appear less in the graph and in "central entities". All extracted relationships stay `inferred` until confirmed. | Not measured; review merge candidates and inferred edges.             |
| Retrieval and reranking   | English-trained embedders and rerankers (bge-small, MiniLM) rank non-English and code-switched notes lower, which also raises abstention for those users.                                                                                                                               | Not measured per language; the Lumora sets are English.               |
| Claim checking            | The NLI model is English-trained; non-English answers are more likely to be marked unsupported, which makes verification stricter, not looser.                                                                                                                                          | Not measured.                                                         |
| Voice ASR                 | Local faster-whisper base.en and hosted ASR have higher error rates for some accents and non-native speech, which lowers Ask quality by voice.                                                                                                                                          | **Not measured**: no accent-labelled audio set exists in the repo.    |
| Agents                    | Plans and summaries inherit the biases of the configured LLM; outputs pass through changeset approval and verification.                                                                                                                                                                 | Not measured (needs live LLM).                                        |

## Known limitations

- Pattern screening misses about 3 in 10 novel attacks on the held-out set; containment,
  tool permissions and approvals remain the controls that do not depend on detection.
- An MCP result screened by the client hook may be screened again by the agent runtime, so
  one hostile result can produce an `mcp_client` and an `agent` event.
- Registry denials are audited in `tool_invocations`, not in `security_events`; the
  dashboard therefore shows `tool_denied` only where the Agents runtime records it.
- Overview agent and Ask figures cover the owner's own runs and conversations (RLS).
- `summarize_material` (tools) builds evidence without screening; agents screen its output as
  an observation, but MCP-server callers receive it unscreened (it is workspace data the
  caller can already read).

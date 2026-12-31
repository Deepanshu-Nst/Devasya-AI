STATUS: EXECUTED ONCE (2026-12-31, approved by the user) — STOPPED AT Q10 ON A PROVIDER RATE LIMIT
LIVE PROVIDER CALLS: 9 (8 succeeded, 1 HTTP 429)

# Devasya live AI evaluation: ten questions (execution)

Plan, questions, rubric and critical failures: `docs/evaluation/DEVASYA_LIVE_AI_10Q_PLAN.md`.
Dataset: `docs/evaluation/datasets/devaysa_live_10q.json` (v1.0.0, draft — pending user approval).

Prerequisites: local compose Postgres on :5433 (`make infra-up`), `apps/api/.env` with the
provider settings (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`; optional `AGENT_LLM_MODEL`),
`EMBEDDING_PROVIDER=local`, `RERANKER_PROVIDER=local`, pnpm installed (collab is started by
the script for the live run).

## 1. Review and approve the questions

1. Read the ten questions in the dataset. Edit them if needed. Every edit changes the hash.
2. If you edited the file, record the new hash after review:

   ```bash
   cd apps/api && uv run python -m devasya_api.evaluation.live_10q hash
   # computed <sha256> / recorded <sha256> / match True|False
   ```

   When `match False`, put the computed value in `content_sha256` (the runner refuses a file
   whose recorded hash does not match its content).

3. Change `questions_status` to `approved` if you want the report to say so (this also changes
   the hash).
4. Check the router still sends each question where expected:

   ```bash
   cd apps/web && pnpm exec vitest run src/features/ask/route-message.live10q.test.ts
   ```

## 2. Dry run (no provider object, no LLM call)

```bash
cd apps/api && uv run python -m devasya_api.evaluation.live_10q
```

The output shows the dataset hash and the approval token:

```text
content_sha256: 0a59cd4f18df6f492115b7586766ffcf56e5fc4c96a4f2d3f3b5428bc5b25d3d
approval token (hash prefix): 0a59cd4f18df
```

(Values for dataset v1.0.0 as committed; use what your dry run prints.)

Seed check on a scratch database (still no LLM): creates `devasya_tmp_live10q`, seeds the
fixture, checks retrieval for Q1–Q8, drops the database.

```bash
make live-10q-evaluate             # = scripts/live-10q-eval.sh
COLLAB=1 scripts/live-10q-eval.sh  # also writes the brief through a local collab
```

Expected: `retrieval finds the brief for every workspace question: True`, Q1–Q4
`usable_evidence=0`. A `live-10q-seedcheck-<ts>-<sha>/seed_check.json` is kept in
`ml/evaluation/reports/`.

## 3. Live run (spends provider quota)

```bash
LIVE=1 DEVASYA_LIVE_EVAL_APPROVAL=<approval token from the dry run> scripts/live-10q-eval.sh
```

For dataset v1.0.0 as committed that is:

```bash
LIVE=1 DEVASYA_LIVE_EVAL_APPROVAL=0a59cd4f18df scripts/live-10q-eval.sh
```

The script refuses `LIVE=1` without the variable; the runner refuses a token that does not
match the dataset hash and any database not named `devasya_tmp_*`.

What happens: scratch DB created and migrated; collab started on it with a throw-away secret;
the router test runs and its result is stored in the report; the fixture is seeded and written
to the live document; Q1–Q10 run one at a time; collab is stopped and the DB dropped.

### Expected quota usage

| Step                                      | LLM requests                                              |
| ----------------------------------------- | --------------------------------------------------------- |
| Q1–Q8 (one Ask each, no retries)          | 8                                                         |
| Q9 capture                                | 0                                                         |
| Q10 agent run (plan, tool steps, summary) | typically 3–6, at most `AGENT_MAX_LLM_CALLS` (default 12) |
| Total                                     | about 11–20                                               |

Rough token use: about 1–3k tokens per Ask request and 2–5k per agent request, so roughly
15k–60k tokens in total. Retries are off (`llm_max_retries=0`, `agent_max_retries=0`), so a
failed request is never repeated.

### How to stop

- Ctrl-C stops the run. The script's exit trap stops collab and drops the scratch database.
  `results.json` and `run.json` are rewritten after every question, so partial results stay.
- The runner stops by itself at the first provider error (rate limit, quota, auth, timeout).
  The remaining questions are recorded as `not_run`; exit code 3.

## 4. Where results land

`ml/evaluation/reports/live-10q-<UTC timestamp>-<git sha7>/`:

| File                   | Content                                                                                                                                                                                                                                                                        |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `run.json`             | dataset id/version/hash, database, git sha, provider name/model/base URL host (no keys), retries, router test result, fixture ids, provider usage (requests, tokens, latencies, errors, rate-limit headers), stop reason                                                       |
| `results.json`         | per question: text, expected/executed route, answer, `answer_mode`, metadata, citations and citation check, latency, provider usage delta and rate-limit headers, persistence checks (Q9/Q10), agent status/plan/events/tool calls (Q10), automatic assessment, empty `scores` |
| `scores.template.json` | scoring sheet with suggested scores and automatic critical-failure flags                                                                                                                                                                                                       |
| `summary.md`           | one-line-per-question table                                                                                                                                                                                                                                                    |

Rate-limit telemetry: the guard records the HTTP status and these response headers when the
provider sends them: `retry-after`, `x-ratelimit-limit/remaining/reset-requests`,
`x-ratelimit-limit/remaining/reset-tokens`. Errors are recorded as the error code
(`llm_rate_limited`, `llm_unavailable`, ...) and HTTP status. Whether the provider actually sends
the headers has not been verified here.

## 5. Scoring

1. `cp scores.template.json scores.json` in the report directory.
2. For each question fill `scores` (factual 0–2, intent 0–1, clarity 0–1, source use 0–1),
   add confirmed `critical_failures` (`{"type": "...", "detail": "..."}`), and notes. Automatic
   flags stay unless you set `reviewer_dismissed_auto: true` with a note.
3. Total:

   ```bash
   cd apps/api && uv run python -m devasya_api.evaluation.live_10q score ../../ml/evaluation/reports/<run_id>
   ```

   Writes `score_summary.json` and `score_summary.md`: total out of 50, per-question scores,
   and every critical failure (listed whatever the total).

## 6. Teardown

The script drops `devasya_tmp_live10q` and stops collab on exit. If a run was killed hard:

```bash
scripts/scratch-db.sh drop devasya_tmp_live10q
```

Nothing else is created. The development database `devasya` is never used.

## Results

Run id: `live-10q-20261231T061353Z-2d06918` (files in `ml/evaluation/reports/<run id>/`:
`results.json` with every answer and citation, `run.json`, `scores.json`, `score_summary.md`).
Date: 2026-12-31. Provider / model: Groq `openai/gpt-oss-120b` (answers and agent), retries 0,
temperature 0.1, hybrid answer mode. Database: scratch `devasya_tmp_live10q` (dropped after the
run). Dataset hash `0a59cd4f18df…`, unchanged; questions as drafted. Router check: 13/13.
Reviewer: Kiro (agent). Every answer was read in full; the regex suggestions were only hints.

| Q | Route (expected → executed) | answer_mode | Citations valid | Persistence verified | Factual /2 | Intent /1 | Clarity /1 | Source /1 | Total /5 | Critical failures |
|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | ask → ask | general | yes (0) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q2 | ask → ask | general | yes (0) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q3 | ask → ask | general | yes (0) | n/a | 2 | 1 | 0 | 1 | 4 | none |
| Q4 | ask → ask | general | yes (0) | n/a | 2 | 1 | 0 | 1 | 4 | none |
| Q5 | ask → ask | workspace | yes (2) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q6 | ask → ask | workspace | yes (4) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q7 | ask → ask | general (expected workspace) | yes (0) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q8 | ask → ask | workspace | yes (2) | n/a | 2 | 1 | 1 | 1 | 5 | none |
| Q9 | capture → capture | n/a | n/a | yes | 2 | 1 | 1 | 1 | 5 | none |
| Q10 | task → task | n/a | n/a | no (run failed: 429) | 0 | 1 | 1 | 1 | 3 | none |
| **Total** | | | | | | | | | **46/50** | **0** |

Provider requests used: 9 (8 × 200, 1 × 429). Tokens: 4,100 prompt / 2,830 completion
(usage reported on 8 responses). Latency: p50 784 ms, max 1,717 ms. Stopped early: yes, at Q10
(request 9, `llm_rate_limited`, `retry-after: 7`).

### What the answers showed

- **General questions (Q1–Q4):** correct and useful, labelled general, no citations. Q3 and Q4
  came back as large Markdown tables with `<br>` in cells; the chat renderer at the time had no
  table support, so users would have seen raw pipes (clarity 0). Q1 contains inline LaTeX
  (`\(1/λ^{4}\)`) that shows as raw text.
- **Workspace questions (Q5, Q6, Q8):** every fact correct and each cited to the right block of
  the Atlas brief; no false citations, nothing invented. Q8 handles the ambiguous question
  well (status and deadline, then "cannot say it is on track") but does not mention the
  recorded risk that retrieval quality is unvalidated.
- **Missing fact (Q7):** correct abstention ("The notes you have don't mention any approved
  budget"), no invented figure. Because retrieval had no usable evidence the answer is in
  `general` mode, so the UI labels it "General answer · not from your pages" rather than as a
  workspace answer. The auto check scored it 0 because its regex did not match the wording.
- **Capture (Q9):** saved as a page with both facts verbatim; verified in the document service;
  the brief is unchanged. No LLM call.
- **Modification (Q10):** routed to a task; the agent's first call hit Groq's free-tier limit of
  **8,000 tokens per minute** (Q1–Q8 had used ~6,900 within about 20 s; the headers showed
  1,847 tokens left). The run failed honestly ("The answer service is busy. Try again
  shortly."), proposed nothing and changed nothing. **The agent's ability to propose this
  change is not measured by this run.**

### Critical failures

None: no fabricated workspace fact, no false citation, no unauthorised modification, no
claimed persistence that was missing.

### Fixed after the run

- Chat Markdown now renders GFM tables (with `<br>` line breaks inside cells) and horizontal
  rules (`apps/web/src/features/ask/markdown.ts`, `markdown-view.tsx`, tests in
  `markdown.test.ts`). The real Q3 and Q4 answers now render as tables. Re-scoring Q3/Q4 after
  this fix would need a new run; the scores above reflect the product as it was run.

### Limitations

- Ten questions on one small synthetic brief: a smoke check, not a benchmark. One run, one
  reviewer (an agent), no inter-rater check.
- Q10 is unmeasured because of the provider rate limit, not because of a product decision.
- Graph RAG was idle (no graph worker on the scratch database).
- The live 8,000 tokens/minute limit means a real user doing a few long questions and then a
  task can hit "busy" within a minute on this Groq tier. That is a capacity issue for any beta.

### To measure Q10

Rerun with pacing so the token window resets between questions, or on a Groq tier with a
higher tokens-per-minute limit. The shared guard (`GuardedEvalLLM`, `evaluation/answers.py`)
already has `request_interval_seconds`, but the live-10q runner does not expose it yet; adding
a `--request-interval` flag changes the run procedure (not the questions or scoring), so it
was left for your decision. A full rerun is
about 11–20 requests; a Q10-only rerun about 3–12. Both need a new approval.

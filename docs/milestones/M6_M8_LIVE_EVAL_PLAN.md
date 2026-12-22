# M6–M8 bounded live evaluation plan (not executed)

Status: **plan only. No live provider call has been made for M6–M8.** Running any step below
spends provider quota and needs explicit approval.

Provider configured in `apps/api/.env`: `LLM_PROVIDER=groq`, `LLM_MODEL=openai/gpt-oss-120b`
(the key is set; its value is never printed). The M3 run on 2026-12-18 hit the key's limit
after 86 of 173 questions (about 100 requests/day on that key), and the remaining 87 questions
kept issuing requests that failed, with retries. Treat ~100 requests/day as the hard budget
unless your plan says otherwise. Check per-token pricing on your provider account; this plan
bounds requests and tokens, not money.

## What can run live today

| Step                                                                         | Command                                                                                    | Data                                                                                         | Live-capable                                             | Notes                                                                                                            |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- | -------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| A. Ask answers (citations, abstention, unsupported claims, injection probes) | `scripts/rag-eval.sh --limit N --offset K` (`make rag-evaluate` without args runs all 173) | **Lumora** `workspace-eval` v1.0.0 eval split, seeded into scratch DB `devasya_tmp_rag`      | yes (`--llm configured`)                                 | sequential, 1 request per non-abstained question (+ retries)                                                     |
| B. Multi-agent workflows vs delegate                                         | `LIVE=1 scripts/agent-workflows-eval.sh --limit N`                                         | **not Lumora**: a two-page synthetic world (`Roadmap`, `Ranking notes`) seeded by the script | yes                                                      | scripted faults and seeded unsupported claims are not reproduced live, so several checks are not meaningful live |
| C. M4 agent tasks                                                            | `LIVE=1 scripts/agent-eval.sh --limit N`                                                   | not Lumora (synthetic seeded pages)                                                          | yes                                                      | —                                                                                                                |
| D. Graph LLM extraction                                                      | `GRAPH_EXTRACTOR=llm` + `make graph-evaluate`                                              | Lumora                                                                                       | **no**: `graph_eval` always uses the heuristic extractor | needs code to evaluate live                                                                                      |
| E. Grounding faithfulness with a live model                                  | `make grounding-evaluate`                                                                  | Lumora                                                                                       | **no**: reports `live_llm_faithfulness: not_run`         | the claim checker can be applied to step A answers later                                                         |

Because only Lumora data may be used, **step A is the only compliant live step**. Steps B and
C use other synthetic pages; they need either your explicit exception or a change that seeds
the Lumora corpus into their scratch database. Steps D and E need new code.

The answer evaluation does not build the knowledge graph in its scratch database, so step A
measures Ask without graph facts (GraphRAG answer quality stays unmeasured).

## Controls (all existing settings or flags; nothing changes defaults)

| Control                   | How                                                                                                                                                                                                    | Effect                                                                             |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| Question count            | `--limit N --offset K` (answers.py slices `dataset.queries[offset:][:limit]`)                                                                                                                          | at most N questions                                                                |
| Task count                | `--limit N` (agent evaluations take the first N tasks)                                                                                                                                                 | at most N tasks (each workflow task also runs a delegate baseline when it has one) |
| Provider retries (Ask)    | `LLM_MAX_RETRIES=0` (default 2)                                                                                                                                                                        | 1 request per question instead of up to 3                                          |
| Agent retries             | `AGENT_MAX_RETRIES=0` (default 2; every attempt is metered) **and** `LLM_MAX_RETRIES=0`: the agent's provider object also retries internally, and those inner retries are not counted by the run meter | no repeat calls                                                                    |
| Agent model calls per run | `AGENT_MAX_LLM_CALLS=8` (default 12), checked before every request incl. retries                                                                                                                       | hard per-run cap                                                                   |
| Agent tokens per run      | `AGENT_TOKEN_BUDGET=20000` (default 60000), `AGENT_MAX_OUTPUT_TOKENS=800`                                                                                                                              | hard per-run cap                                                                   |
| Agent wall time           | `AGENT_TIMEOUT_SECONDS=180`                                                                                                                                                                            | run fails after the deadline                                                       |
| Parallelism               | `MULTI_AGENT_MAX_PARALLEL=1` (default 3); evaluations run tasks/questions sequentially                                                                                                                 | 1 in-flight request                                                                |
| Ask output                | `LLM_MAX_OUTPUT_TOKENS=800` (default), `ASK_CONTEXT_TOKEN_BUDGET=3000`                                                                                                                                 | bounded prompt/completion size                                                     |
| Model name                | the agent evaluations now keep the configured model in live mode (fixed: they used to send `scripted`); `AGENT_LLM_MODEL` may override                                                                 | —                                                                                  |

Set these as environment variables on the command line only; do not edit `.env`.

## Proposed bounded run (awaiting approval)

Phase 1, smoke (Lumora, 5 questions):

```bash
LLM_MAX_RETRIES=0 scripts/rag-eval.sh --limit 5 --offset 0
```

Expected usage: ≤ 5 requests (fewer if a question abstains at the retrieval gate), about
≤ 5 × (≈3,600 prompt + ≤800 completion) ≈ 22k tokens. Stop if any question fails with a
provider error.

Phase 2, finish the M3 live set in slices (Lumora, questions 87–173):

```bash
LLM_MAX_RETRIES=0 scripts/rag-eval.sh --limit 40 --offset 86   # day 1
LLM_MAX_RETRIES=0 scripts/rag-eval.sh --limit 47 --offset 126  # day 2
```

Expected usage: ≤ 40 and ≤ 47 requests, ≈ 180k and ≈ 210k tokens worst case. Each slice
writes its own report; slices must be combined by question id when reporting.

Phase 3, optional and only with an explicit exception for non-Lumora synthetic pages:

```bash
LIVE=1 LLM_MAX_RETRIES=0 AGENT_MAX_RETRIES=0 AGENT_MAX_LLM_CALLS=8 AGENT_TOKEN_BUDGET=20000 \
  AGENT_TIMEOUT_SECONDS=180 MULTI_AGENT_MAX_PARALLEL=1 \
  scripts/agent-workflows-eval.sh --limit 4
```

The first 4 tasks are research tasks, each with a delegate baseline, so this is 8 runs:
worst case 8 × 8 = 64 requests and ≤ 160k tokens; the scripted means (4.9 and 2.9 calls)
suggest about 32 requests. Live results for the seeded and fault tasks are not comparable to
the scripted report.

## Gaps to close before a larger live run (not done)

- The answer evaluation does not stop after the first provider failure; when the daily limit
  is reached it keeps sending failing requests. A `--max-failures` stop is recommended.
- The live agent evaluations do not use the Lumora corpus; graph LLM extraction and live
  grounding faithfulness have no live evaluation path.
- No token or request totals are written to the answers report; record provider usage from
  the provider dashboard before and after each phase.

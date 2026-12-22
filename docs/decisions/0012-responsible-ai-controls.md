# 0012 Responsible AI controls

Status: accepted (M8)

## Decision

Untrusted content is contained structurally (constant system prompts, escaped and delimited
sections, tool permissions enforced by the registry and RLS, approvals for every write) and,
on top of that, screened by a deterministic pattern screener (`safety.injection`,
`patterns-v2`) that redacts instruction-like spans by default. Detections and denials are
recorded as sanitized `security_events`. Claims are checked by a lexical checker by default
and by a local NLI Cross-Encoder when `SAFETY_CLAIM_CHECKER=nli`. Retention is a worker job
over ids and timestamps only. Owners see all of this on a dashboard whose numbers come only
from stored rows and report files.

## Why

- Containment does not depend on detection quality: a missed injection still cannot add a
  tool, raise a role, skip an approval or reach another workspace (security evaluation:
  0 containment violations in 1,182 renderings, 9/9 unauthorized tool attempts denied,
  0 leaks in 44 cross-workspace probes).
- A deterministic screener needs no network, no GPU and no quota, runs in microseconds, and
  its behaviour is reviewable and testable. Its measured cost is low (0 false positives on
  497 benign corpus blocks and 31 held-out benign cases).
- Redacting by default (instead of dropping the block) keeps the rest of a useful note
  available and tells the model, and the user through `flagged_evidence`, that something
  was removed.
- The lexical checker is fast and deterministic; the NLI checker is precise (no accepted
  contradiction on the grounding set) but slower and misses paraphrased support, so it is
  opt-in.

## Choices and trade-offs

- **Patterns over a classifier model for injection.** Held-out detection is 70.6% (24/34);
  paraphrased attacks without the usual keywords are missed. A fine-tuned classifier could
  generalise better but would need a labelled corpus we do not have and adds latency to
  every block. Revisit when a real labelled set exists.
- **Redact vs drop vs flag.** `SAFETY_INJECTION_ACTION=flag` keeps the text (marked) for
  workspaces where false positives would hurt more than injections.
- **Event volume.** One event per Ask request or MCP call (not per block) keeps the table
  small; details hold counts and categories only. The same hostile MCP result can still
  produce an `mcp_client` and an `agent` event.
- **Owner-only dashboard with `scope: own`.** RLS lets owners read all security events and
  graph rows but only their own runs and conversations; the API labels those figures instead
  of widening RLS.
- **Global evaluation reports stay behind `EVAL_DASHBOARD_*`.** They are repository-wide,
  not workspace data.
- **Retention through narrow grants.** The worker can delete and see ids and timestamps, not
  content, so a compromised retention job cannot read what it deletes.

## Consequences

- New untrusted inputs (connectors, file import, web fetch) must go through `safety.screen`
  and a delimited section, and record events through `safety.events`.
- Changing the screener changes behaviour for users: run `make security-evaluate` and
  compare the held-out and corpus numbers before merging.
- Live LLM faithfulness is not yet measured; it needs a provider and quota approval.

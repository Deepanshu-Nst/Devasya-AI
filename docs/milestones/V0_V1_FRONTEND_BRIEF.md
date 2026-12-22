# V0/V1 frontend brief (shared by both frontend work streams)

Read `docs/milestones/V0_V1_PRODUCT_SIMPLIFICATION_PLAN.md` first. This brief fixes the
contract and the split between the two streams so they can work in parallel without touching
the same files.

## Product in one line

Talk to Devasya. Give it context. Ask it to do things. Review what it changes.

## Design rules

- Calm and focused: generous whitespace, one clear primary action per screen, no marketing
  copy, no feature descriptions, no cards-for-cards, no dashboards.
- Reuse `@devasya/ui` components (`Button`, `Badge`, `Spinner`, `EmptyState`, `Tooltip`,
  `Dialog`, `Kbd`, `Separator`...) and the existing tokens (`bg-surface`, `bg-surface-muted`,
  `text-muted-foreground`, `text-accent`, `border`, `rounded-xl`, `shadow-xs`). Lucide icons.
- No user-visible jargon: never "agent", "MCP" (except once in Settings → Connected apps
  technical detail), "RAG", "retrieval", "embedding", "rerank", "workflow", "orchestration",
  "Responsible AI", "LLM", milestone names (M1–M9), "coming soon", "planned". Say "Devasya",
  "task", "changes", "your pages", "search".
- Every async state has a designed loading, empty and error state. Errors say what happened
  and what to do, never server detail.
- Accessible: labels, roles, focus rings, keyboard (Enter sends, Shift+Enter newline).
- Keep `data-testid`s that existing tests rely on where the element still exists.

## Contract already in place (do not change these files' exported shapes)

- `src/lib/api/ask-schemas.ts`: `Message.metadata.answer_mode?: "workspace" | "general"`,
  `metadata.kind?: "action"`, `metadata.action?: {type:"capture", page_id, title} |
  {type:"task", run_id, title}`, `conversationActionResultSchema`.
- `src/lib/api/ask.ts`: `recordConversationAction(workspaceId, input)` →
  `POST /workspaces/{id}/conversations/actions` (creates a user message and a server-written
  assistant line in a new or existing conversation; returns `{conversation_id, user_message,
  assistant_message}`).
- `src/lib/api/capabilities.ts`: each capability has `reason` (plain words for users) and
  `setup` (admin hint with setting names; show only in Settings → Advanced).
- Backend Ask now answers general questions when nothing relevant is in the workspace
  (`answer_mode: "general"`, no citations, `insufficient_evidence: true`), and blends cited
  workspace facts with general knowledge when it finds evidence (`answer_mode: "workspace"`).
  Answers without `answer_mode` are older grounded answers: keep the old display for them.
- Agent runs accept `conversation_id` (`POST /workspaces/{id}/agent/runs`), already supported
  server-side; `createAgentRun` in `src/lib/api/agents.ts` may need a `conversationId` field
  (stream A may add it, additive only).

## Ownership (edit only your own files; read anything)

Stream A — **Chat** (`features/ask`, `features/home`, `features/talk`, `features/inbox/capture-form.tsx`,
`features/inbox/inbox-view*`, `features/workflows/route-task*`, `src/lib/api/agents.ts` (additive),
`src/lib/api/voice*.ts` (additive), `app/page.tsx`, `app/(app)/ask/**`, `app/(app)/home/**`,
`app/(app)/talk/**`, `app/(app)/inbox/**`, `app/(app)/delegate/page.tsx`).

Stream B — **Shell, surfaces and sync** (`features/shell`, `features/settings`, `features/command-palette`,
`features/pages`, `features/search`, `features/review`, `features/changesets`, `features/delegate`
(except nothing in it is deleted that stream A imports), `features/integrations`, `features/members`,
`features/workspace/sample-workspace.tsx`, `features/inbox/use-capture.ts`, `features/inbox/capture.ts`,
`src/lib/query-keys.ts`, `app/(app)/brief`, `app/(app)/databases`, `app/(app)/conversations/**` (new),
`app/(app)/settings/**`, `app/(app)/graph|responsible-ai|evaluation|review|search|pages/**`,
`app/manifest.ts`).

If you need a change in the other stream's file, do not make it: write it under "Requests for the
other stream" in your final report.

## Constraints

- Do not commit, push, deploy, or touch `docs/PRODUCT_SPEC.md`.
- Do not edit backend code (`apps/api`), e2e specs (`apps/web/e2e`), or Playwright config.
- Do not start servers or run Playwright (the sandbox blocks localhost). Run
  `pnpm --filter web exec vitest run <your dirs>`, `pnpm --filter web exec eslint <your files>`
  and `pnpm --filter web exec tsc --noEmit -p .` (from the repo root). A type error in the other
  stream's files is theirs; report it, don't fix it.
- Update or delete the vitest tests of what you change; add focused tests for new logic.

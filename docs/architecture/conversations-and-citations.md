# Conversations and citations

Persistence and API for Ask. Contract: [m3-integration-contract.md](m3-integration-contract.md)
section 7. Code: `services/conversations.py`, `api/v1/conversations.py`, `api/v1/ask.py`,
`domain/ask.py`. Pipeline: [grounded-answer-generation.md](grounded-answer-generation.md).

## Data model (migration 0004)

- `conversations (id, workspace_id, user_id, title <= 200, created_at, updated_at)`
- `messages (id, conversation_id, workspace_id, user_id, role, content <= 40000, status,
error_code, metadata jsonb <= 16 KB, created_at, updated_at, completed_at)`
- `message_citations (id, message_id, conversation_id, workspace_id, user_id, ref_label S1..,
ordinal, page_id, block_id?, source_block_id?, source_revision, page_title, heading_path,
excerpt <= 1200, metadata)`

A citation stores a **snapshot** (title, heading path, excerpt, revision) so it stays readable
after the page changes. `page_id` cascades on page deletion; `block_id` becomes `NULL` when a
re-projection deletes the block, and the citation still routes to the page.

Message `metadata`: `confidence` (`high|medium|low|none`), `insufficient_evidence`,
`rejected_citations`, `retrieval {candidates, evidence}`.

## Privacy

Conversations, messages and citations are readable and writable only by their creator and only
while that user is a member of the workspace. Row level security enforces this
(`user_id = app_security.current_user_id() AND member_role(workspace_id) IS NOT NULL`); the
service layer repeats the owner filter. Consequences:

- Another member of the same workspace, including the owner, gets 404 for a conversation id.
- A removed member gets 404 for the workspace and all of its conversations at once.
- Ask refuses (404) a `conversation_id` that is not the caller's, before any row is written.
- The model only ever receives blocks that the caller's own retrieval returned from the path
  workspace; retrieval filters by workspace and runs under RLS.
- `devasya_app` has column-level grants: it can update only `content`, `status`, `error_code`,
  `metadata`, `completed_at` of a message and the title of a conversation. `updated_at` moves
  through the trigger (the service issues a no-op `title` update).

Deleting a conversation is a hard delete; messages and citations cascade.

## API

| Method and path                                         | Result                                                                                  |
| ------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `GET /workspaces/{w}/conversations?limit&cursor`        | `{items: ConversationSummary[], next_cursor}`, newest `updated_at` first, keyset cursor |
| `POST /workspaces/{w}/conversations {title?}`           | 201 `ConversationSummary`                                                               |
| `GET /workspaces/{w}/conversations/{c}`                 | `{conversation, messages}` oldest first, at most 200                                    |
| `DELETE /workspaces/{w}/conversations/{c}`              | 204                                                                                     |
| `POST /workspaces/{w}/ask {question, conversation_id?}` | SSE or `{conversation_id, user_message, assistant_message}`                             |

Messages of one turn share a transaction timestamp, so reads order by `created_at`, then the
user message first, then id.

## Citations on read

Each `Citation` has `ref` ("S1"), `ordinal`, `page_id`, `block_id`, `source_block_id`,
`source_revision`, `page_title`, `heading_path`, `excerpt`, `route` and `available`.

`available` is computed at read time: the page still exists, is not archived, and (through RLS)
the reader is still a member. When it is `false` the UI should show the snapshot and not link.

### Navigation route

```
/pages/{page_id}?workspace={workspace_id}&block={source_block_id}
```

`block` is omitted when the citation has no source block id. The page view switches to
`workspace` when the user is a member, waits for the document to sync, then scrolls to and
highlights the BlockNote block whose `data-id` equals `block`. The same format is used by
search results.

## Persistence states

1. tx1: user message `completed`, assistant message `streaming`, conversation created or touched.
2. Generation runs without a database transaction.
3. tx3 sets the assistant message to one of `completed`, `failed` (with `error_code`) or
   `cancelled`, writes citations (completed only) and bumps `updated_at`. The update only applies
   while the row is still `streaming`, so a late cancellation cannot overwrite a finished answer.

Citations whose page was deleted between retrieval and tx3 are skipped, and a block that
disappeared is stored with `block_id = NULL`.

## Interrupted generations

An assistant message left `streaming` or `pending` for more than `2 x LLM_TIMEOUT_SECONDS` was
interrupted (process crash or restart). It is marked `failed` with `error_code = interrupted`
lazily, when its owner reads the conversation (`GET .../conversations/{id}`) or starts an Ask.
The update runs under RLS and filters on the caller's own `user_id`.

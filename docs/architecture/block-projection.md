# Block projection

The `blocks` table is a derived, rebuildable view of the canonical BlockNote document. The
Yjs state in `page_documents.yjs_state` is the only source of truth. The collab service writes
the projection in the same PostgreSQL transaction that stores the Yjs state (contract:
[m3-integration-contract.md](m3-integration-contract.md) section 4).

Code: `apps/collab/src/projection/` (pure projection, SQL writer, failure handling, rebuild),
`apps/collab/src/persistence.ts` (store), `apps/collab/scripts/rebuild-projection.ts` (CLI).

## Real document structure

Inspected with the installed BlockNote 0.58.0 (default schema, no custom blocks in
`apps/web`). The editor binds to the Yjs fragment `document-store` through `withCollaboration`.
Node names are case-sensitive (`Y.XmlElement.nodeName`); `toString()` lowercases them.

```
XmlFragment "document-store"
  blockGroup
    blockContainer {id: "h"}
      heading {level: 2, textColor: "default", backgroundColor: "default", ...}   <- props are attributes
        XmlText  [{insert: "Plan"}]
    blockContainer {id: "a"}
      bulletListItem {...}
        XmlText  [{insert: "Level 0"}]
      blockGroup                                                              <- nested children
        blockContainer {id: "a1"}
          bulletListItem {...}
            XmlText [{insert: "Level 1 first"}]
```

(from `apps/collab/tests/fixtures/blocknote/nested.ydoc.bin`)

- Every block is a `blockContainer` with the block id in attribute `id`. Its first child is the
  content node, named after the block type (`paragraph`, `heading`, `bulletListItem`,
  `numberedListItem`, `checkListItem`, `toggleListItem`, `codeBlock`, `quote`, `table`,
  `image`, `video`, `audio`, `file`, `divider`). An optional second child `blockGroup` holds
  the nested blocks.
- Block props (`level`, `checked`, `language`, `url`, colours, alignment, ...) are attributes of
  the content node.
- Inline content is `XmlText`. Marks are delta attributes (`{bold: {}}`, `{textColor:
{stringValue: "red"}}`), a link is the attribute `link: {href}`. A hard break is an
  `XmlElement` `hardBreak` between two `XmlText` nodes.
- Tables: `table > tableRow > tableCell {colspan, rowspan, ...} > tableParagraph > XmlText`.
- An editor nobody typed into leaves the fragment empty. `editor.document` then shows a
  virtual empty paragraph (id `initialBlockId`) that is not stored; the projection has zero
  rows for it.

Fixtures are real output of this editor version, see
`apps/collab/tests/fixtures/blocknote/README.md` for the generator command.

## Mapping

Implemented as in the contract table. Details the contract leaves open:

| Topic              | Behaviour                                                                                                                                                                                                                                                                                                                                |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`               | UUIDv5 (SHA-1, RFC 4122, `node:crypto`) of `"{page_id}:{source_block_id}"` in the contract namespace. Verified against the RFC reference vector.                                                                                                                                                                                         |
| `source_block_id`  | `blockContainer.id`. Duplicates: first keeps it, later ones `"{id}~n"` (n = 2, 3, ... in pre-order; skips names that exist as real ids). Missing id: `missing-{n}`. Ids over 120 characters: `h-{sha256 hex}` (the column allows 128).                                                                                                   |
| `block_type`       | Content node name. Names the column rejects become `unknown`.                                                                                                                                                                                                                                                                            |
| `text`             | All descendant `XmlText` plus `hardBreak` as a newline, NFKC, whitespace and control characters collapsed, trimmed, cut at 20000 code points. NUL and lone surrogates are removed first. Tables: each cell normalised, cells joined with `\|`, rows with `\n`, empty rows skipped. Blocks without text (image, divider) have empty text. |
| `heading_path`     | Section headings containing the block, outermost first, each cut at 200 characters, last 16 kept. A heading closes headings of the same or lower rank first and does not include itself. Children of a heading are in its section. A nested heading only scopes its own sibling list and descendants. Empty headings are ignored.        |
| `depth`            | Nesting depth, clamped to 64 (the column limit).                                                                                                                                                                                                                                                                                         |
| `properties.props` | Content-node attributes without schema-default noise (`backgroundColor/textColor: "default"`, `textAlignment: "left"`, `isToggleable: false`, empty `name`/`caption`, `colspan/rowspan: 1`, `checked: false`). `level`, `language`, `url`, `checked: true`, ... stay.                                                                    |
| `properties.links` | `{href, text}` in document order; adjacent text with the same href is one link.                                                                                                                                                                                                                                                          |
| `properties.marks` | Sorted unique mark names (`bold`, `italic`, `underline`, `strike`, `code`, `textColor`, `backgroundColor`) over the whole block.                                                                                                                                                                                                         |
| `content_hash`     | sha256 of canonical JSON (sorted keys) of `[block_type, text, heading_context, properties, parent source id, position]`.                                                                                                                                                                                                                 |

Unknown block types (custom schemas) are projected generically: node name as type, props from
attributes, text from descendant `XmlText`. Foreign nodes directly under the fragment become
generic blocks too. Containers nested inside a content node (multi-column layouts) become
children. Nothing is dropped silently.

## Determinism and stable ids

`projectDocument(doc, pageId)` is a pure function of the logical document. Tests assert the same
output for the stored bytes, for a re-encoded v1 update, for a re-encoded v2 update and for
incremental versus full updates. Ids derive from `page_id` and BlockNote's block id, so edits
that keep the BlockNote id (text change, move, re-nesting) keep the row id and anything that
points at it (embeddings, citations).

## Revision and consistency

`store()` runs on one pool connection in one transaction:

1. `UPDATE page_documents SET yjs_state, version = version + 1 ... RETURNING version`. The row
   lock it takes lasts until commit, so concurrent stores and rebuilds of the page are
   serialised and revisions only grow.
2. Project, read the page's current rows (`id`, parent, type, position, ordinal, depth, hash),
   and diff in memory. Changed or new rows get `source_revision = revision`; unchanged rows keep
   theirs. New rows are inserted and changed rows updated first, removed rows are deleted last
   (a child that is moved away from a removed parent is re-pointed before the parent's delete
   can cascade). Statements are bulk (`unnest` arrays), not per block.
3. Upsert `page_index_status` (`pending`, `projected_revision`, `block_count`, error cleared).
4. Insert the `page.projection.updated` outbox event.

`devasya_collab` only has column-level `SELECT` on `blocks` and `page_index_status`, and
`ON CONFLICT DO UPDATE` needs `SELECT` on every `EXCLUDED` column it reads. The writer
therefore uses `INSERT` for new rows, `UPDATE ... FROM unnest(...)` for changed rows, and
parameters instead of `EXCLUDED` for the status row.

Stale writes: every write is guarded twice. `writeProjection` returns without writing when
`page_index_status.projected_revision` is already newer, and the row updates and the status
upsert carry `source_revision <= $revision` / `projected_revision <= $revision`. The page lock
already prevents this, the guards keep a bug or a manual call from moving the projection back.
Tests: a revision-1 projection after revision 2 changes nothing; stores racing rebuilds end with
the newest state projected.

Row timestamps: `outbox_events.created_at` is the transaction start time, so events of
concurrent stores are not ordered by it. Use `payload.revision`.

## Failure handling

| Failure                                                                            | Result                                                                                                                                                                                                                                                          |
| ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Projection throws (decoding, a bug)                                                | Yjs state and version commit. `page_index_status`: `failed`, `failed_stage = 'projection'`, `last_error` = error class, `last_error_at`. `projected_revision` and old `blocks` stay. No event. Logged and reported with error class, page id and revision only. |
| Database rejects projected rows (SQLSTATE class 22 or 23, e.g. a check constraint) | The block writes roll back to a savepoint, then the same as above.                                                                                                                                                                                              |
| Any other database error (connection, timeout, permission)                         | Whole transaction rolls back, `store()` throws, Hocuspocus retries. Nothing is half-written.                                                                                                                                                                    |
| Next successful store                                                              | Status returns to `pending` with the new revision, error cleared.                                                                                                                                                                                               |

Document text never appears in logs, errors or `last_error`.

## Rebuild

```sh
pnpm --filter @devasya/collab projection:rebuild -- --workspace <uuid> [--page <uuid>]
```

Runs as `devasya_collab` (`COLLAB_DATABASE_URL`, read from the environment or `.env`; never
printed). The scope is mandatory: a workspace, or one page of it. A page id from another
workspace is reported as `missing`. Per page, one transaction runs `SELECT yjs_state, version
FROM page_documents ... FOR UPDATE`, projects at that version without bumping it, and writes
rows, status and the event like `store()`. Running it twice gives identical rows (the second
run writes no block); it still emits one event per page, which re-triggers indexing. Output is
one JSON line of counts; the exit code is 1 when a page failed and 2 for bad arguments.

## Limitations

- `store()` projects from the full state bytes, so the projection costs a Y.Doc decode and a
  read of the page's `blocks` rows per store. Hocuspocus debounces stores.
- `page_index_status` is also locked by the indexing worker while it embeds a page (contract
  section 5). A store of that page waits for it, up to the 10 s statement timeout, and then
  fails and is retried.
- `PostgresDocumentStore` logs through its own JSON logger unless `{ logger, reporter }` are
  passed as the second constructor argument. `runtime.ts` does not pass them yet, so projection
  errors are logged but not sent to Sentry until it does.
- Images, videos and files have no text (captions are in `properties.props`).
- The code block text is whitespace-collapsed like all text, so line breaks are lost in `text`.
- Only the 16 innermost section headings are kept in `heading_path`. Depth above 64 is clamped.
- Rows from before this projection (no `content_hash`, other ids) are replaced by the next
  store or rebuild of the page.

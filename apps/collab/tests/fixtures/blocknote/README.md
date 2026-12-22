# BlockNote fixtures

Real documents produced by the BlockNote version installed in `apps/web` (0.58.0, default
schema, `withCollaboration` on fragment `document-store`, editor mounted in jsdom). Each
fixture has two files:

- `<name>.ydoc.bin`: `Y.encodeStateAsUpdate(doc)`, the bytes the collab service stores.
- `<name>.blocks.json`: `editor.document`, BlockNote's own reading of that state.

`edited-v1` and `edited-v2` are the same document before and after a changed, a deleted, an
inserted, a moved and a re-nested block. `empty` is an editor nobody typed into: the Yjs
fragment is empty, and `editor.document` shows a virtual empty paragraph that is not stored.

Regenerate (only when BlockNote is upgraded or a scenario changes; it overwrites these files):

```sh
pnpm --filter @devasya/web exec vitest run --config scripts/blocknote-fixtures/vitest.config.ts
pnpm exec prettier --write apps/collab/tests/fixtures
```

The generator is `apps/web/scripts/blocknote-fixtures/generate.fixture-gen.test.ts`. It is not
part of `pnpm test`. Block ids are fixed in the scenarios, except the editor-generated id in
`empty.blocks.json`. Review the diff after regenerating: the projection tests compare against
these files.

Check without regenerating: `pnpm --filter @devasya/collab fixtures:check`.

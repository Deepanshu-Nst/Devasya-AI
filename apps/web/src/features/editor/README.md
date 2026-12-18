# Editor and collaboration boundary

Status: **planned for M2**. BlockNote, Yjs and Hocuspocus are intentionally not installed.

`editor-boundary.ts` defines the TypeScript contracts the app will depend on:

- `EditorProps` / `EditorHandle`: the block editor component (BlockNote) that the Pages route will render.
- `CollabConfig` / `CollabSession` / `CreateCollabSession`: the realtime channel (Yjs document synced through a Hocuspocus provider).
- `CollabStatus`: connection state for UI indicators.

## How it will plug in

1. Add `@blocknote/*`, `yjs` and `@hocuspocus/provider` to `apps/web` (M2).
2. Implement `CreateCollabSession` in this folder. It connects to `NEXT_PUBLIC_COLLAB_URL` (default `ws://localhost:1234`, served by `apps/collab`) using one Yjs document per page and a Supabase access token for authentication.
3. Implement the editor component against `EditorProps` and render it from `src/app/pages`.
4. Routes and the shell import only the types from `editor-boundary.ts` so the editor stays replaceable.

The editor must be loaded client-side only (dynamic import) because it depends on browser APIs.

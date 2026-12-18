# Product documentation

The product specification is `docs/PRODUCT_SPEC.md` (pillars, signature features,
competitive context, milestones). It is the source of truth for product direction.

Summary used by engineering:

- **Positioning:** "The workspace that keeps itself up to date." Talk. Ask. Delegate.
- **Philosophy:** AI ≥ notes. The AI maintains structure; the user steers and approves.
- **Users:** founders, builders, researchers and students who juggle several projects.
- **Pillars:** capture anything; self-organising workspace; ask with RAG and citations;
  delegate to agents; voice-native interaction; pages, blocks, databases and collaboration;
  open MCP ecosystem.
- **Signature features:** living pages, decision log, AI changesets with preview and undo,
  daily brief, real-time interruptible voice, knowledge graph.

Product constraints that shape the architecture:

- Not a chatbot with a notes sidebar, and not a Notion feature-parity clone.
- No fake integrations and no fake data in the UI.
- AI never silently modifies user data: every AI write is a changeset that the user
  previews and approves, and that can be undone (`docs/architecture/ai-architecture.md`).
- Security is not traded for convenience (`docs/architecture/security-model.md`).

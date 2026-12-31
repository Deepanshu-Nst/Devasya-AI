# Agent tools and permissions

Contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) section 2.
Code: `devasya_api.tools.{registry,workspace,proposals,services}`.

One implementation serves the agent worker, the Devasya MCP server and voice.
`build_workspace_tools()` returns the specs; `build_tool_services(settings_or_app_state, ...)`
returns `ToolContext.services` (`retrieval`, `documents`, optional `llm`).

| Tool                                                                                    | Class | Min role | Uses                                                                                         |
| --------------------------------------------------------------------------------------- | ----- | -------- | -------------------------------------------------------------------------------------------- |
| search_workspace                                                                        | read  | viewer   | M3 `retrieve` (hybrid + rerank), abstention floor                                            |
| list_pages, get_page                                                                    | read  | viewer   | `services.pages`, blocks projection                                                          |
| get_page_blocks                                                                         | read  | viewer   | collab snapshot (fingerprints); projection fallback                                          |
| get_citations, search_conversations                                                     | read  | viewer   | caller's own conversations only                                                              |
| summarize_material                                                                      | read  | viewer   | LLM over escaped evidence blocks; refuses without a valid citation (`insufficient_evidence`) |
| inspect_changeset                                                                       | read  | viewer   | changeset service                                                                            |
| create_page, prepare_page_changes, append_to_page, rename_page, move_page, archive_page | write | editor   | create a pending changeset (`ChangesetRef`), MCP scope `propose`                             |

Denials (all audited in `tool_invocations`): wrong origin `tool_not_available`, missing MCP
scope `insufficient_scope`, role too low `forbidden`, non-member `not_found`. Tool input
rejects unknown fields; `restore` operations are rejected from tool input. Inserted block ids
are always regenerated server side. Document edits are checked against a fresh collab
snapshot (`stale_blocks` when a block is missing or its fingerprint changed). There is no
SQL, shell, file or admin tool. Audit rows store argument shapes and hashes, never document text.

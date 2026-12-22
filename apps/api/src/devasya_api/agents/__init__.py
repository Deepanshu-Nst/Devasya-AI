"""Agent runtime (M4): one LangGraph orchestration graph, durable runs, approval gate.

Invariant: the agent never writes workspace data. Write tools only return pending
changesets; a human approves them (see ``docs/architecture/agent-runtime.md``).
"""

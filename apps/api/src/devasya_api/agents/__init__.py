"""Agent runtime boundary.

M1 boundary, implementation in M4.

Invariant: the AI never writes workspace data directly. Agents emit a ``Changeset`` of
``ProposedChange`` items that a human approves; applied changesets are undoable.
"""

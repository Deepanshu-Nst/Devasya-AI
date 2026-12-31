"""Automated database role and privilege audit (M2.1 Phase A4).

Reads only the system catalogs (readable by every role), connected as ``devasya_app``. The
expected privilege matrix is an explicit snapshot: any new grant, a widened column list or
a lost restriction fails this test and must be reviewed and added here on purpose.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration

RUNTIME_ROLES = ("devasya_app", "devasya_worker", "devasya_collab")
NOLOGIN_ROLES = ("devasya_authz", "devasya_invites")
ALL_ROLES = ("devasya_migrator", *RUNTIME_ROLES, *NOLOGIN_ROLES)

TABLES = (
    "agent_run_events",
    "agent_runs",
    "agent_subtasks",
    "block_embeddings",
    "blocks",
    "changeset_events",
    "changesets",
    "conversations",
    "kg_edges",
    "kg_evidence",
    "kg_merge_candidates",
    "kg_nodes",
    "kg_page_state",
    "mcp_access_tokens",
    "mcp_connection_secrets",
    "mcp_connections",
    "mcp_tools",
    "memberships",
    "message_citations",
    "messages",
    "outbox_event_receipts",
    "outbox_events",
    "page_documents",
    "page_index_status",
    "pages",
    "security_events",
    "tool_invocations",
    "users",
    "voice_sessions",
    "workspace_invitations",
    "workspaces",
)

# Whole-table privileges (grantee other than the owner).
TABLE_PRIVILEGES: dict[tuple[str, str], set[str]] = {
    # M4/M5 (0006)
    ("agent_runs", "devasya_app"): {"SELECT"},
    ("agent_runs", "devasya_worker"): {"SELECT"},
    ("agent_run_events", "devasya_app"): {"SELECT"},
    ("agent_run_events", "devasya_worker"): {"DELETE", "INSERT", "SELECT"},
    ("tool_invocations", "devasya_app"): {"INSERT", "SELECT", "UPDATE"},
    ("tool_invocations", "devasya_worker"): {"DELETE"},
    ("voice_sessions", "devasya_worker"): {"DELETE"},
    # M6-M8 (0007)
    ("agent_subtasks", "devasya_app"): {"SELECT"},
    ("agent_subtasks", "devasya_worker"): {"SELECT"},
    ("kg_edges", "devasya_app"): {"SELECT"},
    ("kg_evidence", "devasya_app"): {"SELECT"},
    ("kg_page_state", "devasya_app"): {"SELECT"},
    ("kg_merge_candidates", "devasya_app"): {"SELECT"},
    ("kg_nodes", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("kg_edges", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("kg_evidence", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("kg_page_state", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("kg_merge_candidates", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("security_events", "devasya_app"): {"INSERT", "SELECT"},
    ("security_events", "devasya_worker"): {"DELETE", "INSERT"},
    ("changesets", "devasya_app"): {"SELECT"},
    ("changeset_events", "devasya_app"): {"INSERT", "SELECT"},
    ("mcp_connections", "devasya_app"): {"DELETE", "SELECT"},
    ("mcp_connection_secrets", "devasya_app"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("mcp_tools", "devasya_app"): {"DELETE", "INSERT", "SELECT"},
    ("voice_sessions", "devasya_app"): {"DELETE", "SELECT"},
    ("block_embeddings", "devasya_worker"): {"DELETE", "INSERT", "SELECT", "UPDATE"},
    ("blocks", "devasya_app"): {"SELECT"},
    ("blocks", "devasya_collab"): {"DELETE"},
    ("conversations", "devasya_app"): {"DELETE", "SELECT"},
    ("memberships", "devasya_app"): {"DELETE", "SELECT"},
    ("message_citations", "devasya_app"): {"SELECT"},
    ("messages", "devasya_app"): {"SELECT"},
    ("outbox_event_receipts", "devasya_worker"): {"INSERT", "SELECT"},
    ("outbox_events", "devasya_worker"): {"SELECT"},
    ("page_index_status", "devasya_app"): {"SELECT"},
    ("page_index_status", "devasya_worker"): {"INSERT", "SELECT", "UPDATE"},
    ("pages", "devasya_app"): {"SELECT"},
    ("users", "devasya_app"): {"SELECT"},
    ("workspaces", "devasya_app"): {"SELECT"},
}

_BLOCK_PROJECTION = {
    "block_type",
    "content_hash",
    "depth",
    "heading_context",
    "heading_path",
    "ordinal",
    "parent_block_id",
    "position",
    "properties",
    "source_revision",
    "text",
}
_OUTBOX_INSERT = {
    "actor_user_id",
    "aggregate_id",
    "aggregate_type",
    "event_type",
    "id",
    "payload",
    "workspace_id",
}

# Column-level privileges.
COLUMN_PRIVILEGES: dict[tuple[str, str, str], set[str]] = {
    # M4/M5 (0006)
    ("agent_runs", "devasya_app", "INSERT"): {
        "context",
        "conversation_id",
        "deadline_at",
        "id",
        "idempotency_key",
        "limits",
        "queue_name",  # M9 (0008)
        "request",
        "source",
        "thread_id",
        "user_id",
        "workflow",
        "workspace_id",
    },
    # M9 (0008): a user retry/decision adopts a run into the API's queue.
    ("agent_runs", "devasya_app", "UPDATE"): {
        "cancel_requested_at",
        "queue_name",
        "resume_requested_at",
    },
    ("agent_runs", "devasya_worker", "UPDATE"): {
        "attempts",
        "checkpoint_id",
        "completed_at",
        "current_step",
        "deadline_at",
        "error_code",
        "lease_expires_at",
        "lease_owner",
        "plan",
        "result",
        "resume_requested_at",
        "started_at",
        "status",
        "summary",
        "usage",
        "waiting_since",
    },
    ("changesets", "devasya_app", "INSERT"): {
        "actor_user_id",
        "agent_run_id",
        "id",
        "idempotency_key",
        "inverse_operations",
        "operation_type",
        "operations",
        "origin",
        "page_id",
        "preview",
        "reverts_changeset_id",
        "source_revision",
        "status",
        "summary",
        "workspace_id",
    },
    ("changesets", "devasya_app", "UPDATE"): {
        "applied_at",
        "approved_at",
        "conflict",
        "decided_by",
        "error_code",
        "inverse_operations",
        "page_id",
        "rejected_at",
        "resulting_revision",
        "reverted_at",
        "reverted_by_changeset_id",
        "status",
    },
    ("changesets", "devasya_worker", "SELECT"): {
        "agent_run_id",
        "id",
        "operation_type",
        "page_id",
        "status",
        "workspace_id",
    },
    ("tool_invocations", "devasya_worker", "SELECT"): {"created_at", "id", "run_id", "status"},
    ("voice_sessions", "devasya_worker", "SELECT"): {"ended_at", "id", "started_at"},
    ("security_events", "devasya_worker", "SELECT"): {"created_at", "id"},
    # M6-M8 (0007)
    ("agent_subtasks", "devasya_worker", "INSERT"): {
        "agent",
        "depends_on",
        "id",
        "input",
        "key",
        "run_id",
        "status",
        "title",
        "user_id",
        "workspace_id",
    },
    ("agent_subtasks", "devasya_worker", "UPDATE"): {
        "attempts",
        "completed_at",
        "error_code",
        "output",
        "started_at",
        "status",
    },
    ("kg_nodes", "devasya_app", "SELECT"): {
        "aliases",
        "confidence",
        "created_at",
        "custom_type",
        "deleted_at",
        "extraction_method",
        "id",
        "mention_count",
        "merged_into_id",
        "model_version",
        "name",
        "normalized_name",
        "page_id",
        "properties",
        "status",
        "summary",
        "type",
        "updated_at",
        "workspace_id",
    },
    ("kg_edges", "devasya_app", "UPDATE"): {"decided_at", "decided_by", "status"},
    ("kg_merge_candidates", "devasya_app", "UPDATE"): {"decided_at", "decided_by", "status"},
    ("tool_invocations", "devasya_worker", "UPDATE"): {"completed_at", "error_code", "status"},
    ("mcp_access_tokens", "devasya_app", "INSERT"): {
        "expires_at",
        "id",
        "name",
        "scopes",
        "token_hash",
        "token_prefix",
        "user_id",
        "workspace_id",
    },
    ("mcp_access_tokens", "devasya_app", "SELECT"): {
        "created_at",
        "expires_at",
        "id",
        "last_used_at",
        "name",
        "revoked_at",
        "scopes",
        "token_prefix",
        "user_id",
        "workspace_id",
    },
    ("mcp_access_tokens", "devasya_app", "UPDATE"): {"revoked_at"},
    ("mcp_access_tokens", "devasya_authz", "SELECT"): {
        "expires_at",
        "id",
        "revoked_at",
        "scopes",
        "token_hash",
        "user_id",
        "workspace_id",
    },
    ("mcp_access_tokens", "devasya_authz", "UPDATE"): {"last_used_at"},
    ("mcp_connections", "devasya_app", "INSERT"): {
        "auth_type",
        "created_by",
        "enabled",
        "id",
        "name",
        "transport",
        "url",
        "workspace_id",
    },
    ("mcp_connections", "devasya_app", "UPDATE"): {
        "auth_type",
        "enabled",
        "last_checked_at",
        "last_error_code",
        "name",
        "server_info",
        "status",
        "url",
    },
    ("mcp_tools", "devasya_app", "UPDATE"): {
        "annotations",
        "description",
        "discovered_at",
        "input_schema",
        "output_schema",
        "permission",
        "schema_hash",
        "title",
    },
    ("voice_sessions", "devasya_app", "INSERT"): {
        "asr_provider",
        "conversation_id",
        "id",
        "mode",
        "tts_provider",
        "user_id",
        "workspace_id",
    },
    ("voice_sessions", "devasya_app", "UPDATE"): {
        "conversation_id",
        "ended_at",
        "end_reason",
        "metrics",
        "mode",
        "status",
        "turns",
    },
    ("block_embeddings", "devasya_app", "SELECT"): {
        "block_id",
        "dimensions",
        "embedding",
        "model_key",
        "page_id",
        "source_revision",
        "workspace_id",
    },
    ("blocks", "devasya_collab", "INSERT"): _BLOCK_PROJECTION
    | {"id", "page_id", "source_block_id", "workspace_id"},
    ("blocks", "devasya_collab", "SELECT"): {
        "block_type",
        "content_hash",
        "depth",
        "id",
        "ordinal",
        "page_id",
        "parent_block_id",
        "position",
        "source_block_id",
        "source_revision",
        "workspace_id",
    },
    ("blocks", "devasya_collab", "UPDATE"): _BLOCK_PROJECTION,
    ("blocks", "devasya_worker", "SELECT"): {
        "block_type",
        "content_hash",
        "depth",
        "heading_context",
        "heading_path",
        "id",
        "ordinal",
        "page_id",
        "properties",
        "source_block_id",
        "source_revision",
        "text",
        "workspace_id",
    },
    ("conversations", "devasya_app", "INSERT"): {"id", "title", "user_id", "workspace_id"},
    ("conversations", "devasya_app", "UPDATE"): {"title"},
    ("memberships", "devasya_app", "INSERT"): {"role", "user_id", "workspace_id"},
    ("memberships", "devasya_app", "UPDATE"): {"role"},
    ("memberships", "devasya_authz", "SELECT"): {"role", "user_id", "workspace_id"},
    ("memberships", "devasya_collab", "SELECT"): {"role", "user_id", "workspace_id"},
    ("memberships", "devasya_invites", "INSERT"): {"role", "user_id", "workspace_id"},
    ("memberships", "devasya_invites", "SELECT"): {"role", "user_id", "workspace_id"},
    ("message_citations", "devasya_app", "INSERT"): {
        "block_id",
        "conversation_id",
        "excerpt",
        "heading_path",
        "id",
        "message_id",
        "metadata",
        "ordinal",
        "page_id",
        "page_title",
        "ref_label",
        "source_block_id",
        "source_revision",
        "user_id",
        "workspace_id",
    },
    ("messages", "devasya_app", "INSERT"): {
        "completed_at",
        "content",
        "conversation_id",
        "error_code",
        "id",
        "metadata",
        "role",
        "status",
        "user_id",
        "workspace_id",
    },
    ("messages", "devasya_app", "UPDATE"): {
        "completed_at",
        "content",
        "error_code",
        "metadata",
        "status",
    },
    ("outbox_events", "devasya_app", "INSERT"): _OUTBOX_INSERT,
    ("outbox_events", "devasya_collab", "INSERT"): _OUTBOX_INSERT,
    ("outbox_events", "devasya_worker", "INSERT"): _OUTBOX_INSERT,
    ("outbox_events", "devasya_worker", "UPDATE"): {
        "attempts",
        "available_at",
        "claimed_at",
        "dead_lettered_at",
        "last_error",
        "processed_at",
    },
    ("page_documents", "devasya_app", "INSERT"): {"id", "page_id", "workspace_id"},
    ("page_documents", "devasya_app", "SELECT"): {
        "created_at",
        "id",
        "page_id",
        "updated_at",
        "version",
        "workspace_id",
    },
    ("page_documents", "devasya_collab", "SELECT"): {
        "id",
        "page_id",
        "updated_at",
        "version",
        "workspace_id",
        "yjs_state",
    },
    ("page_documents", "devasya_collab", "UPDATE"): {"version", "yjs_state"},
    ("page_documents", "devasya_worker", "SELECT"): {"id", "page_id", "version", "workspace_id"},
    ("page_index_status", "devasya_collab", "INSERT"): {
        "block_count",
        "failed_stage",
        "last_error",
        "last_error_at",
        "page_id",
        "projected_revision",
        "status",
        "workspace_id",
    },
    ("page_index_status", "devasya_collab", "SELECT"): {
        "indexed_revision",
        "page_id",
        "projected_revision",
        "status",
        "workspace_id",
    },
    ("page_index_status", "devasya_collab", "UPDATE"): {
        "block_count",
        "failed_stage",
        "last_error",
        "last_error_at",
        "projected_revision",
        "status",
    },
    ("pages", "devasya_app", "INSERT"): {
        "created_by",
        "icon",
        "id",
        "origin",  # M9 (0008)
        "parent_page_id",
        "position",
        "title",
        "workspace_id",
    },
    ("pages", "devasya_app", "UPDATE"): {
        "archived_at",
        "icon",
        "parent_page_id",
        "position",
        "title",
    },
    ("pages", "devasya_collab", "SELECT"): {"archived_at", "id", "workspace_id"},
    ("pages", "devasya_worker", "SELECT"): {
        "archived_at",
        "id",
        "parent_page_id",
        "title",
        "workspace_id",
    },
    ("users", "devasya_app", "INSERT"): {
        "avatar_url",
        "display_name",
        "email",
        "id",
        "last_seen_at",
    },
    ("users", "devasya_app", "UPDATE"): {"avatar_url", "display_name", "email", "last_seen_at"},
    ("workspace_invitations", "devasya_app", "INSERT"): {
        "email",
        "expires_at",
        "id",
        "invited_by",
        "role",
        "token_hash",
        "workspace_id",
    },
    ("workspace_invitations", "devasya_app", "SELECT"): {
        "accepted_at",
        "accepted_by",
        "created_at",
        "email",
        "expires_at",
        "id",
        "invited_by",
        "revoked_at",
        "role",
        "workspace_id",
    },
    ("workspace_invitations", "devasya_app", "UPDATE"): {"revoked_at"},
    ("workspace_invitations", "devasya_invites", "SELECT"): {
        "accepted_at",
        "accepted_by",
        "email",
        "expires_at",
        "id",
        "revoked_at",
        "role",
        "token_hash",
        "workspace_id",
    },
    ("workspace_invitations", "devasya_invites", "UPDATE"): {"accepted_at", "accepted_by"},
    ("workspaces", "devasya_app", "INSERT"): {
        "id",
        "is_personal",
        "is_sample",  # M9 (0008): set once, never updatable
        "name",
        "owner_user_id",
        "slug",
    },
    ("workspaces", "devasya_app", "UPDATE"): {"name", "sample_dismissed_at", "slug"},
    ("workspaces", "devasya_invites", "SELECT"): {"id", "name"},
}

# SECURITY DEFINER functions: owner and the only roles allowed to execute them.
DEFINER_FUNCTIONS: dict[str, tuple[str, set[str]]] = {
    "member_role": ("devasya_authz", {"devasya_authz", "devasya_app"}),
    "shares_workspace": ("devasya_authz", {"devasya_authz", "devasya_app"}),
    "preview_invitation": ("devasya_invites", {"devasya_invites", "devasya_app"}),
    "accept_invitation": ("devasya_invites", {"devasya_invites", "devasya_app"}),
    "resolve_mcp_token": ("devasya_authz", {"devasya_authz", "devasya_app"}),
}


async def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async with engine.connect() as conn:
        return list((await conn.execute(text(sql))).all())


async def test_role_attributes(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolcanlogin, "
        "rolreplication FROM pg_roles WHERE rolname LIKE 'devasya%'",
    )
    roles = {r.rolname: r for r in rows}
    assert set(roles) == set(ALL_ROLES)
    for name, r in roles.items():
        assert not r.rolsuper, name
        assert not r.rolbypassrls, name
        assert not r.rolcreaterole, name
        assert not r.rolcreatedb, name
        assert not r.rolreplication, name
        assert r.rolcanlogin == (name not in NOLOGIN_ROLES), name


async def test_role_memberships_are_set_only_for_the_migrator(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT r.rolname AS role, m.rolname AS member, am.inherit_option, am.set_option, "
        "am.admin_option FROM pg_auth_members am JOIN pg_roles r ON r.oid = am.roleid "
        "JOIN pg_roles m ON m.oid = am.member "
        "WHERE r.rolname LIKE 'devasya%' OR m.rolname LIKE 'devasya%'",
    )
    got = {(r.role, r.member, r.inherit_option, r.set_option, r.admin_option) for r in rows}
    assert got == {
        ("devasya_authz", "devasya_migrator", False, True, False),
        ("devasya_invites", "devasya_migrator", False, True, False),
    }


async def test_tables_owned_by_migrator_with_forced_rls(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT c.relname, pg_get_userbyid(c.relowner) AS owner, c.relrowsecurity, "
        "c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')",
    )
    by_name = {r.relname: r for r in rows}
    assert set(by_name) == {*TABLES, "alembic_version"}
    for r in rows:
        assert r.owner == "devasya_migrator", r.relname
        if r.relname != "alembic_version":
            assert r.relrowsecurity, r.relname
            assert r.relforcerowsecurity, r.relname


async def test_table_privilege_matrix(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT c.relname, COALESCE(pg_get_userbyid(a.grantee), 'PUBLIC') AS grantee, "
        "a.privilege_type FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace, "
        "aclexplode(c.relacl) a WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S') "
        "AND a.grantee <> c.relowner",
    )
    got: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in rows:
        got[(r.relname, r.grantee)].add(r.privilege_type)
    assert dict(got) == TABLE_PRIVILEGES


async def test_column_privilege_matrix(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT c.relname, COALESCE(pg_get_userbyid(a.grantee), 'PUBLIC') AS grantee, "
        "a.privilege_type, att.attname FROM pg_attribute att "
        "JOIN pg_class c ON c.oid = att.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace, "
        "aclexplode(att.attacl) a WHERE n.nspname = 'public' AND att.attacl IS NOT NULL",
    )
    got: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for r in rows:
        got[(r.relname, r.grantee, r.privilege_type)].add(r.attname)
    assert dict(got) == COLUMN_PRIVILEGES


async def test_sensitive_columns_are_not_readable(app_engine: AsyncEngine) -> None:
    """Explicit spot checks on top of the matrix."""
    checks = {
        ("devasya_app", "page_documents", "yjs_state"): False,
        ("devasya_app", "workspace_invitations", "token_hash"): False,
        ("devasya_app", "outbox_events", "payload"): False,
        ("devasya_worker", "users", "email"): False,
        ("devasya_worker", "page_documents", "yjs_state"): False,
        ("devasya_collab", "users", "email"): False,
        ("devasya_collab", "pages", "title"): False,
        ("devasya_collab", "conversations", "title"): False,
        ("devasya_worker", "messages", "content"): False,
        ("devasya_app", "blocks", "text"): True,
        ("devasya_app", "mcp_access_tokens", "token_hash"): False,
        ("devasya_worker", "mcp_connection_secrets", "ciphertext"): False,
        ("devasya_worker", "changesets", "operations"): False,
        ("devasya_worker", "agent_runs", "request"): True,
        # M6-M8 (0007)
        ("devasya_app", "kg_nodes", "name_embedding"): False,
        ("devasya_worker", "voice_sessions", "metrics"): False,
        ("devasya_worker", "tool_invocations", "arguments"): False,
        ("devasya_worker", "security_events", "details"): False,
    }
    for (role, table, column), expected in checks.items():
        rows = await _rows(
            app_engine,
            f"SELECT has_column_privilege('{role}', 'public.{table}', '{column}', 'SELECT')",
        )
        assert rows[0][0] is expected, (role, table, column)


async def test_no_public_privileges_and_explicit_policy_roles(app_engine: AsyncEngine) -> None:
    public_tables = await _rows(
        app_engine,
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace, "
        "aclexplode(c.relacl) a WHERE n.nspname = 'public' AND a.grantee = 0",
    )
    assert public_tables == []
    public_policies = await _rows(
        app_engine, "SELECT polname FROM pg_policy WHERE 0 = ANY(polroles)"
    )
    assert public_policies == []
    schema_create = await _rows(
        app_engine,
        "SELECT r.rolname FROM pg_roles r WHERE r.rolname LIKE 'devasya%' "
        "AND r.rolname <> 'devasya_migrator' "
        "AND (has_schema_privilege(r.oid, 'public', 'CREATE') "
        "     OR has_schema_privilege(r.oid, 'app_security', 'CREATE'))",
    )
    assert schema_create == []
    security_usage = await _rows(
        app_engine,
        "SELECT r.rolname FROM pg_roles r WHERE r.rolname LIKE 'devasya%' "
        "AND has_schema_privilege(r.oid, 'app_security', 'USAGE') ORDER BY 1",
    )
    assert [r.rolname for r in security_usage] == [
        "devasya_app",
        "devasya_authz",
        "devasya_invites",
        "devasya_migrator",
    ]


async def test_security_definer_functions_are_pinned(app_engine: AsyncEngine) -> None:
    rows = await _rows(
        app_engine,
        "SELECT p.proname, pg_get_userbyid(p.proowner) AS owner, p.prosecdef, p.proconfig, "
        "ARRAY(SELECT COALESCE(pg_get_userbyid(a.grantee), 'PUBLIC') "
        "      FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a "
        "      WHERE a.privilege_type = 'EXECUTE') AS executors "
        "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname IN ('app_security', 'public') AND p.prokind = 'f'",
    )
    definers = {r.proname: r for r in rows if r.prosecdef}
    assert set(definers) == set(DEFINER_FUNCTIONS)
    for name, (owner, executors) in DEFINER_FUNCTIONS.items():
        r = definers[name]
        assert r.owner == owner, name
        assert r.proconfig == ['search_path=""'], name
        assert set(r.executors) == executors, (name, r.executors)
    for r in rows:
        if r.proname.startswith(("vector", "halfvec", "sparsevec")):
            continue
        assert "PUBLIC" not in r.executors or r.proname not in DEFINER_FUNCTIONS, r.proname
        assert r.proconfig is not None or not r.prosecdef, r.proname


async def test_runtime_roles_cannot_write_migration_state(app_engine: AsyncEngine) -> None:
    for role in RUNTIME_ROLES:
        rows = await _rows(
            app_engine,
            f"SELECT has_table_privilege('{role}', 'public.alembic_version', "
            "'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')",
        )
        assert rows[0][0] is False, role


async def test_agent_checkpoint_schema_is_worker_only(app_engine: AsyncEngine) -> None:
    """LangGraph checkpoints (0006): only the agent worker role can read or write them."""
    rows = await _rows(
        app_engine,
        "SELECT r.rolname FROM pg_roles r WHERE r.rolname LIKE 'devasya%' "
        "AND has_schema_privilege(r.oid, 'agent_checkpoint', 'USAGE') ORDER BY 1",
    )
    assert [r.rolname for r in rows] == ["devasya_migrator", "devasya_worker"]
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        for role in ("devasya_app", "devasya_collab", "devasya_authz", "devasya_invites"):
            sql = (
                f"SELECT has_table_privilege('{role}', c.oid, 'SELECT,INSERT,UPDATE,DELETE') "  # noqa: S608 - constants
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                f"WHERE n.nspname = 'agent_checkpoint' AND c.relname = '{table}'"
            )
            rows = await _rows(app_engine, sql)
            assert rows[0][0] is False, (role, table)
    # The API role cannot even resolve the schema's tables.
    with pytest.raises(ProgrammingError):
        await _rows(app_engine, "SELECT count(*) FROM agent_checkpoint.checkpoints")

"""Workspace tool specs and registry denial paths (no database: role lookup is faked)."""

from __future__ import annotations

from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.domain.roles import Role
from devasya_api.tools.registry import (
    PermissionClass,
    ToolContext,
    ToolInput,
    ToolOutput,
    ToolRegistry,
    ToolSpec,
)
from devasya_api.tools.workspace import build_workspace_tools

READ_TOOLS = {
    "search_workspace",
    "list_pages",
    "get_page",
    "get_page_blocks",
    "get_citations",
    "search_conversations",
    "summarize_material",
    "inspect_changeset",
}
WRITE_TOOLS = {
    "create_page",
    "prepare_page_changes",
    "append_to_page",
    "rename_page",
    "move_page",
    "archive_page",
}


class _NoDatabase:
    """Opening a session fails: denial paths must not need one (audit is best effort)."""

    def __call__(self) -> Any:
        raise RuntimeError("no database in unit tests")


def make_registry(role: Role | None, monkeypatch: pytest.MonkeyPatch) -> ToolRegistry:
    registry = ToolRegistry()
    for spec in build_workspace_tools():
        registry.register(spec)

    async def fake_role(self: ToolRegistry, ctx: ToolContext) -> Role | None:
        return role

    monkeypatch.setattr(ToolRegistry, "current_role", fake_role)
    return registry.freeze()


def ctx(origin: Any = "agent", scopes: frozenset[str] | None = None) -> ToolContext:
    return ToolContext(
        user_id=uuid4(),
        workspace_id=uuid4(),
        origin=origin,
        session_factory=cast(async_sessionmaker[AsyncSession], _NoDatabase()),
        settings=Settings(_env_file=None, app_env="test"),
        scopes=scopes,
    )


def test_every_contract_tool_is_registered_with_the_right_class() -> None:
    specs = {s.name: s for s in build_workspace_tools()}
    assert set(specs) == READ_TOOLS | WRITE_TOOLS
    for name in READ_TOOLS:
        assert specs[name].permission is PermissionClass.READ
        assert specs[name].min_role is Role.VIEWER
        assert not specs[name].requires_approval
    for name in WRITE_TOOLS:
        spec = specs[name]
        assert spec.permission is PermissionClass.WRITE
        assert spec.min_role is Role.EDITOR
        assert spec.requires_approval
        assert spec.mcp_scope == "propose"
    assert not any(s.permission is PermissionClass.ADMIN for s in specs.values())
    # Registration itself enforces the registry invariants.
    registry = ToolRegistry()
    for spec in specs.values():
        registry.register(spec)


def test_input_models_reject_unknown_fields() -> None:
    for spec in build_workspace_tools():
        assert spec.input_model.model_config.get("extra") == "forbid", spec.name


def test_schemas_are_json_serializable() -> None:
    for spec in build_workspace_tools():
        assert spec.input_schema()["type"] == "object"
        assert spec.output_schema()["type"] == "object"


async def test_viewer_write_is_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = make_registry(Role.VIEWER, monkeypatch)
    result = await registry.invoke(ctx(), "rename_page", {"page_id": str(uuid4()), "title": "x"})
    assert not result.ok
    assert result.error_code == "forbidden"


async def test_viewer_cannot_even_see_write_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = make_registry(Role.VIEWER, monkeypatch)
    names = {s.name for s in registry.available("agent", Role.VIEWER)}
    assert names == READ_TOOLS
    editor = {s.name for s in registry.available("agent", Role.EDITOR)}
    assert editor == READ_TOOLS | WRITE_TOOLS


async def test_origin_not_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    class In(ToolInput):
        pass

    class Out(ToolOutput):
        pass

    async def handler(c: ToolContext, a: In) -> Out:
        return Out()

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="agent_only",
            description="x",
            input_model=In,
            output_model=Out,
            permission=PermissionClass.READ,
            handler=handler,
            origins=frozenset({"agent"}),
        )
    )
    result = await registry.invoke(ctx(origin="mcp_server"), "agent_only", {})
    assert not result.ok
    assert result.error_code == "tool_not_available"
    assert "agent_only" in {s.name for s in registry.available("agent", Role.VIEWER)}
    assert registry.available("mcp_server", Role.VIEWER) == []


async def test_mcp_read_scope_cannot_call_write_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = make_registry(Role.OWNER, monkeypatch)
    result = await registry.invoke(
        ctx(origin="mcp_server", scopes=frozenset({"read"})),
        "archive_page",
        {"page_id": str(uuid4())},
    )
    assert not result.ok
    assert result.error_code == "insufficient_scope"
    visible = {s.name for s in registry.available("mcp_server", Role.OWNER, {"read"})}
    assert visible == READ_TOOLS
    assert {s.name for s in registry.available("mcp_server", Role.OWNER, {"read", "propose"})} == (
        READ_TOOLS | WRITE_TOOLS
    )


async def test_non_member_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = make_registry(None, monkeypatch)
    result = await registry.invoke(ctx(), "list_pages", {})
    assert not result.ok
    assert result.error_code == "not_found"


async def test_restore_operations_are_rejected_from_tool_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = make_registry(Role.EDITOR, monkeypatch)
    result = await registry.invoke(
        ctx(),
        "prepare_page_changes",
        {
            "page_id": str(uuid4()),
            "operations": [{"op": "restore", "block_id": "b", "state": "AAAA"}],
        },
    )
    assert not result.ok
    assert result.error_code == "invalid_arguments"


async def test_invalid_arguments_and_unknown_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = make_registry(Role.EDITOR, monkeypatch)
    bad = await registry.invoke(ctx(), "append_to_page", {"page_id": "not-a-uuid"})
    assert bad.error_code == "invalid_arguments"
    extra = await registry.invoke(ctx(), "list_pages", {"surprise": 1})
    assert extra.error_code == "invalid_arguments"
    assert (await registry.invoke(ctx(), "run_sql", {"q": "select 1"})).error_code == "unknown_tool"
    for forbidden in ("run_sql", "shell", "read_file", "list_members", "invite_member"):
        assert registry.get(forbidden) is None

"""Builds the tool registry and shared tool services for the agent worker.

``devasya_api.tools.workspace`` (one implementation shared by the agent, the MCP server and
voice) provides ``build_workspace_tools()`` and ``build_tool_services(...)``. When the module
is not importable the registry is empty and runs complete without tool calls.
"""

from __future__ import annotations

import importlib
import inspect
import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.core.config import Settings
from devasya_api.tools.registry import ToolRegistry

logger = logging.getLogger("devasya_api.agents.tooling")


def build_registry_and_services(**available: Any) -> tuple[ToolRegistry, Mapping[str, Any]]:
    """``available`` offers named objects (settings, session_factory, embedder, reranker,
    llm, redis, ...); ``build_tool_services`` receives the ones its signature names."""
    registry = ToolRegistry()
    services: Mapping[str, Any] = {}
    try:
        module = importlib.import_module("devasya_api.tools.workspace")
    except ImportError:
        logger.warning("devasya_api.tools.workspace is not available; no agent tools registered")
        return registry.freeze(), services
    for spec in module.build_workspace_tools():
        registry.register(spec)
    for spec in _graph_tools():
        registry.register(spec)
    factory = getattr(module, "build_tool_services", None)
    if factory is None:
        factory = getattr(
            importlib.import_module("devasya_api.tools.services"), "build_tool_services", None
        )
    if factory is not None:
        params = inspect.signature(factory).parameters
        offered = {**available, "source": available.get("settings")}
        kwargs = {k: v for k, v in offered.items() if k in params}
        services = factory(**kwargs)
    return registry.freeze(), services


def _graph_tools() -> list[Any]:
    """Knowledge-graph read tools (``devasya_api.tools.graph``), when available."""
    try:
        module = importlib.import_module("devasya_api.tools.graph")
    except ImportError:
        return []
    tools: list[Any] = module.build_graph_tools()
    return tools


async def registry_with_external_tools(
    base: ToolRegistry,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    user_id: UUID,
    workspace_id: UUID,
) -> ToolRegistry:
    """``base`` plus the enabled external MCP tools of the run's workspace.

    Built per run attempt (external tools are per workspace and change when an owner enables
    or disables them, or a server's schema changes). Disabled tools and connections are not
    included. A failure to load them never fails the run: the run continues with ``base``.
    """
    from devasya_api.mcp.external import build_external_tools, load_external_bundles

    try:
        bundles = await load_external_bundles(session_factory, user_id, workspace_id)
        specs = build_external_tools(bundles, settings)
    except Exception as exc:  # noqa: BLE001 - external tools are optional
        logger.warning(
            "external MCP tools unavailable for this run", extra={"error_class": type(exc).__name__}
        )
        return base
    if not specs:
        return base
    combined = ToolRegistry()
    for name in base.names():
        spec = base.get(name)
        if spec is not None:
            combined.register(spec)
    for spec in specs:
        if combined.get(spec.name) is None:
            combined.register(spec)
    return combined.freeze()

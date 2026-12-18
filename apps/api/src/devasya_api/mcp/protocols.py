"""MCP server and client interfaces."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel


class McpToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class McpServer(Protocol):
    """Exposes workspace tools to external MCP clients."""

    async def list_tools(self) -> list[McpToolSpec]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class McpClient(Protocol):
    """Calls tools on an external MCP server."""

    async def list_tools(self) -> list[McpToolSpec]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...
